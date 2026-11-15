"""RQ4: does teach-back find the mistakes in a student's explanation?  (``manage.py evaluate_teachback``)

**Data.** ``evaluation/teachback_set.json``: student-style explanations of
the concepts of the evaluation corpus (``evaluation/corpus``), written and
graded by the project team - correct ones, partial ones, ones that leave out
key points and ones with planted misconceptions (a swapped pair, a wrong
number, the opposite statement), some in Bangla.  Every sentence carries a
label (correct / partial / wrong / not_in_material), every explanation the
key points of its concept it states and a human grade 0-100.

**Judging.** Each explanation is checked exactly the way the app checks one
(:func:`apps.learner.teachback.check_explanation`) against the pages of its
concept's source document (plus the corpus pages that name the concept), so
the numbers measure the checker and not retrieval.  The concepts are built
in memory from the set (name, aliases, definition, source page, related
concepts); nothing touches the database.

**Metrics.**

* *Misconception detection*: a sentence the human labelled ``wrong`` is the
  positive class; the checker detects it when it marks the sentence
  ``wrong`` (contradicts the material).  Precision, recall and F1, plus the
  four-way label accuracy.
* *Missed-point recall*: a key point of the concept the explanation does
  not state is detected when a key point the checker lists for it (matched
  by words: at least ``POINT_MATCH`` of the human point's distinctive words)
  is reported as missed.  The precision of the reported missed points is
  given too (points matching no human point are counted separately).
* *Score agreement*: Spearman's rank correlation between the explanation
  score and the human grade, over the explanations that got a score (the
  deterministic judge gives none for a Bangla explanation of English
  material - it says it cannot check that offline).

The deterministic judge always runs.  The language-model judge runs only
from ``evaluation/teachback_llm_cache.json`` (one entry per explanation; the
prompt carries a random nonce, so the key is the explanation, its concept and
the checker version); ``--llm`` asks the configured model for the missing
entries and stores them, so a run cut short by a quota resumes.  Without a
complete cache the model's rows are PENDING.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from django.conf import settings

from apps.ai_engine import verification as vf

from . import teachback
from .models import Concept
from .text import normalize_key

SET_PATH = Path(settings.BASE_DIR) / "evaluation" / "teachback_set.json"
CORPUS_DIR = Path(settings.BASE_DIR) / "evaluation" / "corpus"
CACHE_PATH = Path(settings.BASE_DIR) / "evaluation" / "teachback_llm_cache.json"

LABELS = ("correct", "partial", "wrong", "not_in_material")
KINDS = ("correct", "partial", "missing", "misconception")
RUBRIC = ("accuracy", "completeness", "terminology", "clarity")
#: A checker key point stands for a human key point holding this share of its distinctive words.
POINT_MATCH = 0.5

DETERMINISTIC = "Deterministic judge"
LLM = "LLM judge"


# ---------------------------------------------------------------------------
# The labelled set
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class KeyPoint:
    id: str
    text: str


@dataclass
class EvalConcept:
    id: str
    name: str
    aliases: list[str]
    source: str
    page: int
    related: list[str]
    definition: str
    key_points: list[KeyPoint]


@dataclass(frozen=True)
class Sentence:
    text: str
    label: str


@dataclass
class Explanation:
    id: str
    concept: str
    language: str
    kind: str
    sentences: list[Sentence]
    covers: list[str]
    grade: float
    rubric: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join(sentence.text for sentence in self.sentences)


def load_set(path: str | Path = SET_PATH) -> tuple[dict[str, EvalConcept], list[Explanation]]:
    """The concepts and explanations of the set; raises ``ValueError`` on an inconsistent file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    concepts: dict[str, EvalConcept] = {}
    for row in data["concepts"]:
        concepts[row["id"]] = EvalConcept(
            id=row["id"], name=row["name"], aliases=list(row.get("aliases") or []), source=row["source"],
            page=int(row.get("page") or 1), related=list(row.get("related") or []),
            definition=row.get("definition", ""),
            key_points=[KeyPoint(point["id"], point["text"]) for point in row["key_points"]],
        )
    problems = []
    for concept in concepts.values():
        problems += [f"{concept.id}: unknown related concept {r!r}" for r in concept.related if r not in concepts]
    explanations: list[Explanation] = []
    for row in data["explanations"]:
        concept = concepts.get(row["concept"])
        if concept is None:
            problems.append(f"{row['id']}: unknown concept {row['concept']!r}")
            continue
        sentences = [Sentence(s["text"], s["label"]) for s in row["sentences"]]
        problems += [f"{row['id']}: bad label {s.label!r}" for s in sentences if s.label not in LABELS]
        known = {point.id for point in concept.key_points}
        problems += [f"{row['id']}: unknown key point {c!r}" for c in row.get("covers", []) if c not in known]
        if not 0 <= float(row["grade"]) <= 100:
            problems.append(f"{row['id']}: grade out of range")
        rubric = dict(row.get("rubric") or {})
        if rubric and (set(rubric) != set(RUBRIC) or not all(0 <= rubric[k] <= 5 for k in RUBRIC)):
            problems.append(f"{row['id']}: rubric needs {RUBRIC} in 0..5")
        explanations.append(Explanation(
            id=row["id"], concept=row["concept"], language=row.get("language", "en"), kind=row.get("kind", ""),
            sentences=sentences, covers=list(row.get("covers", [])), grade=float(row["grade"]), rubric=rubric,
        ))
    if len({e.id for e in explanations}) != len(explanations):
        problems.append("duplicate explanation ids")
    if problems:
        raise ValueError("The teach-back set is inconsistent:\n" + "\n".join(problems))
    return concepts, explanations


