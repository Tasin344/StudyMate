"""Viva rubric evaluation: does the examiner grade an answer the way a human does?  (``manage.py evaluate_viva``)

**Data.** Two labelled sets over the evaluation corpus (``evaluation/corpus``):

* every explanation of ``evaluation/teachback_set.json`` (49, 9 in Bangla),
  taken as the answer to "Explain <concept> to me in your own words." -
  each carries the project team's rubric grades; such an answer is expected
  to cover the concept's key points (``TEACHBACK_KEY_POINTS``);
* ``evaluation/viva_set.json``: 20 viva question-answer pairs written for
  this evaluation - *explain* questions, *relation* / *consequence*
  questions about two concepts and *probe* follow-ups on one key point,
  answered strongly, partially, with points missing or with a planted
  mistake - each with the team's rubric grades.

**Judging.** Each answer is judged exactly the way the app judges one
(:func:`apps.learner.viva.judge_answer`: the teach-back checker against the
pages of the concept's source document plus the corpus pages that name it,
then the rubric), with the concepts built in memory (nothing touches the
database).

**Metrics**, per rubric dimension (accuracy, completeness, terminology,
clarity): the quadratically weighted Cohen's kappa between the examiner's
and the human 0-5 grades, Spearman's rank correlation, exact agreement and
agreement within one point; for the answer as a whole, Spearman between the
0-100 score and the human score (the same weighting applied to the human
rubric), and the agreement of the examiner's *band* - which decides the
follow-up policy (strong -> next question, partial -> probe, weak -> hint) -
with the band of the human rubric.

The deterministic rubric always runs.  The model's rubric runs only from
``evaluation/viva_llm_cache.json`` (two entries per answer: the claim
judge's and the examiner's output; prompts carry a random nonce, so the key
is the item and the versions); ``--llm on`` asks the configured model for
the missing entries and stores them, so a run cut short by a quota resumes.
Without a complete cache the model's rows are PENDING.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from django.conf import settings
from django.test.utils import override_settings

from . import evaluation_teachback as tb
from . import teachback, viva

VIVA_SET_PATH = Path(settings.BASE_DIR) / "evaluation" / "viva_set.json"
CACHE_PATH = Path(settings.BASE_DIR) / "evaluation" / "viva_llm_cache.json"
RUBRIC = viva.RUBRIC
KINDS = (viva.EXPLAIN, viva.RELATION, viva.CONSEQUENCE, viva.PROBE)

DETERMINISTIC = "Deterministic rubric"
LLM = "LLM rubric"
#: Fixed thresholds, so the numbers do not move with a deployment's .env.
THRESHOLDS = {"VIVA_STRONG_SCORE": 75, "VIVA_WEAK_SCORE": 45, "VIVA_EXPECTED_POINTS": 3}


@dataclass
class Item:
    id: str
    source: str  # "teachback" | "viva"
    concept: str
    kind: str
    question: str
    answer: str
    rubric: dict
    language: str = "en"
    other: str | None = None
    focus: str | None = None
    grade: float | None = None


# ---------------------------------------------------------------------------
# The labelled items
# ---------------------------------------------------------------------------
def load_viva_set(concepts: dict, path: str | Path = VIVA_SET_PATH) -> list[Item]:
    """The viva question-answer pairs; raises ``ValueError`` on an inconsistent file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items, problems = [], []
    for row in data["pairs"]:
        concept = concepts.get(row.get("concept"))
        if concept is None:
            problems.append(f"{row.get('id')}: unknown concept {row.get('concept')!r}")
            continue
        kind = row.get("kind")
        if kind not in KINDS:
            problems.append(f"{row['id']}: bad kind {kind!r}")
        if kind in (viva.RELATION, viva.CONSEQUENCE) and row.get("other") not in concepts:
            problems.append(f"{row['id']}: {kind} needs a known 'other' concept")
        if kind == viva.PROBE and row.get("focus") not in {point.id for point in concept.key_points}:
            problems.append(f"{row['id']}: probe needs a 'focus' key point of {concept.id}")
        rubric = dict(row.get("rubric") or {})
        if set(rubric) != set(RUBRIC) or not all(isinstance(rubric[k], int) and 0 <= rubric[k] <= 5 for k in RUBRIC):
            problems.append(f"{row['id']}: rubric needs {RUBRIC} as integers 0..5")
        if not str(row.get("answer", "")).strip() or not str(row.get("question", "")).strip():
            problems.append(f"{row['id']}: question and answer are required")
        items.append(Item(id=row["id"], source="viva", concept=concept.id, kind=kind, question=row["question"],
                          answer=row["answer"], rubric=rubric, language=row.get("language", "en"),
                          other=row.get("other"), focus=row.get("focus")))
    if len({item.id for item in items}) != len(items):
        problems.append("duplicate pair ids")
    if problems:
        raise ValueError("The viva set is inconsistent:\n" + "\n".join(problems))
    return items


