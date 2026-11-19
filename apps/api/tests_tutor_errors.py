"""The tutor's error replies: a student sees a short explanation, never the
provider's raw error (Google's HTML 403 page, SDK reprs, API keys in URLs)."""

from __future__ import annotations

from unittest import mock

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
