"""The AI client.

Every model call of the application goes through :class:`GeminiClient`
(the name is historical: it now fronts several providers).  All calls are
made server-side; the browser never sees an API key.

The client provides:
  * :meth:`GeminiClient.generate` - free-form text generation.
  * :meth:`GeminiClient.generate_structured` - JSON generation validated
    against a Pydantic model (or a raw response schema).
  * :meth:`GeminiClient.generate_stream` - streamed text generation.
  * :meth:`GeminiClient.embed` - text embeddings.
  * :meth:`GeminiClient.transcribe` - speech to text (voice input; Gemini only).
  * :meth:`GeminiClient.read_pdf` - reading scanned PDF pages (Gemini only).

Text providers (``AI_PROVIDER``, default ``auto``): OpenRouter when its key
is set (see :mod:`apps.ai_engine.openrouter`), else Gemini when its key is
set, else the local extractive fallback.  When OpenRouter fails at runtime
the call falls through to Gemini (if it has a key) and then to the local
fallback (when ``AI_FALLBACK_ENABLED``); :attr:`GeminiClient.active_model`
always names the model that actually answered.  Embeddings use Gemini when
it has a key and the local embedder otherwise (OpenRouter has none).
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
from types import SimpleNamespace
from typing import Any, Iterable, Sequence

from django.conf import settings

from apps.core import usage as ai_usage

from . import openrouter as _openrouter
from .exceptions import (
    AIEngineError,
    APIKeyMissingError,
    GeminiError,
    RateLimitError,
    StructuredOutputError,
)

logger = logging.getLogger("studymate.ai")

#: The name reported for an answer that the local fallback provider wrote.
#: The fallback is not a language model, so it must not be recorded as one.
FALLBACK_MODEL_NAME = "local-fallback"

OPENROUTER, GEMINI, LOCAL = "openrouter", "gemini", "local"


#: An API answer that says this model cannot serve now: busy (503 / 504) or out of quota (429).
_UNAVAILABLE_MARKERS = ("503", "unavailable", "overloaded", "high demand", "504", "deadline_exceeded",
                        "deadline expired", "429", "resource_exhausted", "rate limit", "quota")


#: A model that answered "out of quota" (429) or "high demand" (503) is skipped for a while, so the
#: next questions go straight to the next model instead of waiting for two failed attempts each
#: (live QA run: with the main model's daily quota used up, every question spent its first
#: seconds on it - and the sentence check and follow-up rewrite of each answer did too).
QUOTA_REST_SECONDS = 120
BUSY_REST_SECONDS = 20
_REST_KEY = "gemini:resting:{model}"


def _rest_seconds(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("429", "resource_exhausted", "rate limit", "quota")):
        return QUOTA_REST_SECONDS
    return BUSY_REST_SECONDS


def _resting(model: str) -> bool:
    if not getattr(settings, "GEMINI_MODEL_REST", False):
        return False
    try:
        from django.core.cache import cache

        return bool(cache.get(_REST_KEY.format(model=model)))
    except Exception:  # noqa: BLE001 - a cache outage only means no skipping
        return False


def _rest(model: str, seconds: int) -> None:
    if not getattr(settings, "GEMINI_MODEL_REST", False):
        return
    try:
        from django.core.cache import cache

        cache.set(_REST_KEY.format(model=model), 1, seconds)
        logger.info("Gemini: skipping %s for %d s (busy or out of quota).", model, seconds)
    except Exception:  # noqa: BLE001
        pass


def _model_unavailable(exc: Exception) -> bool:
    """True when another Gemini model may serve: this one is busy or out of its quota.

    Not for the call's own deadline (the student has already waited for it),
    a refused request or a blocked network.
    """
    message = str(exc).lower()
    if " timed out:" in message:
        return False
    return any(marker in message for marker in _UNAVAILABLE_MARKERS)


def _fallback_forced() -> bool:
    """``AI_FORCE_FALLBACK`` diagnostic switch (needs ``AI_FALLBACK_ENABLED``)."""
    return bool(settings.AI_FALLBACK_ENABLED) and os.getenv(
        "AI_FORCE_FALLBACK", ""
    ).strip().lower() in {"1", "true", "yes"}


def configured_provider(gemini_key: str | None = None) -> str:
    """The text provider meant to answer: ``openrouter``, ``gemini`` or ``local``.

    ``AI_PROVIDER=auto`` (default) prefers OpenRouter, then Gemini, then the
    local fallback.  A provider named explicitly but missing its key is
    resolved as ``auto``.  With no key and the fallback disabled the answer
    is ``gemini``, whose calls then fail with a clear "key missing" error.
    """
    if _fallback_forced():
        return LOCAL
    choice = getattr(settings, "AI_PROVIDER", "auto") or "auto"
    has_openrouter = bool(getattr(settings, "OPENROUTER_API_KEY", ""))
    has_gemini = bool(settings.GEMINI_API_KEY if gemini_key is None else gemini_key)
    if choice == LOCAL:
        return LOCAL
    if choice == GEMINI and has_gemini:
        return GEMINI
    if has_openrouter:
        return OPENROUTER
    if has_gemini:
        return GEMINI
    return LOCAL if settings.AI_FALLBACK_ENABLED else GEMINI


def provider_status() -> dict:
    """What will answer the next question, for the UI badge and health checks."""
    client = GeminiClient()
    provider = client.provider
    model = client.active_model
    offline = provider == LOCAL
    if offline:
        label = ""
    elif provider == OPENROUTER:
        label = _openrouter.display_name(model)
    else:
        label = model.removeprefix("models/")
    return {
        "provider": "fallback" if offline else provider,
        "configured": configured_provider(),
        "model": model,
        "label": label,
        "offline": offline,
        "breaker_open": _openrouter.breaker.is_open(),
        # Set while OpenRouter is skipped (a used-up quota or repeated
        # failures): when it is tried again, as an ISO timestamp.
        "quota_reset_at": _iso_or_none(_openrouter.breaker.open_until()),
        "embeddings": "local" if client.embeddings_use_fallback else "gemini",
    }

def _iso_or_none(epoch: float | None) -> str | None:
    if not epoch:
        return None
    from datetime import datetime, timezone as _tz

    return datetime.fromtimestamp(epoch, tz=_tz.utc).isoformat()


#: Error substrings that indicate a transient failure worth retrying.
_RETRYABLE_MARKERS = (
    "rate limit",
    "rate_limit",
    "resource_exhausted",
    "resource exhausted",
    "unavailable",
    "deadline",
    "timeout",
    "overloaded",
    "internal error",
    "503",
    "429",
    "500",
    # Dropped connections (frequent through a proxy such as Tor).
    "peer closed connection",
    "server disconnected",
    "connection reset",
    "connection aborted",
    "remoteprotocolerror",
    "incomplete chunked read",
)

#: Dropped connections: through a SOCKS proxy (Tor) the retry gets a new circuit.
_DROPPED_MARKERS = (
    "peer closed connection",
    "server disconnected",
    "connection reset",
    "connection aborted",
    "incomplete chunked read",
)

#: Error substrings meaning the direct path has no internet at all (a machine
#: that reaches out only through Tor), after a switch to the direct connection.
_NO_ROUTE_MARKERS = (
    "network is unreachable",
    "no route to host",
    "name or service not known",
    "temporary failure in name resolution",
    "nodename nor servname",
    "getaddrinfo failed",
    "connection refused",
    "connecterror",
    "connect timeout",
    "connecttimeout",
)

#: Error substrings that indicate the request was rejected for content reasons.
_CONTENT_MARKERS = (
    "safety",
    "blocked",
    "prohibited_content",
    "recitation",
)


class GeminiClient:
    """Thin, retrying wrapper around ``google.genai``.

    The underlying client is created lazily and reused, because constructing it
    is comparatively expensive and it is safe to share across threads.
    """

    _client = None
    _client_lock = threading.Lock()

    def __init__(
        self,
        api_key: str | None = None,
        text_model: str | None = None,
        embed_model: str | None = None,
    ):
        self.api_key = api_key if api_key is not None else settings.GEMINI_API_KEY
        self.text_model = text_model or settings.GEMINI_TEXT_MODEL
        self.embed_model = embed_model or settings.GEMINI_EMBED_MODEL
        #: The provider and model that served the latest text call.
        self.last_provider: str | None = None
        self.last_model: str | None = None
        #: True when the latest stream broke off and only part was kept.
        self.last_stream_truncated = False
        #: Why the last Gemini stream ended ("STOP", "MAX_TOKENS", ...; "" before any).
        self.last_finish_reason = ""

    # -- client ---------------------------------------------------------
    #: Bumped to ask a SOCKS proxy (Tor) for a new circuit; see _new_circuit().
    _circuit = 0
    #: time.monotonic() until which calls bypass AI_HTTP_PROXY: Google blocked
    #: every circuit and the direct connection answered (see _go_direct()).
    _direct_until = 0.0
    #: The proxy the shared client was built with ("" = direct).
    _client_proxy = ""

    @classmethod
    def _bypassing_proxy(cls) -> bool:
        return bool(cls._direct_until) and time.monotonic() < cls._direct_until

    @classmethod
    def _go_direct(cls) -> bool:
        """Use the direct connection for ``AI_PROXY_DIRECT_MINUTES``; False when not possible.

        Seen live: Google blocked ten Tor exits in a row while the machine's
        own connection reached Gemini, and every tutor answer failed.
        """
        minutes = float(getattr(settings, "AI_PROXY_DIRECT_MINUTES", 0) or 0)
        if minutes <= 0 or not (getattr(settings, "AI_HTTP_PROXY", "") or "") or cls._bypassing_proxy():
            return False
        with cls._client_lock:
            cls._direct_until = time.monotonic() + minutes * 60
            cls._client = None
        return True

    @classmethod
    def _back_to_proxy(cls) -> None:
        with cls._client_lock:
            cls._direct_until = 0.0
            cls._client = None

    @staticmethod
    def _is_no_route(exc: Exception) -> bool:
        """The direct path has no internet (a machine that only reaches out through Tor)."""
        message = str(exc).lower()
        return any(marker in message for marker in _NO_ROUTE_MARKERS)

    @classmethod
    def _proxy_url(cls) -> str:
        """AI_HTTP_PROXY, with per-circuit SOCKS credentials after a rotation.

        Tor puts streams with different SOCKS credentials on different
        circuits (IsolateSOCKSAuth, on by default), so new credentials mean a
        new exit node. "" while the proxy is bypassed (see _go_direct()).
        """
        proxy = getattr(settings, "AI_HTTP_PROXY", "") or ""
        if proxy and cls._bypassing_proxy():
            return ""
        if not cls._circuit or not proxy.lower().startswith("socks") or "@" in proxy:
            return proxy
        scheme, rest = proxy.split("://", 1)
        return f"{scheme}://studymate{cls._circuit}:circuit@{rest}"

    @classmethod
    def _can_rotate_circuit(cls) -> bool:
        proxy = getattr(settings, "AI_HTTP_PROXY", "") or ""
        return bool(
            getattr(settings, "AI_PROXY_ROTATE_ON_BLOCK", False)
            and proxy.lower().startswith("socks")
            and "@" not in proxy
        )

    @classmethod
    def _new_circuit(cls) -> None:
        with cls._client_lock:
            cls._circuit = (cls._circuit % 10_000) + 1
            cls._client = None

    @staticmethod
    def _is_network_block(exc: Exception) -> bool:
        """The network path, not the request, is refused - e.g. a Tor exit node:
        Google's front end answering an HTML 403 page (not the API's JSON
        error), or the API refusing the exit's country ("User location is not
        supported")."""
        message = str(exc)
        if "user location is not supported" in message.lower():
            return True
        return "403" in message and (
            "<!DOCTYPE html" in message or "does not have permission to get URL" in message
        )

    @classmethod
    def _get_client(cls):
        """Return a process-wide shared ``genai.Client``."""
        if cls._client is not None and cls._client_proxy == cls._proxy_url():
            return cls._client

        with cls._client_lock:
            if cls._client is not None and cls._client_proxy != cls._proxy_url():
                cls._client = None  # the direct bypass started or ended
            if cls._client is None:
                api_key = settings.GEMINI_API_KEY
                if not api_key:
                    raise APIKeyMissingError(
                        "GEMINI_API_KEY is not configured. Set it in your .env file."
                    )
                from google import genai

                from google.genai import types

                kwargs = {"api_key": api_key}
                options: dict[str, Any] = {}
                timeout = float(getattr(settings, "GEMINI_REQUEST_TIMEOUT", 0) or 0)
                if timeout > 0:
                    options["timeout"] = int(timeout * 1000)  # milliseconds
                proxy = cls._proxy_url()
                if proxy:
                    # Outbound AI traffic through a proxy (e.g. Tor on a
                    # machine without direct internet); SOCKS needs socksio.
                    options["client_args"] = {"proxy": proxy}
                    options["async_client_args"] = {"proxy": proxy}
                if options:
                    kwargs["http_options"] = types.HttpOptions(**options)
                cls._client = genai.Client(**kwargs)
                cls._client_proxy = proxy
        return cls._client

    @property
    def is_configured(self) -> bool:
        """True when a real model provider (OpenRouter or Gemini) is available."""
        return bool(self.api_key) or bool(getattr(settings, "OPENROUTER_API_KEY", ""))

    def _text_chain(self) -> list[str]:
        """The providers a text call tries, in order.

        A failing provider falls through to the next one at runtime:
        OpenRouter -> Gemini -> local, or Gemini -> local (when the local
        fallback is enabled). While its circuit breaker is open OpenRouter
        is skipped.
        """
        primary = configured_provider(self.api_key)
        if primary == GEMINI:
            # A Gemini outage, quota or network block falls back to the local
            # provider instead of reaching the student as an error.
            return [GEMINI, LOCAL] if settings.AI_FALLBACK_ENABLED else [GEMINI]
        if primary != OPENROUTER:
            return [primary]
        chain: list[str] = []
        if not _openrouter.breaker.is_open():
            chain.append(OPENROUTER)
        if self.api_key:
            chain.append(GEMINI)
        if settings.AI_FALLBACK_ENABLED:
            chain.append(LOCAL)
        return chain or [OPENROUTER]

    @property
    def provider(self) -> str:
        """The provider the next text call will try first."""
        return self._text_chain()[0]

    @property
    def use_fallback(self) -> bool:
        """True when the local fallback provider writes (or wrote) the text.

        Before any call this is the prediction for the next call; after a
        call it is what actually happened, so a request that fell back from
        OpenRouter to the local provider is treated as a fallback answer.
        """
        if self.last_provider is not None:
            return self.last_provider == LOCAL
        return self.provider == LOCAL

    @property
    def embeddings_use_fallback(self) -> bool:
        """True when embeddings come from the local embedder.

        OpenRouter has no embeddings endpoint, so a setup with an OpenRouter
        key and no Gemini key embeds locally, also in production.
        """
        if configured_provider(self.api_key) == LOCAL:
            return True
        if getattr(settings, "AI_EMBEDDINGS", "auto") == "local":
            # Pinned: the index was built with the local embedder.
            return True
        if self.api_key:
            return False
        return bool(settings.AI_FALLBACK_ENABLED or getattr(settings, "OPENROUTER_API_KEY", ""))

    @property
    def active_model(self) -> str:
        """The name of the model that will actually produce (or produced) the answer.

        The local fallback provider is not a language model - it quotes the
        retrieved passages.  Reporting a model name while it is answering
        would misdescribe where the answer came from, so the fallback reports
        its own name instead.  After a call, the model that served it.
        """
        if self.last_model:
            return self.last_model
        provider = self.provider
        if provider == LOCAL:
            return FALLBACK_MODEL_NAME
        if provider == OPENROUTER:
            return _openrouter.OpenRouterProvider().primary_model
        return self.text_model

    def _served(self, provider: str, model: str) -> None:
        self.last_provider = provider
        self.last_model = model

    @staticmethod
    def _log_fallthrough(provider: str, following: str, exc: Exception) -> None:
        logger.warning("AI provider %s failed (%s); falling back to %s.", provider, exc, following)

    # -- helpers --------------------------------------------------------
    def _gemini_models(self, model: str | None = None) -> list[str]:
        """The Gemini models to try, in order: the requested one, then ``GEMINI_FALLBACK_MODELS``."""
        chain = [model or self.text_model]
        for name in getattr(settings, "GEMINI_FALLBACK_MODELS", None) or []:
            if name and name not in chain:
                chain.append(name)
        if len(chain) > 1:
            # Models resting after a 429/503 are skipped - unless every model is resting.
            awake = [name for name in chain if not _resting(name)]
            return awake or chain
        return chain

    def _on_gemini_models(self, model: str | None, description: str, call):
        """``(served_model, result)`` of ``call(model_name, max_attempts)`` on the first model that serves.

        A model that is overloaded (503 "high demand") or out of its free quota
        (429) is not down: another model has its own capacity and quota. So
        such a failure moves on to the next model of :meth:`_gemini_models`
        after two attempts instead of four; any other failure (and the last
        model's) is raised as before.
        """
        models = self._gemini_models(model)
        for index, name in enumerate(models):
            last = index == len(models) - 1
            try:
                return name, call(name, 4 if last else 2)
            except AIEngineError as exc:
                if last or not _model_unavailable(exc):
                    raise
                _rest(name, _rest_seconds(exc))
                logger.warning("%s: %s is busy or out of quota (%s); trying %s.",
                               description, name, str(exc)[:160], models[index + 1])
        raise GeminiError("No Gemini model is available.")  # pragma: no cover - the loop returns or raises

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        message = str(exc).lower()
        if any(marker in message for marker in _CONTENT_MARKERS):
            return False
        return any(marker in message for marker in _RETRYABLE_MARKERS)

    def _call_with_retries(self, func, *, description: str, max_attempts: int = 4, deadline: float | None = None):
        """Run ``func`` with exponential backoff on transient failures.

        ``deadline`` (seconds, 0 = none) defaults to ``GEMINI_CALL_DEADLINE``.
        """
        last_exc: Exception | None = None

        rotations_left = (
            int(getattr(settings, "AI_PROXY_MAX_ROTATIONS", 8))
            if self._can_rotate_circuit() and not self._bypassing_proxy() else 0
        )
        # After this many blocked circuits the direct connection is tried (when allowed).
        rotations_total = rotations_left
        direct_after = min(rotations_total, max(0, int(getattr(settings, "AI_PROXY_DIRECT_AFTER", 3))))
        if deadline is None:
            deadline = float(getattr(settings, "GEMINI_CALL_DEADLINE", 0) or 0)
        started = time.monotonic()
        attempt = 0
        went_direct = went_back = False
        while attempt < max_attempts:
            try:
                return func()
            except Exception as exc:  # noqa: BLE001 - re-raised below
                last_exc = exc
                message = str(exc).lower()

                if deadline and time.monotonic() - started >= deadline:
                    # Past the deadline: give up (the caller falls back to
                    # the local provider) instead of keeping a student waiting.
                    logger.warning("%s: no answer within %.0fs (%s); giving up.", description, deadline, exc)
                    raise GeminiError(f"{description} timed out: {exc}", retryable=True) from exc

                if self._bypassing_proxy() and self._is_no_route(exc) and not went_back:
                    # The direct path has no internet after all: back to the proxy.
                    went_back = True
                    logger.warning("%s: no direct connection (%s); back to the proxy.", description, exc)
                    self._back_to_proxy()
                    continue

                blocked = self._is_network_block(exc) or any(marker in message for marker in _DROPPED_MARKERS)
                if (blocked and (rotations_left <= 0 or rotations_total - rotations_left >= direct_after)
                        and not went_direct and self._proxy_url()
                        and (self._is_network_block(exc) or self._can_rotate_circuit()) and self._go_direct()):
                    # Circuit after circuit refused: try the machine's own connection.
                    went_direct = True
                    logger.warning("%s: %s proxy circuits blocked; using the direct connection for %.0f min.",
                                   description, rotations_total - rotations_left + 1,
                                   float(getattr(settings, "AI_PROXY_DIRECT_MINUTES", 0) or 0))
                    continue

                if rotations_left > 0 and self._is_network_block(exc):
                    # Not the API's answer: the exit node is blocked. A new
                    # circuit is not a retry of the request, so it has its
                    # own budget.
                    rotations_left -= 1
                    logger.warning("%s: blocked at the network; trying a new proxy circuit (%s left).",
                                   description, rotations_left)
                    self._new_circuit()
                    continue

                if rotations_left > 0 and any(marker in message for marker in _DROPPED_MARKERS):
                    # Through Tor a cut-off response is nearly always the exit's
                    # 403 page cut short ("received 1116 bytes, expected 1633"):
                    # a blocked exit as well, so a new circuit and not one of the
                    # attempts. Bounded by the rotations and the call deadline.
                    rotations_left -= 1
                    logger.warning("%s: response cut off at the network; trying a new proxy circuit (%s left).",
                                   description, rotations_left)
                    self._new_circuit()
                    continue

                if (
                    "429" in message
                    or "rate limit" in message
                    or "rate_limit" in message
                    or "resource_exhausted" in message
                ):
                    logger.warning("%s: rate limited (attempt %s/%s)", description, attempt + 1, max_attempts)
                    if attempt == max_attempts - 1:
                        raise RateLimitError(
                            "The Gemini API rate limit was reached. Please try again shortly.",
                            retryable=True,
                            status_code=429,
                        ) from exc
                elif not self._is_retryable(exc):
                    logger.warning("%s: non-retryable error: %s", description, exc)
                    raise GeminiError(f"{description} failed: {exc}") from exc
                else:
                    logger.warning(
                        "%s: transient error (attempt %s/%s): %s",
                        description, attempt + 1, max_attempts, exc,
                    )

                # Exponential backoff with jitter.
                delay = (2**attempt) + random.uniform(0, 0.75)
                time.sleep(delay)
                attempt += 1

        # Every attempt failed with a transient error, so the caller is
        # told that the failure is worth another try: the Celery task
        # uses this to put the job back on the queue.
        raise GeminiError(
            f"{description} failed after {max_attempts} attempts: {last_exc}",
            retryable=True,
        ) from last_exc

    # -- text generation ------------------------------------------------
    def generate_with_usage(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.4,
        max_output_tokens: int = 4096,
        model: str | None = None,
        json_output: bool = False,
    ) -> tuple[str, int, int]:
        """Like generate(), but also returns (prompt_tokens, response_tokens)."""
        chain = self._text_chain()
        for position, provider in enumerate(chain):
            try:
                if provider == LOCAL:
                    text = self._fallback_generate(prompt, system_instruction)
                    self._note_fallback("generate", prompt, system_instruction, text)
                    self._served(LOCAL, FALLBACK_MODEL_NAME)
                    return text, 0, 0
                if provider == OPENROUTER:
                    completion = self._openrouter_complete(
                        prompt, system_instruction, operation="generate",
                        temperature=temperature, max_tokens=max_output_tokens,
                        json_output=json_output, model=model,
                    )
                    return completion.text, completion.tokens_in, completion.tokens_out
                served, result = self._on_gemini_models(
                    model, "Gemini text generation",
                    lambda name, attempts: self._gemini_generate_with_usage(
                        prompt, system_instruction=system_instruction, temperature=temperature,
                        max_output_tokens=max_output_tokens, model=name, json_output=json_output,
                        max_attempts=attempts,
                    ),
                )
                self._served(GEMINI, served)
                return result
            except AIEngineError as exc:
                if position == len(chain) - 1:
                    raise
                self._log_fallthrough(provider, chain[position + 1], exc)
        raise GeminiError("No AI provider is available.")  # pragma: no cover - chain is never empty

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.4,
        max_output_tokens: int = 4096,
        model: str | None = None,
        json_output: bool = False,
    ) -> str:
        """Generate a text response.

        Args:
            prompt: the user prompt.
            system_instruction: optional system-level guidance.
            temperature: sampling temperature; low values keep answers
                faithful to the retrieved material.
            max_output_tokens: cap on the response size.
            model: override the configured text model.
            json_output: ask the model for a JSON response.

        Returns:
            The response text.
        """
        text, _tokens_in, _tokens_out = self.generate_with_usage(
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            model=model,
            json_output=json_output,
        )
        return text

    def _gemini_generate_with_usage(
        self,
        prompt: str,
        *,
        system_instruction: str | None,
        temperature: float,
        max_output_tokens: int,
        model: str | None,
        json_output: bool,
        max_attempts: int = 4,
    ) -> tuple[str, int, int]:
        from google.genai import types

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if json_output:
            config_kwargs["response_mime_type"] = "application/json"

        def _call():
            client = self._get_client()
            response = client.models.generate_content(
                model=model or self.text_model,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            text = self._extract_text(response)
            prompt_tokens, response_tokens = self._note_response(
                "generate", model or self.text_model, response,
                prompt, system_instruction, text,
            )
            return text, prompt_tokens, response_tokens

        return self._call_with_retries(_call, description="Gemini text generation", max_attempts=max_attempts)

    def generate_stream(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.4,
        max_output_tokens: int = 4096,
        model: str | None = None,
        json_output: bool = False,
    ):
        """Yield text chunks as they are produced by the model.

        An OpenRouter stream that fails before its first token falls back to
        the next provider.  One that fails after some text keeps that text:
        the student already saw it, so it is not thrown away;
        :attr:`last_stream_truncated` tells the caller.
        """
        self.last_stream_truncated = False
        chain = self._text_chain()
        for position, provider in enumerate(chain):
            if provider == LOCAL:
                text = self._fallback_generate(prompt, system_instruction)
                self._note_fallback("generate_stream", prompt, system_instruction, text)
                self._served(LOCAL, FALLBACK_MODEL_NAME)
                for part in re.findall(r"\S+\s*", text or ""):
                    yield part
                return
            if provider == GEMINI:
                self._served(GEMINI, model or self.text_model)
                options = {
                    "system_instruction": system_instruction, "temperature": temperature,
                    "max_output_tokens": max_output_tokens, "model": model, "json_output": json_output,
                }
                try:
                    # Retried like every other call (new Tor circuit on a blocked
                    # exit, backoff on transient errors, the call deadline): the
                    # request goes out when the stream is first read. A busy
                    # model hands over to the next of GEMINI_FALLBACK_MODELS.
                    served, (stream, first) = self._on_gemini_models(
                        model, "Gemini streaming",
                        lambda name, attempts: self._call_with_retries(
                            lambda: self._open_gemini_stream(prompt, **{**options, "model": name}),
                            description="Gemini streaming", max_attempts=attempts,
                        ),
                    )
                    self._served(GEMINI, served)
                except AIEngineError as exc:
                    if position == len(chain) - 1:
                        raise
                    self._log_fallthrough(provider, chain[position + 1], exc)
                    continue
                if first is None:
                    return
                yield first
                try:
                    yield from stream
                except Exception as exc:  # noqa: BLE001 - the SDK raises its own error types mid-stream
                    # Keep the partial answer rather than mixing two providers.
                    logger.warning("Gemini stream broke off (%s); keeping the partial answer.", exc)
                    self.last_stream_truncated = True
                return

            backend = self._openrouter_backend(model)
            result = _openrouter.StreamResult()
            produced: list[str] = []
            failure: _openrouter.OpenRouterError | None = None
            try:
                for piece in backend.stream(
                    _chat_messages(prompt, system_instruction),
                    temperature=temperature,
                    max_tokens=max_output_tokens,
                    result=result,
                ):
                    produced.append(piece)
                    yield piece
            except _openrouter.OpenRouterError as exc:
                failure = exc
            finally:
                # Recorded even when the client disconnects mid-stream: the
                # tokens generated so far were produced all the same.
                if produced:
                    self._note_openrouter(
                        "generate_stream", result.model or backend.primary_model,
                        result.tokens_in, result.tokens_out, result.reported,
                        prompt, system_instruction, "".join(produced),
                    )
                    self._served(OPENROUTER, result.model or backend.primary_model)

            if failure is None:
                _openrouter.breaker.record_success()
                return
            if failure.counts_as_outage:
                _openrouter.breaker.record_failure(failure.blocked_until)
            if produced:
                logger.warning(
                    "OpenRouter stream broke off after %s characters (%s); keeping the partial answer.",
                    len("".join(produced)), failure,
                )
                self.last_stream_truncated = True
                return
            if position == len(chain) - 1:
                raise failure
            self._log_fallthrough(provider, chain[position + 1], failure)

    def can_read_files(self) -> bool:
        """Can the model read a file itself (a PDF or a photo)? Only Gemini can, and not in offline mode."""
        return bool(self.api_key) and GEMINI in self._text_chain()

    def generate_stream_from_file(
        self,
        data: bytes,
        mime_type: str,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int = 16384,
    ):
        """Yield the model's answer about a file it reads itself, as it is written.

        For a question paper the student asks the tutor to solve: the model
        reads the pages as they look (layout, formulas, Bangla), which a PDF's
        text layer often garbles. Gemini only - there is no local version of
        reading a file - so without one this raises :class:`APIKeyMissingError`
        on the first iteration; a busy model hands over to the next of
        ``GEMINI_FALLBACK_MODELS``. :attr:`last_finish_reason` is ``"MAX_TOKENS"``
        when the answer was cut at ``max_output_tokens``.
        """
        return self.stream_gemini(prompt, files=[(data, mime_type)], system_instruction=system_instruction,
                                  temperature=temperature, max_output_tokens=max_output_tokens)

    def stream_gemini(
        self,
        prompt: str,
        *,
        files: list[tuple[bytes, str]] | None = None,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int = 16384,
        model: str | None = None,
    ):
        """Yield a Gemini answer as it is written - Gemini only, never the local fallback.

        For answers the quoting fallback cannot give (solving a paper): the caller
        gets :class:`APIKeyMissingError` (offline mode, no key) or the
        :class:`AIEngineError` of the last model tried, on the first iteration.
        """
        if not self.can_read_files():
            raise APIKeyMissingError("This answer needs the Gemini model, which is not configured.")
        self.last_stream_truncated = False
        options = {
            "system_instruction": system_instruction, "temperature": temperature,
            "max_output_tokens": max_output_tokens, "json_output": False, "files": files,
        }
        served, (stream, first) = self._on_gemini_models(
            model, "Gemini reading a file" if files else "Gemini streaming",
            lambda name, attempts: self._call_with_retries(
                lambda: self._open_gemini_stream(prompt, model=name, **options),
                description="Gemini reading a file" if files else "Gemini streaming", max_attempts=attempts,
            ),
        )
        self._served(GEMINI, served)
        if first is None:
            return
        yield first
        try:
            yield from stream
        except Exception as exc:  # noqa: BLE001 - the SDK raises its own error types mid-stream
            logger.warning("Gemini file stream broke off (%s); keeping the partial answer.", exc)
            self.last_stream_truncated = True

    def _open_gemini_stream(self, prompt: str, **options):
        """Start a Gemini stream and read its first piece: ``(stream, first)``.

        The SDK sends the request on the first iteration, so a refused request
        (an HTML 403 from a blocked Tor exit, a 503) surfaces here, where
        :meth:`_call_with_retries` can retry it, instead of in the middle of
        the caller's loop. ``first`` is None for an empty answer.
        """
        stream = self._gemini_stream(prompt, **options)
        try:
            return stream, next(stream)
        except StopIteration:
            return stream, None

    def _gemini_stream(
        self,
        prompt: str,
        *,
        system_instruction: str | None,
        temperature: float,
        max_output_tokens: int,
        model: str | None,
        json_output: bool,
        files: list[tuple[bytes, str]] | None = None,
    ):
        from google.genai import types

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if json_output:
            config_kwargs["response_mime_type"] = "application/json"

        contents: Any = prompt
        if files:
            contents = [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in files] + [prompt]
        client = self._get_client()
        stream = client.models.generate_content_stream(
            model=model or self.text_model,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        produced: list[str] = []
        usage_metadata = None
        self.last_finish_reason = ""
        try:
            for chunk in stream:
                # The usage arrives with the final chunk(s); keep the latest.
                usage_metadata = getattr(chunk, "usage_metadata", None) or usage_metadata
                for candidate in getattr(chunk, "candidates", None) or []:
                    reason = getattr(candidate, "finish_reason", None)
                    if reason:  # "MAX_TOKENS" = the answer was cut at max_output_tokens
                        self.last_finish_reason = str(getattr(reason, "name", reason))
                text = getattr(chunk, "text", None)
                if not text:
                    candidates = getattr(chunk, "candidates", None) or []
                    for candidate in candidates:
                        parts = getattr(getattr(candidate, "content", None), "parts", None) or []
                        text = "".join(getattr(part, "text", "") or "" for part in parts)
                        if text:
                            break
                if text:
                    produced.append(text)
                    yield text
        finally:
            # Recorded even when the client disconnects mid-stream: the
            # tokens generated so far are billed all the same.
            self._note_response(
                "read_file_stream" if files else "generate_stream", model or self.text_model,
                SimpleNamespace(usage_metadata=usage_metadata),
                prompt, system_instruction, "".join(produced),
            )

    # -- OpenRouter -----------------------------------------------------
    @staticmethod
    def _openrouter_backend(model: str | None = None) -> "_openrouter.OpenRouterProvider":
        """The OpenRouter endpoint; an explicit OpenRouter model id goes first."""
        backend = _openrouter.OpenRouterProvider()
        if model and "/" in model and not model.startswith("models/"):
            backend.models = [model] + [m for m in backend.models if m != model]
            backend.models = backend.models[: _openrouter.MAX_FALLBACK_MODELS]
        return backend

    def _openrouter_complete(
        self,
        prompt: str,
        system_instruction: str | None,
        *,
        operation: str,
        temperature: float,
        max_tokens: int,
        json_output: bool = False,
        model: str | None = None,
    ) -> "_openrouter.Completion":
        backend = self._openrouter_backend(model)
        try:
            completion = backend.complete(
                _chat_messages(prompt, system_instruction),
                temperature=temperature,
                max_tokens=max_tokens,
                json_output=json_output,
            )
        except _openrouter.OpenRouterError as exc:
            if exc.counts_as_outage:
                _openrouter.breaker.record_failure(exc.blocked_until)
            raise
        _openrouter.breaker.record_success()
        tokens_in, tokens_out = self._note_openrouter(
            operation, completion.model, completion.tokens_in, completion.tokens_out,
            completion.reported, prompt, system_instruction, completion.text,
        )
        completion.tokens_in, completion.tokens_out = tokens_in, tokens_out
        self._served(OPENROUTER, completion.model)
        return completion

    @staticmethod
    def _note_openrouter(
        operation, model, tokens_in, tokens_out, reported, prompt, system_instruction, text
    ) -> tuple[int, int]:
        """Report an OpenRouter call with the served model and its usage."""
        if not reported:
            tokens_in = ai_usage.estimate_tokens([prompt or "", system_instruction or ""])
            tokens_out = ai_usage.estimate_tokens(text or "")
        ai_usage.note_model_call(operation, model, tokens_in, tokens_out, estimated=not reported)
        return tokens_in, tokens_out

    def _fallback_generate(self, prompt: str, system_instruction: str | None = None) -> str:
        """Produce an extractive answer using the local fallback provider.

        The prompt is parsed back into its context block and question so the
        fallback can quote the retrieved passages with their citations.  A
        tutor in hint mode gets hints and guiding questions instead.
        """
        from .dev_provider import extractive_answer, extractive_hint, quoted_web_results
        from .prompts import HINT_MODE_MARKER, WEB_SEARCH_SYSTEM

        contexts = _extract_contexts_from_prompt(prompt)
        question = _extract_question_from_prompt(prompt)
        if system_instruction and system_instruction.startswith(WEB_SEARCH_SYSTEM[:60]):
            # Web results are not "passages in your material": list them, honestly unsummarised.
            return quoted_web_results(question, contexts)
        if system_instruction and HINT_MODE_MARKER in system_instruction:
            return extractive_hint(question, contexts)
        return extractive_answer(question, contexts)

    # -- usage accounting -----------------------------------------------
    @staticmethod
    def _note_response(operation, model, response, prompt, system_instruction, text):
        """Report a model call, from the API's usage metadata when present.

        Returns:
            ``(tokens_in, tokens_out)`` as recorded.
        """
        reported = _reported_tokens(getattr(response, "usage_metadata", None))
        if reported is not None:
            tokens_in, tokens_out = reported
        else:
            tokens_in = ai_usage.estimate_tokens([prompt or "", system_instruction or ""])
            tokens_out = ai_usage.estimate_tokens(text or "")
        ai_usage.note_model_call(
            operation, model, tokens_in, tokens_out, estimated=reported is None
        )
        return tokens_in, tokens_out

    @staticmethod
    def _note_fallback(operation, prompt, system_instruction, text) -> None:
        """Report a call answered by the local fallback (which costs nothing)."""
        ai_usage.note_model_call(
            operation,
            FALLBACK_MODEL_NAME,
            ai_usage.estimate_tokens([prompt or "", system_instruction or ""]),
            ai_usage.estimate_tokens(text or ""),
            estimated=True,
        )

    @staticmethod
    def _extract_text(response) -> str:
        """Pull the text out of a generate-content response.

        The SDK returns ``text`` directly in the common case, but blocks the
        response when a candidate is filtered for safety, which surfaces as a
        missing attribute rather than an exception.
        """
        text = getattr(response, "text", None)
        if text:
            return text.strip()

        candidates = getattr(response, "candidates", None) or []
        for candidate in candidates:
            parts = getattr(getattr(candidate, "content", None), "parts", None) or []
            collected = "".join(getattr(part, "text", "") or "" for part in parts)
            if collected.strip():
                return collected.strip()

        raise GeminiError("The model returned an empty response.")

    # -- speech to text (voice input) -------------------------------------
    def transcribe(self, audio: bytes, mime_type: str, language: str = "auto") -> str:
        """A verbatim transcript of a short recording (Gemini audio understanding).

        Only Gemini listens: the local fallback (and OpenRouter's free text
        models) have no speech model, so with ``AI_PROVIDER=local`` or
        without a Gemini key this raises
        :class:`~apps.ai_engine.transcription.TranscriptionUnavailable`
        (``reason="offline"``) and the browser falls back to its own speech
        recognition.  A call that still fails after the usual retries and
        deadline raises it with ``reason="unavailable"``.  The call is
        reported for usage accounting like every other model call.

        Returns:
            The transcript, or ``""`` when the recording holds no speech.
        """
        from .transcription import TranscriptionUnavailable, clean_transcript, transcription_prompt

        if not self.api_key or configured_provider(self.api_key) == LOCAL:
            raise TranscriptionUnavailable(
                "Voice transcription needs the Gemini model; the local provider has no model for speech.",
                reason="offline",
            )
        from google.genai import types

        model = self.text_model
        prompt = transcription_prompt(language)

        def _call():
            response = self._get_client().models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=audio, mime_type=mime_type), prompt],
                config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=2048),
            )
            try:
                text = self._extract_text(response)
            except GeminiError:  # nothing came back: no speech to write down
                text = ""
            self._note_response("transcribe", model, response, prompt, None, text)
            return text

        try:
            raw = self._call_with_retries(_call, description="Gemini transcription")
        except AIEngineError as exc:
            raise TranscriptionUnavailable(f"Transcription failed: {exc}", reason="unavailable") from exc
        self._served(GEMINI, model)
        return clean_transcript(raw)

    # -- reading PDF pages (scanned documents) ----------------------------
    def read_pdf(self, data: bytes, prompt: str, **options) -> str:
        """:meth:`read_file` for a PDF (pages without selectable text, see :mod:`apps.ai_engine.ocr`)."""
        return self.read_file(data, prompt, mime_type="application/pdf", **options)

    def read_file(
        self,
        data: bytes,
        prompt: str,
        *,
        mime_type: str = "application/pdf",
        system_instruction: str | None = None,
        response_schema: dict | None = None,
        max_output_tokens: int = 8192,
        model: str | None = None,
        timeout: float = 0,
        deadline: float | None = None,
    ) -> str:
        """The model's JSON answer about a file it reads itself: a PDF or a photo (``mime_type``).

        Used for pages without selectable text (see :mod:`apps.ai_engine.ocr`) and for
        photographed answers (:mod:`apps.learner.marking`).
        Only Gemini reads files: without a Gemini key this raises
        :class:`APIKeyMissingError`.  The request goes through the usual
        retries (new Tor circuit on a blocked exit, backoff on transient
        errors) with its own per-request ``timeout`` and ``deadline`` in
        seconds, and is reported for usage accounting as ``read_pdf``.
        """
        if not self.api_key:
            raise APIKeyMissingError("GEMINI_API_KEY is not configured; PDF pages cannot be read.")
        from google.genai import types

        model = model or self.text_model
        config_kwargs: dict[str, Any] = {
            "temperature": 0.0,
            "max_output_tokens": max_output_tokens,
            "response_mime_type": "application/json",
        }
        if response_schema:
            config_kwargs["response_schema"] = response_schema
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if timeout and timeout > 0:
            config_kwargs["http_options"] = types.HttpOptions(timeout=int(timeout * 1000))  # milliseconds

        def _call(name: str) -> str:
            response = self._get_client().models.generate_content(
                model=name,
                contents=[types.Part.from_bytes(data=data, mime_type=mime_type), prompt],
                config=types.GenerateContentConfig(**config_kwargs),
            )
            try:
                text = self._extract_text(response)
            except GeminiError:  # nothing came back (e.g. a blocked candidate): the caller decides
                text = ""
            self._note_response("read_pdf" if mime_type == "application/pdf" else "read_image",
                                name, response, prompt, system_instruction, text)
            return text

        description = f"Gemini reading ({mime_type})"
        served, text = self._on_gemini_models(
            model, description,
            lambda name, attempts: self._call_with_retries(lambda: _call(name), description=description,
                                                           deadline=deadline, max_attempts=attempts),
        )
        self._served(GEMINI, served)
        return text

    # -- structured generation ------------------------------------------
    def generate_structured(
        self,
        prompt: str,
        *,
        schema: dict | None = None,
        pydantic_model=None,
        system_instruction: str | None = None,
        temperature: float = 0.3,
        max_output_tokens: int = 8192,
        model: str | None = None,
        max_repairs: int = 2,
    ) -> Any:
        """Generate JSON that conforms to a schema.

        When ``pydantic_model`` is given the result is validated and returned
        as an instance of that model.  When the model returns invalid JSON the
        call is retried with the error appended to the prompt, which recovers
        most malformed responses.

        Args:
            prompt: the user prompt.
            schema: a raw JSON schema (used when no pydantic model is given).
            pydantic_model: a Pydantic model class to validate against.
            system_instruction: optional system-level guidance.
            temperature: sampling temperature.
            max_output_tokens: cap on the response size.
            model: override the configured text model.
            max_repairs: how many times to retry a malformed response.

        Returns:
            The parsed JSON: a dict, or an instance of ``pydantic_model``.
        """
        chain = self._text_chain()
        for position, provider in enumerate(chain):
            try:
                if provider == LOCAL:
                    result = self._fallback_generate_structured(prompt, pydantic_model)
                    self._note_fallback("generate_structured", prompt, system_instruction, str(result))
                    self._served(LOCAL, FALLBACK_MODEL_NAME)
                    return result
                if provider == OPENROUTER:
                    return self._openrouter_structured(
                        prompt, schema=schema, pydantic_model=pydantic_model,
                        system_instruction=system_instruction, temperature=temperature,
                        max_output_tokens=max_output_tokens, model=model,
                        max_repairs=min(1, max_repairs),
                    )
                result = self._gemini_structured(
                    prompt, schema=schema, pydantic_model=pydantic_model,
                    system_instruction=system_instruction, temperature=temperature,
                    max_output_tokens=max_output_tokens, model=model, max_repairs=max_repairs,
                )
                self._served(GEMINI, model or self.text_model)
                return result
            except AIEngineError as exc:
                if position == len(chain) - 1:
                    raise
                self._log_fallthrough(provider, chain[position + 1], exc)
        raise GeminiError("No AI provider is available.")  # pragma: no cover

    def _openrouter_structured(
        self,
        prompt: str,
        *,
        schema: dict | None,
        pydantic_model,
        system_instruction: str | None,
        temperature: float,
        max_output_tokens: int,
        model: str | None,
        max_repairs: int,
    ) -> Any:
        """JSON from OpenRouter: ask for JSON, take the first JSON value,
        validate it, and repair once with the error before giving up.

        Not every free model honours ``response_format``, so the answer is
        parsed defensively (fences, prose around the JSON).
        """
        response_schema = schema
        if response_schema is None and pydantic_model is not None:
            response_schema = _pydantic_to_schema(pydantic_model)
        json_rules = (
            "Respond with one JSON value only: no markdown fences, no commentary."
        )
        if response_schema:
            rendered = json.dumps(response_schema, separators=(",", ":"), ensure_ascii=False)
            if len(rendered) <= 8000:
                json_rules += f" It must validate against this JSON schema:\n{rendered}"
        system = f"{system_instruction}\n\n{json_rules}" if system_instruction else json_rules

        current_prompt = prompt
        last_error: Exception | None = None
        for attempt in range(max_repairs + 1):
            completion = self._openrouter_complete(
                current_prompt, system, operation="generate_structured",
                temperature=temperature, max_tokens=max_output_tokens,
                json_output=True, model=model,
            )
            try:
                data = extract_first_json(completion.text)
                return data if pydantic_model is None else pydantic_model.model_validate(data)
            except Exception as exc:  # noqa: BLE001 - ValueError or pydantic ValidationError
                last_error = exc
                logger.warning(
                    "OpenRouter structured output was invalid (attempt %s/%s): %s",
                    attempt + 1, max_repairs + 1, str(exc)[:300],
                )
                current_prompt = (
                    f"{prompt}\n\nIMPORTANT: your previous response was not valid "
                    f"({str(exc)[:500]}). Return only the corrected JSON, matching the "
                    "required schema exactly."
                )
        raise StructuredOutputError(
            f"OpenRouter did not return valid structured output after "
            f"{max_repairs + 1} attempts: {last_error}"
        )

    def _gemini_structured(
        self,
        prompt: str,
        *,
        schema: dict | None,
        pydantic_model,
        system_instruction: str | None,
        temperature: float,
        max_output_tokens: int,
        model: str | None,
        max_repairs: int,
    ) -> Any:
        from google.genai import types

        response_schema = schema
        if response_schema is None and pydantic_model is not None:
            response_schema = _pydantic_to_schema(pydantic_model)

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "response_mime_type": "application/json",
        }
        if response_schema:
            config_kwargs["response_schema"] = response_schema
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction

        current_prompt = prompt
        last_error: Exception | None = None

        for attempt in range(max_repairs + 1):
            def _call() -> str:
                client = self._get_client()
                response = client.models.generate_content(
                    model=model or self.text_model,
                    contents=current_prompt,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                text = self._extract_text(response)
                self._note_response(
                    "generate_structured", model or self.text_model, response,
                    current_prompt, system_instruction, text,
                )
                return text

            raw = self._call_with_retries(
                _call, description="Gemini structured generation"
            )

            try:
                data = _parse_json(raw)
            except ValueError as exc:
                last_error = exc
                logger.warning(
                    "Structured output was not valid JSON (attempt %s/%s): %s",
                    attempt + 1, max_repairs + 1, exc,
                )
                current_prompt = (
                    f"{prompt}\n\n"
                    "IMPORTANT: your previous response could not be parsed as JSON "
                    f"({exc}). Respond with valid JSON only, matching the required "
                    "schema exactly. Do not include markdown fences or commentary."
                )
                continue

            if pydantic_model is None:
                return data

            try:
                return pydantic_model.model_validate(data)
            except Exception as exc:  # noqa: BLE001 - pydantic ValidationError
                last_error = exc
                logger.warning(
                    "Structured output failed schema validation (attempt %s/%s): %s",
                    attempt + 1, max_repairs + 1, exc,
                )
                current_prompt = (
                    f"{prompt}\n\n"
                    "IMPORTANT: your previous response did not match the required "
                    f"schema ({exc}). Return corrected JSON that satisfies the schema "
                    "exactly. Do not include markdown fences or commentary."
                )
                continue

        raise StructuredOutputError(
            f"The model did not return valid structured output after "
            f"{max_repairs + 1} attempts: {last_error}"
        )

    def _fallback_generate_structured(self, prompt: str, pydantic_model):
        """Produce a validated structure using the local fallback provider.

        The fallback inspects the prompt to work out which artefact was
        requested and builds the matching structure from the retrieved
        passages, then validates it through the same Pydantic model the
        Gemini path uses.
        """
        from . import dev_provider
        from .schemas import (
            AnswerEvaluation,
            FlashcardOutput,
            GlossaryOutput,
            MarkedAnswer,
            QuizOutput,
            SummaryOutput,
            VivaOutput,
        )

        contexts = _extract_contexts_from_prompt(prompt)
        lowered = prompt.lower()

        if pydantic_model is SummaryOutput:
            data = dev_provider.extractive_summary(contexts)
        elif pydantic_model is QuizOutput:
            from .quiz_freshness import stems_from_prompt

            count = _extract_int(prompt, "write ", default=10)
            data = dev_provider.extractive_quiz(
                contexts, count=count, mix=dev_provider.quiz_mix_from_prompt(prompt),
                avoid=stems_from_prompt(prompt),
            )
        elif pydantic_model is FlashcardOutput:
            count = _extract_int(prompt, "create ", default=15)
            data = dev_provider.extractive_flashcards(contexts, count=count)
        elif pydantic_model is VivaOutput:
            count = _extract_int(prompt, "write ", default=10)
            data = dev_provider.extractive_viva(contexts, count=count)
        elif pydantic_model is GlossaryOutput:
            data = dev_provider.extractive_glossary(contexts)
        elif _is_document_summary_model(pydantic_model):
            data = dev_provider.extractive_document_summary(contexts)
        elif pydantic_model is AnswerEvaluation:
            question = _extract_question_from_prompt(prompt)
            answer = _extract_student_answer(prompt)
            data = dev_provider.extractive_evaluation(question, answer, contexts)
        elif pydantic_model is MarkedAnswer:
            marks = re.search(r"MARKS AVAILABLE: (\d+(?:\.\d+)?)", prompt or "")
            data = dev_provider.extractive_marking(
                _extract_section(prompt, "EXAM QUESTION:", ("\n\nSTUDENT'S WRITTEN ANSWER:",)),
                _extract_student_answer(prompt), contexts, marks=float(marks.group(1)) if marks else 10.0,
            )
        else:
            raise StructuredOutputError(
                f"The local fallback cannot generate {getattr(pydantic_model, '__name__', pydantic_model)}."
            )

        if pydantic_model is not None:
            return pydantic_model.model_validate(data)
        return data

    # -- embeddings -----------------------------------------------------
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts.

        Args:
            texts: the strings to embed.

        Returns:
            A list of embedding vectors, one per input string.
        """
        if not texts:
            return []

        from google.genai import types

        if self.embeddings_use_fallback:
            from .dev_provider import hash_embedding

            ai_usage.note_model_call(
                "embed", FALLBACK_MODEL_NAME, ai_usage.estimate_tokens(list(texts)), 0,
                estimated=True,
            )
            return [hash_embedding(text) for text in texts]

        def _call() -> list[list[float]]:
            client = self._get_client()
            response = client.models.embed_content(
                model=self.embed_model,
                contents=list(texts),
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    auto_truncate=True,
                ),
            )
            embeddings = response.embeddings or []
            # The embedding API reports no token counts, so they are estimated.
            ai_usage.note_model_call(
                "embed", self.embed_model, ai_usage.estimate_tokens(list(texts)), 0,
                estimated=True,
            )
            return [list(item.values) for item in embeddings]

        return self._call_with_retries(_call, description="Gemini embedding")

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query with the retrieval-query task type."""
        if not text or not text.strip():
            raise ValueError("Cannot embed an empty query.")

        from google.genai import types

        if self.embeddings_use_fallback:
            from .dev_provider import hash_embedding

            ai_usage.note_model_call(
                "embed_query", FALLBACK_MODEL_NAME, ai_usage.estimate_tokens(text), 0,
                estimated=True,
            )
            return hash_embedding(text)

        def _call() -> list[float]:
            client = self._get_client()
            response = client.models.embed_content(
                model=self.embed_model,
                contents=text,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_QUERY",
                    auto_truncate=True,
                ),
            )
            embeddings = response.embeddings or []
            if not embeddings:
                raise GeminiError("The embedding response contained no vectors.")
            ai_usage.note_model_call(
                "embed_query", self.embed_model, ai_usage.estimate_tokens(text), 0,
                estimated=True,
            )
            return list(embeddings[0].values)

        return self._call_with_retries(_call, description="Gemini query embedding")

    def embed_documents(self, texts: Sequence[str], *, batch_size: int | None = None):
        """Embed many documents, batching to stay within API limits."""
        batch_size = batch_size or settings.EMBED_BATCH_SIZE
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = list(texts[start : start + batch_size])
            vectors.extend(self.embed(batch))
        return vectors


