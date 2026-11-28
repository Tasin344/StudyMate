"""Deterministic quiz questions for the local fallback provider.

Without a Gemini key the quiz is written here.  This is not a language
model, so it works the way a teacher writing a quick quiz from lecture notes
would:

1. Read the material as *sentences*.  Hard-wrapped lines are joined back
   together; headings, list fragments, code, URLs and short fragments are set
   aside and never become a question.
2. Find the material's *key terms*: the subjects of its sentences ("Active
   recall means ..."), terms it names ("... is called X"), headings,
   capitalised names and phrases that recur across the material.
3. Write the questions from them:

   * multiple choice is a cloze: a key term is blanked out of a sentence and
     the options are that term plus three other key terms of a similar shape.
     When the material has too few terms for honest distractors, the question
     asks which description fits a term instead;
   * true/false uses real sentences; half of them are made false by swapping
     the sentence's key term for another key term (never by negating it);
   * short answer asks to explain a term, with its defining sentence as the
     model answer and the sentence's clauses as the rubric.

Bengali-script sentences are set aside by the English writer and written by
:class:`_BengaliWriter`: its key terms are the terms the material defines
("X হলো ...", "... তাকে X বলে") or glosses in English ("ক্লোরোফিল
(chlorophyll)"), true/false swaps one of them for another, short answers ask
to explain a defined term and multiple choice blanks a term when the
material has four of them.

Every choice is ordered by explicit keys and stable digests (never
``hash()``, which is salted per process), so the same material always gives
the same quiz.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field

from .dev_provider import _STOP_WORDS, _is_token_char, tokenize
from .quiz_freshness import SeenQuestions, fingerprint

BLANK = "______"
ELLIPSIS = "…"
#: Longest stem, ellipsis included; longer sentences are shortened at a word.
STEM_LIMIT = 160
#: Longest option of a "which of these describes" question.
OPTION_LIMIT = 100
#: Sentences shorter than this are fragments, not quiz material.
MIN_SENTENCE_WORDS = 6
MAX_SENTENCE_WORDS = 60
#: Longest key term, in words.
MAX_TERM_WORDS = 3

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------

_FUNCTION_WORDS = frozenset(
    """
    a about above after again against all almost along already also although always am
    among an and another any anyone anything are around as at away back be because been
    before behind being below between both but by can cannot could did do does doing done
    down during each either else enough even ever every everyone everything few for from
    further had has have having he her here hers him his how however i if in instead into
    is it its itself just least less like many may me might more most much must my near
    never next no nor not now of off often on once one only onto or other others otherwise
    our ours out over own per perhaps quite rather really same shall she should since so
    some someone something sometimes still such than that the their theirs them themselves
    then there therefore these they this those though through throughout thus to together
    too toward towards under until up upon us usually very via was we well were what
    whatever when whenever where whether which while who whom whose why will with within
    without would yet you your yours yourself two three four five six seven eight nine ten
    first second third last
    """.split()
)

#: Words too vague to be a key term on their own.
_GENERIC_WORDS = frozenset(
    """
    able actually best better big certain clear common content different easy example
    examples exactly fact facts good great hard harder idea ideas important information
    kind kinds large largely little long lot lots main material materials mostly new old
    part parts particular possible quick quickly real right several short similar simple
    simply small specific sure thing things time times true type types various way ways
    whole wrong minute minutes hour hours day days week weeks month months year years
    today tomorrow yesterday night todo fixme tbd
    """.split()
)

#: Words that are (almost) always verbs.  Their inflected forms end the
#: subject of a sentence and split noun phrases apart.
_VERB_BASES = """
    absorb accept achieve add affect allow apply argue arrive ask assume attach avoid
    become begin believe belong break bring build calculate carry cause choose claim
    close combine compare compute connect consider consist contain continue convert create
    decide decrease define depend describe detect determine develop differ divide encode
    enable encourage ensure enter estimate exist expand expect explain express extend fade
    fail fall feel fill find follow forget generate get give go grow happen hear help hide hold
    identify ignore imagine improve include increase indicate involve join keep know lead
    learn leave let lie look lose make mean measure meet mix move need notice obtain occur
    offer open pass pay perform pick prefer prepare present prevent produce protect prove
    provide put raise reach read realise realize receive recognise recognize reduce refer
    reflect regulate relate release rely remain remember remove repeat replace represent
    require reset resolve respond retrieve reveal rise save say see seem select send
    separate serve show sit solve speak split spread stand stay stop store strengthen suggest
    support suppose take talk teach tell tend think transfer transform translate travel
    treat try understand upload use vary want wear write beat ground
