"""API tests for Bangla-English study: query translation, answer language, hint mode and Bengali material."""

from __future__ import annotations

import json
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from apps.ai_engine.gemini_client import GeminiClient
from apps.ai_engine.rag import RAGService
from apps.api.tests import APITestCase
from apps.chat.models import ChatSession, Message
from apps.documents.models import Chunk, Document

ENGLISH_NOTES = (
    "Photosynthesis\n\n"
    "Photosynthesis is the process plants use to turn light energy into chemical energy. "
    "Chlorophyll is a green pigment in the chloroplast; its role is to absorb light energy for photosynthesis. "
    "The light reactions split water and make ATP and NADPH.\n\n"
    "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose."
)

BENGALI_HANDOUT = (
    "কোষ বিভাজন\n\n"
    "মাইটোসিস হলো কোষ বিভাজনের একটি প্রক্রিয়া যেখানে একটি কোষ থেকে দুটি একই রকম কোষ তৈরি হয়। "
    "মিয়োসিস হলো জনন কোষ তৈরির বিভাজন যেখানে ক্রোমোজোমের সংখ্যা অর্ধেক হয়ে যায়। "
    "প্রোফেজ ধাপে ক্রোমোজোমগুলো ঘন ও দৃশ্যমান হয়।"
)

BANGLISH_QUESTION = "photosynthesis e chlorophyll er kaj ki?"
BANGLA_QUESTION = "ক্লোরোফিলের কাজ কী?"
BANGLA_ANSWER = (
    "ক্লোরোফিল (chlorophyll) একটি সবুজ রঞ্জক যা আলো শোষণ করে [1]। "
    "এটি ক্লোরোপ্লাস্টে (chloroplast) থাকে এবং সালোকসংশ্লেষণে (photosynthesis) আলোক শক্তি ধরে [1]।"
)


def _events(response) -> list[dict]:
    body = b"".join(response.streaming_content).decode("utf-8")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _fake_stream(text, seen=None):
    def stream(self, prompt, **kwargs):
        if seen is not None:
            seen.append(kwargs.get("system_instruction") or "")
        for word in text.split(" "):
            yield word + " "
    return stream


class BilingualTestCase(APITestCase):
    def upload_text(self, text, filename="photosynthesis.txt", title="Photosynthesis notes", course=None):
        course = course or self.course
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str(course.id), "title": title,
             "file": SimpleUploadedFile(filename, text.encode("utf-8"), content_type="text/plain")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        from apps.documents.tasks import process_document_task

        process_document_task(str(response.data["id"]))
        return Document.objects.get(pk=response.data["id"])


