"""manage.py evaluate_viva - does the viva examiner grade answers the way a human does?"""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.learner import evaluation_teachback as tb
from apps.learner import evaluation_viva as ev


class Command(BaseCommand):
    help = (
        "Evaluate the viva rubric against human grades (weighted kappa and Spearman per dimension, "
        "band agreement) on the teach-back explanations and the viva question-answer pairs "
        "(deterministic rubric always; the model's rubric from its cache, or live with --llm on)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--teachback-set", default=str(tb.SET_PATH))
        parser.add_argument("--viva-set", default=str(ev.VIVA_SET_PATH))
        parser.add_argument("--corpus", default=str(tb.CORPUS_DIR))
        parser.add_argument("--report", default="", help="Write the Markdown report to this file.")
        parser.add_argument("--json", default="", help="Write the raw results to this JSON file.")
        parser.add_argument(
            "--llm", choices=("auto", "on", "off"), default="auto",
            help="Model rubric: on = ask the model for answers not cached yet; auto = replay the cache only "
                 "(no model calls); off = deterministic rubric only.",
        )
        parser.add_argument("--llm-cache", default=str(ev.CACHE_PATH),
                            help="Model outputs are stored here and reused, so an interrupted run resumes.")
        parser.add_argument("--pause", type=float, default=4.0, help="Seconds between model calls (rate limits).")

    def handle(self, *args, **options):
        client = None
        if options["llm"] != "off":
            allow_calls = options["llm"] == "on"
            if allow_calls:
                from apps.ai_engine.gemini_client import configured_provider

                if configured_provider() == "local":
                    raise CommandError("--llm on needs a model provider (GEMINI_API_KEY).")
            client = ev.CachedVivaClient(options["llm_cache"], allow_calls=allow_calls, pause=options["pause"])
        try:
            result = ev.evaluate(teachback_path=options["teachback_set"], viva_path=options["viva_set"],
                                 corpus=options["corpus"], client=client)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        out = self.stdout.write
        out(f"{result['items']} answers ({result['teachback_answers']} teach-back, {result['viva_pairs']} viva pairs, "
            f"{result['bangla']} in Bangla)")
        for name, metrics in result["judges"].items():
            every = metrics["all"]
            kappas = ", ".join(f"{key} {ev._f(every[key]['kappa'])}" for key in ev.RUBRIC)
            out(f"{name}: {every['answers']} judged; weighted kappa {kappas}; score Spearman "
                f"{ev._f(every['score']['spearman'])}; band agreement {ev._f(every['band']['accuracy'])}")
        llm = result["llm"]
        out(f"Model rubric: {llm['status']} ({llm['cached']} cached, {llm['pending']} pending"
            + (f", {llm.get('calls', 0)} calls this run" if client is not None else "") + ")")

        if options["json"]:
            Path(options["json"]).write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str) + "\n",
                                             encoding="utf-8")
        if options["report"]:
            generated = timezone.now().strftime("%Y-%m-%d %H:%M UTC")
            Path(options["report"]).write_text(ev.render_markdown(result, generated=generated) + "\n", encoding="utf-8")
            out(f"Wrote {options['report']}")
