"""Building a course's concept map from its documents.

Per document, concepts (name, one-line definition, source page) and
prerequisite pairs are extracted by the language model when one is
configured, or by a deterministic heuristic otherwise; the result is cached
in ``DocumentExtraction``.  The course map merges the documents' concepts by
normalised name and aliases, keeps the most important ones, adds
prerequisite edges read from the material (cue phrases such as "builds on",
"requires", "is a type of"; definitions that use an earlier concept;
co-occurrence order), drops the weakest edge of every cycle and links the
course's questions and flashcards to the concepts.  Re-running it is
idempotent and keeps the concepts a student already has history on.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, Field, field_validator, model_validator

from .linking import link_items
from .models import Concept, ConceptEdge, ConceptMap, DocumentExtraction, MasteryEvent, Method
from .text import STOPWORDS, fold, normalize_key, singular, split_sentences

logger = logging.getLogger("studymate.learner")

# Edge weights by kind of evidence.
CUE_WEIGHT = 0.85
PART_OF_WEIGHT = 0.7
DEFINITION_WEIGHT = 0.5
COOCCURRENCE_BASE = 0.25
LLM_DEFAULT_WEIGHT = 0.7
MAX_GAP_WORDS = 6
MAX_COOCCURRENCE_PARENTS = 2


# ---------------------------------------------------------------------------
# LLM structured output
# ---------------------------------------------------------------------------
class ExtractedConcept(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    definition: str = ""
    page: int | None = None
    aliases: list[str] = Field(default_factory=list)

    @field_validator("definition")
    @classmethod
    def _short_definition(cls, value: str) -> str:
        return (value or "").strip()[:300]

    @field_validator("page", mode="before")
    @classmethod
    def _page(cls, value):
        try:
            return int(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None


class ExtractedPrerequisite(BaseModel):
    prerequisite: str
    dependent: str
    evidence: str = ""
    strength: float = LLM_DEFAULT_WEIGHT

    @field_validator("strength", mode="before")
    @classmethod
    def _clamp(cls, value):
        try:
            return min(1.0, max(0.1, float(value)))
        except (TypeError, ValueError):
            return LLM_DEFAULT_WEIGHT


class ConceptMapOutput(BaseModel):
    concepts: list[ExtractedConcept] = Field(default_factory=list)
    prerequisites: list[ExtractedPrerequisite] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, value):
        # Some free models answer with just the list of concepts.
        return {"concepts": value} if isinstance(value, list) else value


SYSTEM_INSTRUCTION = (
    "You build concept maps for students from their own course material. Use only the material given. "
    "Return JSON only."
)

PROMPT_TEMPLATE = """Read the course material below (page markers look like [Page 3]) and build its concept map.

1. "concepts": the {count} most important concepts a student must understand (technical terms, processes,
   methods; not people, dates or generic words). For each: "name" (as written in the material, 1-5 words),
   "definition" (one sentence, at most 25 words, taken from the material), "page" (where it is defined or
   first explained) and "aliases" (abbreviations or other names used in the material, may be empty).
2. "prerequisites": pairs where understanding "prerequisite" is needed to understand "dependent", both
   exactly as named in "concepts". Only include a pair the material supports, quote the supporting sentence
   in "evidence" and rate "strength" from 0.1 (weak) to 1.0 (essential). Never create a cycle.

