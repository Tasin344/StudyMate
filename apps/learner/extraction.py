"""Building a course's concept map from its documents.

Per document, concepts (name, one-line definition, source page) and
prerequisite pairs are extracted by the language model when one is
configured, or by a deterministic heuristic otherwise; the result is cached
in ``DocumentExtraction``.  The course map merges the documents' concepts by
normalised name and aliases, keeps the most important ones, adds
prerequisite edges read from the material (cue phrases such as "builds on",
"requires", "is a type of" with nothing but filler words around them, and
definitions that use an earlier concept; co-occurrence alone is never
evidence), drops the weakest edge of every cycle and links the
course's questions and flashcards to the concepts.  Re-running it is
idempotent and keeps the concepts a student already has history on.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, Field, field_validator, model_validator

from .linking import link_items
from .models import Concept, ConceptEdge, ConceptMap, DocumentExtraction, MasteryEvent, Method
from .text import STOPWORDS, fold, normalize_key, singular, split_sentences, word_spans

logger = logging.getLogger("studymate.learner")

# Edge weights by kind of evidence.
CUE_WEIGHT = 0.85
PART_OF_WEIGHT = 0.7
DEFINITION_WEIGHT = 0.5
LLM_DEFAULT_WEIGHT = 0.7
MAX_GAP_WORDS = 6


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
# Bump when the heuristic changes: cached heuristic extractions of an older
# version are recomputed (without asking the model) on the next build.
HEURISTIC_VERSION = 2


@dataclass
class Sentence:
    text: str
    page: int | None
    index: int
    heading: bool = False


# Bullets and list numbering at the start of a line ("•", "-", "a.", "3)", "iv.").
_BULLET_RE = re.compile(
    r"^\s*(?:[\u2022\u2023\u2043\u2219\u25aa\u25ab\u25cf\u25e6\u25b8\u25ba\u2013\u2014*>\-]+|"
    r"\(?(?:\d{1,2}|[a-z]|[ivx]{1,4})[.)])\s+",
    re.IGNORECASE,
)
# PDF text often breaks hyphenated words as "Retrieval -Augmented".
_PDF_HYPHEN_RE = re.compile(r"(?<=\w) -(?=\w)")
_TERMINAL = tuple(".,;:!?\u0964")
_PAGE_NUMBER_RE = re.compile(r"^(?:page\s+)?\d+\s*(?:/|of)\s*\d+$", re.IGNORECASE)


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", _PDF_HYPHEN_RE.sub("-", line)).strip()


def _heading_like(line: str) -> bool:
    words_ = line.split()
    return (0 < len(words_) <= 7 and len(line) <= 70 and not line.endswith(_TERMINAL)
            and line[:1].isupper() and any(ch.isalpha() for ch in line))


def _blocks(text: str) -> list[tuple[str, bool]]:
    """``(text, is_heading)`` units of a page: headings, bullets and paragraphs, wrapped lines joined."""
    lines = [_clean_line(raw) for raw in (text or "").splitlines()]
    blocks: list[tuple[str, bool]] = []
    current: list[str] = []
    ended = True  # the previous line closed a unit

    def flush():
        if current:
            blocks.append((" ".join(current), False))
            current.clear()

    for i, line in enumerate(lines):
        if not line or _PAGE_NUMBER_RE.match(line):
            flush()
            ended = True
            continue
        bullet = _BULLET_RE.match(line)
        if bullet:
            line = line[bullet.end():].strip()
            if not line:
                continue
        following = next((nxt for nxt in lines[i + 1:] if nxt), "")
        if (bullet or ended) and _heading_like(line) and not following[:1].islower():
            flush()
            blocks.append((line, True))
            ended = True
            continue
        if bullet:
            flush()
        current.append(line)
        ended = line.endswith(_TERMINAL)
    flush()
    return blocks


def document_passages(document) -> list[tuple[str, int | None]]:
    """The document's text by page (whole pages keep their line structure; chunks overlap)."""
    from apps.documents.models import Chunk, DocumentPage

    rows = list(DocumentPage.objects.filter(document=document).order_by("page_number").values_list(
        "text", "page_number"))
    if not rows:
        rows = list(Chunk.objects.filter(document=document).order_by("index").values_list("text", "page_number"))
    if not rows and document.summary:
        rows = [(document.summary, None)]
    return rows


def document_sentences(document) -> list[Sentence]:
    """De-duplicated sentences and headings of ``document`` in reading order."""
    seen: set[str] = set()
    sentences: list[Sentence] = []
    for text, page in document_passages(document):
        for block, heading in _blocks(text):
            for sentence in ([block] if heading else split_sentences(block)):
                folded = fold(sentence)
                if folded in seen or len(sentence) < 3:
                    continue
                seen.add(folded)
                sentences.append(Sentence(sentence[:600], page, len(sentences), heading))
    return sentences


