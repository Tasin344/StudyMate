"""A busy Gemini model hands over to another; the tutor can stream an answer about a file.

On 2026-11-23 a student's question got four "503 This model is currently
experiencing high demand" replies in a row and fell back to the offline mode,
while gemini-3.1-flash-lite answered the same key in 2.5 s: each model has its
own capacity and free quota (GEMINI_FALLBACK_MODELS).
"""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.ai_engine.exceptions import AIEngineError, APIKeyMissingError
from apps.ai_engine.gemini_client import GeminiClient, GeminiError, _model_unavailable

BUSY = Exception("503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high "
                 "demand. Spikes in demand are usually temporary. Please try again later.', 'status': 'UNAVAILABLE'}}")
QUOTA = Exception("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota.'}}")
INVALID = Exception("400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Request contains an invalid argument.'}}")


def _chunk(text, finish=None):
    candidates = [SimpleNamespace(finish_reason=SimpleNamespace(name=finish), content=None)] if finish else []
    return SimpleNamespace(text=text, usage_metadata=None, candidates=candidates)


class FakeSDK:
    """One google.genai client whose answers depend on the model asked (a list per model)."""

    def __init__(self, outcomes: dict):
        self.outcomes = {model: list(items) for model, items in outcomes.items()}
        self.calls: list[dict] = []
        self.models = SimpleNamespace(generate_content_stream=self._stream, generate_content=self._generate)

    def _next(self, kwargs):
        self.calls.append(kwargs)
        queue = self.outcomes[kwargs["model"]]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def _stream(self, **kwargs):
        outcome = self._next(kwargs)

        def chunks():  # like the SDK: the request goes out on the first iteration
            if isinstance(outcome, Exception):
                raise outcome
            for piece in outcome:
                if isinstance(piece, Exception):  # breaks off mid-answer, as a busy model does
                    raise piece
                yield piece if isinstance(piece, SimpleNamespace) else _chunk(piece)
        return chunks()

    def _generate(self, **kwargs):
        outcome = self._next(kwargs)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text="".join(outcome), usage_metadata=None, candidates=[], prompt_feedback=None)


@override_settings(GEMINI_API_KEY="g-key", GEMINI_TEXT_MODEL="main-model", GEMINI_FALLBACK_MODELS=["spare-model"],
                   AI_HTTP_PROXY="", OPENROUTER_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True,
                   AI_EMBEDDINGS="local")
