"""Self-checking tutor: verify an answer sentence by sentence.

After a tutor answer has been streamed (so the check never delays the first
token), every sentence of the answer is checked against the passages the
answer was written from:

1. :func:`split_claims` - the answer becomes claims (sentences) with their
   character offsets.  Lists, headings, citation markers ``[n]`` and the
   Bangla full stop ``।`` are handled; questions, headings and intro lines
   ("Here are the steps:") are kept as text but not checked.
2. :func:`evidence_pool` - the retrieved chunks become evidence sentences,
   each with its document and page.
3. :func:`rank_evidence` - candidate evidence per claim, from BM25 over the
   sentences plus embedding similarity at sentence level (plus a small bonus
   for the passage the answer itself cited).
4. A judge: one batched structured call to the language model
   (:func:`llm_judge`) with a deterministic fallback (:func:`lexical_judge`:
   key-term coverage, numbers, negation and opposite-term consistency).
5. The grounding score: the supported share of the checked claims, a
   partially supported claim counting half.

Strict mode (:func:`apply_strict_mode`) then rewrites the answer keeping only
supported content: the model regenerates it when one is available, otherwise
the unsupported sentences are dropped.
"""

from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from django.conf import settings

from .dev_provider import hash_embedding, tokenize
from .stemmer import stem

logger = logging.getLogger("studymate.ai")

VERSION = "v1"

SUPPORTED = "supported"
PARTIAL = "partial"
UNSUPPORTED = "unsupported"
CONTRADICTED = "contradicted"
VERDICTS = (SUPPORTED, PARTIAL, UNSUPPORTED, CONTRADICTED)
#: Verdicts that flag a sentence as not backed by the material.
FLAGGED = frozenset({UNSUPPORTED, CONTRADICTED})
VERDICT_WEIGHT = {SUPPORTED: 1.0, PARTIAL: 0.5, UNSUPPORTED: 0.0, CONTRADICTED: 0.0}

#: Evidence sentences shown to the LLM judge at most.
MAX_JUDGE_EVIDENCE = 45
#: Candidate evidence sentences kept per claim.
CANDIDATES_PER_CLAIM = 3

# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------
_CITATION_RE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")
_BOUNDARY_RE = re.compile(
    r"[.!?।]+[\"'’”)]*(?:\s*\[\d+(?:\s*[,–-]\s*\d+)*\])*(?=\s|$)"
)
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*•]|\d{1,3}[.)])\s+")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
_RULE_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_ABBREVIATIONS = frozenset({
    "e.g", "i.e", "etc", "vs", "dr", "mr", "mrs", "ms", "prof", "fig", "figs", "eq",
    "no", "approx", "cf", "al", "st", "jr", "sr", "p", "pp", "ch", "sec", "vol", "ca",
})
_META_RE = re.compile(
    r"^(i hope|hope this|let me know|feel free|great question|good question|in summary,? here|"
    r"here (is|are) (a|an|the|some)\b.*:$)",
    re.I,
)
_FALLBACK_PREFIX_RE = re.compile(r"^\s*\[Local fallback mode\]\s*", re.I)


@dataclass
class Claim:
    """One sentence of an answer."""

    index: int
    text: str
    start: int
    end: int
    citations: list[int] = field(default_factory=list)
    #: False for headings, questions, intro lines and fragments.
    checkable: bool = True


def _citations(text: str) -> list[int]:
    numbers: list[int] = []
    for group in _CITATION_RE.findall(text or ""):
        for part in re.split(r"\s*[,–-]\s*", group):
            if part.isdigit() and int(part) not in numbers:
                numbers.append(int(part))
    return numbers


def _bare(text: str) -> str:
    """A sentence without citation markers, the fallback prefix and list markup."""
    text = _FALLBACK_PREFIX_RE.sub("", text or "")
    text = _CITATION_RE.sub("", text)
    text = text.replace("**", "").replace("`", "")
    return " ".join(text.split())


#: Negation words are not content: they are compared separately (see
#: :func:`_negated`), so "X does not Y" still overlaps with "X does Y".
_NEGATION_TOKENS = frozenset({
    "not", "never", "cannot", "without", "neither", "nor", "none", "nothing", "unable",
    "isn", "aren", "wasn", "weren", "doesn", "don", "didn", "won", "can", "couldn",
    "shouldn", "wouldn", "hasn", "haven", "hadn", "নয়", "নয়", "নেই", "নাই",
})