""".split()

_IRREGULAR_VERB_FORMS = frozenset(
    """
    is are was were be been being am has have had having does did done doing made took
    taken gave given found kept held wrote written led grew grown lost sent built
    understood drew drawn broke broken spent rose risen drove driven bought chose chosen
    became shown seen saw known knew thought told brought began begun felt left meant said
    got gotten went gone came ran paid sat spoke spoken lay fell fallen taught stood hid
    hidden heard forgot forgotten stopped
    """.split()
)


def _inflections(base: str) -> set[str]:
    """``base`` with its third-person and past forms (not ``-ing``: gerunds are often nouns)."""
    if base.endswith("y") and base[-2:-1] not in set("aeiou"):
        return {base, base[:-1] + "ies", base[:-1] + "ied"}
    if base.endswith(("s", "sh", "ch", "x", "z", "o")):
        return {base, base + "es", base + "ed"}
    if base.endswith("e"):
        return {base, base + "s", base + "d"}
    return {base, base + "s", base + "ed"}


_VERB_FORMS = frozenset(
    {form for base in _VERB_BASES for form in _inflections(base)} | _IRREGULAR_VERB_FORMS
)

#: Words that never belong to a key term.
_TERM_STOP = frozenset(_STOP_WORDS | _FUNCTION_WORDS | _GENERIC_WORDS | _VERB_FORMS)

_DETERMINERS = frozenset(
    "a an the this that these those its their your our his her my each every some any "
    "many most several all no both either".split()
)
#: Words after which the phrase before them is the sentence's subject.
_SUBJECT_ENDERS = frozenset(
    "is are was were has have had can could will would may might must should shall "
    "does do did also often usually always never".split()
)
#: Verbs that make "<subject> <verb> ..." a definition of the subject.
_DEFINING_VERBS = frozenset(
    "is are means mean refers describes defines denotes represents involves".split()
)
#: Words that introduce an opening phrase ("In StudyMate, active recall ...").
_OPENERS = frozenset(
    "in on at for during after before with without when if because although while since "
    "unlike like as by from through once whenever to".split()
)
#: Sentences opening with these lean on the previous sentence ("It feels ...").
_ANAPHORA = frozenset("it this these they that those he she such there here".split())
#: Words that name the term they precede ("... is called retrieval-augmented generation").
_NAMING_WORDS = frozenset("called termed named".split())
#: Plurals without an ``-s``.
_IRREGULAR_PLURALS = frozenset(
    "mitochondria bacteria data criteria phenomena media people children men women "
    "teeth feet mice".split()
)
_ABBREVIATIONS = frozenset(
    "e.g i.e etc vs cf al approx fig figs eq eqs no nos dr mr mrs ms prof st jr sr inc "
    "ltd co dept ch sec vol pp ca".split()
)
#: Words a one-clause sentence is split at for its rubric.
_RUBRIC_SPLITS = frozenset(
    "in into for of with from by on to during after before between across through over "
    "under within without".split()
)

# --------------------------------------------------------------------------
# Reading the material
# --------------------------------------------------------------------------

_RULE_RE = re.compile(r"^\s*([=\-~^*_#+])\1{2,}\s*$")
_ATX_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
_BULLET_RE = re.compile(r"^\s*(?:[-*+•‣◦▪●○■□–—]|\(?\d{1,3}[.)]|\(?[a-z][.)])\s+")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\w+", re.IGNORECASE)
_CODE_RE = re.compile(
    r"[{}<>`|\\]|[=!<>]=|=>|->|::|&&|\s=\s"
    r"|^\s*(?:def|class)\s+\w+\s*[(:]"
    r"|^\s*(?:import\s+[\w.]+\s*$|from\s+[\w.]+\s+import\s)"
    r"|\b[a-z]+_[a-z_]+\b"
)
_STATEMENT_END_RE = re.compile(r"[.!।][\"'”’)\]]*$")
_LINE_END_RE = re.compile(r"[.!?।,;:\-–—][\"'”’)\]]*$")
_BOUNDARY_RE = re.compile(r"([.!?।])([\"'”’)\]]*)\s+")
_HEADING_NUMBER_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*[.)]?|[IVX]+\.|chapter\s+\d+:?)\s+", re.IGNORECASE)
_HEADING_PARTS_RE = re.compile(r"\s*[,:;/&–—]\s*|\s+-\s+|\s+(?:and|or|vs\.?)\s+", re.IGNORECASE)


def _looks_like_code(text: str) -> bool:
    if _CODE_RE.search(text):
        return True
    symbols = sum(1 for char in text if char in "()[]=;_")
    return symbols / max(len(text), 1) > 0.08


def _opens_sentence(text: str) -> bool:
    first = text.lstrip("\"'“‘(")[:1]
    return bool(first) and first.isalnum() and not first.islower()


def _is_title_line(line: str) -> bool:
    """A short line that is a heading rather than part of a sentence."""
    words = line.split()
    return (
        1 <= len(words) <= 10
        and len(line) <= 70
        and _opens_sentence(line)
        and not _LINE_END_RE.search(line)
        and words[-1].lower() not in _FUNCTION_WORDS
    )


def _passage_units(text: str) -> list[tuple[str, str]]:
    """Split a passage into ``(kind, text)`` units: ``heading``, ``item`` or ``para``.

    Wrapped lines are joined back into paragraphs; code (fenced, indented or
    symbol-heavy lines) is dropped.
    """
    units: list[tuple[str, str]] = []
    buffer: list[str] = []
    kind = "para"
    fenced = False

    def flush() -> None:
        nonlocal kind
        if buffer:
            units.append((kind, " ".join(buffer)))
            buffer.clear()
        kind = "para"

    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for index, raw in enumerate(lines):
        line = raw.strip()
        if _FENCE_RE.match(raw):
            flush()
            fenced = not fenced
            continue
        if fenced:
            continue
        if not line:
            flush()
            continue
        if _RULE_RE.match(raw):
            heading = buffer.pop() if buffer else ""
            flush()
            if heading:
                units.append(("heading", heading))
            continue
        if _ATX_RE.match(raw):
            flush()
            units.append(("heading", _ATX_RE.sub("", raw).strip(" #")))
            continue
        if _looks_like_code(line) or (raw[:1] == "\t" or raw.startswith("    ")) and not buffer:
            flush()
            continue
        bullet = _BULLET_RE.match(raw)
        if bullet:
            flush()
            kind = "item"
            buffer.append(raw[bullet.end():].strip())
            continue
        following = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if (
            _is_title_line(line)
            and (not buffer or _STATEMENT_END_RE.search(buffer[-1]))
            and (not following or _opens_sentence(following))
        ):
            flush()
            units.append(("heading", line))
            continue
        buffer.append(line)
    flush()
    return units


def _split_sentences(paragraph: str) -> list[str]:
    """Split a paragraph at sentence ends, not at abbreviations or initials."""
    sentences: list[str] = []
    start = 0
    for match in _BOUNDARY_RE.finditer(paragraph):
        rest = paragraph[match.end():]
        if not rest or rest[0].islower():
            continue
        if match.group(1) == ".":
            before = paragraph[start:match.start()].split()
            last = before[-1].lower() if before else ""
            if last in _ABBREVIATIONS or (len(last) == 1 and last.isalpha()):
                continue
        sentences.append(paragraph[start:match.end(2)].strip())
        start = match.end()
    tail = paragraph[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def _is_quiz_sentence(sentence: str) -> bool:
    """Whole statements only: no fragments, questions, code or links."""
    words = sentence.split()
    if not MIN_SENTENCE_WORDS <= len(words) <= MAX_SENTENCE_WORDS:
        return False
    if not _opens_sentence(sentence) or not _STATEMENT_END_RE.search(sentence):
        return False
    if _URL_RE.search(sentence) or _looks_like_code(sentence) or "__" in sentence:
        return False
    # Combining marks count as letters: they carry the vowels of Bengali.
    letters = sum(1 for char in sentence if char.isalpha() or _is_token_char(char) and not char.isdigit())
    return letters >= 0.6 * len(sentence)


@dataclass(frozen=True)
class _Token:
    surface: str
    lower: str
    start: int
    end: int
    stop: bool


def _tokens(text: str) -> list[_Token]:
    """Words with their offsets; hyphens and apostrophes inside a word are kept."""
    found: list[_Token] = []
    index, size = 0, len(text)
    while index < size:
        if not (text[index].isalpha() or text[index].isdigit()):
            index += 1
            continue
        end = index + 1
        while end < size:
            char = text[end]
            if _is_token_char(char):
                end += 1
            elif char in "-'’" and end + 1 < size and _is_token_char(text[end + 1]):
                end += 2
            else:
                break
        surface = text[index:end]
        lower = surface.lower()
        stop = (
            lower in _TERM_STOP
            or "'" in lower
            or "’" in lower
            or not any(char.isalpha() for char in surface)
            or (len(surface) < 3 and not _is_acronym(surface))
        )
        found.append(_Token(surface, lower, index, end, stop))
        index = end
    return found


def _is_acronym(word: str) -> bool:
    """``RAG``, ``SM-2``, ``StudyMate``: written with capitals or digits inside."""
    if any(char.isdigit() for char in word) and any(char.isalpha() for char in word):
        return True
    letters = [char for char in word if char.isalpha()]
    if len(letters) >= 2 and all(char.isupper() for char in letters):
        return len(letters) <= 5
    return any(char.isupper() for char in word[1:])


def _joined(text: str, left: _Token, right: _Token) -> bool:
    """True when only whitespace separates two words."""
    return not text[left.end:right.start].strip()


def _digest(*parts: str) -> int:
    payload = "\x1f".join(parts).encode("utf-8")
    return int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), "big")


def _flat(text: str) -> str:
    return " ".join((text or "").split())


def _capitalise(text: str) -> str:
    return text[:1].upper() + text[1:]


def _vowel_initial(text: str) -> bool:
    """Whether ``text`` takes "an" (by its first letter: good enough for a distractor)."""
    return text[:1].lower() in {"a", "e", "i", "o", "u"}


# --------------------------------------------------------------------------
# Key terms
# --------------------------------------------------------------------------


@dataclass
class _Term:
    key: str
    words: tuple[str, ...]
    units: set[int] = field(default_factory=set)
    surfaces: Counter = field(default_factory=Counter)
    opening_surfaces: Counter = field(default_factory=Counter)
    proper_votes: int = 0
    lower_votes: int = 0
    subject: int = 0
    defined: bool = False
    heading: bool = False
    display: str = ""
    score: float = 0.0

    @property
    def proper(self) -> bool:
        return self.proper_votes > self.lower_votes

    @property
    def tier(self) -> int | None:
        """0 for a key term, 1 for a recurring word (a distractor of last resort), else ``None``."""
        word = self.words[0]
        surface = next(iter(self.surfaces or self.opening_surfaces), word)
        if len(self.words) == 1 and len(word) < 4 and not _is_acronym(surface):
            return None
        if self.subject or self.defined or self.heading or self.proper:
            return 0
        if len(self.units) < 2:
            return None
        if len(self.words) == 1 and (len(word) < 5 or word.endswith(("ed", "ly"))):
            return None
        noun_like = len(self.words) > 1 or not word.endswith("ing")
        return 0 if len(self.units) >= 3 and noun_like else 1

    def finish(self) -> None:
        """Pick the display form and score of a qualified term."""
        if self.surfaces:
            self.display = sorted(self.surfaces.items(), key=lambda item: (-item[1], item[0].isupper(), item[0]))[0][0]
        else:
            opening = sorted(self.opening_surfaces.items(), key=lambda item: (-item[1], item[0]))[0][0]
            first = opening.split()[0]
            self.display = opening if self.proper or _is_acronym(first) else opening[:1].lower() + opening[1:]
        self.score = (
            len(self.units)
            + 3 * self.defined
            + 2 * min(self.subject, 2)
            + 1.5 * self.heading
            + self.proper
            + 0.5 * (len(self.words) - 1)
        )

    @property
    def shape(self) -> tuple[bool, int, bool, bool, int]:
        last = self.display.split()[-1].lower()
        plural = (last.endswith("s") and not last.endswith(("ss", "us", "is"))) or last in _IRREGULAR_PLURALS
        return self.proper, len(self.words), plural, last.endswith("ing"), len(self.display)


def _singular(word: str) -> str:
    """Fold a plural onto its singular (a stemmer would also merge different words)."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _term_key(words: list[str] | tuple[str, ...]) -> str:
    return " ".join(_singular(word.lower()) for word in words)


