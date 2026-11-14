"""The statistics behind analyse_study, checked against textbook values."""

from __future__ import annotations

import math

from django.test import SimpleTestCase

from apps.research import analysis


class DistributionTests(SimpleTestCase):
    def test_t_distribution_critical_values(self):
        # Two-sided 5% critical values of Student's t.
        for t, df in ((12.7062047362, 1), (2.7764451052, 4), (2.2281388520, 10), (2.0422724563, 30)):
            self.assertAlmostEqual(analysis.t_two_sided_p(t, df), 0.05, places=7)
        self.assertAlmostEqual(analysis.t_two_sided_p(1.959963985, 1e9), 0.05, places=6)
        self.assertAlmostEqual(analysis.t_two_sided_p(0.0, 7), 1.0)
        self.assertAlmostEqual(analysis.t_two_sided_p(3.4994818, 7), 0.01, places=6)

    def test_incomplete_beta_edges(self):
        self.assertEqual(analysis.betainc(2, 3, 0), 0.0)
        self.assertEqual(analysis.betainc(2, 3, 1), 1.0)
        # I_x(1, 1) = x, I_x(2, 1) = x^2
        self.assertAlmostEqual(analysis.betainc(1, 1, 0.3), 0.3)
        self.assertAlmostEqual(analysis.betainc(2, 1, 0.3), 0.09)


class TestTests(SimpleTestCase):
    a = [1.0, 2.0, 3.0, 4.0, 5.0]
    b = [3.0, 4.0, 5.0, 6.0, 7.0]

    def test_welch(self):
        result = analysis.welch(self.a, self.b)
        self.assertAlmostEqual(result["t"], -2.0)
        self.assertAlmostEqual(result["df"], 8.0)
        self.assertAlmostEqual(result["p"], 0.0805, places=4)
        unequal = analysis.welch([1.0, 2.0, 3.0], [1.0, 5.0, 9.0, 13.0])
        # Welch-Satterthwaite with s1^2/n1 = 1/3 and s2^2/n2 = (80/3)/4 = 20/3.
        self.assertAlmostEqual(unequal["df"], (21 / 3) ** 2 / ((1 / 3) ** 2 / 2 + (20 / 3) ** 2 / 3))
        self.assertIsNone(analysis.welch([1.0], self.b))
        self.assertIsNone(analysis.welch([2.0, 2.0], [2.0, 2.0]))

    def test_mann_whitney_exact(self):
        result = analysis.mann_whitney([1.0, 2.0, 3.0], [4.0, 5.0, 6.0])
        self.assertEqual((result["u"], result["method"]), (0.0, "exact"))
        self.assertAlmostEqual(result["p"], 0.1)  # 2 / C(6, 3)
        result = analysis.mann_whitney([1.0, 4.0, 5.0], [2.0, 3.0, 6.0])
        self.assertEqual(result["u"], 4.0)
        self.assertAlmostEqual(result["p"], 1.0)
        # The exact distribution sums to C(m + n, m).
        self.assertEqual(sum(analysis._u_counts(4, 6)), math.comb(10, 4))

    def test_mann_whitney_normal_with_ties(self):
        a = [1.0, 2.0, 2.0, 3.0, 4.0, 5.0]
        b = [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 7.0]
        result = analysis.mann_whitney(a, b)
        self.assertEqual(result["method"], "normal")
        # Ranks: a = 1, 3, 3, 5.5, 7.5, 9.5 -> R = 29.5, U = 29.5 - 21 = 8.5
        self.assertAlmostEqual(result["u"], 8.5)
        self.assertGreater(result["p"], 0.05)
        self.assertLess(result["p"], 0.2)

    def test_effect_sizes(self):
        self.assertAlmostEqual(analysis.cohen_d(self.a, self.b), -2 / math.sqrt(2.5))
        self.assertAlmostEqual(analysis.hedges_g(self.a, self.b), -2 / math.sqrt(2.5) * (1 - 3 / 31))
        self.assertIsNone(analysis.cohen_d([1.0], self.b))

    def test_bootstrap_interval_is_seeded_and_brackets_the_estimate(self):
        a = [10.0, 12.0, 9.0, 15.0, 11.0, 14.0, 13.0, 8.0]
        b = [5.0, 7.0, 6.0, 9.0, 4.0, 8.0, 10.0, 6.0]
        first = analysis.bootstrap_ci(a, b, analysis.cohen_d, resamples=500, seed=3)
        self.assertEqual(first, analysis.bootstrap_ci(a, b, analysis.cohen_d, resamples=500, seed=3))
        self.assertLess(first[0], analysis.cohen_d(a, b))
        self.assertGreater(first[1], analysis.cohen_d(a, b))
        self.assertGreater(first[0], 0)

    def test_hake(self):
        self.assertAlmostEqual(analysis.hake(40, 70), 0.5)
        self.assertAlmostEqual(analysis.hake(50, 25), -0.5)
        self.assertIsNone(analysis.hake(100, 100))


class SummaryTests(SimpleTestCase):
    def row(self, arm, pre, post, withdrawn=False, stratum="mid", **events):
        return {"arm": arm, "stratum": stratum, "pre": pre, "post": post, "withdrawn": withdrawn, "events": events}

    def test_summary(self):
        rows = [
            self.row("repair", 40, 80, repair_started=3), self.row("repair", 50, 80, repair_started=1),
            self.row("repair", 30, None), self.row("repair", None, None, withdrawn=True),
            self.row("control", 40, 50, review=4), self.row("control", 60, 70), self.row("control", 50, 70),
            self.row(None, None, None),
        ]
        summary = analysis.summarise(rows, resamples=300, seed=1)
        repair, control = summary["arms"]["repair"], summary["arms"]["control"]
        self.assertEqual((repair["randomised"], repair["completed"], repair["withdrawn"], repair["missing_post"]),
                         (4, 2, 1, 1))
        self.assertAlmostEqual(repair["attrition"], 0.5)
        self.assertAlmostEqual(repair["gain"]["mean"], 35.0)
        self.assertAlmostEqual(control["gain"]["mean"], (10 + 10 + 20) / 3)
        self.assertAlmostEqual(repair["class_normalised_gain"], (80 - 45) / 55)
        self.assertAlmostEqual(repair["exposure"]["repair_started"], 4 / 3)
        self.assertEqual(summary["awaiting_pretest"], 1)
        self.assertEqual(summary["strata"]["mid"], {"repair": 4, "control": 3})
        comparison = summary["comparison"]
        self.assertAlmostEqual(comparison["gain_difference"], 35 - 40 / 3)
        self.assertGreater(comparison["cohen_d"], 0)
        self.assertEqual(len(comparison["cohen_d_ci"]), 2)

    def test_students_of_a_live_study_are_in_progress_not_lost(self):
        rows = [self.row("repair", 40, None), self.row("repair", 40, 60), self.row("repair", 30, None)]
        rows[0]["status"] = "active"
        rows[2]["status"] = "closed"
        repair = analysis.summarise(rows, resamples=200)["arms"]["repair"]
        self.assertEqual((repair["in_progress"], repair["missing_post"], repair["completed"]), (1, 1, 1))
        self.assertAlmostEqual(repair["attrition"], 1 / 3)

    def test_too_few_for_a_comparison(self):
        summary = analysis.summarise([self.row("repair", 40, 60), self.row("control", 40, 50)], resamples=200)
        self.assertIsNone(summary["comparison"])