def _conflate(term: str) -> str:
    """Fold the plural and final-e variants the light stemmer leaves apart
    (``release``/``releases``, ``enzyme``/``enzymes``)."""
    if len(term) > 4 and term.endswith("ies"):
        term = term[:-3] + "i"
    elif len(term) > 4 and term.endswith("es"):
        term = term[:-2]
    elif len(term) > 3 and term.endswith("s") and not term.endswith(("ss", "us", "is")):
        term = term[:-1]
    if len(term) > 4 and term.endswith("e"):
        term = term[:-1]
    return term


def terms(text: str) -> list[str]:
    """Stemmed content words (stop words, negations and very short words dropped)."""
    return [
        _conflate(stem(token))
        for token in tokenize(text or "")
        if token and token not in _NEGATION_TOKENS
    ]


def _is_abbreviation(text: str, position: int) -> bool:
    """Is the full stop at ``position`` part of an abbreviation or initial?"""
    if text[position] != ".":
        return False
    match = re.search(r"([A-Za-z]+(?:\.[A-Za-z]+)*)$", text[:position])
    if not match:
        return False
    word = match.group(1)
    if word.lower() in _ABBREVIATIONS:
        return True
    return len(word) == 1 and word.isupper()


def _sentence_spans(line: str, start: int = 0) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = start
    for match in _BOUNDARY_RE.finditer(line, start):
        if _is_abbreviation(line, match.start()):
            continue
        spans.append((cursor, match.end()))
        cursor = match.end()
    if line[cursor:].strip():
        spans.append((cursor, len(line)))
    trimmed: list[tuple[int, int]] = []
    for begin, end in spans:
        while begin < end and line[begin].isspace():
            begin += 1
        while end > begin and line[end - 1].isspace():
            end -= 1
        if end > begin:
            trimmed.append((begin, end))
    return trimmed


def _is_checkable(text: str) -> bool:
    bare = _bare(text)
    if not bare:
        return False
    if bare.endswith(("?", ":", "？")):
        return False
    if bare.startswith("(") and bare.endswith(")"):
        return False  # a source note such as "(Notes · Page 3)"
    if _META_RE.match(bare):
        return False
    return len(terms(bare)) >= 2


def _is_title_line(text: str, line: str, listed: bool) -> bool:
    """A line that only names a topic: wholly bold, or a short line with no
    sentence punctuation that is not a list item ("How RAG helps")."""
    stripped = line.strip()
    if stripped.startswith("**") and stripped.rstrip(":").endswith("**") and stripped.count("**") == 2:
        return True
    bare = _bare(text)
    return (
        not listed
        and not _citations(text)  # "Vector databases store embeddings [1]" is a claim
        and text.strip() == stripped
        and not bare.endswith((".", "!", "?", "।", ";"))
        and len(bare.split()) <= 10
    )


def split_claims(answer: str) -> list[Claim]:
    """Split an answer into sentences, with offsets into ``answer``.

    A sentence never crosses a line, so list items and paragraphs map onto
    the same lines the chat renders.
    """
    claims: list[Claim] = []
    offset = 0
    for line in (answer or "").splitlines(keepends=True):
        line_start = offset
        offset += len(line)
        body = line.rstrip("\r\n")
        if not body.strip() or _RULE_RE.match(body):
            continue
        heading = _HEADING_RE.match(body)
        marker = None if heading else _LIST_MARKER_RE.match(body)
        content_start = heading.end() if heading else (marker.end() if marker else 0)
        content = body[content_start:]
        for begin, end in _sentence_spans(body, content_start):
            text = body[begin:end]
            claims.append(
                Claim(
                    index=len(claims),
                    text=text,
                    start=line_start + begin,
                    end=line_start + end,
                    citations=_citations(text),
                    checkable=(
                        not heading
                        and not _is_title_line(text, content, listed=marker is not None)
                        and _is_checkable(text)
                    ),
                )
            )
    return claims


