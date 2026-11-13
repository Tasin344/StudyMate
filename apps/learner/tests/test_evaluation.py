"""The RQ1 evaluation: metrics, simulator determinism and the report command."""

from __future__ import annotations

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.learner import bkt
from apps.learner import evaluation as ev

from .test_services import WRONG, LearnerFixture


class MetricTests(SimpleTestCase):
    def test_auc_accuracy_and_log_loss(self):
        self.assertEqual(ev.auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]), 0.75)
        self.assertEqual(ev.auc([0, 1], [0.5, 0.5]), 0.5)
        self.assertEqual(ev.accuracy([1, 0], [0.9, 0.2]), 1.0)
        self.assertAlmostEqual(ev.log_loss([1], [0.5]), 0.6931, places=3)


class SimulatorTests(SimpleTestCase):
    config = ev.SimConfig(students=40, courses=4, sessions=4, seed=11)

    def test_the_simulator_is_deterministic(self):
        a, b = ev.simulate(self.config), ev.simulate(self.config)
        self.assertEqual([s.root for s in a], [s.root for s in b])
        self.assertEqual([[x.score for x in batch] for batch in a[3].log_true.batches],
                         [[x.score for x in batch] for batch in b[3].log_true.batches])

    def test_tracing_beats_the_global_rate_and_the_map_helps_diagnosis(self):
        students = ev.simulate(ev.SimConfig(students=120, courses=6, seed=5))
        results = ev.evaluate_logs([s.log_true for s in students], bkt.Params(), bkt.Params())
        self.assertGreater(results["all"]["bkt_prop"]["auc"], results["all"]["global_avg"]["auc"] + 0.1)
        diagnosis = ev.root_cause_accuracy(students, sessions=6, noisy=False, params=bkt.Params())
        self.assertGreater(diagnosis["ours"]["top1"], diagnosis["most_missed"]["top1"])


class CommandTests(LearnerFixture):
    def test_the_command_writes_the_report_with_the_database_log(self):
        self.submit([WRONG, WRONG, 0, 0, 0])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "learner-model.md"
            out = StringIO()
            call_command("evaluate_learner_model", "--report", str(path), "--students", "40", "--courses", "4",
                         stdout=out)
            text = path.read_text()
        self.assertIn("Wrote", out.getvalue())
        self.assertIn("# RQ1", text)
        self.assertIn("--students 40 --courses 4", text)
        self.assertIn("BKT + prerequisite propagation (app)", text)
        self.assertIn("the database's answer log", text)
        self.assertRegex(text, r"\d+ answers from 1 \(student, course\) logs")


class EmptyDatabaseTests(TestCase):
    def test_no_db_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.md"
            call_command("evaluate_learner_model", "--report", str(path), "--students", "20", "--courses", "2",
                         "--no-db", stdout=StringIO())
            self.assertIn("Not run", path.read_text())
