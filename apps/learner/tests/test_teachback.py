"""Teach-back: checking a student's explanation of a concept against the material."""

from __future__ import annotations

from unittest import mock

from django.test import TestCase, override_settings

from apps.ai_engine.verification import CONTRADICTED, SUPPORTED
from apps.core.models import AIQuotaOverride, UsageEvent
from apps.core.usage import QuotaExceeded
from apps.learner import teachback
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, ConceptMastery, MasteryEvent, TeachBackAttempt

from .factories import make_course, make_document, make_user

GOOD = (
    "The light reactions are the first stage of photosynthesis. They require chlorophyll and light energy. "
    "The light reactions split water and make ATP and NADPH. "
    "The Calvin cycle then uses the ATP and NADPH from the light reactions."
)
BAD = (
    "The light reactions are the second stage of photosynthesis. The light reactions do not require chlorophyll. "
    "They split glucose to make oxygen."
)
PARTIAL = "The light reactions are the first stage of photosynthesis. They happen when sunlight reaches a leaf."
BANGLA = (
    "আলোক বিক্রিয়া হলো সালোকসংশ্লেষণের প্রথম ধাপ। "
    "এই ধাপে ক্লোরোফিল আলোক শক্তি শোষণ করে এবং পানি ভেঙে শক্তি তৈরি করে।"
)


def no_search(_query):
    return []


