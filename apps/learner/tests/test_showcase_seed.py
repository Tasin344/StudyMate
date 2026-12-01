"""``manage.py seed_showcase``: the demo course, its map and a history that tells the root-cause story."""

from __future__ import annotations

import os
import tempfile
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.chat.models import ChatSession
from apps.courses.models import Course
from apps.ai_engine.vector_store import VectorStore
from apps.documents.models import Document
from apps.documents.services import DocumentIndexer
from apps.learner import services
from apps.learner.models import ConceptEdge, ConceptMastery
from apps.learner.showcase.seed import DEMO_ANSWERS, DEMO_QUIZ
from apps.quizzes.models import Quiz, QuizAttempt


@override_settings(AI_PROVIDER="local", OPENROUTER_API_KEY="", GEMINI_API_KEY="")

def history(attempts):
    """The seeded history, without this week's check (ensure_this_week): that one is only taken when
    the history - dated days back - falls before this Monday, so the total depends on the weekday."""
    from apps.learner.showcase.extras import WEEKLY_CHECK

    return attempts.exclude(quiz__title=WEEKLY_CHECK[0])

class SeedShowcaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with mock.patch.dict(os.environ, {"SHOWCASE_ALLOW": "1", "SHOWCASE_PASSWORD": ""}):
            out = StringIO()
            call_command("seed_showcase", stdout=out)
        cls.output = out.getvalue()
        cls.user = get_user_model().objects.get(username="showcase")
        cls.course = Course.objects.get(owner=cls.user, code="BIO 101")

    def mastery(self, key):
        return ConceptMastery.objects.get(user=self.user, concept__course=self.course, concept__key=key).probability

    # -- demo extras (apps/learner/showcase/extras.py) ------------------------------------
    def test_the_planner_has_a_real_week(self):
        from apps.planner.models import Assignment, Deadline

        deadlines = Deadline.objects.filter(user=self.user, course=self.course)
        self.assertEqual(deadlines.count(), 2)
        self.assertTrue(all(d.due_at > timezone.now() for d in deadlines))
        statuses = set(Assignment.objects.filter(user=self.user, course=self.course).values_list("status", flat=True))
        self.assertEqual(statuses, {"todo", "in_progress", "graded"})

    def test_demo_classmates_fill_the_course_leaderboard_without_passwords(self):
        from apps.learner.showcase.extras import MATE_PREFIX, MATES
        from apps.quizzes.leaderboard import leaderboard_for, normalise_code

        mates = get_user_model().objects.filter(username__startswith=MATE_PREFIX)
        self.assertEqual(mates.count(), len(MATES))
        self.assertFalse(any(m.has_usable_password() for m in mates))
        self.assertFalse(any(m.is_staff for m in mates))
        # Their own BIO 101 (never members of the showcase course: their answers would refit its model).
        self.assertFalse(self.course.memberships.filter(user__in=mates).exists())
        self.assertEqual(Course.objects.filter(owner__in=mates, code=self.course.code).count(), len(MATES))
        self.assertFalse(QuizAttempt.objects.filter(user__in=mates, course=self.course).exists())
        result = leaderboard_for(self.user, scope="course", period="week", course=normalise_code(self.course.code))
        names = [row["name"] for row in result["entries"]]
        self.assertTrue({"Farzana", "Tanvir", "Sadia", "Imran", "Mehjabin"} <= set(names), names)
        # The showcase student is on this week's board too (the weekly check, plus any history this week).
        self.assertGreaterEqual(result["me"]["points"], 60)
        self.assertIsNotNone(result["me"]["rank"])

    def test_extras_are_idempotent(self):
        from apps.learner.showcase.extras import ensure_extras

        before = QuizAttempt.objects.count()
        self.assertEqual(ensure_extras(self.user, self.course, log=lambda *_: None),
                         {"planner": 0, "classmates": 5, "this_week": False})
        self.assertEqual(QuizAttempt.objects.count(), before)

    def test_material_is_processed_and_mapped(self):
        documents = Document.objects.filter(course=self.course)
        self.assertEqual(documents.count(), 5)
        self.assertEqual(set(documents.values_list("status", flat=True)), {"ready"})
        self.assertEqual(documents.filter(file_type="pdf").count(), 3)
        self.assertTrue(ConceptEdge.objects.filter(
            course=self.course, prerequisite__key="light dependent reaction", dependent__key="calvin cycle").exists())
        self.assertIn("history created", self.output)
        self.assertFalse(self.user.has_usable_password())

    def state(self):
        rows = ConceptMastery.objects.filter(user=self.user, course=self.course).select_related("concept")
        return ", ".join(f"{m.concept.key}={m.probability:.2f}" for m in rows.order_by("probability"))

    def test_history_points_at_the_light_reactions(self):
        self.assertEqual(history(QuizAttempt.objects.filter(user=self.user, course=self.course)).count(), 3)
        self.assertEqual(ChatSession.objects.filter(user=self.user, course=self.course).count(), 4)
        self.assertLess(self.mastery("light dependent reaction"), 0.38, self.state())
        self.assertGreaterEqual(self.mastery("chlorophyll"), 0.7, self.state())
        # The Calvin cycle is "learning" before the demo, so failing it live visibly drops it to "weak".
        self.assertGreaterEqual(self.mastery("calvin cycle"), 0.4, self.state())
        self.assertLess(self.mastery("calvin cycle"), 0.7, self.state())
        diagnosis = services.diagnose(self.user, self.course)
        cause = diagnosis["root_causes"][0]
        self.assertEqual(cause["name"], "Light-dependent reactions")
        self.assertEqual(cause["kind"], "prerequisite")
        calvin = next(d for d in cause["dependents"] if d["name"] == "Calvin cycle")
        self.assertEqual(calvin["missed"], 3)
        self.assertEqual(diagnosis["next_step"]["name"], "Light-dependent reactions")
        focus = services.focus(self.user)
        self.assertEqual(focus[0]["next_step"]["name"], "Light-dependent reactions")
        self.assertEqual(focus[0]["next_step"]["reason"], "root_cause")

    def test_the_demo_quiz_is_waiting(self):
        quiz = Quiz.objects.get(user=self.user, course=self.course, title="Calvin cycle check")
        self.assertFalse(quiz.attempts.exists())
        self.assertEqual(quiz.questions.count(), 5)
        self.assertTrue(all(q.concepts.exists() for q in quiz.questions.all()))

    def test_failing_the_demo_quiz_drops_the_calvin_cycle_and_blames_the_light_reactions(self):
        """The live demo moment (docs/demo-script.md): the answers the presenter clicks, through the submit API."""
        quiz = Quiz.objects.get(user=self.user, course=self.course, title=DEMO_QUIZ)
        questions = list(quiz.questions.order_by("order"))
        self.assertEqual(len(questions), len(DEMO_ANSWERS))
        answers = {str(q.pk): q.options.index(choice) for q, choice in zip(questions, DEMO_ANSWERS)}
        client = APIClient(HTTP_HOST="127.0.0.1")
        client.force_authenticate(self.user)
        response = client.post(f"/api/quizzes/{quiz.pk}/submit/", {"answers": answers}, format="json")
        self.assertEqual(response.status_code, 201, response.content[:300])
        body = response.json()
        self.assertEqual(body["attempt"]["correct_count"], 2)
        updates = {u["name"]: u for u in body["mastery_updates"]}
        calvin = updates["Calvin cycle"]
        self.assertFalse(calvin["inferred"])
        self.assertGreaterEqual(calvin["before"], 0.4)  # learning ...
        self.assertLess(calvin["after"], 0.4)  # ... -> weak: it must never rise after three misses
        light = updates["Light-dependent reactions"]
        self.assertTrue(light["inferred"])
        self.assertLess(light["after"], light["before"])
        cause = body["root_cause"]
        self.assertEqual(cause["name"], "Light-dependent reactions")
        self.assertEqual([(d["name"], d["missed"]) for d in cause["dependents"]][:1], [("Calvin cycle", 3)])

    def test_running_again_keeps_everything(self):
        with mock.patch.dict(os.environ, {"SHOWCASE_ALLOW": "1"}):
            out = StringIO()
            call_command("seed_showcase", stdout=out)
        self.assertIn("history kept", out.getvalue())
        self.assertEqual(Course.objects.filter(owner=self.user, code="BIO 101").get().pk, self.course.pk)
        self.assertEqual(history(QuizAttempt.objects.filter(user=self.user)).count(), 3)

    def vectors(self, documents):
        store = VectorStore()
        return {d.title: (store.count_for_document(str(d.pk)), d.chunk_count) for d in documents}

    def test_every_document_is_searchable(self):
        """The tutor finds nothing in a course whose chunks have no vectors, so seeding checks them."""
        counts = self.vectors(Document.objects.filter(course=self.course))
        self.assertTrue(all(stored == chunks > 0 for stored, chunks in counts.values()), counts)

    def test_running_again_restores_missing_vectors(self):
        """A seed whose vectors went to another store (e.g. a leaked CHROMA_DIR) is repaired by running it again."""
        VectorStore().delete_course(str(self.course.pk))
        with mock.patch.dict(os.environ, {"SHOWCASE_ALLOW": "1"}):
            out = StringIO()
            call_command("seed_showcase", stdout=out)
        documents = Document.objects.filter(course=self.course)
        counts = self.vectors(documents)
        self.assertTrue(all(stored == chunks > 0 for stored, chunks in counts.values()), counts)
        self.assertIn("re-embedded", out.getvalue())

    def test_reset_rebuilds(self):
        old = list(Document.objects.filter(course=self.course))
        # A store of this test's own: the reset deletes the fixture's vectors, and the store is not
        # rolled back with the database.
        with tempfile.TemporaryDirectory() as chroma, override_settings(CHROMA_DIR=chroma):
            for document in old:
                DocumentIndexer().index_document(document)
            with mock.patch.dict(os.environ, {"SHOWCASE_ALLOW": "1"}), \
                    self.captureOnCommitCallbacks(execute=True):
                call_command("seed_showcase", "--reset", stdout=StringIO())
            course = Course.objects.get(owner=self.user, code="BIO 101")
            self.assertNotEqual(course.pk, self.course.pk)
            self.assertEqual(history(QuizAttempt.objects.filter(user=self.user)).count(), 3)
            self.assertEqual({stored for stored, _ in self.vectors(old).values()}, {0})
            counts = self.vectors(Document.objects.filter(course=course))
            self.assertTrue(all(stored == chunks > 0 for stored, chunks in counts.values()), counts)
            VectorStore.reset()

    @override_settings(DEBUG=False)
    def test_refuses_outside_debug(self):
        with mock.patch.dict(os.environ, {"SHOWCASE_ALLOW": ""}), self.assertRaises(CommandError):
            call_command("seed_showcase", stdout=StringIO())
