"""Cross-lingual retrieval evaluation (RQ3): Bangla and Banglish questions over English material.

Each question of ``evaluation/crosslingual_set.json`` is a Bangla (Bengali
script) or Banglish (Bangla in Latin letters) version of an in-scope English
question of ``evaluation/question_set.json``; that question's source document
and reference passage define the *gold* chunks - the chunks of the source
document that contain the reference passage.

Retrieval is measured as hit@1, hit@5 and MRR (reciprocal rank of the first
gold chunk in the top 10) for these query strategies:

* ``english``         - the original English question (the upper bound);
* ``none``            - the Bangla/Banglish question as it is;
* ``fallback``        - the fallback translation alone (no model);
* ``fallback_fusion`` - question + fallback translation, fused with RRF;
* ``llm``             - the model's translation alone;
* ``llm_fusion``      - question + model translation, fused (what the tutor does).

Retrieval is the tutor's own hybrid search (dense + BM25, RRF), run over a
scratch index of the corpus.  Model translations are cached in the repository
(``evaluation/crosslingual_translations.json``), so a run cut short by the
free model's daily quota resumes where it stopped and the numbers can be
reproduced without a model.  Answer-language correctness is measured on a few
live tutor answers (``--live-answers``), cached the same way.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .dev_provider import tokenize
from .evaluation import Material, load_questions
from .language import (
    Detection,
    Lexicon,
    QueryUnderstanding,
    detect_language,
    fallback_translate,
    llm_translate,
)

logger = logging.getLogger("studymate.ai")

EVAL_USER_ID = "crosslingual-user"
EVAL_COURSE_ID = "crosslingual-course"
#: Ranks looked at for MRR.
RANK_DEPTH = 10
#: Share of the reference passage's words a chunk must contain to be gold.
GOLD_COVERAGE = 0.5

MODES = ("english", "none", "fallback", "fallback_fusion", "llm", "llm_fusion")
MODE_LABELS = {
    "english": "English original (upper bound)",
    "none": "No translation",
    "fallback": "Fallback translation",
    "fallback_fusion": "Fallback translation + fusion",
    "llm": "LLM translation",
    "llm_fusion": "LLM translation + fusion",
}


@dataclass(frozen=True)
class CrossQuestion:
    id: str
    pairs: str
    language: str
    question: str
    english: str
    source: str
    reference: str
    key_points: tuple[str, ...]


def load_set(set_path: str | Path, questions_path: str | Path) -> list[CrossQuestion]:
    """The cross-lingual questions joined with the English questions they pair with."""
    data = json.loads(Path(set_path).read_text(encoding="utf-8"))
    english = {q.id: q for q in load_questions(questions_path)}
    items: list[CrossQuestion] = []
    for entry in data.get("questions", []):
        pair = english.get(entry["pairs"])
        if pair is None or pair.scope != "in":
            raise ValueError(f"{entry['id']} pairs with {entry['pairs']!r}, which is not an in-scope question.")
        if entry["language"] not in ("bn", "banglish"):
            raise ValueError(f"{entry['id']} has the unknown language {entry['language']!r}.")
        items.append(CrossQuestion(
            id=entry["id"], pairs=pair.id, language=entry["language"], question=entry["question"].strip(),
            english=pair.question, source=pair.source, reference=pair.reference, key_points=pair.key_points,
        ))
    return items


# ---------------------------------------------------------------------------
# Index and gold chunks
# ---------------------------------------------------------------------------
def material_chunks(material: Material, *, user_id: str = EVAL_USER_ID, course_id: str = EVAL_COURSE_ID) -> list[dict]:
    """The chunks of the material, exactly as :func:`.evaluation.build_index` writes them."""
    from apps.core.utils import stable_id

    from .chunking import chunk_document

    chunks: list[dict] = []
    for number, document in enumerate(material.documents, start=1):
        for chunk in chunk_document(document.pages):
            chunks.append({
                "id": stable_id(number, chunk.index, chunk.page_number, chunk.char_start),
                "document_id": str(number), "document_title": document.title, "file_type": "txt",
                "index": chunk.index, "page_number": chunk.page_number, "char_start": chunk.char_start,
                "owner_id": user_id, "course_id": course_id, "text": chunk.text,
            })
    return chunks


def build_indexes(material: Material, *, client, store) -> tuple[list[dict], object]:
    """Write the material's vectors into ``store`` and build its BM25 index."""
    from .bm25 import BM25Index
    from .evaluation import build_index

    build_index(material, client=client, store=store, user_id=EVAL_USER_ID, course_id=EVAL_COURSE_ID)
    chunks = material_chunks(material)
    index = BM25Index(EVAL_USER_ID, EVAL_COURSE_ID, chunks=[
        {**chunk, "document": {"id": chunk["document_id"], "title": chunk["document_title"], "file_type": "txt"}}
        for chunk in chunks
    ])
    return chunks, index


