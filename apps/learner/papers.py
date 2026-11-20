"""Past exam papers: text extraction, splitting into questions with marks, concept links.

``process_paper`` runs the pipeline for one uploaded paper:

1. **Text** - the documents' extractors (PDF, DOCX, TXT) read the file.  A
   past paper is not study material: it is never chunked, embedded into the
   tutor's vector store or listed among the course's documents.
2. **Questions** (``segment_paper``) - a heuristic splitter reads the
   numbering ("1.", "1)", "Q1", "Question 1", "(a)", "a)", "(i)", "ii)",
   Bangla ১. and (ক)), the marks ("[5]", "(10 marks)", "5 marks",
   "Marks: 5", "(3+2)", "2×5=10", a bare number in the right margin, Bangla
   digits) and drops headers and instructions ("Time: 3 hours", "Answer any
   five questions", "Section B", "Page 1 of 2").  Sub-questions inherit the
   main number ("2(b)(ii)"); a main question's marks are shared by parts
   that carry none.  When a language model is configured its structured
   split is used only if it quotes the paper and agrees with the heuristic
   on the number of questions and the marks; otherwise the heuristic wins.
3. **Concepts** (``link_questions``) - every question is linked to the
   concepts of the course's concept map with ``apps.learner.linking``:
   concept names in the question (confidence 1.0), in the main question's
   stem (0.7), else TF-IDF similarity (0.3-0.6).  Bangla questions are
   translated with the course glossary first.  Questions without a concept
   are kept: the forecast shows them as "not in your material".
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field

from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, Field

from .models import Concept, PastPaper, PastQuestion, PastQuestionConcept, LinkMethod

logger = logging.getLogger("studymate.learner")

PAPER_QUEUED_KEY = "learner:paper-queued:{}"

# ---------------------------------------------------------------------------
# Heuristic segmentation
# ---------------------------------------------------------------------------
_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
LETTERS = "abcdefgh"
BANGLA_LETTERS = "কখগঘঙচছজ"
ROMANS = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_ROMAN = r"(?:viii|vii|vi|iv|ix|v|x|iii|ii|i)"
_LETTER = r"(?:[a-h]|[কখগঘঙচছজ])"
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "একটি": 1, "দুটি": 2, "দুইটি": 2, "তিনটি": 3, "চারটি": 4, "পাঁচটি": 5, "ছয়টি": 6,
}

_MAIN_RE = re.compile(
    r"^(?:(?:Question|Ques|Q|প্রশ্ন)\s*(?:no\.?|নং)?\s*[.\-:#]?\s*(?P<q>\d{1,2})\s*[.):\-।]?"
    r"|(?P<n>\d{1,2})\s*[.)।](?!\d))(?:\s+|$)(?P<rest>.*)$",
    re.IGNORECASE,
)
_LETTER_RE = re.compile(rf"^(?:\((?P<p>{_LETTER}|[A-H])\)|(?P<b>{_LETTER})[.)])(?:\s+|$)(?P<rest>.*)$")
_ROMAN_RE = re.compile(rf"^(?:\((?P<p>{_ROMAN})\)|(?P<b>{_ROMAN})[.)])(?:\s+|$)(?P<rest>.*)$")
#: A sub-question marker in the middle of a line, after the end of the previous part.
_INLINE_SPLIT_RE = re.compile(rf"(?<=[.?!।\])])\s+(?=\((?:{_LETTER}|{_ROMAN})\)\s)")
_ALTERNATIVE_RE = re.compile(r"^\(?\s*(?:or|অথবা)\s*\)?$", re.IGNORECASE)
_PAGE_RE = re.compile(r"^(?:page\s*\d+(?:\s*(?:of|/)\s*\d+)?|[-–—]\s*\d+\s*[-–—]|\d+\s*/\s*\d+)$", re.IGNORECASE)
_SECTION_RE = re.compile(
    r"^\W*(?:(?:section|group|part)\s*[-–:]?\s*(?P<label>[A-H]|[IVX]{1,4}|\d|one|two|three)\b"
    r"|(?P<bn>[কখগঘ])\s*(?:বিভাগ|অংশ)|(?:বিভাগ|অংশ)\s*[-–:]?\s*(?P<bn2>[কখগঘ]))",
    re.IGNORECASE,
)
_INSTRUCTION_RE = re.compile(
    r"^\W*(?:(?:answer|attempt)\s+(?:any|all|question)"
    r"|(?:time|duration)(?:\s+allowed)?\s*[:\-–]"
    r"|(?:full|total|maximum)\s+marks?\b"
    r"|(?:the\s+)?figures?\s+(?:in|on)\s+the\s+(?:right|left)"
    r"|(?:candidates?|students?|examinees?)\s+(?:are|must|should|will)\b"
    r"|(?:use\s+of\s+)?(?:scientific\s+)?calculators?\b"
    r"|(?:instructions?|n\.\s*b\.?|note)\s*[:\-–]"
    r"|all\s+questions\s+carry"
    r"|সময়|পূর্ণমান|যেকোনো|যে\s*কোন|ডান\s*পাশের|প্রতিটি\s*প্রশ্নের)",
    re.IGNORECASE,
)
_ANY_K_RE = re.compile(r"\bany\s+(?P<k>\d|one|two|three|four|five|six|seven|eight)\b|যেকোনো\s*(?P<bn>\S+টি)",
                       re.IGNORECASE)

_NUM = r"\d{1,3}(?:\.\d{1,2})?"
#: Marks at the end of a line, most specific first.  Matched on a copy of
#: the line with Bangla digits turned into ASCII (the same length, so the
#: match position cuts the original line).
_MARKS_PATTERNS = (
    ("group", re.compile(rf"[\[(]?\s*(?P<a>\d{{1,2}})\s*[x×*]\s*(?P<b>{_NUM})\s*=\s*(?P<m>{_NUM})\s*[\])]?\s*$")),
    ("sum", re.compile(rf"[\[(]\s*(?P<m>{_NUM}(?:\s*\+\s*{_NUM})+)\s*(?:marks?)?\s*[\])]\s*$", re.IGNORECASE)),
    ("bracket", re.compile(rf"[\[(]\s*(?P<m>{_NUM})\s*(?:marks?|নম্বর)?\s*[\])]\s*\.?\s*$", re.IGNORECASE)),
    ("written", re.compile(rf"(?<![\w.])(?P<m>{_NUM})\s*(?:marks?|নম্বর)\s*\.?\s*$", re.IGNORECASE)),
    ("label", re.compile(rf"\bmarks?\s*[:=\-–]\s*(?P<m>{_NUM})\s*\.?\s*$", re.IGNORECASE)),
    ("margin", re.compile(r"(?<=[.?!:;)\]।])\s*(?P<m>\d{1,2}(?:\.5)?)\s*$")),
)
_BARE_MARKS_RE = re.compile(r"^(?P<m>\d{1,2}(?:\.5)?)$")
MAX_MARGIN_MARKS = 40


@dataclass
class Segment:
    """One (sub-)question of a paper."""

    number: str
    text: str
    marks: float | None = None
    context: str = ""
    order: int = 0

    def as_dict(self) -> dict:
        return {"number": self.number, "text": self.text, "marks": self.marks, "context": self.context}


@dataclass
class _Node:
    label: str  # "1", "(a)", "(i)"
    level: int  # 0 main, 1 letter, 2 roman
    key: str = ""  # the letter or roman numeral, for sequence checks
    lines: list[str] = field(default_factory=list)
    marks: float | None = None
    group: tuple[float, float] | None = None  # "2×5=10" -> (2, 5)
    children: list["_Node"] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(line for line in self.lines if line).strip()


def _digits(text: str) -> str:
    return text.translate(_BANGLA_DIGITS)


def _number(value: str | float) -> float:
    return round(float(value), 2)


def split_marks(line: str) -> tuple[str, float | None, tuple[float, float] | None]:
    """``(line without its marks, marks, group factors)`` of one line."""
    plain = _digits(line)
    for kind, pattern in _MARKS_PATTERNS:
        match = pattern.search(plain)
        if not match:
            continue
        if kind == "group":
            return line[:match.start()].rstrip(), _number(match["m"]), (_number(match["a"]), _number(match["b"]))
        if kind == "sum":
            return line[:match.start()].rstrip(), _number(sum(float(p) for p in match["m"].split("+"))), None
        marks = _number(match["m"])
        if kind == "margin" and marks > MAX_MARGIN_MARKS:
            return line, None, None
        return line[:match.start()].rstrip(), marks, None
    return line, None, None


def _any_k(text: str) -> int | None:
    match = _ANY_K_RE.search(text or "")
    if not match:
        return None
    word = (match["k"] or match["bn"] or "").lower()
    if word.isdigit():
        return int(word)
    return _NUMBER_WORDS.get(word)


def _next_ok(keys: str | tuple, previous: str | None, key: str, *, allow_skip: int = 1) -> bool:
    """``key`` follows ``previous`` in ``keys`` (the first one when there is none)."""
    if key not in keys:
        return False
    position = keys.index(key)
    if previous is None or previous not in keys:
        return position <= 1  # (a), or (b) when the stem itself is part (a)
    return 0 < position - keys.index(previous) <= 1 + allow_skip


class _Parser:
    def __init__(self):
        self.roots: list[_Node] = []
        self.header: set[str] = set()
        self.main: _Node | None = None
        self.letter: _Node | None = None
        self.roman: _Node | None = None
        self.last_number = 0
        self.section = ""
        self.prefix = ""
        self.restart_ok = False
        self.alternative = False

    # -- the open node text goes to ---------------------------------------
    @property
    def current(self) -> _Node | None:
        return self.roman or self.letter or self.main

    def _append(self, text: str) -> None:
        node = self.current
        if node is None or not text:
            return
        clean, marks, group = split_marks(text)
        if marks is not None:
            node.marks = _number((node.marks or 0) + marks)
            node.group = group or node.group
        if clean:
            node.lines.append(clean)

    # -- markers -----------------------------------------------------------
    def _open_main(self, number: int, rest: str) -> bool:
        if self.main is None and not self.roots:
            if _INSTRUCTION_RE.match(rest) or number > 20:
                return False
        elif self.alternative and number == self.last_number:
            pass
        elif not (self.last_number < number <= self.last_number + 3):
            if not (self.restart_ok and number <= 2):
                return False
        if self.restart_ok and number <= self.last_number:
            self.prefix = self.section  # numbering restarts in this section: "B1", "B2"
        label = f"{self.prefix}{number}"
        if self.alternative and number == self.last_number:
            label += " (or)"
        node = _Node(label=label, level=0, key=str(number))
        self.roots.append(node)
        self.main, self.letter, self.roman = node, None, None
        self.last_number = number
        self.restart_ok = self.alternative = False
        self._rest(rest)
        return True

    def _open_letter(self, key: str, rest: str) -> bool:
        key_lower = key.lower()
        keys = BANGLA_LETTERS if key in BANGLA_LETTERS else LETTERS
        parent = self.main
        if parent is None:
            parent = _Node(label="", level=0)
            self.roots.append(parent)
            self.main = parent
        previous = parent.children[-1].key if parent.children else None
        repeat = self.alternative and previous == key_lower
        if not repeat and not _next_ok(keys, previous, key_lower):
            return False
        node = _Node(label=f"({key_lower})" + (" (or)" if repeat else ""), level=1, key=key_lower)
        parent.children.append(node)
        self.letter, self.roman = node, None
        self.alternative = False
        self._rest(rest)
        return True

    def _open_roman(self, key: str, rest: str) -> bool:
        parent = self.letter or self.main
        if parent is None:
            return False
        previous = parent.children[-1].key if parent.children else None
        if previous is not None and previous not in ROMANS:
            return False
        if not _next_ok(ROMANS, previous, key, allow_skip=0):
            return False
        node = _Node(label=f"({key})", level=2, key=key)
        parent.children.append(node)
        self.roman = node
        self._rest(rest)
        return True

    def _rest(self, rest: str) -> None:
        """What follows a marker on the same line: more markers, then text."""
        rest = rest.strip()
        if not rest:
            return
        letter = _LETTER_RE.match(rest)
        if letter and self.roman is None and self.letter is None and self._open_letter(
                letter["p"] or letter["b"], letter["rest"]):
            return
        roman = _ROMAN_RE.match(rest)
        if roman and self.roman is None and self._open_roman(roman["p"] or roman["b"], roman["rest"]):
            return
        self._append(rest)

    # -- one line ----------------------------------------------------------
    def feed(self, raw: str) -> None:
        line = raw.strip()
        if not line:
            return
        plain = _digits(line)
        if _PAGE_RE.match(plain) or (self.roots and line in self.header):
            return
        if _ALTERNATIVE_RE.match(line):
            self.alternative = True
            return
        section = _SECTION_RE.match(line)
        main = _MAIN_RE.match(plain)
        if section and not main:
            label = section["label"] or section["bn"] or section["bn2"] or ""
            self.section = label.upper() if label.isascii() else label
            self.restart_ok = True
            if not self.roots:
                self.header.add(line)
            return
        if main:
            number = int(main["q"] or main["n"])
            rest = line[main.start("rest"):]
            if self._open_main(number, rest):
                return
        if self.main is not None:
            roman = _ROMAN_RE.match(line)
            if roman and self._open_roman(roman["p"] or roman["b"], roman["rest"]):
                return
            letter = _LETTER_RE.match(line)
            if letter and self._open_letter(letter["p"] or letter["b"], letter["rest"]):
                return
        if not self.roots:
            self.header.add(line)
            return
        if _INSTRUCTION_RE.match(line) and self.current is not None and self.current.lines:
            return
        bare = _BARE_MARKS_RE.match(plain)
        if bare and self.current is not None and self.current.marks is None:
            self.current.marks = _number(bare["m"])
            return
        self._append(line)


def _explicit_total(node: _Node) -> float | None:
    if node.marks is not None:
        return node.marks
    if node.children:
        totals = [_explicit_total(child) for child in node.children]
        if all(total is not None for total in totals):
            return round(sum(totals), 2)
    return None


def _part_share(node: _Node, unknown: int) -> float | None:
    """The marks each unmarked part of ``node`` gets."""
    marks = node.marks
    if marks is None or unknown == 0:
        return None
    known = sum(t for t in (_explicit_total(c) for c in node.children) if t is not None)
    k = _any_k(node.text)
    if node.group:
        a, b = node.group
        count = len(node.children)
        if k == a or count == a:
            return b
        if k == b or count == b:
            return a
        return round(marks / (k or count), 2)
    if k and known == 0 and k < len(node.children):
        return round(marks / k, 2)
    remaining = marks - known
    return round(remaining / unknown, 2) if remaining > 0 else None


def _leaves(node: _Node, prefix: str, context: list[str], inherited: float | None, out: list[Segment]) -> None:
    label = prefix + node.label
    if not node.children:
        text = node.text
        if text:
            marks = node.marks if node.marks is not None else inherited
            out.append(Segment(number=label, text=text, marks=marks, context=" ".join(c for c in context if c)))
        return
    # "2. Define X. [2]  (b) Explain Y." - the stem is part (a).
    first = node.children[0].key
    if node.text and first in ("b", "খ", "ii"):
        implicit = "a" if first == "b" else ("ক" if first == "খ" else "i")
        node.children.insert(0, _Node(label=f"({implicit})", level=node.level + 1, key=implicit,
                                      lines=list(node.lines), marks=node.marks))
        node.lines, node.marks = [], None
    unknown = [c for c in node.children if _explicit_total(c) is None]
    share = _part_share(node, len(unknown))
    if share is None and inherited is not None and node.marks is None:
        share = round(inherited / len(unknown), 2) if unknown else None
    for child in node.children:
        _leaves(child, label, context + [node.text], share if child in unknown else None, out)


def segment_text(text: str) -> list[Segment]:
    """Split a paper's text into its (sub-)questions with marks (no model)."""
    text = unicodedata.normalize("NFC", text or "")
    parser = _Parser()
    for raw in text.splitlines():
        for line in _INLINE_SPLIT_RE.split(raw):
            parser.feed(line)
    segments: list[Segment] = []
    for root in parser.roots:
        _leaves(root, "", [], None, segments)
    for order, segment in enumerate(segments):
        segment.order = order
        segment.number = segment.number[:30]
    return segments