# ---------------------------------------------------------------------------
# What may be a concept
# ---------------------------------------------------------------------------
# Words that are never a concept on their own: study-app, document and filler nouns.
_GENERIC_ALWAYS = frozenset("""
content contents upload uploads download file files document documents page pages slide slides user users
student students test tests example examples item items thing things way ways feature features result results
section sections chapter chapters figure figures table tables lecture lectures course courses topic topics
question questions answer answers note notes summary summaries overview introduction conclusion objective
objectives outcome outcomes task tasks button link screen menu login account title date name text word words
list lists detail details point points part parts idea ideas fact facts aspect aspects issue issues problem
problems purpose goal goals reason reasons use usage time times number numbers lot kind kinds type types sort
case cases area areas side end start beginning tip tips exam exams pdf docx pptx txt doc ppt csv json html url
id ok faq
""".split())
# Broad words that are a concept only when the material defines them.
_GENERIC = frozenset("""
system systems process processes method methods model models approach approaches function functions structure
structures value values level levels form forms set sets rate rates factor factors unit units stage stages step
steps phase phases input inputs output outputs product products source sources material materials information
data concept concepts term terms definition definitions property properties element elements component
components quality amount amounts change changes effect effects role roles work group groups support tool tools
development deployment documentation evaluation testing implementation analysis design integration management
organization organisation performance security maintenance requirement requirements specification place
molecule molecules
""".split())
_GENERIC_ADJECTIVES = frozenset("""
external internal separate different various main general specific common important simple basic high low large
small overall own relevant available optional clear full complete possible related multiple single several entire
whole real total typical standard key major minor good bad better best same certain particular previous next last
final initial early late current recent new old short long big little wide free open extra additional further
following necessary useful effective efficient secure given
""".split())
# Verbs that start verb phrases ("generate summaries"), never noun phrases.
_VERBS = frozenset("""
generate generates create creates make makes provide provides allow allows help helps show shows manage manages
compute computes find finds give gives take takes get gets keep keeps see sees apply applies explain explains
describe describes compare compares evaluate evaluates implement implements develop develops enable enables
produce produces convert converts retrieve retrieves ask asks write writes select selects click clicks save saves
delete deletes edit edits add adds remove removes improve improves increase increases reduce reduces decrease
decreases absorb absorbs contain contains include includes require requires involve involves perform performs
offer offers identify identifies define defines consider considers ensure ensures organize organizes organise
organises prevent prevents protect protects become becomes let lets go goes come comes put puts say says tell
tells try tries want wants know knows think thinks look looks seem seems mean means call calls happen happens
occur occurs carry carries pass passes lift lifts accept accepts deliver delivers replace replaces catalyse
catalyses catalyze catalyzes spend spends rebuild rebuilds funnel funnels pump pumps reflect reflects transmit
transmits connect connects build builds
""".split())
_IRREGULAR_PARTICIPLES = frozenset("""
shown given known done seen taken written made built found held kept left sent spent told brought thought bought
chosen drawn driven grown hidden risen spoken stolen thrown worn begun broken fallen forgotten understood gone
been
""".split())
_NOUN_ED = frozenset("need seed speed feed bleed breed greed creed shred steed hundred infrared kindred seabed".split())
_NOUN_LY = frozenset("family assembly anomaly supply reply monopoly butterfly italy july jelly belly ally rally lily".split())
_COORDINATORS = frozenset({"and", "or", "nor", "but", "versus", "vs"})
_NUMBER_WORDS = frozenset(
    "zero one two three four five six seven eight nine ten eleven twelve twenty hundred thousand million half "
    "twice dozen several".split())
# A concept name never contains a finite verb: "NADPH is an electron carrier" is a sentence.
_FINITE_VERBS = frozenset("is are was were be been being has have had can will must should may might does do did".split())
_GENERIC_HEADINGS = frozenset((
    "problem statement", "objective", "objectives", "methodology", "method", "methods", "expected outcome",
    "expected outcomes", "list of features", "introduction", "overview", "summary", "conclusion", "conclusions",
    "reference", "references", "background", "motivation", "result", "results", "discussion", "appendix",
    "abstract", "agenda", "outline", "learning objective", "learning objectives", "key point", "key points",
    "recap", "review", "question", "questions", "exercise", "exercises", "contents", "table of contents",
    "acknowledgement", "acknowledgements", "further reading", "exam tip", "revision notes", "project proposal",
))


def _adverb(word: str) -> bool:
    return len(word) > 4 and word.endswith("ly") and word not in _NOUN_LY


def _participle(word: str) -> bool:
    return (len(word) > 4 and word.endswith("ed") and word not in _NOUN_ED) or word in _IRREGULAR_PARTICIPLES


def _acronym(raw: str) -> bool:
    letters = [ch for ch in raw if ch.isalpha()]
    return len(letters) >= 2 and sum(ch.isupper() for ch in letters) >= max(2, len(letters) - 2) and raw[:1].isupper()


