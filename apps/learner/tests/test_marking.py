"""Answer marking (apps/learner/marking.py): a written answer to an exam question,
marked out of the question's marks against the student's own material.

The model is faked: these tests pin what StudyMate does with its reply - the
scheme always adds up to the question's marks, awards are clamped and rounded
to half marks, quotes must be the student's own words, sources must be passages
that were in the prompt - plus photo reading, mastery evidence and the API.
"""

from __future__ import annotations

import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.generation import GenerationContext
from apps.learner import marking
from apps.learner.models import Concept, MasteryEvent, PastPaper, PastQuestion, PastQuestionConcept, WrittenAnswer
from apps.learner.tests.factories import make_course, make_user

ANSWER = (
    "Photolysis is the splitting of water by light energy in photosystem II. "
    "It releases oxygen as a by-product. The electrons replace those lost by chlorophyll."
)
CONTEXTS = [
    {"text": "Photolysis splits water into protons, electrons and oxygen using light energy.",
     "document_title": "Light reactions.pdf", "document_id": "doc-1", "page_number": 4, "page_label": "Page"},
    {"text": "The electrons from photolysis replace the electrons that photosystem II lost.",
     "document_title": "Light reactions.pdf", "document_id": "doc-1", "page_number": 5, "page_label": "Page"},
    {"text": "The protons build the gradient that drives ATP synthase.",
     "document_title": "Light reactions.pdf", "document_id": "doc-1", "page_number": 6, "page_label": "Page"},
]


def reply(points, **extra):
    return marking.MarkedAnswer.model_validate({
        "points": points, "errors": extra.get("errors", []), "comment": extra.get("comment", "A fair answer."),
        "model_answer": extra.get("model_answer", "Photolysis is ..."), "next_time": extra.get("next_time", "Add ATP."),
    })


def fake_service(output, contexts=CONTEXTS):
    service = mock.Mock()
    service.build_context.return_value = GenerationContext(contexts=list(contexts), top_similarity=0.8)
    service.mark_written_answer.return_value = output
    return mock.patch("apps.learner.marking.GenerationService", return_value=service), service


class _Base(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user, code="BIO 101", title="Photosynthesis")
        self.photolysis = Concept.objects.create(course=self.course, name="Photolysis", key="photolysis")
        self.light = Concept.objects.create(course=self.course, name="Light-dependent reactions",
                                            key="light-dependent reactions")
        self.paper = PastPaper.objects.create(owner=self.user, course=self.course, year=2022, term="Final",
                                              original_filename="2022.pdf", file="past_papers/x.pdf", file_type="pdf",
                                              status=PastPaper.Status.READY)
        self.question = PastQuestion.objects.create(
            paper=self.paper, course=self.course, number="1(b)", order=1, marks=8,
            text="Explain photolysis of water. Why is it essential for the light-dependent reactions?")
        for concept in (self.photolysis, self.light):
            PastQuestionConcept.objects.create(question=self.question, concept=concept)


