"""Tests for voice transcription: audio checks, prompt, reply cleaning and GeminiClient.transcribe."""

from __future__ import annotations

import io
import struct
import wave
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.ai_engine.exceptions import AIEngineError, GeminiError
from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.transcription import (
    AudioError,
    TranscriptionUnavailable,
    clean_transcript,
    sniff_mime,
    transcription_prompt,
    validate_audio,
    wav_duration,
)
from apps.core import usage as ai_usage


def make_wav(seconds: float = 1.0, rate: int = 16000, channels: int = 1) -> bytes:
    """A silent 16-bit PCM WAV file of the given length."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * channels * int(seconds * rate))
    return buffer.getvalue()


class SniffTests(SimpleTestCase):
    def test_recognises_the_supported_containers(self):
        self.assertEqual(sniff_mime(make_wav(0.5)), "audio/wav")
        self.assertEqual(sniff_mime(b"\x1aE\xdf\xa3" + b"\x00" * 20), "audio/webm")
        self.assertEqual(sniff_mime(b"OggS" + b"\x00" * 20), "audio/ogg")
        self.assertEqual(sniff_mime(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 20), "audio/mp4")

    def test_rejects_anything_else(self):
        self.assertIsNone(sniff_mime(b"%PDF-1.7 not audio at all"))
        self.assertIsNone(sniff_mime(b"<html></html>"))
        self.assertIsNone(sniff_mime(b""))
        self.assertIsNone(sniff_mime(b"RIFF\x00\x00\x00\x00AVI LIST"))


class WavDurationTests(SimpleTestCase):
    def test_duration_from_the_header(self):
        self.assertAlmostEqual(wav_duration(make_wav(2.0)), 2.0, places=3)
        self.assertAlmostEqual(wav_duration(make_wav(1.5, rate=48000, channels=2)), 1.5, places=3)

    def test_streaming_header_with_unknown_size_uses_the_bytes_present(self):
        data = bytearray(make_wav(1.0))
        index = bytes(data).index(b"data")
        data[index + 4:index + 8] = struct.pack("<I", 0xFFFFFFFF)
        self.assertAlmostEqual(wav_duration(bytes(data)), 1.0, places=3)

    def test_a_header_lying_about_a_longer_recording_is_capped_by_the_bytes(self):
        data = bytearray(make_wav(1.0))
        index = bytes(data).index(b"data")
        data[index + 4:index + 8] = struct.pack("<I", 32000 * 600)
        self.assertAlmostEqual(wav_duration(bytes(data)), 1.0, places=3)

    def test_broken_headers_are_invalid(self):
        for data in (b"RIFF\x00\x00\x00\x00WAVE", b"RIFF\x24\x00\x00\x00WAVEdata\x00\x00\x00\x00",
                     make_wav(1.0)[:30]):
            with self.assertRaises(AudioError) as caught:
                wav_duration(data)
            self.assertEqual(caught.exception.code, "invalid_audio")


class ValidateAudioTests(SimpleTestCase):
    def check(self, data, **caps):
        return validate_audio(data, max_bytes=caps.get("max_bytes", 1_000_000), max_seconds=caps.get("max_seconds", 10))

    def test_accepts_a_short_wav(self):
        clip = self.check(make_wav(1.2))
        self.assertEqual(clip.mime_type, "audio/wav")
        self.assertAlmostEqual(clip.duration, 1.2, places=2)

    def test_compressed_formats_have_no_duration(self):
        clip = self.check(b"\x1aE\xdf\xa3" + b"\x01" * 4000)
        self.assertEqual(clip.mime_type, "audio/webm")
        self.assertIsNone(clip.duration)

    def test_error_codes(self):
        cases = [
            (b"", {}, "empty_audio", 400),
            (make_wav(1.0), {"max_bytes": 1000}, "audio_too_large", 413),
            (b"%PDF-1.4 " * 50, {}, "unsupported_audio", 415),
            (make_wav(12.0), {"max_seconds": 10}, "audio_too_long", 400),
            (make_wav(0.1), {}, "audio_too_short", 400),
        ]
        for data, caps, code, status in cases:
            with self.subTest(code=code):
                with self.assertRaises(AudioError) as caught:
                    self.check(data, **caps)
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(caught.exception.status, status)


class PromptAndCleaningTests(SimpleTestCase):
    def test_prompt_asks_for_a_verbatim_transcript_and_no_answer(self):
        prompt = transcription_prompt("auto")
        self.assertIn("verbatim", prompt.lower())
        self.assertIn("Bangla in Bengali script", prompt)
        self.assertIn("never write Bangla words in Latin letters", prompt)
        self.assertIn("keep those words in Latin script", prompt)
        self.assertIn("Do not answer", prompt)
        self.assertIn("NO_SPEECH", prompt)
        self.assertIn("Bangla", transcription_prompt("bn"))
        self.assertIn("English", transcription_prompt("en"))
        self.assertNotEqual(transcription_prompt("bn"), transcription_prompt("auto"))

    def test_cleaning_strips_labels_quotes_and_fences(self):
        self.assertEqual(clean_transcript('"What is photosynthesis?"'), "What is photosynthesis?")
        self.assertEqual(clean_transcript("Transcript: What is ATP?"), "What is ATP?")
        self.assertEqual(clean_transcript("**Transcription:**\n“ক্লোরোফিল কী?”"), "ক্লোরোফিল কী?")
        self.assertEqual(clean_transcript("```\nWhat is the Calvin cycle\n```"), "What is the Calvin cycle")
        self.assertEqual(clean_transcript("  photosynthesis   কী\n\n  কাজ করে?  "), "photosynthesis কী কাজ করে?")
        self.assertEqual(clean_transcript("NO_SPEECH"), "")
        self.assertEqual(clean_transcript("[NO_SPEECH]"), "")
        self.assertEqual(clean_transcript(""), "")
        # Quotes inside the text are kept.
        self.assertEqual(clean_transcript('He said "light" twice'), 'He said "light" twice')


class FakeModels:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            text=self.reply, candidates=[],
            usage_metadata=SimpleNamespace(prompt_token_count=420, candidates_token_count=12, total_token_count=432),
        )


@override_settings(GEMINI_API_KEY="g-key", OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True,
                   GEMINI_TEXT_MODEL="gemini-flash-lite-latest", GEMINI_CALL_DEADLINE=0)
class GeminiTranscribeTests(SimpleTestCase):
    def fake(self, **kwargs):
        models = FakeModels(**kwargs)
        patcher = mock.patch.object(GeminiClient, "_get_client", return_value=SimpleNamespace(models=models))
        patcher.start()
        self.addCleanup(patcher.stop)
        return models

    def test_sends_the_audio_and_the_prompt_and_cleans_the_reply(self):
        models = self.fake(reply='Transcript: "What does chlorophyll absorb?"')
        audio = make_wav(1.0)
        collector = ai_usage.UsageCollector()
        client = GeminiClient()
        with collector.activate():
            text = client.transcribe(audio, "audio/wav", "en")
        self.assertEqual(text, "What does chlorophyll absorb?")
        call = models.calls[0]
        self.assertEqual(call["model"], "gemini-flash-lite-latest")
        part, prompt = call["contents"]
        self.assertEqual(part.inline_data.data, audio)
        self.assertEqual(part.inline_data.mime_type, "audio/wav")
        self.assertIn("verbatim", prompt.lower())
        self.assertEqual(call["config"].temperature, 0.0)
        recorded = collector.claim()
        self.assertEqual([(c.operation, c.tokens_in, c.tokens_out) for c in recorded], [("transcribe", 420, 12)])
        self.assertEqual(client.last_model, "gemini-flash-lite-latest")

    def test_no_speech_is_an_empty_transcript(self):
        self.fake(reply="NO_SPEECH")
        self.assertEqual(GeminiClient().transcribe(make_wav(1.0), "audio/wav", "auto"), "")

    def test_an_empty_reply_is_an_empty_transcript(self):
        self.fake(reply="")
        self.assertEqual(GeminiClient().transcribe(make_wav(1.0), "audio/wav", "auto"), "")

    def test_a_failing_model_is_unavailable_not_a_crash(self):
        self.fake(error=RuntimeError("400 INVALID_ARGUMENT: bad audio"))
        with self.assertRaises(TranscriptionUnavailable) as caught:
            GeminiClient().transcribe(make_wav(1.0), "audio/wav", "auto")
        self.assertEqual(caught.exception.reason, "unavailable")

    @mock.patch("apps.ai_engine.gemini_client.time.sleep")
    def test_transient_failures_are_retried(self, _sleep):
        models = self.fake(error=RuntimeError("503 UNAVAILABLE"))
        with self.assertRaises(TranscriptionUnavailable):
            GeminiClient().transcribe(make_wav(1.0), "audio/wav", "auto")
        self.assertGreater(len(models.calls), 1)

    def test_local_provider_has_no_speech_model(self):
        models = self.fake(reply="never")
        for overrides in ({"AI_PROVIDER": "local"}, {"GEMINI_API_KEY": ""}):
            with self.subTest(**overrides), override_settings(**overrides):
                with self.assertRaises(TranscriptionUnavailable) as caught:
                    GeminiClient().transcribe(make_wav(1.0), "audio/wav", "auto")
                self.assertEqual(caught.exception.reason, "offline")
                self.assertIn("no model", str(caught.exception).lower())
        self.assertEqual(models.calls, [])

    def test_transcription_unavailable_is_an_engine_error(self):
        self.assertTrue(issubclass(TranscriptionUnavailable, AIEngineError))
        self.assertFalse(issubclass(GeminiError, TranscriptionUnavailable))