def split_sentences(text: str) -> list[str]:
    """Sentences of a passage of material (hard line breaks inside a
    paragraph are joined first, as PDF text breaks lines mid-sentence)."""
    joined = re.sub(r"(?<!\n)\n(?!\n|\s*(?:[-*•>]|\d{1,3}[.)])\s)", " ", text or "")
    sentences: list[str] = []
    for line in joined.splitlines():
        line = re.sub(r"^\s*>\s?", "", line)
        for begin, end in _sentence_spans(line):
            sentence = line[begin:end].strip()
            if len(sentence) > 400:
                words = sentence.split()
                for i in range(0, len(words), 45):
                    sentences.append(" ".join(words[i : i + 45]))
            elif sentence:
                sentences.append(sentence)
    return sentences


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------
@dataclass
class Evidence:
    """A sentence of the retrieved material."""

    id: str
    text: str
    passage: int
    document_id: str
    document_title: str
    page_number: int
    page_label: str

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "passage": self.passage,
            "document_id": self.document_id,
            "document_title": self.document_title,
            "page_number": self.page_number,
            "page_label": self.page_label,
        }


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def evidence_pool(chunks: Iterable[Any], limit: int = 240) -> list[Evidence]:
    """Evidence sentences from retrieved chunks (objects or dicts)."""
    pool: list[Evidence] = []
    for passage, chunk in enumerate(chunks or [], start=1):
        for sentence in split_sentences(str(_field(chunk, "text", "") or "")):
            if len(terms(sentence)) < 2:
                continue
            pool.append(
                Evidence(
                    id=f"E{len(pool) + 1}",
                    text=sentence,
                    passage=passage,
                    document_id=str(_field(chunk, "document_id", "") or ""),
                    document_title=str(_field(chunk, "document_title", "") or ""),
                    page_number=int(_field(chunk, "page_number", 1) or 1),
                    page_label=str(_field(chunk, "page_label", "Page") or "Page"),
                )
            )
            if len(pool) >= limit:
                return pool
    return pool


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


def local_embedder(texts: Sequence[str]) -> list[list[float]]:
    return [hash_embedding(text) for text in texts]


def client_embedder(client) -> Callable[[Sequence[str]], list[list[float]]]:
    """Gemini embeddings when the client has them (one batched call), else local."""
    if client is None or getattr(client, "embeddings_use_fallback", True):
        return local_embedder

    def _embed(texts: Sequence[str]) -> list[list[float]]:
        try:
            return client.embed(list(texts))
        except Exception as exc:  # noqa: BLE001 - verification must not fail on embeddings
            logger.warning("Verification embeddings failed, using local vectors: %s", exc)
            return local_embedder(texts)

    return _embed


def rank_evidence(
    claims: Sequence[Claim],
    pool: Sequence[Evidence],
    embedder: Callable[[Sequence[str]], list[list[float]]] | None = None,
    k: int = CANDIDATES_PER_CLAIM,
) -> dict[int, list[Evidence]]:
    """The best ``k`` evidence sentences for each claim.

    Score = 0.55 x normalised BM25 + 0.35 x cosine similarity + 0.10 if the
    sentence is in a passage the claim cites.
    """
    if not claims or not pool:
        return {claim.index: [] for claim in claims}
    corpus = [terms(item.text) for item in pool]
    bm25 = None
    if any(corpus):
        from rank_bm25 import BM25Okapi

        bm25 = BM25Okapi([doc or ["_"] for doc in corpus])
    embedder = embedder or local_embedder
    texts = [_bare(claim.text) for claim in claims] + [item.text for item in pool]
    try:
        vectors = embedder(texts)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Verification embeddings failed: %s", exc)
        vectors = local_embedder(texts)
    claim_vectors, pool_vectors = vectors[: len(claims)], vectors[len(claims) :]

    ranked: dict[int, list[Evidence]] = {}
    for position, claim in enumerate(claims):
        query = terms(_bare(claim.text))
        raw = list(bm25.get_scores(query)) if (bm25 is not None and query) else [0.0] * len(pool)
        top = max(raw) if raw else 0.0
        scored = []
        for j, item in enumerate(pool):
            lexical = (raw[j] / top) if top > 0 else 0.0
            dense = max(0.0, _cosine(claim_vectors[position], pool_vectors[j]))
            bonus = 0.10 if item.passage in claim.citations else 0.0
            scored.append((0.55 * max(0.0, lexical) + 0.35 * dense + bonus, -j, item))
        scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
        ranked[claim.index] = [item for score, _j, item in scored[:k] if score > 0] or (
            [pool[j] for j in range(len(pool)) if pool[j].passage in claim.citations][:k]
        )
    return ranked