def teachback_items(concepts: dict, explanations: Sequence) -> list[Item]:
    """Every graded teach-back explanation as the answer to "Explain <concept> ..."."""
    return [
        Item(id=e.id, source="teachback", concept=e.concept, kind=viva.EXPLAIN,
             question=f"Explain {concepts[e.concept].name} to me in your own words.", answer=e.text,
             rubric=dict(e.rubric), language=e.language, grade=e.grade)
        for e in explanations if e.rubric
    ]


def load_items(*, teachback_path: str | Path = tb.SET_PATH, viva_path: str | Path = VIVA_SET_PATH
               ) -> tuple[dict, list[Item]]:
    concepts, explanations = tb.load_set(teachback_path)
    return concepts, teachback_items(concepts, explanations) + load_viva_set(concepts, viva_path)


# ---------------------------------------------------------------------------
# The model, from its cache
# ---------------------------------------------------------------------------
def cache_key(item: Item) -> str:
    raw = (f"{viva.VERSION}|{teachback.VERSION}|{item.id}|{item.concept}|{item.kind}|{item.other}|{item.focus}|"
           f"{item.question}|{item.answer}")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


class PendingModelOutput(Exception):
    """No cached model output for an answer and no model to ask."""


class CachedVivaClient:
    """Answers ``generate_structured`` (claim judge and examiner) from the cache, else from the model.

    :attr:`key` names the answer being judged; each structured output is
    stored under ``<key>|<output model name>``.
    """

    embeddings_use_fallback = True  # evidence is ranked with local vectors, as in the app offline
    STAGES = ("TeachBackOutput", "ExaminerOutput")

    def __init__(self, path: str | Path = CACHE_PATH, *, client=None, allow_calls: bool = False, pause: float = 0.0):
        self.path = Path(path)
        self.cache: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.client = client
        self.allow_calls = allow_calls
        self.pause = pause
        self.key = ""
        self.label = ""
        self.active_model = ""
        self.calls = 0
        self.failed = 0

    @property
    def use_fallback(self) -> bool:
        return False

    def ready(self, key: str) -> bool:
        return self.allow_calls or all(f"{key}|{stage}" in self.cache for stage in self.STAGES)

    def generate_structured(self, prompt: str, *, pydantic_model, **kwargs):
        entry_key = f"{self.key}|{pydantic_model.__name__}"
        entry = self.cache.get(entry_key)
        if entry is not None:
            self.active_model = entry.get("model", "")
            return pydantic_model.model_validate(entry["output"])
        if not self.allow_calls:
            raise PendingModelOutput(entry_key)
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
            raise PendingModelOutput(entry_key)
        self.calls += 1
        self.active_model = str(getattr(self.client, "active_model", "") or "")
        self.cache[entry_key] = {"item": self.label, "model": self.active_model, "output": output.model_dump()}
        self.path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")
        return output


# ---------------------------------------------------------------------------
# Running the examiner
# ---------------------------------------------------------------------------
@dataclass
class Run:
    results: dict[str, dict]
    pending: list[str] = field(default_factory=list)
    models: set = field(default_factory=set)
    seconds: float = 0.0


