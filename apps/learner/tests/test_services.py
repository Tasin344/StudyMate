"""Knowledge tracing on the database: quiz/flashcard/hint observations, diagnosis, repair, backfill, fitting."""

from __future__ import annotations

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.learner import services
from apps.learner.extraction import build_concept_map
from apps.learner.models import Concept, ConceptMap, ConceptMastery, MasteryEvent
from apps.quizzes.models import Question, QuestionResponse, QuizAttempt

from .factories import CALVIN_QUESTIONS, make_course, make_deck, make_document, make_quiz, make_user

WRONG = 1  # every factory question has the right answer at index 0


@override_settings(LEARNER_BUILD_IN_THREAD=False)
class LearnerFixture(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course(self.user)
        self.document = make_document(self.course)
        build_concept_map(self.course)
        self.quiz, self.questions = make_quiz(self.course, CALVIN_QUESTIONS)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def concept(self, key):
        return Concept.objects.get(course=self.course, key=key)

    def submit(self, answers):
        return self.client.post(
            f"/api/quizzes/{self.quiz.pk}/submit/",
            {"answers": {str(q.pk): a for q, a in zip(self.questions, answers)}, "time_taken_seconds": 30},
            format="json",
        )


class QuizObservationTests(LearnerFixture):
    def test_submitting_a_quiz_returns_mastery_updates_and_the_root_cause(self):
        # Miss the three Calvin cycle questions and the light reactions one; get chlorophyll right.
        response = self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        self.assertEqual(response.status_code, 201, response.content)
        updates = {u["name"]: u for u in response.data["mastery_updates"]}
        calvin = updates["Calvin cycle"]
        self.assertGreaterEqual(calvin["answered"], 3)
        self.assertLess(calvin["after"], calvin["before"])
        self.assertFalse(calvin["inferred"])
        self.assertGreater(updates["Chlorophyll"]["after"], updates["Chlorophyll"]["before"])
        cause = response.data["root_cause"]
        self.assertEqual(cause["name"], "Light reactions")
        self.assertEqual(cause["kind"], "prerequisite")
        by_name = {d["name"]: d for d in cause["dependents"]}
        self.assertEqual(by_name["Calvin cycle"]["missed"], 3)
        self.assertLess(cause["mastery"], 0.2)
        self.assertEqual(cause["source_page"], 2)

        calvin_concept = self.concept("calvin cycle")
        events = MasteryEvent.objects.filter(user=self.user, concept=calvin_concept, source="quiz")
        self.assertGreaterEqual(events.count(), 3)
        mastery = ConceptMastery.objects.get(user=self.user, concept=calvin_concept)
        self.assertAlmostEqual(mastery.probability, calvin["after"], places=3)
        self.assertGreaterEqual(mastery.evidence_count, 3)

    def test_a_first_answer_on_a_concept_says_it_was_untested_before(self):
        # The results page must not show "20% -> 63%" for a concept nobody had tested: the 20% is the prior.
        first = {u["name"]: u for u in self.submit([0, 0, 0, 0, 0]).data["mastery_updates"]}
        self.assertTrue(first["Calvin cycle"]["untested_before"])
        second = {u["name"]: u for u in self.submit([0, 0, 0, 0, 0]).data["mastery_updates"]}
        self.assertFalse(second["Calvin cycle"]["untested_before"])

    def test_all_right_raises_mastery_and_has_no_root_cause(self):
        response = self.submit([0, 0, 0, 0, 0])
        self.assertIsNone(response.data["root_cause"])
        self.assertTrue(all(u["after"] > u["before"] for u in response.data["mastery_updates"] if not u["inferred"]))

    def test_questions_created_after_the_map_are_linked_when_answered(self):
        self.quiz.questions.all().delete()
        self.questions = [Question.objects.create(quiz=self.quiz, text="What does the Calvin cycle make?",
                                                  options=["Sugar", "Salt"], correct_index=0)]
        response = self.submit([WRONG])
        self.assertIn("Calvin cycle", {u["name"] for u in response.data["mastery_updates"]})

    def test_a_failing_learner_model_never_breaks_the_submission(self):
        with mock.patch.object(services, "record", side_effect=RuntimeError("boom")):
            response = self.submit([0, 0, 0, 0, 0])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["mastery_updates"], [])
        self.assertIsNone(response.data["root_cause"])

    def test_a_course_without_a_map_gives_no_updates(self):
        other = make_course(self.user, code="EMPTY 2")
        quiz, questions = make_quiz(other, CALVIN_QUESTIONS[:1])
        response = self.client.post(f"/api/quizzes/{quiz.pk}/submit/",
                                    {"answers": {str(questions[0].pk): 0}, "time_taken_seconds": 5}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["mastery_updates"], [])


