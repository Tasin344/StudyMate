"""The teach-back evaluation (RQ4): metrics, the labelled set and the command."""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.learner import evaluation_teachback as ev


class MetricTests(SimpleTestCase):
    def test_spearman_handles_ties_and_constant_input(self):
        self.assertAlmostEqual(ev.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(ev.spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0)
        self.assertAlmostEqual(ev.spearman([1, 2, 2, 3], [1, 2, 2, 3]), 1.0)
        self.assertIsNone(ev.spearman([1, 1, 1], [1, 2, 3]))

    def test_the_labelled_set_is_consistent(self):
        concepts, explanations = ev.load_set()
        self.assertGreaterEqual(len(explanations), 40)
        self.assertGreaterEqual(sum(1 for e in explanations if e.language == "bn"), 6)
        self.assertEqual(ev.alignment_problems(explanations), [])
        for e in explanations:
            self.assertIn(e.concept, concepts)
            known = {point.id for point in concepts[e.concept].key_points}
            self.assertLessEqual(set(e.covers), known, e.id)
            self.assertTrue(0 <= e.grade <= 100, e.id)


class CommandTests(TestCase):
    def test_the_command_reports_the_deterministic_judge_and_keeps_the_model_rows_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, raw = Path(tmp) / "r.md", Path(tmp) / "r.json"
            out = io.StringIO()
            call_command("evaluate_teachback", "--llm", "auto", "--llm-cache", str(Path(tmp) / "none.json"),
                         "--report", str(report), "--json", str(raw), stdout=out)
            self.assertIn("Deterministic judge: wrong-sentence precision", out.getvalue())
            text = report.read_text(encoding="utf-8")
            self.assertIn("# Teach-back evaluation (RQ4)", text)
            self.assertIn("PENDING", text)  # nothing cached, no model calls under auto
            self.assertIn("Threat to validity", text)
            result = json.loads(raw.read_text(encoding="utf-8"))
            self.assertEqual(result["llm"]["status"], "pending")
            self.assertEqual(result["llm"]["calls"], 0)