@override_settings(LEARNER_BUILD_IN_THREAD=False, TEACHBACK_LLM=True)
class TeachBackFixture(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.document = make_document(self.course)
        build_concept_map(self.course)
        self.concept = Concept.objects.get(course=self.course, key="light reaction")

    def check(self, text, **kwargs):
        concepts = list(Concept.objects.filter(course=self.course))
        chunks = teachback.concept_passages(self.user, self.concept, retriever=no_search)
        return teachback.check_explanation(
            text, concept=self.concept, concepts=concepts, chunks=chunks, **kwargs,
        )


class PassageTests(TeachBackFixture):
    def test_passages_start_with_the_concepts_source_page_and_stay_in_the_users_course(self):
        stranger = make_user("stranger")
        other = make_course(stranger, code="BIO 101")
        make_document(other, title="Stranger slides")
        chunks = teachback.concept_passages(self.user, self.concept, retriever=no_search)
        self.assertTrue(chunks)
        self.assertEqual(chunks[0]["page_number"], self.concept.source_page)
        self.assertEqual({c["document_id"] for c in chunks}, {str(self.document.pk)})
        self.assertIn("ATP and NADPH", " ".join(c["text"] for c in chunks))

    def test_retrieved_passages_are_added_without_duplicates(self):
        page4 = self.document.chunks.get(page_number=4)
        hit = {
            "text": page4.text, "document_id": str(self.document.pk), "document_title": self.document.title,
            "page_number": 4, "page_label": "Page",
        }
        chunks = teachback.concept_passages(self.user, self.concept, retriever=lambda q: [hit, hit])
        self.assertEqual(sum(1 for c in chunks if c["text"] == page4.text), 1)


class DeterministicCheckTests(TeachBackFixture):
    def test_a_correct_explanation_is_supported_and_scores_high(self):
        result = self.check(GOOD, use_llm=False)
        verdicts = [c["verdict"] for c in result["claims"] if c["checkable"]]
        self.assertEqual(len(verdicts), 4)
        self.assertNotIn(CONTRADICTED, verdicts)
        self.assertGreaterEqual(verdicts.count(SUPPORTED), 3)
        self.assertEqual(result["judge"], "lexical")
        self.assertEqual(result["language"], "en")
        self.assertGreaterEqual(result["score"], 60)
        self.assertTrue(result["comment"])
        supported = next(c for c in result["claims"] if c["verdict"] == SUPPORTED)
        self.assertEqual(supported["label"], "correct")
        self.assertEqual(supported["evidence"]["document_id"], str(self.document.pk))

    def test_planted_misconceptions_are_marked_wrong(self):
        result = self.check(BAD, use_llm=False)
        rows = [c for c in result["claims"] if c["checkable"]]
        self.assertEqual([c["verdict"] for c in rows], [CONTRADICTED] * 3)
        self.assertEqual({c["label"] for c in rows}, {"wrong"})
        self.assertEqual(rows[2]["reason_code"], "swapped_term")
        self.assertEqual(rows[2]["reason_params"]["said"], "Glucose")
        self.assertEqual(result["counts"]["wrong"], 3)
        self.assertEqual(result["score"], 0)
        self.assertLess(result["score"], self.check(GOOD, use_llm=False)["score"])

    def test_key_points_cover_the_definition_and_the_relation_to_other_concepts(self):
        result = self.check(PARTIAL, use_llm=False)
        points = result["key_points"]
        self.assertGreaterEqual(len(points), 3)
        self.assertEqual(points[0]["kind"], "definition")
        self.assertTrue(points[0]["covered"])
        self.assertTrue(any(p["kind"] == "relation" for p in points))
        missed = result["missed"]
        self.assertTrue(missed)
        self.assertTrue(all(not p["covered"] for p in missed))
        atp = next(p for p in missed if "ATP" in p["text"])
        self.assertEqual(atp["evidence"]["page_number"], 2)
        self.assertLess(result["coverage"], 1.0)

    def test_score_is_correctness_times_coverage(self):
        rows = [{"verdict": "supported"}, {"verdict": "partial"}, {"verdict": "contradicted"}, {"verdict": None}]
        points = [{"covered": True}, {"covered": False}]
        correctness, coverage, score = teachback.explanation_score(rows, points)
        self.assertAlmostEqual(correctness, (1 + 0.5 - 0.5) / 3, places=3)
        self.assertEqual(coverage, 0.5)
        self.assertEqual(score, round(100 * correctness * coverage))
        self.assertEqual(teachback.explanation_score([{"verdict": "contradicted"}], points)[2], 0)
        self.assertEqual(teachback.explanation_score([{"verdict": None}], points), (None, None, None))

    def test_bangla_against_english_material_is_not_guessed_offline(self):
        result = self.check(BANGLA, use_llm=False)
        rows = [c for c in result["claims"] if c["checkable"]]
        self.assertTrue(rows)
        self.assertTrue(all(c["verdict"] is None and c["reason_code"] == "cross_language" for c in rows))
        self.assertEqual(result["language"], "bn")
        self.assertIsNone(result["score"])
        self.assertEqual(result["missed"], [])
        self.assertTrue(all(p["covered"] is None for p in result["key_points"]))
        self.assertIn("ইংরেজি", result["comment"])

    def test_the_comment_follows_the_requested_language(self):
        self.assertIn("ব্যাখ্যা", self.check(GOOD, use_llm=False, language="bn")["comment"])


def fake_client(output=None, error=None):
    client = mock.Mock()
    client.use_fallback = False
    client.embeddings_use_fallback = True
    client.active_model = "gemini-test"
    if error is not None:
        client.generate_structured.side_effect = error
    else:
        client.generate_structured.return_value = teachback.TeachBackOutput.model_validate(output)
    return client


LOCATION_PAGES = [
    (1, "The thylakoid is a flattened membrane sac inside the chloroplast. The stroma is the fluid that "
        "surrounds the thylakoids inside the chloroplast."),
    (2, "The light reactions are the first stage of photosynthesis. They take place in the thylakoid membranes "
        "of the chloroplast. The light reactions make ATP and NADPH."),
    (3, "The Calvin cycle is the second stage of photosynthesis. It runs in the stroma of the chloroplast. "
        "The Calvin cycle uses ATP and NADPH from the light reactions."),
]


@override_settings(LEARNER_BUILD_IN_THREAD=False)
class SwappedPlaceTests(TestCase):
    """A sentence that matches the material word for word except one concept.

    "They take place in the stroma" differs from the material's "They take
    place in the thylakoid membranes" only in the place: the classic
    misconception. The word overlap alone said "correct".
    """

    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course, title="Chloroplast notes", pages=LOCATION_PAGES,
                      key_terms=["Light reactions", "Calvin cycle", "Thylakoid", "Stroma", "Chloroplast"])
        build_concept_map(self.course)
        self.concept = Concept.objects.get(course=self.course, key="light reaction")

    def rows(self, text):
        concepts = list(Concept.objects.filter(course=self.course))
        chunks = teachback.concept_passages(self.user, self.concept, retriever=no_search)
        result = teachback.check_explanation(text, concept=self.concept, concepts=concepts, chunks=chunks,
                                             use_llm=False)
        return [c for c in result["claims"] if c["checkable"]]

    def test_the_wrong_place_is_marked_wrong(self):
        rows = self.rows("The light reactions take place in the stroma of the chloroplast. "
                         "They make ATP and NADPH.")
        self.assertEqual(rows[0]["verdict"], CONTRADICTED, rows[0])
        self.assertEqual(rows[0]["reason_code"], "swapped_term")
        self.assertEqual(rows[0]["reason_params"]["said"].lower(), "stroma")
        self.assertEqual(rows[1]["verdict"], SUPPORTED)

    def test_the_wrong_place_is_caught_behind_a_pronoun_too(self):
        rows = self.rows("The light reactions are the first stage of photosynthesis. "
                         "They take place in the stroma of the chloroplast.")
        self.assertEqual(rows[1]["verdict"], CONTRADICTED, rows[1])

    def test_the_right_place_stays_correct(self):
        rows = self.rows("The light reactions are the first stage of photosynthesis. "
                         "They take place in the thylakoid membranes of the chloroplast.")
        self.assertEqual([r["verdict"] for r in rows], [SUPPORTED, SUPPORTED])