<<<MATERIAL
{material}
MATERIAL>>>"""


def _client():
    from apps.ai_engine.gemini_client import GeminiClient

    return GeminiClient()


# ---------------------------------------------------------------------------
# Reading documents
# ---------------------------------------------------------------------------
@dataclass
class Sentence:
    text: str
    page: int | None
    index: int


_LINE_GLOSSARY_RE = re.compile(r"^\s*(?P<term>[A-Za-z][\w'\-/ ]{1,60}?)\s*(?::|\s[-\u2013\u2014]\s)\s*(?P<definition>\S.{8,})$")
_DEFINITION_RE = re.compile(
    r"^(?:the |an? )?(?P<term>[^\W\d_][\w'\-/ ]{0,60}?)(?:\s*\((?P<abbr>[A-Z][A-Za-z0-9\-]{1,10})\))?\s+"
    r"(?:is|are)\s+(?:(?:also |usually |often |simply |basically )?(?:an?|the|one|any|defined as|called|known as|"
    r"used to|responsible for|made of|composed of|considered|when|how|where|what))\b",
    re.IGNORECASE,
)
_REFERS_RE = re.compile(
    r"^(?:the |an? )?(?P<term>[^\W\d_][\w'\-/ ]{0,60}?)\s+(?:refers? to|is defined as|are defined as|means|describes)\b",
    re.IGNORECASE,
)
_ABBREVIATION_RE = re.compile(r"\((?P<abbr>[A-Z][A-Za-z0-9]{1,8})\)")
_BAD_FIRST_WORDS = frozenset(
    """this these that those it its they them their there here which what who whom whose such each every another
    our your my his her one both all some most many few also however thus therefore then so when where while
    if because although as since why how we you i he she figure table chapter section page slide example
    step part""".split()
)


def _clean_term(raw: str) -> str | None:
    term = re.sub(r"\s+", " ", raw or "").strip(" -/'")
    words = term.split()
    if not words or len(words) > 5 or len(term) < 2 or len(term) > 60:
        return None
    lowered = [w.lower() for w in words]
    if lowered[0] in _BAD_FIRST_WORDS or lowered[0] in ("the", "a", "an"):
        return None
    if all(w in STOPWORDS for w in lowered) or lowered[-1] in STOPWORDS:
        return None
    if len(words) > 1 and len(lowered[-1]) == 1:  # "student s" from a split possessive
        return None
    if any(ch.isdigit() for ch in term) and not re.search(r"[A-Za-z]{2}", term):
        return None
    return term


def _abbreviation_long_form(before: str, abbr: str) -> str | None:
    """Schwartz-Hearst style: the shortest preceding phrase whose letters spell ``abbr``."""
    words = re.findall(r"[\w'\-]+", before)[-(len(abbr) + 2):]
    letters = abbr.lower()
    for n in range(1, len(words) + 1):
        candidate = words[-n:]
        if candidate[0][:1].lower() != letters[0]:
            continue
        text = " ".join(candidate).lower()
        position = 0
        for ch in letters:
            position = text.find(ch, position)
            if position < 0:
                break
            position += 1
        else:
            return " ".join(candidate)
    return None


def document_passages(document) -> list[tuple[str, int | None]]:
    from apps.documents.models import Chunk, DocumentPage

    rows = list(Chunk.objects.filter(document=document).order_by("index").values_list("text", "page_number"))
    if not rows:
        rows = list(DocumentPage.objects.filter(document=document).order_by("page_number").values_list(
            "text", "page_number"))
    if not rows and document.summary:
        rows = [(document.summary, None)]
    return rows


def document_sentences(document) -> tuple[list[Sentence], list[tuple[str, int | None]]]:
    """De-duplicated sentences (chunks overlap) and the raw lines of each passage."""
    seen: set[str] = set()
    sentences: list[Sentence] = []
    lines: list[tuple[str, int | None]] = []
    for text, page in document_passages(document):
        for line in (text or "").splitlines():
            if line.strip():
                lines.append((line.strip(), page))
        for sentence in split_sentences(text):
            folded = fold(sentence)
            if folded in seen or len(sentence) < 3:
                continue
            seen.add(folded)
            sentences.append(Sentence(sentence[:600], page, len(sentences)))
    return sentences, lines


# ---------------------------------------------------------------------------
# Finding concept mentions in text
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-'\u2019][^\W_]+)*", re.UNICODE)


def tokenize(text: str) -> list[tuple[str, int, int]]:
    """``(singular folded token, start, end)`` of every word of ``text``."""
    return [(singular(fold(m.group(0))), m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]


class MentionFinder:
    """Finds non-overlapping concept mentions (longest phrase first)."""

    def __init__(self, phrases: dict[str, list[str]]):
        # phrases: canonical key -> list of keys/aliases
        self.by_first: dict[str, list[tuple[tuple[str, ...], str]]] = defaultdict(list)
        for key, variants in phrases.items():
            for variant in variants:
                tokens = tuple(singular(t) for t in variant.split())
                if tokens:
                    self.by_first[tokens[0]].append((tokens, key))
        for options in self.by_first.values():
            options.sort(key=lambda item: -len(item[0]))

    def find(self, text: str) -> list[tuple[str, int, int]]:
        """``(key, char_start, char_end)`` in order of appearance."""
        tokens = tokenize(text)
        found, i = [], 0
        while i < len(tokens):
            match = None
            for phrase, key in self.by_first.get(tokens[i][0], ()):
                n = len(phrase)
                if tuple(t[0] for t in tokens[i:i + n]) == phrase:
                    match = (key, tokens[i][1], tokens[i + n - 1][2], n)
                    break
            if match:
                found.append(match[:3])
                i += match[3]
            else:
                i += 1
        return found


# ---------------------------------------------------------------------------
# Prerequisite cues
# ---------------------------------------------------------------------------
# "X <cue> Y" means X depends on Y (edge Y -> X).
_DEPENDS_CUE = re.compile(
    r"\b(?:builds? (?:up )?on|built on|requires?|required|needs?|uses?|using|depends? on|depending on|relies on|"
    r"rely on|is based on|are based on|based on|extends?|assumes?|presupposes?|draws? on|"
    r"(?:is|are) (?:a |an )?(?:type|kind|form|special case|subtype|variant|example)s? of)\b"
)
# "X <cue> Y" means Y depends on X (edge X -> Y).
_ENABLES_CUE = re.compile(
    r"\b(?:(?:is|are) (?:needed|required|used|necessary|essential|important|a prerequisite|prerequisites) "
    r"(?:for|in|by|to|of)|enables?|underlies|underpins|precedes?|comes? before|leads? to|feeds? into|"
    r"(?:is|are) (?:the )?(?:basis|foundation) (?:of|for)|"
    r"(?:is|are) (?:the |a |an )?(?:first |second |third |final |last |main |key |initial |early |next )?"
    r"(?:stage|step|part|phase|component|building block|ingredient|input)s? (?:of|for|in|to))\b"
)
_LIST_GAP = re.compile(r"^\s*(?:,\s*)?(?:(?:and|or|as well as|plus)\s+)?(?:the\s+|an?\s+)?$", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[:;()\[\]\"]|\.\s|,\s*(?:which|while|whereas|but|it|they)\b")


def _gap_kind(gap: str) -> str | None:
    """'depends' / 'enables' when the text between two mentions states a dependency."""
    if _CLAUSE_BREAK.search(gap) or len(gap.split()) > MAX_GAP_WORDS:
        return None
    lowered = fold(gap)
    if _ENABLES_CUE.search(lowered):
        return "enables"
    if _DEPENDS_CUE.search(lowered):
        return "depends"
    return None


def _part_of(gap: str) -> bool:
    return bool(re.search(r"\b(?:stage|step|part|phase|component|type|kind|form)s?\b", fold(gap)))


def cue_edges(sentences: list[Sentence], finder: MentionFinder) -> dict[tuple[str, str], tuple[float, str]]:
    """Edges stated by cue phrases between adjacent mentions (and their lists)."""
    edges: dict[tuple[str, str], tuple[float, str]] = {}

    def add(prerequisite, dependent, weight, evidence):
        if prerequisite == dependent:
            return
        current = edges.get((prerequisite, dependent))
        if current is None or current[0] < weight:
            edges[(prerequisite, dependent)] = (weight, evidence)

    for sentence in sentences:
        mentions = finder.find(sentence.text)
        for i in range(len(mentions) - 1):
            x_key, _, x_end = mentions[i]
            y_key, y_start, _ = mentions[i + 1]
            gap = sentence.text[x_end:y_start]
            kind = _gap_kind(gap)
            if not kind:
                continue
            weight = PART_OF_WEIGHT if _part_of(gap) else CUE_WEIGHT
            listed = [y_key]
            j = i + 1
            while j + 1 < len(mentions) and _LIST_GAP.match(sentence.text[mentions[j][2]:mentions[j + 1][1]]):
                listed.append(mentions[j + 1][0])
                j += 1
            for other in listed:
                if kind == "depends":
                    add(other, x_key, weight, sentence.text)
                else:
                    add(x_key, other, weight, sentence.text)
    return edges


# ---------------------------------------------------------------------------
# Per-document extraction
# ---------------------------------------------------------------------------
def _first_mentions(sentences: list[Sentence], finder: MentionFinder) -> tuple[dict, Counter, dict]:
    first: dict[str, Sentence] = {}
    counts: Counter = Counter()
    spread: dict[str, set] = defaultdict(set)
    for sentence in sentences:
        for key, _, _ in finder.find(sentence.text):
            counts[key] += 1
            spread[key].add(sentence.page)
            first.setdefault(key, sentence)
    return first, counts, spread


def _key_term_names(document) -> list[str]:
    names = []
    for item in document.key_terms or []:
        if isinstance(item, dict):
            item = item.get("term") or item.get("name") or ""
        if isinstance(item, str) and _clean_term(item):
            names.append(_clean_term(item))
    return names


def heuristic_extract(document) -> dict:
    """Concepts of one document without a language model (deterministic)."""
    sentences, lines = document_sentences(document)
    candidates: dict[str, dict] = {}

    def candidate(name: str, *, score: float, definition: str = "", page=None, position: int = 10**6, alias=None):
        term = _clean_term(name)
        if not term:
            return None
        key = normalize_key(term)
        if not key or len(key) < 2:
            return None
        entry = candidates.setdefault(key, {
            "name": term, "key": key, "definition": "", "page": page, "aliases": [], "score": 0.0,
            "position": position,
        })
        entry["score"] += score
        if definition and not entry["definition"]:
            entry["definition"] = definition[:300]
            entry["page"] = page
        if position < entry["position"]:
            entry["position"] = position
        if alias:
            alias_key = normalize_key(alias)
            if alias_key and alias_key != key and alias_key not in entry["aliases"]:
                entry["aliases"].append(alias_key)
        return entry

    for name in _key_term_names(document):
        candidate(name, score=3.0)
    for sentence in sentences:
        for regex in (_DEFINITION_RE, _REFERS_RE):
            match = regex.match(sentence.text)
            if match:
                abbr = match.groupdict().get("abbr")
                entry = candidate(match.group("term"), score=3.0, definition=sentence.text, page=sentence.page,
                                  position=sentence.index, alias=abbr)
                if entry and abbr:
                    candidates.setdefault(normalize_key(abbr), None)
                    candidates.pop(normalize_key(abbr), None)
                break
        for match in _ABBREVIATION_RE.finditer(sentence.text):
            abbr = match.group("abbr")
            long_form = _abbreviation_long_form(sentence.text[:match.start()], abbr)
            if long_form and _clean_term(long_form):
                # The short form is how slides usually refer to it.
                entry = candidate(abbr, score=1.5, page=sentence.page, position=sentence.index, alias=long_form)
                long_key = normalize_key(long_form)
                if entry and long_key in candidates and long_key != entry["key"]:
                    merged = candidates.pop(long_key)
                    entry["score"] += merged["score"]
                    if not entry["definition"] and merged["definition"]:
                        entry["definition"], entry["page"] = merged["definition"], merged["page"]
    for line, page in lines:
        match = _LINE_GLOSSARY_RE.match(line)
        if match and len(line) < 300:
            candidate(match.group("term"), score=2.0, definition=line, page=page)
    _add_frequent_phrases(sentences, candidate)

    finder = MentionFinder({k: [k, *v["aliases"]] for k, v in candidates.items() if v})
    first, counts, spread = _first_mentions(sentences, finder)
    concepts = []
    for key, entry in candidates.items():
        if not entry:
            continue
        if counts[key] == 0 and not entry["definition"]:
            continue
        seen = first.get(key)
        if seen is not None:
            entry["position"] = min(entry["position"], seen.index)
            if not entry["definition"]:
                entry["definition"] = seen.text[:300]
            if entry["page"] is None:
                entry["page"] = seen.page
        entry["score"] = round(entry["score"] + math.log2(1 + counts[key]) + 0.5 * min(2, len(spread[key]) - 1)
                               + (0.3 if " " in key else 0.0), 3)
        concepts.append(entry)
    concepts.sort(key=lambda c: (-c["score"], c["position"]))
    return {"concepts": concepts[:80], "edges": [], "method": Method.HEURISTIC}


def _add_frequent_phrases(sentences: list[Sentence], candidate) -> None:
    """Repeated multi-word phrases and acronyms become low-scored candidates."""
    phrase_counts: Counter = Counter()
    first: dict[str, Sentence] = {}
    surface: dict[str, str] = {}
    for sentence in sentences:
        words = _TOKEN_RE.findall(sentence.text)
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                gram = words[i:i + n]
                lowered = [w.lower() for w in gram]
                if lowered[0] in STOPWORDS or lowered[-1] in STOPWORDS or any(w.isdigit() for w in lowered):
                    continue
                if any(w in STOPWORDS for w in lowered[1:-1]):
                    continue
                key = normalize_key(" ".join(gram))
                phrase_counts[key] += 1
                first.setdefault(key, sentence)
                surface.setdefault(key, " ".join(gram))
        for word in words:
            if len(word) >= 2 and word.isupper() and word.isalpha():
                key = normalize_key(word)
                phrase_counts[key] += 1
                first.setdefault(key, sentence)
                surface.setdefault(key, word)
    for key, count in phrase_counts.items():
        if count >= 3 or (count >= 2 and surface[key].isupper()):
            sentence = first[key]
            candidate(surface[key], score=0.5, page=sentence.page, position=sentence.index)


def llm_extract(document, client) -> dict:
    """Concepts and prerequisites of one document from the language model."""
    from apps.ai_engine.prompts import sanitize_untrusted_text

    budget = int(getattr(settings, "LEARNER_LLM_MAX_CHARS", 14000))
    passages = document_passages(document)
    total = sum(len(text or "") for text, _ in passages) or 1
    step = max(1, math.ceil(total / budget))
    parts, used = [], 0
    for i, (text, page) in enumerate(passages):
        if step > 1 and i % step:
            continue
        piece = f"[Page {page}]\n{text}" if page else text
        if used + len(piece) > budget:
            break
        parts.append(piece)
        used += len(piece)
    material = sanitize_untrusted_text("\n\n".join(parts), max_length=budget + 2000)
    prompt = PROMPT_TEMPLATE.format(count="8-20", material=material)
    output = client.generate_structured(
        prompt, pydantic_model=ConceptMapOutput, system_instruction=SYSTEM_INSTRUCTION,
        temperature=0.2, max_output_tokens=4096,
    )
    if isinstance(output, dict):
        output = ConceptMapOutput.model_validate(output)

    sentences, _ = document_sentences(document)
    concepts, by_name = [], {}
    for rank, item in enumerate(output.concepts[:40]):
        term = _clean_term(item.name)
        if not term:
            continue
        key = normalize_key(term)
        if key in by_name:
            continue
        aliases = [a for a in (normalize_key(x) for x in item.aliases) if a and a != key]
        page = item.page if item.page and (not document.page_count or item.page <= document.page_count) else None
        entry = {"name": term, "key": key, "definition": item.definition, "page": page, "aliases": aliases,
                 "score": round(5.0 - rank * 0.05, 3), "position": 10**6 + rank}
        by_name[key] = entry
        for alias in aliases:
            by_name.setdefault(alias, entry)
        concepts.append(entry)
    finder = MentionFinder({c["key"]: [c["key"], *c["aliases"]] for c in concepts})
    first, counts, _ = _first_mentions(sentences, finder)
    for entry in concepts:
        seen = first.get(entry["key"])
        if seen is not None:
            entry["position"] = seen.index
            entry["page"] = entry["page"] or seen.page
            entry["definition"] = entry["definition"] or seen.text[:300]
        entry["score"] = round(entry["score"] + math.log2(1 + counts[entry["key"]]), 3)
    edges = []
    for pair in output.prerequisites:
        a = by_name.get(normalize_key(pair.prerequisite))
        b = by_name.get(normalize_key(pair.dependent))
        if a and b and a is not b:
            edges.append({"prerequisite": a["key"], "dependent": b["key"], "weight": round(pair.strength, 3),
                          "evidence": (pair.evidence or "")[:500]})
    return {"concepts": concepts, "edges": edges, "method": Method.LLM}


def _llm_available(user) -> object | None:
    if not getattr(settings, "LEARNER_LLM_EXTRACTION", True):
        return None
    try:
        client = _client()
    except Exception:  # noqa: BLE001 - a broken client means "no model"
        logger.exception("Could not create the AI client for concept extraction")
        return None
    if getattr(client, "use_fallback", True):
        return None
    from apps.core.usage import GENERATION, QuotaExceeded, enforce_quota

    try:
        enforce_quota(user, GENERATION)
    except QuotaExceeded:
        return None
    return client


def extract_document(document, *, refresh: bool = False) -> DocumentExtraction:
    """The (cached) extraction of one document; ``refresh`` retries the model for heuristic results."""
    stamp = document.processed_at.isoformat() if document.processed_at else ""
    cached = DocumentExtraction.objects.filter(document=document).first()
    if cached and cached.payload.get("processed_at") == stamp:
        if cached.method == Method.LLM or not refresh:
            return cached
    payload, model_name = None, ""
    client = _llm_available(document.owner)
    if client is not None:
        from apps.core.models import UsageEvent
        from apps.core.usage import record_ai_usage, track_ai_usage

        try:
            with track_ai_usage() as collector:
                payload = llm_extract(document, client)
            model_name = str(getattr(client, "active_model", "") or "")[:100]
        except Exception as exc:  # noqa: BLE001 - any model failure falls back to the heuristic
            logger.warning("Concept extraction by the model failed for %s: %s", document.pk, exc)
            payload = None
        try:
            record_ai_usage(document.owner, UsageEvent.EventType.AI_CALL, collector=collector,
                            course=document.course, description=f"Concept map of '{document.title}'"[:255],
                            metadata={"feature": "concept_map", "document": str(document.pk)})
        except Exception:  # noqa: BLE001 - accounting must not break the build
            logger.exception("Could not record concept extraction usage for %s", document.pk)
        if payload is not None and not payload["concepts"]:
            payload = None
        if payload is None:
            model_name = ""
    if payload is None:
        payload = heuristic_extract(document)
    payload["processed_at"] = stamp
    extraction, _ = DocumentExtraction.objects.update_or_create(
        document=document, defaults={"method": payload["method"], "payload": payload, "model_name": model_name},
    )
    return extraction


# ---------------------------------------------------------------------------
# Course map
# ---------------------------------------------------------------------------
def break_cycles(edges: dict[tuple[str, str], float]) -> dict[tuple[str, str], float]:
    """Keep the stronger direction of two-way pairs, then drop the weakest edge of every cycle."""
    kept = dict(edges)
    for (a, b), weight in list(kept.items()):
        if (a, b) in kept and (b, a) in kept:
            if kept[(b, a)] > weight or (kept[(b, a)] == weight and b < a):
                kept.pop((a, b))
            else:
                kept.pop((b, a))
    while True:
        cycle = _find_cycle(kept)
        if not cycle:
            return kept
        weakest = min(cycle, key=lambda edge: (kept[edge], edge))
        kept.pop(weakest)


def _find_cycle(edges) -> list[tuple[str, str]] | None:
    graph: dict[str, list[str]] = defaultdict(list)
    for a, b in sorted(edges):
        graph[a].append(b)
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, ()):
            if state.get(nxt) == 1:
                cycle_nodes = stack[stack.index(nxt):] + [nxt]
                return list(zip(cycle_nodes, cycle_nodes[1:]))
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for node in sorted(graph):
        if node not in state:
            found = visit(node)
            if found:
                return found
    return None


def _reachable_without(edges, start, goal, skip) -> bool:
    graph = defaultdict(list)
    for (a, b) in edges:
        if (a, b) != skip:
            graph[a].append(b)
    todo, seen = [start], {start}
    while todo:
        node = todo.pop()
        for nxt in graph[node]:
            if nxt == goal:
                return True
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return False


@dataclass
class BuildResult:
    concepts: int = 0
    edges: int = 0
    method: str = ""
    documents: int = 0
    linked: dict = field(default_factory=dict)


@dataclass
class _Merged:
    key: str
    name: str
    definition: str = ""
    page: int | None = None
    document_id: object = None
    aliases: set = field(default_factory=set)
    score: float = 0.0
    position: tuple = (10**9, 10**9)
    method: str = Method.HEURISTIC


def _merge(documents, extractions) -> tuple[dict[str, _Merged], dict[str, str], list]:
    merged: dict[str, _Merged] = {}
    alias_of: dict[str, str] = {}
    llm_edges = []
    for doc_index, (document, extraction) in enumerate(zip(documents, extractions)):
        payload = extraction.payload or {}
        for item in payload.get("concepts", []):
            keys = [item["key"], *item.get("aliases", [])]
            canonical = next((alias_of[k] for k in keys if k in alias_of), None)
            if canonical is None:
                canonical = item["key"]
                merged[canonical] = _Merged(key=canonical, name=item["name"])
            entry = merged[canonical]
            position = (doc_index, int(item.get("position", 10**6)))
            is_llm = extraction.method == Method.LLM
            better_definition = item.get("definition") and (
                not entry.definition or (is_llm and entry.method != Method.LLM))
            if better_definition:
                entry.definition = item["definition"]
                entry.page = item.get("page")
                entry.document_id = document.pk
            if entry.document_id is None:
                entry.document_id, entry.page = document.pk, item.get("page")
            entry.score += float(item.get("score", 0.0))
            entry.position = min(entry.position, position)
            if is_llm:
                entry.method = Method.LLM
            for key in keys:
                alias_of.setdefault(key, canonical)
                if key != canonical:
                    entry.aliases.add(key)
        for edge in payload.get("edges", []):
            llm_edges.append(edge)
    return merged, alias_of, llm_edges


def course_documents(course):
    from apps.documents.models import Document

    return list(Document.objects.filter(course=course, status=Document.Status.READY).order_by("created_at", "pk"))


def build_concept_map(course, *, refresh: bool = False) -> BuildResult:
    """(Re)build ``course``'s concept map from its processed documents."""
    documents = course_documents(course)
    extractions = []
    for document in documents:
        try:
            extractions.append(extract_document(document, refresh=refresh))
        except Exception:  # noqa: BLE001 - one unreadable document must not block the map
            logger.exception("Concept extraction failed for document %s", document.pk)
            extractions.append(None)
    pairs = [(d, e) for d, e in zip(documents, extractions) if e is not None]
    documents, extractions = [p[0] for p in pairs], [p[1] for p in pairs]
    merged, alias_of, llm_edges = _merge(documents, extractions)

    # Mentions across the whole course rank the concepts and give the edges.
    all_sentences: list[tuple[int, Sentence]] = []
    for doc_index, document in enumerate(documents):
        sentences, _ = document_sentences(document)
        all_sentences.extend((doc_index, s) for s in sentences)
    finder = MentionFinder({k: [k, *m.aliases] for k, m in merged.items()})
    counts: Counter = Counter()
    first_seen: dict[str, tuple] = {}
    for doc_index, sentence in all_sentences:
        for key, _, _ in finder.find(sentence.text):
            counts[key] += 1
            first_seen.setdefault(key, (doc_index, sentence.index))
    for key, entry in merged.items():
        if key in first_seen:
            entry.position = min(entry.position, first_seen[key])
        entry.score += math.log2(1 + counts[key])

    limit = max(1, int(getattr(settings, "LEARNER_MAX_CONCEPTS", 40)))
    ranked = sorted(merged.values(), key=lambda m: (-m.score, m.position, m.key))[:limit]
    ranked.sort(key=lambda m: (m.position, m.key))
    keys = {m.key for m in ranked}

    edges = _course_edges(ranked, keys, alias_of, llm_edges, [s for _, s in all_sentences], first_seen)
    method = Method.LLM if any(e.method == Method.LLM for e in extractions) else Method.HEURISTIC
    result = _save(course, ranked, edges, method if ranked else "")
    result.documents = len(documents)
    return result