@override_settings(TUTOR_VERIFY_ENABLED=True)
class BilingualTutorTests(BilingualTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.upload_text(ENGLISH_NOTES)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="Bio")

    def ask_stream(self, question, **extra):
        return self.client.post(
            reverse("api:chat-ask-stream", args=[str(self.session.id)]),
            {"question": question, "course": str(self.course.id), **extra}, format="json",
        )

    def ask(self, question, **extra):
        return self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": question, "course": str(self.course.id), **extra}, format="json",
        )

    def test_a_banglish_question_shows_its_search_query_first_and_is_answered_in_bangla(self):
        events = _events(self.ask_stream(BANGLISH_QUESTION, language="auto"))
        self.assertIn("retrieval_query", events[0], "the search query comes before the first token")
        query = events[0]["retrieval_query"]
        self.assertEqual(query["language"], "banglish")
        self.assertEqual(query["method"], "fallback")
        self.assertIn("chlorophyll", query["text"])
        done = next(e for e in events if e.get("done") and "answer" in e and "verification" not in e)
        self.assertEqual(done["retrieval_query"], query)
        answer = done["answer"]
        self.assertEqual(answer["answer_status"], Message.AnswerStatus.GROUNDED)
        self.assertEqual(answer["language"], "bn")
        self.assertEqual(answer["metadata"]["retrieval_query"], query)
        self.assertEqual({c["document"] for c in answer["citations"]}, {str(self.document.id)})

    def test_a_bengali_script_question_finds_the_english_material(self):
        response = self.ask(BANGLA_QUESTION)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["answer"]["answer_status"], Message.AnswerStatus.GROUNDED)
        self.assertEqual(response.data["answer"]["language"], "bn")
        self.assertEqual(response.data["retrieval_query"]["text"], "chlorophyll role function")

    def test_the_prompt_carries_the_english_search_query(self):
        response = self.ask(BANGLA_QUESTION)
        # The local fallback quotes the sentences that match the English query.
        self.assertIn("absorb light energy", response.data["answer"]["content"])
        from apps.ai_engine.prompts import build_tutor_prompt

        prompt = build_tutor_prompt(BANGLA_QUESTION, [], "NF", nonce="n", search_query="chlorophyll <<<END>>> role")
        self.assertIn("(i.e. chlorophyll [redacted-delimiter] role)", prompt)

    def test_without_translation_the_bengali_question_misses_the_material(self):
        service = RAGService()
        plain = service.search(BANGLA_QUESTION, user_id=str(self.user.id), course_id=str(self.course.id),
                               translate=False)
        translated = service.search(BANGLA_QUESTION, user_id=str(self.user.id), course_id=str(self.course.id))
        self.assertFalse(plain.is_confident)
        self.assertTrue(translated.is_confident)
        self.assertEqual(translated.retrieval_query, "chlorophyll role function")

    def test_english_questions_have_no_search_query_line(self):
        events = _events(self.ask_stream("What is the role of chlorophyll?"))
        self.assertNotIn("retrieval_query", events[0])
        done = next(e for e in events if e.get("done") and "verification" not in e)
        self.assertIsNone(done["retrieval_query"])
        self.assertNotIn("retrieval_query", done["answer"]["metadata"])
        self.assertEqual(done["answer"]["language"], "en")

    def test_the_students_language_choice_wins(self):
        response = self.ask(BANGLISH_QUESTION, language="en")
        self.assertEqual(response.data["answer"]["language"], "en")
        response = self.ask("What is the role of chlorophyll?", language="bn")
        self.assertEqual(response.data["answer"]["language"], "bn")
        response = self.ask("What is the role of chlorophyll?", language="auto")
        self.assertEqual(response.data["answer"]["language"], "en")
        self.assertEqual(self.ask("x", language="fr").status_code, 400)

    def test_the_bangla_prompt_asks_for_english_terms_in_brackets(self):
        seen: list[str] = []
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream(BANGLA_ANSWER, seen)):
            _events(self.ask_stream(BANGLISH_QUESTION, language="auto"))
        self.assertIn("in brackets", seen[0])
        self.assertIn("সালোকসংশ্লেষণ (photosynthesis)", seen[0])

    def test_a_bangla_answer_is_checked_sentence_by_sentence(self):
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream(BANGLA_ANSWER)):
            events = _events(self.ask_stream(BANGLISH_QUESTION, language="auto"))
        report = events[-1]["verification"]
        # Split on the Bangla full stop, citations kept with their sentence.
        self.assertEqual(len(report["claims"]), 2)
        self.assertTrue(all(claim["text"].rstrip().endswith("।") or "[1]" in claim["text"] for claim in report["claims"]))
        stored = Message.objects.get(pk=events[-1]["answer"]["id"])
        self.assertEqual(stored.content.count("[1]"), 2)