class SchemeTests(_Base):
    def test_the_scheme_adds_up_to_the_questions_marks_and_awards_are_half_marks(self):
        output = reply([
            # The model's scheme adds up to 10, not 8, and one award is over its point.
            {"point": "Photolysis splits water using light", "marks": 4, "awarded": 4,
             "status": "made", "quote": "the splitting of water by light energy", "source": 1},
            {"point": "Oxygen is released", "marks": 2, "awarded": 3, "status": "made",
             "quote": "It releases oxygen as a by-product", "source": 1},
            {"point": "Electrons replace those lost by PSII", "marks": 2, "awarded": 1.3, "status": "partial",
             "quote": "The electrons replace those lost by chlorophyll", "source": 2},
            {"point": "Protons drive ATP synthesis", "marks": 2, "awarded": 0, "status": "missing",
             "quote": "", "source": 3},
        ])
        patcher, _ = fake_service(output)
        with patcher:
            attempt = marking.mark(self.user, self.course, question=self.question.text, marks=8, answer=ANSWER,
                                   past_question=self.question)
        points = attempt.result["points"]
        # 4:2:2:2 rescaled to 8 is 3.2:1.6:1.6:1.6; in half marks (largest remainder) 3.5:1.5:1.5:1.5.
        self.assertEqual([p["marks"] for p in points], [3.5, 1.5, 1.5, 1.5])
        self.assertEqual(sum(p["marks"] for p in points), 8)
        # Each award keeps its share of its point (3 of 2 is capped at all of it), in half marks.
        self.assertEqual([p["awarded"] for p in points], [3.5, 1.5, 1.0, 0.0])
        self.assertEqual(attempt.awarded, 6.0)
        self.assertEqual(attempt.marks, 8)
        self.assertEqual([p["status"] for p in points], ["made", "made", "partial", "missing"])

    def test_quotes_must_be_the_students_words_and_sources_passages_in_the_prompt(self):
        output = reply([
            {"point": "Photolysis splits water", "marks": 4, "awarded": 4, "status": "made",
             "quote": "photolysis is THE splitting of water", "source": 1},  # case/spacing differ: kept
            {"point": "ATP", "marks": 4, "awarded": 2, "status": "partial",
             "quote": "ATP synthase is driven by protons", "source": 9},  # invented quote, unknown passage
        ])
        patcher, _ = fake_service(output)
        with patcher:
            attempt = marking.mark(self.user, self.course, question="Explain photolysis.", marks=8, answer=ANSWER)
        first, second = attempt.result["points"]
        self.assertEqual(first["quote"], "photolysis is THE splitting of water")
        self.assertEqual(first["source"], {"document": "doc-1", "title": "Light reactions.pdf", "page": 4})
        self.assertEqual(second["quote"], "")
        self.assertIsNone(second["source"])
        # A point awarded without any words of the student's to show for it keeps its marks
        # (the model read the whole answer), but it is shown without a quote.
        self.assertEqual(second["awarded"], 2.0)

    def test_status_follows_the_award(self):
        output = reply([
            {"point": "A", "marks": 4, "awarded": 0, "status": "made", "quote": "", "source": 1},
            {"point": "B", "marks": 4, "awarded": 4, "status": "missing", "quote": "", "source": 1},
        ])
        patcher, _ = fake_service(output)
        with patcher:
            attempt = marking.mark(self.user, self.course, question="Explain photolysis.", marks=8, answer=ANSWER)
        self.assertEqual([p["status"] for p in attempt.result["points"]], ["missing", "made"])

    def test_an_empty_scheme_is_a_failure_not_zero_marks(self):
        patcher, _ = fake_service(reply([]))
        with patcher, self.assertRaises(marking.MarkingFailed):
            marking.mark(self.user, self.course, question="Explain photolysis.", marks=8, answer=ANSWER)
        self.assertFalse(WrittenAnswer.objects.exists())


class EvidenceTests(_Base):
    def test_the_questions_concepts_get_the_score_as_mastery_evidence(self):
        output = reply([
            {"point": "A", "marks": 4, "awarded": 3, "status": "partial", "quote": "", "source": 1},
            {"point": "B", "marks": 4, "awarded": 3, "status": "partial", "quote": "", "source": 2},
        ])
        patcher, _ = fake_service(output)
        with patcher:
            marking.mark(self.user, self.course, question=self.question.text, marks=8, answer=ANSWER,
                         past_question=self.question)
        events = MasteryEvent.objects.filter(user=self.user, source=MasteryEvent.Source.WRITTEN)
        self.assertEqual({e.concept.name for e in events}, {"Photolysis", "Light-dependent reactions"})
        self.assertEqual({round(e.score, 2) for e in events}, {0.75})

    def test_an_own_question_counts_for_the_concepts_it_names(self):
        output = reply([{"point": "A", "marks": 5, "awarded": 5, "status": "made", "quote": "", "source": 1}])
        patcher, _ = fake_service(output)
        with patcher:
            attempt = marking.mark(self.user, self.course, question="What is photolysis?", marks=5, answer=ANSWER)
        self.assertEqual(attempt.result["concepts"], [{"id": self.photolysis.pk, "name": "Photolysis"}])
        self.assertEqual(MasteryEvent.objects.get(source=MasteryEvent.Source.WRITTEN).concept, self.photolysis)