class FlashcardAndHintTests(LearnerFixture):
    def test_flashcard_ratings_are_observations(self):
        deck, cards = make_deck(self.course, [("What is chlorophyll?", "A green pigment", "")])
        url = f"/api/decks/{deck.pk}/review/"
        self.assertEqual(self.client.post(url, {"card": str(cards[0].pk), "rating": "again"}).status_code, 200)
        self.client.post(url, {"card": str(cards[0].pk), "rating": "hard"})
        events = list(MasteryEvent.objects.filter(source="flashcard").order_by("id"))
        self.assertEqual([e.score for e in events], [0.0, 0.6])
        self.assertEqual(events[0].concept.key, "chlorophyll")
        self.assertEqual(events[0].flashcard_id, cards[0].pk)

    @override_settings(LEARNER_HINT_WEIGHT=0.25)
    def test_a_hint_request_is_weak_negative_evidence(self):
        ConceptMastery.objects.create(user=self.user, concept=self.concept("calvin cycle"), course=self.course,
                                      probability=0.6)
        touched = services.record_hint(self.user, self.course, text="Can I get a hint about the Calvin cycle?")
        self.assertEqual(touched, 1)
        event = MasteryEvent.objects.get(source="hint")
        self.assertEqual(event.weight, 0.25)
        self.assertLess(event.p_after, 0.6)
        self.assertGreater(event.p_after, services.bkt.update(0.6, 0.0, services.default_params(), learn=False))
        self.assertEqual(ConceptMastery.objects.get(concept__key="calvin cycle").evidence_count, 0)


class ReadingTests(LearnerFixture):
    def test_mastery_for_by_course_and_by_name(self):
        self.submit([0, 0, 0, WRONG, 0])
        everything = services.mastery_for(self.user, self.course)
        self.assertEqual(set(everything), set(Concept.objects.filter(course=self.course).values_list("name", flat=True)))
        self.assertGreater(everything["Calvin cycle"], 0.5)
        named = services.mastery_for(self.user, concept_names=["calvin cycles", "nothing"])
        self.assertEqual(list(named), ["Calvin cycle"])
        self.assertEqual(services.mastery_for(make_user("other"), self.course), {})

    def test_diagnosis_and_next_step(self):
        self.submit([WRONG, WRONG, WRONG, WRONG, 0])
        result = services.diagnose(self.user, self.course)
        self.assertEqual(result["root_causes"][0]["name"], "Light reactions")
        self.assertEqual(result["next_step"]["name"], "Light reactions")
        self.assertEqual(result["next_step"]["reason"], "root_cause")

    def test_next_step_for_a_new_student_starts_at_the_foundations(self):
        step = services.diagnose(self.user, self.course)["next_step"]
        self.assertEqual(step["reason"], "start")
        prerequisites = services.course_graph(self.course).prerequisites
        self.assertFalse(prerequisites.get(step["id"]))


class RepairSessionTests(LearnerFixture):
    def test_repair_session_uses_missed_questions_first_cards_and_the_reader_page(self):
        self.submit([WRONG, 0, WRONG, 0, 0])
        deck, cards = make_deck(self.course, [("Where does the Calvin cycle run?", "Stroma", "")])
        calvin = self.concept("calvin cycle")
        session = services.create_repair_session(self.user, calvin)
        quiz = session["quiz"]
        texts = list(quiz.questions.order_by("order").values_list("text", flat=True))
        self.assertEqual(texts[:2], [CALVIN_QUESTIONS[0][0], CALVIN_QUESTIONS[2][0]])
        self.assertIn("Calvin cycle", quiz.title)
        self.assertTrue(all(q.concepts.filter(pk=calvin.pk).exists() for q in quiz.questions.all()))
        self.assertEqual(session["flashcards"], cards)
        self.assertEqual(session["reader"]["page"], 3)
        self.assertEqual(session["generated"], 0)

    def test_too_few_questions_are_topped_up_by_the_generator(self):
        from apps.ai_engine.schemas import QuizOutput

        output = QuizOutput.model_validate({"questions": [
            {"question": "What does carbon fixation attach CO2 to?", "options": ["RuBP", "ATP", "DNA", "Water"],
             "correct_index": 0, "explanation": "RuBP.", "topic": "Carbon fixation"},
        ]})
        fixation = self.concept("carbon fixation")
        with mock.patch("apps.ai_engine.generation.GenerationService.generate_weak_topic_quiz",
                        return_value=output) as generate:
            session = services.create_repair_session(self.user, fixation)
        generate.assert_called_once()
        self.assertEqual(generate.call_args.kwargs["weak_topics"], ["Carbon fixation"])
        self.assertEqual(session["generated"], 1)
        self.assertIn("RuBP", session["quiz"].questions.last().options)

    def test_a_failing_generator_still_gives_the_reader_page(self):
        from apps.ai_engine.exceptions import AIEngineError

        with mock.patch("apps.ai_engine.generation.GenerationService.generate_weak_topic_quiz",
                        side_effect=AIEngineError("rate limited")):
            session = services.create_repair_session(self.user, self.concept("carbon fixation"))
        self.assertIsNone(session["quiz"])
        self.assertEqual(session["reader"]["document"], str(self.document.pk))


