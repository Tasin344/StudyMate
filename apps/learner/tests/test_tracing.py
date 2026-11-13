"""Bayesian Knowledge Tracing maths, propagation, fitting and diagnosis (no database)."""

from __future__ import annotations

import random

from django.test import SimpleTestCase

from apps.learner.bkt import (
    Params,
    Tracer,
    fit_params,
    next_best_step,
    p_correct,
    rank_root_causes,
    sequence_log_likelihood,
    update,
)

DEFAULT = Params()


class UpdateTests(SimpleTestCase):
    def test_right_answers_raise_and_wrong_answers_lower_mastery(self):
        self.assertGreater(update(0.4, 1.0, DEFAULT), 0.4)
        self.assertLess(update(0.4, 0.0, DEFAULT, learn=False), 0.4)

    def test_partial_credit_lands_between_right_and_wrong(self):
        right, half, wrong = (update(0.4, s, DEFAULT) for s in (1.0, 0.5, 0.0))
        self.assertLess(wrong, half)
        self.assertLess(half, right)

    def test_weight_scales_the_evidence(self):
        strong = update(0.5, 0.0, DEFAULT, weight=1.0, learn=False)
        weak = update(0.5, 0.0, DEFAULT, weight=0.25, learn=False)
        self.assertLess(strong, weak)
        self.assertLess(weak, 0.5)
        self.assertAlmostEqual(update(0.5, 0.0, DEFAULT, weight=0.0, learn=False), 0.5)

    def test_textbook_values(self):
        # P(L|correct) = 0.2*0.9 / (0.2*0.9 + 0.8*0.2) = 0.5294; then learning 0.15.
        self.assertAlmostEqual(update(0.2, 1.0, DEFAULT), 0.5294 + (1 - 0.5294) * 0.15, places=3)
        self.assertAlmostEqual(p_correct(0.2, DEFAULT), 0.2 * 0.9 + 0.8 * 0.2)


class PropagationTests(SimpleTestCase):
    graph = {"calvin": [("light", 0.9)], "light": [("chlorophyll", 0.8)]}

    def test_failing_a_concept_lowers_its_prerequisites(self):
        tracer = Tracer(DEFAULT, self.graph, state={"light": 0.5, "chlorophyll": 0.5})
        result = tracer.observe("calvin", 0.0)
        self.assertLess(tracer.probability("light"), 0.5)
        self.assertLess(tracer.probability("chlorophyll"), 0.5)
        # Two hops away moves less than one hop away.
        self.assertGreater(tracer.probability("chlorophyll"), tracer.probability("light"))
        self.assertEqual(set(result.inferred), {"light", "chlorophyll"})

    def test_success_raises_prerequisites_a_little(self):
        tracer = Tracer(DEFAULT, self.graph, state={"light": 0.5})
        tracer.observe("calvin", 1.0)
        self.assertGreater(tracer.probability("light"), 0.5)
        self.assertLess(tracer.probability("light"), update(0.5, 1.0, DEFAULT, learn=False))

    def test_without_propagation_prerequisites_stay(self):
        tracer = Tracer(DEFAULT, self.graph, propagate=False, state={"light": 0.5})
        tracer.observe("calvin", 0.0)
        self.assertEqual(tracer.probability("light"), 0.5)


class FitTests(SimpleTestCase):
    def test_fitting_beats_the_defaults_on_data_from_other_parameters(self):
        truth = Params(p_init=0.45, p_learn=0.25, p_guess=0.25, p_slip=0.05)
        rng = random.Random(7)
        sequences = []
        for _ in range(120):
            known = rng.random() < truth.p_init
            sequence = []
            for _ in range(6):
                correct = (rng.random() > truth.p_slip) if known else (rng.random() < truth.p_guess)
                sequence.append((1.0 if correct else 0.0, 1.0))
                known = known or rng.random() < truth.p_learn
            sequences.append(sequence)
        fitted, ll = fit_params(sequences)
        self.assertGreater(ll, sequence_log_likelihood(sequences, DEFAULT))
        self.assertGreaterEqual(fitted.p_init, 0.3)
        self.assertLess(fitted.p_guess + fitted.p_slip, 0.5)


class DiagnosisTests(SimpleTestCase):
    graph = {"calvin": [("light", 0.9)], "light": [("chlorophyll", 0.8)], "glucose": [("calvin", 0.6)]}

    def test_a_weak_prerequisite_is_blamed_for_its_dependents(self):
        mastery = {"calvin": 0.3, "light": 0.25, "chlorophyll": 0.9, "glucose": 0.4}
        ranked = rank_root_causes(lambda c: mastery.get(c, 0.2), self.graph, {"calvin": 3, "glucose": 1})
        self.assertEqual(ranked[0].concept, "light")
        self.assertEqual(ranked[0].kind, "prerequisite")
        self.assertEqual(ranked[0].dependents, {"calvin": 3, "glucose": 1})
        self.assertNotIn("chlorophyll", [c.concept for c in ranked])  # mastered

    def test_with_strong_prerequisites_the_concept_itself_is_the_cause(self):
        mastery = {"calvin": 0.3, "light": 0.9, "chlorophyll": 0.9}
        ranked = rank_root_causes(lambda c: mastery.get(c, 0.2), self.graph, {"calvin": 2})
        self.assertEqual([c.concept for c in ranked], ["calvin"])
        self.assertEqual(ranked[0].kind, "self")

    def test_next_step_prefers_the_root_cause_then_the_most_useful_concept(self):
        mastery = {"calvin": 0.3, "light": 0.25}
        causes = rank_root_causes(lambda c: mastery.get(c, 0.2), self.graph, {"calvin": 2})
        step = next_best_step(list(mastery), lambda c: mastery.get(c, 0.2), self.graph, root_causes=causes)
        self.assertEqual((step.concept, step.reason), ("light", "root_cause"))
        concepts = ["chlorophyll", "light", "calvin", "glucose"]
        step = next_best_step(concepts, lambda c: 0.2, self.graph)
        self.assertEqual((step.concept, step.reason), ("chlorophyll", "start"))

    def test_nothing_to_do_when_everything_is_mastered(self):
        self.assertIsNone(next_best_step(["a"], lambda c: 0.95, {}))
        step = next_best_step(["a"], lambda c: 0.95, {}, due={"a": 2})
        self.assertEqual(step.reason, "due_cards")