def _shape_distance(left: _Term, right: _Term) -> float:
    a, b = left.shape, right.shape
    return 4 * (a[0] != b[0]) + 2 * abs(a[1] - b[1]) + 2 * (a[2] != b[2]) + 1.5 * (a[3] != b[3]) + abs(a[4] - b[4]) / 6


def _overlap(left: _Term, right: _Term) -> bool:
    """True when one term contains the other (``energy`` / ``chemical energy``)."""
    a, b = left.key.split(), right.key.split()
    if len(a) > len(b):
        a, b = b, a
    return any(b[index:index + len(a)] == a for index in range(len(b) - len(a) + 1))


@dataclass
class _Target:
    """A key term at a place in a sentence."""

    term: _Term
    start: int
    end: int
    subject: bool

    def surface(self, sentence: "_Sentence") -> str:
        return sentence.text[self.start:self.end]


@dataclass
class _Sentence:
    text: str
    context: dict
    order: int
    tokens: list[_Token]
    subject: tuple[int, int, str] | None = None
    targets: list[_Target] = field(default_factory=list)

    @property
    def defining(self) -> bool:
        return bool(self.subject) and self.subject[2] in _DEFINING_VERBS

    @property
    def penalty(self) -> int:
        """How much a sentence leans on context or is awkward as a stem."""
        first = self.tokens[0].lower if self.tokens else ""
        pronouns = any(token.lower in {"it", "them", "they"} for token in self.tokens)
        return (
            (len(self.text) > STEM_LIMIT)
            + 2 * (first in _ANAPHORA)
            + pronouns
            + ("?" in self.text)
        )

    @property
    def quality(self) -> float:
        """How testable the sentence is: a definition of a key term scores highest."""
        best = 0.0
        for target in self.targets:
            value = target.term.score + 4 * target.subject + 3 * (target.subject and self.defining)
            best = max(best, value)
        return best

    def article_before(self, start: int) -> str:
        """``a``/``an`` right before ``start`` (it must agree with any replacement)."""
        match = re.search(r"\b(an?)\s+$", self.text[:start], re.IGNORECASE)
        return match.group(1).lower() if match else ""

    def mentions(self, term: _Term) -> bool:
        return any(target.term.key == term.key for target in self.targets) or bool(
            re.search(rf"(?<![\w-]){re.escape(term.display.casefold())}(?![\w-])", self.text.casefold())
        )

    def where(self) -> str:
        context = self.context
        return (
            f"{context.get('document_title') or 'your material'} "
            f"({context.get('page_label') or 'Page'} {context.get('page_number', 1)})"
        )