def _content_word(word: str) -> bool:
    return (len(word) > 1 and not word.isdigit() and word not in STOPWORDS and word not in _GENERIC_ALWAYS
            and word not in _GENERIC and word not in _GENERIC_ADJECTIVES and not _participle(word)
            and not _adverb(word))


def phrase_ok(term: str, *, strong: bool = False, defined: bool = False) -> bool:
    """Whether ``term`` reads like a concept: a noun phrase that is not a generic word.

    ``strong``: it comes from a definition, a glossary or a model-written key
    term (numbers allowed, weaker shape rules); ``defined``: the material
    defines it, which also admits broad words such as "process".
    """
    spans = word_spans(term)
    if not spans:
        return False
    raw = [term[start:end] for _, start, end in spans]
    tokens = [token for token, _, _ in spans]
    if tokens[0] in STOPWORDS or tokens[-1] in STOPWORDS or set(tokens) & (_COORDINATORS | _FINITE_VERBS):
        return False
    if not strong and any(t.isdigit() for t in tokens):
        return False
    if len(tokens) == 1:
        word = tokens[0]
        if _acronym(raw[0]):
            return word not in _GENERIC_ALWAYS
        if (word in _GENERIC_ALWAYS or word in _VERBS or word in _GENERIC_ADJECTIVES or _adverb(word)
                or _participle(word) or len(word) < 3):
            return False
        return defined or word not in _GENERIC
    if tokens[0] in _VERBS or any(_adverb(t) for t in tokens) or _participle(tokens[-1]):
        return False
    # A plural before the head noun reads as a verb or a list: "answers questions", "quizzes flashcards".
    for word, surface in zip(tokens[:-1], raw[:-1]):
        if singular(word) != word and not _acronym(surface) and not word.endswith(("ics", "ss")):
            return False
    if not strong:
        if (_participle(tokens[0]) or tokens[0] in _NUMBER_WORDS or tokens[0] in _GENERIC_ADJECTIVES
                or tokens[-1] in _GENERIC_ALWAYS):
            return False
        if any(t in STOPWORDS and t != "of" for t in tokens[1:-1]):
            return False
    return any(_content_word(t) for t in tokens)


def _clean_term(raw: str) -> str | None:
    term = re.sub(r"\s+", " ", _PDF_HYPHEN_RE.sub("-", raw or "")).strip(" -/'\u2019\"")
    term = re.sub(r"^(?:the|a|an)\s+", "", term, flags=re.IGNORECASE)
    words_ = term.split()
    if not words_ or len(words_) > 5 or len(term) < 2 or len(term) > 60:
        return None
    if words_[0].lower() in _BAD_FIRST_WORDS:
        return None
    if not re.search(r"[^\W\d_]", term):
        return None
    return term


_BAD_FIRST_WORDS = frozenset(
    """this these that those it its they them their there here which what who whom whose such each every another
    our your my his her one both all some most many few also however thus therefore then so when where while
    if because although as since why how we you i he she figure table chapter section page slide example
    step part""".split()
)

# "X is a ...", "X (Y) are the ...", "X refers to ...", "Xs are adjective nouns that ...".
_TERM = r"(?P<term>[^\W\d_][\w'\u2019\-/ ]{0,60}?)"
_PAREN = r"(?:\s*\((?P<paren>[^()]{1,60})\))?"
_DEFINITION_RE = re.compile(
    rf"^(?:the |an? )?{_TERM}{_PAREN},?\s+(?:is|are)\s+(?:(?:also |usually |often |simply |basically )?"
    r"(?:an?|the|one|any|defined as|used to|responsible for|made of|composed of|considered|when|how|where|what))\b",
    re.IGNORECASE,
)
_REFERS_RE = re.compile(
    rf"^(?:the |an? )?{_TERM}{_PAREN}\s+(?:refers? to|is defined as|are defined as|means|describes)\b",
    re.IGNORECASE,
)
_PLURAL_DEFINITION_RE = re.compile(
    rf"^(?:the )?{_TERM}{_PAREN}\s+are\s+(?:[\w\-]+\s+){{1,3}}(?:that|which|who|whose|used)\b",
    re.IGNORECASE,
)
# "... is called X", "..., also called X," (X is the defined term).
_CALLED_RE = re.compile(
    r"(?:\b(?:is|are)|,)\s+(?:also |sometimes |often )?(?:called|known as|termed|referred to as)\s+(?:the |an? )?"
    r"(?P<term>[^\W\d_][\w\-]*(?: [\w\-]+){0,4}?)\s*(?=[(.,;:]|$)",
    re.IGNORECASE,
)
_ALIAS_PAREN_RE = re.compile(
    r"^(?:also |sometimes |often )?(?:called|known as|termed|or|aka) (?:the |an? )?(?P<alias>[^\W\d_][\w\- ]{1,50})$",
    re.IGNORECASE,
)
_ABBREVIATION_RE = re.compile(r"\((?P<abbr>[A-Z][A-Za-z0-9]{1,8})\)")
_ABBREVIATION_ONLY_RE = re.compile(r"^[A-Z][A-Za-z0-9]{1,8}$")
_LINE_GLOSSARY_RE = re.compile(
    r"^\s*(?P<term>[^\W\d_][\w'\-/ ]{1,60}?)\s*(?::|\s[-\u2013\u2014]\s)\s*(?P<definition>\S.{8,})$")
