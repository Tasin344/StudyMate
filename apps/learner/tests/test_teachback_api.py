"""Teach-back API: POST /api/learner/teachback/ (check an explanation) and GET (history)."""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import AIQuotaOverride
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, TeachBackAttempt
from apps.learner.throttles import TeachBackThrottle

from .factories import make_course, make_document, make_user
from .test_teachback import BAD, GOOD

URL = "/api/learner/teachback/"


def no_search(_user, _concept):
    return lambda _query: []


@override_settings(LEARNER_BUILD_IN_THREAD=False, TEACHBACK_LLM=False)
@mock.patch("apps.learner.teachback._rag_retriever", no_search)
class TeachBackApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)
        build_concept_map(self.course)
        self.concept = Concept.objects.get(course=self.course, key="light reaction")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def post(self, text=GOOD, **extra):
        return self.client.post(URL, {"concept": self.concept.pk, "text": text, **extra}, format="json")

    def test_checking_an_explanation_returns_the_attempt(self):
        response = self.post(input_mode="voice", peeked=True, language="auto")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.data
        self.assertEqual(data["concept"]["id"], self.concept.pk)
        self.assertEqual(data["concept"]["name"], "Light reactions")
        self.assertEqual(data["input_mode"], "voice")
        self.assertTrue(data["peeked"])
        self.assertEqual(data["language"], "en")
        self.assertEqual(len([c for c in data["verdicts"] if c["checkable"]]), 4)
        self.assertIn("missed", data)
        self.assertIn("key_points", data)
        self.assertIsInstance(data["score"], int)
        self.assertTrue(data["comment"])
        self.assertEqual(data["judge"], "lexical")
        self.assertGreater(data["mastery"]["after"], data["mastery"]["before"])
        self.assertTrue(TeachBackAttempt.objects.filter(pk=data["id"], user=self.user).exists())

    def test_history_lists_own_attempts_newest_first(self):
        self.post(BAD)
        self.post(GOOD)
        stranger = make_user("stranger")
        other_course = make_course(stranger, code="X 1")
        make_document(other_course)
        build_concept_map(other_course)
        other = Concept.objects.get(course=other_course, key="light reaction")
        TeachBackAttempt.objects.create(user=stranger, concept=other, course=other_course, text="x")
        response = self.client.get(URL, {"concept": self.concept.pk})
        self.assertEqual(response.status_code, 200)
        results = response.data["results"]
        self.assertEqual(len(results), 2)
        self.assertGreater(results[0]["score"], results[1]["score"])
        self.assertEqual(response.data["concept"]["name"], "Light reactions")
        everything = self.client.get(URL).data["results"]
        self.assertEqual({r["id"] for r in everything}, {r["id"] for r in results})

    def test_other_users_concepts_are_not_found(self):
        stranger = make_user("stranger2")
        other_course = make_course(stranger, code="X 2")
        make_document(other_course)
        build_concept_map(other_course)
        other = Concept.objects.get(course=other_course, key="light reaction")
        response = self.client.post(URL, {"concept": other.pk, "text": GOOD}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["error"]["code"], "not_found")
        self.assertEqual(self.client.get(URL, {"concept": other.pk}).status_code, 404)
        self.assertEqual(self.client.get(URL, {"concept": "abc"}).status_code, 404)
        self.assertFalse(TeachBackAttempt.objects.filter(concept=other).exists())

    def test_explanations_are_validated(self):
        too_few_words = self.post("Light reactions are the first stage. They need light.")
        self.assertEqual(too_few_words.status_code, 400)
        self.assertIn("text", too_few_words.data["error"]["details"])
        one_sentence = self.post("The light reactions are the first stage of photosynthesis and they need "
                                 "chlorophyll and light energy to split water and make ATP")
        self.assertEqual(one_sentence.status_code, 400)
        self.assertEqual(self.post(GOOD + " Light." * 700).status_code, 400)
        self.assertEqual(self.post(language="fr").status_code, 400)
        self.assertEqual(self.post(input_mode="video").status_code, 400)
        self.assertEqual(self.client.post(URL, {"text": GOOD}, format="json").status_code, 400)
        self.assertFalse(TeachBackAttempt.objects.exists())

    def test_signed_out_requests_are_refused(self):
        anonymous = APIClient()
        self.assertIn(anonymous.post(URL, {"concept": self.concept.pk, "text": GOOD}, format="json").status_code,
                      (401, 403))
        self.assertIn(anonymous.get(URL).status_code, (401, 403))

    def test_the_question_quota_answers_429(self):
        AIQuotaOverride.objects.create(user=self.user, daily_question_limit=0)
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["error"]["code"], "quota_exceeded")

    def test_a_concept_without_material_answers_409(self):
        self.course.chunks.all().delete()
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "no_material")

    @mock.patch.object(TeachBackThrottle, "THROTTLE_RATES", {"teachback": "2/hour"})
    def test_checks_are_throttled_but_history_is_not(self):
        codes = [self.post().status_code for _ in range(3)]
        self.assertEqual(codes, [201, 201, 429])
        self.assertEqual(self.client.get(URL, {"concept": self.concept.pk}).status_code, 200)
