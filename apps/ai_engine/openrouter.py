"""OpenRouter provider: OpenAI-compatible chat completions over HTTPS.

OpenRouter serves many models behind one API, including free ones.  The
:class:`~apps.ai_engine.gemini_client.GeminiClient` uses this module as its
first text provider when ``OPENROUTER_API_KEY`` is set; when OpenRouter fails
it falls back to Gemini and then to the local provider.

What this module takes care of:

* the request: ``models`` fallback list, ``X-Title``/``HTTP-Referer``
  headers, JSON mode, the optional outbound proxy (``AI_HTTP_PROXY``);
* retries with backoff on 429/5xx/network errors, honouring ``Retry-After``;
* Server-Sent Events parsing for streaming (``:`` keep-alive comments,
  ``[DONE]``, errors that arrive in the middle of a stream);
* a small circuit breaker: after repeated failures OpenRouter is skipped for
  a while (shared through the cache, so every worker skips it);
* the served model and token usage, for cost accounting.

The API key is only ever placed in the ``Authorization`` header; it is never
logged or put in an exception message.
"""

from __future__ import annotations

import email.utils
import json
import logging
import random
import time
from dataclasses import dataclass
from typing import Iterable, Iterator

import requests
from django.conf import settings
from django.core.cache import cache

from .exceptions import GeminiError

logger = logging.getLogger("studymate.ai")

#: HTTP statuses worth another try (rate limits, overload, upstream errors).
RETRYABLE_STATUSES = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529})

#: Request errors that say nothing about OpenRouter's health (the request
#: itself was wrong), so they do not count towards the circuit breaker.
_REQUEST_ERRORS = frozenset({400, 413, 422})

#: OpenRouter accepts at most this many entries in the ``models`` list.
MAX_FALLBACK_MODELS = 3


