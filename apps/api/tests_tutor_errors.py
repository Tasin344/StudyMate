"""The tutor's error replies: a student sees a short explanation, never the
provider's raw error (Google's HTML 403 page, SDK reprs, API keys in URLs)."""

from __future__ import annotations

from unittest import mock

from django.test import override_settings

from apps.ai_engine.exceptions import GeminiError, RateLimitError
from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.rag import RAGService
from apps.api.tests_ai_limits import _ask, _ask_stream, _ChatBase, _sse_events
from apps.chat.models import Message

GOOGLE_BLOCK = GeminiError(
    "Gemini streaming failed: 403 Forbidden. {'message': '<!DOCTYPE html><title>Error 403 (Forbidden)!!1</title>"
    "<p>Your client does not have permission to get URL', 'status': 'Forbidden'}"
)


class TutorErrorMessageTests(_ChatBase):
    def _assert_friendly(self, message: str):
        self.assertNotIn("<!DOCTYPE", message)
        self.assertNotIn("403", message)
        self.assertNotIn("Gemini", message)
        self.assertIn("try again", message.lower())

    def test_a_streamed_answer_that_fails_sends_a_plain_message(self):
        def broken(*args, **kwargs):
            raise GOOGLE_BLOCK
            yield  # pragma: no cover

        before = Message.objects.count()
        with mock.patch.object(GeminiClient, "generate_stream", side_effect=broken):
            events = _sse_events(_ask_stream(self.client, self.session, self.course))
        error = events[-1]["error"]
        self.assertEqual(error["code"], "ai_error")
        self._assert_friendly(error["message"])
        self.assertEqual(Message.objects.count(), before, "the failed question is not kept")

    def test_a_failed_answer_returns_a_plain_message(self):
        with mock.patch.object(RAGService, "answer_question", side_effect=GOOGLE_BLOCK):
            response = _ask(self.client, self.session, self.course)
        self.assertEqual(response.status_code, 503)
        self._assert_friendly(response.data["error"]["message"])

    def test_a_rate_limit_says_so(self):
        with mock.patch.object(RAGService, "answer_question", side_effect=RateLimitError("429 RESOURCE_EXHAUSTED")):
            response = _ask(self.client, self.session, self.course)
        message = response.data["error"]["message"]
        self.assertIn("busy", message.lower())
        self.assertNotIn("RESOURCE_EXHAUSTED", message)


@override_settings(GEMINI_FALLBACK_MODELS=["spare-model"])
class AnswerThatBreaksOffTests(_ChatBase):
    """Seen live: Gemini sent the first chunk, then "503 ... high demand" mid-stream. The partial
    answer was stored as a complete one and checked sentence by sentence."""

    def _fake(self, breaks: int):
        calls = []

        def fake(client, prompt, *, system_instruction=None, temperature=0.4, max_output_tokens=4096, model=None,
                 json_output=False):
            calls.append(model)
            client.last_stream_truncated = False
            if len(calls) <= breaks:
                yield "Chlorophyll absorbs "
                client.last_stream_truncated = True  # what the client records when the stream broke off
                return
            yield "Chlorophyll absorbs light energy for photosynthesis."
        return fake, calls

    def test_it_starts_again_on_the_next_model_and_the_app_drops_the_partial_text(self):
        fake, calls = self._fake(breaks=1)
        with mock.patch.object(GeminiClient, "generate_stream", autospec=True, side_effect=fake):
            events = _sse_events(_ask_stream(self.client, self.session, self.course))
        self.assertIn({"reset": True}, events)
        self.assertEqual(calls, [None, "spare-model"])
        answer = next(e for e in events if e.get("done"))["answer"]
        self.assertEqual(answer["content"], "Chlorophyll absorbs light energy for photosynthesis.")
        self.assertNotIn("cut", answer["metadata"])

    def test_broken_twice_it_says_it_was_cut_off_and_is_not_checked_as_a_whole_answer(self):
        fake, _ = self._fake(breaks=2)
        with mock.patch.object(GeminiClient, "generate_stream", autospec=True, side_effect=fake):
            events = _sse_events(_ask_stream(self.client, self.session, self.course))
        done = next(e for e in events if e.get("done"))
        self.assertTrue(done["answer"]["content"].startswith("Chlorophyll absorbs"))
        self.assertIn("cut off here because the AI model is busy", done["answer"]["content"])
        self.assertEqual(done["answer"]["metadata"]["cut"], "busy")
        self.assertFalse(done["verifying"])