def _course_edges(ranked, keys, alias_of, llm_edges, sentences, first_seen):
    """``{(prerequisite, dependent): (weight, evidence, method)}`` among the kept concepts."""
    finder = MentionFinder({m.key: [m.key, *m.aliases] for m in ranked})
    candidates: dict[tuple[str, str], tuple[float, str, str]] = {}

    def add(a, b, weight, evidence, method):
        if a == b or a not in keys or b not in keys:
            return
        current = candidates.get((a, b))
        if current is None or current[0] < weight:
            candidates[(a, b)] = (weight, evidence, method)

    for edge in llm_edges:
        a, b = alias_of.get(edge["prerequisite"]), alias_of.get(edge["dependent"])
        add(a, b, float(edge.get("weight", LLM_DEFAULT_WEIGHT)), edge.get("evidence", ""), Method.LLM)
    for (a, b), (weight, evidence) in cue_edges(sentences, finder).items():
        if (a, b) not in candidates:
            add(a, b, weight, evidence, Method.HEURISTIC)

    # A definition that uses an earlier concept depends on it.
    position = {m.key: first_seen.get(m.key, m.position) for m in ranked}
    for entry in ranked:
        if not entry.definition:
            continue
        for other, _, _ in finder.find(entry.definition):
            if other != entry.key and position.get(other, (10**9,)) < position[entry.key]:
                if (other, entry.key) not in candidates and (entry.key, other) not in candidates:
                    add(other, entry.key, DEFINITION_WEIGHT, entry.definition, Method.HEURISTIC)

    # Concepts discussed together, the earlier one first, when nothing else links them.
    together: Counter = Counter()
    evidence: dict = {}
    for sentence in sentences:
        found = sorted({k for k, _, _ in finder.find(sentence.text)}, key=lambda k: position[k])
        for i, a in enumerate(found):
            for b in found[i + 1:]:
                together[(a, b)] += 1
                evidence.setdefault((a, b), sentence.text)
    parents: dict[str, list] = defaultdict(list)
    for (a, b), n in together.items():
        if n >= 2 and position[a] < position[b] and (a, b) not in candidates and (b, a) not in candidates:
            parents[b].append((min(0.45, COOCCURRENCE_BASE + 0.05 * (n - 2)), a))
    for b, options in parents.items():
        strong_parents = sum(1 for (x, y) in candidates if y == b)
        room = max(0, MAX_COOCCURRENCE_PARENTS - strong_parents)
        for weight, a in sorted(options, key=lambda o: (-o[0], position[o[1]]))[:room]:
            add(a, b, round(weight, 3), evidence[(a, b)], Method.HEURISTIC)

    kept = break_cycles({pair: value[0] for pair, value in candidates.items()})
    # Weak co-occurrence edges already implied by a path add clutter.
    for pair in sorted(kept, key=lambda p: kept[p]):
        if kept[pair] < DEFINITION_WEIGHT and _reachable_without(kept, pair[0], pair[1], pair):
            kept.pop(pair)
    return {pair: (kept[pair], candidates[pair][1], candidates[pair][2]) for pair in kept}