def gold_chunks(chunks: Sequence[dict], question: CrossQuestion) -> set[str]:
    """Chunks of the source document holding at least half of the reference passage (at least one)."""
    reference = set(tokenize(question.reference))
    scored = []
    for chunk in chunks:
        if chunk["document_title"] != question.source:
            continue
        words = set(tokenize(chunk["text"]))
        scored.append((len(reference & words) / max(1, len(reference)), chunk["id"]))
    if not scored:
        return set()
    gold = {cid for coverage, cid in scored if coverage >= GOLD_COVERAGE}
    gold.add(max(scored)[1])
    return gold


def first_hit(ranked_ids: Sequence[str], gold: set[str]) -> int | None:
    for rank, cid in enumerate(ranked_ids[:RANK_DEPTH], start=1):
        if cid in gold:
            return rank
    return None


def summarise(ranks: Sequence[int | None]) -> dict:
    n = len(ranks)
    if not n:
        return {"n": 0, "hit@1": None, "hit@5": None, "mrr": None}
    return {
        "n": n,
        "hit@1": round(sum(1 for r in ranks if r == 1) / n, 3),
        "hit@5": round(sum(1 for r in ranks if r is not None and r <= 5) / n, 3),
        "mrr": round(sum(1 / r for r in ranks if r) / n, 3),
    }


# ---------------------------------------------------------------------------
# Model translations (cached in the repository)
# ---------------------------------------------------------------------------
def load_cache(path) -> dict:
    if not path or not Path(path).exists():
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("items", {})
    except (OSError, ValueError):
        logger.warning("Ignoring an unreadable cache at %s", path)
        return {}


def save_cache(path, items: dict, *, description: str) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"description": description, "items": dict(sorted(items.items()))}
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def model_available(client) -> bool:
    """A real model would answer (not the local fallback, OpenRouter's breaker closed)."""
    return client is not None and not getattr(client, "use_fallback", True)


def llm_translations(questions, client, *, cache_path, max_calls: int, pause: float, out=None) -> dict[str, str]:
    """``{question id: English query}`` from the cache, asking the model for at most ``max_calls`` more."""
    items = load_cache(cache_path)
    calls = 0
    for question in questions:
        cached = items.get(question.id)
        if cached and cached.get("question") == question.question and cached.get("translation"):
            continue
        if calls >= max_calls or not model_available(client):
            continue
        if calls:
            time.sleep(pause)
        calls += 1
        client.last_provider = client.last_model = None
        translation = llm_translate(question.question, client)
        if translation:
            items[question.id] = {
                "question": question.question, "translation": translation,
                "model": str(getattr(client, "active_model", "") or ""),
            }
            save_cache(cache_path, items, description=_TRANSLATIONS_NOTE)
        elif out:
            out(f"  no translation for {question.id} (model unavailable or rate-limited)")
    return {qid: item["translation"] for qid, item in items.items() if item.get("translation")}


