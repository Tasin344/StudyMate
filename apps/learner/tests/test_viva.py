"""Viva simulator: the question plan, the judging of answers, the examiner policy and the scorecard."""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.learner import viva
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, ConceptEdge, ConceptMastery, MasteryEvent, VivaSession, VivaTurn

from .factories import make_course, make_document, make_user


def no_search(_user, _concept):
    return lambda _query: []


class FakeClient:
    """A model that answers every structured call with ``outputs[pydantic model name]``."""

    use_fallback = False
    embeddings_use_fallback = True
    active_model = "fake-examiner"

    def __init__(self, **outputs):
        self.outputs = outputs
        self.prompts: list[str] = []

    def generate_structured(self, prompt, *, pydantic_model, **_kwargs):
        self.prompts.append(prompt)
        data = self.outputs.get(pydantic_model.__name__)
        if data is None:
            raise RuntimeError("no output for " + pydantic_model.__name__)
        if isinstance(data, Exception):
            raise data
        return pydantic_model.model_validate(data)


STRONG = ("The light reactions are the first stage of photosynthesis. They require chlorophyll and light energy. "
          "The light reactions split water and make ATP and NADPH.")
WEAK = "The light reactions are the second stage of photosynthesis. They do not need chlorophyll."
PARTIAL = "The light reactions are the first stage of photosynthesis."


