"""The tutor solves the questions of an uploaded paper (apps/api/chat_solve.py).

The report: a student uploaded a Bangla maths model question paper and asked
"solve all the question by your self and teach me". The tutor searched the
web for that sentence and, with the model busy, quoted homework-helper sites
as "the relevant passages in your material".
"""

from __future__ import annotations

import json
from unittest import mock

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.tests_model_fallback import BUSY, FakeSDK, _chunk
from apps.api import chat_solve, chat_web
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession, Message
from apps.core.models import UsageEvent
from apps.documents.models import Document, DocumentPage

PAPER = b"%PDF-1.4 model question paper (Bangla maths)"
SOLUTION = ["### 1. Which expression is cyclic but not symmetric?\n", "The rule ... **Answer: (গ)**\n"]


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


@override_settings(GEMINI_API_KEY="g-key", AI_PROVIDER="auto", OPENROUTER_API_KEY="", AI_HTTP_PROXY="",
                   GEMINI_TEXT_MODEL="main-model", GEMINI_FALLBACK_MODELS=["spare-model"], AI_FALLBACK_ENABLED=True,
                   WEB_SEARCH_ENABLED=True, TUTOR_WEB_FALLBACK="auto", AI_EMBEDDINGS="local")
class SolvePaperTests(APITestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        GeminiClient._client = None
        self.addCleanup(setattr, GeminiClient, "_client", None)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="New chat")
        for patcher in (
            mock.patch("apps.ai_engine.gemini_client.time.sleep"),
            # The web must never be asked for a request about the student's own paper.
            mock.patch("apps.api.chat_web.search_web", side_effect=AssertionError("searched the web")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def sdk(self, outcomes):
        sdk = FakeSDK(outcomes)
        patcher = mock.patch.object(GeminiClient, "_get_client", return_value=sdk)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sdk

    def paper(self, title="Math_Model_Question_50marks", *, file_type="pdf", data=PAPER, status=Document.Status.READY,
              pages=3, summary="A mathematics model question paper with MCQ, creative and short questions."):
        document = Document(owner=self.user, course=self.course, title=title, original_filename=f"{title}.{file_type}",
                            file_type=file_type, file_size=len(data), status=status, page_count=pages, summary=summary)
        document.file.save(f"{title}.{file_type}", ContentFile(data), save=True)
        return document

    def ask(self, question, name="api:chat-ask-stream", **extra):
        return self.client.post(reverse(name, args=[str(self.session.id)]),
                                {"question": question, "course": str(self.course.id), **extra}, format="json")

    def test_the_reported_request_reads_the_paper_and_teaches_it(self):
        document = self.paper()
        sdk = self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve all the question by your self and teach me"))

        solving = next(e["solving"] for e in events if "solving" in e)
        self.assertEqual(solving["title"], "Math_Model_Question_50marks")
        self.assertEqual(solving["reads"], "file")
        self.assertEqual("".join(e["token"] for e in events if "token" in e), "".join(SOLUTION))
        done = events[-1]
        self.assertTrue(done["done"])
        self.assertFalse(done["verifying"])  # the model's working is no quote to check against the material
        answer = done["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.SOLUTION)
        self.assertEqual(answer["metadata"]["solve"]["document"], str(document.pk))
        self.assertFalse(answer["metadata"]["solve"]["truncated"])
        # The model read the file itself, with the student's words.
        contents = sdk.calls[0]["contents"]
        self.assertEqual(contents[0].inline_data.data, PAPER)
        self.assertIn("solve all the question by your self and teach me", contents[-1])
        self.assertIn("step by step", sdk.calls[0]["config"].system_instruction)
        self.assertEqual(UsageEvent.objects.filter(user=self.user, event_type=UsageEvent.EventType.CHAT_QUESTION).count(), 1)

    def test_the_first_reported_request_too(self):
        self.paper()
        self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve the questions of the attached PDF"))
        self.assertEqual(events[-1]["answer"]["answer_status"], Message.AnswerStatus.SOLUTION)

    def test_a_busy_model_hands_over_to_the_spare_model(self):
        self.paper()
        sdk = self.sdk({"main-model": [BUSY], "spare-model": [SOLUTION]})
        events = _events(self.ask("solve the questions"))
        self.assertEqual(events[-1]["answer"]["model_used"], "spare-model")
        self.assertEqual([c["model"] for c in sdk.calls], ["main-model", "main-model", "spare-model"])

    def test_an_answer_that_breaks_off_starts_again_on_the_spare_model(self):
        # Seen live: the first chunk came, then "503 ... high demand" mid-stream.
        self.paper()
        self.sdk({"main-model": [["### 1. Which expression is cyclic", BUSY]], "spare-model": [SOLUTION]})
        events = _events(self.ask("solve the questions"))
        self.assertIn({"reset": True}, events)
        answer = events[-1]["answer"]
        self.assertEqual(answer["content"], "".join(SOLUTION).strip())
        self.assertEqual(answer["model_used"], "spare-model")
        self.assertEqual(answer["metadata"]["solve"]["cut"], "")

    def test_an_answer_that_breaks_off_twice_says_the_model_was_busy_not_the_length(self):
        self.paper()
        self.sdk({"main-model": [["### 1. part", BUSY]], "spare-model": [["### 1. part again", BUSY]]})
        answer = _events(self.ask("solve the questions"))[-1]["answer"]
        self.assertIn("cut off here because the AI model is busy", answer["content"])
        self.assertNotIn("length limit", answer["content"])
        self.assertEqual(answer["metadata"]["solve"]["cut"], "busy")

    def test_with_every_model_busy_the_student_is_told_to_try_again_no_web_no_quotes(self):
        self.paper()
        self.sdk({"main-model": [BUSY], "spare-model": [BUSY]})
        events = _events(self.ask("solve the questions"))
        error = events[-1]["error"]
        self.assertEqual(error["code"], "solve_unavailable")
        self.assertIn("busy right now", error["message"])
        self.assertFalse(any("token" in e for e in events))
        # The failed turn is not kept: the student can simply ask again.
        self.assertFalse(Message.objects.filter(session=self.session).exists())

    @override_settings(AI_PROVIDER="local")
    def test_offline_mode_says_solving_needs_the_model(self):
        self.paper()
        sdk = self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve the questions"))
        self.assertIn("offline mode", events[-1]["error"]["message"])
        self.assertEqual(sdk.calls, [])

    def test_a_course_without_material_gets_a_reply_without_the_model(self):
        sdk = self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve the questions"))
        answer = events[-1]["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.CONVERSATION)
        self.assertIn("Upload the question paper", answer["content"])
        self.assertEqual(sdk.calls, [])

    def test_a_paper_still_processing_is_named(self):
        self.paper(title="Physics final 2024", status=Document.Status.PROCESSING)
        self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve the questions"))
        self.assertIn("“Physics final 2024” is still being processed", events[-1]["answer"]["content"])

    def test_the_paper_named_in_the_request_else_the_newest_question_paper(self):
        chemistry = self.paper(title="Chemistry final 2023", summary="")
        notes = self.paper(title="Lecture 4 notes", summary="Notes on organic reactions.")
        self.assertEqual(chat_solve.pick_document(self.course, "solve the questions")[0], chemistry)
        self.assertEqual(chat_solve.pick_document(self.course, "solve the questions of lecture 4")[0], notes)
        math = self.paper(title="Math model test")
        self.assertEqual(chat_solve.pick_document(self.course, "solve the questions")[0], math)

    def test_a_document_that_cannot_go_as_a_file_goes_as_its_text(self):
        document = self.paper(title="Assignment 2", file_type="docx", data=b"PK docx bytes")
        DocumentPage.objects.create(document=document, page_number=1, text="1. Define a cyclic expression. (2 marks)")
        sdk = self.sdk({"main-model": [SOLUTION]})
        events = _events(self.ask("solve the assignment"))
        self.assertEqual(next(e["solving"] for e in events if "solving" in e)["reads"], "text")
        contents = sdk.calls[0]["contents"]
        self.assertIsInstance(contents, str)
        self.assertIn("1. Define a cyclic expression.", contents)

    def test_an_answer_cut_at_the_length_limit_says_how_to_continue(self):
        self.paper()
        self.sdk({"main-model": [[_chunk("### 1 ...\n"), _chunk("### 2 ...", finish="MAX_TOKENS")]]})
        answer = _events(self.ask("solve the questions"))[-1]["answer"]
        self.assertIn("solve the rest from question N", answer["content"])
        self.assertTrue(answer["metadata"]["solve"]["truncated"])
        self.assertEqual(answer["metadata"]["solve"]["cut"], "length")

    def test_a_bangla_request_is_answered_in_bangla(self):
        self.paper()
        sdk = self.sdk({"main-model": [SOLUTION]})
        answer = _events(self.ask("প্রশ্নগুলোর সমাধান করো"))[-1]["answer"]
        self.assertEqual(answer["language"], "bn")
        self.assertIn("Answer in Bangla", sdk.calls[0]["config"].system_instruction)

    def test_hint_mode_asks_for_hints_not_answers(self):
        self.paper()
        sdk = self.sdk({"main-model": [SOLUTION]})
        _events(self.ask("solve the questions", answer_style="hint"))
        self.assertIn("Never give the final answer", sdk.calls[0]["config"].system_instruction)

    def test_the_plain_ask_endpoint_solves_too(self):
        self.paper()
        self.sdk({"main-model": [SOLUTION]})
        response = self.ask("solve the questions", name="api:chat-ask")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["answer"]["answer_status"], Message.AnswerStatus.SOLUTION)

    def test_a_classmate_solves_the_owners_paper(self):
        from apps.courses import access

        self.paper()
        access.join(self.other, access.share(self.course))
        session = ChatSession.objects.create(user=self.other, course=self.course, title="New chat")
        self.client.force_authenticate(self.other)
        self.sdk({"main-model": [SOLUTION]})
        response = self.client.post(reverse("api:chat-ask-stream", args=[str(session.id)]),
                                    {"question": "solve the questions", "course": str(self.course.id)}, format="json")
        self.assertTrue(hasattr(response, "streaming_content"), (response.status_code, getattr(response, "data", None)))
        self.assertEqual(_events(response)[-1]["answer"]["answer_status"], Message.AnswerStatus.SOLUTION)


class MaterialRequestsStayOffTheWebTests(APITestCase):
    @override_settings(WEB_SEARCH_ENABLED=True, TUTOR_WEB_FALLBACK="auto")
    def test_a_message_about_the_attached_file_offers_the_web_instead_of_searching_it(self):
        plan = chat_web.plan("what does the attached pdf say about vectors?")
        self.assertFalse(plan.searches)
        self.assertTrue(chat_web.available(plan))  # the "Search the web" button is still there
        self.assertIn("naming the topic", chat_web.not_found_message(plan, "en"))
        self.assertIn("solve the questions", chat_web.not_found_message(plan, "en"))
        # An explicit request still searches, and a general question still does.
        self.assertTrue(chat_web.plan("search the web for the attached pdf format").searches)
        self.assertTrue(chat_web.plan("who is the prime minister of bangladesh?").searches)

    def test_offline_the_web_results_are_quoted_as_web_results_not_as_the_material(self):
        from apps.ai_engine.rag import RAGService

        results = [{"title": "Prime Minister of Bangladesh - Wikipedia", "url": "https://en.wikipedia.org/wiki/PM",
                    "snippet": "Tarique Rahman is the current Prime Minister of Bangladesh."}]
        prompt, system = RAGService.web_answer_prompt("who is the prime minister of bangladesh?", results)
        text = GeminiClient(api_key="")._fallback_generate(prompt, system)
        self.assertNotIn("in your material", text)
        self.assertIn("quoted from the web results", text)
        self.assertIn("Tarique Rahman", text)

