"""Evaluate the past-paper exam forecast (RQ5) by leave-latest-out.

    manage.py evaluate_forecast [--report docs/evaluation/exam-forecast.md] [--course <id>] [--llm] [--decay 0.7]

Builds the showcase course (BIO 101, four finals) and the synthetic CSE 4207
course over ``evaluation/corpus`` (five finals in ``evaluation/forecast/``)
in rolled-back transactions with the deterministic extractor, splitter and
linker, then forecasts the newest paper of each from the older ones and
compares the forecast with frequency-only and uniform baselines
(``apps.learner.evaluation_forecast``).  ``--course`` evaluates the papers a
student uploaded instead (read only).  ``--llm`` splits the papers with the
configured model too, caching every answer in
``evaluation/forecast_llm_cache.json``; without it the cache is replayed and
missing answers are reported as PENDING.  Nothing is written to the database.
"""

from __future__ import annotations

import time
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.learner import evaluation_forecast as ev


def _f(value: float) -> str:
    return f"{value:.3f}"


def _table(results: dict) -> list[str]:
    head = "| Ranking | " + " | ".join(f"P@{k} | R@{k} | NDCG@{k}" for k in ev.KS) + " |"
    rule = "|---|" + "---:|" * (3 * len(ev.KS))
    rows = [head, rule]
    for method in ev.METHODS:
        cells = []
        for k in ev.KS:
            m = results[method][k]
            cells += [_f(m["precision"]), _f(m["recall"]), _f(m["ndcg"])]
        name = f"**{method}**" if method == ev.FORECAST else method
        rows.append(f"| {name} | " + " | ".join(cells) + " |")
    return rows


def _pending_table() -> list[str]:
    head = "| Ranking | " + " | ".join(f"P@{k} | R@{k} | NDCG@{k}" for k in ev.KS) + " |"
    rule = "|---|" + "---:|" * (3 * len(ev.KS))
    return [head, rule, f"| {ev.FORECAST}, model split | " + " | ".join(["PENDING"] * 3 * len(ev.KS)) + " |"]