def _find_subject(tokens: list[_Token], text: str) -> tuple[int, int, str] | None:
    """The token range of the sentence's subject and the word after it."""
    index = 0
    if tokens and tokens[0].lower in _OPENERS:
        comma = text.find(",", 0, tokens[min(len(tokens) - 1, 8)].end)
        if comma == -1:
            return None
        index = next((i for i, token in enumerate(tokens) if token.start > comma), len(tokens))
    while index < len(tokens) and tokens[index].lower in _DETERMINERS:
        if tokens[index].lower in _ANAPHORA:
            return None
        index += 1
    end = index
    while end < len(tokens) and end - index < MAX_TERM_WORDS:
        token = tokens[end]
        if end > index and (not _joined(text, tokens[end - 1], token) or _is_verb(tokens, end)):
            break
        if token.stop:
            break
        end += 1
    if end == index or end >= len(tokens) or not _joined(text, tokens[end - 1], tokens[end]):
        return None
    ender = tokens[end].lower
    if ender in _SUBJECT_ENDERS or _is_verb(tokens, end):
        return index, end, ender
    return None


def _is_verb(tokens: list[_Token], index: int) -> bool:
    token = tokens[index]
    if token.lower in _VERB_FORMS:
        return True
    following = tokens[index + 1].lower if index + 1 < len(tokens) else ""
    return (
        len(token.lower) > 3
        and token.lower.endswith("s")
        and not token.lower.endswith(("ss", "us", "is"))
        and following in _DETERMINERS
    )


class _Material:
    """The sentences and key terms of the retrieved passages."""

    def __init__(self, contexts: list[dict]):
        self.sentences: list[_Sentence] = []
        self.terms: list[_Term] = []
        self._stats: dict[str, _Term] = {}
        self._seen: set[str] = set()
        self.sentence_keys: set[str] = set()
        unit_index = 0
        for context in contexts or []:
            for kind, text in _passage_units(str(context.get("text") or "")):
                pieces = [text] if kind == "heading" else _split_sentences(text)
                for piece in pieces:
                    key = _flat(piece).casefold()
                    if not key or key in self._seen or _URL_RE.search(piece) or _looks_like_code(piece):
                        continue
                    if _mostly_bengali(piece):
                        continue  # written by _BengaliWriter
                    self._seen.add(key)
                    self._observe(unit_index, kind, _flat(piece), context)
                    unit_index += 1
        qualified = [term for term in self._stats.values() if term.tier is not None]
        for term in qualified:
            term.finish()
        self.terms = sorted(
            (term for term in qualified if not self._subsumed(term, qualified)),
            key=lambda term: term.key,
        )
        by_key = {term.key: term for term in self.terms}
        for sentence in self.sentences:
            sentence.targets = self._targets(sentence, by_key)

    # -- statistics ---------------------------------------------------------
    def _observe(self, unit: int, kind: str, text: str, context: dict) -> None:
        tokens = _tokens(text)
        runs: list[list[_Token]] = []
        for token in tokens:
            if token.stop:
                runs.append([])
            elif runs and runs[-1] and _joined(text, runs[-1][-1], token):
                runs[-1].append(token)
            else:
                runs.append([token])
        for run in runs:
            for size in range(1, MAX_TERM_WORDS + 1):
                for start in range(len(run) - size + 1):
                    self._count(unit, text, run[start:start + size], opening=run[start] is tokens[0])

        if kind == "heading":
            self._heading_terms(text)
            return
        subject = _find_subject(tokens, text)
        if subject:
            term = self._count(unit, text, tokens[subject[0]:subject[1]], opening=subject[0] == 0)
            term.subject += 1
            term.defined = term.defined or subject[2] in _DEFINING_VERBS
        for index, token in enumerate(tokens[:-1]):
            if token.lower in _NAMING_WORDS or (token.lower == "known" and tokens[index + 1].lower == "as"):
                named = []
                for follower in tokens[index + 1 + (token.lower == "known"):]:
                    if follower.stop or len(named) == MAX_TERM_WORDS:
                        break
                    named.append(follower)
                if named:
                    self._count(unit, text, named, opening=False).defined = True
        if _is_quiz_sentence(text):
            sentence = _Sentence(text, context, len(self.sentences), tokens, subject)
            self.sentences.append(sentence)
            self.sentence_keys.add(text.casefold())

    def _count(self, unit: int, text: str, words: list[_Token], *, opening: bool) -> _Term:
        key = _term_key([token.surface for token in words])
        term = self._stats.get(key)
        if term is None:
            term = self._stats[key] = _Term(key, tuple(token.lower for token in words))
        surface = text[words[0].start:words[-1].end]
        if unit not in term.units:
            term.units.add(unit)
            (term.opening_surfaces if opening else term.surfaces)[surface] += 1
            capitalised = all(token.surface[:1].isupper() or _is_acronym(token.surface) for token in words)
            if capitalised and (not opening or len(words) > 1 or _is_acronym(words[0].surface)):
                term.proper_votes += 1
            elif not capitalised:
                term.lower_votes += 1
        return term

    def _heading_terms(self, heading: str) -> None:
        heading = _HEADING_NUMBER_RE.sub("", heading)
        for part in _HEADING_PARTS_RE.split(heading):
            tokens = _tokens(part)
            while tokens and tokens[0].lower in _DETERMINERS:
                tokens = tokens[1:]
            if tokens and len(tokens) <= MAX_TERM_WORDS and not any(token.stop for token in tokens):
                term = self._stats.get(_term_key([token.surface for token in tokens]))
                if term is not None:
                    term.heading = True

    @staticmethod
    def _subsumed(term: _Term, qualified: list[_Term]) -> bool:
        """A term that only ever appears inside a longer key term is not a term."""
        return any(
            len(other.words) > len(term.words) and _overlap(term, other) and len(term.units) <= len(other.units)
            for other in qualified
        )

    @staticmethod
    def _targets(sentence: _Sentence, by_key: dict[str, _Term]) -> list[_Target]:
        tokens = sentence.tokens
        found: dict[tuple[int, int], _Target] = {}
        for start in range(len(tokens)):
            for size in range(MAX_TERM_WORDS, 0, -1):
                words = tokens[start:start + size]
                if len(words) < size or any(token.stop for token in words):
                    continue
                if any(not _joined(sentence.text, a, b) for a, b in zip(words, words[1:])):
                    continue
                term = by_key.get(_term_key([token.surface for token in words]))
                if term is not None and term.tier == 0:
                    is_subject = bool(sentence.subject) and (start, start + size) == sentence.subject[:2]
                    found[(start, start + size)] = _Target(term, words[0].start, words[-1].end, is_subject)
        targets = list(found.values())
        targets.sort(key=lambda target: (not target.subject, -target.term.score, -len(target.term.words), target.start))
        return targets


