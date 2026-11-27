"""Follow-up turns in the tutor chat (apps/api/chat_context.py).

Live QA run 2026-11-24: "and NADPH?" went to the web, "Why is it important?" was searched on the
web word for word, "আরও সহজ করে বলো" got "the material does not say", and "explain the second
step again more simply" after a worked solution returned a web page on a 12-step programme.
"""

from __future__ import annotations

import json
from unittest import mock

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.tests_model_fallback import FakeSDK
from apps.api.tests import APITestCase
from apps.api.tests_bilingual import BilingualTestCase
from apps.chat.models import ChatSession, Message
from apps.documents.models import Document

NOTES = ("Photosynthesis\n\nChlorophyll absorbs red and blue light in the chloroplast and reflects green light. "
         "The light-dependent reactions make ATP and NADPH. The Calvin cycle uses ATP and NADPH to fix carbon "
         "dioxide into sugar in the stroma.")


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


class FollowUpTests(BilingualTestCase):
    def setUp(self):
        super().setUp()
        self.upload_text(NOTES)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="Chat")
        patcher = mock.patch("apps.api.chat_web.search_web", side_effect=AssertionError("searched the web"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, question):
        return _events(self.client.post(reverse("api:chat-ask-stream", args=[str(self.session.id)]),
                                        {"question": question, "course": str(self.course.id)}, format="json"))

    @staticmethod
    def done(events):
        return next(e for e in events if e.get("done"))["answer"]

    def test_a_follow_up_is_searched_and_answered_with_the_question_it_follows(self):
        self.assertEqual(self.done(self.ask("What does chlorophyll absorb?"))["answer_status"], "grounded")
        events = self.ask("Explain it more simply")
        understood = next(e["retrieval_query"] for e in events if e.get("retrieval_query"))
        self.assertEqual(understood["method"], "follow_up")
        self.assertIn("chlorophyll", understood["text"])
        answer = self.done(events)
        self.assertEqual(answer["answer_status"], "grounded")
        self.assertIn("chlorophyll", answer["metadata"]["follow_up"]["standalone"])
        self.assertEqual(answer["metadata"]["retrieval_query"]["method"], "follow_up")
        # The student's own words are what the chat shows.
        self.assertEqual(Message.objects.filter(session=self.session, role="user").last().content,
                         "Explain it more simply")

    def test_the_models_rewrite_is_what_is_searched(self):
        from apps.ai_engine.rag import RAGService

        self.ask("What does chlorophyll absorb?")
        original = RAGService.search
        with mock.patch("apps.api.chat_context.standalone_question",
                        return_value=("What does NADPH do in photosynthesis?", "model")) as rewrite, \
             mock.patch.object(RAGService, "search", autospec=True, side_effect=original) as search:
            answer = self.done(self.ask("and NADPH?"))
        rewrite.assert_called_once()
        self.assertEqual(rewrite.call_args.args[:2], ("and NADPH?", "What does chlorophyll absorb?"))
        self.assertEqual(search.call_args.args[1], "What does NADPH do in photosynthesis?")
        self.assertEqual(answer["answer_status"], "grounded")

    def test_a_chain_of_follow_ups_keeps_the_first_topic(self):
        self.ask("What does the Calvin cycle use?")
        self.ask("Explain it more simply")
        events = self.ask("Why is it important?")
        understood = next(e["retrieval_query"] for e in events if e.get("retrieval_query"))
        self.assertEqual(understood["text"], "Why is it important? (about: What does the Calvin cycle use?)")

    def test_a_first_message_or_one_after_small_talk_is_a_question_of_its_own(self):
        self.ask("hi")
        events = self.ask("how does it work?")
        self.assertFalse(any((e.get("retrieval_query") or {}).get("method") == "follow_up" for e in events))

    def test_a_bangla_follow_up(self):
        self.ask("What does chlorophyll absorb?")
        events = self.ask("আরও সহজ করে বলো")
        understood = next(e["retrieval_query"] for e in events if e.get("retrieval_query"))
        self.assertIn("chlorophyll", understood["text"])
        self.assertNotEqual(self.done(events)["answer_status"], "not_found")

    def test_the_plain_ask_endpoint_follows_up_too(self):
        self.ask("What does chlorophyll absorb?")
        response = self.client.post(reverse("api:chat-ask", args=[str(self.session.id)]),
                                    {"question": "Give me an example", "course": str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("chlorophyll", response.data["answer"]["metadata"]["follow_up"]["standalone"])


PAPER = b"%PDF-1.4 model question paper"
SOLUTION = ["### 1. Find the roots\n", "Step 1: write the equation. Step 2: factorise (x - 2)(x - 3) = 0.\n"]


@override_settings(GEMINI_API_KEY="g-key", AI_PROVIDER="auto", OPENROUTER_API_KEY="", AI_HTTP_PROXY="",
                   GEMINI_TEXT_MODEL="main-model", GEMINI_FALLBACK_MODELS=["spare-model"], AI_FALLBACK_ENABLED=True,
                   WEB_SEARCH_ENABLED=True, TUTOR_WEB_FALLBACK="auto", AI_EMBEDDINGS="local")
class SolutionFollowUpTests(APITestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        for patcher in (mock.patch("apps.ai_engine.gemini_client.time.sleep"),
                        mock.patch("apps.api.chat_web.search_web", side_effect=AssertionError("searched the web"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="New chat")
        self.document = Document(owner=self.user, course=self.course, title="Model_Question", file_type="pdf",
                                 original_filename="Model_Question.pdf", file_size=len(PAPER),
                                 status=Document.Status.READY, page_count=2, summary="A model question paper.")
        self.document.file.save("Model_Question.pdf", ContentFile(PAPER), save=True)

    def ask(self, question):
        return _events(self.client.post(reverse("api:chat-ask-stream", args=[str(self.session.id)]),
                                        {"question": question, "course": str(self.course.id)}, format="json"))

    def test_explain_a_step_again_goes_back_to_the_paper_and_the_solution(self):
        sdk = FakeSDK({"main-model": [SOLUTION, ["Explain step 2 of the solution to question 1 again, more simply."],
                                      ["Step 2 again: we look for two numbers ..."]]})
        with mock.patch.object(GeminiClient, "_get_client", return_value=sdk):
            self.ask("solve all the question by your self and teach me")
            events = self.ask("explain the second step again more simply")
        solving = next(e["solving"] for e in events if "solving" in e)
        self.assertTrue(solving["follow_up"])
        self.assertEqual(solving["document"], str(self.document.pk))
        answer = next(e for e in events if e.get("done"))["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION)
        self.assertIn("Step 2 again", answer["content"])
        sent = json.dumps(sdk.calls[-1]["contents"], default=str)
        self.assertIn("factorise (x - 2)(x - 3)", sent)  # the earlier solution went back to the model
        self.assertIn("Explain step 2 of the solution", sent)
