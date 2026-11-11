"""Tests for the material workspace.

The material page is scoped to a course: everything it shows belongs to
the course the student is working in.  These tests pin that behaviour -
the scoping, the filter chips and the notes, which are material of their
own and used to live on a separate page.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.ai_engine.models import GeneratedArtifact, Note
from apps.courses.models import Course
from apps.quizzes.models import Question, Quiz

User = get_user_model()


class MaterialViewTests(TestCase):
    """The material page and the course it is relative to."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="student", email="student@test.com", password="StrongPass123!"
        )
        self.other = User.objects.create_user(
            username="other", email="other@test.com", password="StrongPass123!"
        )

        self.course = Course.objects.create(
            owner=self.user, code="CSE401", title="Software Development IV"
        )
        self.second = Course.objects.create(
            owner=self.user, code="CSE402", title="Software Development V"
        )
        self.foreign = Course.objects.create(
            owner=self.other, code="CSE499", title="Somebody Else's Course"
        )

        self._artifact(self.course, "summary", "Chapter summary")
        self._artifact(self.course, "glossary", "Key terms")
        self._artifact(self.second, "summary", "Second course summary")

        self.note = Note.objects.create(
            user=self.user, course=self.course, title="Saved answer", body="A note"
        )

    def _artifact(self, course, kind, title):
        return GeneratedArtifact.objects.create(
            user=course.owner,
            course=course,
            kind=kind,
            title=title,
            text="Some generated text for " + title,
        )

    def _get(self, **params):
        self.client.force_login(self.user)
        return self.client.get(reverse("exports:material"), params)

    # -- scoping --------------------------------------------------------
    def test_the_page_shows_every_course_when_none_is_chosen(self):
        response = self._get(course="all")

        self.assertEqual(response.status_code, 200)
        titles = [artifact.title for artifact in response.context["artifacts"]]
        self.assertIn("Chapter summary", titles)
        self.assertIn("Second course summary", titles)

    def test_a_chosen_course_hides_the_material_of_the_others(self):
        response = self._get(course=str(self.course.id))

        titles = [artifact.title for artifact in response.context["artifacts"]]
        self.assertIn("Chapter summary", titles)
        self.assertNotIn("Second course summary", titles)

    def test_the_chosen_course_becomes_the_active_course(self):
        self._get(course=str(self.course.id))

        self.assertEqual(self.client.session["sm_active_course"], str(self.course.id))

    def test_the_active_course_scopes_the_page(self):
        """A student who was working in a course sees that course."""
        session = self.client.session
        session["sm_active_course"] = str(self.second.id)
        session.save()

        response = self._get()

        self.assertEqual(response.context["selected_course"], self.second)
        titles = [artifact.title for artifact in response.context["artifacts"]]
        self.assertEqual(titles, ["Second course summary"])

    def test_another_students_course_is_not_reachable(self):
        response = self._get(course=str(self.foreign.id))

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["selected_course"])
        # The id does not match, so the page falls back to every course and
        # warns the student rather than showing somebody else's material.
        self.assertContains(response, "does not exist")

    # -- the filters ----------------------------------------------------
    def test_a_kind_filter_narrows_the_list(self):
        response = self._get(course=str(self.course.id), kind="glossary")

        titles = [artifact.title for artifact in response.context["artifacts"]]
        self.assertEqual(titles, ["Key terms"])

    def test_an_unknown_kind_is_ignored(self):
        response = self._get(course=str(self.course.id), kind="nonsense")

        self.assertEqual(response.context["kind"], "")
        self.assertEqual(len(response.context["artifacts"]), 2)

    def test_the_chip_counts_cover_every_kind_of_the_course(self):
        response = self._get(course=str(self.course.id))

        counts = response.context["counts"]
        self.assertEqual(counts["summary"], 1)
        self.assertEqual(counts["glossary"], 1)
        self.assertEqual(counts["notes"], 1)

    # -- the notes ------------------------------------------------------
    def test_the_notes_are_shown_next_to_the_material(self):
        response = self._get(course=str(self.course.id))

        notes = list(response.context["notes"])
        self.assertEqual([note.title for note in notes], ["Saved answer"])

    def test_the_notes_filter_hides_the_artefacts(self):
        response = self._get(course=str(self.course.id), kind="notes")

        self.assertEqual(len(response.context["artifacts"]), 0)
        self.assertEqual(len(response.context["notes"]), 1)

    def test_the_notes_of_another_course_are_not_shown(self):
        response = self._get(course=str(self.second.id))

        self.assertEqual(len(response.context["notes"]), 0)

    # -- the old addresses ----------------------------------------------
    def test_the_old_generated_address_serves_the_same_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("exports:artifact-list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "exports/material.html")

    def test_the_old_notes_address_lands_on_the_notes_filter(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("exports:note-list"))

        self.assertEqual(response.status_code, 302)
        self.assertIn("kind=notes", response["Location"])

    # -- the quizzes of the course ---------------------------------------
    def test_the_quizzes_of_the_course_are_shown(self):
        quiz = Quiz.objects.create(
            user=self.user, course=self.course, title="Chapter one quiz"
        )
        Question.objects.create(
            quiz=quiz, text="What is RAG?", options=["A", "B"], correct_index=0
        )
        Question.objects.create(
            quiz=quiz, text="What is a chunk?", options=["A", "B"], correct_index=1
        )

        response = self._get(course=str(self.course.id))

        self.assertEqual(response.status_code, 200)
        quizzes = list(response.context["quizzes"])
        self.assertEqual([item.title for item in quizzes], ["Chapter one quiz"])
        self.assertEqual(quizzes[0].question_total, 2)
        self.assertContains(response, "Chapter one quiz")

    def test_the_quizzes_of_another_course_are_not_shown(self):
        Quiz.objects.create(
            user=self.user, course=self.second, title="Second course quiz"
        )

        response = self._get(course=str(self.course.id))

        self.assertEqual(len(response.context["quizzes"]), 0)