def total_marks(segments) -> float:
    return round(sum(s.marks or 0 for s in segments), 2)


_FULL_MARKS_RE = re.compile(r"(?:full|total|maximum)\s+marks?\s*[:=\-–]?\s*(?P<m>\d{1,3})\b|পূর্ণমান\s*[:=\-–]?\s*(?P<bn>\d{1,3})",
                            re.IGNORECASE)


def parse_full_marks(text: str) -> float | None:
    """The "Full marks: 70" of a paper's header (``None`` when not printed)."""
    head = "\n".join(_digits(text or "").splitlines()[:40])
    match = _FULL_MARKS_RE.search(head)
    if not match:
        return None
    value = float(match["m"] or match["bn"])
    return value if 0 < value <= 500 else None


# ---------------------------------------------------------------------------
# Model segmentation, checked against the heuristic
# ---------------------------------------------------------------------------
class PaperQuestionOut(BaseModel):
    number: str = Field(max_length=30, description='The printed number of the (sub-)question, e.g. "2(b)(ii)".')
    text: str = Field(min_length=1, max_length=3000, description="The question exactly as written.")
    marks: float | None = Field(default=None, ge=0, le=200, description="Its marks; null when not shown.")


class PaperSegmentation(BaseModel):
    questions: list[PaperQuestionOut] = Field(default_factory=list, max_length=200)