class GeminiModelFallbackTests(SimpleTestCase):
    def setUp(self):
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        for patcher in (mock.patch("apps.ai_engine.gemini_client.time.sleep"),
                        mock.patch.object(GeminiClient, "_note_response", return_value=(1, 1))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _client(self, outcomes):
        sdk = FakeSDK(outcomes)
        patcher = mock.patch.object(GeminiClient, "_get_client", return_value=sdk)
        patcher.start()
        self.addCleanup(patcher.stop)
        return GeminiClient(api_key="g-key"), sdk

    def test_a_busy_model_hands_the_stream_to_the_spare_model(self):
        client, sdk = self._client({"main-model": [BUSY], "spare-model": [["Chlorophyll ", "absorbs light."]]})
        text = "".join(client.generate_stream("STUDENT QUESTION: what does chlorophyll do?"))
        self.assertEqual(text, "Chlorophyll absorbs light.")
        self.assertFalse(client.use_fallback)
        self.assertEqual(client.active_model, "spare-model")
        # Two attempts on the busy model (not four), then the spare one.
        self.assertEqual([c["model"] for c in sdk.calls], ["main-model", "main-model", "spare-model"])

    def test_a_model_out_of_quota_hands_a_plain_call_to_the_spare_model(self):
        client, sdk = self._client({"main-model": [QUOTA], "spare-model": [["4"]]})
        self.assertEqual(client.generate("What is 2 + 2?"), "4")
        self.assertEqual(client.active_model, "spare-model")

    @override_settings(GEMINI_MODEL_REST=True, CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                                                "LOCATION": "model-rest"}})
    def test_a_model_out_of_quota_is_skipped_for_a_while(self):
        # Live QA run: with the main model's daily quota gone, every call spent two failed
        # attempts on it before the spare model answered.
        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)
        client, sdk = self._client({"main-model": [QUOTA], "spare-model": [["4"]]})
        client.generate("What is 2 + 2?")
        tried = len([c for c in sdk.calls if c["model"] == "main-model"])
        self.assertEqual(client.generate("What is 3 + 1?"), "4")
        self.assertEqual(len([c for c in sdk.calls if c["model"] == "main-model"]), tried)  # not asked again
        self.assertEqual(client.active_model, "spare-model")
        # When every model is resting, they are all tried anyway (a rest is no outage).
        cache.set("gemini:resting:spare-model", 1, 60)
        self.assertEqual(client._gemini_models(), ["main-model", "spare-model"])

    def test_when_every_model_is_busy_the_offline_answer_takes_over_as_before(self):
        client, sdk = self._client({"main-model": [BUSY], "spare-model": [BUSY]})
        text = "".join(client.generate_stream("STUDENT QUESTION: what is chlorophyll?"))
        self.assertTrue(client.use_fallback)
        self.assertTrue(text)
        self.assertEqual([c["model"] for c in sdk.calls].count("spare-model"), 4)

    def test_a_refused_request_is_not_handed_to_another_model(self):
        client, sdk = self._client({"main-model": [INVALID], "spare-model": [["never"]]})
        "".join(client.generate_stream("STUDENT QUESTION: what is chlorophyll?"))
        self.assertTrue(client.use_fallback)
        self.assertNotIn("spare-model", [c["model"] for c in sdk.calls])

    @override_settings(GEMINI_FALLBACK_MODELS=[])
    def test_without_spare_models_the_model_gets_four_attempts(self):
        client, sdk = self._client({"main-model": [BUSY]})
        "".join(client.generate_stream("STUDENT QUESTION: what is chlorophyll?"))
        self.assertEqual(len(sdk.calls), 4)

    def test_only_a_busy_or_exhausted_model_counts_as_unavailable(self):
        self.assertTrue(_model_unavailable(BUSY))
        self.assertTrue(_model_unavailable(QUOTA))
        self.assertTrue(_model_unavailable(Exception("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.")))
        self.assertFalse(_model_unavailable(INVALID))
        # The call's own deadline: the student has waited already; no second model.
        self.assertFalse(_model_unavailable(GeminiError("Gemini streaming timed out: 503 UNAVAILABLE")))

    # -- reading a file ------------------------------------------------------
    def test_the_file_goes_to_the_model_with_the_prompt(self):
        client, sdk = self._client({"main-model": [["**Answer:** ", "x = 2"]]})
        text = "".join(client.generate_stream_from_file(b"%PDF-1.4 paper", "application/pdf", "Solve it.",
                                                        system_instruction="You are a tutor."))
        self.assertEqual(text, "**Answer:** x = 2")
        contents = sdk.calls[0]["contents"]
        self.assertEqual(contents[-1], "Solve it.")
        self.assertEqual(contents[0].inline_data.data, b"%PDF-1.4 paper")
        self.assertEqual(contents[0].inline_data.mime_type, "application/pdf")
        self.assertEqual(client.active_model, "main-model")

    def test_reading_a_file_also_hands_over_from_a_busy_model(self):
        client, sdk = self._client({"main-model": [BUSY], "spare-model": [["Solved."]]})
        text = "".join(client.generate_stream_from_file(b"%PDF", "application/pdf", "Solve it."))
        self.assertEqual(text, "Solved.")
        self.assertEqual(client.active_model, "spare-model")

    def test_an_answer_cut_at_the_length_limit_says_so(self):
        client, _ = self._client({"main-model": [[_chunk("1. x = 2 "), _chunk("2. y", finish="MAX_TOKENS")]]})
        "".join(client.generate_stream_from_file(b"%PDF", "application/pdf", "Solve it."))
        self.assertEqual(client.last_finish_reason, "MAX_TOKENS")

    def test_every_model_busy_is_an_error_for_the_caller_not_an_offline_answer(self):
        client, _ = self._client({"main-model": [BUSY], "spare-model": [BUSY]})
        with self.assertRaises(AIEngineError):
            "".join(client.generate_stream_from_file(b"%PDF", "application/pdf", "Solve it."))

    def test_reading_scanned_pages_hands_over_from_a_busy_model_too(self):
        client, sdk = self._client({"main-model": [BUSY], "spare-model": [['{"pages": []}']]})
        self.assertEqual(client.read_pdf(b"%PDF", "Read the pages."), '{"pages": []}')
        self.assertEqual(client.active_model, "spare-model")

    @override_settings(AI_PROVIDER="local")
    def test_offline_mode_cannot_read_files(self):
        client = GeminiClient(api_key="g-key")
        self.assertFalse(client.can_read_files())
        with self.assertRaises(APIKeyMissingError):
            next(client.generate_stream_from_file(b"%PDF", "application/pdf", "Solve it."))

    def test_without_a_key_files_cannot_be_read(self):
        with override_settings(GEMINI_API_KEY=""):
            client = GeminiClient(api_key="")
            self.assertFalse(client.can_read_files())
            with self.assertRaises(APIKeyMissingError):
                next(client.generate_stream_from_file(b"%PDF", "application/pdf", "Solve it."))