class ReplayTests(LearnerFixture):
    def _offline_attempt(self, answers):
        attempt = QuizAttempt.objects.create(quiz=self.quiz, user=self.user, course=self.course)
        for question, answer in zip(self.questions, answers):
            QuestionResponse.objects.create(attempt=attempt, question=question, user=self.user, course=self.course,
                                            answer=answer, score=1.0 if answer == 0 else 0.0, is_correct=answer == 0)
        return attempt

    def test_backfill_replays_history_once(self):
        self._offline_attempt([WRONG, WRONG, WRONG, 0, 0])
        out = StringIO()
        call_command("backfill_mastery", "--course", str(self.course.pk), stdout=out)
        events = MasteryEvent.objects.filter(course=self.course)
        count = events.count()
        self.assertGreaterEqual(count, 5)
        self.assertTrue(all(e.replayed for e in events))
        calvin = ConceptMastery.objects.get(user=self.user, concept__key="calvin cycle")
        self.assertLess(calvin.probability, 0.2)
        call_command("backfill_mastery", "--all", stdout=StringIO())
        self.assertEqual(MasteryEvent.objects.filter(course=self.course).count(), count)
        self.assertAlmostEqual(
            ConceptMastery.objects.get(pk=calvin.pk).probability, calvin.probability, places=6)

    def test_replay_reproduces_the_online_estimate(self):
        self.submit([WRONG, 0, WRONG, WRONG, 0])
        self.submit([0, 0, WRONG, 0, 0])
        online = dict(ConceptMastery.objects.filter(user=self.user).values_list("concept_id", "probability"))
        services.replay(self.user, self.course)
        replayed = dict(ConceptMastery.objects.filter(user=self.user).values_list("concept_id", "probability"))
        self.assertEqual(set(online), set(replayed))
        for concept_id, p in online.items():
            self.assertAlmostEqual(p, replayed[concept_id], places=6)

    @override_settings(LEARNER_FIT_MIN_OBSERVATIONS=10)
    def test_parameters_are_fitted_once_there_is_enough_data(self):
        for answers in ([WRONG, WRONG, 0, WRONG, 0], [0, WRONG, 0, 0, 0], [0, 0, 0, 0, 0]):
            self.submit(answers)
        state = ConceptMap.objects.get(course=self.course)
        self.assertGreaterEqual(state.fitted_on, 10)
        self.assertIsNotNone(state.fitted_at)
        params = services.params_for(self.course)
        self.assertEqual(params.p_init, state.p_init)

    @override_settings(LEARNER_FIT_MIN_OBSERVATIONS=0)
    def test_fitting_can_be_disabled(self):
        self.submit([0, 0, 0, 0, 0])
        self.assertIsNone(services.fit_course(self.course))
        self.assertEqual(ConceptMap.objects.get(course=self.course).fitted_on, 0)


class ExamPrepWeightingTests(LearnerFixture):
    def test_unmastered_concepts_rank_first_in_the_study_plan(self):
        from apps.planner.study_plan import collect_topics

        self.submit([0, 0, 0, WRONG, WRONG])  # Calvin cycle right; light reactions and chlorophyll wrong
        ranked = [name.casefold() for name, _ in collect_topics(self.user, self.course)]
        self.assertLess(ranked.index("light reactions"), ranked.index("calvin cycle"))
        weights = dict(collect_topics(self.user, self.course))
        self.assertIn("Glucose", weights)  # a concept of the map, not a key term