SEGMENT_SYSTEM = (
    "You split university exam papers into their questions. You copy text exactly and never invent questions."
)
SEGMENT_PROMPT = """Split this exam paper into its questions.

Return every answerable (sub-)question: when a question has parts (a), (b) or (i), (ii), return each part
separately with the full number, like "2(b)" or "2(b)(ii)". Copy the text of the part exactly as written,
without its number and without its marks. Give its marks as a number, or null when the paper does not show
them; when only the main question shows marks, share them evenly among its parts. Ignore the header,
instructions ("Answer any five", "Time: 3 hours", "Full marks"), section titles and page numbers.

Exam paper:
<<<PAPER
{paper}
PAPER>>>"""


@dataclass
class SegmentResult:
    segments: list[Segment]
    method: str  # PastPaper.Segmenter
    model_name: str = ""


_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(unicodedata.normalize("NFC", text or ""))]


def _grounded(question_text: str, paper_words: set[str]) -> bool:
    words = _words(question_text)
    if not words:
        return False
    return sum(1 for w in words if w in paper_words) / len(words) >= 0.8


def model_agrees(model: list[Segment], heuristic: list[Segment], text: str) -> bool:
    """The model's split quotes the paper and matches the heuristic's count and marks."""
    if not model:
        return False
    paper_words = set(_words(text))
    if not all(_grounded(s.text, paper_words) for s in model):
        return False
    if not heuristic:
        return True
    n_model, n_rule = len(model), len(heuristic)
    if abs(n_model - n_rule) > max(1, round(0.2 * n_rule)):
        return False
    rule_total, model_total = total_marks(heuristic), total_marks(model)
    if rule_total > 0:
        return abs(model_total - rule_total) <= max(1.0, 0.1 * rule_total)
    return True


