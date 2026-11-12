"""Practice my mistakes: a new quiz from the questions a student recently got wrong."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.courses.models import Course
from apps.quizzes.models import Question, QuestionResponse, Quiz, QuizAttempt
from apps.quizzes.practice import mistake_questions

User = get_user_model()
URL = "/api/quizzes/practice-mistakes/"


class PracticeMistakesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user("mia", "mia@example.com", "pw-12345678")
        self.other = User.objects.create_user("max", "max@example.com", "pw-12345678")
        self.course = Course.objects.create(owner=self.user, code="BIO1", title="Biology")
        self.course2 = Course.objects.create(owner=self.user, code="CHEM1", title="Chemistry")
        self.foreign_course = Course.objects.create(owner=self.other, code="X1", title="Other")
        self.quiz = Quiz.objects.create(user=self.user, course=self.course, title="Cells")
        self.attempt = QuizAttempt.objects.create(quiz=self.quiz, user=self.user, course=self.course)
        self.client.force_authenticate(self.user)
        self.clock = timezone.now() - timedelta(days=10)

    def question(self, text, quiz=None, **kwargs):
        quiz = quiz or self.quiz
        defaults = {"options": ["A", "B", "C", "D"], "correct_index": 1, "topic": "cells", "explanation": "Because."}
        defaults.update(kwargs)
        return Question.objects.create(quiz=quiz, text=text, order=quiz.questions.count(), **defaults)

    def answer(self, question, *, correct, score=None, user=None, course=None):
        """Record a response; each call is one hour later than the previous."""
        self.clock += timedelta(hours=1)
        user = user or self.user
        quiz = question.quiz
        attempt = QuizAttempt.objects.create(quiz=quiz, user=user, course=quiz.course)
        response = QuestionResponse.objects.create(
            attempt=attempt,
            question=question,
            user=user,
            course=course or quiz.course,
            question_type=question.question_type,
            answer=1 if correct else 0,
            score=(1.0 if correct else 0.0) if score is None else score,
            is_correct=correct,
        )
        QuestionResponse.objects.filter(pk=response.pk).update(created_at=self.clock)
        return response

    def test_selection_is_recent_first_deduplicated_and_skips_mastered(self):
        old = self.question("What is ATP?")
        recent = self.question("What does DNA store?", question_type="short_answer", options=[], answer_text="Genes", rubric="genes")
        mastered = self.question("What is a ribosome?")
        partial = self.question("Explain osmosis.", question_type="short_answer", options=[], answer_text="Water moves", rubric="water")
        self.answer(old, correct=False)
        self.answer(mastered, correct=False)
        self.answer(partial, correct=False, score=0.5)
        self.answer(old, correct=False)  # same question again: listed once
        self.answer(mastered, correct=True)  # later answered right: no longer a mistake
        # A copy of an earlier question (e.g. from a previous practice quiz) counts as the same question.
        practice = Quiz.objects.create(user=self.user, course=self.course, title="Practice", source=Quiz.Source.MISTAKES)
        copy = self.question("what is  ATP?", quiz=practice)
        self.answer(copy, correct=False)
        self.answer(recent, correct=False, score=0.2)

        picked = mistake_questions(self.user, self.course, limit=10)
        self.assertEqual([q.text for q in picked], ["What does DNA store?", "what is  ATP?", "Explain osmosis."])

    def test_same_stem_with_different_answers_are_different_questions(self):
        first = self.question("Which statement is on page 2?", options=["a", "b"], correct_index=0)
        second = self.question("Which statement is on page 2?", options=["c", "d"], correct_index=1)
        self.answer(first, correct=False)
        self.answer(second, correct=False)
        self.assertEqual(mistake_questions(self.user, self.course, limit=10), [second, first])

    def test_endpoint_creates_a_practice_quiz_with_copied_answer_keys(self):
        tf = self.question("Cells have walls.", question_type="true_false", options=["True", "False"], correct_index=1)
        short = self.question("Name the energy molecule.", question_type="short_answer", options=[], answer_text="ATP", rubric="ATP")
        self.answer(tf, correct=False)
        self.answer(short, correct=False, score=0.3)

        response = self.client.post(URL, {"course": str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        quiz = Quiz.objects.get(pk=response.json()["id"])
        self.assertEqual((quiz.source, quiz.user, quiz.course), (Quiz.Source.MISTAKES, self.user, self.course))
        copies = list(quiz.questions.order_by("order"))
        self.assertEqual([q.text for q in copies], ["Name the energy molecule.", "Cells have walls."])
        self.assertEqual((copies[0].question_type, copies[0].answer_text, copies[0].rubric), ("short_answer", "ATP", "ATP"))
        self.assertEqual((copies[1].options, copies[1].correct_index), (["True", "False"], 1))
        self.assertEqual(quiz.topic_tags, ["cells"])
        # The take payload never leaks the answer key.
        self.assertNotIn("correct_index", response.json()["questions"][0])

    def test_no_mistakes_is_a_friendly_400(self):
        self.answer(self.question("Easy one"), correct=True)
        response = self.client.post(URL, {"course": str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "no_mistakes")

    def test_course_filter_and_ownership(self):
        chem_quiz = Quiz.objects.create(user=self.user, course=self.course2, title="Bonds")
        self.answer(self.question("Bio miss"), correct=False)
        self.answer(self.question("Chem miss", quiz=chem_quiz), correct=False)
        response = self.client.post(URL, {"course": str(self.course.id)}, format="json")
        quiz = Quiz.objects.get(pk=response.json()["id"])
        self.assertEqual([q.text for q in quiz.questions.all()], ["Bio miss"])
        self.assertEqual(self.client.post(URL, {"course": str(self.foreign_course.id)}, format="json").status_code, 400)

    def test_without_course_uses_the_course_of_the_latest_mistake(self):
        chem_quiz = Quiz.objects.create(user=self.user, course=self.course2, title="Bonds")
        self.answer(self.question("Bio miss"), correct=False)
        self.answer(self.question("Chem miss", quiz=chem_quiz), correct=False)
        response = self.client.post(URL, {}, format="json")
        self.assertEqual(response.status_code, 201)
        quiz = Quiz.objects.get(pk=response.json()["id"])
        self.assertEqual(quiz.course, self.course2)
        self.assertEqual([q.text for q in quiz.questions.all()], ["Chem miss"])

    def test_other_users_mistakes_are_never_used(self):
        theirs = Quiz.objects.create(user=self.other, course=self.foreign_course, title="Theirs")
        self.answer(self.question("Their miss", quiz=theirs), correct=False, user=self.other)
        self.assertEqual(self.client.post(URL, {}, format="json").status_code, 400)

    @override_settings(PRACTICE_MISTAKES_MAX=2)
    def test_limit_is_validated_and_applied(self):
        for i in range(3):
            self.answer(self.question(f"Miss {i}"), correct=False)
        self.assertEqual(self.client.post(URL, {"limit": 3}, format="json").status_code, 400)
        response = self.client.post(URL, {"limit": 2}, format="json")
        self.assertEqual(len(response.json()["questions"]), 2)

    def test_requires_sign_in(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.post(URL, {}, format="json").status_code, (401, 403))
