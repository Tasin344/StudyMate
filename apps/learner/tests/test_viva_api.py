"""Viva API: POST/GET /api/learner/viva/, GET /api/learner/viva/<id>/, POST .../answer/ and .../finish/."""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import AIQuotaOverride
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, MasteryEvent, VivaSession, VivaTurn

from .factories import make_course, make_document, make_user
from .test_viva import STRONG, WEAK

URL = "/api/learner/viva/"


def no_search(_user, _concept):
    return lambda _query: []


@override_settings(LEARNER_BUILD_IN_THREAD=False, VIVA_LLM=False, TEACHBACK_LLM=False)
@mock.patch("apps.learner.teachback._rag_retriever", no_search)
class VivaApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)
        build_concept_map(self.course)
        self.light = Concept.objects.get(course=self.course, key="light reaction")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def start(self, **extra):
        return self.client.post(URL, {"course": str(self.course.pk), **extra}, format="json")

    def test_starting_a_viva_returns_the_first_question_only(self):
        response = self.start(topic=self.light.pk, language="en", length=6)
        self.assertEqual(response.status_code, 201, response.content)
        data = response.data
        self.assertEqual(data["status"], "active")
        self.assertEqual(data["length"], 6)
        self.assertEqual(data["topic"]["id"], self.light.pk)
        self.assertEqual(len(data["plan"]), 6)
        self.assertNotIn("question", data["plan"][1])  # questions stay hidden until asked
        self.assertEqual(data["current"]["number"], 1)
        self.assertEqual(data["current"]["kind"], "main")
        self.assertIn("Light reactions", data["current"]["question"])
        self.assertEqual(data["progress"], {"number": 1, "total": 6, "done": 0})
        self.assertIsNone(data["scorecard"])

    def test_validation(self):
        self.assertEqual(self.start(length=4).status_code, 400)
        self.assertEqual(self.start(length=9).status_code, 400)
        self.assertEqual(self.start(language="fr").status_code, 400)
        stranger = make_user("stranger")
        theirs = make_course(stranger, code="X 1")
        self.assertEqual(self.client.post(URL, {"course": str(theirs.pk)}, format="json").status_code, 404)
        make_document(theirs)
        build_concept_map(theirs)
        their_concept = Concept.objects.filter(course=theirs).first()
        self.assertEqual(self.start(topic=their_concept.pk).status_code, 404)
        empty = make_course(self.user, code="EMPTY 1")
        response = self.client.post(URL, {"course": str(empty.pk)}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "no_material")

    def test_a_strong_answer_moves_on_and_a_weak_one_gets_a_hint(self):
        session_id = self.start(topic=self.light.pk, length=5).data["id"]
        answer_url = f"{URL}{session_id}/answer/"
        strong = self.client.post(answer_url, {"text": STRONG, "input_mode": "voice"}, format="json")
        self.assertEqual(strong.status_code, 200, strong.content)
        self.assertEqual(strong.data["turn"]["band"], "strong")
        self.assertEqual(strong.data["turn"]["action"], "next")
        self.assertEqual(strong.data["turn"]["input_mode"], "voice")
        self.assertEqual(set(strong.data["turn"]["rubric"]), {"accuracy", "completeness", "terminology", "clarity"})
        self.assertEqual(strong.data["next"]["number"], 2)
        weak = self.client.post(answer_url, {"text": WEAK}, format="json")
        self.assertEqual(weak.status_code, 200, weak.content)
        self.assertEqual(weak.data["turn"]["band"], "weak")
        self.assertEqual(weak.data["turn"]["action"], "hint")
        self.assertEqual(weak.data["next"]["kind"], "retry")
        self.assertTrue(weak.data["next"]["hint"])
        self.assertEqual(MasteryEvent.objects.filter(user=self.user, source="viva").count(), 2)
        detail = self.client.get(f"{URL}{session_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.data["turns"]), 3)
        self.assertEqual(detail.data["progress"]["done"], 1)

    def test_finishing_returns_the_scorecard_and_blocks_more_answers(self):
        session_id = self.start(length=5).data["id"]
        self.client.post(f"{URL}{session_id}/answer/", {"text": STRONG}, format="json")
        response = self.client.post(f"{URL}{session_id}/finish/", format="json")
        self.assertEqual(response.status_code, 200, response.content)
        card = response.data["scorecard"]
        self.assertEqual(response.data["status"], "finished")
        self.assertEqual(len(card["questions"]), 5)
        self.assertEqual(card["skipped"], 4)
        self.assertTrue(card["grade"])
        self.assertIsNone(response.data["current"])
        again = self.client.post(f"{URL}{session_id}/answer/", {"text": STRONG}, format="json")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.data["error"]["code"], "finished")

    def test_answers_are_validated_and_sessions_are_private(self):
        session_id = self.start(length=5).data["id"]
        self.assertEqual(self.client.post(f"{URL}{session_id}/answer/", {"text": "  "}, format="json").status_code,
                         400)
        too_long = "word " * 700
        self.assertEqual(self.client.post(f"{URL}{session_id}/answer/", {"text": too_long}, format="json").status_code,
                         400)
        stranger = make_user("stranger3")
        other = APIClient()
        other.force_authenticate(stranger)
        self.assertEqual(other.get(f"{URL}{session_id}/").status_code, 404)
        self.assertEqual(other.post(f"{URL}{session_id}/answer/", {"text": STRONG}, format="json").status_code, 404)
        self.assertEqual(other.post(f"{URL}{session_id}/finish/", format="json").status_code, 404)
        self.assertEqual(other.get(URL).data["results"], [])
        self.assertEqual(APIClient().get(URL).status_code, 401)

    def test_history_lists_own_sessions(self):
        self.start(length=5)
        self.start(length=5, topic=self.light.pk)
        response = self.client.get(URL, {"course": str(self.course.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertEqual(response.data["results"][0]["topic"]["id"], self.light.pk)
        self.assertNotIn("turns", response.data["results"][0])
        self.assertEqual(VivaSession.objects.filter(user=self.user).count(), 2)
        self.assertEqual(VivaTurn.objects.filter(session__user=self.user).count(), 2)

    def test_quotas_answer_429(self):
        session_id = self.start(length=5).data["id"]
        AIQuotaOverride.objects.create(user=self.user, daily_question_limit=0, daily_generation_limit=0)
        response = self.client.post(f"{URL}{session_id}/answer/", {"text": STRONG}, format="json")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["error"]["code"], "quota_exceeded")
        self.assertEqual(self.start(length=5).status_code, 429)
        self.assertFalse(VivaTurn.objects.filter(session_id=session_id, answered_at__isnull=False).exists())
