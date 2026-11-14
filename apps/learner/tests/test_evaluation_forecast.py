"""RQ5 evaluation of the forecast: metrics, baselines, the model-answer cache and the command."""

from __future__ import annotations

import itertools
import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.learner import evaluation_forecast as ev
from apps.learner.forecast import PaperData, QuestionData
from apps.learner.papers import PaperQuestionOut, PaperSegmentation


def paper(pid, year, *questions):
    return PaperData(id=pid, year=year, order=pid, questions=[
        QuestionData(id=f"{pid}-{n}", number=str(n), text="q", marks=marks, links=[(c, 1.0)])
        for n, (marks, c) in enumerate(questions, 1)
    ])


class MetricTests(SimpleTestCase):
    def test_ranking_metrics(self):
        gains = {"A": 0.5, "B": 0.3, "C": 0.2}
        perfect = ev.ranking_metrics(["A", "B", "C", "D"], gains, 3)
        self.assertEqual((perfect["precision"], perfect["recall"]), (1.0, 1.0))
        self.assertAlmostEqual(perfect["ndcg"], 1.0)
        worst = ev.ranking_metrics(["D", "E", "A"], gains, 2)
        self.assertEqual((worst["precision"], worst["recall"], worst["ndcg"]), (0.0, 0.0, 0.0))

    def test_uniform_is_the_exact_mean_of_every_ranking(self):
        concepts = ["A", "B", "C", "D", "E"]
        gains = {"A": 0.6, "C": 0.4}
        for k in (1, 2, 3):
            runs = [ev.ranking_metrics(list(p), gains, k) for p in itertools.permutations(concepts)]
            expected = ev.uniform_metrics(concepts, gains, k)
            for metric in ("precision", "recall", "ndcg"):
                self.assertAlmostEqual(expected[metric], sum(r[metric] for r in runs) / len(runs))

    def test_recency_beats_frequency_on_a_drifting_course(self):
        papers = [paper(1, 2020, (10, "old"), (2, "new")), paper(2, 2021, (10, "old"), (5, "new")),
                  paper(3, 2022, (2, "old"), (10, "new")), paper(4, 2023, (1, "old"), (10, "new"))]
        result = ev.evaluate_papers(papers, ["old", "new", "x"], decay=0.5)
        self.assertEqual(result["latest"]["_top"][0], "new")
        self.assertEqual(result["splits"], 2)
        self.assertGreater(result["latest"][ev.FORECAST][3]["ndcg"], result["latest"][ev.NO_RECENCY][3]["ndcg"])

    def test_needs_two_papers(self):
        self.assertIsNone(ev.evaluate_papers([paper(1, 2020, (1, "a"))], ["a"], decay=0.7)["latest"])


class CachedClientTests(SimpleTestCase):
    def test_replays_cached_answers_and_reports_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.json"
            output = PaperSegmentation(questions=[PaperQuestionOut(number="1", text="Define recall.", marks=2)])
            path.write_text(json.dumps({ev.CachedClient.key("p1"): {"model": "m", "output": output.model_dump()}}))
            client = ev.CachedClient(path)
            self.assertEqual(client.generate_structured("p1", pydantic_model=PaperSegmentation), output)
            self.assertEqual(client.active_model, "m")
            with self.assertRaises(ev.PendingModelOutput):
                client.generate_structured("p2", pydantic_model=PaperSegmentation)
            self.assertEqual((client.misses, client.calls), (1, 0))


class EvaluateForecastCommandTests(TestCase):
    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.md"
            call_command("evaluate_forecast", "--report", str(report), stdout=StringIO())
            text = report.read_text()
        self.assertIn("4 of 4 papers split exactly", text)
        self.assertIn("5 of 5 papers split exactly", text)
        self.assertIn("Leave-latest-out: 2024 Final predicted from the 3 older papers", text)
        self.assertIn(ev.UNIFORM, text)
        self.assertIn("## Summary", text)
