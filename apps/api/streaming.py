"""Streaming a whole answer when the model may break off mid-stream.

Seen live on 2026-11-23: Gemini sent the first chunk of an answer, then
"503 This model is currently experiencing high demand" - the client keeps the
partial text (``last_stream_truncated``) and the tutor stored an answer that
stopped mid-sentence, with nothing saying so, and checked it sentence by
sentence as if it were complete. :func:`stream_whole` starts such an answer
again on the next Gemini model (``GEMINI_FALLBACK_MODELS``) after a
``{"reset": true}`` event, which makes the app drop the partial text; if that
breaks off too, the caller says so (:data:`CUT_OFF`).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("studymate.api")

#: Appended to an answer that broke off on every model.
CUT_OFF = {
    "en": "\n\n(The answer was cut off here because the AI model is busy. Ask again in a minute for the rest.)",
    "bn": "\n\n(AI মডেল ব্যস্ত থাকায় উত্তর এখানে থেমে গেছে। বাকিটার জন্য এক মিনিট পরে আবার বলুন।)",
}


def cut_off_note(language: str) -> str:
    return CUT_OFF["bn" if language == "bn" else "en"]


def restart_models(client) -> list[str | None]:
    """The model each attempt starts with: the configured one, then the next Gemini model."""
    models = client._gemini_models() if hasattr(client, "_gemini_models") else []
    return [None, models[1] if len(models) > 1 else None]


def stream_whole(client, open_stream, sse):
    """Yield the SSE token events of an answer; return ``(text, broken)``.

    ``open_stream(model)`` starts the model's stream (``model`` None = the
    configured one). A stream that breaks off mid-answer is started once more
    on the next model, after ``{"reset": true}``; ``broken`` is True when that
    one broke off as well (the partial text is kept).
    """
    parts: list[str] = []
    for attempt, model in enumerate(restart_models(client)):
        if attempt:
            parts = []
            yield sse({"reset": True})
        for token in open_stream(model):
            parts.append(token)
            yield sse({"token": token, "delta": token})
        if not getattr(client, "last_stream_truncated", False):
            return "".join(parts), False
        logger.warning("An answer broke off after %s characters (attempt %s).", len("".join(parts)), attempt + 1)
    return "".join(parts), True
