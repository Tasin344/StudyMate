"""Speech to text for voice input: audio checks, the transcription prompt, reply cleaning.

The browser records the student, encodes 16 kHz mono WAV
(``frontend/src/lib/audio.js``) and uploads it to ``POST /api/ai/transcribe/``
(``apps/api/views_voice.py``), which checks it with :func:`validate_audio`
and asks the model for a verbatim transcript through
:meth:`apps.ai_engine.gemini_client.GeminiClient.transcribe`.

Formats are recognised by their magic bytes (the client's content type is
not trusted). Only WAV carries its length in a header that is cheap to read,
so a WAV recording is capped by duration and by size; the compressed formats
(WebM, Ogg, MP4 - other API clients) are capped by size alone.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

from .exceptions import AIEngineError

#: Values of the ``language`` hint: let the model decide, English, Bangla.
LANGUAGES = ("auto", "en", "bn")

#: What the model is asked to answer when the recording holds no speech.
NO_SPEECH = "NO_SPEECH"

#: Recordings shorter than this (seconds) are a slip of the finger.
MIN_SECONDS = 0.3


class TranscriptionUnavailable(AIEngineError):
    """No transcript can be made; the browser should fall back to its own speech recognition.

    ``reason`` is ``offline`` when no speech model is configured (the local
    provider) and ``unavailable`` when the model failed (after retries).
    """

    def __init__(self, message: str, *, reason: str = "unavailable"):
        super().__init__(message)
        self.reason = reason


class AudioError(ValueError):
    """An upload that is not a usable recording: ``code`` and the HTTP ``status`` to answer."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class AudioClip:
    data: bytes
    mime_type: str
    #: Seconds, from the WAV header; None for compressed formats.
    duration: float | None


def sniff_mime(data: bytes) -> str | None:
    """The audio MIME type of ``data`` from its magic bytes, or None when it is not audio we accept."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"\x1aE\xdf\xa3":  # EBML (WebM / Matroska)
        return "audio/webm"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if len(data) >= 12 and data[4:8] == b"ftyp":  # ISO BMFF (MP4 / M4A)
        return "audio/mp4"
    return None


def wav_duration(data: bytes) -> float:
    """Length in seconds of a PCM WAV file, from its ``fmt `` and ``data`` chunks.

    A ``data`` size of 0 or 0xFFFFFFFF (a streaming header) or one larger
    than the bytes present is replaced by the bytes present, so a header
    cannot claim a recording other than the one uploaded.
    """
    byte_rate = 0
    offset = 12
    while offset + 8 <= len(data):
        chunk_id = data[offset:offset + 4]
        (size,) = struct.unpack_from("<I", data, offset + 4)
        body = offset + 8
        if chunk_id == b"fmt ":
            if size < 16 or body + 16 > len(data):
                break
            _format, channels, rate, byte_rate, _align, _bits = struct.unpack_from("<HHIIHH", data, body)
            if not (1 <= channels <= 8 and 4000 <= rate <= 192_000 and byte_rate > 0):
                break
        elif chunk_id == b"data":
            if not byte_rate:
                break
            present = len(data) - body
            if size in (0, 0xFFFFFFFF) or size > present:
                size = present
            return size / byte_rate
        offset = body + size + (size & 1)  # chunks are padded to an even length
    raise AudioError("invalid_audio", "The WAV recording is damaged.")


def validate_audio(data: bytes, *, max_bytes: int, max_seconds: float) -> AudioClip:
    """Check an uploaded recording; raises :class:`AudioError` when it cannot be transcribed."""
    if not data:
        raise AudioError("empty_audio", "The recording is empty.")
    if len(data) > max_bytes:
        raise AudioError("audio_too_large", f"The recording is larger than {max_bytes // 1024} KB.", status=413)
    mime_type = sniff_mime(data)
    if mime_type is None:
        raise AudioError("unsupported_audio", "Send a WAV, WebM, Ogg or MP4 audio recording.", status=415)
    duration = None
    if mime_type == "audio/wav":
        duration = wav_duration(data)
        if duration > max_seconds + 0.5:  # a little slack for the encoder's rounding
            raise AudioError("audio_too_long", f"Recordings can be at most {int(max_seconds)} seconds long.")
        if duration < MIN_SECONDS:
            raise AudioError("audio_too_short", "The recording is too short.")
    return AudioClip(data=data, mime_type=mime_type, duration=duration)


_LANGUAGE_HINTS = {
    "en": "The speaker is most likely speaking English.",
    "bn": "The speaker is most likely speaking Bangla (Bengali), possibly mixed with English terms.",
    "auto": "The speaker may speak English, Bangla (Bengali) or a mix of both.",
}


def transcription_prompt(language: str = "auto") -> str:
    """The instruction sent with the recording."""
    hint = _LANGUAGE_HINTS.get(language, _LANGUAGE_HINTS["auto"])
    return (
        "Transcribe the speech in this audio recording verbatim. It is a student "
        "speaking to a study app (a question or an explanation).\n"
        f"{hint}\n"
        "- Write exactly what is said, in the language it is spoken: English in Latin "
        "script, Bangla in Bengali script (for example \"ক্লোরোফিলের ভূমিকা কী\") - never "
        "write Bangla words in Latin letters (not \"chlorophyll er bhumika ki\"). When a "
        "Bangla speaker uses English technical terms (for example photosynthesis, "
        "chlorophyll, ATP), keep those words in Latin script as spoken.\n"
        "- Do not answer the question, do not translate, summarise or correct it, and "
        "add no commentary, labels, quotation marks or timestamps.\n"
        "- Leave out filler sounds such as um and uh; add normal punctuation.\n"
        f"- If the recording contains no intelligible speech, reply with exactly {NO_SPEECH}.\n"
        "Reply with the transcript only."
    )


_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_LABEL_RE = re.compile(r"^\s*[*_]*\s*(?:transcript(?:ion)?|text|প্রতিলিপি)\s*[*_]*\s*:\s*[*_]*\s*", re.IGNORECASE)
_QUOTE_PAIRS = {'"': '"', "'": "'", "\u201c": "\u201d", "\u2018": "\u2019", "\u00ab": "\u00bb", "\u201e": "\u201c"}


def clean_transcript(raw: str | None) -> str:
    """The model's reply as plain text: no code fence, label, wrapping quotes or NO_SPEECH marker."""
    text = (raw or "").strip()
    text = _FENCE_RE.sub("", text).strip()
    text = _LABEL_RE.sub("", text).strip()
    while len(text) >= 2 and _QUOTE_PAIRS.get(text[0]) == text[-1] and text[0] not in text[1:-1]:
        text = text[1:-1].strip()
    text = re.sub(r"\s+", " ", text).strip()
    if text.strip("[](). ").upper() == NO_SPEECH:
        return ""
    return text
