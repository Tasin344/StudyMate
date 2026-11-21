"""The starting check (apps/learner/diagnostic.py): on the first day a course has
topics but the student has no answers yet, so the concept map, the forecast's
marks at risk and the watch plan all start empty. One short quiz - a question
per main topic, each linked to its concept - gives them a starting point.
The model is faked (GenerationService); questions are real rows.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.ai_engine.exceptions import AIEngineError
from apps.ai_engine.schemas import GeneratedQuestion, QuizOutput
from apps.learner import diagnostic
from apps.learner.models import Concept, MasteryEvent, QuestionConcept
from apps.learner.tests.factories import make_course, make_user
from apps.quizzes.models import Question, Quiz, QuizAttempt

URL = reverse("api:learner-diagnostic")
NAMES = ["Light-dependent reactions", "Calvin cycle", "Chlorophyll", "Stomata", "Photolysis"]


def generated(topic, text, correct=0):
    return GeneratedQuestion(question=text, question_type="mcq", options=["A", "B", "C", "D"],
                             correct_index=correct, explanation="Because the material says so.", topic=topic)


def fake_generation(questions):
    service = mock.Mock()
    service.generate_diagnostic_quiz.return_value = QuizOutput(questions=questions)
    return mock.patch("apps.learner.diagnostic.GenerationService", return_value=service), service


class _Base(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user, code="BIO 101", title="Photosynthesis")
        self.concepts = [Concept.objects.create(course=self.course, name=name, key=name.lower(), order=i,
                                                importance=1.0 - i / 10)
                         for i, name in enumerate(NAMES)]


@override_settings(DIAGNOSTIC_QUESTIONS=3)
class ChoiceTests(_Base):
    def test_the_main_topics_in_the_order_of_the_material(self):
        self.concepts[0].importance = 0.1
        self.concepts[0].save()
        picked = diagnostic.pick_concepts(self.course)
        # The three most important (Calvin cycle, Chlorophyll, Stomata), as the material orders them.
        self.assertEqual([c.name for c in picked], ["Calvin cycle", "Chlorophyll", "Stomata"])


@override_settings(DIAGNOSTIC_QUESTIONS=3)
class StatusTests(_Base):
    def test_states(self):
        self.assertEqual(diagnostic.status(self.user, self.course)["state"], "ready")
        self.assertEqual(diagnostic.status(self.user, self.course)["questions"], 3)

        patcher, _ = fake_generation([generated(n, f"What is {n}?") for n in NAMES[:3]])
        with patcher:
            quiz = diagnostic.create(self.user, self.course)
        state = diagnostic.status(self.user, self.course)
        self.assertEqual((state["state"], state["quiz"]), ("started", str(quiz.pk)))

        QuizAttempt.objects.create(quiz=quiz, user=self.user, course=self.course, correct_count=2, question_count=3,
                                   percentage=66.7, score=2, total_points=3)
        self.assertEqual(diagnostic.status(self.user, self.course)["state"], "done")

    def test_too_few_topics(self):
        empty = make_course(self.user, code="MATH 1", title="Algebra")
        Concept.objects.create(course=empty, name="Groups", key="groups")
        self.assertEqual(diagnostic.status(self.user, empty)["state"], "unavailable")

    def test_a_student_who_already_answered_questions_does_not_need_it(self):
        MasteryEvent.objects.create(user=self.user, concept=self.concepts[0], course=self.course,
                                    source=MasteryEvent.Source.QUIZ, score=1.0)
        self.assertEqual(diagnostic.status(self.user, self.course)["state"], "practised")
        # Another student's answers do not count.
        self.assertEqual(diagnostic.status(make_user("other"), self.course)["state"], "ready")


@override_settings(DIAGNOSTIC_QUESTIONS=3)
class CreateTests(_Base):
    def test_one_question_per_topic_linked_to_its_concept(self):
        patcher, service = fake_generation([
            generated("Light-dependent reactions", "Where do the light-dependent reactions take place?"),
            generated("calvin cycle", "What does the Calvin cycle fix?"),
            # The offline provider tags questions with a heading, not the topic: the text names the concept.
            generated("Lecture 2", "Which pigment absorbs most light? (Chlorophyll)"),
        ])
        with patcher:
            quiz = diagnostic.create(self.user, self.course)
        kwargs = service.generate_diagnostic_quiz.call_args.kwargs
        self.assertEqual(kwargs["topics"], NAMES[:3])
        self.assertEqual(kwargs["count"], 3)
        self.assertEqual(quiz.source, Quiz.Source.DIAGNOSTIC)
        self.assertEqual(quiz.course, self.course)
        self.assertIn("starting check", quiz.title)
        links = {qc.question.text: qc.concept.name for qc in QuestionConcept.objects.filter(question__quiz=quiz)}
        self.assertEqual(links, {
            "Where do the light-dependent reactions take place?": "Light-dependent reactions",
            "What does the Calvin cycle fix?": "Calvin cycle",
            "Which pigment absorbs most light? (Chlorophyll)": "Chlorophyll",
        })

    def test_the_started_check_is_reused(self):
        patcher, service = fake_generation([generated(n, f"What is {n}?") for n in NAMES[:3]])
        with patcher:
            first = diagnostic.create(self.user, self.course)
            second = diagnostic.create(self.user, self.course)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(service.generate_diagnostic_quiz.call_count, 1)

    def test_without_the_model_the_students_own_questions_are_used(self):
        old = Quiz.objects.create(user=self.user, course=self.course, title="Old quiz")
        for i, concept in enumerate(self.concepts[:2]):
            question = Question.objects.create(quiz=old, order=i, text=f"Old question on {concept.name}",
                                               options=["A", "B"], correct_index=0, question_type="mcq")
            QuestionConcept.objects.create(question=question, concept=concept, weight=1.0)
        service = mock.Mock()
        service.generate_diagnostic_quiz.side_effect = AIEngineError("quota")
        with mock.patch("apps.learner.diagnostic.GenerationService", return_value=service):
            quiz = diagnostic.create(self.user, self.course)
        self.assertEqual(sorted(quiz.questions.values_list("text", flat=True)),
                         ["Old question on Calvin cycle", "Old question on Light-dependent reactions"])
        self.assertEqual(QuestionConcept.objects.filter(question__quiz=quiz).count(), 2)

    def test_nothing_at_all(self):
        service = mock.Mock()
        service.generate_diagnostic_quiz.side_effect = AIEngineError("offline")
        with mock.patch("apps.learner.diagnostic.GenerationService", return_value=service):
            with self.assertRaises(diagnostic.NothingToCheck):
                diagnostic.create(self.user, self.course)
        self.assertFalse(Quiz.objects.filter(source=Quiz.Source.DIAGNOSTIC).exists())


@override_settings(DIAGNOSTIC_QUESTIONS=3)
class ApiTests(_Base):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_status_and_start(self):
        response = self.client.get(URL, {"course": str(self.course.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["state"], "ready")
        patcher, _ = fake_generation([generated(n, f"What is {n}?") for n in NAMES[:3]])
        with patcher:
            started = self.client.post(URL, {"course": str(self.course.pk)}, format="json")
        self.assertEqual(started.status_code, 201, started.data)
        self.assertEqual(len(started.data["quiz"]["questions"]), 3)
        self.assertNotIn("correct_index", started.data["quiz"]["questions"][0], "answers are not sent before submitting")

    def test_errors(self):
        self.assertEqual(self.client.get(URL).status_code, 400)
        other = APIClient()
        other.force_authenticate(make_user("other"))
        self.assertEqual(other.get(URL, {"course": str(self.course.pk)}).status_code, 404)
        self.assertEqual(other.post(URL, {"course": str(self.course.pk)}, format="json").status_code, 404)
        empty = make_course(self.user, code="MATH 1", title="Algebra")
        response = self.client.post(URL, {"course": str(empty.pk)}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "no_topics")
        service = mock.Mock()
        service.generate_diagnostic_quiz.side_effect = AIEngineError("offline")
        with mock.patch("apps.learner.diagnostic.GenerationService", return_value=service):
            response = self.client.post(URL, {"course": str(self.course.pk)}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "nothing_to_check")


@override_settings(DIAGNOSTIC_QUESTIONS=3)
class OnboardingTests(_Base):
    def test_the_last_step_is_the_check_on_the_course_that_has_topics(self):
        from apps.accounts.onboarding import onboarding_status

        step = next(s for s in onboarding_status(self.user)["steps"] if s["key"] == "quiz")
        self.assertEqual(step["label"], "Take the starting check")
        self.assertEqual(step["href"], f"#/courses/{self.course.pk}")
        self.assertFalse(step["done"])
