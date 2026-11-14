"""analyse_study: the simulated end-to-end run and the report."""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.research import results, simulation
from apps.research.models import Enrollment, Study

from .factories import answer_all, enrolled, make_study


@override_settings(RESEARCH_BOOTSTRAP=300)
class AnalyseStudyTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name) / "user-study.md"

    def tearDown(self):
        self.tmp.cleanup()

    def test_simulation_runs_the_pipeline_and_rolls_back(self):
        out = io.StringIO()
        call_command("analyse_study", simulate=24, seed=3, effect=1.5, output=self.output, stdout=out)
        text = self.output.read_text()
        self.assertIn("(SIMULATED)", text.splitlines()[0])
        self.assertIn("SIMULATED RESULTS - not evidence about real students", text)
        self.assertIn("| Repair (root-cause card + repair sessions) |", text)
        self.assertIn("Hedges' g [95% CI]", text)
        self.assertIn("Wrote", out.getvalue())
        self.assertEqual(Study.objects.count(), 0)
        self.assertFalse(get_user_model().objects.filter(username__startswith="sim-").exists())

    def test_simulation_recovers_a_known_effect(self):
        study = simulation.simulate(simulation.Settings(participants=40, seed=11, effect=3.0,
                                                        withdraw_rate=0.1, dropout_rate=0.1))
        summary = results.summary(study)
        arms = summary["arms"]
        self.assertEqual(arms["repair"]["randomised"] + arms["control"]["randomised"], 40)
        # Permuted blocks of 4: at most 2 surplus students of one arm in each of the 3 strata.
        self.assertLessEqual(abs(arms["repair"]["randomised"] - arms["control"]["randomised"]), 6)
        for counts in summary["strata"].values():
            self.assertLessEqual(abs(counts["repair"] - counts["control"]), 2)
        self.assertGreater(arms["repair"]["exposure"]["repair_started"], 0)
        self.assertEqual(arms["control"]["exposure"]["repair_started"], 0)
        comparison = summary["comparison"]
        self.assertGreater(comparison["gain_difference"], 0)
        self.assertGreater(comparison["hedges_g"], 0.3)
        self.assertLess(comparison["hedges_g_ci"][0], comparison["hedges_g"])
        withdrawn = Enrollment.objects.filter(study=study, withdrawn_at__isnull=False)
        self.assertTrue(all(e.assessments.count() == 0 for e in withdrawn))

    def test_real_study_report(self):
        study = make_study(title="Real pilot")
        people = [enrolled(study, f"s{i}", pre_correct=False) for i in range(4)]
        Study.objects.filter(pk=study.pk).update(post_test_open=True)
        from apps.research import services
        for e in people:
            e.refresh_from_db()
            post = services.post_test(e)
            services.submit(post, answer_all(post, correct=e.pk % 2 == 0))
        call_command("analyse_study", study=study.pk, output=self.output, stdout=io.StringIO())
        text = self.output.read_text()
        self.assertNotIn("SIMULATED", text)
        self.assertIn("Real pilot", text)
        self.assertIn("This is a small pilot", text)

    def test_arguments(self):
        with self.assertRaises(CommandError):
            call_command("analyse_study", output=self.output)
        with self.assertRaises(CommandError):
            call_command("analyse_study", study=999, output=self.output)
