"""manage.py evaluate_teachback - how well teach-back checks a student's explanation (RQ4)."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.learner import evaluation_teachback as ev


class Command(BaseCommand):
    help = (
        "Evaluate teach-back on the labelled explanation set: misconception detection, missed key "
        "points and agreement of the score with a human grade (deterministic judge always; the "
        "language-model judge from its cache, or live with --llm on)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--set", default=str(ev.SET_PATH))
        parser.add_argument("--corpus", default=str(ev.CORPUS_DIR))
        parser.add_argument("--report", default="", help="Write the Markdown report to this file.")
        parser.add_argument("--json", default="", help="Write the raw results to this JSON file.")
        parser.add_argument(
            "--llm", choices=("auto", "on", "off"), default="auto",
            help="Model judge: on = ask the model for explanations not cached yet; auto = replay the "
                 "cache only (no model calls); off = deterministic judge only.",
        )
        parser.add_argument(
            "--llm-cache", default=str(ev.CACHE_PATH),
            help="Model outputs are stored here and reused, so an interrupted run resumes.",
        )
        parser.add_argument("--pause", type=float, default=4.0, help="Seconds between model calls (rate limits).")

    def handle(self, *args, **options):
        client = None
        if options["llm"] != "off":
            allow_calls = options["llm"] == "on"
            if allow_calls:
                from apps.ai_engine.gemini_client import configured_provider

                if configured_provider() == "local":
                    raise CommandError("--llm on needs a model provider (GEMINI_API_KEY).")
            client = ev.CachedJudgeClient(options["llm_cache"], allow_calls=allow_calls, pause=options["pause"])
        try:
            result = ev.evaluate(set_path=options["set"], corpus=options["corpus"], client=client)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        out = self.stdout.write
        out(f"{result['explanations']} explanations ({result['bangla']} in Bangla), "
            f"{result['sentences']} sentences: {result['labels']}")
        for name, metrics in result["judges"].items():
            mis = metrics["misconceptions"]
            agreement = metrics.get("score", {})
            out(f"{name}: wrong-sentence precision {ev._f(mis['precision'])}, recall {ev._f(mis['recall'])}, "
                f"F1 {ev._f(mis['f1'])}; missed-point recall {ev._f(metrics['missed_points'].get('recall'))}; "
                f"Spearman vs grade {ev._f(agreement.get('spearman'))}")
        llm = result["llm"]
        out(f"Model judge: {llm['status']} ({llm['cached']} cached, {llm['pending']} pending"
            + (f", {llm.get('calls', 0)} calls this run" if client is not None else "") + ")")

        if options["json"]:
            Path(options["json"]).write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str) + "\n",
                                             encoding="utf-8")
        if options["report"]:
            generated = timezone.now().strftime("%Y-%m-%d %H:%M UTC")
            Path(options["report"]).write_text(ev.render_markdown(result, generated=generated) + "\n", encoding="utf-8")
            out(f"Wrote {options['report']}")