def _save(course, ranked, edges, method) -> BuildResult:
    with transaction.atomic():
        state, _ = ConceptMap.objects.select_for_update().get_or_create(course=course)
        existing = list(Concept.objects.filter(course=course))
        by_key = {c.key: c for c in existing}
        by_alias = {alias: c for c in existing for alias in (c.aliases or [])}
        used: set[int] = set()
        saved: dict[str, Concept] = {}
        for order, entry in enumerate(ranked):
            concept = by_key.get(entry.key)
            if concept is None or concept.pk in used:
                concept = next((by_alias[a] for a in [entry.key, *sorted(entry.aliases)]
                                if a in by_alias and by_alias[a].pk not in used), None)
            if concept is None:
                concept = next((by_key[a] for a in sorted(entry.aliases)
                                if a in by_key and by_key[a].pk not in used), None)
            if concept is None:
                concept = Concept(course=course, key=entry.key)
            elif concept.key != entry.key and entry.key not in by_key:
                concept.key = entry.key
            concept.name = entry.name
            concept.description = entry.definition[:300]
            concept.aliases = sorted(a for a in entry.aliases if a != concept.key)
            concept.source_document_id = entry.document_id
            concept.source_page = entry.page
            concept.method = entry.method
            concept.importance = round(entry.score, 3)
            concept.order = order
            concept.save()
            used.add(concept.pk)
            saved[entry.key] = concept
        stale = [c.pk for c in existing if c.pk not in used]
        practised = set(MasteryEvent.objects.filter(concept_id__in=stale).values_list("concept_id", flat=True))
        Concept.objects.filter(pk__in=[pk for pk in stale if pk not in practised]).delete()
        ConceptEdge.objects.filter(course=course).delete()
        ConceptEdge.objects.bulk_create([
            ConceptEdge(course=course, prerequisite=saved[a], dependent=saved[b], weight=round(weight, 3),
                        evidence=(evidence or "")[:1000], method=edge_method)
            for (a, b), (weight, evidence, edge_method) in sorted(edges.items())
        ])
        state.status = ConceptMap.Status.READY if ranked else ConceptMap.Status.EMPTY
        state.method = method
        state.message = ""
        state.concept_count = Concept.objects.filter(course=course).count()
        state.edge_count = len(edges)
        state.built_at = timezone.now()
        state.save()
    linked = link_items(course)
    return BuildResult(concepts=state.concept_count, edges=len(edges), method=method, linked=linked)