class OpenRouterError(GeminiError):
    """An OpenRouter request failed; the client falls back to the next provider."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        partial_text: str = "",
        empty_from: str | None = None,
        blocked_until: float | None = None,
    ):
        super().__init__(message, retryable=retryable, status_code=status_code)
        self.partial_text = partial_text
        #: The model that answered with no text at all (None for other errors).
        self.empty_from = empty_from
        #: Epoch seconds when a used-up request quota (for example the free
        #: tier's daily cap) resets; None for ordinary failures.
        self.blocked_until = blocked_until

    @property
    def counts_as_outage(self) -> bool:
        """True when the failure says OpenRouter is unhealthy (not a bad request)."""
        return self.status_code not in _REQUEST_ERRORS


@dataclass
class Completion:
    """A finished (non-streaming) completion."""

    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    #: True when the token counts came from the API rather than an estimate.
    reported: bool = False


@dataclass
class StreamResult:
    """Filled in while a stream is consumed: the served model and usage."""

    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    reported: bool = False
    finish_reason: str = ""


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------
class CircuitBreaker:
    """Skip OpenRouter for ``OPENROUTER_BREAKER_COOLDOWN`` seconds after
    ``OPENROUTER_BREAKER_THRESHOLD`` consecutive failures.

    Free models hit their rate limits often; without the breaker every
    question would first wait for OpenRouter's retries before falling back.
    The state lives in the cache so all workers share it; a cache failure
    simply leaves the breaker closed.
    """

    FAILURES_KEY = "ai:openrouter:failures"
    OPEN_KEY = "ai:openrouter:open-until"
    #: Never trust a quota reset further away than this (a clock or header bug
    #: must not switch OpenRouter off for days).
    MAX_QUOTA_BLOCK = 24 * 3600

    def open_until(self) -> float | None:
        """Epoch seconds until which OpenRouter is skipped, if it is."""
        try:
            until = cache.get(self.OPEN_KEY)
        except Exception:  # noqa: BLE001
            return None
        return float(until) if until and float(until) > time.time() else None

    def is_open(self) -> bool:
        try:
            until = cache.get(self.OPEN_KEY)
        except Exception:  # noqa: BLE001 - the cache is optional here
            return False
        return bool(until and float(until) > time.time())

    def record_success(self) -> None:
        try:
            cache.delete_many([self.FAILURES_KEY, self.OPEN_KEY])
        except Exception:  # noqa: BLE001
            pass

    def record_failure(self, blocked_until: float | None = None) -> None:
        """Count a failure; a used-up quota opens the breaker until it resets."""
        if blocked_until:
            seconds = min(blocked_until - time.time(), self.MAX_QUOTA_BLOCK)
            if seconds > 0:
                try:
                    cache.set(self.OPEN_KEY, time.time() + seconds, timeout=int(seconds) + 1)
                    cache.delete(self.FAILURES_KEY)
                except Exception:  # noqa: BLE001
                    return
                logger.warning(
                    "OpenRouter request quota used up; using the fallback provider for %.0f min.",
                    seconds / 60,
                )
                return
        threshold = int(getattr(settings, "OPENROUTER_BREAKER_THRESHOLD", 3))
        cooldown = int(getattr(settings, "OPENROUTER_BREAKER_COOLDOWN", 120))
        try:
            cache.add(self.FAILURES_KEY, 0, timeout=cooldown * 5)
            failures = cache.incr(self.FAILURES_KEY)
        except Exception:  # noqa: BLE001
            return
        if failures >= threshold:
            try:
                cache.set(self.OPEN_KEY, time.time() + cooldown, timeout=cooldown)
                cache.delete(self.FAILURES_KEY)
            except Exception:  # noqa: BLE001
                return
            logger.warning(
                "OpenRouter failed %s times in a row; using the fallback provider for %ss.",
                failures, cooldown,
            )

    def reset(self) -> None:
        self.record_success()


breaker = CircuitBreaker()


# ---------------------------------------------------------------------------
# SSE parsing
# ---------------------------------------------------------------------------
def iter_sse_events(lines: Iterable[bytes | str]) -> Iterator[dict]:
    """Yield the JSON payload of every ``data:`` line of an SSE stream.

    Comment lines (``: OPENROUTER PROCESSING`` keep-alives), blank lines and
    other fields are skipped; ``data: [DONE]`` ends the stream.  A payload
    that is not JSON is logged and skipped rather than aborting the answer.
    OpenRouter sends one ``data:`` line per event, so each line is an event.
    """
    for raw in lines:
        if raw is None:
            continue
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        if payload == "[DONE]":
            return
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            logger.warning("Skipping a malformed OpenRouter stream event.")
            continue
        if isinstance(event, dict):
            yield event


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def retry_after_seconds(response) -> float | None:
    """Seconds asked for by a ``Retry-After`` header (seconds or HTTP date)."""
    value = (getattr(response, "headers", None) or {}).get("Retry-After")
    if not value:
        return None
    value = str(value).strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    return max(0.0, when.timestamp() - time.time())


def quota_reset_at(response, data) -> float | None:
    """Epoch seconds when a used-up request quota resets, or None.

    OpenRouter reports its request quotas (the free tier allows a fixed number
    of free-model requests per day) in ``X-RateLimit-Remaining`` and
    ``X-RateLimit-Reset`` (epoch milliseconds), as response headers or inside
    ``error.metadata.headers``.
    """
    sources = [getattr(response, "headers", None) or {}]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict) and isinstance(error.get("metadata"), dict):
        sources.append(error["metadata"].get("headers") or {})
    for headers in sources:
        lowered = {str(k).lower(): v for k, v in dict(headers).items()}
        remaining, reset = lowered.get("x-ratelimit-remaining"), lowered.get("x-ratelimit-reset")
        if remaining is None or reset is None:
            continue
        try:
            if int(float(remaining)) > 0:
                continue
            value = float(reset)
        except (TypeError, ValueError):
            continue
        return value / 1000 if value > 1e11 else value
    return None


def _error_message(data) -> str:
    """The human-readable message of an OpenRouter error body."""
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        raw = (error.get("metadata") or {}).get("raw") if isinstance(error.get("metadata"), dict) else None
        if raw and isinstance(raw, str) and len(raw) < 300:
            message = f"{message} ({raw})" if message else raw
        return message[:400] or "unknown error"
    if isinstance(error, str):
        return error[:400]
    return "unknown error"


def _error_status(data, default: int | None) -> int | None:
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        try:
            return int(error.get("code"))
        except (TypeError, ValueError):
            return default
    return default


def _usage(data: dict) -> tuple[int, int, bool]:
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return 0, 0, False
    try:
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        return 0, 0, False
    return tokens_in, tokens_out, bool(tokens_in or tokens_out)


def _content_text(content) -> str:
    """Message content as text (a string, or a list of text parts)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text") or "") for part in content if isinstance(part, dict)
        )
    return ""


