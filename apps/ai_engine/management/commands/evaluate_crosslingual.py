"""manage.py evaluate_crosslingual - Bangla/Banglish questions over English material (RQ3)."""

from __future__ import annotations

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.ai_engine import crosslingual_eval as ev
from apps.ai_engine.evaluation import load_corpus

SCRATCH_DIR_NAME = ".crosslingual_eval_store"


class Command(BaseCommand):
    help = (
        "Measure cross-lingual retrieval (hit@1, hit@5, MRR) for Bangla and Banglish questions over the "
        "English evaluation corpus: no translation vs fallback translation vs LLM translation vs "
        "translation + fusion; optionally answer-language correctness on a few live tutor answers."
    )

    def add_arguments(self, parser):
        root = Path(settings.BASE_DIR)
        parser.add_argument("--set", default=str(root / "evaluation" / "crosslingual_set.json"))
        parser.add_argument("--questions", default=str(root / "evaluation" / "question_set.json"))
        parser.add_argument("--corpus", default=str(root / "evaluation" / "corpus"))
        parser.add_argument("--report", default="", help="Write the Markdown report to this file.")
        parser.add_argument("--json", default="", help="Write the raw results to this JSON file.")
        parser.add_argument("--translations", default=str(root / "evaluation" / "crosslingual_translations.json"),
                            help="Model translations are cached here and reused (resumable after a quota stop).")
        parser.add_argument("--answers", default=str(root / "evaluation" / "crosslingual_answers.json"),
                            help="Live tutor answers are cached here and reused.")
        parser.add_argument("--llm", choices=("auto", "off"), default="auto",
                            help="auto: ask the model for missing translations when one is available.")
        parser.add_argument("--max-calls", type=int, default=60,
                            help="Most new model translations in this run (the free tier allows 50 requests a day).")
        parser.add_argument("--live-answers", type=int, default=0,
                            help="Also ask the tutor N questions and check the answers are in Bangla.")
        parser.add_argument("--pause", type=float, default=4.0, help="Seconds between model calls (rate limits).")
        parser.add_argument("--limit", type=int, default=0, help="Only the first N questions (smoke runs).")
        parser.add_argument("--repeats", type=int, default=3,
                            help="Fresh index builds to average over (tied candidates are ordered per build).")

    def handle(self, *args, **options):
        from apps.ai_engine.gemini_client import GeminiClient
        from apps.ai_engine.rag import RAGService
        from apps.ai_engine.vector_store import VectorStore

        out = self.stdout.write
        try:
            questions = ev.load_set(options["set"], options["questions"])
        except (OSError, ValueError, KeyError) as exc:
            raise CommandError(f"Could not read the question set: {exc}") from exc
        if options["limit"]:
            questions = questions[: options["limit"]]
        material = load_corpus(options["corpus"])
        if not material.documents:
            raise CommandError("There is no material to evaluate.")
        missing = sorted({q.source for q in questions} - set(material.titles))
        if missing:
            raise CommandError(f"The corpus has no document called: {missing}")

        client = GeminiClient()
        counts = Counter(q.language for q in questions)
        out(f"{len(questions)} questions ({counts['bn']} Bangla, {counts['banglish']} Banglish), "
            f"{len(material.documents)} documents")

        llm: dict[str, str] = {}
        if options["llm"] == "auto":
            llm = ev.llm_translations(questions, client, cache_path=options["translations"],
                                      max_calls=max(0, options["max_calls"]), pause=options["pause"], out=out)
        out(f"Model translations available: {len(llm)} of {len(questions)}")

        scratch = Path(settings.BASE_DIR) / SCRATCH_DIR_NAME
        runs, live = [], None
        for repeat in range(max(1, options["repeats"])):
            shutil.rmtree(scratch, ignore_errors=True)
            store = VectorStore(path=str(scratch), collection_name="crosslingual")
            try:
                chunks, bm25 = ev.build_indexes(material, client=client, store=store)
                rag = RAGService(client=client, store=store, bm25=bm25)
                runs.append(ev.run_retrieval(questions, rag=rag, chunks=chunks, bm25=bm25, llm=llm))
                if options["live_answers"] and repeat == 0:
                    live = ev.live_answers(questions, rag=rag, client=client, count=options["live_answers"],
                                           cache_path=options["answers"], pause=options["pause"], out=out)
            finally:
                VectorStore.reset()
                shutil.rmtree(scratch, ignore_errors=True)
        retrieval = ev.combine_runs(runs)

        command = "python manage.py evaluate_crosslingual " + " ".join(
            arg for arg in sys.argv[2:] if not arg.startswith("--settings")
        )
        result = {
            "generated_at": timezone.localtime().strftime("%Y-%m-%d %H:%M %Z"),
            "command": command.strip(),
            "set": _relative(options["set"]),
            "corpus": _relative(options["corpus"]),
            "translations_cache": _relative(options["translations"]),
            "documents": len(material.documents),
            "chunks": len(chunks),
            "counts": {"bn": counts["bn"], "banglish": counts["banglish"]},
            "provider": {
                "embeddings": "local hashed bag of words" if client.embeddings_use_fallback else "Gemini embeddings",
                "text": "model translations from the cache" if llm else "no model translation available",
            },
            "retrieval": retrieval,
            "live": live,
        }
        self._summarise(result)
        if options["json"]:
            Path(options["json"]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if options["report"]:
            Path(options["report"]).parent.mkdir(parents=True, exist_ok=True)
            Path(options["report"]).write_text(ev.render_markdown(result), encoding="utf-8")
            out(f"Report written to {options['report']}")

    def _summarise(self, result: dict) -> None:
        out = self.stdout.write
        out(f"Language detection: {result['retrieval']['detection_accuracy']:.1%}")
        for mode in ev.MODES:
            row = result["retrieval"]["overall"].get(mode) or {}
            if row.get("n"):
                out(f"  {ev.MODE_LABELS[mode]:<34} hit@1 {row['hit@1']:.3f}  hit@5 {row['hit@5']:.3f}  MRR {row['mrr']:.3f}")
            else:
                out(f"  {ev.MODE_LABELS[mode]:<34} not run (no model translations)")
        live = result.get("live")
        if live:
            out(f"Live answers in Bangla: {live['in_bangla']}/{live['asked']}")


def _relative(path: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(settings.BASE_DIR).resolve()))
    except ValueError:
        return str(path)
