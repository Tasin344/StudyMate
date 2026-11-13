"""manage.py evaluate_verification - precision/recall/F1 of the self-checking tutor (RQ2)."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.ai_engine import verification_eval as ev
from apps.ai_engine.evaluation import load_corpus, load_questions


class Command(BaseCommand):
    help = (
        "Evaluate the self-checking tutor on the labelled answer set: detection of unsupported "
        "sentences (deterministic judge always, LLM judge when a model is configured) and "
        "faithfulness with and without strict mode."
    )

    def add_arguments(self, parser):
        root = Path(settings.BASE_DIR)
        parser.add_argument("--set", default=str(root / "evaluation" / "verification_set.json"))
        parser.add_argument("--corpus", default=str(root / "evaluation" / "corpus"))
        parser.add_argument("--questions", default=str(root / "evaluation" / "question_set.json"))
        parser.add_argument("--report", default="", help="Write the Markdown report to this file.")
        parser.add_argument("--json", default="", help="Write the raw results to this JSON file.")
        parser.add_argument("--llm", choices=("auto", "on", "off"), default="auto",
                            help="Run the LLM judge: auto = when a model provider is configured.")
        parser.add_argument("--live-answers", type=int, default=0,
                            help="Also ask the tutor N questions and measure strict mode on its real answers.")
        parser.add_argument("--batch-size", type=int, default=12, help="Claims per LLM judge call.")
        parser.add_argument("--llm-cache", default=str(root / "evaluation" / "llm_judge_verdicts.json"),
                            help="Model verdicts are stored here and reused, so a run cut short by a request "
                                 "quota resumes; use --llm-cache '' to judge everything again.")
        parser.add_argument("--pause", type=float, default=4.0, help="Seconds between model calls (rate limits).")

    def handle(self, *args, **options):
        from apps.ai_engine.gemini_client import GeminiClient

        answers = ev.load_verification_set(options["set"])
        material = load_corpus(options["corpus"])
        questions = load_questions(options["questions"])
        known = {q.id for q in questions}
        missing = sorted({a.question_id for a in answers} - known)
        if missing:
            raise CommandError(f"Answers refer to unknown questions: {missing}")
        problems = ev.alignment_problems(answers)
        if problems:
            raise CommandError("The labelled sentences do not match the verifier's split:\n" + "\n".join(problems))

        out = self.stdout.write
        labels = Counter(label for a in answers for label in a.labels)
        out(f"{len(answers)} answers, {sum(labels.values())} sentences: {dict(labels)}")

        lexical = ev.lexical_verdicts(answers, material)
        judges = {"Deterministic (lexical)": ev.detection_metrics(answers, lexical)}
        strict = {"Deterministic (lexical)": ev.strict_faithfulness(answers, lexical)}
        bangla_answers = [a for a in answers if a.language == "bn"]
        bangla = {"Deterministic (lexical)": ev.detection_metrics(bangla_answers, lexical)} if bangla_answers else {}

        from apps.ai_engine.gemini_client import configured_provider

        client = GeminiClient()
        # Configured, not "answering right now": a tripped circuit breaker is waited out.
        has_model = configured_provider() != "local"
        run_llm = options["llm"] == "on" or (options["llm"] == "auto" and has_model)
        result_llm = None
        llm_skipped = "" if run_llm else ("--llm off" if options["llm"] == "off" else "no model provider is configured")
        if run_llm:
            if not has_model:
                raise CommandError("--llm on needs a model provider (OPENROUTER_API_KEY or GEMINI_API_KEY).")
            out("Running the LLM judge ...")
            run = ev.llm_verdicts(answers, material, client, batch_size=options["batch_size"],
                                  pause=options["pause"], lexical=lexical, cache_path=options["llm_cache"] or None)
            if not run.fallback_claims:
                name = "LLM judge"
                judges[name] = ev.detection_metrics(answers, run.verdicts)
                strict[name] = ev.strict_faithfulness(answers, run.verdicts)
                if bangla_answers:
                    bangla[name] = ev.detection_metrics(bangla_answers, run.verdicts)
            else:
                # Some model calls failed (rate limits) and the deterministic
                # judge filled in. Never present that mix as the model's
                # result: compare both judges on the sentences the model
                # actually judged, and show the mix only as "as deployed".
                n = run.llm_claims
                only = f"LLM judge, model-judged sentences only (n={n})"
                same = f"Deterministic (lexical), same sentences (n={n})"
                mixed = "As deployed (LLM, deterministic when a call fails)"
                if n:
                    judges[only] = ev.detection_metrics(answers, run.verdicts, mask=run.judged)
                    judges[same] = ev.detection_metrics(answers, lexical, mask=run.judged)
                judges[mixed] = ev.detection_metrics(answers, run.verdicts)
                strict[mixed] = ev.strict_faithfulness(answers, run.verdicts)
                if bangla_answers:
                    if n:
                        bangla[only] = ev.detection_metrics(bangla_answers, run.verdicts, mask=run.judged)
                        bangla[same] = ev.detection_metrics(bangla_answers, lexical, mask=run.judged)
                    bangla[mixed] = ev.detection_metrics(bangla_answers, run.verdicts)
            result_llm = {
                "calls": run.calls, "failed_calls": run.failed_calls, "llm_claims": run.llm_claims,
                "fallback_claims": run.fallback_claims, "cached_claims": run.cached_claims,
                "seconds": run.seconds, "models": sorted(run.models),
                "cache": (options["llm_cache"] or "").replace(str(settings.BASE_DIR) + "/", ""),
            }

        live = {"note": "use --live-answers N with a model configured"}
        if options["live_answers"] > 0:
            if not has_model:
                live = {"note": "no model provider is configured"}
            else:
                out(f"Asking the tutor {options['live_answers']} questions ...")
                live = ev.live_strict_mode(questions, material, client, count=options["live_answers"],
                                           pause=options["pause"], progress=out)

        command = "manage.py evaluate_verification " + " ".join(sys.argv[2:])
        result = {
            "command": command.strip(),
            "generated": timezone.localtime().strftime("%Y-%m-%d %H:%M %Z"),
            "set": options["set"].replace(str(settings.BASE_DIR) + "/", ""),
            "corpus": options["corpus"].replace(str(settings.BASE_DIR) + "/", ""),
            "documents": len(material.documents),
            "answers": len(answers),
            "sentences": sum(labels.values()),
            "label_counts": {k: labels.get(k, 0) for k in ev.GOLD_WEIGHT},
            "bangla_answers": len(bangla_answers),
            "out_of_scope_answers": sum(1 for a in answers if a.question_id.startswith("out-")),
            "judges": judges, "bangla": bangla, "strict": strict,
            "llm_run": result_llm, "llm_skipped": llm_skipped, "live": live,
        }
        for name, metrics in judges.items():
            out(f"{name}: precision {metrics['precision']:.3f} recall {metrics['recall']:.3f} "
                f"F1 {metrics['f1']:.3f} accuracy {metrics['verdict_accuracy']:.3f}")
        for name, row in strict.items():
            out(f"Strict mode ({name}): faithfulness {row['faithfulness_without']} -> {row['faithfulness_with']}, "
                f"supported kept {row['supported_sentences_kept']}, unbacked removed {row['unbacked_sentences_removed']}")
        if live.get("answered"):
            out(f"Live tutor answers: grounding {live['score_before']} -> {live['score_after']} "
                f"({live['answered']} answered, {live['changed']} changed by strict mode)")
        if options["json"]:
            Path(options["json"]).write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        if options["report"]:
            path = Path(options["report"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(ev.render_markdown(result), encoding="utf-8")
            out(self.style.SUCCESS(f"Report written to {path}"))