def alignment_problems(explanations: Sequence[Explanation]) -> list[str]:
    """Explanations whose labelled sentences are not exactly the checker's checkable sentences."""
    problems = []
    for explanation in explanations:
        claims = vf.split_claims(explanation.text)
        texts = [claim.text for claim in claims]
        if texts != [s.text for s in explanation.sentences] or not all(claim.checkable for claim in claims):
            problems.append(f"{explanation.id}: split into {texts!r}")
    return problems


# ---------------------------------------------------------------------------
# Running the checker
# ---------------------------------------------------------------------------
def build_concepts(concepts: dict[str, EvalConcept]) -> dict[str, Concept]:
    """Unsaved :class:`Concept` objects for the set (the corpus document's title doubles as its id)."""
    built = {}
    for number, item in enumerate(concepts.values(), start=1):
        built[item.id] = Concept(
            pk=number, name=item.name, key=normalize_key(item.name), description=item.definition,
            aliases=[normalize_key(alias) for alias in item.aliases], source_page=item.page,
            source_document_id=item.source, order=number,
        )
    return built


def concept_chunks(item: EvalConcept, material) -> list[dict]:
    """The pages of the concept's source document (its page first), then other pages that name it."""
    from apps.ai_engine.verification_eval import source_chunks

    rows = sorted(source_chunks(material, item.source), key=lambda row: row["page_number"] != item.page)
    names = [name.lower() for name in (item.name, *item.aliases) if name]
    for document in material.documents:
        if document.title == item.source:
            continue
        for row in source_chunks(material, document.title):
            if any(name in row["text"].lower() for name in names):
                rows.append(row)
    return rows


def cache_key(explanation: Explanation) -> str:
    raw = f"{teachback.VERSION}|{explanation.concept}|{explanation.language}|{explanation.text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


class PendingModelOutput(Exception):
    """No cached model output for an explanation and no model to ask."""


