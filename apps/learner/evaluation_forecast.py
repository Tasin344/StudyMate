"""RQ5: does the past-paper forecast predict the next exam?  (``manage.py evaluate_forecast``)

**Leave-latest-out.** For a course with past papers sorted by year, the
forecast is computed from every paper but the newest, and compared with the
concepts the newest paper actually asked about, weighted by their marks
(the same marks-share function the app uses, ``apps.learner.forecast``).  A
**rolling** variant repeats this at every cut point with at least two
training papers (predict paper 3 from 1-2, paper 4 from 1-3, ...) and
averages the splits.

**Rankings compared.**

* *Forecast (app)* - recency-weighted marks share (``FORECAST_RECENCY_DECAY``).
* *Marks share, no recency* - the same with every paper weighted equally.
* *Frequency only* - the number of past papers that asked about the concept
  (no marks, no recency), the way students count "suggestions".
* *Uniform* - every concept of the course equally likely: the expected value
  of a random ranking, computed exactly.

Concepts never seen in the training papers follow in course order, so every
ranking covers the whole course.  **Metrics** at k: precision@k (share of the
top k that the newest paper asked about), recall@k (share of the asked
concepts in the top k) and NDCG@k with the concept's marks share in the
newest paper as the gain.

**Data.** The showcase course (BIO 101, four finals 2021-2024, the 2024 one
a PDF) and a synthetic course over the evaluation corpus (CSE 4207, five
finals 2020-2024 in ``evaluation/forecast/``), both built from their
material inside a rolled-back transaction with the deterministic concept
extractor and linker; or ``--course <id>`` for the papers a student uploaded
(read only).  Segmentation is checked against the hand-counted questions and
marks of every paper.

The language-model split (``--llm``) is cached in
``evaluation/forecast_llm_cache.json`` (one entry per prompt), so a rerun
replays it without a model; without a complete cache those rows are PENDING.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .forecast import PaperData, concept_stats, paper_data, rank_by_frequency, rank_by_weight

KS = (3, 5, 10)
#: Recency decays reported as a sensitivity check (the app's default is not tuned on them).
SWEEP = (0.5, 0.7, 0.85, 1.0)
EVAL_DIR = Path(settings.BASE_DIR) / "evaluation" / "forecast"
CORPUS_DIR = Path(settings.BASE_DIR) / "evaluation" / "corpus"
CACHE_PATH = Path(settings.BASE_DIR) / "evaluation" / "forecast_llm_cache.json"

FORECAST = "Forecast (app: marks share, recency-weighted)"
NO_RECENCY = "Marks share, no recency"
FREQUENCY = "Frequency only (papers that asked it)"
UNIFORM = "Uniform (random ranking, expected)"
METHODS = (FORECAST, NO_RECENCY, FREQUENCY, UNIFORM)

#: Hand-counted leaf questions and marks of the showcase papers.
SHOWCASE_GOLD = {2021: (17, 90), 2022: (15, 84), 2023: (14, 84), 2024: (16, 90)}


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def _dcg(gains: list[float]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def ranking_metrics(ranking: list, gains: dict, k: int) -> dict:
    """precision@k, recall@k and NDCG@k of ``ranking`` against ``{concept: gain}``."""
    relevant = {c for c, g in gains.items() if g > 0}
    top = ranking[:k]
    hits = sum(1 for c in top if c in relevant)
    ideal = _dcg(sorted((g for g in gains.values() if g > 0), reverse=True)[:k])
    return {
        "precision": hits / k,
        "recall": hits / len(relevant) if relevant else 0.0,
        "ndcg": _dcg([gains.get(c, 0.0) for c in top]) / ideal if ideal else 0.0,
    }


def uniform_metrics(concepts: list, gains: dict, k: int) -> dict:
    """The expected metrics of a uniformly random ranking of ``concepts``."""
    n = len(concepts)
    relevant = [c for c in concepts if gains.get(c, 0) > 0]
    if not n or not relevant:
        return {"precision": 0.0, "recall": 0.0, "ndcg": 0.0}
    kk = min(k, n)
    mean_gain = sum(gains.get(c, 0.0) for c in concepts) / n
    ideal = _dcg(sorted((gains[c] for c in relevant), reverse=True)[:k])
    return {
        "precision": (len(relevant) / n) * kk / k,
        "recall": kk / n,
        "ndcg": mean_gain * sum(1 / math.log2(i + 2) for i in range(kk)) / ideal if ideal else 0.0,
    }


def _full(ranking: list, concepts: list) -> list:
    seen = set(ranking)
    return list(ranking) + [c for c in concepts if c not in seen]


def evaluate_split(train: list[PaperData], test: PaperData, concepts: list, *, decay: float) -> dict:
    """``{method: {k: metrics}}`` for predicting ``test`` from ``train``; ``concepts`` in course order."""
    gains = {c: s.weight for c, s in concept_stats([test], decay=1.0)[0].items()}
    recency, _ = concept_stats(train, decay=decay)
    flat, _ = concept_stats(train, decay=1.0)
    rankings = {
        FORECAST: _full(rank_by_weight(recency), concepts),
        NO_RECENCY: _full(rank_by_weight(flat), concepts),
        FREQUENCY: _full(rank_by_frequency(flat), concepts),
    }
    result = {method: {k: ranking_metrics(ranking, gains, k) for k in KS} for method, ranking in rankings.items()}
    result[UNIFORM] = {k: uniform_metrics(concepts, gains, k) for k in KS}
    result["_relevant"] = sum(1 for g in gains.values() if g > 0)
    result["_top"] = rankings[FORECAST][:5]
    return result


def _mean(results: list[dict]) -> dict:
    out = {}
    for method in METHODS:
        out[method] = {k: {m: sum(r[method][k][m] for r in results) / len(results) for m in ("precision", "recall",
                                                                                             "ndcg")}
                       for k in KS}
    return out


def evaluate_papers(papers: list[PaperData], concepts: list, *, decay: float) -> dict:
    """Leave-latest-out and rolling results over ``papers`` (oldest first)."""
    papers = [p for p in papers if p.questions]
    if len(papers) < 2:
        return {"papers": len(papers), "latest": None, "rolling": None, "splits": 0}
    latest = evaluate_split(papers[:-1], papers[-1], concepts, decay=decay)
    rolling = [evaluate_split(papers[:i], papers[i], concepts, decay=decay) for i in range(2, len(papers))]
    return {
        "papers": len(papers),
        "latest": latest,
        "rolling": _mean(rolling) if rolling else None,
        "splits": len(rolling),
    }


# ---------------------------------------------------------------------------
# The model split, cached
# ---------------------------------------------------------------------------
class PendingModelOutput(Exception):
    """No cached model output for a prompt and no model to ask."""


class CachedClient:
    """Answers ``generate_structured`` from the cache, else from the real client (and stores it)."""

    def __init__(self, path: Path = CACHE_PATH, client=None, allow_calls: bool = False):
        self.path = Path(path)
        self.cache = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.client = client
        self.allow_calls = allow_calls
        self.use_fallback = False
        self.active_model = ""
        self.calls = 0
        self.misses = 0

    @staticmethod
    def key(prompt: str) -> str:
        return hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    def generate_structured(self, prompt: str, *, pydantic_model, **kwargs):
        key = self.key(prompt)
        if key in self.cache:
            entry = self.cache[key]
            self.active_model = entry.get("model", "")
            return pydantic_model.model_validate(entry["output"])
        if self.allow_calls and self.client is None:
            from apps.ai_engine.gemini_client import GeminiClient

            self.client = GeminiClient()
        if not self.allow_calls or getattr(self.client, "use_fallback", False):
            self.misses += 1
            raise PendingModelOutput(key)
        output = self.client.generate_structured(prompt, pydantic_model=pydantic_model, **kwargs)
        if getattr(self.client, "use_fallback", False):
            self.misses += 1
            raise PendingModelOutput(key)
        self.calls += 1
        self.active_model = str(getattr(self.client, "active_model", "") or "")
        self.cache[key] = {"model": self.active_model, "output": output.model_dump()}
        self.path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")
        return output


# ---------------------------------------------------------------------------
# Building the evaluation courses
# ---------------------------------------------------------------------------
@dataclass
class PaperSource:
    label: str
    year: int
    term: str
    text: str
    gold: tuple[int, float] | None = None


@dataclass
class CourseResult:
    code: str
    name: str
    concepts: int
    papers: list[dict] = field(default_factory=list)  # segmentation rows
    linked_share: float = 0.0  # share of the questions linked to a concept
    unlinked_marks: float = 0.0  # mean share of a paper's marks on unlinked questions
    heuristic: dict | None = None
    llm: dict | None = None
    llm_pending: int = 0
    llm_methods: list = field(default_factory=list)  # the segmenter that won per paper ("llm" or "heuristic")
    sweep: dict = field(default_factory=dict)  # recency decay -> results (heuristic split)
    names: dict = field(default_factory=dict)  # concept id -> name


def _extract(payload: bytes, file_type: str) -> str:
    from apps.ai_engine.extractors import extract_text

    fd, path = tempfile.mkstemp(suffix=f".{file_type}")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        return "\n".join(text for _n, text in extract_text(path, file_type))
    finally:
        os.unlink(path)


def showcase_sources() -> tuple[list, list[PaperSource]]:
    from .showcase import MATERIALS, extracted_pages
    from .showcase.past_papers import PAST_PAPERS, paper_bytes

    material = [(m.title, extracted_pages(m), m.file_type) for m in MATERIALS]
    papers = [PaperSource(s.filename, s.year, s.term, _extract(paper_bytes(s), s.file_type), SHOWCASE_GOLD.get(s.year))
              for s in PAST_PAPERS]
    return material, papers


def corpus_sources() -> tuple[list, list[PaperSource]]:
    from apps.ai_engine.extractors import extract_text

    material = [(path.stem, extract_text(str(path), "txt"), "txt") for path in sorted(CORPUS_DIR.glob("*.txt"))]
    manifest = json.loads((EVAL_DIR / "papers.json").read_text(encoding="utf-8"))
    papers = [PaperSource(item["file"], item["year"], item["term"],
                          _extract((EVAL_DIR / item["file"]).read_bytes(), "txt"), (item["questions"], item["marks"]))
              for item in manifest["papers"]]
    return material, papers


def _course(user, code: str, title: str, material) -> object:
    from apps.courses.models import Course
    from apps.documents.models import Chunk, Document, DocumentPage
    from apps.documents.services import chunk_document

    from .extraction import build_concept_map

    course = Course.objects.create(owner=user, code=code, title=title)
    for doc_title, pages, file_type in material:
        document = Document.objects.create(owner=user, course=course, title=doc_title,
                                           original_filename=f"{doc_title}.{file_type}", file_type=file_type,
                                           status=Document.Status.READY, page_count=len(pages))
        DocumentPage.objects.bulk_create([DocumentPage(document=document, page_number=n, text=t, char_count=len(t))
                                          for n, t in pages])
        Chunk.objects.bulk_create([
            Chunk(document=document, owner=user, course=course, index=c.index, text=c.text, page_number=c.page_number,
                  char_start=c.char_start, char_end=c.char_end)
            for c in chunk_document(pages)])
    build_concept_map(course)
    return course


def _process(user, course, sources: list[PaperSource], *, client=None, use_llm: bool = False) -> list:
    """Create and process the papers; returns the ready ones, oldest first."""
    from .models import PastPaper
    from .papers import process_paper

    ready = []
    for source in sorted(sources, key=lambda s: s.year):
        paper = PastPaper.objects.create(owner=user, course=course, year=source.year, term=source.term,
                                         original_filename=source.label, file_type="txt", text=source.text)
        paper = process_paper(paper, client=client, use_llm=use_llm)
        if paper.status == PastPaper.Status.READY:
            ready.append(paper)
    return ready


def evaluate_course(code: str, name: str, material, sources: list[PaperSource], *, decay: float,
                    llm_client: CachedClient | None = None) -> CourseResult:
    """Build the course and its papers in a rolled-back transaction and evaluate them."""
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from django.test.utils import override_settings
    from django.utils import timezone

    from .models import Concept, PastPaper, PastQuestion

    class _Rollback(Exception):
        pass

    result = CourseResult(code=code, name=name, concepts=0)
    try:
        with transaction.atomic(), override_settings(LEARNER_LLM_EXTRACTION=False, LEARNER_BUILD_IN_THREAD=False):
            stamp = f"{timezone.now():%H%M%S%f}"
            user = get_user_model().objects.create_user(f"forecast-eval-{stamp}", f"forecast-eval-{stamp}@example.invalid")
            course = _course(user, code, name, material)
            concepts = list(Concept.objects.filter(course=course).order_by("order", "pk"))
            result.concepts = len(concepts)
            result.names = {c.pk: c.name for c in concepts}
            order = [c.pk for c in concepts]
            ready = _process(user, course, sources, use_llm=False)
            by_year = {s.year: s for s in sources}
            questions = PastQuestion.objects.filter(paper__in=ready).prefetch_related("concept_links")
            linked = [q for q in questions if q.concept_links.all()]
            result.linked_share = len(linked) / max(1, len(questions))
            data = paper_data(ready)
            unlinked = []
            for paper, item in zip(ready, data):
                stats, lost = concept_stats([item], decay=1.0)
                unlinked.append(lost["weight"])
                gold = by_year[paper.year].gold
                result.papers.append({"label": paper.label, "file": by_year[paper.year].label,
                                      "questions": paper.question_count, "marks": paper.total_marks,
                                      "full_marks": paper.full_marks, "gold": gold})
            result.unlinked_marks = sum(unlinked) / max(1, len(unlinked))
            result.heuristic = evaluate_papers(data, order, decay=decay)
            result.sweep = {d: evaluate_papers(data, order, decay=d) for d in SWEEP}
            if llm_client is not None:
                PastPaper.objects.filter(course=course).delete()
                misses = llm_client.misses
                ready = _process(user, course, sources, client=llm_client, use_llm=True)
                result.llm_pending = llm_client.misses - misses
                result.llm_methods = [p.segmenter for p in ready]
                if not result.llm_pending:
                    result.llm = evaluate_papers(paper_data(ready), order, decay=decay)
            raise _Rollback()
    except _Rollback:
        pass
    return result