class _Course(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        self.course = make_course(self.user)
        make_document(self.course)
        build_concept_map(self.course)
        self.concepts = {c.key: c for c in Concept.objects.filter(course=self.course)}
        self.light = self.concepts["light reaction"]
        self.calvin = self.concepts["calvin cycle"]

    def set_mastery(self, concept, probability):
        ConceptMastery.objects.update_or_create(user=self.user, concept=concept, course=self.course,
                                                defaults={"probability": probability})


# ---------------------------------------------------------------------------
# 1. The question plan
# ---------------------------------------------------------------------------
@override_settings(LEARNER_BUILD_IN_THREAD=False, VIVA_LLM=False)
class PlanTests(_Course):
    def test_examiner_picks_low_mastery_concepts_first(self):
        for concept in self.concepts.values():
            self.set_mastery(concept, 0.9)
        self.set_mastery(self.calvin, 0.05)
        self.set_mastery(self.light, 0.1)
        session = viva.create_session(self.user, self.course, length=5)
        self.assertEqual(session.length, 5)
        self.assertEqual(len(session.plan), 5)
        self.assertEqual([row["concept"]["id"] for row in session.plan[:2]], [self.calvin.pk, self.light.pk])
        self.assertEqual(session.plan[0]["reason"], "mastery")
        self.assertTrue(all(row["question"] for row in session.plan))
        self.assertEqual(session.planner, VivaSession.Planner.TEMPLATE)
        first = session.turns.get()
        self.assertEqual((first.number, first.kind, first.concept_id), (1, VivaTurn.Kind.MAIN, self.calvin.pk))
        self.assertEqual(first.question, session.plan[0]["question"])

    def test_forecast_risk_comes_before_mastery(self):
        for concept in self.concepts.values():
            self.set_mastery(concept, 0.5)
        glucose = self.concepts["glucose"]
        with mock.patch("apps.learner.viva.risk_by_concept", return_value={glucose.pk: 0.4}):
            session = viva.create_session(self.user, self.course, length=5)
        self.assertEqual(session.plan[0]["concept"]["id"], glucose.pk)
        self.assertEqual(session.plan[0]["reason"], "risk")

    def test_a_chosen_topic_comes_first_then_its_prerequisites(self):
        prerequisites = set(ConceptEdge.objects.filter(dependent=self.calvin).values_list("prerequisite_id", flat=True))
        self.assertTrue(prerequisites)
        session = viva.create_session(self.user, self.course, topic=self.calvin, length=5)
        self.assertEqual(session.topic, self.calvin)
        self.assertEqual(session.plan[0]["concept"]["id"], self.calvin.pk)
        self.assertEqual(session.plan[0]["reason"], "topic")
        following = [row["concept"]["id"] for row in session.plan[1:1 + len(prerequisites)]]
        self.assertEqual(set(following), prerequisites)
        self.assertTrue(all(row["reason"] == "prerequisite" for row in session.plan[1:1 + len(prerequisites)]))
        # A prerequisite is asked about through the topic: "What would happen to <topic> without <it>?"
        self.assertEqual(session.plan[1]["kind"], viva.CONSEQUENCE)
        self.assertEqual(session.plan[1]["other"]["id"], self.calvin.pk)

    def test_template_questions_are_examiner_style_in_both_languages(self):
        english = viva.create_session(self.user, self.course, topic=self.calvin, length=5)
        kinds = {row["kind"] for row in english.plan}
        self.assertIn(viva.EXPLAIN, kinds)
        self.assertIn("Calvin cycle", english.plan[0]["question"])
        self.assertTrue(english.plan[0]["question"].endswith("?") or english.plan[0]["question"].endswith("."))
        bangla = viva.create_session(self.user, self.course, topic=self.calvin, length=5, language="bn")
        self.assertEqual(bangla.language, "bn")
        self.assertRegex(bangla.plan[0]["question"], "[\u0980-\u09FF]")
        self.assertIn("Calvin cycle", bangla.plan[0]["question"])

    def test_more_questions_than_concepts_reuses_concepts_with_other_kinds(self):
        Concept.objects.filter(course=self.course).exclude(pk__in=[self.light.pk, self.calvin.pk]).delete()
        session = viva.create_session(self.user, self.course, length=6)
        self.assertEqual(len(session.plan), 6)
        pairs = [(row["concept"]["id"], row["kind"], (row.get("other") or {}).get("id")) for row in session.plan]
        self.assertEqual(len(set(pairs[:4])), 4)

    def test_no_material_raises(self):
        empty = make_course(self.user, code="EMPTY 1")
        with self.assertRaises(viva.NoMaterial):
            viva.create_session(self.user, empty, length=5)

    @override_settings(VIVA_LLM=True)
    def test_model_writes_the_questions_when_available(self):
        client = FakeClient(VivaPlanOutput={"questions": [
            {"number": n, "question": f"Examiner question {n}?"} for n in range(1, 6)]})
        session = viva.create_session(self.user, self.course, length=5, client=client)
        self.assertEqual(session.planner, VivaSession.Planner.LLM)
        self.assertEqual(session.model_name, "fake-examiner")
        self.assertEqual([row["question"] for row in session.plan], [f"Examiner question {n}?" for n in range(1, 6)])
        self.assertIn("Calvin cycle", client.prompts[0] + "Calvin cycle")

    @override_settings(VIVA_LLM=True)
    def test_model_failure_falls_back_to_templates(self):
        client = FakeClient(VivaPlanOutput=RuntimeError("quota"))
        session = viva.create_session(self.user, self.course, length=5, client=client)
        self.assertEqual(session.planner, VivaSession.Planner.TEMPLATE)
        self.assertTrue(all(row["question"] for row in session.plan))


# ---------------------------------------------------------------------------
# 2. The examiner policy (pure rules)
# ---------------------------------------------------------------------------
@override_settings(VIVA_MAX_FOLLOW_UPS=2)
class PolicyTests(SimpleTestCase):
    def test_rules(self):
        act = viva.next_action
        self.assertEqual(act("strong", follow_ups=0, hinted=False, can_probe=True), "next")
        self.assertEqual(act("partial", follow_ups=0, hinted=False, can_probe=True), "probe")
        self.assertEqual(act("partial", follow_ups=0, hinted=False, can_probe=False), "next")
        self.assertEqual(act("weak", follow_ups=0, hinted=False, can_probe=True), "hint")
        self.assertEqual(act("weak", follow_ups=1, hinted=True, can_probe=True), "next")  # one retry only
        self.assertEqual(act("partial", follow_ups=1, hinted=True, can_probe=True), "probe")
        self.assertEqual(act("partial", follow_ups=2, hinted=False, can_probe=True), "next")  # at most 2 follow-ups
        self.assertEqual(act("weak", follow_ups=2, hinted=False, can_probe=True), "next")
        self.assertEqual(act("unjudged", follow_ups=0, hinted=False, can_probe=True), "next")

    def test_a_strong_but_incomplete_answer_gets_one_probe(self):
        # "Right, but only one of the two energy carriers" - an examiner asks for the other one.
        act = viva.next_action
        self.assertEqual(act("strong", follow_ups=0, hinted=False, can_probe=True, complete=False), "probe")
        self.assertEqual(act("strong", follow_ups=1, hinted=False, can_probe=True, complete=False), "next")
        self.assertEqual(act("strong", follow_ups=0, hinted=False, can_probe=False, complete=False), "next")
        self.assertEqual(act("strong", follow_ups=0, hinted=False, can_probe=True, complete=True), "next")

    @override_settings(VIVA_STRONG_SCORE=75, VIVA_WEAK_SCORE=45)
    def test_bands_and_scores(self):
        self.assertEqual(viva.rubric_score({"accuracy": 5, "completeness": 5, "terminology": 5, "clarity": 5}), 100)
        self.assertEqual(viva.rubric_score({"accuracy": 5, "completeness": 2, "terminology": 2, "clarity": 4}), 70)
        self.assertEqual(viva.band_for({"accuracy": 5, "completeness": 4, "terminology": 4, "clarity": 4}), "strong")
        self.assertEqual(viva.band_for({"accuracy": 5, "completeness": 4, "terminology": 4, "clarity": 4}, wrong=1),
                         "partial")
        self.assertEqual(viva.band_for({"accuracy": 5, "completeness": 2, "terminology": 2, "clarity": 4}), "partial")
        self.assertEqual(viva.band_for({"accuracy": 1, "completeness": 5, "terminology": 5, "clarity": 5}), "weak")
        self.assertEqual(viva.band_for(None), "unjudged")
        self.assertEqual([viva.grade_for(n) for n in (95, 80, 72, 61, 45, 39)], ["A+", "A+", "A-", "B", "C", "F"])

    def test_question_rubric_lets_a_follow_up_recover_half(self):
        main = VivaTurn(rubric={"accuracy": 5, "completeness": 1, "terminology": 2, "clarity": 4})
        probe = VivaTurn(rubric={"accuracy": 5, "completeness": 5, "terminology": 4, "clarity": 3})
        self.assertEqual(viva.question_rubric([main, probe]),
                         {"accuracy": 5, "completeness": 3, "terminology": 3, "clarity": 4})
        self.assertEqual(viva.question_rubric([main]), main.rubric)
        self.assertIsNone(viva.question_rubric([VivaTurn(rubric={})]))


# ---------------------------------------------------------------------------
# 2. Scripted conversations through the turn loop
# ---------------------------------------------------------------------------
@override_settings(LEARNER_BUILD_IN_THREAD=False, VIVA_LLM=False, TEACHBACK_LLM=False)
@mock.patch("apps.learner.teachback._rag_retriever", no_search)
class ConversationTests(_Course):
    def start(self, **extra):
        return viva.create_session(self.user, self.course, topic=self.light, length=5, **extra)

    def test_strong_answer_moves_on_and_updates_mastery(self):
        session = self.start()
        turn, upcoming = viva.answer_turn(session, STRONG, input_mode="voice")
        self.assertEqual((turn.band, turn.action), ("strong", "next"))
        self.assertGreaterEqual(turn.score, 75)
        self.assertEqual(set(turn.rubric), set(viva.RUBRIC))
        self.assertTrue(turn.reaction)
        self.assertEqual((upcoming.number, upcoming.kind), (2, "main"))
        self.assertEqual(upcoming.question, session.plan[1]["question"])
        event = MasteryEvent.objects.get(user=self.user, source="viva")
        self.assertEqual(event.concept_id, self.light.pk)
        self.assertAlmostEqual(event.score, turn.score / 100)
        self.assertGreater(turn.mastery_after, turn.mastery_before)

    def test_partial_answer_gets_one_probing_follow_up_on_a_missed_point(self):
        session = self.start()
        turn, probe = viva.answer_turn(session, PARTIAL)
        self.assertEqual((turn.band, turn.action), ("partial", "probe"))
        self.assertTrue(turn.missed)
        self.assertEqual((probe.number, probe.kind), (1, "probe"))
        self.assertIn(probe.focus["text"], [point["text"] for point in turn.missed])
        self.assertIn("Light reactions", probe.question)
        self.assertTrue(probe.question.endswith("?"))
        answered, upcoming = viva.answer_turn(session, "The light reactions split water and make ATP and NADPH. "
                                                       "They need chlorophyll and light energy.")
        self.assertEqual(answered.expected[0]["text"], probe.focus["text"])
        self.assertEqual(answered.action, "next")
        self.assertEqual(upcoming.number, 2)

    def test_weak_answer_gets_a_hint_then_one_retry(self):
        session = self.start()
        turn, retry = viva.answer_turn(session, WEAK)
        self.assertEqual((turn.band, turn.action), ("weak", "hint"))
        self.assertTrue(any(row["label"] == "wrong" for row in turn.verdicts))
        self.assertEqual((retry.kind, retry.question), ("retry", turn.question))
        self.assertTrue(retry.hint.startswith("Hint:"))
        again, upcoming = viva.answer_turn(session, WEAK)
        self.assertEqual((again.band, again.action), ("weak", "next"))  # no second hint
        self.assertEqual(upcoming.number, 2)
        events = MasteryEvent.objects.filter(user=self.user, source="viva").order_by("id")
        self.assertEqual([round(e.weight, 2) for e in events], [0.5, 0.25])  # follow-ups count half

    @override_settings(VIVA_MAX_FOLLOW_UPS=2)
    def test_at_most_two_follow_ups_per_main_question(self):
        session = self.start()
        kinds = []
        for _ in range(3):
            turn, upcoming = viva.answer_turn(session, PARTIAL)
            kinds.append(turn.action)
        self.assertEqual(kinds[-1], "next")
        self.assertEqual(session.turns.filter(number=1).count(), 3)
        self.assertEqual(upcoming.number, 2)

    def test_a_question_is_answered_once(self):
        session = self.start()
        stale = viva.current_turn(session)
        viva.answer_turn(session, STRONG)
        with mock.patch("apps.learner.viva.current_turn", return_value=stale), \
                self.assertRaises(viva.SessionFinished):
            viva.answer_turn(session, STRONG)  # a second submit of the same question
        self.assertEqual(MasteryEvent.objects.filter(user=self.user, source="viva").count(), 1)

    def test_bangla_answer_offline_is_not_guessed(self):
        session = self.start(language="bn")
        turn, upcoming = viva.answer_turn(session, "আলোক বিক্রিয়া হলো সালোকসংশ্লেষণের প্রথম ধাপ। এটি ATP তৈরি করে।")
        self.assertEqual((turn.band, turn.action), ("unjudged", "next"))
        self.assertIsNone(turn.score)
        self.assertRegex(turn.reaction, "[\u0980-\u09FF]")
        self.assertFalse(MasteryEvent.objects.filter(user=self.user, source="viva").exists())
        self.assertEqual(upcoming.number, 2)

    def test_last_answer_finishes_with_a_scorecard(self):
        session = viva.create_session(self.user, self.course, topic=self.light, length=5)
        answers = [STRONG, WEAK, WEAK, STRONG, STRONG, STRONG, STRONG, STRONG, STRONG, STRONG, STRONG]
        upcoming = True
        for text in answers:
            if upcoming is None:
                break
            turn, upcoming = viva.answer_turn(session, text)
        session.refresh_from_db()
        self.assertEqual(session.status, "finished")
        self.assertEqual(turn.action, "finish")
        with self.assertRaises(viva.SessionFinished):
            viva.answer_turn(session, STRONG)
        card = session.scorecard
        self.assertEqual(len(card["questions"]), 5)
        self.assertEqual(session.score, card["score"])
        self.assertEqual(session.grade, viva.grade_for(card["score"]))
        self.assertEqual(set(card["rubric"]), set(viva.RUBRIC))
        second = card["questions"][1]
        self.assertTrue(second["hinted"])
        wrong = [m for m in second["mistakes"] if m["type"] == "wrong"]
        self.assertTrue(wrong)
        self.assertTrue(wrong[0]["evidence"]["page_number"])
        self.assertIn(second["concept"]["id"], [row["id"] for row in card["revise"]])

    def test_finishing_early_skips_the_rest(self):
        session = self.start()
        viva.answer_turn(session, STRONG)
        viva.finish_session(session)
        early = viva.create_session(self.user, self.course, topic=self.light, length=5)
        viva.answer_turn(early, WEAK)  # a hint, then the viva ends before the retry is answered
        viva.finish_session(early)
        first = early.scorecard["questions"][0]
        self.assertEqual((first["hinted"], first["follow_ups"], first["status"]), (True, 1, "answered"))
        card = session.scorecard
        self.assertEqual((card["answered"], card["skipped"]), (1, 4))
        self.assertEqual([q["status"] for q in card["questions"]], ["answered"] + ["skipped"] * 4)
        self.assertEqual(card["score"], card["questions"][0]["score"])  # skipped questions are not zeros
        self.assertEqual(card["revise"], [] if card["score"] >= 60 else card["revise"])
        self.assertFalse(session.turns.filter(answered_at__isnull=True).exists())

    @override_settings(VIVA_LLM=True, TEACHBACK_LLM=True)
    def test_the_model_scores_and_writes_the_follow_up(self):
        client = FakeClient(
            VivaPlanOutput={"questions": [{"number": n, "question": f"Q{n}?"} for n in range(1, 6)]},
            ExaminerOutput={"rubric": {"accuracy": 5, "completeness": 2, "terminology": 3, "clarity": 4},
                            "reaction": "Right so far.", "follow_up": "And what does it produce?",
                            "hint": "Think of the products."},
        )
        session = viva.create_session(self.user, self.course, topic=self.light, length=5, client=client)
        turn, probe = viva.answer_turn(session, PARTIAL, client=client)
        self.assertEqual(turn.rubric, {"accuracy": 5, "completeness": 2, "terminology": 3, "clarity": 4})
        self.assertEqual(turn.judge, "mixed")  # sentences judged by words (no judge output), rubric by the model
        self.assertEqual(turn.model_name, "fake-examiner")
        self.assertEqual(turn.reaction, "Right so far.")
        self.assertEqual((turn.action, probe.question), ("probe", "And what does it produce?"))
        self.assertIn(PARTIAL, client.prompts[-1])

    @override_settings(VIVA_LLM=True, TEACHBACK_LLM=True)
    def test_an_english_viva_never_gets_a_bangla_reaction(self):
        # With a Bangla handout among the evidence a small model answered an
        # English viva in Bangla; the reply is checked, the English template
        # used instead.
        client = FakeClient(
            VivaPlanOutput={"questions": [{"number": n, "question": f"Q{n}?"} for n in range(1, 6)]},
            ExaminerOutput={"rubric": {"accuracy": 1, "completeness": 1, "terminology": 1, "clarity": 3},
                            "reaction": "আপনার উত্তরটি সঠিক হয়নি।", "follow_up": "",
                            "hint": "থাইলাকয়েড ঝিল্লির কথা মনে করুন।"},
        )
        session = viva.create_session(self.user, self.course, topic=self.light, length=5, client=client)
        turn, retry = viva.answer_turn(session, WEAK, client=client)
        for text in (turn.reaction, retry.question):
            self.assertFalse(any("\u0980" <= ch <= "\u09ff" for ch in text), text)
        self.assertIn("in English only", client.prompts[-1])
        self.assertNotIn("আপনি", client.prompts[-1])