# ---------------------------------------------------------------------------
# Deterministic judge
# ---------------------------------------------------------------------------
#: A number, with optional thousands separators; Bangla suffixes such as
#: "৩টি" may follow it, so only ASCII word characters end the match early.
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![A-Za-z0-9_])"
)
_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_NEGATIONS = frozenset({
    "not", "no", "never", "cannot", "can't", "dont", "don't", "doesn't", "doesnt", "isn't",
    "isnt", "aren't", "arent", "wasn't", "weren't", "won't", "without", "neither", "nor",
    "none", "nothing", "unable", "lacks", "lack", "না", "নয়", "নয়", "নেই", "নাই", "নি",
})
_OPPOSITES = [
    ("increas", "decreas"), ("rise", "fall"), ("higher", "lower"), ("larger", "smaller"),
    ("bigger", "smaller"), ("more", "fewer"), ("absorb", "reflect"), ("absorb", "releas"),
    ("gain", "lose"), ("insid", "outsid"), ("befor", "after"), ("maximum", "minimum"),
    ("posit", "neg"), ("true", "fals"), ("alwai", "never"), ("accept", "reject"),
    ("input", "output"), ("oxid", "reduc"), ("aerob", "anaerob"), ("add", "remov"),
    ("produc", "consum"), ("strong", "weak"), ("fast", "slow"), ("high", "low"),
    ("first", "last"), ("major", "minor"), ("intern", "extern"), ("inner", "outer"),
    # Generic antonyms (stems as :func:`terms` produces them).
    ("largest", "smallest"), ("highest", "lowest"), ("better", "wors"), ("best", "worst"),
    ("easier", "harder"), ("rare", "common"), ("rare", "frequent"), ("good", "bad"),
    ("rais", "lower"), ("improv", "reduc"), ("most", "least"),
]
_BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def _numbers(text: str) -> set[str]:
    values = set()
    for raw in _NUMBER_RE.findall((text or "").translate(_BENGALI_DIGITS)):
        value = raw.replace(",", "")
        try:
            number = float(value)
        except ValueError:
            continue
        values.add(f"{number:g}")
    return values


def _negated(text: str) -> bool:
    words = re.findall(r"[\w'’]+", (text or "").lower().replace("’", "'"))
    return any(word in _NEGATIONS or word.endswith("n't") for word in words)


def _opposite(claim_terms: set[str], evidence_terms: set[str]) -> bool:
    for left, right in _OPPOSITES:
        for a, b in ((left, right), (right, left)):
            if a in claim_terms and b in evidence_terms and a not in evidence_terms and b not in claim_terms:
                return True
    return False


def _mostly_bengali(text: str) -> bool:
    bengali = len(_BENGALI_RE.findall(text or ""))
    latin = len(_LATIN_RE.findall(text or ""))
    return bengali > latin


def _key_terms(claim_text: str, claim_terms: set[str]) -> set[str]:
    keys = {term for term in claim_terms if len(term) >= 7 or any(ch.isdigit() for ch in term)}
    for word in re.findall(r"\b[A-Z][A-Za-z]{2,}\b", _bare(claim_text))[1:]:
        keys.add(stem(word.lower()))
    return keys & claim_terms


def lexical_judge(claim_text: str, candidates: Sequence[Evidence]) -> dict:
    """Judge one claim against its candidate evidence without a model.

    Returns ``{verdict, evidence, reason_code, coverage}``; ``verdict`` is
    ``None`` when the claim cannot be judged lexically (a Bangla sentence
    against English material).
    """
    bare = _bare(claim_text)
    claim_terms = set(terms(bare))
    if not claim_terms:
        return {"verdict": None, "evidence": None, "reason_code": "not_checkable", "coverage": 0.0}
    if not candidates:
        return {"verdict": UNSUPPORTED, "evidence": None, "reason_code": "not_found", "coverage": 0.0}
    if _mostly_bengali(bare) and not any(_mostly_bengali(item.text) for item in candidates):
        return {"verdict": None, "evidence": candidates[0], "reason_code": "cross_language", "coverage": 0.0}

    scored = []
    for item in candidates:
        item_terms = set(terms(item.text))
        scored.append((len(claim_terms & item_terms) / len(claim_terms), item, item_terms))
    scored.sort(key=lambda row: row[0], reverse=True)
    coverage, best, best_terms = scored[0]
    union_terms = set().union(*(row[2] for row in scored[:2]))
    union_coverage = len(claim_terms & union_terms) / len(claim_terms)
    keys = _key_terms(claim_text, claim_terms)
    key_coverage = (len(keys & best_terms) / len(keys)) if keys else 1.0

    result = {"evidence": best, "coverage": round(coverage, 3)}
    if coverage >= 0.5:
        claim_numbers, evidence_numbers = _numbers(bare), _numbers(best.text)
        if claim_numbers and evidence_numbers and not (claim_numbers & evidence_numbers):
            return {**result, "verdict": CONTRADICTED, "reason_code": "number_mismatch"}
        if coverage >= 0.6 and _negated(bare) != _negated(best.text):
            return {**result, "verdict": CONTRADICTED, "reason_code": "negation_mismatch"}
        if _opposite(claim_terms, best_terms):
            return {**result, "verdict": CONTRADICTED, "reason_code": "opposite_term"}
    if coverage >= 0.75 and key_coverage >= 0.6:
        claim_numbers = _numbers(bare)
        if claim_numbers and not (claim_numbers <= _numbers(" ".join(row[1].text for row in scored[:2]))):
            return {**result, "verdict": PARTIAL, "reason_code": "number_missing"}
        return {**result, "verdict": SUPPORTED, "reason_code": "covered"}
    if coverage >= 0.45 or union_coverage >= 0.7:
        return {**result, "verdict": PARTIAL, "reason_code": "partly_covered"}
    return {**result, "verdict": UNSUPPORTED, "reason_code": "not_found"}