_TRANSLATIONS_NOTE = (
    "Model translations of evaluation/crosslingual_set.json, written by manage.py evaluate_crosslingual. "
    "Kept so the evaluation is reproducible without a model and resumes after a quota stop."
)
_ANSWERS_NOTE = (
    "Live tutor answers to a few questions of evaluation/crosslingual_set.json (answer-language "
    "correctness), written by manage.py evaluate_crosslingual --live-answers."
)


# ---------------------------------------------------------------------------
# The experiment
# ---------------------------------------------------------------------------
def _understanding(question: str, translated: str, method: str) -> QueryUnderstanding:
    return QueryUnderstanding(question, detect_language(question), translated, method)


def _english(text: str) -> QueryUnderstanding:
    return QueryUnderstanding(text, Detection("en"))


def run_retrieval(questions, *, rag, chunks, bm25, llm: dict[str, str]) -> dict:
    """Rank the corpus for every question under every strategy; metrics overall and per language."""
    lexicon = Lexicon(vocabulary=bm25.vocabulary)
    ranks: dict[str, list] = {mode: [] for mode in MODES}
    by_language: dict[str, dict[str, list]] = {lang: {mode: [] for mode in MODES} for lang in ("bn", "banglish")}
    details = []
    detected = 0
    for question in questions:
        gold = gold_chunks(chunks, question)
        detection = detect_language(question.question)
        detected += detection.language in ({"bn", "mixed"} if question.language == "bn" else {"banglish"})
        fallback = fallback_translate(question.question, lexicon)
        translated = llm.get(question.id, "")
        plans = {
            "english": _english(question.english),
            "none": _english(question.question),
            "fallback": _english(fallback or question.question),
            "fallback_fusion": _understanding(question.question, fallback, "fallback"),
        }
        if translated:
            plans["llm"] = _english(translated)
            plans["llm_fusion"] = _understanding(question.question, translated, "llm")
        row = {"id": question.id, "language": question.language, "detected": detection.language,
               "fallback": fallback, "llm": translated, "ranks": {}}
        for mode, understanding in plans.items():
            result = rag.search(understanding.question, user_id=EVAL_USER_ID, course_id=EVAL_COURSE_ID,
                                top_k=RANK_DEPTH, understanding=understanding)
            rank = first_hit([chunk.chunk_id for chunk in result.chunks], gold)
            ranks[mode].append(rank)
            by_language[question.language][mode].append(rank)
            row["ranks"][mode] = rank
        details.append(row)
    return {
        "questions": len(questions),
        "detection_accuracy": round(detected / max(1, len(questions)), 3),
        "llm_translations": sum(1 for q in questions if llm.get(q.id)),
        "overall": {mode: summarise(values) for mode, values in ranks.items()},
        "by_language": {
            lang: {mode: summarise(values) for mode, values in modes.items()} for lang, modes in by_language.items()
        },
        "details": details,
    }


def combine_runs(runs: list[dict]) -> dict:
    """Average the metrics of runs over fresh index builds; ``mrr_spread`` is the largest MRR range.

    The vector index (HNSW) orders candidates with equal scores differently
    from one build to the next, so a single run can be off by a few
    thousandths; the mean over several builds is reported.
    """
    first = runs[0]
    spread = 0.0

    def mean(path):
        nonlocal spread
        rows = [run for run in runs]
        for key in path:
            rows = [row[key] for row in rows]
        if not rows[0].get("n"):
            return rows[0]
        mrrs = [row["mrr"] for row in rows]
        spread = max(spread, max(mrrs) - min(mrrs))
        return {
            "n": rows[0]["n"],
            **{metric: round(sum(row[metric] for row in rows) / len(rows), 3) for metric in ("hit@1", "hit@5", "mrr")},
        }

    return {
        **first,
        "runs": len(runs),
        "overall": {mode: mean(("overall", mode)) for mode in MODES},
        "by_language": {lang: {mode: mean(("by_language", lang, mode)) for mode in MODES} for lang in ("bn", "banglish")},
        "mrr_spread": round(spread, 3),
    }