class LlmCheckTests(TeachBackFixture):
    def test_the_model_judges_every_sentence_lists_key_points_and_comments_in_one_call(self):
        client = fake_client({
            "verdicts": [
                {"claim": 1, "verdict": "supported", "evidence": "E1", "reason": "The material says so."},
                {"claim": 2, "verdict": "contradicted", "evidence": "E2", "reason": "They need chlorophyll."},
                {"claim": 3, "verdict": "unsupported", "evidence": None, "reason": "Not in the material."},
            ],
            "key_points": [
                {"point": "They are the first stage of photosynthesis.", "evidence": "E1", "covered": True},
                {"point": "They need chlorophyll and light to make ATP and NADPH.", "evidence": "E2", "covered": False},
            ],
            "comment": "Good start. Check what the light reactions need.",
        })
        result = self.check(BAD, client=client, use_llm=True)
        client.generate_structured.assert_called_once()
        prompt = client.generate_structured.call_args.args[0]
        self.assertIn("Light reactions", prompt)
        self.assertIn("do not require chlorophyll", prompt)
        self.assertEqual(result["judge"], "llm")
        self.assertEqual(result["model"], "gemini-test")
        self.assertEqual([c["verdict"] for c in result["claims"]], ["supported", "contradicted", "unsupported"])
        self.assertEqual(result["claims"][1]["reason"], "They need chlorophyll.")
        self.assertEqual(len(result["missed"]), 1)
        self.assertEqual(result["missed"][0]["evidence"]["page_number"], 2)
        self.assertEqual(result["comment"], "Good start. Check what the light reactions need.")
        self.assertEqual(result["coverage"], 0.5)

    def test_bangla_is_judged_by_the_model_across_languages(self):
        client = fake_client({
            "verdicts": [{"claim": 1, "verdict": "supported", "evidence": "E1", "reason": "উপাদানে আছে।"},
                         {"claim": 2, "verdict": "partial", "evidence": "E2", "reason": "আংশিক।"}],
            "key_points": [{"point": "প্রথম ধাপ", "evidence": "E1", "covered": True}],
            "comment": "ভালো ব্যাখ্যা।",
        })
        result = self.check(BANGLA, client=client, use_llm=True)
        self.assertEqual([c["verdict"] for c in result["claims"]], ["supported", "partial"])
        self.assertEqual(result["score"], 75)
        self.assertIn("Bangla", client.generate_structured.call_args.args[0])

    def test_a_model_failure_falls_back_to_the_deterministic_judge(self):
        result = self.check(BAD, client=fake_client(error=RuntimeError("quota")), use_llm=True)
        self.assertEqual(result["judge"], "lexical")
        self.assertEqual(result["counts"]["wrong"], 3)

    def test_sentences_the_model_skipped_are_judged_lexically(self):
        client = fake_client({"verdicts": [{"claim": 1, "verdict": "supported", "evidence": "E1", "reason": ""}],
                              "key_points": [], "comment": ""})
        result = self.check(GOOD, client=client, use_llm=True)
        self.assertEqual(result["judge"], "mixed")
        self.assertEqual([c["judge"] for c in result["claims"]][:2], ["llm", "lexical"])
        # No key points from the model: the deterministic ones are used; no comment: the template.
        self.assertTrue(result["key_points"])
        self.assertTrue(result["comment"])