def judge(items: Sequence[Item], concepts: dict, material, *, client: CachedVivaClient | None = None) -> Run:
    """Judge every answer deterministically, or (``client`` given) with the cached model.

    With a client, an answer whose model outputs are neither cached nor
    obtainable is left out of ``results`` and listed in ``pending``.
    """
    started = time.perf_counter()
    built = tb.build_concepts(concepts)
    every = list(built.values())
    run = Run(results={})
    with override_settings(**THRESHOLDS):
        for item in items:
            spec = concepts[item.concept]
            focus = None
            if item.focus:
                point = next(p for p in spec.key_points if p.id == item.focus)
                focus = {"id": point.id, "text": point.text, "evidence": None}
            kwargs: dict[str, Any] = dict(
                concept=built[spec.id], concepts=every, related=[built[r] for r in spec.related],
                chunks=tb.concept_chunks(spec, material), question=item.question, kind=item.kind,
                other=built.get(item.other) if item.other else None, focus=focus, language=item.language,
                expected_limit=(int(getattr(settings, "TEACHBACK_KEY_POINTS", 5)) if item.source == "teachback"
                                else None),
            )
            if client is None:
                run.results[item.id] = viva.judge_answer(item.answer, use_llm=False, **kwargs)
                continue
            key = cache_key(item)
            if not client.ready(key):
                run.pending.append(item.id)
                continue
            client.key, client.label = key, item.id
            result = viva.judge_answer(item.answer, use_llm=True, client=client, **kwargs)
            if result["rubric_judge"] != "llm":
                run.pending.append(item.id)
                continue
            run.models.add(result["rubric_model"])
            run.results[item.id] = result
    run.seconds = round(time.perf_counter() - started, 1)
    return run


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def weighted_kappa(rater_a: Sequence[int], rater_b: Sequence[int], *, categories: int = 6) -> float | None:
    """Quadratically weighted Cohen's kappa of two raters on the ordinal scale 0..categories-1."""
    n = len(rater_a)
    if n == 0 or n != len(rater_b):
        return None
    observed = [[0.0] * categories for _ in range(categories)]
    for a, b in zip(rater_a, rater_b):
        observed[int(a)][int(b)] += 1
    hist_a = [sum(row) for row in observed]
    hist_b = [sum(observed[i][j] for i in range(categories)) for j in range(categories)]
    numerator = denominator = 0.0
    for i in range(categories):
        for j in range(categories):
            weight = (i - j) ** 2 / (categories - 1) ** 2
            numerator += weight * observed[i][j]
            denominator += weight * hist_a[i] * hist_b[j] / n
    if denominator == 0:
        return 1.0 if numerator == 0 else None
    return round(1.0 - numerator / denominator, 3)


def _share(hits: int, total: int) -> float | None:
    return round(hits / total, 3) if total else None


def human_band(rubric: dict) -> str:
    with override_settings(**THRESHOLDS):
        return viva.band_for(rubric)


def dimension_metrics(items: Sequence[Item], results: dict[str, dict]) -> dict:
    scored = [item for item in items if item.id in results and results[item.id]["rubric"]]
    metrics: dict[str, Any] = {"answers": len(scored)}
    for key in RUBRIC:
        human = [item.rubric[key] for item in scored]
        machine = [int(results[item.id]["rubric"][key]) for item in scored]
        metrics[key] = {
            "kappa": weighted_kappa(human, machine),
            "spearman": tb.spearman(human, machine),
            "exact": _share(sum(h == m for h, m in zip(human, machine)), len(scored)),
            "within_one": _share(sum(abs(h - m) <= 1 for h, m in zip(human, machine)), len(scored)),
            "mean_human": round(sum(human) / len(human), 2) if human else None,
            "mean_examiner": round(sum(machine) / len(machine), 2) if machine else None,
        }
    with override_settings(**THRESHOLDS):
        human_scores = [viva.rubric_score(item.rubric) for item in scored]
    machine_scores = [results[item.id]["score"] for item in scored]
    bands = [(human_band(item.rubric), results[item.id]["band"]) for item in scored]
    labels = (viva.STRONG, viva.PARTIAL, viva.WEAK)
    metrics["score"] = {"spearman": tb.spearman(human_scores, machine_scores)}
    graded = [item for item in scored if item.grade is not None]
    if graded:
        metrics["score"]["spearman_grade"] = tb.spearman([item.grade for item in graded],
                                                         [results[item.id]["score"] for item in graded])
    metrics["band"] = {
        "accuracy": _share(sum(h == m for h, m in bands), len(bands)),
        "confusion": {h: {m: sum(1 for x, y in bands if x == h and y == m) for m in labels} for h in labels},
    }
    return metrics