# ---------------------------------------------------------------------------
# LLM judge
# ---------------------------------------------------------------------------
def _judge_evidence(claims: Sequence[Claim], pool: Sequence[Evidence], ranked: dict) -> list[Evidence]:
    """The evidence shown to the judge: all of it when small, else the
    candidates of every claim plus the passages the claims cite."""
    if len(pool) <= MAX_JUDGE_EVIDENCE:
        return list(pool)
    chosen: dict[str, Evidence] = {}
    for claim in claims:
        for item in ranked.get(claim.index, []):
            chosen.setdefault(item.id, item)
    cited = {number for claim in claims for number in claim.citations}
    for item in pool:
        if len(chosen) >= MAX_JUDGE_EVIDENCE:
            break
        if item.passage in cited:
            chosen.setdefault(item.id, item)
    ordered = [item for item in pool if item.id in chosen]
    return ordered[:MAX_JUDGE_EVIDENCE]


_EVIDENCE_ID_RE = re.compile(
    r"\(?\bE\d+\b(?:\s*(?:,|/|&|and|or|ও|এবং|বা)\s*\bE\d+\b)*\)?[\s:,-]*", re.I
)


def _readable_reason(reason: str) -> str:
    """The judge's reason without evidence ids ("E5 states it" -> "States it"):
    the ids mean nothing to the student."""
    text = " ".join(_EVIDENCE_ID_RE.sub(" ", reason or "").split()).lstrip(" ,.;:-").rstrip(" ,;:-")
    return (text[:1].upper() + text[1:]) if text else ""


def llm_judge(client, claims: Sequence[Claim], pool: Sequence[Evidence], ranked: dict) -> dict[int, dict]:
    """Judge every claim in ONE structured call.

    Returns ``{claim index: {verdict, evidence_id, reason}}`` for the claims
    the model judged; raises on failure (the caller falls back).
    """
    from .prompts import (
        VERIFY_PROMPT,
        VERIFY_SYSTEM,
        material_markers,
        new_nonce,
        sanitize_injected_text,
        strip_delimiters,
    )
    from .schemas import VerificationOutput

    evidence = _judge_evidence(claims, pool, ranked)
    nonce = new_nonce()
    material_open, material_close = material_markers(nonce)

    def clean(text: str, limit: int) -> str:
        return " ".join(strip_delimiters(sanitize_injected_text(text, max_length=limit)).split())

    evidence_lines = "\n".join(
        f"{item.id} ({clean(item.document_title, 80)}, {item.page_label} {item.page_number}): {clean(item.text, 320)}"
        for item in evidence
    )
    claim_lines = "\n".join(
        f"{number}. {clean(_bare(claim.text), 400)}" for number, claim in enumerate(claims, start=1)
    )
    prompt = VERIFY_PROMPT.format(
        material_open=material_open,
        material_close=material_close,
        evidence=evidence_lines,
        claims=claim_lines,
    )
    output = client.generate_structured(
        prompt,
        pydantic_model=VerificationOutput,
        system_instruction=VERIFY_SYSTEM,
        temperature=0.0,
        # Room for every verdict, and for the reasoning some free models
        # spend tokens on before they answer (too little = an empty answer).
        max_output_tokens=min(8192, 2048 + 160 * len(claims)),
        max_repairs=1,
    )
    if getattr(client, "use_fallback", False):
        raise ValueError("The judge fell back to the local provider.")
    results: dict[int, dict] = {}
    for judgement in output.verdicts:
        position = judgement.claim - 1
        if 0 <= position < len(claims) and claims[position].index not in results:
            results[claims[position].index] = {
                "verdict": judgement.verdict,
                "evidence_id": judgement.evidence,
                "reason": _readable_reason(judgement.reason),
            }
    return results