# An English gloss in a Bengali text: "ক্লোরোফিল (chlorophyll)".
_GLOSS_RE = re.compile(r"[\u0980-\u09ff]\s*\((?P<gloss>[A-Za-z][A-Za-z0-9\- ']{1,48})\)")


def _abbreviation_long_form(before: str, abbr: str) -> str | None:
    """Schwartz-Hearst style: the shortest preceding phrase whose letters spell ``abbr``.

    The phrase stays inside its clause and starts with a content word, so
    "(WK), Complex Engineering Problems (WP)" gives no long form for WP.
    """
    before = re.split(r"[,;:()\[\]\"\u201c\u201d]|\.\s", before)[-1]
    words_ = re.findall(r"[\w'\-]+", before)[-(len(abbr) + 2):]
    letters = abbr.lower()
    for n in range(1, len(words_) + 1):
        candidate = words_[-n:]
        if candidate[0][:1].lower() != letters[0] or candidate[0].lower() in STOPWORDS:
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


def _definitions(sentence: str) -> list[tuple[str, list[str], float]]:
    """``(term, aliases, score)`` defined by ``sentence``."""
    found = []
    for regex in (_DEFINITION_RE, _REFERS_RE, _PLURAL_DEFINITION_RE):
        match = regex.match(sentence)
        if not match:
            continue
        term, aliases = match.group("term"), []
        paren = (match.group("paren") or "").strip()
        alias = _ALIAS_PAREN_RE.match(paren) if paren else None
        if paren and _ABBREVIATION_ONLY_RE.match(paren):
            term, aliases = paren, [term]  # "Adenosine triphosphate (ATP) is ..." defines ATP
        elif alias:
            aliases.append(alias.group("alias"))
        found.append((term, aliases, 3.0))
        break
    for match in _CALLED_RE.finditer(sentence):
        found.append((match.group("term"), [], 2.5))
    return found