class CachedJudgeClient:
    """Answers the teach-back judge's ``generate_structured`` from the cache, else from the model.

    :attr:`key` names the explanation being judged; it is set before every
    check because the prompt itself carries a random nonce.
    """

    embeddings_use_fallback = True  # the checker ranks evidence with local vectors, as in the app offline

    def __init__(self, path: str | Path = CACHE_PATH, *, client=None, allow_calls: bool = False,
                 pause: float = 0.0):
        self.path = Path(path)
        self.cache: dict[str, dict] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        )
        self.client = client
        self.allow_calls = allow_calls
        self.pause = pause
        self.key = ""
        self.label = ""
        self.active_model = ""
        self.calls = 0
        self.failed = 0
        self.replayed = 0

    @property
    def use_fallback(self) -> bool:
        return False

    def ready(self, key: str) -> bool:
        return key in self.cache or self.allow_calls

    def generate_structured(self, prompt: str, *, pydantic_model, **kwargs):
        entry = self.cache.get(self.key)
        if entry is not None:
            self.replayed += 1
            self.active_model = entry.get("model", "")
            return pydantic_model.model_validate(entry["output"])
        if not self.allow_calls:
            raise PendingModelOutput(self.key)
        if self.client is None:
            from apps.ai_engine.gemini_client import GeminiClient

            self.client = GeminiClient()
        if self.pause and (self.calls or self.failed):
            time.sleep(self.pause)
        try:
            output = self.client.generate_structured(prompt, pydantic_model=pydantic_model, **kwargs)
        except Exception:
            self.failed += 1
            raise
        if getattr(self.client, "use_fallback", False):
            self.failed += 1
            raise PendingModelOutput(self.key)
        self.calls += 1
        self.active_model = str(getattr(self.client, "active_model", "") or "")
        self.cache[self.key] = {"explanation": self.label, "model": self.active_model, "output": output.model_dump()}
        self.path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")
        return output


@dataclass
class Run:
    results: dict[str, dict]
    pending: list[str] = field(default_factory=list)
    models: set = field(default_factory=set)
    seconds: float = 0.0


def judge(explanations: Sequence[Explanation], concepts: dict[str, EvalConcept], material, *,
          client: CachedJudgeClient | None = None) -> Run:
    """Check every explanation: deterministically, or (``client`` given) with the cached model judge.

    With a client, an explanation whose model output is neither cached nor
    obtainable is left out of ``results`` and listed in ``pending``.
    """
    started = time.perf_counter()
    built = build_concepts(concepts)
    every = list(built.values())
    run = Run(results={})
    for explanation in explanations:
        item = concepts[explanation.concept]
        kwargs: dict[str, Any] = dict(
            concept=built[item.id], concepts=every, chunks=concept_chunks(item, material),
            related=[built[r] for r in item.related], language=explanation.language,
        )
        if client is None:
            run.results[explanation.id] = teachback.check_explanation(explanation.text, use_llm=False, **kwargs)
            continue
        key = cache_key(explanation)
        if not client.ready(key):
            run.pending.append(explanation.id)
            continue
        client.key, client.label = key, explanation.id
        result = teachback.check_explanation(explanation.text, use_llm=True, client=client, **kwargs)
        if result["judge"] not in ("llm", "mixed"):
            run.pending.append(explanation.id)
            continue
        run.models.add(result["model"])
        run.results[explanation.id] = result
    run.seconds = round(time.perf_counter() - started, 1)
    return run


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def _checked_rows(result: dict) -> list[dict]:
    return [row for row in result["claims"] if row["checkable"]]


def misconception_metrics(explanations: Sequence[Explanation], results: dict[str, dict]) -> dict:
    """Detection of the ``wrong`` sentences (positive class) and the four-way label accuracy."""
    tp = fp = fn = sentences = agree = judged = 0
    for explanation in explanations:
        result = results.get(explanation.id)
        if result is None:
            continue
        for gold, row in zip(explanation.sentences, _checked_rows(result)):
            sentences += 1
            predicted = row.get("label") or ""
            judged += bool(predicted)
            agree += predicted == gold.label
            if gold.label == "wrong" and predicted == "wrong":
                tp += 1
            elif predicted == "wrong":
                fp += 1
            elif gold.label == "wrong":
                fn += 1
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = (round(2 * precision * recall / (precision + recall), 3)
          if precision is not None and recall is not None and (precision + recall) else None)
    return {
        "sentences": sentences, "wrong": tp + fn, "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "label_accuracy": _ratio(agree, sentences), "judged_share": _ratio(judged, sentences),
    }


def _point_terms(text: str, name_terms: set[str]) -> set[str]:
    terms = set(vf.terms(text))
    return (terms - name_terms) or terms


def point_matches(gold: KeyPoint, point: dict, name_terms: set[str]) -> bool:
    """Does the checker's key point ``point`` state the human key point ``gold``?"""
    wanted = _point_terms(gold.text, name_terms)
    evidence = (point.get("evidence") or {}).get("text", "")
    have = set(vf.terms(f"{point.get('text', '')} {evidence}"))
    return bool(wanted) and len(wanted & have) / len(wanted) >= POINT_MATCH