# ---------------------------------------------------------------------------
# The whole check
# ---------------------------------------------------------------------------
def grounding_score(claims: Iterable[dict]) -> float | None:
    """Supported share of the checked claims (partial = 0.5); None if none."""
    weights = [VERDICT_WEIGHT[c["verdict"]] for c in claims if c.get("verdict") in VERDICT_WEIGHT]
    if not weights:
        return None
    return round(sum(weights) / len(weights), 3)


def _summary(claims: list[dict]) -> dict:
    counts = {verdict: 0 for verdict in VERDICTS}
    for claim in claims:
        if claim.get("verdict") in counts:
            counts[claim["verdict"]] += 1
    return {
        "score": grounding_score(claims),
        "counts": counts,
        "checked": sum(counts.values()),
        "flagged": counts[UNSUPPORTED] + counts[CONTRADICTED],
    }


def verify_answer(
    answer: str,
    chunks: Iterable[Any],
    *,
    client=None,
    use_llm: bool | None = None,
    max_claims: int | None = None,
    embedder: Callable[[Sequence[str]], list[list[float]]] | None = None,
) -> dict:
    """Check every sentence of ``answer`` against ``chunks``.

    Returns a JSON-serialisable report (stored in ``Message.metadata``)::

        {"version", "judge": "llm"|"lexical"|"mixed", "model", "score",
         "counts", "checked", "flagged", "latency_ms",
         "claims": [{"i", "text", "start", "end", "checkable", "verdict",
                     "evidence": {...}|None, "reason", "reason_code", "judge"}]}
    """
    started = time.perf_counter()
    use_llm = getattr(settings, "TUTOR_VERIFY_LLM_JUDGE", True) if use_llm is None else use_llm
    max_claims = max_claims or getattr(settings, "TUTOR_VERIFY_MAX_CLAIMS", 14)

    claims = split_claims(answer)
    pool = evidence_pool(list(chunks or []))
    checkable = [claim for claim in claims if claim.checkable]
    to_check, overflow = checkable[:max_claims], {claim.index for claim in checkable[max_claims:]}

    if use_llm and client is None:
        from .gemini_client import GeminiClient

        client = GeminiClient()
    ranked = rank_evidence(to_check, pool, embedder or client_embedder(client))
    by_id = {item.id: item for item in pool}

    llm_results: dict[int, dict] = {}
    judge_model = ""
    if use_llm and to_check and pool and client is not None and not client.use_fallback:
        try:
            llm_results = llm_judge(client, to_check, pool, ranked)
            judge_model = client.active_model
        except Exception as exc:  # noqa: BLE001 - any failure means: judge lexically
            logger.warning("LLM verification failed, using the deterministic judge: %s", exc)
            llm_results = {}

    rows: list[dict] = []
    judges: set[str] = set()
    for claim in claims:
        row = {
            "i": claim.index,
            "text": claim.text,
            "start": claim.start,
            "end": claim.end,
            "checkable": claim.checkable,
            "verdict": None,
            "evidence": None,
            "reason": "",
            "reason_code": "" if claim.checkable else "not_checkable",
            "judge": "",
        }
        if claim.checkable and claim.index in overflow:
            row["reason_code"] = "not_checked"
        elif claim.checkable and not pool:
            row.update(verdict=UNSUPPORTED, reason_code="no_material", judge="lexical")
            judges.add("lexical")
        elif claim.checkable:
            candidates = ranked.get(claim.index, [])
            judged = llm_results.get(claim.index)
            if judged:
                evidence = by_id.get(judged["evidence_id"] or "")
                if evidence is None and judged["verdict"] != UNSUPPORTED and candidates:
                    evidence = candidates[0]
                row.update(
                    verdict=judged["verdict"],
                    evidence=evidence.as_dict() if evidence else None,
                    reason=judged["reason"],
                    reason_code="llm",
                    judge="llm",
                )
                judges.add("llm")
            else:
                outcome = lexical_judge(claim.text, candidates)
                evidence = outcome["evidence"]
                row.update(
                    verdict=outcome["verdict"],
                    evidence=evidence.as_dict() if evidence else None,
                    reason_code=outcome["reason_code"],
                    judge="lexical" if outcome["verdict"] else "",
                )
                if outcome["verdict"]:
                    judges.add("lexical")
        rows.append(row)

    judge = "mixed" if len(judges) > 1 else (judges.pop() if judges else "lexical")
    return {
        "version": VERSION,
        "judge": judge,
        "model": judge_model if "llm" in judge else "lexical",
        **_summary(rows),
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "claims": rows,
    }


