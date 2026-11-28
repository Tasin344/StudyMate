"""Fresh quizzes through the API (local provider): new passages and new questions every time."""

from __future__ import annotations

import itertools
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.ai_engine import quiz_freshness as fresh
from apps.ai_engine.schemas import GeneratedQuestion, QuizOutput
from apps.ai_engine.tests_quiz_freshness import FACTS
from apps.api.tests import APITestCase
from apps.core import usage as ai_usage
from apps.core.models import UsageEvent
from apps.documents.models import Document
from apps.quizzes.freshness import quiz_history
from apps.quizzes.models import Question, Quiz

STRUCTURED = "apps.ai_engine.gemini_client.GeminiClient.generate_structured"


def mcq(text, answer):
    return GeneratedQuestion(question=text, options=[answer, "Other one", "Other two", "Other three"], correct_index=0,
                             explanation="Because.", topic="Biology")


class FreshQuizAPITestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.upload_notes()

    def upload_notes(self, course=None, second=False):
        from apps.documents.tasks import process_document_task

        facts = list(reversed(FACTS)) if second else FACTS
        tail = "is summarised again in the revision sheet" if second else "is tested often"
        body = "\n\n".join(
            f"{fact} This idea is part of passage {index} of the biology notes and it {tail}."
            for index, fact in enumerate(facts)
        )
        response = self.client.post(
            reverse("api:document-upload"),
            {"course": str((course or self.course).id), "title": "Biology notes",
             "file": SimpleUploadedFile("biology.txt", body.encode(), content_type="text/plain")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        process_document_task(str(response.data["id"]))
        document = Document.objects.get(pk=response.data["id"])
        self.assertEqual(document.status, "ready", document.status_message)
        return document

    def quiz(self, client=None, **data):
        payload = {"course": str(self.course.id), "count": 5, **data}
        return (client or self.client).post(reverse("api:generate-quiz"), payload, format="json")

    @staticmethod
    def marks(quiz_id):
        return [fresh.question_fingerprint(q) for q in Question.objects.filter(quiz_id=quiz_id)]


class FreshQuizTests(FreshQuizAPITestCase):
    def test_two_quizzes_in_a_row_use_different_passages_and_ask_new_questions(self):
        first = self.quiz()
        second = self.quiz()
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        one, two = Quiz.objects.get(pk=first.data["id"]), Quiz.objects.get(pk=second.data["id"])
        self.assertEqual(len(one.source_chunks), 12)
        self.assertEqual(len(two.source_chunks), 12)
        self.assertFalse(set(one.source_chunks) & set(two.source_chunks))
        self.assertEqual(len(first.data["questions"]), 5)
        self.assertEqual(len(second.data["questions"]), 5)
        for left, right in itertools.product(self.marks(one.pk), self.marks(two.pk)):
            self.assertFalse(fresh.is_duplicate(left, right), (left.text, right.text))
        self.assertEqual(one.generation_settings,
                         {"kind": "generated", "count": 5, "difficulty": "medium", "document_ids": [], "topic_hint": ""})
        self.assertEqual(first.data["generation_settings"]["count"], 5)
        self.assertEqual(first.data["freshness"]["requested"], 5)
        self.assertEqual(first.data["freshness"]["created"], 5)

    def test_after_the_whole_course_the_least_recently_used_passages_come_back_without_repeats(self):
        ids = [self.quiz().data["id"] for _ in range(3)]
        one, two, three = (Quiz.objects.get(pk=i) for i in ids)
        # All 24 passages were used once: the third quiz is written from the first quiz's (the
        # longest ago); a top-up, if any, adds passages after them.
        self.assertEqual(set(three.source_chunks[:12]), set(one.source_chunks))
        asked = [mark for quiz_id in ids for mark in self.marks(quiz_id)]
        self.assertGreaterEqual(len(asked), 12)
        for left, right in itertools.combinations(asked, 2):
            self.assertFalse(fresh.is_duplicate(left, right), (left.text, right.text))

    def test_the_prompt_carries_the_previous_stems(self):
        first = self.quiz()
        stems = [q["text"] for q in first.data["questions"]]
        prompts = []
        real = __import__("apps.ai_engine.gemini_client", fromlist=["GeminiClient"]).GeminiClient.generate_structured

        def spy(client, prompt, **kwargs):
            prompts.append(prompt)
            return real(client, prompt, **kwargs)

        with mock.patch(STRUCTURED, autospec=True, side_effect=spy):
            self.assertEqual(self.quiz().status_code, 201)
        listed = fresh.stems_from_prompt(prompts[0])
        for stem in stems:
            self.assertIn(fresh._prompt_stem(stem), listed)

    def test_document_ids_and_topic_hint_are_kept(self):
        other = self.upload_notes(second=True)
        response = self.quiz(document_ids=[str(other.id)])
        self.assertEqual(response.status_code, 201, response.data)
        quiz = Quiz.objects.get(pk=response.data["id"])
        self.assertEqual(quiz.generation_settings["document_ids"], [str(other.id)])
        self.assertEqual(list(quiz.source_documents.values_list("pk", flat=True)), [other.pk])
        own = set(self.rag_ids(other))
        self.assertTrue(set(quiz.source_chunks) <= own)

        topical = self.quiz(topic_hint="osmosis membrane water", count=2)
        self.assertEqual(topical.status_code, 201, topical.data)
        self.assertEqual(Quiz.objects.get(pk=topical.data["id"]).generation_settings["topic_hint"], "osmosis membrane water")

    def rag_ids(self, document):
        from apps.ai_engine.vector_store import VectorStore

        found = VectorStore().collection.get(where={"document_id": str(document.id)})
        return found["ids"]

    def test_a_classmate_gets_fresh_quizzes_from_the_shared_material(self):
        from apps.courses import access
        from rest_framework.test import APIClient

        access.join(self.other, access.share(self.course))
        mate = APIClient()
        mate.force_authenticate(self.other)
        response = self.quiz(client=mate)
        self.assertEqual(response.status_code, 201, response.data)
        quiz = Quiz.objects.get(pk=response.data["id"])
        self.assertEqual(quiz.user, self.other)
        self.assertTrue(set(quiz.source_chunks) <= set(self.rag_ids(self.document)))
        # The owner's own history is not the classmate's.
        self.assertEqual(quiz_history(self.user, self.course).stems, [])

    def test_material_with_nothing_new_left_is_a_422_no_new_questions_offline_too(self):
        # The offline writer skips earlier questions itself (nothing is "dropped"): still no_new_questions.
        from apps.courses.models import Course
        from apps.documents.tasks import process_document_task

        tiny = Course.objects.create(owner=self.user, code="TINY101", title="Tiny")
        body = ("A vector database stores embeddings for similarity search.\n"
                "Chunking splits a long document into overlapping fragments.\n"
                "Cosine similarity ranks the most relevant passages first.\n")
        upload = self.client.post(reverse("api:document-upload"), {
            "course": str(tiny.id), "title": "Tiny notes",
            "file": SimpleUploadedFile("tiny.txt", body.encode(), content_type="text/plain")}, format="multipart")
        process_document_task(str(upload.data["id"]))
        made, answer = [], None
        for _ in range(6):  # three sentences: a few quizzes (new question kinds) and the material is used up
            answer = self.quiz(course=str(tiny.id), count=5)
            if answer.status_code != 201:
                break
            made.append(answer.data["id"])
        self.assertTrue(made)
        self.assertEqual(answer.status_code, 422, answer.data)
        self.assertEqual(answer.data["error"]["code"], "no_new_questions")
        asked = [mark for quiz_id in made for mark in self.marks(quiz_id)]
        for left, right in itertools.combinations(asked, 2):
            self.assertFalse(fresh.is_duplicate(left, right), (left.text, right.text))
        with mock.patch("apps.dashboard.analytics.weak_topics_for", return_value=[{"topic": "chunking"}]):
            practice = self.client.post(reverse("api:quiz-practice-weak-topics"),
                                        {"course": str(tiny.id), "count": 4}, format="json")
        self.assertEqual(practice.status_code, 422, practice.data)
        self.assertEqual(practice.data["error"]["code"], "no_new_questions")
        self.assertEqual(Quiz.objects.filter(course=tiny).count(), len(made))


class FreshQuizModelCallTests(FreshQuizAPITestCase):
    """The model is scripted here; the passages are real."""

    def test_everything_already_asked_is_a_422_no_new_questions(self):
        output = QuizOutput(questions=[mcq("Which pigment absorbs light?", "Chlorophyll"),
                                       mcq("Where does respiration happen?", "Mitochondria")])
        with mock.patch(STRUCTURED, return_value=output) as structured:
            self.assertEqual(self.quiz(count=2).status_code, 201)
            response = self.quiz(count=2)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data["error"]["code"], "no_new_questions")
        self.assertNotIn("Gemini", response.data["error"]["message"])
        self.assertEqual(structured.call_count, 3)  # 1 + (1 and one top-up)
        self.assertEqual(Quiz.objects.filter(user=self.user).count(), 1)

    def test_no_questions_at_all_is_still_a_422_no_questions(self):
        with mock.patch(STRUCTURED, return_value=QuizOutput(questions=[])):
            response = self.quiz(count=3)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data["error"]["code"], "no_questions")
        self.assertEqual(response.data["error"]["message"], "The AI could not create questions from this material.")

    def test_a_top_up_fills_the_quiz_and_both_calls_are_billed(self):
        outputs = iter([
            QuizOutput(questions=[mcq("Which pigment absorbs light?", "Chlorophyll"),
                                  mcq("Which pigment absorbs the light?", "Chlorophyll")]),
            QuizOutput(questions=[mcq("What do stomata let in?", "Carbon dioxide"),
                                  mcq("What does xylem carry?", "Water")]),
        ])

        def scripted(*args, **kwargs):
            ai_usage.note_model_call("generate_structured", "gemini-flash-lite-latest", 1000, 200)
            return next(outputs)

        with mock.patch(STRUCTURED, side_effect=scripted) as structured:
            response = self.quiz(count=3)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(structured.call_count, 2)
        self.assertEqual([q["text"] for q in response.data["questions"]],
                         ["Which pigment absorbs light?", "What do stomata let in?", "What does xylem carry?"])
        self.assertEqual(response.data["freshness"], {"requested": 3, "created": 3, "repeats_dropped": 1, "top_up": True})
        event = UsageEvent.objects.get(user=self.user, event_type=UsageEvent.EventType.QUIZ_GENERATED)
        self.assertEqual(event.metadata["ai_usage"]["calls"], 2)
        self.assertEqual((event.tokens_in, event.tokens_out), (2000, 400))
        self.assertTrue(event.metadata["freshness"]["top_up"])
        quiz = Quiz.objects.get(pk=response.data["id"])
        self.assertGreater(len(quiz.source_chunks), 12)

    def test_weak_topic_practice_is_fresh_too(self):
        first = self.quiz(count=2)
        self.assertEqual(first.status_code, 201)
        old = first.data["questions"][0]["text"]
        prompts = []

        def scripted(client_self, prompt, **kwargs):
            prompts.append(prompt)
            return QuizOutput(questions=[
                GeneratedQuestion(question=old, question_type="short_answer", answer_text="Copied"),
                mcq("Which side does osmosis move water towards?", "The concentrated side"),
            ])

        with mock.patch("apps.dashboard.analytics.weak_topics_for", return_value=[{"topic": "osmosis"}]), \
                mock.patch(STRUCTURED, autospec=True, side_effect=scripted):
            response = self.client.post(reverse("api:quiz-practice-weak-topics"),
                                        {"course": str(self.course.id), "count": 1}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn(fresh._prompt_stem(old), fresh.stems_from_prompt(prompts[0]))
        self.assertEqual([q["text"] for q in response.data["questions"]], ["Which side does osmosis move water towards?"])
        quiz = Quiz.objects.get(pk=response.data["id"])
        self.assertEqual(quiz.source, Quiz.Source.WEAK_TOPICS)
        self.assertTrue(quiz.source_chunks)
        self.assertEqual(quiz.generation_settings, {"kind": "weak_topics", "count": 1, "difficulty": "medium"})