# --------------------------------------------------------------------------
# Writing the questions
# --------------------------------------------------------------------------


def _fit(text: str, anchor_start: int = 0, anchor_end: int = 0, limit: int = STEM_LIMIT) -> str:
    """Shorten ``text`` to ``limit`` characters at word boundaries, keeping the anchor."""
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    if cut >= anchor_end and cut > 0:
        return text[:cut].rstrip(" ,;:-–—") + ELLIPSIS
    start = text.find(" ", len(text) - limit + 1)
    if 0 <= start <= anchor_start:
        return ELLIPSIS + text[start + 1:]
    start = text.rfind(" ", 0, max(anchor_start - 20, 1))
    start = start + 1 if start != -1 else 0
    end = text.rfind(" ", 0, start + limit - 1)
    if end <= anchor_end:
        return text[:limit - 1].rsplit(" ", 1)[0] + ELLIPSIS
    head = ELLIPSIS if start else ""
    return head + text[start:end].rstrip(" ,;:-–—") + ELLIPSIS


def _rubric(sentence: _Sentence) -> list[str]:
    """Two or three key points: the sentence's clauses, or its two halves."""
    body = sentence.text.rstrip(".!।\"'”’) ").strip()
    parts = re.split(
        r"\s*[,;:]\s*|\s+(?:and|but|because|so that|so|which|while|whereas|although|instead of|or)\s+",
        body,
    )
    points = [" ".join(re.sub(r"[\"“”?!]", " ", part).split()).strip(" -–—'") for part in parts]
    points = [point for point in points if len(tokenize(point)) >= 2]
    if len(points) >= 2:
        return [_capitalise(point) for point in points[:3]]
    words = body.split()
    best = None
    for index in range(2, len(words) - 1):
        if words[index].lower() not in _RUBRIC_SPLITS:
            continue
        left, right = " ".join(words[:index]), " ".join(words[index:])
        if len(tokenize(left)) >= 2 and len(tokenize(right)) >= 2:
            distance = abs(len(words) / 2 - index)
            if best is None or distance < best[0]:
                best = (distance, left, right)
    if best is None:
        middle = len(words) // 2
        best = (0, " ".join(words[:middle]), " ".join(words[middle:]))
    return [_capitalise(best[1]), _capitalise(best[2])]


class _Fresh:
    """The questions a quiz must not repeat (the prompt's do-not-repeat list).

    A stem that repeats one of them - or one written earlier in this quiz -
    is skipped and the writer moves on to the next sentence, so repeated
    quizzes over the same passages still get new questions.
    """

    def __init__(self, avoid=()):
        self.seen = SeenQuestions(fingerprint(stem) for stem in avoid or ())
        self.active = len(self.seen) > 0

    def ok(self, stem: str, answer: str = "") -> bool:
        """``answer``: the correct option, when it restates material (a definition question)."""
        if not self.active:
            return True
        mark = fingerprint(stem)
        if self.seen.repeats(mark) or (answer and self.seen.covers(fingerprint(stem, answer), answer)):
            return False
        self.seen.add(mark)
        return True