# ---------------------------------------------------------------------------
# Strict mode
# ---------------------------------------------------------------------------
def strict_filter(answer: str, report: dict) -> str:
    """``answer`` without its unsupported and contradicted sentences.

    List items and lines left empty are removed; intro lines ("Here are the
    steps:") whose list vanished go too.  Returns "" when nothing checked
    and supported is left.
    """
    flagged = sorted(
        (c for c in report.get("claims", []) if c.get("verdict") in FLAGGED),
        key=lambda c: c["start"],
    )
    if not flagged:
        return (answer or "").strip()
    pieces: list[str] = []
    cursor = 0
    for claim in flagged:
        pieces.append(answer[cursor : claim["start"]])
        cursor = claim["end"]
    pieces.append(answer[cursor:])
    lines = []
    for line in "".join(pieces).splitlines():
        stripped = line.strip()
        if _LIST_MARKER_RE.sub("", line).strip() == "" and stripped:
            continue  # a list marker with nothing left after it
        line = re.sub(r"[ \t]{2,}", " ", line).rstrip()
        # A sentence removed from the start of a line leaves its space behind.
        lines.append(re.sub(r"^[ \t]+(?=[^-*•\d\s])", "", line))
    # Drop intro lines (ending in ':') that are no longer followed by content.
    cleaned: list[str] = []
    for position, line in enumerate(lines):
        if line.strip().endswith(":"):
            following = next((l for l in lines[position + 1 :] if l.strip()), "")
            if not following or following.strip().endswith(":"):
                continue
        cleaned.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()
    kept = [c for c in split_claims(text) if c.checkable]
    return text if kept else ""


def carry_verdicts(text: str, report: dict) -> dict:
    """A report for ``text`` (a filtered answer) reusing the verdicts of
    ``report`` for the sentences that were kept."""
    old = {}
    for claim in report.get("claims", []):
        old.setdefault(claim["text"], []).append(claim)
    rows = []
    for claim in split_claims(text):
        previous = old.get(claim.text, [])
        source = previous.pop(0) if previous else None
        row = dict(source) if source else {
            "verdict": None, "evidence": None, "reason": "", "judge": "",
            "reason_code": "" if claim.checkable else "not_checkable",
        }
        row.update(i=claim.index, text=claim.text, start=claim.start, end=claim.end, checkable=claim.checkable)
        rows.append(row)
    return {**report, **_summary(rows), "claims": rows}


@dataclass
class StrictOutcome:
    """What strict mode did to an answer."""

    text: str
    report: dict
    #: ``regenerated`` (the model rewrote it), ``filtered`` (sentences were
    #: dropped), ``empty`` (nothing supported was left) or ``unchanged``.
    method: str
    removed: int = 0


def strict_regenerate(client, *, question: str, contexts: list[dict], report: dict, style: str, language: str) -> str:
    """Ask the model again, told which sentences the material did not support."""
    from .prompts import (
        STRICT_MODE_INSTRUCTION,
        build_tutor_prompt,
        build_tutor_system_prompt,
        new_nonce,
        sanitize_injected_text,
        strip_delimiters,
    )
    from .rag import NOT_FOUND_MARKER

    unsupported = "\n".join(
        "- " + " ".join(strip_delimiters(sanitize_injected_text(_bare(c["text"]), max_length=400)).split())
        for c in report.get("claims", [])
        if c.get("verdict") in FLAGGED
    )
    nonce = new_nonce()
    system = (
        build_tutor_system_prompt(style if style != "hint" else "simple", language, nonce=nonce)
        + "\n\n"
        + STRICT_MODE_INSTRUCTION.format(unsupported=unsupported or "- (none)")
    )
    prompt = build_tutor_prompt(question, contexts, NOT_FOUND_MARKER, nonce=nonce)
    return client.generate(prompt, system_instruction=system, temperature=0.0, max_output_tokens=2048).strip()