def _model_segments(output: PaperSegmentation) -> list[Segment]:
    segments = []
    for order, item in enumerate(output.questions):
        number = re.sub(r"\s+", "", _digits(item.number or ""))[:30] or str(order + 1)
        text = re.sub(r"\s+", " ", item.text or "").strip()
        if text:
            marks = None if item.marks is None else _number(item.marks)
            segments.append(Segment(number=number, text=text, marks=marks, order=len(segments)))
    return segments


def segment_paper(text: str, *, client=None, use_llm: bool | None = None) -> SegmentResult:
    """Split ``text`` into questions: the model's split when it checks out, else the heuristic's."""
    heuristic = segment_text(text)
    use_llm = bool(getattr(settings, "FORECAST_LLM_SEGMENTATION", True)) if use_llm is None else use_llm
    if not use_llm or not (text or "").strip():
        return SegmentResult(heuristic, PastPaper.Segmenter.HEURISTIC)
    if client is None:
        from apps.ai_engine.gemini_client import GeminiClient

        client = GeminiClient()
    if getattr(client, "use_fallback", False):
        return SegmentResult(heuristic, PastPaper.Segmenter.HEURISTIC)
    limit = int(getattr(settings, "FORECAST_MAX_PAPER_CHARS", 30000))
    try:
        output = client.generate_structured(
            SEGMENT_PROMPT.format(paper=text[:limit].replace("PAPER>>>", "PAPER >>>")),
            pydantic_model=PaperSegmentation, system_instruction=SEGMENT_SYSTEM, temperature=0.0,
            max_output_tokens=8192, max_repairs=1,
        )
    except Exception:  # noqa: BLE001 - the heuristic is always there
        logger.warning("Past-paper segmentation by the model failed; using the heuristic.", exc_info=True)
        return SegmentResult(heuristic, PastPaper.Segmenter.HEURISTIC)
    if getattr(client, "use_fallback", False) or not isinstance(output, PaperSegmentation):
        return SegmentResult(heuristic, PastPaper.Segmenter.HEURISTIC)
    model = _model_segments(output)
    if not model_agrees(model, heuristic, text):
        logger.info("The model's split of a past paper (%d questions) disagreed with the heuristic (%d).",
                    len(model), len(heuristic))
        return SegmentResult(heuristic, PastPaper.Segmenter.HEURISTIC)
    # The model's text, with the heuristic's stems when the numbers line up.
    contexts = {s.number: s.context for s in heuristic}
    for segment in model:
        segment.context = contexts.get(segment.number, "")
    return SegmentResult(model, PastPaper.Segmenter.LLM, str(getattr(client, "active_model", "") or "")[:100])