class _QuizWriter:
    def __init__(self, material: _Material, fresh: _Fresh | None = None):
        self.material = material
        self.fresh = fresh or _Fresh()
        self.used_sentences: set[int] = set()
        self.used_terms: set[str] = set()
        #: How often each term already stood in as a wrong option.
        self.stand_ins: Counter = Counter()

    def write(self, mcq: int, true_false: int, short_answer: int) -> list[dict]:
        shorts = self._short_answers(short_answer)
        choices = self._multiple_choice(mcq)
        statements = self._true_false(true_false)
        self._place_answers(choices)
        ordered = []
        for group in (choices, statements, shorts):
            ordered.extend(question for _order, question in sorted(group, key=lambda item: item[0]))
        return ordered

    # -- helpers ------------------------------------------------------------
    def _free(self, ranked: list[_Sentence]) -> list[_Sentence]:
        return [sentence for sentence in ranked if sentence.order not in self.used_sentences]

    def _ranked(self) -> list[_Sentence]:
        return sorted(self.material.sentences, key=lambda s: (s.penalty, -s.quality, s.order))

    def _alternatives(self, sentence: _Sentence, target: _Target) -> list[_Term]:
        """Other terms that could stand where ``target`` is, most similar first."""
        article = sentence.article_before(target.start)
        pool = [
            term for term in self.material.terms
            if term.key != target.term.key and not _overlap(term, target.term) and not sentence.mentions(term)
        ]
        pool.sort(key=lambda term: (
            target.subject and not term.subject,
            term.tier,
            bool(article) and (article == "an") != _vowel_initial(term.display),
            # Similar in shape, preferably an important term of the material,
            # and not the same stand-in in every question.
            round(_shape_distance(target.term, term) - min(term.score, 8) / 8 + self.stand_ins[term.key], 1),
            term.key,
        ))
        return pool

    def _use(self, sentence: _Sentence, term: _Term) -> None:
        self.used_sentences.add(sentence.order)
        self.used_terms.add(term.key)

    @staticmethod
    def _base(sentence: _Sentence, term: _Term | None) -> dict:
        return {
            "topic": (term.display if term else sentence.context.get("document_title") or "General")[:60],
            "difficulty": "medium",
            "source_page": int(sentence.context.get("page_number") or 1),
        }

    # -- short answer -------------------------------------------------------
    def _short_answers(self, count: int) -> list[tuple[int, dict]]:
        candidates = []
        for sentence in self.material.sentences:
            for target in sentence.targets:
                rank = 0 if target.subject and sentence.defining else 1 if target.subject else 2
                candidates.append((rank, sentence.penalty, -target.term.score, sentence.order, target.start, sentence, target))
        candidates.sort(key=lambda item: item[:5])
        questions = []
        for rank, *_rest, sentence, target in candidates:
            if len(questions) == count:
                break
            term = target.term
            if sentence.order in self.used_sentences or term.key in self.used_terms:
                continue
            stem_text = (
                f"Explain {term.display} in your own words."
                if rank == 0
                else f"What is the role of {term.display}, according to the material?"
            )
            if not self.fresh.ok(stem_text):
                continue
            self._use(sentence, term)
            questions.append((sentence.order, {
                **self._base(sentence, term),
                "question": stem_text,
                "question_type": "short_answer",
                "options": [],
                "correct_index": 0,
                "answer_text": sentence.text,
                "rubric": _rubric(sentence),
                "explanation": f"Model answer from {sentence.where()}: “{sentence.text}”",
            }))
        return questions

    # -- multiple choice ----------------------------------------------------
    def _multiple_choice(self, count: int) -> list[tuple[int, dict]]:
        questions = []
        for sentence in self._free(self._ranked()):
            if len(questions) == count:
                break
            question = self._cloze(sentence) or self._definition(sentence)
            if question:
                questions.append((sentence.order, question))
        return questions

    def _distractors(self, sentence: _Sentence, target: _Target) -> list[_Term] | None:
        chosen: list[_Term] = []
        for term in self._alternatives(sentence, target):
            if all(not _overlap(term, other) and term.display.casefold() != other.display.casefold() for other in chosen):
                chosen.append(term)
            if len(chosen) == 3:
                self.stand_ins.update(other.key for other in chosen)
                return chosen
        return None

    def _cloze(self, sentence: _Sentence) -> dict | None:
        for target in sentence.targets:
            term = target.term
            if term.key in self.used_terms:
                continue
            distractors = self._distractors(sentence, target)
            if not distractors:
                continue
            at_start = not sentence.text[:target.start].strip(" \"'“‘(")
            answer = target.surface(sentence)
            options = [answer] + [_capitalise(other.display) if at_start else other.display for other in distractors]
            if len({option.casefold() for option in options}) < 4:
                continue
            spans = sorted(
                (other.start, other.end) for other in sentence.targets
                if other.term.key == term.key and (other.start, other.end) != (target.start, target.end)
            ) + [(target.start, target.end)]
            text = sentence.text
            for start, end in sorted(spans, reverse=True):
                text = text[:start] + BLANK + text[end:]
            anchor = text.find(BLANK)
            stem = _fit(text, anchor, anchor + len(BLANK))
            if not self.fresh.ok(stem):
                return None  # the same sentence with another blank would repeat it too
            self._use(sentence, term)
            return {
                **self._base(sentence, term),
                "question": stem,
                "question_type": "mcq",
                "options": options,
                "correct_index": 0,
                "explanation": f"“{answer}” completes the sentence. {sentence.where()} says: “{sentence.text}”",
            }
        return None

    def _predicate(self, sentence: _Sentence) -> str:
        if not sentence.subject:
            return ""
        start = sentence.tokens[sentence.subject[1]].start
        predicate = sentence.text[start:].rstrip(".!।\"'”’) ").strip()
        return predicate if len(tokenize(predicate)) >= 2 else ""

    def _definition(self, sentence: _Sentence) -> dict | None:
        """"Which of these describes <term>?" when a cloze would need junk distractors."""
        subject = next((target for target in sentence.targets if target.subject), None)
        predicate = self._predicate(sentence)
        if subject is None or not predicate or subject.term.key in self.used_terms:
            return None
        term = subject.term
        seen = {predicate.casefold()}
        others = []
        for other in sorted(self.material.sentences, key=lambda s: _digest(sentence.text, s.text)):
            other_subject = next((target for target in other.targets if target.subject), None)
            description = self._predicate(other)
            if (
                other_subject is None or other_subject.term.key == term.key or not description
                or description.casefold() in seen
                or re.search(rf"(?<![\w-]){re.escape(term.display.casefold())}(?![\w-])", description.casefold())
            ):
                continue
            seen.add(description.casefold())
            others.append(description)
            if len(others) == 3:
                break
        if len(others) < 3:
            return None
        stem = f"According to the material, which of these describes {term.display}?"
        if not self.fresh.ok(stem, answer=predicate):
            return None
        self._use(sentence, term)
        return {
            **self._base(sentence, term),
            "question": stem,
            "question_type": "mcq",
            "options": [_fit(option, limit=OPTION_LIMIT) for option in [predicate, *others]],
            "correct_index": 0,
            "explanation": f"{sentence.where()} says: “{sentence.text}”",
        }

    @staticmethod
    def _place_answers(questions: list[tuple[int, dict]]) -> None:
        """Move each correct option (built at index 0) to a balanced, stable position."""
        seed = "\n".join(question["question"] for _order, question in questions)
        for index, (_order, question) in enumerate(sorted(questions, key=lambda item: item[0])):
            block = index // 4
            positions = sorted(range(4), key=lambda slot: _digest(seed, str(block), str(slot)))
            position = positions[index % 4] % len(question["options"])
            options = question["options"]
            question["options"] = options[1:position + 1] + [options[0]] + options[position + 1:]
            question["correct_index"] = position

    # -- true / false -------------------------------------------------------
    def _swap(self, sentence: _Sentence) -> tuple[str, str, str, _Term] | None:
        """The sentence with its key term swapped for another one (a false statement)."""
        for target in sentence.targets:
            if target.end > STEM_LIMIT or target.term.key in self.used_terms:
                continue
            pool = [term for term in self._alternatives(sentence, target) if term.tier == 0]
            article = sentence.article_before(target.start)
            if article:
                pool = [term for term in pool if (article == "an") == _vowel_initial(term.display)]
            at_start = not sentence.text[:target.start].strip(" \"'“‘(")
            for term in pool[:5]:
                replacement = _capitalise(term.display) if at_start else term.display
                altered = sentence.text[:target.start] + replacement + sentence.text[target.end:]
                if len(altered) <= STEM_LIMIT and altered.casefold() not in self.material.sentence_keys:
                    self.stand_ins[term.key] += 1
                    return altered, target.surface(sentence), replacement, target.term
        return None

    def _true_false(self, count: int) -> list[tuple[int, dict]]:
        wanted_false = count // 2
        ranked = self._free(self._ranked())
        questions: list[tuple[int, dict]] = []
        falses = 0
        for sentence in ranked:
            if falses == wanted_false:
                break
            swap = self._swap(sentence)
            if swap is None:
                continue
            altered, original, replacement, term = swap
            if not self.fresh.ok(altered):
                continue
            self._use(sentence, term)
            falses += 1
            questions.append((sentence.order, {
                **self._base(sentence, term),
                "question": altered,
                "question_type": "true_false",
                "options": ["True", "False"],
                "correct_index": 1,
                "explanation": (
                    f"False. The statement puts “{replacement}” where the material has “{original}”. "
                    f"{sentence.where()} says: “{sentence.text}”"
                ),
            }))
        for sentence in self._free(ranked):
            if len(questions) == count:
                break
            # A true statement needs no key term; the term only names the topic.
            term = next((t.term for t in sentence.targets if t.term.key not in self.used_terms), None)
            self.used_sentences.add(sentence.order)
            if not self.fresh.ok(_fit(sentence.text)):
                continue
            if term is not None:
                self.used_terms.add(term.key)
            questions.append((sentence.order, {
                **self._base(sentence, term),
                "question": _fit(sentence.text),
                "question_type": "true_false",
                "options": ["True", "False"],
                "correct_index": 0,
                "explanation": f"True. {sentence.where()} says: “{sentence.text}”",
            }))
        return questions