def apply_strict_mode(
    answer: str,
    report: dict,
    *,
    chunks: Sequence[Any],
    question: str,
    style: str = "simple",
    language: str = "en",
    client=None,
    use_llm: bool | None = None,
    recheck_with_llm: bool | None = None,
) -> StrictOutcome:
    """Keep only what the material supports.

    The rewrite is checked again before it is shown.  By default that second
    check uses the deterministic judge (``TUTOR_STRICT_RECHECK_LLM``): the
    rewrite was told which statements to leave out and stays close to the
    passages, and a second call to a free model can take a minute.

    With a model available the answer is regenerated under strict
    instructions, checked again, and any sentence still flagged is dropped;
    without one (or if regeneration fails) the flagged sentences are dropped
    from the original answer.
    """
    flagged = report.get("flagged", 0)
    if not flagged:
        return StrictOutcome(text=answer, report=report, method="unchanged")

    from .gemini_client import GeminiClient
    from .rag import NOT_FOUND_MARKER

    client = client or GeminiClient()
    if not client.use_fallback:
        contexts = [
            {
                "text": str(_field(chunk, "text", "") or ""),
                "document_title": _field(chunk, "document_title", ""),
                "page_label": _field(chunk, "page_label", "Page"),
                "page_number": _field(chunk, "page_number", 1),
            }
            for chunk in chunks
        ]
        try:
            rewritten = strict_regenerate(
                client, question=question, contexts=contexts, report=report,
                style=style, language=language,
            )
        except Exception as exc:  # noqa: BLE001 - fall back to dropping sentences
            logger.warning("Strict-mode regeneration failed, dropping sentences instead: %s", exc)
            rewritten = ""
        if rewritten and NOT_FOUND_MARKER not in rewritten.upper() and not client.use_fallback:
            if recheck_with_llm is None:
                recheck_with_llm = bool(getattr(settings, "TUTOR_STRICT_RECHECK_LLM", False))
            second = verify_answer(
                rewritten, chunks, client=client, use_llm=bool(use_llm is not False and recheck_with_llm),
            )
            kept = strict_filter(rewritten, second)
            if kept:
                final = carry_verdicts(kept, second)
                return StrictOutcome(text=kept, report=final, method="regenerated", removed=flagged)

    kept = strict_filter(answer, report)
    if not kept:
        return StrictOutcome(text="", report={**report, "claims": []}, method="empty", removed=flagged)
    return StrictOutcome(text=kept, report=carry_verdicts(kept, report), method="filtered", removed=flagged)


# ---------------------------------------------------------------------------
# The tutor's entry point
# ---------------------------------------------------------------------------
@dataclass
class TutorCheck:
    """The checked answer of one tutor turn."""

    #: The answer to store: the original, or strict mode's rewrite.
    content: str
    #: The report of :func:`verify_answer` for ``content`` (None: not checked).
    verification: dict | None = None
    #: What strict mode did: ``{"method", "removed", "original"}`` (None: nothing).
    strict: dict | None = None
    #: True when strict mode found nothing in the answer that the material supports.
    not_found: bool = False


def check_tutor_answer(
    answer: str,
    chunks: Sequence[Any],
    *,
    question: str,
    style: str = "simple",
    language: str = "en",
    strict: bool = False,
    client=None,
) -> TutorCheck:
    """Verify a finished tutor answer and apply the chat's strict mode.

    Never raises: a failure of the checker leaves the answer as it was,
    unverified.  Hint-mode answers (guiding questions, not claims) are not
    checked.
    """
    if not getattr(settings, "TUTOR_VERIFY_ENABLED", True) or style == "hint" or not (answer or "").strip():
        return TutorCheck(content=answer)
    try:
        report = verify_answer(answer, chunks, client=client)
        if not (strict and report.get("flagged")):
            return TutorCheck(content=answer, verification=report)
        outcome = apply_strict_mode(
            answer, report, chunks=chunks, question=question, style=style,
            language=language, client=client,
        )
    except Exception:  # noqa: BLE001 - the answer must survive a checker bug
        logger.exception("Verifying a tutor answer failed; it is stored unverified.")
        return TutorCheck(content=answer)
    info = {"method": outcome.method, "removed": outcome.removed, "original": answer}
    if outcome.method == "empty":
        return TutorCheck(content=answer, verification=report, strict=info, not_found=True)
    return TutorCheck(content=outcome.text, verification=outcome.report, strict=info)