# ---------------------------------------------------------------------------
# Concept links
# ---------------------------------------------------------------------------
_BENGALI_RE = re.compile(r"[\u0980-\u09ff]")


def _translator(course):
    """A function turning Bangla question text into English terms (course glossary first)."""
    from apps.ai_engine.language import Lexicon, fallback_translate

    from .glossary import translation_map

    try:
        glossary = translation_map(course.pk)
    except Exception:  # noqa: BLE001 - the glossary only helps
        logger.warning("Could not read the glossary of course %s", course.pk, exc_info=True)
        glossary = {}
    lexicon = Lexicon(glossary=glossary)
    return lambda text: fallback_translate(text, lexicon) if _BENGALI_RE.search(text or "") else ""


def question_concepts(index, question, translate=None) -> list[tuple[Concept, float, str]]:
    """``[(concept, confidence, method)]`` of one past question, strongest first."""
    from .linking import concept_links

    stem, context = question.text, question.context
    if translate is not None:
        stem = f"{stem} {translate(stem)}".strip()
        context = f"{context} {translate(context)}".strip()
    return concept_links(index, topic="", stem=stem, answer=context)


def link_questions(course, questions=None) -> int:
    """(Re)link the course's past questions (or the ones given) to its concepts; returns the links made."""
    from .linking import ConceptIndex

    concepts = list(Concept.objects.filter(course=course))
    if questions is None:
        questions = PastQuestion.objects.filter(course=course)
    questions = list(questions)
    rows: list[PastQuestionConcept] = []
    if concepts and questions:
        index = ConceptIndex(concepts)
        translate = _translator(course)
        for question in questions:
            for concept, confidence, method in question_concepts(index, question, translate):
                rows.append(PastQuestionConcept(question=question, concept=concept,
                                                confidence=round(float(confidence), 3), method=method))
    with transaction.atomic():
        PastQuestionConcept.objects.filter(question__in=questions).exclude(method=LinkMethod.MANUAL).delete()
        PastQuestionConcept.objects.bulk_create(rows, ignore_conflicts=True)
        PastPaper.objects.filter(pk__in={q.paper_id for q in questions}).update(linked_at=timezone.now())
    return len(rows)