# --------------------------------------------------------------------------
# JSON helpers
# --------------------------------------------------------------------------

def _reported_tokens(metadata) -> tuple[int, int] | None:
    """``(input, output)`` tokens from Gemini usage metadata, if reported.

    Thinking tokens are billed as output tokens, so they are added in.
    """
    if metadata is None:
        return None

    def _count(name: str) -> int:
        value = getattr(metadata, name, None)
        return value if isinstance(value, int) and value > 0 else 0

    tokens_in = _count("prompt_token_count")
    tokens_out = _count("candidates_token_count") + _count("thoughts_token_count")
    if not tokens_in and not tokens_out:
        return None
    return tokens_in, tokens_out


def _chat_messages(prompt: str, system_instruction: str | None) -> list[dict]:
    """OpenAI-style chat messages for a prompt and an optional system instruction."""
    messages: list[dict] = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt or ""})
    return messages


def extract_first_json(raw: str) -> Any:
    """The first complete JSON object or array in a model response.

    Free models often wrap JSON in prose or markdown fences, or append a
    second object; the first balanced value (strings and escapes respected)
    is parsed.  Raises ``ValueError`` when there is none.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty response.")
    fence = _FENCE_RE.search(text)
    candidates = [fence.group(1).strip(), text] if fence else [text]
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
        decoder = json.JSONDecoder()
        for index, char in enumerate(candidate):
            if char not in "{[":
                continue
            try:
                value, _end = decoder.raw_decode(candidate, index)
            except json.JSONDecodeError:
                continue
            return value
    raise ValueError("The response contains no JSON object.")


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _parse_json(raw: str) -> Any:
    """Parse JSON from a model response, tolerating markdown fences."""
    if raw is None:
        raise ValueError("Empty response.")

    text = raw.strip()
    if not text:
        raise ValueError("Empty response.")

    # Strip markdown code fences if present.
    fence = _FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        # Try to recover a JSON object/array embedded in prose.
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start : end + 1])
                except json.JSONDecodeError:
                    continue
        raise ValueError(f"Response was not valid JSON: {exc}") from exc


def _pydantic_to_schema(model) -> dict:
    """Convert a Pydantic model into a Gemini-compatible JSON schema.

    Gemini's ``response_schema`` accepts a simplified JSON Schema; Pydantic's
    ``$defs``/``$ref`` indirection is not supported, so the schema is
    inlined by asking Pydantic for the model definition and resolving
    references recursively.
    """
    raw = model.model_json_schema()
    return _inline_refs(raw)


def _inline_refs(schema: dict, defs: dict | None = None) -> dict:
    """Recursively replace ``$ref`` pointers with their definitions."""
    if defs is None:
        defs = schema.get("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                ref_name = node["$ref"].split("/")[-1]
                target = defs.get(ref_name, {})
                merged = resolve(target)
                # Sibling keys alongside $ref are preserved.
                extras = {k: v for k, v in node.items() if k != "$ref"}
                merged.update({k: resolve(v) for k, v in extras.items()})
                return merged
            return {key: resolve(value) for key, value in node.items() if key != "$defs"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)


# --------------------------------------------------------------------------
# Prompt introspection (used by the local fallback provider)
# --------------------------------------------------------------------------

_CONTEXT_SOURCE_RE = re.compile(
    r"^\[(\d+)\]\s*Source:\s*(?P<title>.*?)\s*[·•]\s*(?P<label>Page|Slide|Section|Source)\s*"
    r"(?P<page>\d+)\s*\n(?P<text>.*?)"
    r"(?=\n\n\[\d+\]\s*Source:|<<<END_STUDYMATE_MATERIAL(?:_[0-9a-f]+)?>>>|\Z)",
    re.DOTALL | re.MULTILINE,
)

#: Instructions that follow the student question in the tutor prompt.
_QUESTION_TERMINATORS = (
    "\n\nUsing only the passages above",
    "\n\nAnswer the question using only",
    "\n\nTask:",
    "\n\nThe question that was being answered",
    "\n\nIf the passages genuinely",
)


def _is_document_summary_model(pydantic_model) -> bool:
    """Detect schemas that carry a summary + key_terms pair."""
    if pydantic_model is None:
        return False
    fields = getattr(pydantic_model, "model_fields", None)
    if fields is None:
        fields = getattr(pydantic_model, "__fields__", None) or {}
    try:
        return "summary" in fields and "key_terms" in fields
    except TypeError:
        return False


def _extract_contexts_from_prompt(prompt: str) -> list[dict]:
    """Recover the retrieved passages from a rendered prompt."""
    from .prompts import unquote_block

    contexts: list[dict] = []
    for match in _CONTEXT_SOURCE_RE.finditer(prompt or ""):
        text = unquote_block(match.group("text").strip()).strip()
        # A context must actually contain content.
        if not text:
            continue
        contexts.append(
            {
                "text": text,
                "document_title": match.group("title").strip(),
                "page_label": match.group("label").strip(),
                "page_number": int(match.group("page")),
            }
        )
    return contexts


def _extract_section(prompt: str, marker: str, terminators: tuple[str, ...]) -> str:
    """Return the text that follows ``marker`` up to the first terminator."""
    if marker not in (prompt or ""):
        return ""
    tail = prompt.split(marker, 1)[1]
    for stop in terminators:
        tail = tail.split(stop, 1)[0]
    return tail.strip()


def _extract_question_from_prompt(prompt: str) -> str:
    """Recover the question from a rendered prompt."""
    question = _extract_section(prompt, "STUDENT QUESTION:", _QUESTION_TERMINATORS)
    if question:
        return question

    match = re.search(
        r"incorrectly:\s*(?P<topics>.+?)\.\n", prompt or "", re.S
    )
    if match:
        return match.group("topics").strip()
    return ""


def _extract_student_answer(prompt: str) -> str:
    """Recover the student's written answer from a rendered prompt."""
    return _extract_section(
        prompt,
        "STUDENT'S WRITTEN ANSWER:",
        ("\n\nTask:", "\n\nThe question that was being answered"),
    )


def _extract_int(prompt: str, prefix: str, default: int) -> int:
    """Pull a count such as ``write 10 questions`` out of a prompt."""
    match = re.search(rf"{re.escape(prefix)}(\d+)", prompt or "")
    if match:
        try:
            return max(1, int(match.group(1)))
        except ValueError:
            return default
    return default