def missed_point_metrics(explanations: Sequence[Explanation], concepts: dict[str, EvalConcept],
                         results: dict[str, dict]) -> dict:
    """Recall of the human-missed key points among the checker's missed points (and their precision)."""
    missed = detected = unknown = not_listed = 0
    reported = reported_right = reported_unmatched = 0
    for explanation in explanations:
        result = results.get(explanation.id)
        if result is None:
            continue
        concept = concepts[explanation.concept]
        name_terms = {t for name in (concept.name, *concept.aliases) for t in vf.terms(name)}
        points = result["key_points"]
        for gold in concept.key_points:
            if gold.id in explanation.covers:
                continue
            missed += 1
            matches = [point for point in points if point_matches(gold, point, name_terms)]
            if any(point.get("covered") is False for point in matches):
                detected += 1
            elif matches and all(point.get("covered") is None for point in matches):
                unknown += 1
            elif not matches:
                not_listed += 1
        for point in points:
            if point.get("covered") is not False:
                continue
            golds = [gold for gold in concept.key_points if point_matches(gold, point, name_terms)]
            if not golds:
                reported_unmatched += 1
                continue
            reported += 1
            reported_right += any(gold.id not in explanation.covers for gold in golds)
    return {
        "missed_points": missed, "detected": detected, "unknown": unknown, "not_listed": not_listed,
        "recall": _ratio(detected, missed),
        "reported": reported, "reported_right": reported_right, "reported_unmatched": reported_unmatched,
        "precision": _ratio(reported_right, reported),
    }


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        average = (position + end) / 2 + 1
        for k in range(position, end + 1):
            ranks[order[k]] = average
        position = end + 1
    return ranks


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    syy = sum((y - mean_y) ** 2 for y in ys)
    if not sxx or not syy:
        return None
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman's rho (Pearson on average ranks); None for fewer than 3 pairs or a constant side."""
    value = pearson(_ranks(xs), _ranks(ys))
    return None if value is None else round(value, 3)


def score_agreement(explanations: Sequence[Explanation], results: dict[str, dict]) -> dict:
    pairs = [(results[e.id]["score"], e.grade) for e in explanations
             if e.id in results and results[e.id]["score"] is not None]
    unscored = sum(1 for e in explanations if e.id in results and results[e.id]["score"] is None)
    scores, grades = [p[0] for p in pairs], [p[1] for p in pairs]
    return {
        "scored": len(pairs), "unscored": unscored, "spearman": spearman(scores, grades),
        "mean_abs_diff": round(sum(abs(s - g) for s, g in pairs) / len(pairs), 1) if pairs else None,
    }


def by_kind(explanations: Sequence[Explanation], results: dict[str, dict]) -> dict:
    """Mean checker score and mean human grade per kind of explanation."""
    rows = {}
    for kind in KINDS:
        chosen = [e for e in explanations if e.kind == kind and e.id in results]
        scored = [results[e.id]["score"] for e in chosen if results[e.id]["score"] is not None]
        rows[kind] = {
            "n": len(chosen),
            "mean_score": round(sum(scored) / len(scored), 1) if scored else None,
            "mean_grade": round(sum(e.grade for e in chosen) / len(chosen), 1) if chosen else None,
        }
    return rows


def judge_metrics(explanations: Sequence[Explanation], concepts: dict[str, EvalConcept],
                  results: dict[str, dict]) -> dict:
    english = [e for e in explanations if e.language == "en"]
    bangla = [e for e in explanations if e.language == "bn"]
    return {
        "misconceptions": misconception_metrics(explanations, results),
        "misconceptions_en": misconception_metrics(english, results),
        "misconceptions_bn": misconception_metrics(bangla, results),
        "missed_points": missed_point_metrics(explanations, concepts, results),
        "score": score_agreement(explanations, results),
        "score_en": score_agreement(english, results),
        "by_kind": by_kind(explanations, results),
    }


