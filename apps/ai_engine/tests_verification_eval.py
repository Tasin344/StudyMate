"""Tests for the verification evaluation (RQ2): the labelled set, the metrics and the command."""

from __future__ import annotations

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.ai_engine import verification_eval as ev
from apps.ai_engine.evaluation import load_corpus, load_questions

ROOT = Path(settings.BASE_DIR) / "evaluation"


class LabelledSetTests(SimpleTestCase):
    def test_the_shipped_set_is_large_enough_and_matches_the_verifier(self):
        answers = ev.load_verification_set(ROOT / "verification_set.json")
        self.assertGreaterEqual(len(answers), 40)
        labels = [label for a in answers for label in a.labels]
        for label in ("supported", "partial", "unsupported", "contradicted"):
            self.assertGreaterEqual(labels.count(label), 10, label)
        self.assertEqual(ev.alignment_problems(answers), [])
        questions = {q.id for q in load_questions(ROOT / "question_set.json")}
        titles = load_corpus(ROOT / "corpus").titles
        for answer in answers:
            self.assertIn(answer.question_id, questions)
            self.assertIn(answer.source, titles)

    def test_unknown_labels_are_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"answers": [{"id": "x", "question_id": "in-01", "source": "s",
                                    "sentences": [{"label": "maybe", "text": "A b c."}]}]}, handle)
        with self.assertRaises(ValueError):
            ev.load_verification_set(handle.name)


class MetricTests(SimpleTestCase):
    def setUp(self):
        self.answers = [
            ev.LabelledAnswer("a", "in-01", "s", "en", ["supported", "unsupported", "partial"], ["x", "y", "z"]),
            ev.LabelledAnswer("b", "in-02", "s", "en", ["contradicted", "supported"], ["p", "q"]),
        ]
        self.verdicts = {"a": ["supported", "unsupported", "unsupported"], "b": ["supported", "supported"]}

    def test_detection_counts_flagged_sentences(self):
        metrics = ev.detection_metrics(self.answers, self.verdicts)
        self.assertEqual((metrics["tp"], metrics["fp"], metrics["fn"], metrics["tn"]), (1, 1, 1, 2))
        self.assertEqual((metrics["precision"], metrics["recall"], metrics["f1"]), (0.5, 0.5, 0.5))
        self.assertEqual(metrics["verdict_accuracy"], 0.6)
        self.assertEqual(metrics["flag_rate_by_label"]["partial"], 1.0)

    def test_strict_faithfulness_uses_the_gold_labels_of_the_kept_sentences(self):
        row = ev.strict_faithfulness(self.answers, self.verdicts)
        # a: (1 + 0 + 0.5) / 3 -> keeps only the supported sentence = 1.0; b: 0.5 -> 0.5
        self.assertEqual(row["faithfulness_without"], 0.5)
        self.assertEqual(row["faithfulness_with"], 0.75)
        self.assertEqual(row["supported_sentences_kept"], 1.0)
        self.assertEqual(row["unbacked_sentences_removed"], 0.5)
        self.assertEqual(row["answers_emptied"], 0)


