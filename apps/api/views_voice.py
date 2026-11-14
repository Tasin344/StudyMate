"""Voice input: speech to text for the tutor, teach-back and the viva.

``GET  /api/ai/transcribe/`` - what the recorder needs: whether a model can
transcribe now, the length and size caps and the sample rate to send.

``POST /api/ai/transcribe/`` - multipart ``audio`` (WAV, WebM, Ogg or MP4;
recognised by its bytes) and ``language`` (``auto`` | ``en`` | ``bn``) ->
``{"text", "language", "duration", "model", "latency_ms"}``.  The browser
records and encodes 16 kHz mono WAV (``frontend/src/lib/audio.js``).

Errors use the API envelope ``{"error": {"code", "message"}}``: 400
``no_audio`` / ``invalid_language`` / ``empty_audio`` / ``invalid_audio`` /
``audio_too_short`` / ``audio_too_long``, 413 ``audio_too_large``, 415
``unsupported_audio``, 429 ``rate_limited`` / ``quota_exceeded`` and 503
``transcription_unavailable`` with ``reason`` ``offline`` (no speech model:
``AI_PROVIDER=local``) or ``unavailable`` (the model failed) - the browser
then falls back to its own speech recognition where it has one.

Usage: one ``ai_call`` event per transcription (``metadata.feature =
"voice_transcription"``) carrying the model call's tokens and cost; the
daily cost cap applies (``apps.core.usage.VOICE``).  Neither the audio nor
the transcript is stored or logged.
"""

from __future__ import annotations

import logging
import time

from django.conf import settings
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.ai_engine.gemini_client import LOCAL, GeminiClient, configured_provider
from apps.ai_engine.transcription import LANGUAGES, AudioError, TranscriptionUnavailable, validate_audio
from apps.core.models import UsageEvent
from apps.core.usage import VOICE, current_collector, enforce_quota, record_ai_usage

from .throttling import AIRateLimitThrottle
from .views_ai import QuotaGuardMixin

logger = logging.getLogger("studymate.voice")

#: The sample rate the browser resamples recordings to (mono, 16-bit PCM).
SAMPLE_RATE = 16000


class TranscribeThrottle(UserRateThrottle):
    """Per-user transcriptions per hour (``RATE_LIMIT_TRANSCRIBE``)."""

    scope = "transcribe"


def _error(code: str, message: str, http_status: int = status.HTTP_400_BAD_REQUEST, **extra) -> Response:
    return Response({"error": {"code": code, "message": message, **extra}}, status=http_status)


def _offline() -> bool:
    return not settings.GEMINI_API_KEY or configured_provider() == LOCAL


class TranscribeView(QuotaGuardMixin, APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get_throttles(self):
        if self.request.method == "POST":
            return [TranscribeThrottle(), AIRateLimitThrottle()]
        return super().get_throttles()

    def get(self, request):
        offline = _offline()
        return Response({
            "available": not offline,
            "reason": "offline" if offline else "",
            "max_seconds": settings.VOICE_MAX_SECONDS,
            "max_bytes": settings.VOICE_MAX_BYTES,
            "sample_rate": SAMPLE_RATE,
            "languages": list(LANGUAGES),
        })

    def post(self, request):
        upload = request.FILES.get("audio")
        if upload is None:
            return _error("no_audio", "Attach the recording as 'audio'.")
        language = str(request.data.get("language") or "auto").strip().lower()
        if language not in LANGUAGES:
            return _error("invalid_language", "language must be one of: " + ", ".join(LANGUAGES) + ".")
        max_bytes = int(settings.VOICE_MAX_BYTES)
        try:
            if upload.size > max_bytes:  # checked before the file is read into memory
                raise AudioError("audio_too_large", f"The recording is larger than {max_bytes // 1024} KB.", 413)
            clip = validate_audio(upload.read(max_bytes + 1), max_bytes=max_bytes,
                                  max_seconds=float(settings.VOICE_MAX_SECONDS))
        except AudioError as exc:
            return _error(exc.code, str(exc), exc.status)

        enforce_quota(request.user, VOICE)
        client = GeminiClient()
        started = time.monotonic()
        try:
            text = client.transcribe(clip.data, clip.mime_type, language)
        except TranscriptionUnavailable as exc:
            logger.warning("Voice transcription unavailable (%s): %s", exc.reason, exc)
            return _error(
                "transcription_unavailable",
                "Voice transcription is not available right now.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
                reason=exc.reason,
            )
        latency_ms = int((time.monotonic() - started) * 1000)
        duration = round(clip.duration, 2) if clip.duration is not None else None

        record_ai_usage(
            request.user,
            UsageEvent.EventType.AI_CALL,
            collector=current_collector(),
            description="Voice transcription",
            metadata={
                "feature": "voice_transcription",
                "format": clip.mime_type,
                "bytes": len(clip.data),
                "seconds": duration,
                "language": language,
                "latency_ms": latency_ms,
            },
        )
        logger.info(
            "Transcribed %s of %s audio in %d ms (%d characters).",
            f"{duration:.1f}s" if duration is not None else f"{len(clip.data)} bytes",
            clip.mime_type, latency_ms, len(text),
        )
        return Response({
            "text": text,
            "language": language,
            "duration": duration,
            "model": client.last_model,
            "latency_ms": latency_ms,
        })


transcribe_view = TranscribeView.as_view()