def relink_if_stale(course) -> bool:
    """Relink the course's papers when the concept map was rebuilt after they were linked."""
    from .models import ConceptMap

    built_at = ConceptMap.objects.filter(course=course).values_list("built_at", flat=True).first()
    ready = PastPaper.objects.filter(course=course, status=PastPaper.Status.READY)
    stale = ready.filter(linked_at__isnull=True)
    if built_at is not None:
        stale = stale | ready.filter(linked_at__lt=built_at)
    if not stale.exists():
        return False
    link_questions(course, PastQuestion.objects.filter(paper__in=ready))
    return True


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------
def extract_paper_text(paper: PastPaper) -> str:
    """The paper's text, page after page (raises ``ExtractionError``)."""
    from apps.ai_engine.extractors import ExtractionError, extract_text

    tmp_path = None
    try:
        try:
            path = paper.file.path
            if not os.path.exists(path):
                path = None
        except Exception:  # noqa: BLE001 - remote storage has no local path
            path = None
        if path is None:
            fd, tmp_path = tempfile.mkstemp(suffix=os.path.splitext(paper.file.name or "")[1])
            os.close(fd)
            with open(tmp_path, "wb") as out, paper.file.open("rb") as src:
                shutil.copyfileobj(src, out)
            path = tmp_path
        pages = extract_text(path, paper.file_type, max_pages=int(settings.FORECAST_MAX_PAPER_PAGES))
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    if len(pages) > int(settings.FORECAST_MAX_PAPER_PAGES):
        raise ExtractionError(f"A past paper may have at most {settings.FORECAST_MAX_PAPER_PAGES} pages.")
    text = "\n".join(unicodedata.normalize("NFC", page_text) for _number, page_text in pages if page_text)
    if not text.strip():
        # A scanned PDF was already read by the model (or refused with its own message).
        raise ExtractionError("No readable text was found in this paper.")
    return text