def evaluate(*, set_path: str | Path = SET_PATH, corpus: str | Path = CORPUS_DIR,
             client: CachedJudgeClient | None = None) -> dict:
    """Deterministic metrics always; the model judge's when ``client`` covers every explanation."""
    from apps.ai_engine.evaluation import load_corpus

    concepts, explanations = load_set(set_path)
    problems = alignment_problems(explanations)
    if problems:
        raise ValueError("The labelled sentences do not match the checker's split:\n" + "\n".join(problems))
    material = load_corpus(corpus)
    labels = {label: 0 for label in LABELS}
    for explanation in explanations:
        for sentence in explanation.sentences:
            labels[sentence.label] += 1
    deterministic = judge(explanations, concepts, material)
    result = {
        "explanations": len(explanations),
        "concepts": len(concepts),
        "bangla": sum(1 for e in explanations if e.language == "bn"),
        "kinds": {kind: sum(1 for e in explanations if e.kind == kind) for kind in KINDS},
        "sentences": sum(labels.values()),
        "labels": labels,
        "missed_points": sum(len(concepts[e.concept].key_points) - len(e.covers) for e in explanations),
        "judges": {DETERMINISTIC: judge_metrics(explanations, concepts, deterministic.results)},
        "deterministic_seconds": deterministic.seconds,
        "llm": {"status": "pending", "cached": 0, "pending": len(explanations), "models": []},
        "per_explanation": {
            e.id: {"score": deterministic.results[e.id]["score"], "grade": e.grade,
                   "labels": [row["label"] for row in _checked_rows(deterministic.results[e.id])]}
            for e in explanations
        },
    }
    if client is not None:
        run = judge(explanations, concepts, material, client=client)
        result["llm"] = {
            "status": "complete" if not run.pending else "pending",
            "cached": len(run.results), "pending": len(run.pending), "models": sorted(run.models),
            "calls": client.calls, "failed_calls": client.failed, "seconds": run.seconds,
        }
        if not run.pending:
            result["judges"][LLM] = judge_metrics(explanations, concepts, run.results)
    return result


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _f(value) -> str:
    return "-" if value is None else (f"{value:.3f}" if isinstance(value, float) else str(value))