def judge_metrics(items: Sequence[Item], results: dict[str, dict]) -> dict:
    unjudged = [item.id for item in items if item.id in results and not results[item.id]["rubric"]]
    return {
        "all": dimension_metrics(items, results),
        "viva_set": dimension_metrics([i for i in items if i.source == "viva"], results),
        "teachback_set": dimension_metrics([i for i in items if i.source == "teachback"], results),
        "unjudged": len(unjudged),
        "rows": {item.id: {"human": item.rubric, "examiner": results[item.id]["rubric"],
                           "score": results[item.id]["score"], "band": results[item.id]["band"]}
                 for item in items if item.id in results},
    }


def evaluate(*, teachback_path: str | Path = tb.SET_PATH, viva_path: str | Path = VIVA_SET_PATH,
             corpus: str | Path = tb.CORPUS_DIR, client: CachedVivaClient | None = None) -> dict:
    """Judge every labelled answer and compare the rubric with the human grades (JSON-ready)."""
    from apps.ai_engine.evaluation import load_corpus

    concepts, items = load_items(teachback_path=teachback_path, viva_path=viva_path)
    material = load_corpus(corpus)
    deterministic = judge(items, concepts, material)
    result: dict[str, Any] = {
        "items": len(items),
        "viva_pairs": sum(1 for i in items if i.source == "viva"),
        "teachback_answers": sum(1 for i in items if i.source == "teachback"),
        "bangla": sum(1 for i in items if i.language == "bn"),
        "kinds": {kind: sum(1 for i in items if i.kind == kind) for kind in KINDS},
        "thresholds": THRESHOLDS,
        "judges": {DETERMINISTIC: judge_metrics(items, deterministic.results)},
        "seconds": {DETERMINISTIC: deterministic.seconds},
        "llm": {"status": "PENDING", "cached": 0, "pending": len(items)},
    }
    if client is not None:
        run = judge(items, concepts, material, client=client)
        complete = not run.pending
        result["llm"] = {"status": "done" if complete else "PENDING", "cached": len(run.results),
                         "pending": len(run.pending), "models": sorted(m for m in run.models if m),
                         "calls": client.calls, "failed": client.failed}
        if complete:
            result["judges"][LLM] = judge_metrics(items, run.results)
            result["seconds"][LLM] = run.seconds
    return result


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
_f = tb._f
NAMES = {"accuracy": "Accuracy", "completeness": "Completeness", "terminology": "Terminology", "clarity": "Clarity"}


def _table(metrics: dict) -> list[str]:
    lines = ["| Dimension | Weighted kappa | Spearman | Exact | Within 1 | Mean (human / examiner) |",
             "|---|---|---|---|---|---|"]
    for key in RUBRIC:
        row = metrics[key]
        lines.append(f"| {NAMES[key]} | {_f(row['kappa'])} | {_f(row['spearman'])} | {_f(row['exact'])} | "
                     f"{_f(row['within_one'])} | {_f(row['mean_human'])} / {_f(row['mean_examiner'])} |")
    return lines