def _model_allowed(user) -> bool:
    """Splitting a paper has no daily count of its own: only the daily cost cap applies."""
    from apps.core.usage import VOICE, QuotaExceeded, enforce_quota

    try:
        enforce_quota(user, VOICE)
    except QuotaExceeded:
        return False
    return True


def _fail(paper: PastPaper, message: str) -> PastPaper:
    paper.status = PastPaper.Status.FAILED
    paper.status_message = message[:255]
    paper.save(update_fields=["status", "status_message", "updated_at"])
    return paper


def process_paper(paper: PastPaper, *, client=None, use_llm: bool | None = None) -> PastPaper:
    """Extract, split and link one paper; the paper ends ``ready`` or ``failed`` (never raises)."""
    from apps.ai_engine.extractors import ExtractionError
    from apps.core.models import UsageEvent
    from apps.core.usage import UsageCollector, record_ai_usage, track_ai_usage

    paper.status, paper.status_message = PastPaper.Status.PROCESSING, "Reading the paper..."
    paper.save(update_fields=["status", "status_message", "updated_at"])
    reading = UsageCollector()  # a scanned paper's pages are read by the model
    try:
        with reading.activate():
            text = paper.text or extract_paper_text(paper)
        use_llm = bool(getattr(settings, "FORECAST_LLM_SEGMENTATION", True)) if use_llm is None else use_llm
        with track_ai_usage() as collector:
            result = segment_paper(text, client=client, use_llm=use_llm and _model_allowed(paper.owner))
        if collector.calls or reading.calls:
            record_ai_usage(
                paper.owner, UsageEvent.EventType.AI_CALL, course=paper.course,
                description=f"Past paper split: {paper.label}"[:255],
                metadata={"feature": "past_paper_segmentation", "paper": paper.pk, "method": result.method},
                collector=collector, calls=reading.claim(),
            )
        if not result.segments:
            paper.text = text
            paper.save(update_fields=["text", "updated_at"])
            return _fail(paper, "No numbered questions were found in this paper.")
        with transaction.atomic():
            PastQuestion.objects.filter(paper=paper).delete()
            questions = PastQuestion.objects.bulk_create([
                PastQuestion(paper=paper, course=paper.course, number=s.number, order=s.order, text=s.text,
                             context=s.context, marks=s.marks)
                for s in result.segments
            ])
            paper.text = text
            paper.segmenter, paper.model_name = result.method, result.model_name
            paper.question_count = len(questions)
            paper.total_marks = total_marks(result.segments)
            paper.full_marks = parse_full_marks(text)
            paper.status, paper.status_message = PastPaper.Status.READY, ""
            paper.processed_at = timezone.now()
            paper.save()
        link_questions(paper.course, PastQuestion.objects.filter(paper=paper))
        paper.refresh_from_db()
        logger.info("Past paper %s: %d questions (%s), %.1f marks", paper.pk, paper.question_count,
                    paper.segmenter, paper.total_marks)
        return paper
    except ExtractionError as exc:
        if reading.calls:  # pages read before the failure are billed all the same
            try:
                record_ai_usage(
                    paper.owner, UsageEvent.EventType.AI_CALL, course=paper.course,
                    description=f"Past paper reading: {paper.label}"[:255],
                    metadata={"feature": "past_paper_reading", "paper": paper.pk}, collector=reading,
                )
            except Exception:  # noqa: BLE001 - billing must not hide the failure
                logger.exception("Could not record the reading of past paper %s", paper.pk)
        return _fail(paper, str(exc) or "The paper could not be read.")
    except Exception:  # noqa: BLE001 - recorded on the paper
        logger.exception("Processing past paper %s failed", paper.pk)
        return _fail(paper, "The paper could not be processed.")


@shared_task(name="learner.process_past_paper", ignore_result=True)
def process_past_paper_task(paper_id: str) -> dict:
    """Process one past paper (missing papers are skipped)."""
    cache.delete(PAPER_QUEUED_KEY.format(paper_id))
    paper = PastPaper.objects.select_related("course", "owner").filter(pk=paper_id).first()
    if paper is None:
        return {"status": "missing", "paper": paper_id}
    paper = process_paper(paper)
    return {"status": paper.status, "paper": paper_id, "questions": paper.question_count}


def queue_paper(paper: PastPaper) -> bool:
    """Queue ``paper`` for processing (Celery, else a thread, else inline as in the tests)."""
    from .tasks import _dispatch

    return _dispatch(process_past_paper_task, PAPER_QUEUED_KEY.format(paper.pk), str(paper.pk))