def _bengali_share(text: str) -> float:
    import re

    body = re.sub(r"\([^)]*\)|\[\d+\]", " ", text or "")
    bengali = sum(1 for char in body if "\u0980" <= char <= "\u09ff")
    latin = sum(1 for char in body if char.isascii() and char.isalpha())
    return bengali / max(1, bengali + latin)


def live_answers(questions, *, rag, client, count: int, cache_path, pause: float, out=None) -> dict:
    """Ask the tutor ``count`` questions (both languages) and check the answers are in Bangla.

    An answer counts as correct when most of its letters (outside brackets
    and citation markers) are Bengali script; it also has to keep a citation
    marker.  Answers are cached, so only new questions cost a model call.
    """
    from .language import answer_language

    items = load_cache(cache_path)
    picked = []
    for language in ("bn", "banglish"):
        picked += [q for q in questions if q.language == language][: (count + 1) // 2 if language == "bn" else count // 2]
    calls = 0
    for question in picked:
        cached = items.get(question.id)
        if cached and cached.get("question") == question.question:
            continue
        if not model_available(client):
            continue
        if calls:
            time.sleep(pause)
        calls += 1
        client.last_provider = client.last_model = None
        answer = rag.answer_question(question.question, user_id=EVAL_USER_ID, course_id=EVAL_COURSE_ID,
                                     language=answer_language(question.question, "auto"))
        if answer.status != "grounded" or getattr(client, "use_fallback", False):
            if out:
                out(f"  {question.id}: {answer.status} (not stored)")
            continue
        items[question.id] = {"question": question.question, "answer": answer.answer, "model": answer.model}
        save_cache(cache_path, items, description=_ANSWERS_NOTE)
    rows = []
    for question in picked:
        cached = items.get(question.id)
        if not cached:
            continue
        share = _bengali_share(cached["answer"])
        rows.append({
            "id": question.id, "language": question.language, "bengali_share": round(share, 2),
            "in_bangla": share >= 0.5, "cited": "[" in cached["answer"],
            "english_terms": "(" in cached["answer"], "model": cached.get("model", ""),
        })
    return {
        "asked": len(rows),
        "in_bangla": sum(r["in_bangla"] for r in rows),
        "cited": sum(r["cited"] for r in rows),
        "english_terms_in_brackets": sum(r["english_terms"] for r in rows),
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _pct(value) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _table(metrics: dict) -> list[str]:
    lines = ["| Strategy | n | hit@1 | hit@5 | MRR |", "|---|---:|---:|---:|---:|"]
    for mode in MODES:
        row = metrics.get(mode) or {}
        if not row.get("n"):
            lines.append(f"| {MODE_LABELS[mode]} | 0 | not run | not run | not run |")
            continue
        lines.append(
            f"| {MODE_LABELS[mode]} | {row['n']} | {_pct(row['hit@1'])} | {_pct(row['hit@5'])} | {row['mrr']:.3f} |"
        )
    return lines


def render_markdown(result: dict) -> str:
    retrieval = result["retrieval"]
    lines = [
        "# Cross-lingual retrieval (RQ3)",
        "",
        "Does query translation let a student ask in Bangla or Banglish and still find the right page of "
        "English course material?",
        "",
        f"- Run: {result['generated_at']} with `{result['command']}`",
        f"- Material: `{result['corpus']}` ({result['documents']} English documents, {result['chunks']} chunks).",
        f"- Questions: `{result['set']}` - {retrieval['questions']} questions "
        f"({result['counts']['bn']} Bangla script, {result['counts']['banglish']} Banglish), each paired with an "
        "English question of `evaluation/question_set.json`; the chunks of its source document that hold at "
        "least half of the reference passage are the gold chunks.",
        f"- Retrieval: the tutor's hybrid search (dense + BM25, reciprocal-rank fusion), top {RANK_DEPTH}; "
        f"embeddings: {result['provider']['embeddings']}.",
        f"- Model translations: {retrieval['llm_translations']} of {retrieval['questions']} questions "
        f"({result['provider']['text']}); cached in `{result['translations_cache']}`.",
        f"- Language detection on the set: {_pct(retrieval['detection_accuracy'])} correct "
        "(Bengali script detected as Bangla/mixed, Latin-script Banglish as Banglish).",
        f"- Every number is the mean over {retrieval.get('runs', 1)} fresh index builds (the vector index orders "
        f"tied candidates differently per build); the MRR of a strategy varied by at most "
        f"{retrieval.get('mrr_spread', 0.0):.3f} between builds.",
        "",
        "## Results (all questions)",
        "",
        *_table(retrieval["overall"]),
        "",
        "## By question language",
        "",
    ]
    for language, label in (("bn", "Bangla (Bengali script)"), ("banglish", "Banglish (Latin script)")):
        lines += [f"### {label}", "", *_table(retrieval["by_language"][language]), ""]
    live = result.get("live")
    lines += ["## Answer language (live tutor answers)", ""]
    if not retrieval["llm_translations"]:
        lines[lines.index("## Results (all questions)") + 1:lines.index("## Results (all questions)") + 1] = [
            "",
            "> The LLM rows need model translations, which were not available for this run (the free model's "
            "daily quota was used up). They are filled by running the command again with a model configured: "
            "every translation is cached in the repository, so a run stopped by the quota (50 free requests a "
            "day for 52 questions) resumes the next day.",
        ]
    if live and live["asked"]:
        lines += [
            f"{live['in_bangla']} of {live['asked']} answers were written in Bangla (most letters outside "
            f"brackets in Bengali script); {live['cited']} kept citation markers; "
            f"{live['english_terms_in_brackets']} gave English terms in brackets.",
            "",
            "| Question | Language | Bengali share | Bangla answer | Cited | Model |",
            "|---|---|---:|---|---|---|",
        ]
        for row in live["rows"]:
            lines.append(
                f"| {row['id']} | {row['language']} | {row['bengali_share']:.2f} | "
                f"{'yes' if row['in_bangla'] else 'no'} | {'yes' if row['cited'] else 'no'} | {row['model']} |"
            )
    else:
        lines.append(
            "Not measured in this run: no language model was available (the local fallback quotes the "
            "English material and cannot write Bangla). Run with `--live-answers 4` when the free model "
            "quota allows; answers are cached in `evaluation/crosslingual_answers.json`."
        )
    lines += [
        "",
        "## Method notes and threats to validity",
        "",
        "- The questions were written by the developers (natural student phrasing, Bangla script often "
        "mixing English terms as students do) before any retrieval run; the fallback lexicon is a general "
        "Bangla/Banglish academic word list. One change was made after the first run: common Bangla verbs "
        "(লাগে, পায়, থাকলে, ...) and Banglish function words (kokhon, bhalo, ...) were added to the stop "
        "lists, because a short verb had been spelling-matched to an English word ('lage' -> 'large'). "
        "First run: fallback MRR 0.769, fusion 0.745; this run's numbers are above. A stricter loanword "
        "rule (five letters or more) was tried and reverted: it lost short loanwords such as 'naive' and "
        "'search' (MRR 0.736).",
        "- The material is the project's evaluation corpus (RAG, information retrieval, Bayes, assessment), "
        "not the showcase biology slides; a different subject needs its own vocabulary, which the fallback "
        "takes from the course glossary and the material itself.",
        "- With the local embedder the dense retrieval is lexical too, so 'no translation' can only match "
        "English words inside a Bangla question; a multilingual embedding model would narrow the gap.",
        "- Model translations depend on the free model that served them (named in the cache).",
        "",
        "Reproduce: `" + result["command"] + "`",
        "",
    ]
    return "\n".join(lines)
