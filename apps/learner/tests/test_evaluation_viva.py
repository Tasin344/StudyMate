"""Viva rubric evaluation (manage.py evaluate_viva): labelled sets, metrics, cached model rows."""

from __future__ import annotations

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.learner import evaluation_viva as ev
from apps.learner import viva


class MetricTests(SimpleTestCase):
    def test_weighted_kappa(self):
        self.assertEqual(ev.weighted_kappa([0, 2, 5, 3], [0, 2, 5, 3]), 1.0)
        self.assertLess(ev.weighted_kappa([0, 1, 4, 5], [5, 4, 1, 0]), 0)
        # Near misses cost less than far misses (quadratic weights).
        near = ev.weighted_kappa([0, 1, 2, 3, 4, 5], [1, 1, 2, 3, 4, 4])
        far = ev.weighted_kappa([0, 1, 2, 3, 4, 5], [5, 1, 2, 3, 4, 0])
        self.assertGreater(near, far)
        self.assertEqual(ev.weighted_kappa([3, 3], [3, 3]), 1.0)
        self.assertIsNone(ev.weighted_kappa([], []))

    def test_the_labelled_sets_are_consistent(self):
        concepts, items = ev.load_items()
        viva_pairs = [item for item in items if item.source == "viva"]
        self.assertGreaterEqual(len(viva_pairs), 15)
        self.assertEqual({item.kind for item in viva_pairs}, set(ev.KINDS))
        self.assertGreaterEqual(len([item for item in items if item.source == "teachback"]), 40)
        self.assertTrue(all(set(item.rubric) == set(viva.RUBRIC) for item in items))

    def test_an_inconsistent_set_is_rejected(self):
        concepts, _items = ev.load_items()
        bad = {"pairs": [
            {"id": "x1", "concept": "nope", "kind": "explain", "question": "Q?", "answer": "A.",
             "rubric": {"accuracy": 1, "completeness": 1, "terminology": 1, "clarity": 1}},
            {"id": "x2", "concept": "rag", "kind": "probe", "question": "Q?", "answer": "A.",
             "rubric": {"accuracy": 9, "completeness": 1, "terminology": 1, "clarity": 1}},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "set.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                ev.load_viva_set(concepts, path)
        message = str(caught.exception)
        self.assertIn("unknown concept", message)
        self.assertIn("focus", message)
        self.assertIn("rubric", message)


class EvaluationTests(TestCase):
    def test_deterministic_rubric_agrees_with_humans_and_model_rows_stay_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = ev.CachedVivaClient(Path(tmp) / "cache.json")
            result = ev.evaluate(client=client)
        self.assertEqual(result["llm"]["status"], "PENDING")
        self.assertEqual(client.calls, 0)
        self.assertNotIn(ev.LLM, result["judges"])
        metrics = result["judges"][ev.DETERMINISTIC]
        every = metrics["all"]
        self.assertGreater(every["answers"], 50)
        self.assertGreater(metrics["unjudged"], 0)  # Bangla explanations of English material, offline
        for key in viva.RUBRIC:
            self.assertGreater(every[key]["kappa"], 0.3, key)
        self.assertGreater(every["score"]["spearman"], 0.5)
        self.assertGreater(every["band"]["accuracy"], 0.5)

    def test_cached_model_outputs_are_replayed_without_calls(self):
        concepts, items = ev.load_items()
        item = next(i for i in items if i.id == "vq-01")
        key = ev.cache_key(item)
        cache = {
            f"{key}|TeachBackOutput": {"item": item.id, "model": "cached-model", "output": {
                "verdicts": [{"claim": 1, "verdict": "supported", "evidence": None, "reason": "ok"}],
                "key_points": [], "comment": "Good."}},
            f"{key}|ExaminerOutput": {"item": item.id, "model": "cached-model", "output": {
                "rubric": {"accuracy": 5, "completeness": 4, "terminology": 5, "clarity": 5},
                "reaction": "Good.", "follow_up": "", "hint": ""}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.json"
            path.write_text(json.dumps(cache), encoding="utf-8")
            client = ev.CachedVivaClient(path)
            self.assertTrue(client.ready(key))
            from apps.ai_engine.evaluation import load_corpus

            run = ev.judge([item], concepts, load_corpus(ev.tb.CORPUS_DIR), client=client)
        self.assertEqual(run.pending, [])
        self.assertEqual(run.results["vq-01"]["rubric"], {"accuracy": 5, "completeness": 4, "terminology": 5,
                                                         "clarity": 5})
        self.assertEqual(run.models, {"cached-model"})
        self.assertEqual(client.calls, 0)

    def test_the_command_writes_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "viva.md"
            out = StringIO()
            call_command("evaluate_viva", "--llm", "auto", "--llm-cache", str(Path(tmp) / "cache.json"),
                         "--report", str(report), stdout=out)
            text = report.read_text(encoding="utf-8")
        self.assertIn("Deterministic rubric", out.getvalue())
        self.assertIn("PENDING", out.getvalue())
        self.assertIn("| Accuracy |", text)
        self.assertIn("### LLM rubric", text)