# --------------------------------------------------------------------------
# Bengali-script material
# --------------------------------------------------------------------------

_BENGALI_WORD_RE = re.compile(r"[\u0980-\u09FFA-Za-z0-9]+")
#: "X হলো ..." - the material defines X.
_BN_DEFINES_RE = re.compile(r"^(?P<term>\S+(?:\s+\S+){0,2}?)\s+(?:হলো|হল|হচ্ছে|হলো\s+একটি)\s+\S")
#: "... তাকে X বলে" / "... কে X বলা হয়" - the material names X.
_BN_NAMES_RE = re.compile(r"(?:তাকে|কে)\s+(?P<term>\S+(?:\s+\S+)?)\s+(?:বলে|বলা\s+হয়)\s*[।.!]?$")
#: "ক্লোরোফিল (chlorophyll)" - a Bangla term glossed in English.
_BN_GLOSSED_RE = re.compile(r"(?P<term>[\u0980-\u09FF]+)\s*\((?P<english>[A-Za-z][A-Za-z0-9 \-]{0,40})\)")
_BN_RUBRIC_SPLIT_RE = re.compile(r"\s*[,;:]\s*|\s+(?:এবং|কিন্তু|যেখানে|যা|ফলে|কারণ|তাই|অথবা)\s+")


def _mostly_bengali(text: str) -> bool:
    bengali = sum(1 for char in text if "\u0980" <= char <= "\u09ff")
    latin = sum(1 for char in text if char.isascii() and char.isalpha())
    return bengali > latin


def _bn_base(word: str) -> str:
    from .language import normalize_text, strip_bengali_suffix

    return strip_bengali_suffix(normalize_text(word).lower())


@dataclass
class _BnTerm:
    display: str
    bases: tuple[str, ...]
    defined: bool
    order: int


@dataclass
class _BnSentence:
    text: str
    context: dict
    order: int
    words: list[tuple[str, int, int]]
    term: _BnTerm | None = None

    def where(self) -> str:
        context = self.context
        return (
            f"{context.get('document_title') or 'উপকরণ'} "
            f"({context.get('page_label') or 'Page'} {context.get('page_number', 1)})"
        )

    def find(self, term: _BnTerm) -> tuple[int, int] | None:
        """Where ``term`` stands in the sentence: (start, end of its base form), endings excluded."""
        size = len(term.bases)
        for index in range(len(self.words) - size + 1):
            window = self.words[index:index + size]
            if all(_bn_base(word) == base for (word, _s, _e), base in zip(window, term.bases)):
                last_word, last_start, _end = window[-1]
                return window[0][1], last_start + len(term.bases[-1]) if last_word.startswith(term.bases[-1]) else window[-1][2]
        return None


def _is_bn_quiz_sentence(sentence: str) -> bool:
    words = sentence.split()
    return (
        5 <= len(words) <= MAX_SENTENCE_WORDS
        and sentence.rstrip("\"'”’) ").endswith(("।", ".", "!"))
        and "?" not in sentence
        and not _URL_RE.search(sentence)
        and not _looks_like_code(sentence)
        and _mostly_bengali(sentence)
    )


def _bn_term(sentence: str, order: int) -> _BnTerm | None:
    """The key term a sentence defines, names or glosses (``None`` when it has none)."""
    from .language import BENGALI_STOP

    for pattern, defined in ((_BN_DEFINES_RE, True), (_BN_NAMES_RE, True), (_BN_GLOSSED_RE, False)):
        match = pattern.search(sentence)
        if not match:
            continue
        display = match.group("term").strip(" ,;:\"'“”‘’")
        bases = tuple(_bn_base(word) for word in display.split())
        if bases and all(base and base not in BENGALI_STOP for base in bases) and _mostly_bengali(display):
            return _BnTerm(display=display, bases=bases, defined=defined, order=order)
    return None


