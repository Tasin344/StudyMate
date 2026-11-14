"""Tests for the cross-lingual retrieval evaluation (RQ3)."""

from __future__ import annotations

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase

from apps.ai_engine import crosslingual_eval as ev
from apps.ai_engine.evaluation import load_corpus

ROOT = Path(settings.BASE_DIR) / "evaluation"


class FakeClient:
    use_fallback = False
    active_model = "openrouter/free"
    last_provider = last_model = None

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, **kwargs):
        self.calls += 1
        return "What is retrieval-augmented generation?"


class CrossLingualSetTests(SimpleTestCase):
    def setUp(self):
        self.questions = ev.load_set(ROOT / "crosslingual_set.json", ROOT / "question_set.json")

    def test_the_set_has_forty_plus_questions_in_both_languages(self):
        self.assertGreaterEqual(len(self.questions), 40)
        languages = [q.language for q in self.questions]
        self.assertEqual(languages.count("bn"), languages.count("banglish"))
        self.assertEqual(len({q.id for q in self.questions}), len(self.questions))

    def test_every_question_has_gold_chunks_in_its_source_document(self):
        material = load_corpus(ROOT / "corpus")
        chunks = ev.material_chunks(material)
        for question in self.questions:
            gold = ev.gold_chunks(chunks, question)
            self.assertTrue(gold, question.id)
            titles = {c["document_title"] for c in chunks if c["id"] in gold}
            self.assertEqual(titles, {question.source})

    def test_metrics(self):
        self.assertEqual(ev.first_hit(["a", "b", "c"], {"c"}), 3)
        self.assertIsNone(ev.first_hit(["a"], {"z"}))
        self.assertEqual(ev.summarise([1, 2, None, 5]), {"n": 4, "hit@1": 0.25, "hit@5": 0.75, "mrr": 0.425})
        self.assertEqual(ev.summarise([])["n"], 0)


class TranslationCacheTests(SimpleTestCase):
    def setUp(self):
        self.questions = ev.load_set(ROOT / "crosslingual_set.json", ROOT / "question_set.json")[:3]
        self.path = Path(tempfile.mkdtemp()) / "translations.json"

    def test_new_translations_are_cached_and_capped(self):
        client = FakeClient()
        from django.core.cache import cache

        cache.clear()
        found = ev.llm_translations(self.questions, client, cache_path=self.path, max_calls=2, pause=0)
        self.assertEqual(client.calls, 2)
        self.assertEqual(len(found), 2)
        stored = json.loads(self.path.read_text(encoding="utf-8"))["items"]
        self.assertEqual(stored[self.questions[0].id]["model"], "openrouter/free")
        # A second run resumes: only the missing question costs a call.
        cache.clear()
        again = ev.llm_translations(self.questions, client, cache_path=self.path, max_calls=5, pause=0)
        self.assertEqual(client.calls, 3)
        self.assertEqual(len(again), 3)

    def test_no_model_means_no_call(self):
        client = FakeClient()
        client.use_fallback = True
        self.assertEqual(ev.llm_translations(self.questions, client, cache_path=self.path, max_calls=5, pause=0), {})
        self.assertEqual(client.calls, 0)


class CommandTests(SimpleTestCase):
    def test_a_fallback_run_writes_the_report(self):
        report = Path(tempfile.mkdtemp()) / "crosslingual.md"
        out = StringIO()
        call_command("evaluate_crosslingual", "--llm", "off", "--limit", "4", "--repeats", "2",
                     "--report", str(report), "--translations", "", stdout=out)
        text = report.read_text(encoding="utf-8")
        self.assertIn("# Cross-lingual retrieval (RQ3)", text)
        self.assertIn("| No translation | 4 |", text)
        self.assertIn("| LLM translation | 0 | not run", text)
        self.assertIn("Language detection: 100.0%", out.getvalue())
        self.assertIn("mean over 2 fresh index builds", text)

    def test_runs_are_averaged(self):
        def run(mrr):
            row = {"n": 2, "hit@1": mrr, "hit@5": 1.0, "mrr": mrr}
            empty = {"n": 0, "hit@1": None, "hit@5": None, "mrr": None}
            modes = {mode: (row if mode == "none" else empty) for mode in ev.MODES}
            return {"overall": modes, "by_language": {"bn": modes, "banglish": modes}, "details": []}

        combined = ev.combine_runs([run(0.5), run(0.6)])
        self.assertEqual(combined["overall"]["none"]["mrr"], 0.55)
        self.assertEqual(combined["mrr_spread"], 0.1)
        self.assertEqual(combined["runs"], 2)