# ---------------------------------------------------------------------------
# Finding concept mentions in text
# ---------------------------------------------------------------------------
def tokenize(text: str) -> list[tuple[str, int, int]]:
    """``(singular folded token, start, end)`` of every word of ``text``."""
    return [(singular(word), start, end) for word, start, end in word_spans(text)]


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
    r"\b(?:builds? (?:up )?(?:on|upon)|built on|requires?|required|needs?|uses?|using|depends? on|depending on|"
    r"relies on|rely on|is based on|are based on|based on|extends?|assumes?|presupposes?|draws? on|consumes?|"
    r"(?:is|are) (?:powered|driven|fuel(?:l)?ed) by|"
    r"(?:is|are) (?:a |an )?(?:type|kind|form|special case|subtype|variant|example)s? of)\b"
)
# "X <cue> Y" means Y depends on X (edge X -> Y).
_ENABLES_CUE = re.compile(
    r"\b(?:(?:is|are) (?:needed|required|used|necessary|essential|important|a prerequisite|prerequisites) "
    r"(?:for|in|by|to|of)|enables?|underlies|underpins|precedes?|comes? before|leads? to|feeds? into|"
    r"powers?|drives?|fuels?|"
    r"(?:is|are) (?:the )?(?:basis|foundation) (?:of|for)|"
    r"(?:is|are) (?:the |a |an )?(?:first |second |third |final |last |main |key |initial |early |next )?"
    r"(?:stage|step|part|phase|component|building block|ingredient|input)s? (?:of|for|in|to))\b"
)
# Words allowed around a cue: "X therefore requires the Y", "X can only use Y".
_GAP_FILLER = frozenset("""
the a an also directly mainly largely partly heavily strongly both only always often usually generally therefore
thus then first all its their this these each can must will may should cannot does do in turn
""".split())
_LIST_GAP = re.compile(r"^\s*(?:,\s*)?(?:(?:and|or|as well as|plus)\s+)?(?:the\s+|an?\s+)?$", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[:;()\[\]\"]|\.\s|,\s*(?:which|while|whereas|but|it|they|so)\b")


def _gap_kind(gap: str) -> str | None:
    """'depends' / 'enables' when the words between two mentions state a dependency and nothing else."""
    gap = re.sub(r"^\s*\)", " ", gap)  # the first mention closed a parenthesis: "X (also called Y) are ..."
    if _CLAUSE_BREAK.search(gap) or len(gap.split()) > MAX_GAP_WORDS:
        return None
    lowered = fold(gap)
    for kind, regex in (("enables", _ENABLES_CUE), ("depends", _DEPENDS_CUE)):
        match = regex.search(lowered)
        if match:
            rest = lowered[:match.start()] + " " + lowered[match.end():]
            if all(word in _GAP_FILLER for word in re.findall(r"[^\W\d_]+", rest)):
                return kind
    return None


def _part_of(gap: str) -> bool:
    return bool(re.search(r"\b(?:stage|step|part|phase|component|type|kind|form)s?\b", fold(gap)))


def cue_edges(sentences: list[Sentence], finder: MentionFinder) -> dict[tuple[str, str], tuple[float, str]]:
    """Edges stated by cue phrases between adjacent mentions (and the lists on either side)."""
    edges: dict[tuple[str, str], tuple[float, str]] = {}

    def add(prerequisite, dependent, weight, evidence):
        if prerequisite == dependent:
            return
        current = edges.get((prerequisite, dependent))
        if current is None or current[0] < weight:
            edges[(prerequisite, dependent)] = (weight, evidence)

    def listed(text, mentions, start, step):
        keys, j = [mentions[start][0]], start
        while 0 <= j + step < len(mentions):
            left, right = (mentions[j], mentions[j + step]) if step > 0 else (mentions[j + step], mentions[j])
            if not _LIST_GAP.match(text[left[2]:right[1]]):
                break
            keys.append(mentions[j + step][0])
            j += step
        return keys

    for sentence in sentences:
        if sentence.heading:
            continue
        text = sentence.text
        mentions = finder.find(text)
        for i in range(len(mentions) - 1):
            gap = text[mentions[i][2]:mentions[i + 1][1]]
            kind = _gap_kind(gap)
            if not kind:
                continue
            weight = PART_OF_WEIGHT if _part_of(gap) else CUE_WEIGHT
            for left in listed(text, mentions, i, -1):
                for right in listed(text, mentions, i + 1, 1):
                    if kind == "depends":
                        add(right, left, weight, text)
                    else:
                        add(left, right, weight, text)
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
    """The document's key terms when a model wrote them.

    The local fallback lists the most frequent lower-case single words
    ("light", "which"), which are no better than the heuristic's own phrases,
    so such lists are ignored.
    """
    names = []
    for item in document.key_terms or []:
        if isinstance(item, dict):
            item = item.get("term") or item.get("name") or ""
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
    if all(" " not in name and name == name.lower() for name in names):
        return []
    return names


def _bengali_share(sentences: list[Sentence]) -> float:
    letters = bengali = 0
    for sentence in sentences:
        for ch in sentence.text:
            if ch.isalpha() or "\u0980" <= ch <= "\u09ff":
                letters += 1
                bengali += "\u0980" <= ch <= "\u09ff"
    return bengali / letters if letters else 0.0


# Evidence kinds a candidate can have, strongest first.
_STRONG_SOURCES = frozenset({"definition", "called", "abbreviation", "key_term", "gloss", "glossary"})
MIN_MENTIONS = {"glossary": 2, "heading": 2, "phrase": 3, "acronym": 3}
BACKGROUND_SHARE = 0.4
BACKGROUND_MIN_SENTENCES = 10


class _Candidates:
    """Concept candidates of one document, keyed by normalised name."""

    def __init__(self):
        self.entries: dict[str, dict] = {}
        self.alias_of: dict[str, str] = {}

    def add(self, name: str, *, source: str, score: float, definition: str = "", page=None,
            position: int = 10**6, aliases=()) -> dict | None:
        term = _clean_term(name)
        if not term:
            return None
        defined = source in ("definition", "called")
        if not phrase_ok(term, strong=source in _STRONG_SOURCES, defined=defined):
            return None
        key = normalize_key(term)
        if len(key) < 2:
            return None
        key = self.alias_of.get(key, key)
        entry = self.entries.get(key)
        if entry is None:
            entry = self.entries[key] = {
                "name": term, "key": key, "definition": "", "defined": False, "page": page, "aliases": [],
                "score": 0.0, "position": position, "sources": set(),
            }
        if source == "key_term":
            entry["name"] = term  # a model-written key term has the best spelling
        entry["score"] += score
        entry["sources"].add(source)
        if definition and (not entry["definition"] or (defined and not entry["defined"])):
            entry["definition"], entry["page"], entry["defined"] = definition[:300], page, defined
        entry["position"] = min(entry["position"], position)
        for alias in aliases:
            self.alias(entry, alias)
        return entry

    def alias(self, entry: dict, alias: str) -> None:
        alias_key = normalize_key(_clean_term(alias) or "")
        if not alias_key or alias_key == entry["key"]:
            return
        if alias_key not in entry["aliases"]:
            entry["aliases"].append(alias_key)
        self.alias_of[alias_key] = entry["key"]
        other = self.entries.pop(alias_key, None)
        if other is not None:  # the alias was a candidate of its own: fold it in
            entry["score"] += other["score"]
            entry["sources"] |= other["sources"]
            entry["position"] = min(entry["position"], other["position"])
            if other["defined"] and not entry["defined"]:
                entry["definition"], entry["page"], entry["defined"] = (
                    other["definition"], other["page"], True)
            for extra in other["aliases"]:
                if extra != entry["key"] and extra not in entry["aliases"]:
                    entry["aliases"].append(extra)
                    self.alias_of[extra] = entry["key"]


def heuristic_extract(document) -> dict:
    """Concepts of one document without a language model (deterministic).

    Candidates are, strongest first: terms the material defines ("X is a
    ...", "X refers to ...", "... is called X"), abbreviations with their long
    form, key terms written by a model, glossary lines ("Term: definition"),
    English glosses in a Bengali text, headings, then repeated noun phrases
    and acronyms.  Every candidate must read as a noun phrase and not be a
    generic word (see ``phrase_ok``).
    """
    sentences = document_sentences(document)
    pool = _Candidates()
    bengali = _bengali_share(sentences) > 0.5

    for sentence in sentences:
        if sentence.heading:
            continue
        for term, aliases, score in _definitions(sentence.text):
            source = "definition" if score >= 3.0 else "called"
            pool.add(term, source=source, score=score, definition=sentence.text, page=sentence.page,
                     position=sentence.index, aliases=aliases)
        for match in _ABBREVIATION_RE.finditer(sentence.text):
            abbr = match.group("abbr")
            long_form = _abbreviation_long_form(sentence.text[:match.start()], abbr)
            if long_form and _clean_term(long_form):
                # The short form is how slides usually refer to it.
                pool.add(abbr, source="abbreviation", score=1.5, page=sentence.page, position=sentence.index,
                         aliases=[long_form])
    for name in _key_term_names(document):
        pool.add(name, source="key_term", score=2.5)
    for sentence in sentences:
        if sentence.heading:
            if fold(sentence.text) not in _GENERIC_HEADINGS:
                pool.add(sentence.text, source="heading", score=1.0, page=sentence.page, position=sentence.index)
            continue
        match = _LINE_GLOSSARY_RE.match(sentence.text)
        if match and len(sentence.text) < 300 and len(match.group("definition").split()) >= 4:
            pool.add(match.group("term"), source="glossary", score=2.0, definition=sentence.text,
                     page=sentence.page, position=sentence.index)
        if bengali:
            for gloss in _GLOSS_RE.finditer(sentence.text):
                pool.add(gloss.group("gloss"), source="gloss", score=1.5, page=sentence.page,
                         position=sentence.index)
    if not bengali:
        _add_frequent_phrases(sentences, pool)

    entries = pool.entries
    finder = MentionFinder({k: [k, *v["aliases"]] for k, v in entries.items()})
    first, counts, spread = _first_mentions(sentences, finder)
    prose = [s for s in sentences if not s.heading]
    concepts = []
    for key, entry in entries.items():
        sources = entry["sources"]
        if not (sources & {"definition", "called", "abbreviation", "gloss"}):
            if "key_term" in sources:
                if counts[key] == 0:
                    continue
            elif not any(counts[key] >= MIN_MENTIONS.get(source, 1) for source in sources):
                continue
        single = " " not in key and not _acronym(entry["name"])
        if (single and not entry["defined"] and len(prose) >= BACKGROUND_MIN_SENTENCES
                and counts[key] > BACKGROUND_SHARE * len(prose)):
            continue  # background vocabulary of this document, not a concept
        seen = first.get(key)
        if seen is not None:
            entry["position"] = min(entry["position"], seen.index)
            if not entry["definition"]:
                entry["definition"] = seen.text[:300]
            if entry["page"] is None:
                entry["page"] = seen.page
        entry["score"] = round(entry["score"] + math.log2(1 + counts[key]) + 0.5 * min(2, len(spread[key]) - 1)
                               + (0.3 if " " in key else 0.0), 3)
        if entry["name"] == entry["name"].lower():
            entry["name"] = entry["name"][:1].upper() + entry["name"][1:]  # "granum" -> "Granum", "pH" stays
        concepts.append({k: v for k, v in entry.items() if k != "sources"})
    concepts.sort(key=lambda c: (-c["score"], c["position"]))
    return {"concepts": concepts[:80], "edges": [], "method": Method.HEURISTIC, "version": HEURISTIC_VERSION}


_SEGMENT_BREAK_RE = re.compile(r"[,;:()\[\]\"\u201c\u201d\u2018\u2019/|.!?\u0964]+")


def _add_frequent_phrases(sentences: list[Sentence], pool: _Candidates) -> None:
    """Repeated noun phrases (within a clause, never across a comma) and acronyms become weak candidates."""
    phrase_counts: Counter = Counter()
    first: dict[str, Sentence] = {}
    surface: dict[str, str] = {}
    for sentence in sentences:
        for segment in _SEGMENT_BREAK_RE.split(sentence.text):
            spans = word_spans(segment)
            raw = [segment[start:end] for _, start, end in spans]
            for n in (2, 3):
                for i in range(len(spans) - n + 1):
                    if spans[i][0] in STOPWORDS or spans[i + n - 1][0] in STOPWORDS:
                        continue
                    # Never cut a hyphenated word: "five-carbon sugar" must not give "carbon sugar".
                    if segment[spans[i][1] - 1:spans[i][1]] == "-" or segment[spans[i + n - 1][2]:][:1] == "-":
                        continue
                    gram = raw[i:i + n]
                    key = normalize_key(" ".join(gram))
                    phrase_counts[key] += 1
                    first.setdefault(key, sentence)
                    surface.setdefault(key, " ".join(gram))
            for word in raw:
                if len(word) >= 2 and word.isupper() and word.isalpha():
                    key = normalize_key(word)
                    phrase_counts[key] += 1
                    first.setdefault(key, sentence)
                    surface.setdefault(key, word)
    for key, count in phrase_counts.items():
        if count >= 2:
            sentence = first[key]
            source = "acronym" if " " not in key else "phrase"
            pool.add(surface[key], source=source, score=0.5, page=sentence.page, position=sentence.index)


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

    sentences = document_sentences(document)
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
        entry = {"name": term, "key": key, "definition": item.definition, "defined": bool(item.definition),
                 "page": page, "aliases": aliases, "score": round(5.0 - rank * 0.05, 3), "position": 10**6 + rank}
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
        if cached.method == Method.LLM:
            return cached
        if not refresh:
            if cached.payload.get("version") == HEURISTIC_VERSION:
                return cached
            # Made by an older heuristic: redo it, without spending model quota.
            return _store(document, heuristic_extract(document), stamp, "")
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
    return _store(document, payload, stamp, model_name)


def _store(document, payload: dict, stamp: str, model_name: str) -> DocumentExtraction:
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


# -- names read from a garbled Bangla text layer ----------------------------------------------
#: Bangla signs that a broken text layer drops or puts out of place (vowel signs, hasanta,
#: chandrabindu/anusvara/visarga, nukta, joiners): "লগািরদম" for "লগারিদম", "ভক্টর" for "ভেক্টর".
_BN_SIGNS_RE = re.compile("[\u0981-\u0983\u09BC\u09BE-\u09CD\u09D7\u200C\u200D]")
_BENGALI_RE = re.compile("[\u0980-\u09FF]")


def _bangla_skeleton(name: str) -> str:
    return re.sub(r"[\s_.\-]+", "", _BN_SIGNS_RE.sub("", unicodedata.normalize("NFC", name or ""))).casefold()


def same_bangla_word(a: str, b: str) -> bool:
    """Are two Bangla names the same word read twice, once from a garbled text layer?

    The same letters without their signs ("লগািরদম" ~ "লগারিদম", "ডােমন" ~ "ডোমেন"), or the
    garbled one missing a conjunct ("অব ান ভক্টর" ~ "অবস্থান ভেক্টর": its letters in order and
    at least three quarters of them). Names without Bangla are never matched here.
    """
    if not (_BENGALI_RE.search(a or "") and _BENGALI_RE.search(b or "")):
        return False
    first, second = _bangla_skeleton(a), _bangla_skeleton(b)
    if not first or not second:
        return False
    if first == second:
        return True
    short, long = sorted((first, second), key=len)
    if len(short) < 3 or len(short) / len(long) < 0.75:
        return False
    letters = iter(long)
    return all(ch in letters for ch in short)


def _has_word(text: str, phrase: str) -> bool:
    """Does ``phrase`` occur in ``text`` as whole words ("বহুপদ" is not a word of "বহুপদী রাশি")?"""
    if not text or not phrase:
        return False
    return bool(re.search(rf"(?<![\w\u0980-\u09FF]){re.escape(phrase)}(?![\w\u0980-\u09FF])", text))


def _text_twin(name: str, course_text: str) -> str:
    """The phrase of the course's text a garbled name is a reading of ("রঞ্জ" -> "রেঞ্জ"), or ""."""
    size = len(name.split())
    words = re.findall(r"[\u0980-\u09FF]+", course_text or "")
    found = {" ".join(words[i:i + size]) for i in range(len(words) - size + 1)
             if _bangla_skeleton(" ".join(words[i:i + size])) == _bangla_skeleton(name)}
    found.discard(name)
    return found.pop() if len(found) == 1 else ""


def _garbled_twin(concept, saved: list, course_text: str):
    """The re-read concept a practised, now-stale concept is a garbled reading of (or None).

    Only when its name no longer occurs in the course's text (the broken layer is gone) and
    exactly one kept concept matches - an exact letter match wins over a missing conjunct.
    """
    name = unicodedata.normalize("NFC", concept.name or "")
    if not _BENGALI_RE.search(name) or _has_word(course_text, name):
        return None
    candidates = [s for s in saved if s.pk != concept.pk and same_bangla_word(name, s.name)]
    exact = [s for s in candidates if _bangla_skeleton(s.name) == _bangla_skeleton(name)]
    pool = exact or candidates
    return pool[0] if len(pool) == 1 else None


@dataclass
class _Merged:
    key: str
    name: str
    definition: str = ""
    page: int | None = None
    document_id: object = None
    aliases: set = field(default_factory=set)
    defined: bool = False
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
            # Old cached payloads have no "defined" flag: a model's definition counts as one.
            defined = bool(item.get("defined", is_llm and item.get("definition")))
            better_definition = item.get("definition") and (
                not entry.definition or (defined and not entry.defined)
                or (is_llm and entry.method != Method.LLM))
            if better_definition:
                entry.definition = item["definition"]
                entry.page = item.get("page")
                entry.document_id = document.pk
                entry.defined = entry.defined or defined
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
        sentences = document_sentences(document)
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
    course_text = unicodedata.normalize("NFC", "\n".join(s.text for _, s in all_sentences))
    result = _save(course, ranked, edges, method if ranked else "", course_text=course_text)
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

    # A concept whose definition uses an earlier concept depends on it.  Only
    # real definitions count: the first sentence that merely mentions a term
    # says nothing about what it needs, and neither does co-occurrence.
    position = {m.key: first_seen.get(m.key, m.position) for m in ranked}
    for entry in ranked:
        if not entry.defined or not entry.definition:
            continue
        for other, _, _ in finder.find(entry.definition):
            if other != entry.key and position.get(other, (10**9,)) < position[entry.key]:
                if (other, entry.key) not in candidates and (entry.key, other) not in candidates:
                    add(other, entry.key, DEFINITION_WEIGHT, entry.definition, Method.HEURISTIC)

    kept = break_cycles({pair: value[0] for pair, value in candidates.items()})
    # Definition-order edges already implied by a path add clutter.
    for pair in sorted(kept, key=lambda p: kept[p]):
        if (kept[pair] <= DEFINITION_WEIGHT and candidates[pair][2] == Method.HEURISTIC
                and _reachable_without(kept, pair[0], pair[1], pair)):
            kept.pop(pair)
    return {pair: (kept[pair], candidates[pair][1], candidates[pair][2]) for pair in kept}


def _save(course, ranked, edges, method, *, course_text: str = "") -> BuildResult:
    with transaction.atomic():
        state, _ = ConceptMap.objects.select_for_update().get_or_create(course=course)
        existing = list(Concept.objects.filter(course=course))
        in_use = {c.key for c in existing}
        by_key = {c.key: c for c in existing}
        by_alias: dict[str, Concept] = {}
        for c in existing:
            # Keys and aliases stored by an older normaliser ("light-dependent reaction") still match.
            by_key.setdefault(normalize_key(c.key), c)
            for alias in c.aliases or []:
                by_alias.setdefault(alias, c)
                by_alias.setdefault(normalize_key(alias), c)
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
            elif concept.key != entry.key and entry.key not in in_use:
                in_use.discard(concept.key)
                in_use.add(entry.key)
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
        stale = [c for c in existing if c.pk not in used]
        practised = set(MasteryEvent.objects.filter(concept_id__in=[c.pk for c in stale]).values_list(
            "concept_id", flat=True))
        # A name read from a garbled Bangla text layer ("লগািরদম") whose document was re-read: its
        # history moves to the corrected concept ("লগারিদম") and the garbled name goes.
        replay_users: set = set()
        kept = list(saved.values())
        for concept in stale:
            twin = _garbled_twin(concept, kept, course_text) if concept.pk in practised else None
            if twin is None:
                if concept.pk in practised and _BENGALI_RE.search(concept.name or "") \
                        and not _has_word(course_text, unicodedata.normalize("NFC", concept.name)):
                    # No re-read concept: take the word from the text, keep the concept and its history.
                    word = _text_twin(unicodedata.normalize("NFC", concept.name), course_text)
                    if word and normalize_key(word) not in by_key and normalize_key(word) not in saved:
                        logger.info("Concept map of %s: %r read again as %r", course.pk, concept.name, word)
                        concept.name, concept.key = word[:150], normalize_key(word)[:150]
                        concept.save(update_fields=["name", "key", "updated_at"])
                continue
            events = MasteryEvent.objects.filter(concept=concept)
            replay_users |= set(events.values_list("user_id", flat=True))
            events.update(concept=twin)
            practised.discard(concept.pk)
            logger.info("Concept map of %s: history of %r moved to %r", course.pk, concept.name, twin.name)
        # Concepts a student practised stay (their history is kept), unless today's rules
        # say the name is not a concept at all ("content", "student s" from an older extractor).
        Concept.objects.filter(pk__in=[
            c.pk for c in stale if c.pk not in practised or not phrase_ok(c.name, strong=True, defined=True)
        ]).delete()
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
    if replay_users:
        from django.contrib.auth import get_user_model

        from .services import replay

        for user in get_user_model().objects.filter(pk__in=replay_users):
            replay(user, course)  # the moved answers count for the corrected concept
    return BuildResult(concepts=state.concept_count, edges=len(edges), method=method, linked=linked)