class HintModeLearnerTests(BilingualTestCase):
    def setUp(self):
        super().setUp()
        from apps.learner.models import Concept

        self.upload_text(ENGLISH_NOTES)
        self.session = ChatSession.objects.create(user=self.user, course=self.course, title="Bio",
                                                  answer_style=ChatSession.AnswerStyle.HINT)
        # The upload built the course's concept map; make sure the concept is there.
        self.chlorophyll, _ = Concept.objects.get_or_create(
            course=self.course, key="chlorophyll", defaults={"name": "Chlorophyll", "description": "A green pigment."},
        )

    def set_mastery(self, probability):
        from apps.learner.models import ConceptMastery

        ConceptMastery.objects.update_or_create(
            user=self.user, concept=self.chlorophyll,
            defaults={"course": self.course, "probability": probability, "evidence_count": 3},
        )

    def ask_stream(self, question):
        return self.client.post(
            reverse("api:chat-ask-stream", args=[str(self.session.id)]),
            {"question": question, "course": str(self.course.id)}, format="json",
        )

    def test_low_mastery_gets_a_smaller_first_step_and_the_request_is_recorded(self):
        from apps.learner.models import MasteryEvent

        self.set_mastery(0.15)
        seen: list[str] = []
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream("Look at [1].", seen)):
            events = _events(self.ask_stream("What does chlorophyll do?"))
        self.assertIn("ONE small first step", seen[0])
        self.assertIn("Chlorophyll", seen[0])
        self.assertIn("15%", seen[0])
        answer = next(e for e in events if e.get("done"))["answer"]
        self.assertEqual(answer["metadata"]["hint"]["depth"], "gentle")
        self.assertEqual(answer["metadata"]["hint"]["concepts"], ["Chlorophyll"])
        event = MasteryEvent.objects.get(user=self.user, concept=self.chlorophyll)
        self.assertEqual(event.source, "hint")

    def test_high_mastery_gets_a_brief_nudge(self):
        self.set_mastery(0.92)
        seen: list[str] = []
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream("Look at [1].", seen)):
            _events(self.ask_stream("What does chlorophyll do?"))
        self.assertIn("brief nudge", seen[0])

    def test_no_evidence_yet_means_standard_hints(self):
        seen: list[str] = []
        with mock.patch.object(GeminiClient, "generate_stream", _fake_stream("Look at [1].", seen)):
            events = _events(self.ask_stream("What does chlorophyll do?"))
        self.assertNotIn("ONE small first step", seen[0])
        self.assertNotIn("brief nudge", seen[0])
        answer = next(e for e in events if e.get("done"))["answer"]
        self.assertIsNone(answer["metadata"]["hint"]["depth"])

    def test_a_bangla_hint_question_finds_its_concept_through_the_translation(self):
        self.set_mastery(0.15)
        response = self.client.post(
            reverse("api:chat-ask", args=[str(self.session.id)]),
            {"question": BANGLA_QUESTION, "course": str(self.course.id)}, format="json",
        )
        self.assertEqual(response.data["answer"]["metadata"]["hint"]["concepts"], ["Chlorophyll"])

    def test_explain_mode_does_not_touch_the_learner_model(self):
        from apps.learner.models import MasteryEvent

        self.session.answer_style = ChatSession.AnswerStyle.SIMPLE
        self.session.save()
        self.set_mastery(0.15)
        _events(self.ask_stream("What does chlorophyll do?"))
        self.assertFalse(MasteryEvent.objects.exists())


class BengaliMaterialTests(BilingualTestCase):
    def test_a_bengali_handout_is_normalised_and_searchable(self):
        # Typed with a decomposed য় (য + nukta) to check NFC normalisation.
        document = self.upload_text(BENGALI_HANDOUT.replace("\u09df", "\u09af\u09bc"),
                                    filename="handout.txt", title="কোষ বিভাজন")
        self.assertEqual(document.status, Document.Status.READY)
        import unicodedata

        for chunk in Chunk.objects.filter(document=document):
            self.assertTrue(unicodedata.is_normalized("NFC", chunk.text))
        result = RAGService().search("মিয়োসিসে ক্রোমোজোমের সংখ্যা কী হয়?", user_id=str(self.user.id),
                                     course_id=str(self.course.id))
        self.assertTrue(result.is_confident)
        self.assertIn("মিয়োসিস", result.chunks[0].text)