class PhotoTests(_Base):
    def test_photos_are_read_verbatim_by_the_model(self):
        client = mock.Mock(api_key="key")
        client.read_file.side_effect = ['{"text": "Photolysis is the spliting of water", "readable": true}',
                                        '{"text": "by light. [?] oxygen", "readable": true}']
        with mock.patch("apps.learner.marking.ocr_available", return_value=True), \
                mock.patch("apps.learner.marking.GeminiClient", return_value=client):
            text = marking.read_photos([(b"\xff\xd8jpeg", "image/jpeg"), (b"\x89PNGpng", "image/png")])
        self.assertEqual(text, "Photolysis is the spliting of water\n\nby light. [?] oxygen")
        self.assertEqual(client.read_file.call_args_list[1].kwargs["mime_type"], "image/png")

    def test_no_model_or_an_unreadable_page(self):
        with mock.patch("apps.learner.marking.ocr_available", return_value=False):
            with self.assertRaises(marking.PhotosUnavailable):
                marking.read_photos([(b"\xff\xd8", "image/jpeg")])
        client = mock.Mock(api_key="key")
        client.read_file.return_value = '{"text": "", "readable": false}'
        with mock.patch("apps.learner.marking.ocr_available", return_value=True), \
                mock.patch("apps.learner.marking.GeminiClient", return_value=client):
            with self.assertRaises(marking.PhotosUnreadable):
                marking.read_photos([(b"\xff\xd8", "image/jpeg")])


