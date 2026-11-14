"""API tests for voice input: POST /api/ai/transcribe/ (and its GET capabilities)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.tests_transcription import make_wav
from apps.ai_engine.transcription import TranscriptionUnavailable
from apps.api.views_voice import TranscribeThrottle
from apps.core import usage as ai_usage
from apps.core.models import AIQuotaOverride, UsageEvent

URL = "/api/ai/transcribe/"
GEMINI = {"GEMINI_API_KEY": "g-key", "OPENROUTER_API_KEY": "", "AI_PROVIDER": "auto"}


def wav_upload(seconds=1.0, name="speech.wav", content_type="audio/wav", data=None):
    return SimpleUploadedFile(name, make_wav(seconds) if data is None else data, content_type=content_type)


def fake_transcribe(text="What is photosynthesis?", model="gemini-flash-lite-latest"):
    """Stand-in for GeminiClient.transcribe that reports a model call like the real one."""

    def transcribe(self, audio, mime_type, language="auto"):
        ai_usage.note_model_call("transcribe", model, 400, 10)
        self._served("gemini", model)
        fake_transcribe.seen = SimpleNamespace(audio=audio, mime_type=mime_type, language=language)
        return text

    return transcribe


@override_settings(**GEMINI, VOICE_MAX_SECONDS=30, VOICE_MAX_BYTES=2_000_000)
class TranscribeEndpointTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user("speaker", "speaker@test.com", "StrongPass123!")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def post(self, **fields):
        fields.setdefault("audio", wav_upload())
        return self.client.post(URL, fields, format="multipart")

    def test_transcribes_a_wav_recording_and_records_usage(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            response = self.post(language="en")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["text"], "What is photosynthesis?")
        self.assertEqual(response.data["language"], "en")
        self.assertAlmostEqual(response.data["duration"], 1.0, places=2)
        self.assertEqual(response.data["model"], "gemini-flash-lite-latest")
        self.assertEqual(fake_transcribe.seen.mime_type, "audio/wav")
        self.assertEqual(fake_transcribe.seen.language, "en")
        event = UsageEvent.objects.get(user=self.user)
        self.assertEqual(event.event_type, UsageEvent.EventType.AI_CALL)
        self.assertEqual(event.metadata["feature"], "voice_transcription")
        self.assertEqual(event.metadata["format"], "audio/wav")
        self.assertEqual((event.tokens_in, event.tokens_out, event.ai_model), (400, 10, "gemini-flash-lite-latest"))
        # The transcript is never stored with the usage event.
        self.assertNotIn("photosynthesis", str(event.metadata) + event.description)

    def test_the_mime_type_is_sniffed_not_trusted(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            response = self.post(audio=wav_upload(content_type="video/webm", name="x.webm"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_transcribe.seen.mime_type, "audio/wav")

    def test_compressed_recordings_are_accepted(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            response = self.post(audio=wav_upload(data=b"OggS" + b"\x01" * 5000, name="a.ogg", content_type="audio/ogg"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_transcribe.seen.mime_type, "audio/ogg")
        self.assertIsNone(response.data["duration"])

    def test_language_defaults_to_auto_and_is_validated(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            self.assertEqual(self.post().data["language"], "auto")
            self.assertEqual(fake_transcribe.seen.language, "auto")
            bad = self.post(language="fr")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.data["error"]["code"], "invalid_language")

    def test_validation_errors(self):
        cases = [
            ({"audio": None}, 400, "no_audio"),
            ({"audio": wav_upload(data=b"%PDF-1.4 " * 100, name="a.wav")}, 415, "unsupported_audio"),
            ({"audio": wav_upload(seconds=31)}, 400, "audio_too_long"),
            ({"audio": wav_upload(seconds=0.1)}, 400, "audio_too_short"),
        ]
        with mock.patch.object(GeminiClient, "transcribe") as transcribe:
            for fields, status, code in cases:
                with self.subTest(code=code):
                    if fields["audio"] is None:
                        response = self.client.post(URL, {"language": "en"}, format="multipart")
                    else:
                        response = self.post(**fields)
                    self.assertEqual(response.status_code, status, response.content)
                    self.assertEqual(response.data["error"]["code"], code)
            transcribe.assert_not_called()
        self.assertFalse(UsageEvent.objects.exists())

    @override_settings(VOICE_MAX_BYTES=20_000)
    def test_too_large_uploads_are_rejected_before_reading(self):
        with mock.patch.object(GeminiClient, "transcribe") as transcribe:
            response = self.post(audio=wav_upload(seconds=2.0))
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.data["error"]["code"], "audio_too_large")
        transcribe.assert_not_called()

    def test_authentication_is_required(self):
        response = APIClient().post(URL, {"audio": wav_upload()}, format="multipart")
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(APIClient().get(URL).status_code, response.status_code)

    @mock.patch.object(TranscribeThrottle, "THROTTLE_RATES", {"transcribe": "2/hour"})
    def test_transcription_is_throttled_per_user(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            codes = [self.post().status_code for _ in range(3)]
            other = get_user_model().objects.create_user("listener", "l@test.com", "StrongPass123!")
            client = APIClient()
            client.force_authenticate(other)
            other_code = client.post(URL, {"audio": wav_upload()}, format="multipart").status_code
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(other_code, 200)

    def test_the_daily_cost_quota_applies(self):
        AIQuotaOverride.objects.create(user=self.user, daily_cost_limit_usd=0)
        with mock.patch.object(GeminiClient, "transcribe") as transcribe:
            response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["error"]["code"], "quota_exceeded")
        transcribe.assert_not_called()

    def test_a_used_up_question_quota_does_not_block_voice(self):
        AIQuotaOverride.objects.create(user=self.user, daily_question_limit=0, daily_generation_limit=0)
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe()):
            self.assertEqual(self.post().status_code, 200)

    @override_settings(AI_PROVIDER="local")
    def test_offline_provider_answers_503_offline(self):
        response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "transcription_unavailable")
        self.assertEqual(response.data["error"]["reason"], "offline")
        self.assertFalse(UsageEvent.objects.exists())

    def test_a_model_failure_answers_503_unavailable(self):
        error = TranscriptionUnavailable("Transcription failed: 503", reason="unavailable")
        with mock.patch.object(GeminiClient, "transcribe", side_effect=error):
            with self.assertLogs("studymate.voice", level="WARNING"):
                response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"], {
            "code": "transcription_unavailable", "reason": "unavailable",
            "message": response.data["error"]["message"],
        })
        self.assertFalse(UsageEvent.objects.exists())

    def test_the_transcript_is_never_logged_at_info(self):
        with mock.patch.object(GeminiClient, "transcribe", fake_transcribe("secret words spoken")):
            with self.assertLogs("studymate", level="DEBUG") as logs:
                self.assertEqual(self.post().status_code, 200)
        self.assertNotIn("secret words spoken", "\n".join(logs.output))

    def test_capabilities(self):
        data = self.client.get(URL).data
        self.assertEqual(data["available"], True)
        self.assertEqual(data["reason"], "")
        self.assertEqual(data["max_seconds"], 30)
        self.assertEqual(data["max_bytes"], 2_000_000)
        self.assertEqual(data["sample_rate"], 16000)
        self.assertEqual(data["languages"], ["auto", "en", "bn"])
        with override_settings(AI_PROVIDER="local"):
            offline = self.client.get(URL).data
        self.assertEqual((offline["available"], offline["reason"]), (False, "offline"))

    @mock.patch.object(TranscribeThrottle, "THROTTLE_RATES", {"transcribe": "1/hour"})
    def test_capabilities_are_not_throttled_by_the_transcribe_rate(self):
        codes = [self.client.get(URL).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 200])