class Command(BaseCommand):
    help = "Leave-latest-out evaluation of the past-paper exam forecast (precision/recall/NDCG@k vs baselines)."

    def add_arguments(self, parser):
        parser.add_argument("--report", help="Also write the results as Markdown to this path.")
        parser.add_argument("--course", help="Evaluate the uploaded papers of this course instead (read only).")
        parser.add_argument("--llm", action="store_true",
                            help="Split the papers with the configured model too (answers cached in "
                                 "evaluation/forecast_llm_cache.json).")
        parser.add_argument("--decay", type=float, default=None,
                            help="Recency decay per year (default: FORECAST_RECENCY_DECAY).")

    def handle(self, *args, **options):
        started = time.perf_counter()
        decay = options["decay"] if options["decay"] is not None else float(settings.FORECAST_RECENCY_DECAY)
        if not 0 < decay <= 1:
            raise CommandError("--decay must be in (0, 1].")
        if options["course"]:
            lines = self._uploaded(options["course"], decay)
        else:
            client = ev.CachedClient(allow_calls=options["llm"])
            courses = []
            for code, title, loader in (("BIO 101", "BIO 101 Photosynthesis (showcase)", ev.showcase_sources),
                                        ("CSE 4207", "CSE 4207 IR and Intelligent Tutoring (synthetic, corpus)",
                                         ev.corpus_sources)):
                material, sources = loader()
                courses.append(ev.evaluate_course(code, title, material, sources, decay=decay, llm_client=client))
            lines = self._report(courses, decay, client, time.perf_counter() - started, options["llm"])
        text = "\n".join(lines) + "\n"
        self.stdout.write(text)
        if options["report"]:
            Path(options["report"]).write_text(text, encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Report written to {options['report']}"))

    # -- an uploaded course ------------------------------------------------
    def _uploaded(self, course_id: str, decay: float) -> list[str]:
        from apps.courses.models import Course
        from apps.learner.forecast import paper_data, ready_papers
        from apps.learner.models import Concept

        try:
            course = Course.objects.get(pk=course_id)
        except (Course.DoesNotExist, ValueError, ValidationError) as exc:
            raise CommandError(f"No course {course_id!r}.") from exc
        papers = list(ready_papers(course.owner, course))
        concepts = [c.pk for c in Concept.objects.filter(course=course).order_by("order", "pk")]
        result = ev.evaluate_papers(paper_data(papers), concepts, decay=decay)
        lines = [f"# Exam forecast: {course.code} ({len(papers)} ready papers, {len(concepts)} concepts)", ""]
        if result["latest"] is None:
            return lines + ["At least two processed past papers are needed."]
        lines += [f"Leave-latest-out: predicting {papers[-1].label} from the {len(papers) - 1} older papers "
                  f"({result['latest']['_relevant']} concepts asked).", ""]
        lines += _table(result["latest"])
        if result["rolling"]:
            lines += ["", f"Rolling ({result['splits']} splits):", ""] + _table(result["rolling"])
        return lines

    # -- the built-in courses ---------------------------------------------
    def _report(self, courses, decay: float, client, elapsed: float, used_llm: bool) -> list[str]:
        lines = [
            "# RQ5: does the past-paper forecast predict the next exam?",
            "",
            f"Generated by `manage.py evaluate_forecast --report docs/evaluation/exam-forecast.md` on "
            f"{timezone.now():%Y-%m-%d %H:%M} UTC in {elapsed:.1f} s. Every number below comes from that run; "
            f"concept extraction, splitting and linking are deterministic, so a rerun gives the same numbers.",
            "",
            "## Method",
            "",
            "**Forecast under test** (`apps/learner/forecast.py`, the code the app runs): every question's marks over "
            "its paper's total (missing marks: the paper's median), split among the question's concepts by link "
            f"confidence; a concept's weight is the recency-weighted mean share over the papers, a paper sat n years "
            f"before the newest counting {decay:g}^n (`FORECAST_RECENCY_DECAY`). The app ranks by risk = weight x "
            "(1 - mastery); mastery is the student's, so the evaluation ranks by the weight alone (what the exam "
            "will ask, not what this student knows).",
            "",
            "**Protocol (leave-latest-out).** The papers of a course are sorted by year; the forecast is computed "
            "from all but the newest and compared with the concepts the newest paper asked about, each weighted by "
            "its marks share in that paper (the gain of NDCG). *Rolling* repeats this at every cut point with at "
            "least two training papers and averages the splits. Concepts never seen in training follow in course "
            "order, so every ranking covers the whole course.",
            "",
            "**Rankings.** Forecast (app); marks share without recency (every paper weighted equally); frequency "
            "only (number of past papers that asked about the concept: no marks, no recency, the way students count "
            "\"suggestions\"); uniform (expected value of a random ranking, computed exactly).",
            "",
            "**Data.** BIO 101: the showcase course's five documents and its four finals 2021-2024 "
            "(`apps/learner/showcase/papers/`, the 2024 paper rendered to a PDF and read back by the PDF extractor). "
            "CSE 4207: the four lecture notes of `evaluation/corpus/` and five synthetic finals 2020-2024 "
            "(`evaluation/forecast/`) whose topics drift from Bayes' theorem and naive Bayes towards information "
            "retrieval and RAG. Both courses are built inside a rolled-back transaction with the deterministic "
            "concept extractor (`LEARNER_LLM_EXTRACTION` off), the numbering-pattern splitter and the term/"
            "similarity linker (`apps/learner/papers.py`).",
            "",
        ]
        for course in courses:
            lines += [f"## {course.name}", ""]
            lines += [f"Concept map: {course.concepts} concepts. Questions linked to at least one concept: "
                      f"{course.linked_share:.0%}; mean share of a paper's marks on questions that match no concept "
                      f"(\"not in your material\"): {course.unlinked_marks:.1%}.", ""]
            lines += ["### Splitting the papers (heuristic, against the hand count)", "",
                      "| Paper | File | Questions found / gold | Marks found / gold | Full marks read |",
                      "|---|---|---:|---:|---:|"]
            exact = 0
            for row in course.papers:
                gold_q, gold_m = row["gold"] or (None, None)
                ok = gold_q == row["questions"] and gold_m is not None and abs(gold_m - row["marks"]) < 0.01
                exact += ok
                lines.append(f"| {row['label']} | `{row['file']}` | {row['questions']} / {gold_q} | "
                             f"{row['marks']:g} / {gold_m:g} | {row['full_marks'] or '-'} |" if gold_m is not None else
                             f"| {row['label']} | `{row['file']}` | {row['questions']} / - | {row['marks']:g} / - | "
                             f"{row['full_marks'] or '-'} |")
            lines += ["", f"{exact} of {len(course.papers)} papers split exactly (question count and marks).", ""]
            result = course.heuristic
            if not result or result["latest"] is None:
                lines += ["Fewer than two papers: nothing to evaluate.", ""]
                continue
            latest = result["latest"]
            newest = course.papers[-1]["label"]
            lines += [f"### Leave-latest-out: {newest} predicted from the {result['papers'] - 1} older papers", "",
                      f"{latest['_relevant']} concepts asked in {newest}. Forecast top 5: "
                      + ", ".join(course.names.get(c, str(c)) for c in latest["_top"]) + ".", ""]
            lines += _table(latest)
            if result["rolling"]:
                lines += ["", f"### Rolling: {result['splits']} splits (predict paper i from papers 1..i-1, i >= 3)",
                          ""] + _table(result["rolling"])
            lines += ["", "### Sensitivity to the recency decay (NDCG@5; the app's default was set before this run)", "",
                      "| Decay per year | Leave-latest-out | Rolling |", "|---:|---:|---:|"]
            for d, res in sorted(course.sweep.items()):
                rolling = _f(res["rolling"][ev.FORECAST][5]["ndcg"]) if res["rolling"] else "-"
                mark = " (app)" if abs(d - decay) < 1e-9 else (" (= no recency)" if d == 1.0 else "")
                lines.append(f"| {d:g}{mark} | {_f(res['latest'][ev.FORECAST][5]['ndcg'])} | {rolling} |")
            lines += ["", "### With the model's split", ""]
            if course.llm is not None:
                won = sum(1 for m in course.llm_methods if m == "llm")
                lines += [f"The model's split was used for {won} of {len(course.llm_methods)} papers (the rest kept "
                          "the heuristic split after disagreeing with it).", ""] + _table(course.llm["latest"])
            else:
                lines += [f"PENDING: {course.llm_pending} papers have no cached model answer; run "
                          "`manage.py evaluate_forecast --llm` with a configured model to fill "
                          "`evaluation/forecast_llm_cache.json`.", ""] + _pending_table()
            lines.append("")
        lines += ["## Summary (NDCG@k of the forecast against the best baseline)", "",
                  "| Course | Split | " + " | ".join(f"k={k}" for k in ev.KS) + " |",
                  "|---|---|" + "---|" * len(ev.KS)]
        for course in courses:
            result = course.heuristic
            if not result or result["latest"] is None:
                continue
            for split, res in (("leave-latest-out", result["latest"]), ("rolling", result["rolling"])):
                if not res:
                    continue
                cells = []
                for k in ev.KS:
                    ours = res[ev.FORECAST][k]["ndcg"]
                    best_name, best = max(((m, res[m][k]["ndcg"]) for m in ev.METHODS if m != ev.FORECAST),
                                          key=lambda item: item[1])
                    verdict = "better" if ours > best + 1e-9 else ("tie" if abs(ours - best) <= 1e-9 else "worse")
                    cells.append(f"{_f(ours)} vs {_f(best)} ({verdict}; {best_name.split(' (')[0].lower()})")
                lines.append(f"| {course.code} | {split} | " + " | ".join(cells) + " |")
        lines += [
            "",
            "## Reading the numbers",
            "",
            "- Precision@k is the share of the k concepts the forecast puts first that the newest paper really "
            "asked about; recall@k the share of the asked concepts that made the top k; NDCG@k also rewards putting "
            "the concepts with the most marks first.",
            "- The uniform row is the floor a random list reaches; frequency-only is what a student counting past "
            "questions gets; the gap between the forecast and marks-share-without-recency is the effect of the "
            "recency weighting.",
            "- The courses are small (4-5 papers, 16-30 concepts), so one concept changes P@3 by 0.333: read the "
            "rolling averages and the direction of the differences, not the third decimal.",
            "- Threat to validity: the showcase and synthetic papers were written for this project (before the "
            "forecast was run on them, and not changed afterwards); they are realistic in layout and topic drift but "
            "not real exams. Papers students upload are evaluated with `--course <id>`.",
            f"- Model answers in the cache: {len(client.cache)}; live model calls in this run: {client.calls}"
            + ("" if used_llm else " (replay only)") + ".",
        ]
        return lines
