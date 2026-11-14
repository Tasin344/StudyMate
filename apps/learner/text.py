"""Text helpers shared by concept extraction, item linking and merging.

Everything here is deterministic and dependency-free, so the same
normalisation is used when a concept is stored, when two documents' concepts
are merged and when a quiz question is matched to a concept.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

# Hyphens separate words ("light-dependent" = "light dependent", so names
# written with and without the hyphen merge); apostrophes join them, and a
# possessive "'s" is dropped ("the student's notes" never yields "student s").
# Bengali vowel signs and the hasanta are combining marks, which ``\w`` does not
# match, so the Bengali block (and ZWJ/ZWNJ) is listed explicitly.
_WORD_CHAR = r"(?:[^\W_]|[\u0300-\u036f\u0980-\u09ff\u200c\u200d])"
_WORD_RE = re.compile(rf"{_WORD_CHAR}+(?:['\u2019]{_WORD_CHAR}+)*", re.UNICODE)
_POSSESSIVE_RE = re.compile(r"['\u2019]s$")
_LEADING_ARTICLE_RE = re.compile(r"^(?:the|a|an)\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\u0964])\s+(?=[A-Z0-9\u0980-\u09FF\"'(])")

STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because been before being below
    between both but by can could did do does doing down during each either else etc few for from further
    had has have having he her here hers him his how however i if in into is it its itself just let may me
    might more most must my no nor not now of off on once only or other our ours out over own per same she
    should so some such than that the their theirs them then there these they this those through thus to too
    under until up upon us use used uses using very via was we were what when where which while who whom why
    will with within without would yet you your yours one two three first second new many much well like
    whose whereas whether although though unless
    page slide chapter section figure table example examples note notes lecture lectures course module unit
    topic topics introduction overview summary conclusion contents
    """.split()
)


def fold(text: str) -> str:
    """Lower-case, accent-folded, NFKC-normalised text."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return text.lower()


def singular(word: str) -> str:
    """A light English singulariser (plural concept names merge with singular ones)."""
    if len(word) <= 3 or not word.isascii():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("zzes"):  # quizzes -> quiz
        return word[:-3]
    if word.endswith(("sses", "shes", "ches", "xes", "zes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "ys", "as", "os")):
        return word[:-1]
    return word


def word_spans(text: str) -> list[tuple[str, int, int]]:
    """``(folded word, start, end)`` of every word of ``text`` (offsets into ``text``)."""
    spans = []
    for match in _WORD_RE.finditer(text or ""):
        word = _POSSESSIVE_RE.sub("", fold(match.group(0)))
        if word:
            spans.append((word, match.start(), match.end()))
    return spans


def words(text: str) -> list[str]:
    return [word for word, _, _ in word_spans(text)]


def normalize_key(name: str) -> str:
    """The merge key of a concept name: folded, article-free, singular last word."""
    tokens = words(name)
    if not tokens:
        return ""
    joined = _LEADING_ARTICLE_RE.sub("", " ".join(tokens))
    tokens = joined.split()
    tokens[-1] = singular(tokens[-1])
    return " ".join(tokens)[:150]


def content_tokens(text: str) -> list[str]:
    """Singularised words of ``text`` without stopwords or one-letter tokens."""
    return [singular(w) for w in words(text) if len(w) > 1 and w not in STOPWORDS and not w.isdigit()]


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]


def contains_phrase(haystack_tokens: list[str], phrase_tokens: list[str]) -> int:
    """Index of the first occurrence of ``phrase_tokens`` in ``haystack_tokens``, or -1."""
    n = len(phrase_tokens)
    if not n or n > len(haystack_tokens):
        return -1
    first = phrase_tokens[0]
    for i, token in enumerate(haystack_tokens):
        if token == first and haystack_tokens[i:i + n] == phrase_tokens:
            return i
    return -1


def phrase_tokens(name: str) -> list[str]:
    """Tokens used to find a concept name inside other text (same normalisation as ``key_tokens``)."""
    return [singular(w) for w in words(name)]


def key_tokens(text: str) -> list[str]:
    """All singularised words of ``text`` (stopwords kept, so phrases still match)."""
    return [singular(w) for w in words(text)]


class TfIdf:
    """A tiny TF-IDF space for similarity between short texts."""

    def __init__(self, documents: list[list[str]]):
        df: Counter = Counter()
        for tokens in documents:
            df.update(set(tokens))
        total = max(1, len(documents))
        self.idf = {t: math.log((1 + total) / (1 + n)) + 1.0 for t, n in df.items()}

    def vector(self, tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        vec = {t: (1 + math.log(c)) * self.idf.get(t, 1.0) for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    @staticmethod
    def cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(v * b.get(t, 0.0) for t, v in a.items())