@override_settings(LEARNER_BUILD_IN_THREAD=False, TEACHBACK_LLM=False, TEACHBACK_MASTERY_WEIGHT=0.5)
class EvaluateExplanationTests(TeachBackFixture):
    def test_an_attempt_is_stored_and_updates_mastery_by_the_score(self):
        attempt = teachback.evaluate_explanation(self.user, self.concept, GOOD, input_mode="voice", peeked=True,
                                                 retriever=no_search)
        self.assertIsInstance(attempt, TeachBackAttempt)
        self.assertEqual(attempt.input_mode, "voice")
        self.assertTrue(attempt.peeked)
        self.assertEqual(attempt.course, self.course)
        self.assertGreater(attempt.score, 0)
        self.assertEqual(len(attempt.verdicts), 4)
        event = MasteryEvent.objects.get(user=self.user, concept=self.concept)
        self.assertEqual(event.source, MasteryEvent.Source.TEACHBACK)
        self.assertAlmostEqual(event.score, attempt.score / 100)
        self.assertEqual(event.weight, 0.5)
        mastery = ConceptMastery.objects.get(user=self.user, concept=self.concept)
        self.assertEqual(mastery.evidence_count, 1)
        self.assertAlmostEqual(attempt.mastery_after, mastery.probability, places=3)
        self.assertGreater(attempt.mastery_after, attempt.mastery_before)

    def test_usage_is_recorded_as_a_tutor_question(self):
        attempt = teachback.evaluate_explanation(self.user, self.concept, GOOD, retriever=no_search)
        event = UsageEvent.objects.get(user=self.user, event_type=UsageEvent.EventType.CHAT_QUESTION)
        self.assertEqual(event.course, self.course)
        self.assertEqual(event.metadata["teachback_attempt"], attempt.pk)

    def test_the_daily_question_quota_applies(self):
        AIQuotaOverride.objects.create(user=self.user, daily_question_limit=0)
        with self.assertRaises(QuotaExceeded):
            teachback.evaluate_explanation(self.user, self.concept, GOOD, retriever=no_search)
        self.assertFalse(TeachBackAttempt.objects.exists())

    def test_an_unjudged_explanation_leaves_mastery_alone(self):
        attempt = teachback.evaluate_explanation(self.user, self.concept, BANGLA, retriever=no_search)
        self.assertIsNone(attempt.score)
        self.assertFalse(MasteryEvent.objects.filter(user=self.user).exists())
        self.assertEqual(attempt.mastery_before, attempt.mastery_after)

    def test_a_concept_without_material_cannot_be_checked(self):
        self.document.chunks.all().delete()
        with self.assertRaises(teachback.NoMaterial):
            teachback.evaluate_explanation(self.user, self.concept, GOOD, retriever=no_search)

    def test_replay_keeps_teachback_observations_direct(self):
        from apps.learner import services

        teachback.evaluate_explanation(self.user, self.concept, GOOD, retriever=no_search)
        before = ConceptMastery.objects.get(user=self.user, concept=self.concept)
        services.replay(self.user, self.course)
        after = ConceptMastery.objects.get(user=self.user, concept=self.concept)
        self.assertAlmostEqual(before.probability, after.probability)
        self.assertEqual(after.evidence_count, 1)