class _BengaliWriter:
    """True/false, short-answer and cloze questions from Bengali-script sentences."""

    def __init__(self, contexts: list[dict], fresh: _Fresh | None = None):
        self.fresh = fresh or _Fresh()
        self.sentences: list[_BnSentence] = []
        seen: set[str] = set()
        for context in contexts or []:
            for kind, text in _passage_units(str(context.get("text") or "")):
                if kind == "heading":
                    continue
                for piece in _split_sentences(text):
                    piece = _flat(piece)
                    if piece in seen or not _is_bn_quiz_sentence(piece):
                        continue
                    seen.add(piece)
                    words = [(m.group(0), m.start(), m.end()) for m in _BENGALI_WORD_RE.finditer(piece)]
                    sentence = _BnSentence(piece, context, len(self.sentences), words)
                    sentence.term = _bn_term(piece, sentence.order)
                    self.sentences.append(sentence)
        terms: dict[tuple[str, ...], _BnTerm] = {}
        for sentence in self.sentences:
            if sentence.term is not None:
                terms.setdefault(sentence.term.bases, sentence.term)
        self.terms = sorted(terms.values(), key=lambda term: term.order)
        self.used: set[int] = set()

    def _others(self, sentence: _BnSentence, term: _BnTerm) -> list[_BnTerm]:
        """Other key terms that the sentence does not mention, most similar first."""
        pool = [other for other in self.terms if other.bases != term.bases and sentence.find(other) is None]
        pool.sort(key=lambda other: (
            other.defined != term.defined,
            abs(len(other.display) - len(term.display)),
            _digest(sentence.text, other.display),
        ))
        return pool

    @staticmethod
    def _base(sentence: _BnSentence, topic: str) -> dict:
        return {
            "topic": (topic or sentence.context.get("document_title") or "General")[:60],
            "difficulty": "medium",
            "source_page": int(sentence.context.get("page_number") or 1),
        }

    def _free(self, *, with_term: bool = False) -> list[_BnSentence]:
        return [s for s in self.sentences if s.order not in self.used and (s.term is not None or not with_term)]

    def short_answers(self, count: int) -> list[dict]:
        questions = []
        ranked = sorted(self._free(with_term=True), key=lambda s: (not s.term.defined, s.order))
        asked: set[tuple[str, ...]] = set()
        for sentence in ranked:
            if len(questions) == count:
                break
            term = sentence.term
            if term.bases in asked:
                continue
            stem = (
                f"{term.display} কী? নিজের ভাষায় ব্যাখ্যা করো।"
                if term.defined else f"উপকরণ অনুযায়ী {term.display} সম্পর্কে কী বলা হয়েছে?"
            )
            if not self.fresh.ok(stem):
                continue
            asked.add(term.bases)
            self.used.add(sentence.order)
            questions.append({
                **self._base(sentence, term.display),
                "question": stem,
                "question_type": "short_answer",
                "options": [],
                "correct_index": 0,
                "answer_text": sentence.text,
                "rubric": _bn_rubric(sentence.text),
                "explanation": f"নমুনা উত্তর, {sentence.where()}: “{sentence.text}”",
            })
        return questions

    def multiple_choice(self, count: int) -> list[dict]:
        questions = []
        if len(self.terms) < 4:
            return questions
        for sentence in self._free(with_term=True):
            if len(questions) == count:
                break
            span = sentence.find(sentence.term)
            others = self._others(sentence, sentence.term)[:3]
            if span is None or len(others) < 3:
                continue
            answer = sentence.text[span[0]:span[1]]
            options = [answer] + [other.display for other in others]
            if len(set(options)) < 4:
                continue
            stem = _fit(sentence.text[:span[0]] + BLANK + sentence.text[span[1]:], span[0], span[0] + len(BLANK))
            if not self.fresh.ok(stem):
                continue
            self.used.add(sentence.order)
            questions.append({
                **self._base(sentence, sentence.term.display),
                "question": stem,
                "question_type": "mcq",
                "options": options,
                "correct_index": 0,
                "explanation": f"“{answer}” বাক্যটি সম্পূর্ণ করে। {sentence.where()}: “{sentence.text}”",
            })
        _QuizWriter._place_answers([(q["source_page"], q) for q in questions])
        return questions

    def true_false(self, count: int) -> list[dict]:
        questions = []
        wanted_false = count // 2
        for sentence in self._free(with_term=True):
            if sum(1 for q in questions if q["correct_index"] == 1) == wanted_false:
                break
            span = sentence.find(sentence.term)
            others = self._others(sentence, sentence.term)
            if span is None or not others:
                continue
            original = sentence.text[span[0]:span[1]]
            replacement = others[0].display
            altered = sentence.text[:span[0]] + replacement + sentence.text[span[1]:]
            if not self.fresh.ok(_fit(altered)):
                continue
            self.used.add(sentence.order)
            questions.append({
                **self._base(sentence, sentence.term.display),
                "question": _fit(altered),
                "question_type": "true_false",
                "options": ["True", "False"],
                "correct_index": 1,
                "explanation": (
                    f"মিথ্যা। বাক্যটিতে উপকরণের “{original}”-এর জায়গায় “{replacement}” বসানো হয়েছে। "
                    f"{sentence.where()}: “{sentence.text}”"
                ),
            })
        for sentence in self._free():
            if len(questions) == count:
                break
            self.used.add(sentence.order)
            if not self.fresh.ok(_fit(sentence.text)):
                continue
            questions.append({
                **self._base(sentence, sentence.term.display if sentence.term else ""),
                "question": _fit(sentence.text),
                "question_type": "true_false",
                "options": ["True", "False"],
                "correct_index": 0,
                "explanation": f"সত্য। {sentence.where()}: “{sentence.text}”",
            })
        return questions

    def write(self, mcq: int, true_false: int, short_answer: int) -> list[dict]:
        shorts = self.short_answers(short_answer)
        choices = self.multiple_choice(mcq)
        # Without four key terms there is no honest cloze: those slots become statements.
        statements = self.true_false(true_false + mcq - len(choices))
        return choices + statements + shorts


def _bn_rubric(sentence: str) -> list[str]:
    """Two or three key points: the sentence's clauses, or its two halves."""
    from .language import search_tokens

    body = sentence.rstrip("।.!\"'”’) ").strip()
    points = [" ".join(part.split()).strip(" -–—") for part in _BN_RUBRIC_SPLIT_RE.split(body)]
    points = [point for point in points if len(search_tokens(point)) >= 2]
    if len(points) >= 2:
        return points[:3]
    words = body.split()
    middle = max(1, len(words) // 2)
    return [" ".join(words[:middle]), " ".join(words[middle:])]


def _split_count(count: int, share: float) -> tuple[int, int]:
    """``count`` split into (English, Bengali) by the Bengali share of the material."""
    bengali = int(round(count * share))
    return count - bengali, bengali


def build_quiz(contexts: list[dict], count: int = 10, mix: dict | None = None, avoid=()) -> dict:
    """Write up to ``count`` questions from the passages, in the requested mix.

    Args:
        contexts: passages with ``text``, ``document_title``, ``page_label``
            and ``page_number``.
        count: the number of questions wanted.
        mix: ``{"mcq", "true_false", "short_answer"}`` counts; without it
            every question is multiple choice.
        avoid: stems of questions the student already had (the prompt's
            do-not-repeat list): a question repeating one of them is not
            written, the next sentence is used instead.

    Returns:
        ``{"questions": [...]}`` in the ``QuizOutput`` schema.  With little
        material there are fewer questions (multiple choice shrinks first),
        never padded with junk.  Bengali-script sentences are written by
        :class:`_BengaliWriter`, in proportion to their share of the material.
    """
    fresh = _Fresh(avoid)
    material = _Material(contexts)
    bengali = _BengaliWriter(contexts, fresh)
    available = len(material.sentences) + len(bengali.sentences)
    total = max(0, min(int(count), available))
    short_answer = min(int((mix or {}).get("short_answer", 0)), total)
    true_false = min(int((mix or {}).get("true_false", 0)), total - short_answer)
    mcq = total - short_answer - true_false
    if not bengali.sentences:
        return {"questions": _QuizWriter(material, fresh).write(mcq, true_false, short_answer)}
    share = len(bengali.sentences) / available
    (mcq_en, mcq_bn), (tf_en, tf_bn), (sa_en, sa_bn) = (
        _split_count(n, share) for n in (mcq, true_false, short_answer)
    )
    english = _QuizWriter(material, fresh).write(mcq_en, tf_en, sa_en) if material.sentences else []
    written = english + bengali.write(mcq_bn, tf_bn, sa_bn)
    order = {"mcq": 0, "true_false": 1, "short_answer": 2}
    return {"questions": sorted(written, key=lambda q: order.get(q["question_type"], 3))}