def render_markdown(result: dict, *, command: str = "manage.py evaluate_teachback", generated: str = "") -> str:
    names = [DETERMINISTIC, LLM]
    llm = result["llm"]
    lines = [
        "# Teach-back evaluation (RQ4)",
        "",
        "Does teach-back find what is wrong or missing in a student's own explanation, and does its score",
        "agree with a human grade? Generated by `" + command + "`" + (f" on {generated}" if generated else "") + ".",
        "",
        "## Data",
        "",
        f"`evaluation/teachback_set.json`: **{result['explanations']} explanations** of {result['concepts']} concepts",
        "of the evaluation corpus (`evaluation/corpus`, four lecture notes), written and graded by the project",
        f"team: {result['kinds']['correct']} correct, {result['kinds']['partial']} partial, "
        f"{result['kinds']['missing']} leaving out key points and {result['kinds']['misconception']} with planted",
        f"misconceptions (a swapped pair, a wrong number, the opposite statement); **{result['bangla']} in Bangla**",
        f"(English material). {result['sentences']} labelled sentences: "
        + ", ".join(f"{count} {label.replace('_', ' ')}" for label, count in result["labels"].items())
        + f"; {result['missed_points']} key points left out.",
        "Each explanation also has a human grade 0-100 and a 0-5 rubric (used by the viva evaluation).",
        "",
        "## Method",
        "",
        "Every explanation is checked exactly as the app checks one (`teachback.check_explanation`) against the",
        "pages of its concept's source document plus the corpus pages that name the concept, so the numbers",
        "measure the checker, not retrieval. A sentence labelled *wrong* is the positive class of misconception",
        "detection. A key point the explanation leaves out counts as detected when a key point the checker lists",
        f"for it (at least {int(POINT_MATCH * 100)}% of its distinctive words) is reported as missed. The score is",
        "compared with the human grade by Spearman's rank correlation, over the explanations that got a score.",
        "The deterministic judge always runs; the language-model judge is replayed from",
        "`evaluation/teachback_llm_cache.json` (one entry per explanation) and run with `--llm`.",
        "",
        "## Misconception detection (sentences labelled wrong)",
        "",
        "| Judge | Precision | Recall | F1 | TP | FP | FN | Label accuracy (4-way) | Judged |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in names:
        metrics = result["judges"].get(name)
        if metrics is None:
            lines.append(f"| {name} | PENDING | PENDING | PENDING | | | | PENDING | |")
            continue
        m = metrics["misconceptions"]
        lines.append(f"| {name} | {_f(m['precision'])} | {_f(m['recall'])} | {_f(m['f1'])} | {m['tp']} | {m['fp']} "
                     f"| {m['fn']} | {_f(m['label_accuracy'])} | {_f(m['judged_share'])} |")
    lines += ["", "By language:", "",
              "| Judge | English P / R / F1 | Bangla P / R / F1 |", "|---|---|---|"]
    for name in names:
        metrics = result["judges"].get(name)
        if metrics is None:
            lines.append(f"| {name} | PENDING | PENDING |")
            continue
        en, bn = metrics["misconceptions_en"], metrics["misconceptions_bn"]
        lines.append(f"| {name} | {_f(en['precision'])} / {_f(en['recall'])} / {_f(en['f1'])} "
                     f"| {_f(bn['precision'])} / {_f(bn['recall'])} / {_f(bn['f1'])} |")
    lines += ["", "## Missed key points", "",
              "| Judge | Recall | Detected / left out | Unknown (cross-language) | Not listed | "
              "Precision of reported misses | Reported, no human match |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for name in names:
        metrics = result["judges"].get(name)
        if metrics is None:
            lines.append(f"| {name} | PENDING | | | | PENDING | |")
            continue
        m = metrics["missed_points"]
        lines.append(f"| {name} | {_f(m['recall'])} | {m['detected']} / {m['missed_points']} | {m['unknown']} "
                     f"| {m['not_listed']} | {_f(m['precision'])} | {m['reported_unmatched']} |")
    lines += ["", "## Score vs human grade", "",
              "| Judge | Spearman (all scored) | Scored / unscored | Spearman (English) | Mean abs. difference |",
              "|---|---:|---:|---:|---:|"]
    for name in names:
        metrics = result["judges"].get(name)
        if metrics is None:
            lines.append(f"| {name} | PENDING | | PENDING | PENDING |")
            continue
        s, en = metrics["score"], metrics["score_en"]
        lines.append(f"| {name} | {_f(s['spearman'])} | {s['scored']} / {s['unscored']} | {_f(en['spearman'])} "
                     f"| {_f(s['mean_abs_diff'])} |")
    lines += ["", "Mean score by kind of explanation (deterministic judge; human grade in brackets):", "",
              "| Kind | n | Mean score | Mean human grade |", "|---|---:|---:|---:|"]
    for kind, row in result["judges"][DETERMINISTIC]["by_kind"].items():
        lines.append(f"| {kind} | {row['n']} | {_f(row['mean_score'])} | {_f(row['mean_grade'])} |")
    status = (f"complete ({llm['cached']} explanations, model {', '.join(llm['models']) or '-'})"
              if llm["status"] == "complete" else
              f"PENDING - {llm['cached']} of {llm['cached'] + llm['pending']} explanations cached")
    lines += [
        "", "## Language-model judge", "",
        f"Status: {status}. To fill the PENDING rows (one model call per explanation, resumable):", "",
        "    manage.py evaluate_teachback --llm --report docs/evaluation/teach-back.md", "",
        "## Reading the numbers", "",
        "* The deterministic judge flags a sentence as wrong only through its contradiction rules (negation, a",
        "  different number, an ordinal mismatch, a swapped course concept); a misconception phrased in new",
        "  words is usually marked *not in the material* instead, which lowers recall but keeps precision high.",
        "* Offline, a Bangla explanation of English material is not judged (the app says so) - those",
        "  explanations have no score and their sentences count as not detected. The language-model judge",
        "  compares them by meaning.",
        "* Every number comes from the set above; the set was written by the project team, so it measures the",
        "  checker on realistic but constructed explanations, not on real students.",
        "* Threat to validity: the deterministic judge's contradiction rules (clause-level negation, numbers,",
        "  swapped concept pairs) were refined while looking at errors on this same set, so its numbers are",
        "  development-set numbers and likely optimistic. The language-model judge was not tuned on the set",
        "  (its prompt was fixed before the run).",
        "",
    ]
    return "\n".join(lines)