@override_settings(MARKING_MAX_PHOTOS=2, MARKING_MAX_PHOTO_MB=1)
class ApiTests(_Base):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_questions_of_the_course(self):
        response = self.client.get(reverse("api:learner-answer-questions"), {"course": str(self.course.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["questions"], [{
            "id": self.question.pk, "label": "2022 Final · Q1(b)", "text": self.question.text, "marks": 8.0,
            "concepts": ["Photolysis", "Light-dependent reactions"],
        }])

    def test_mark_a_typed_answer_then_see_it_in_the_history(self):
        output = reply([{"point": "A", "marks": 8, "awarded": 6, "status": "partial", "quote": "", "source": 1}])
        patcher, _ = fake_service(output)
        with patcher:
            response = self.client.post(reverse("api:learner-answers"), {
                "course": str(self.course.pk), "past_question": self.question.pk, "answer": ANSWER,
            }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data["awarded"], response.data["marks"]), (6.0, 8.0))
        self.assertEqual(response.data["question"], self.question.text)
        self.assertEqual(response.data["label"], "2022 Final · Q1(b)")
        history = self.client.get(reverse("api:learner-answers"), {"course": str(self.course.pk)}).data["results"]
        self.assertEqual([h["id"] for h in history], [response.data["id"]])
        detail = self.client.get(reverse("api:learner-answer", args=[response.data["id"]]))
        self.assertEqual(detail.data["answer"], ANSWER)
        self.assertEqual(self.client.delete(reverse("api:learner-answer", args=[response.data["id"]])).status_code, 204)

    def test_own_question_needs_text_and_marks_within_limits(self):
        url = reverse("api:learner-answers")
        base = {"course": str(self.course.pk), "answer": ANSWER}
        self.assertEqual(self.client.post(url, base, format="json").data["error"]["code"], "missing_question")
        bad = self.client.post(url, {**base, "question": "Explain photolysis.", "marks": 0}, format="json")
        self.assertEqual(bad.data["error"]["code"], "bad_marks")
        empty = self.client.post(url, {**base, "question": "Explain.", "marks": 5, "answer": "  "}, format="json")
        self.assertEqual(empty.data["error"]["code"], "missing_answer")

    def test_read_photos(self):
        url = reverse("api:learner-answer-read")
        photo = SimpleUploadedFile("page1.jpg", b"\xff\xd8\xff\xe0" + b"0" * 100, content_type="image/jpeg")
        with mock.patch("apps.learner.marking.read_photos", return_value="Photolysis is ...") as read:
            response = self.client.post(url, {"course": str(self.course.pk), "photos": [photo]}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["text"], "Photolysis is ...")
        self.assertEqual(read.call_args.args[0][0][1], "image/jpeg")

    def test_photo_limits(self):
        url = reverse("api:learner-answer-read")
        jpeg = lambda name, size=100: SimpleUploadedFile(name, b"\xff\xd8\xff\xe0" + b"0" * size, content_type="image/jpeg")  # noqa: E731
        too_many = self.client.post(url, {"course": str(self.course.pk), "photos": [jpeg("a"), jpeg("b"), jpeg("c")]},
                                    format="multipart")
        self.assertEqual(too_many.data["error"]["code"], "too_many_photos")
        too_big = self.client.post(url, {"course": str(self.course.pk), "photos": [jpeg("a", 2 * 1024 * 1024)]},
                                   format="multipart")
        self.assertEqual(too_big.data["error"]["code"], "photo_too_large")
        not_image = SimpleUploadedFile("a.jpg", b"%PDF-1.4 not an image", content_type="image/jpeg")
        response = self.client.post(url, {"course": str(self.course.pk), "photos": [not_image]}, format="multipart")
        self.assertEqual(response.data["error"]["code"], "not_a_photo")
        with mock.patch("apps.learner.marking.read_photos", side_effect=marking.PhotosUnavailable()):
            response = self.client.post(url, {"course": str(self.course.pk), "photos": [jpeg("a")]}, format="multipart")
        self.assertEqual((response.status_code, response.data["error"]["code"]), (503, "photos_unavailable"))

    def test_the_daily_ai_limit_applies_to_reading_and_marking(self):
        from django.utils import timezone

        from apps.core.usage import QuotaExceeded

        over = QuotaExceeded("generations", 20, 20, timezone.now())
        photo = SimpleUploadedFile("a.jpg", b"\xff\xd8\xff\xe0" + b"0" * 100, content_type="image/jpeg")
        with mock.patch("apps.api.views_marking.enforce_quota", side_effect=over), \
                mock.patch("apps.learner.marking.read_photos") as read:
            response = self.client.post(reverse("api:learner-answer-read"),
                                        {"course": str(self.course.pk), "photos": [photo]}, format="multipart")
        self.assertEqual((response.status_code, response.data["error"]["code"]), (429, "quota_exceeded"))
        read.assert_not_called()
        with mock.patch("apps.core.usage.enforce_quota", side_effect=over):
            response = self.client.post(reverse("api:learner-answers"), {
                "course": str(self.course.pk), "past_question": self.question.pk, "answer": ANSWER}, format="json")
        self.assertEqual((response.status_code, response.data["error"]["code"]), (429, "quota_exceeded"))
        self.assertFalse(WrittenAnswer.objects.exists())

    def test_only_the_owner(self):
        other = APIClient()
        other.force_authenticate(make_user("other"))
        self.assertEqual(other.get(reverse("api:learner-answer-questions"), {"course": str(self.course.pk)}).status_code, 404)
        response = other.post(reverse("api:learner-answers"), {
            "course": str(self.course.pk), "past_question": self.question.pk, "answer": ANSWER}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_the_model_failing(self):
        service = mock.Mock()
        service.build_context.return_value = GenerationContext(contexts=list(CONTEXTS))
        service.mark_written_answer.side_effect = AIEngineError("busy")
        with mock.patch("apps.learner.marking.GenerationService", return_value=service):
            response = self.client.post(reverse("api:learner-answers"), {
                "course": str(self.course.pk), "past_question": self.question.pk, "answer": ANSWER}, format="json")
        self.assertEqual((response.status_code, response.data["error"]["code"]), (503, "marking_unavailable"))


class RetrievalTests(TestCase):
    def test_passages_name_their_document_so_points_can_link_to_the_page(self):
        from apps.ai_engine.rag import SearchResult

        chunk = mock.Mock(text="Photolysis splits water.", document_id="d-1", document_title="Lecture 2",
                          page_label="Page", page_number=2, similarity=0.9)
        result = SearchResult.__new__(SearchResult)
        result.chunks = [chunk]
        self.assertEqual(result.contexts[0]["document_id"], "d-1")


class LocalMarkerTests(TestCase):
    """Offline (the local provider): the scheme is the material closest to the question."""

    def test_points_from_the_material_and_overlap_with_the_answer(self):
        from apps.ai_engine import dev_provider

        data = dev_provider.extractive_marking("Explain photolysis of water.", ANSWER, CONTEXTS, marks=6)
        output = marking.MarkedAnswer.model_validate(data)
        self.assertGreaterEqual(len(output.points), 2)
        self.assertEqual(sum(p.marks for p in output.points), 6)
        statuses = {p.point[:40]: p.status for p in output.points}
        self.assertIn("made", statuses.values())  # "Photolysis splits water ..." is in the answer
        self.assertTrue(output.model_answer)