def render_markdown(result: dict, *, command: str = "manage.py evaluate_viva", generated: str = "") -> str:
    lines = [
        "# Viva simulator: does the examiner grade like a human?",
        "",
        "Does the viva's rubric (accuracy, completeness, terminology, clarity, 0-5 each) agree with a human",
        "examiner's, and does its next move (strong -> next question, partial -> probing follow-up,",
        "weak -> hint) match the move the human grade calls for? Generated by `" + command + "`"
        + (f" on {generated}" if generated else "") + ".",
        "",
        "## Method",
        "",
        "Every answer is checked against its concept's material with teach-back's judge and scored on the",
        "rubric, deterministically (offline) and by the language model (outputs cached in",
        "`evaluation/viva_llm_cache.json`, so the run replays without calls). Agreement with the human",
        "rubric: quadratic-weighted Cohen's kappa and Spearman per dimension; the band (strong / partial /",
        "weak) decides the examiner's move, so band agreement is the share of answers where the examiner",
        "would make the move the human grade calls for.",
        "",
        "## Data",
        "",
    ]
    lines += [f"{result['items']} answers: {result['teachback_answers']} teach-back explanations as answers to "
              f"\"Explain <concept>\" ({result['bangla']} in Bangla) and {result['viva_pairs']} viva pairs "
              f"({', '.join(f'{k} {v}' for k, v in result['kinds'].items())}). Thresholds: strong from "
              f"{result['thresholds']['VIVA_STRONG_SCORE']}, weak below {result['thresholds']['VIVA_WEAK_SCORE']}.", ""]
    for name in (DETERMINISTIC, LLM):
        metrics = result["judges"].get(name)
        lines += [f"### {name}", ""]
        if metrics is None:
            llm = result["llm"]
            lines += [f"PENDING - the model's rubric runs from `evaluation/viva_llm_cache.json` "
                      f"({llm['cached']} answers cached, {llm['pending']} pending); run "
                      f"`{command} --llm on` with a model key to fill it.", ""]
            continue
        every = metrics["all"]
        lines += [f"All {every['answers']} judged answers ({metrics['unjudged']} could not be judged).", ""]
        lines += _table(every) + [""]
        lines += [f"Answer score vs the human rubric score: Spearman {_f(every['score']['spearman'])}"
                  + (f"; vs the teach-back grade: {_f(every['score'].get('spearman_grade'))}"
                     if every["score"].get("spearman_grade") is not None else "") + ".",
                  f"Band (decides the follow-up) agrees with the human rubric's band: {_f(every['band']['accuracy'])}.",
                  ""]
        confusion = every["band"]["confusion"]
        lines += ["| Human band \\ examiner | strong | partial | weak |", "|---|---|---|---|"]
        for human, row in confusion.items():
            lines.append(f"| {human} | {row['strong']} | {row['partial']} | {row['weak']} |")
        lines.append("")
        for label, key in (("Viva pairs only", "viva_set"), ("Teach-back explanations only", "teachback_set")):
            part = metrics[key]
            lines += [f"{label} ({part['answers']} answers): weighted kappa "
                      + ", ".join(f"{NAMES[k].lower()} {_f(part[k]['kappa'])}" for k in RUBRIC)
                      + f"; band agreement {_f(part['band']['accuracy'])}.", ""]
    lines += [
        "## Reading the numbers",
        "",
        "* The answers and the human grades were written by the project team (one grader, no second",
        "  rater), so the numbers measure agreement with that grader on realistic but constructed answers,",
        "  not with real examiners on real students.",
        "* Threat to validity: the deterministic rubric's thresholds and the strong/weak cut-offs were set",
        "  while looking at this same data, so the offline numbers are development-set numbers and likely",
        "  optimistic. The model's rubric prompt was fixed before its run.",
        "* Offline, Bangla answers to English material are not judged (they count as not judged above);",
        "  the model judges them by meaning.",
        "* Clarity is the weakest dimension for both judges: it depends least on the material.",
        "",
    ]
    return "\n".join(lines).rstrip()