def display_name(model: str) -> str:
    """A short label for a model id: ``nvidia/nemotron-3-ultra-550b-a55b:free``
    becomes ``nemotron-3-ultra (free)``."""
    import re

    name = (model or "").strip()
    free = name.endswith(":free") or name == "openrouter/free"
    name = name.split(":", 1)[0].rsplit("/", 1)[-1]
    # Drop parameter-count suffixes such as -550b-a55b or -31b.
    name = re.sub(r"(-\d+(\.\d+)?b)(-a\d+(\.\d+)?b)?(?=$|-)", "", name, flags=re.I)
    return f"{name} (free)" if free and name != "free" else name


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------
class OpenRouterProvider:
    """One configured OpenRouter endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        models: list[str] | None = None,
        *,
        timeout: float | None = None,
        proxy: str | None = None,
    ):
        self.api_key = api_key if api_key is not None else getattr(settings, "OPENROUTER_API_KEY", "")
        configured = models if models is not None else getattr(settings, "OPENROUTER_MODELS", [])
        self.models = [m for m in configured if m][:MAX_FALLBACK_MODELS] or ["openrouter/free"]
        self.timeout = float(timeout or getattr(settings, "OPENROUTER_TIMEOUT", 60.0))
        self.proxy = proxy if proxy is not None else getattr(settings, "AI_HTTP_PROXY", "")
        self.url = getattr(settings, "OPENROUTER_URL", "https://openrouter.ai/api/v1/chat/completions")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    @property
    def primary_model(self) -> str:
        return self.models[0]

    def _after_empty(self, exc: OpenRouterError) -> "OpenRouterProvider | None":
        """The endpoint to ask again after an empty answer, or None.

        Some free models occasionally answer with no text at all, which
        OpenRouter's ``models`` list does not treat as a failure.  The
        question is asked once more without the model that served the empty
        answer (or without the first model when a router such as
        ``openrouter/free`` picked it).
        """
        if exc.empty_from is None:
            return None
        remaining = [m for m in self.models if m != exc.empty_from]
        if remaining == self.models:
            remaining = self.models[1:]
        if not remaining:
            return None
        logger.warning(
            "OpenRouter model %s returned an empty answer; asking %s instead.",
            exc.empty_from or "?", remaining[0],
        )
        retry = OpenRouterProvider(self.api_key, remaining, timeout=self.timeout, proxy=self.proxy)
        retry.url = self.url
        return retry

    # -- request ----------------------------------------------------------
    def _headers(self) -> dict:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": "StudyMate",
        }
        referer = getattr(settings, "OPENROUTER_SITE_URL", "")
        if referer:
            headers["HTTP-Referer"] = referer
        return headers

    def _body(self, messages, *, temperature, max_tokens, json_output, stream) -> dict:
        body: dict = {
            "model": self.models[0],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if len(self.models) > 1:
            body["models"] = list(self.models)
        if json_output:
            body["response_format"] = {"type": "json_object"}
        if stream:
            # Ask for the token usage in the final chunk.
            body["usage"] = {"include": True}
        return body

    def _post(self, body: dict, *, stream: bool):
        """POST with retries; returns a 200 response or raises OpenRouterError."""
        if not self.api_key:
            raise OpenRouterError("OPENROUTER_API_KEY is not configured.")
        retries = int(getattr(settings, "OPENROUTER_MAX_RETRIES", 2))
        max_wait = float(getattr(settings, "OPENROUTER_MAX_RETRY_WAIT", 8.0))
        proxies = {"https": self.proxy, "http": self.proxy} if self.proxy else None

        for attempt in range(retries + 1):
            wait: float | None = None
            try:
                response = requests.post(
                    self.url,
                    headers=self._headers(),
                    json=body,
                    timeout=(15, self.timeout),
                    proxies=proxies,
                    stream=stream,
                )
            except requests.RequestException as exc:
                error = OpenRouterError(
                    f"OpenRouter request failed ({exc.__class__.__name__}).", retryable=True
                )
            else:
                if response.status_code == 200:
                    return response
                error = self._error_from(response, max_wait=max_wait)
                wait = retry_after_seconds(response)
                response.close()

            if not error.retryable or attempt >= retries:
                raise error
            if wait is None:
                wait = (2 ** attempt) + random.uniform(0, 0.5)
            if wait > max_wait:
                logger.warning(
                    "OpenRouter asked to retry after %.0fs (more than %.0fs); giving up.", wait, max_wait
                )
                raise error
            logger.warning(
                "OpenRouter %s (attempt %s/%s); retrying in %.1fs.",
                error.status_code or "network error", attempt + 1, retries + 1, wait,
            )
            time.sleep(wait)
        raise OpenRouterError("OpenRouter request failed.", retryable=True)  # pragma: no cover

    @staticmethod
    def _error_from(response, *, max_wait: float = 8.0) -> OpenRouterError:
        status = response.status_code
        try:
            data = response.json()
        except ValueError:
            data = {}
        message = _error_message(data)
        retryable = status in RETRYABLE_STATUSES
        blocked_until = None
        if status == 429:
            reset = quota_reset_at(response, data)
            if reset is not None and reset - time.time() > max_wait:
                # A used-up quota (e.g. the daily free-model cap): retrying
                # cannot succeed before the reset, so fail over at once.
                retryable, blocked_until = False, reset
        return OpenRouterError(
            f"OpenRouter returned HTTP {status}: {message}",
            retryable=retryable,
            status_code=status,
            blocked_until=blocked_until,
        )

    # -- calls ------------------------------------------------------------
    def complete(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        json_output: bool = False,
    ) -> Completion:
        """One chat completion (asked again once after an empty answer)."""
        options = dict(temperature=temperature, max_tokens=max_tokens, json_output=json_output)
        try:
            return self._complete_once(messages, **options)
        except OpenRouterError as exc:
            retry = self._after_empty(exc)
            if retry is None:
                raise
            return retry._complete_once(messages, **options)

    def _complete_once(self, messages, *, temperature, max_tokens, json_output) -> Completion:
        body = self._body(
            messages, temperature=temperature, max_tokens=max_tokens,
            json_output=json_output, stream=False,
        )
        response = self._post(body, stream=False)
        try:
            data = response.json()
        except ValueError as exc:
            raise OpenRouterError("OpenRouter returned a response that is not JSON.", retryable=True) from exc
        finally:
            response.close()

        if isinstance(data, dict) and data.get("error") and not data.get("choices"):
            status = _error_status(data, None)
            raise OpenRouterError(
                f"OpenRouter error: {_error_message(data)}",
                retryable=status is None or status in RETRYABLE_STATUSES,
                status_code=status,
            )
        choices = data.get("choices") if isinstance(data, dict) else None
        message = (choices[0].get("message") if choices and isinstance(choices[0], dict) else None) or {}
        text = _content_text(message.get("content")).strip()
        if not text:
            raise OpenRouterError(
                "OpenRouter returned an empty answer.", retryable=True,
                empty_from=str(data.get("model") or self.primary_model),
            )
        tokens_in, tokens_out, reported = _usage(data)
        return Completion(
            text=text,
            model=str(data.get("model") or self.primary_model),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            reported=reported,
        )

    def stream(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        result: StreamResult | None = None,
    ) -> Iterator[str]:
        """Yield the answer's text as it arrives.

        ``result`` is filled with the served model and the usage.  A failure
        raises :class:`OpenRouterError` whose ``partial_text`` holds what was
        already yielded.  An empty answer is asked again once.
        """
        result = result if result is not None else StreamResult()
        options = dict(temperature=temperature, max_tokens=max_tokens, result=result)
        try:
            yield from self._stream_once(messages, **options)
        except OpenRouterError as exc:
            retry = self._after_empty(exc)
            if retry is None:
                raise
            result.model = ""
            yield from retry._stream_once(messages, **options)

    def _stream_once(self, messages, *, temperature, max_tokens, result: StreamResult) -> Iterator[str]:
        body = self._body(
            messages, temperature=temperature, max_tokens=max_tokens,
            json_output=False, stream=True,
        )
        response = self._post(body, stream=True)
        produced: list[str] = []
        try:
            for event in iter_sse_events(response.iter_lines()):
                if event.get("error"):
                    status = _error_status(event, None)
                    raise OpenRouterError(
                        f"OpenRouter stream error: {_error_message(event)}",
                        retryable=True,
                        status_code=status,
                        partial_text="".join(produced),
                    )
                if event.get("model"):
                    result.model = str(event["model"])
                tokens_in, tokens_out, reported = _usage(event)
                if reported:
                    result.tokens_in, result.tokens_out, result.reported = tokens_in, tokens_out, True
                for choice in event.get("choices") or []:
                    if not isinstance(choice, dict):
                        continue
                    piece = _content_text((choice.get("delta") or {}).get("content"))
                    if piece:
                        produced.append(piece)
                        yield piece
                    reason = choice.get("finish_reason")
                    if reason == "error":
                        raise OpenRouterError(
                            "OpenRouter stream ended with an error.",
                            retryable=True,
                            partial_text="".join(produced),
                        )
                    if reason:
                        result.finish_reason = str(reason)
        except requests.RequestException as exc:
            raise OpenRouterError(
                f"OpenRouter stream was interrupted ({exc.__class__.__name__}).",
                retryable=True,
                partial_text="".join(produced),
            ) from exc
        finally:
            response.close()
        if not result.model:
            result.model = self.primary_model
        if not produced:
            raise OpenRouterError(
                "OpenRouter streamed an empty answer.", retryable=True, empty_from=result.model,
            )
