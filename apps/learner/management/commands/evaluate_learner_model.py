"""RQ1: evaluate the learner model and write the report.

    manage.py evaluate_learner_model --report docs/evaluation/learner-model.md

Runs the seeded student simulator (next-answer prediction and root-cause
diagnosis) and replays the database's answer log, then writes the report with
the measured numbers.  ``--no-db`` skips the database part.
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.learner import bkt
from apps.learner import evaluation as ev


def _f(value: float, digits: int = 3) -> str:
    return "n/a" if value is None or (isinstance(value, float) and math.isnan(value)) else f"{value:.{digits}f}"


def _prediction_table(results: dict) -> list[str]:
    lines = ["| Predictor | AUC | Accuracy | Log-loss | N |", "|---|---:|---:|---:|---:|"]
    for name in ev.PREDICTORS:
        r = results[name]
        lines.append(f"| {ev.LABELS[name]} | {_f(r['auc'])} | {_f(r['accuracy'])} | {_f(r['log_loss'])} | {r['n']} |")
    return lines


def _diagnosis_table(rows: list[tuple[str, dict]]) -> list[str]:
    lines = ["| Setting | Students | " + " | ".join(f"{ev.DIAGNOSER_LABELS[d]} top-1 / top-3" for d in ev.DIAGNOSERS) + " |",
             "|---|---:|" + "---:|" * len(ev.DIAGNOSERS)]
    for label, r in rows:
        cells = [f"{r[d]['top1']:.2f} / {r[d]['top3']:.2f}" for d in ev.DIAGNOSERS]
        lines.append(f"| {label} | {r['students']} | " + " | ".join(cells) + " |")
    return lines


class Command(BaseCommand):
    help = "Evaluate the learner model (simulated students + the database's answer log) and write the report."

    def add_arguments(self, parser):
        defaults = ev.SimConfig()
        parser.add_argument("--report", default="docs/evaluation/learner-model.md",
                            help="Markdown file to write (relative to the project).")
        parser.add_argument("--students", type=int, default=defaults.students)
        parser.add_argument("--courses", type=int, default=defaults.courses)
        parser.add_argument("--concepts", type=int, default=defaults.concepts)
        parser.add_argument("--sessions", type=int, default=defaults.sessions)
        parser.add_argument("--questions", type=int, default=defaults.questions)
        parser.add_argument("--seed", type=int, default=defaults.seed)
        parser.add_argument("--no-db", action="store_true", help="Skip replaying the database's answer log.")

    def handle(self, *args, **options):
        started = time.monotonic()
        config = ev.SimConfig(students=options["students"], courses=options["courses"], concepts=options["concepts"],
                              sessions=options["sessions"], questions=options["questions"], seed=options["seed"])
        default = bkt.Params()
        students = ev.simulate(config)
        train = [s for s in students if s.log_true.student % 2 == 0]
        test = [s for s in students if s.log_true.student % 2 == 1]
        fitted = ev.fit_on([s.log_true for s in train])
        self.stdout.write(f"Simulated {len(students)} students; fitted on {len(train)}: {fitted}")

        prediction = {
            "true": ev.evaluate_logs([s.log_true for s in test], default, fitted),
            "noisy": ev.evaluate_logs([s.log_noisy for s in test], default, fitted),
        }
        early = min(2, config.sessions)
        diagnosis = [
            (f"True map, after {early} quizzes", ev.root_cause_accuracy(test, sessions=early, noisy=False, params=default)),
            (f"True map, after {config.sessions} quizzes",
             ev.root_cause_accuracy(test, sessions=config.sessions, noisy=False, params=default)),
            (f"Noisy map, after {early} quizzes", ev.root_cause_accuracy(test, sessions=early, noisy=True, params=default)),
            (f"Noisy map, after {config.sessions} quizzes",
             ev.root_cause_accuracy(test, sessions=config.sessions, noisy=True, params=default)),
        ]

        db = None
        if not options["no_db"]:
            logs = [log for log in ev.database_logs() if log.batches]
            answers = sum(len(b) for log in logs for b in log.batches)
            if answers:
                db_fitted = ev.fit_on(logs)
                db = {"logs": len(logs), "answers": answers, "params": db_fitted,
                      "results": ev.evaluate_logs(logs, default, db_fitted)}

        elapsed = time.monotonic() - started
        report = self._report(config, default, fitted, len(train), len(test), prediction, diagnosis, db, elapsed,
                              options)
        path = Path(options["report"])
        if not path.is_absolute():
            path = Path(settings.BASE_DIR) / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report, encoding="utf-8")
        for name in ("bkt_prop", "bkt", "sm2", "global_avg"):
            r = prediction["true"]["all"][name]
            self.stdout.write(f"{name:12s} AUC {_f(r['auc'])}  acc {_f(r['accuracy'])}  log-loss {_f(r['log_loss'])}")
        self.stdout.write(f"root cause (true map, final): {diagnosis[1][1]['ours']}")
        self.stdout.write(self.style.SUCCESS(f"Wrote {path} in {elapsed:.1f}s"))

    def _report(self, config, default, fitted, n_train, n_test, prediction, diagnosis, db, elapsed, options) -> str:
        command = "manage.py evaluate_learner_model --report docs/evaluation/learner-model.md"
        changed = [f"--{k} {options[k]}" for k in ("students", "courses", "concepts", "sessions", "questions", "seed")
                   if options[k] != getattr(ev.SimConfig(), k)]
        if changed:
            command += " " + " ".join(changed)
        true_all, true_first = prediction["true"]["all"], prediction["true"]["first"]
        lines = [
            "# RQ1: does a prerequisite-aware learner model predict the next answer better than spaced repetition?",
            "",
            f"Generated by `{command}` on {timezone.now():%Y-%m-%d %H:%M %Z} in {elapsed:.1f} s. "
            "Every number below comes from that run; the simulator is seeded, so a rerun gives the same numbers "
            "(the database part changes as the database does).",
            "",
            "## Method",
            "",
            "**Model under test** (`apps/learner/bkt.py`, the code the app runs): Bayesian Knowledge Tracing per "
            "(student, concept) with literature defaults "
            f"(p_init {default.p_init}, learn {default.p_learn}, guess {default.p_guess}, slip {default.p_slip}), "
            "fractional/weighted observations, and prerequisite propagation: after each quiz, every not-directly-"
            f"observed prerequisite (up to {bkt.PROPAGATE_DEPTH} hops) gets one soft observation (fail strength "
            f"{bkt.PROPAGATE_FAIL}, pass strength {bkt.PROPAGATE_PASS} per unit of edge weight, capped at "
            f"{bkt.PROPAGATE_CAP}, discounted by the evidence it already has).",
            "",
            "**Protocol.** Each student's answers are replayed in order, one quiz at a time; every answer of a quiz "
            "is predicted before the quiz is submitted (the app also updates mastery on submission). AUC, accuracy "
            "(threshold 0.5) and log-loss are computed over all predicted answers of the held-out students. "
            "\"First answers\" are answers about a concept the student had never answered before: there only "
            "the prior, the global rate or propagated evidence can help.",
            "",
            "**Predictors.**",
            "",
            *[f"- {ev.LABELS[name]}" for name in ev.PREDICTORS],
            "",
            "SM-2 uses the app's own scheduler (`apps.quizzes.scheduling.sm2`, quality 4 for a right answer, 1 for "
            "a wrong one) and the usual forgetting-curve reading of its interval: recall = 0.9^(days since the last "
            "review / interval); an item not yet answered correctly gets the global running accuracy.",
            "",
            "**Simulated students.** "
            f"{config.courses} courses, each a random prerequisite DAG over {config.concepts} concepts "
            "(1-2 prerequisites among the four previous concepts, edge weights 0.5-1.0). "
            f"{config.students} students (even ids train the fitted variants, odd ids are evaluated: "
            f"{n_train} / {n_test}). Each student has one true weak prerequisite: it and everything that "
            f"(transitively) builds on it are unknown; every other concept is known with probability "
            f"{config.p_known}. A student answers {config.sessions} quizzes of {config.questions} questions "
            f"(concepts drawn uniformly, {config.items_per_concept} items per concept, two days apart); a known "
            f"concept is answered right with probability {1 - config.slip:.2f} (slip {config.slip}), an unknown one "
            f"with {config.guess} (guess); an unknown concept is learnt with probability {config.learn} per "
            "practice, but only once all its prerequisites are known. The **noisy map** is what an imperfect "
            f"extractor might produce: {config.edge_drop:.0%} of the true edges dropped and spurious edges added "
            f"({config.edge_add:.0%} of the true edge count).",
            "",
            f"Fitted parameters (grid search on the training students): p_init {fitted.p_init}, learn "
            f"{fitted.p_learn}, guess {fitted.p_guess}, slip {fitted.p_slip}.",
            "",
            "## Results: next-answer prediction (simulated, held-out students)",
            "",
            "### True map, all answers",
            "",
            *_prediction_table(true_all),
            "",
            "### True map, first answer on each concept",
            "",
            *_prediction_table(true_first),
            "",
            "### Noisy map, all answers",
            "",
            *_prediction_table(prediction["noisy"]["all"]),
            "",
            "## Results: root-cause diagnosis (simulated, held-out students)",
            "",
            "Top-k accuracy: the student's true weak prerequisite is the first / among the first three concepts "
            "returned. Students who had already learnt their weak prerequisite by then are left out (no single "
            "true answer). Baselines see the same answers; \"lowest mastery\" and \"most missed\" pick among the "
            "concepts the student missed.",
            "",
            *_diagnosis_table(diagnosis),
            "",
        ]
        if db:
            lines += [
                "## Results: the database's answer log",
                "",
                f"{db['answers']} answers from {db['logs']} (student, course) logs, replayed from the mastery "
                "event log (`MasteryEvent`, filled by `manage.py backfill_mastery` for history from before the "
                "learner model). The fitted variants are fitted on the same log (in-sample: "
                f"p_init {db['params'].p_init}, learn {db['params'].p_learn}, guess {db['params'].p_guess}, "
                f"slip {db['params'].p_slip}).",
                "",
                *_prediction_table(db["results"]["all"]),
                "",
            ]
        else:
            lines += ["## Results: the database's answer log", "", "Not run (`--no-db`, or the log is empty).", ""]
        b, p, s = true_all["bkt"], true_all["bkt_prop"], true_all["sm2"]
        bf, pf = true_first["bkt"], true_first["bkt_prop"]

        def versus(a: float, c: float) -> str:
            delta = a - c
            return "about the same as" if abs(delta) < 0.005 else ("higher than" if delta > 0 else "lower than")

        def best_baseline(result: dict) -> float:
            return max(result[d]["top1"] for d in ev.DIAGNOSERS if d != "ours")

        early_true, final_true, early_noisy, final_noisy = (r for _, r in diagnosis)
        early = min(2, config.sessions)
        lines += [
            "## Discussion",
            "",
            f"- **Prediction.** On all answers, BKT with propagation reaches AUC {_f(p['auc'])}, {versus(p['auc'], b['auc'])} "
            f"BKT without propagation ({_f(b['auc'])}), against {_f(s['auc'])} for the SM-2 recall probability "
            f"and {_f(true_all['global_avg']['auc'])} for the global rate. Tracing concepts rather than items is "
            "what beats spaced repetition here: SM-2 knows nothing about an item before it has been answered, and "
            "its interval is a schedule, not a knowledge estimate. Propagation matters where a concept has no "
            f"direct evidence yet - on first answers its AUC is {_f(pf['auc'])} vs {_f(bf['auc'])} without - and "
            "fades once the concept is answered directly (by design, direct evidence outweighs inferred evidence).",
            f"- **Diagnosis.** After {config.sessions} quizzes the root-cause ranking names the true weak "
            f"prerequisite first for {final_true['ours']['top1']:.0%} of the students and among its top three for "
            f"{final_true['ours']['top3']:.0%} (best baseline without the map: {best_baseline(final_true):.0%} "
            f"top-1). After only {early} quizzes it is {early_true['ours']['top1']:.0%} / "
            f"{early_true['ours']['top3']:.0%} (best baseline {best_baseline(early_true):.0%} top-1): with few "
            "answers the evidence is thin for every method. The map is what separates a weak prerequisite from "
            "the concepts that merely depend on it.",
            f"- **Noisy maps.** With {config.edge_drop:.0%} of the true edges missing and spurious ones added, "
            f"diagnosis drops to {final_noisy['ours']['top1']:.0%} / {final_noisy['ours']['top3']:.0%} after "
            f"{config.sessions} quizzes and {early_noisy['ours']['top1']:.0%} / {early_noisy['ours']['top3']:.0%} "
            f"after {early} (best baselines {best_baseline(final_noisy):.0%} and {best_baseline(early_noisy):.0%} "
            f"top-1); prediction AUC with propagation is {_f(prediction['noisy']['all']['bkt_prop']['auc'])}.",
            "",
            "## Limitations",
            "",
            "- The simulator encodes the same assumption the model makes (a concept cannot be learnt before its "
            "prerequisites; one weak prerequisite per student). It shows the method recovers structure when the "
            "assumption holds; it does not prove real students behave this way.",
            "- The database log is small (one demo account in development) and partly backfilled from quiz answers "
            "that predate the learner model; its numbers are a smoke test, not evidence.",
            "- Propagation strengths, the cap and the 0.7 mastery threshold were set by hand, not tuned on data. "
            "Fitted BKT parameters come from a coarse grid.",
            "- Only multiple-choice-like answers are simulated (no partial credit, no hint requests, no flashcard "
            "ratings), and one concept per question; the app also handles fractional scores and multi-concept items.",
            "",
            "## Reproduce",
            "",
            "```",
            f".venv/bin/python {command}",
            "```",
            "",
            "Simulator settings: `" + ", ".join(f"{k}={v}" for k, v in asdict(config).items()) + "`.",
            "",
        ]
        return "\n".join(lines)