@override_settings(OPENROUTER_API_KEY="", GEMINI_API_KEY="", AI_FALLBACK_ENABLED=True)
class CommandTests(SimpleTestCase):
    def test_the_command_reports_the_deterministic_judge_without_a_model(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.md"
            output = StringIO()
            call_command("evaluate_verification", "--report", str(report), stdout=output)
            text = report.read_text(encoding="utf-8")
        self.assertIn("Deterministic (lexical): precision", output.getvalue())
        self.assertIn("| Deterministic (lexical) |", text)
        self.assertIn("LLM judge: not run (no model provider is configured)", text)
        self.assertIn("Faithfulness with and without strict mode", text)


class MaskedMetricsTests(SimpleTestCase):
    def test_a_mask_limits_the_metrics_to_the_selected_sentences(self):
        answers = [ev.LabelledAnswer("a", "in-01", "s", "en", ["supported", "unsupported"], ["x", "y"])]
        verdicts = {"a": ["unsupported", "unsupported"]}
        metrics = ev.detection_metrics(answers, verdicts, mask={"a": [False, True]})
        self.assertEqual((metrics["sentences"], metrics["tp"], metrics["fp"]), (1, 1, 0))


class LlmRunTests(SimpleTestCase):
    """Which sentences the model judged is tracked, and its verdicts are cached
    so a run cut short by a request quota resumes instead of starting over."""

    def setUp(self):
        self.answers = [a for a in ev.load_verification_set(ROOT / "verification_set.json")][:3]
        self.material = load_corpus(ROOT / "corpus")
        self.client = mock.Mock(active_model="vendor/judge:free")
        self.client.embed_texts.side_effect = Exception("no embeddings in tests")
        sleep = mock.patch("apps.ai_engine.verification_eval.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def _judge_first_call_only(self):
        calls = {"n": 0}

        def judge(client, batch, pool, ranked):
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("quota used up")
            return {claim.index: {"verdict": "supported"} for claim in batch}

        return judge, calls

    def test_the_mask_marks_model_verdicts_and_the_cache_resumes(self):
        judge, calls = self._judge_first_call_only()
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "verdicts.json"
            with mock.patch("apps.ai_engine.verification.llm_judge", side_effect=judge):
                run = ev.llm_verdicts(self.answers, self.material, self.client, batch_size=2, pause=0,
                                      cache_path=cache_path)
            judged = sum(sum(m) for m in run.judged.values())
            self.assertEqual(judged, run.llm_claims)
            self.assertGreater(run.fallback_claims, 0)
            self.assertEqual(sum(len(m) for m in run.judged.values()), run.llm_claims + run.fallback_claims)
            stored = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertEqual(len(stored), run.llm_claims)
            self.assertEqual({entry["model"] for entry in stored.values()}, {"vendor/judge:free"})

            # Second run: cached verdicts are reused without a call; the rest is judged now.
            with mock.patch("apps.ai_engine.verification.llm_judge",
                            side_effect=lambda c, batch, p, r: {x.index: {"verdict": "partial"} for x in batch}) as again:
                second = ev.llm_verdicts(self.answers, self.material, self.client, batch_size=2, pause=0,
                                         cache_path=cache_path)
            self.assertEqual(second.fallback_claims, 0)
            self.assertEqual(second.cached_claims, run.llm_claims)
            judged_now = sum(len(call.args[1]) for call in again.call_args_list)
            self.assertEqual(judged_now, run.fallback_claims)


@override_settings(OPENROUTER_API_KEY="test-key", GEMINI_API_KEY="", AI_PROVIDER="auto", AI_FALLBACK_ENABLED=True)
class PartialLlmRunReportTests(SimpleTestCase):
    def test_a_partial_model_run_is_never_reported_as_the_llm_judge(self):
        def fake_run(answers, material, client, **kwargs):
            lexical = ev.lexical_verdicts(answers, material)
            run = ev.LlmRun(verdicts={a.id: list(lexical[a.id]) for a in answers})
            first = True
            for a in answers:
                run.judged[a.id] = [first] * len(a.labels)
                first = False
            run.llm_claims = len(answers[0].labels)
            run.fallback_claims = sum(len(a.labels) for a in answers[1:])
            run.calls, run.failed_calls = 2, 1
            return run

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch("apps.ai_engine.verification_eval.llm_verdicts", side_effect=fake_run):
            report = Path(directory) / "report.md"
            call_command("evaluate_verification", "--report", str(report), "--llm", "on", stdout=StringIO())
            text = report.read_text(encoding="utf-8")
        self.assertNotIn("| LLM judge |", text)
        self.assertIn("LLM judge, model-judged sentences only", text)
        self.assertIn("Deterministic (lexical), same sentences", text)
        self.assertIn("As deployed (LLM, deterministic when a call fails)", text)

