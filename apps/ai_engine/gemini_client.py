"""Gemini API client.

This is the *only* module that talks to the Gemini API.  All API calls are
made server-side; the browser never sees the API key.

The client provides:
  * :meth:`GeminiClient.generate` - free-form text generation.
  * :meth:`GeminiClient.generate_structured` - JSON generation validated
    against a Pydantic model (or a raw response schema).
  * :meth:`GeminiClient.embed` - text embeddings.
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

from .exceptions import (
    APIKeyMissingError,
    GeminiError,
    RateLimitError,
    StructuredOutputError,
)

logger = logging.getLogger("studymate.ai")

#: The name reported for an answer that the local fallback provider wrote.
#: The fallback is not a language model, so it must not be recorded as one.
FALLBACK_MODEL_NAME = "local-fallback"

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

    # -- client ---------------------------------------------------------
    @classmethod
    def _get_client(cls):
        """Return a process-wide shared ``genai.Client``."""
        if cls._client is not None:
            return cls._client

        with cls._client_lock:
            if cls._client is None:
                api_key = settings.GEMINI_API_KEY
                if not api_key:
                    raise APIKeyMissingError(
                        "GEMINI_API_KEY is not configured. Set it in your .env file."
                    )
                from google import genai

                cls._client = genai.Client(api_key=api_key)
        return cls._client

    @property
    def is_configured(self) -> bool:
        """True when a real Gemini API key is available."""
        return bool(self.api_key)

    @property
    def use_fallback(self) -> bool:
        """True when the local fallback provider should be used instead.

        The fallback is used when no API key is configured, or when it has
        been explicitly forced on through ``AI_FALLBACK_ENABLED``.
        """
        if not settings.AI_FALLBACK_ENABLED:
            return False
        if not self.api_key:
            return True
        return os.getenv("AI_FORCE_FALLBACK", "").strip().lower() in {"1", "true", "yes"}

    @property
    def active_model(self) -> str:
        """The name of the model that will actually produce the answer.

        The local fallback provider is not a language model - it quotes the
        retrieved passages.  Reporting the Gemini model name while it is
        answering would misdescribe where the answer came from, so the
        fallback reports its own name instead.
        """
        if self.use_fallback:
            return FALLBACK_MODEL_NAME
        return self.text_model

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        message = str(exc).lower()
        if any(marker in message for marker in _CONTENT_MARKERS):
            return False
        return any(marker in message for marker in _RETRYABLE_MARKERS)

    def _call_with_retries(self, func, *, description: str, max_attempts: int = 4):
        """Run ``func`` with exponential backoff on transient failures."""
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            try:
                return func()
            except Exception as exc:  # noqa: BLE001 - re-raised below
                last_exc = exc
                message = str(exc).lower()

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

        # Every attempt failed with a transient error, so the caller is
        # told that the failure is worth another try: the Celery task
        # uses this to put the job back on the queue.
        raise GeminiError(
            f"{description} failed after {max_attempts} attempts: {last_exc}",
            retryable=True,
        ) from last_exc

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
        from google.genai import types

        if self.use_fallback:
            text = self._fallback_generate(prompt, system_instruction)
            self._note_fallback("generate", prompt, system_instruction, text)
            return text, 0, 0

        config_kwargs = {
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

        return self._call_with_retries(_call, description="Gemini text generation")

    # -- text generation ------------------------------------------------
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
        from google.genai import types

        if self.use_fallback:
            text = self._fallback_generate(prompt, system_instruction)
            self._note_fallback("generate", prompt, system_instruction, text)
            return text

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if json_output:
            config_kwargs["response_mime_type"] = "application/json"

        def _call() -> str:
            client = self._get_client()
            response = client.models.generate_content(
                model=model or self.text_model,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            text = self._extract_text(response)
            self._note_response(
                "generate", model or self.text_model, response,
                prompt, system_instruction, text,
            )
            return text

        return self._call_with_retries(_call, description="Gemini text generation")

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
        """Yield text chunks as they are produced by the model."""
        from google.genai import types

        if self.use_fallback:
            text = self._fallback_generate(prompt, system_instruction)
            self._note_fallback("generate_stream", prompt, system_instruction, text)
            for part in re.findall(r"\S+\s*", text or ""):
                yield part
            return

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if json_output:
            config_kwargs["response_mime_type"] = "application/json"

        client = self._get_client()
        stream = client.models.generate_content_stream(
            model=model or self.text_model,
            contents=prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        produced: list[str] = []
        usage_metadata = None
        try:
            for chunk in stream:
                # The usage arrives with the final chunk(s); keep the latest.
                usage_metadata = getattr(chunk, "usage_metadata", None) or usage_metadata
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
                "generate_stream", model or self.text_model,
                SimpleNamespace(usage_metadata=usage_metadata),
                prompt, system_instruction, "".join(produced),
            )

    def _fallback_generate(self, prompt: str, system_instruction: str | None = None) -> str:
        """Produce an extractive answer using the local fallback provider.

        The prompt is parsed back into its context block and question so the
        fallback can quote the retrieved passages with their citations.  A
        tutor in hint mode gets hints and guiding questions instead.
        """
        from .dev_provider import extractive_answer, extractive_hint
        from .prompts import HINT_MODE_MARKER

        contexts = _extract_contexts_from_prompt(prompt)
        question = _extract_question_from_prompt(prompt)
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
        from google.genai import types

        if self.use_fallback:
            result = self._fallback_generate_structured(prompt, pydantic_model)
            self._note_fallback("generate_structured", prompt, system_instruction, str(result))
            return result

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
            QuizOutput,
            SummaryOutput,
            VivaOutput,
        )

        contexts = _extract_contexts_from_prompt(prompt)
        lowered = prompt.lower()

        if pydantic_model is SummaryOutput:
            data = dev_provider.extractive_summary(contexts)
        elif pydantic_model is QuizOutput:
            count = _extract_int(prompt, "write ", default=10)
            data = dev_provider.extractive_quiz(
                contexts, count=count, mix=dev_provider.quiz_mix_from_prompt(prompt)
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

        if self.use_fallback:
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

        if self.use_fallback:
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
