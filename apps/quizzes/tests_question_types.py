"""Question types, short-answer grading and the backward-compatible submit."""

from __future__ import annotations

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.ai_engine import dev_provider
from apps.ai_engine.prompts import QUIZ_MIX_INSTRUCTIONS
from apps.ai_engine.schemas import GeneratedQuestion, QuizOutput
from apps.core.models import UsageEvent
from apps.courses.models import Course
from apps.documents.models import Document
from apps.quizzes.grading import (
    AIGrades,
    ShortAnswerGrader,
    coerce_score,
    grade_answers,
    grade_choice,
    local_short_answer_grade,
)
from apps.quizzes.models import Question, QuestionResponse, Quiz, QuizAttempt
from apps.quizzes.question_types import question_mix, true_false_index

User = get_user_model()


def make_pdf_bytes() -> bytes:
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setFont("Helvetica", 11)
    lines = [
        "Retrieval Augmented Generation grounds answers in retrieved passages.",
        "Vector databases store embeddings for similarity search.",
        "Cosine similarity ranks the most relevant passages first.",
        "Chunking splits a document into overlapping fragments.",
        "Photosynthesis converts light energy into chemical energy in plants.",
        "Mitochondria produce most of the chemical energy of the cell.",
    ]
    for offset, line in enumerate(lines):
        pdf.drawString(72, 720 - offset * 20, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_question(quiz, **kwargs) -> Question:
    defaults = {"text": "Q?", "options": ["A", "B", "C", "D"], "correct_index": 1, "order": 0}
    defaults.update(kwargs)
    return Question.objects.create(quiz=quiz, **defaults)


class QuestionMixTests(SimpleTestCase):
    def test_small_quizzes_stay_multiple_choice(self):
        self.assertEqual(question_mix(3).as_dict(), {"mcq": 3, "true_false": 0, "short_answer": 0})

    def test_default_mix_is_mostly_multiple_choice(self):
        five = question_mix(5)
        self.assertEqual((five.mcq, five.true_false, five.short_answer), (3, 1, 1))
        ten = question_mix(10)
        self.assertEqual((ten.mcq, ten.true_false, ten.short_answer), (6, 2, 2))
        self.assertEqual(question_mix(20).short_answer, 2)

    @override_settings(QUIZ_MAX_SHORT_ANSWERS=0, QUIZ_TRUE_FALSE_RATIO=0)
    def test_mix_is_configurable(self):
        self.assertFalse(question_mix(10).is_mixed)

    def test_true_false_answers_are_normalised(self):
        self.assertEqual(true_false_index(True), 0)
        self.assertEqual(true_false_index("false"), 1)
        self.assertEqual(true_false_index(1), 1)
        self.assertIsNone(true_false_index("maybe"))
        self.assertIsNone(true_false_index(3))


class GeneratedQuestionSchemaTests(SimpleTestCase):
    def test_true_false_options_are_canonical(self):
        question = GeneratedQuestion(
            question="The sky is green.", question_type="True/False", options=["False", "True"], correct_index=0
        )
        self.assertEqual(question.question_type, "true_false")
        self.assertEqual(question.options, ["True", "False"])
        self.assertEqual(question.correct_index, 1)

    def test_true_false_with_odd_options_is_rejected(self):
        with self.assertRaises(Exception):
            GeneratedQuestion(question="x", question_type="true_false", options=["Maybe", "Never"], correct_index=0)

    def test_short_answer_needs_a_model_answer(self):
        with self.assertRaises(Exception):
            GeneratedQuestion(question="Explain RAG.", question_type="short_answer")
        question = GeneratedQuestion(
            question="Explain RAG.",
            question_type="short_answer",
            options=["ignored"],
            correct_index=3,
            answer_text="It grounds answers in retrieved passages.",
            rubric="grounds answers\nretrieved passages",
        )
        self.assertEqual(question.options, [])
        self.assertEqual(question.correct_index, 0)
        self.assertEqual(question.rubric, ["grounds answers", "retrieved passages"])
        self.assertEqual(question.correct_answer, "It grounds answers in retrieved passages.")

    def test_unknown_type_defaults_to_mcq(self):
        question = GeneratedQuestion(question="x", question_type="essay", options=["A", "B"], correct_index=1)
        self.assertEqual(question.question_type, "mcq")


class FallbackQuizTests(SimpleTestCase):
    CONTEXTS = [
        {
            "text": (
                "Retrieval Augmented Generation grounds answers in retrieved passages. "
                "Vector databases store embeddings for similarity search. "
                "Cosine similarity ranks the most relevant passages first. "
                "Chunking splits a document into overlapping fragments. "
                "Photosynthesis converts light energy into chemical energy in plants. "
                "Mitochondria produce most of the chemical energy of the cell."
            ),
            "document_title": "notes.pdf",
            "page_label": "Page",
            "page_number": 2,
        }
    ]

    def test_prompt_mix_round_trips(self):
        prompt = "write 5 quiz questions\n" + QUIZ_MIX_INSTRUCTIONS.format(mcq=3, true_false=1, short_answer=1)
        self.assertEqual(dev_provider.quiz_mix_from_prompt(prompt), {"mcq": 3, "true_false": 1, "short_answer": 1})
        self.assertIsNone(dev_provider.quiz_mix_from_prompt("write 5 quiz questions"))

    def test_fallback_builds_valid_true_false_and_short_answers(self):
        mix = {"mcq": 2, "true_false": 2, "short_answer": 2}
        data = dev_provider.extractive_quiz(self.CONTEXTS, count=6, mix=mix)
        output = QuizOutput.model_validate(data)
        types = [q.question_type for q in output.questions]
        self.assertEqual(types.count("true_false"), 2)
        self.assertEqual(types.count("short_answer"), 2)
        self.assertEqual(types.count("mcq"), 2)
        true_false = [q for q in output.questions if q.question_type == "true_false"]
        self.assertEqual({q.correct_index for q in true_false}, {0, 1})
        for question in output.questions:
            if question.question_type == "short_answer":
                self.assertTrue(question.answer_text)
                self.assertTrue(question.rubric)
        # Deterministic: the same material gives the same quiz.
        self.assertEqual(data, dev_provider.extractive_quiz(self.CONTEXTS, count=6, mix=mix))

    def test_without_a_mix_everything_is_multiple_choice(self):
        data = dev_provider.extractive_quiz(self.CONTEXTS, count=3)
        self.assertEqual({q["question_type"] for q in data["questions"]}, {"mcq"})


class GradingUnitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("grader", "g@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.user, code="BIO1", title="Biology")
        self.quiz = Quiz.objects.create(user=self.user, course=self.course, title="Quiz")
        self.short = make_question(
            self.quiz,
            question_type=Question.QuestionType.SHORT_ANSWER,
            text="What does photosynthesis do?",
            options=[],
            correct_index=0,
            answer_text="Photosynthesis converts light energy into chemical energy.",
            rubric="converts light energy\ninto chemical energy\nhappens in chloroplasts",
            order=1,
        )

    def test_mcq_and_true_false_are_exact(self):
        mcq = make_question(self.quiz, correct_index=2)
        self.assertTrue(grade_choice(mcq, 2).is_correct)
        self.assertTrue(grade_choice(mcq, "2").is_correct)
        self.assertFalse(grade_choice(mcq, 1).is_correct)
        self.assertIsNone(grade_choice(mcq, 9).answer)
        tf = make_question(self.quiz, question_type="true_false", options=["True", "False"], correct_index=1)
        self.assertTrue(grade_choice(tf, 1).is_correct)
        self.assertTrue(grade_choice(tf, False).is_correct)
        self.assertTrue(grade_choice(tf, "false").is_correct)
        self.assertEqual(grade_choice(tf, "false").your_answer, "False")
        self.assertFalse(grade_choice(tf, 0).is_correct)

    def test_local_grader_gives_full_partial_and_no_credit(self):
        full = local_short_answer_grade(
            self.short, "It converts light energy into chemical energy; this happens in the chloroplasts."
        )
        self.assertEqual(full.score, 1.0)
        self.assertTrue(full.is_correct)
        partial = local_short_answer_grade(self.short, "Plants convert light energy.")
        self.assertGreater(partial.score, 0.0)
        self.assertLess(partial.score, 1.0)
        self.assertIn("Missing", partial.feedback)
        none = local_short_answer_grade(self.short, "Mitochondria are organelles.")
        self.assertEqual(none.score, 0.0)
        blank = local_short_answer_grade(self.short, "   ")
        self.assertEqual((blank.score, blank.feedback), (0.0, "No answer was given."))

    def test_without_a_rubric_the_model_answer_sentences_are_the_key_points(self):
        self.short.rubric = ""
        grade = local_short_answer_grade(self.short, "light energy becomes chemical energy via photosynthesis")
        self.assertEqual(grade.score, 1.0)

    def test_scores_are_read_robustly(self):
        cases = {0.5: 0.5, "0.7": 0.7, "80%": 0.8, "4/5": 0.8, 85: 0.85, -1: 0.0, "n/a": 0.0, None: 0.0, 1: 1.0}
        for raw, expected in cases.items():
            self.assertEqual(coerce_score(raw), expected, raw)
        parsed = AIGrades.model_validate({"grades": {"a1": {"score": "60%", "feedback": ["ok", "more"]}, "a2": 1}})
        self.assertEqual([(g.id, g.score) for g in parsed.grades], [("a1", 0.6), ("a2", 1.0)])
        self.assertEqual(parsed.grades[0].feedback, "ok more")

    def _grader(self, result=None, error=None):
        client = mock.Mock()
        client.use_fallback = False
        if error:
            client.generate_structured.side_effect = error
        else:
            client.generate_structured.return_value = result
        return ShortAnswerGrader(client=client), client

    def test_ai_grades_with_partial_credit(self):
        grader, client = self._grader(AIGrades.model_validate({"grades": [{"id": "a1", "score": 0.5, "feedback": "Half."}]}))
        [grade] = grader.grade([(self.short, "Plants use light.")], use_ai=True)
        self.assertEqual((grade.score, grade.graded_by, grade.feedback), (0.5, "ai", "Half."))
        self.assertFalse(grade.is_correct)
        prompt = client.generate_structured.call_args.args[0]
        self.assertIn("Plants use light.", prompt)
        self.assertIn("happens in chloroplasts", prompt)

    def test_missing_or_failed_ai_grades_fall_back_to_key_phrases(self):
        grader, _ = self._grader(AIGrades(grades=[]))
        [grade] = grader.grade([(self.short, "converts light energy into chemical energy")], use_ai=True)
        self.assertEqual(grade.graded_by, "local")
        grader, _ = self._grader(error=RuntimeError("boom"))
        [grade] = grader.grade([(self.short, "converts light energy")], use_ai=True)
        self.assertEqual(grade.graded_by, "local")
        self.assertGreater(grade.score, 0)

    def test_ai_grading_records_cost_and_respects_the_quota(self):
        grader, _ = self._grader(AIGrades.model_validate({"grades": [{"id": "a1", "score": 1}]}))
        summary = grade_answers(self.user, self.course, [self.short], {str(self.short.id): "light to chemical energy"}, grader=grader)
        self.assertEqual(summary.graded_by, "ai")
        self.assertTrue(
            UsageEvent.objects.filter(user=self.user, event_type=UsageEvent.EventType.ANSWER_FEEDBACK).exists()
        )

        from apps.core.usage import QuotaExceeded
        from django.utils import timezone

        with mock.patch(
            "apps.core.usage.enforce_quota",
            side_effect=QuotaExceeded("generations", 1, 1, timezone.now()),
        ):
            grader, client = self._grader(AIGrades(grades=[]))
            summary = grade_answers(self.user, self.course, [self.short], {str(self.short.id): "light energy"}, grader=grader)
        client.generate_structured.assert_not_called()
        self.assertEqual(summary.graded_by, "local")
        self.assertIn("key-phrase", summary.note)

    @override_settings(QUIZ_AI_GRADING=False)
    def test_ai_grading_can_be_turned_off(self):
        grader, client = self._grader(AIGrades(grades=[]))
        self.assertFalse(grader.ai_available())


@override_settings(CELERY_USE_BROKER=False, CELERY_TASK_ALWAYS_EAGER=True)
class QuestionTypeApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user("alice", "alice@example.com", "pw-12345678")
        self.other = User.objects.create_user("bob", "bob@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.user, code="CSE401", title="SD IV")
        self.client.force_authenticate(self.user)

    def _upload(self):
        response = self.client.post(
            reverse("api:document-upload"),
            {
                "course": str(self.course.id),
                "title": "Notes",
                "file": SimpleUploadedFile("notes.pdf", make_pdf_bytes(), content_type="application/pdf"),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        from apps.documents.tasks import process_document_task

        process_document_task(response.data["id"])
        return Document.objects.get(pk=response.data["id"])

    def test_generated_quiz_mixes_types_and_hides_the_answer_key(self):
        self._upload()
        response = self.client.post(reverse("api:generate-quiz"), {"course": str(self.course.id), "count": 5})
        self.assertEqual(response.status_code, 201, response.data)
        types = [q["question_type"] for q in response.data["questions"]]
        self.assertIn("true_false", types)
        self.assertIn("short_answer", types)
        self.assertEqual(types[0], "mcq")
        for question in response.data["questions"]:
            for hidden in ("correct_index", "answer_text", "rubric", "explanation"):
                self.assertNotIn(hidden, question)
        stored = Question.objects.get(quiz_id=response.data["id"], question_type="short_answer")
        self.assertTrue(stored.answer_text and stored.rubric)

        taken = self.client.get(reverse("api:quiz-detail", args=[response.data["id"]]))
        self.assertNotIn("answer_text", taken.data["questions"][0])

    def _mixed_quiz(self):
        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Mixed")
        mcq = make_question(quiz, correct_index=2, topic="Sets", order=0)
        tf = make_question(quiz, question_type="true_false", options=["True", "False"], correct_index=0, order=1, topic="Logic")
        short = make_question(
            quiz,
            question_type="short_answer",
            options=[],
            correct_index=0,
            text="What does photosynthesis do?",
            answer_text="Photosynthesis converts light energy into chemical energy.",
            rubric="converts light energy\ninto chemical energy",
            points=2.0,
            order=2,
            topic="Plants",
        )
        return quiz, mcq, tf, short

    def test_submit_grades_every_type_with_partial_credit(self):
        quiz, mcq, tf, short = self._mixed_quiz()
        response = self.client.post(
            reverse("api:quiz-submit", args=[quiz.id]),
            {"answers": {str(mcq.id): 2, str(tf.id): True, str(short.id): "Plants use light."}},
        )
        self.assertEqual(response.status_code, 201, response.data)
        results = {r["question_id"]: r for r in response.data["results"]}
        self.assertTrue(results[str(mcq.id)]["is_correct"])
        self.assertEqual(results[str(tf.id)]["your_answer"], "True")
        self.assertEqual(results[str(tf.id)]["chosen_index"], 0)
        short_result = results[str(short.id)]
        self.assertEqual(short_result["question_type"], "short_answer")
        self.assertIsNone(short_result["chosen_index"])
        self.assertIsNone(short_result["correct_index"])
        self.assertEqual(short_result["your_answer"], "Plants use light.")
        self.assertEqual(short_result["answer_text"], short.answer_text)
        self.assertEqual(short_result["graded_by"], "local")
        self.assertTrue(0 < short_result["score"] < 1)
        self.assertTrue(short_result["feedback"])
        attempt = response.data["attempt"]
        self.assertAlmostEqual(attempt["score"], 2 + short_result["points_earned"])
        self.assertEqual(attempt["total_points"], 4.0)
        self.assertEqual(attempt["correct_count"], 2)
        self.assertEqual(response.data["incorrect_topics"], ["Plants"])
        self.assertEqual(response.data["grading"]["short_answers"], 1)
        self.assertEqual(QuestionResponse.objects.filter(attempt_id=attempt["id"]).count(), 3)
        stored = QuizAttempt.objects.get(pk=attempt["id"]).answers
        self.assertEqual(stored[str(short.id)], "Plants use light.")

    def test_mcq_only_submit_keeps_its_response_shape(self):
        quiz = Quiz.objects.create(user=self.user, course=self.course, title="Classic")
        first = make_question(quiz, correct_index=1, order=0)
        second = make_question(quiz, correct_index=3, order=1, topic="Graphs")
        response = self.client.post(
            reverse("api:quiz-submit", args=[quiz.id]),
            {"answers": {str(first.id): 1, str(second.id): 0}, "time_taken_seconds": 30},
        )
        self.assertEqual(response.status_code, 201, response.data)
        for key in ("percentage", "correct_count", "question_count", "score", "total_points"):
            self.assertIn(key, response.data["attempt"])
        self.assertEqual(response.data["attempt"]["percentage"], 50.0)
        result = response.data["results"][1]
        for key in ("question_id", "question", "options", "correct_index", "chosen_index", "is_correct", "explanation", "source_citation"):
            self.assertIn(key, result)
        self.assertEqual((result["correct_index"], result["chosen_index"], result["score"]), (3, 0, 0.0))
        self.assertEqual(response.data["incorrect_topics"], ["Graphs"])

    def test_invalid_answers_are_rejected(self):
        quiz, mcq, _, short = self._mixed_quiz()
        url = reverse("api:quiz-submit", args=[quiz.id])
        self.assertEqual(self.client.post(url, {"answers": {str(mcq.id): -1}}).status_code, 400)
        self.assertEqual(self.client.post(url, {"answers": {str(mcq.id): {"x": 1}}}).status_code, 400)
        self.assertEqual(self.client.post(url, {"answers": {str(short.id): "x" * 2001}}).status_code, 400)
        self.assertEqual(self.client.post(url, {"answers": {}}).status_code, 400)

    def test_other_users_cannot_submit(self):
        quiz, mcq, _, _ = self._mixed_quiz()
        other = APIClient()
        other.force_authenticate(self.other)
        response = other.post(reverse("api:quiz-submit", args=[quiz.id]), {"answers": {str(mcq.id): 2}})
        self.assertEqual(response.status_code, 404)
