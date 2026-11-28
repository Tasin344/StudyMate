"""Local fallback provider for development and testing.

When no Gemini API key is configured the project falls back to a fully local,
deterministic provider so that the whole application - upload, indexing,
retrieval, chat, quizzes, flashcards - can be run and tested without any
network access or API quota.

The fallback is *not* a language model:

* Embeddings are produced with a hashing bag-of-words vectoriser, so
  retrieval works on lexical overlap rather than semantics.
* Answers are extractive: the retrieved passages are quoted back with their
  citations, which demonstrates the grounding and citation behaviour without
  pretending to be generative.

Set ``AI_FALLBACK_ENABLED=1`` to force it on even when a key is present, and
``AI_FALLBACK_ENABLED=0`` to disable it entirely.  When it is active the
generator is clearly labelled in the API responses so a real evaluation is
never run against it by accident.
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from typing import Sequence

from .language import BANGLISH_STOP, detect_language

logger = logging.getLogger("studymate.ai")

#: Dimensionality of the hashing embedding vectors.
EMBED_DIMENSIONS = 768

#: Words are runs of letters and digits.  The tokenizer is written by hand
#: rather than with a regular expression, because Bengali and other Indic
#: scripts put their vowel signs *after* the consonant as separate
#: combining marks (``Mc``/``Mn``).  Those marks are not word characters,
#: so a ``[^\W_]+`` pattern splits "রিট্রিভাল" into the fragments "র",
#: "ট", "র", "ভ", "ল" and the word no longer matches the same word in a
#: passage - every Bangla question scored zero and was therefore always
#: refused as "not found in your material".
#:
#: The rule is: a token starts with a letter or a digit and continues with
#: letters, digits and combining marks.  A mark on its own never starts a
#: token, so a stray combining mark cannot glue two words together.


def _is_token_char(char: str) -> bool:
    """True for a character that may continue a word."""
    if char.isalpha() or char.isdigit():
        return True
    # ``M`` covers the combining marks (Mn, Mc, Me) that carry the vowel
    # signs of Bengali, Devanagari, Tamil and friends.
    return unicodedata.category(char).startswith("M")


#: Common English and Bangla stop words, dropped before hashing.
_STOP_WORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at", "by",
    "for", "with", "from", "as", "is", "are", "was", "were", "be", "been", "being",
    "it", "its", "this", "that", "these", "those", "what", "which", "who", "how",
    "why", "when", "where", "do", "does", "did", "can", "could", "should", "would",
    "will", "shall", "may", "might", "must", "have", "has", "had", "there", "here",
    "i", "you", "we", "they", "he", "she", "not", "no", "so", "than", "then", "also",
    "এই", "ও", "ওই", "এবং", "কি", "একটি", "এর", "থেকে", "জন্য", "হয়", "হয়েছে",
}


def tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens, dropping stop words."""
    if not text:
        return []

    tokens: list[str] = []
    current: list[str] = []

    for char in text.lower():
        if _is_token_char(char):
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []

    if current:
        tokens.append("".join(current))

    return [
        token
        for token in tokens
        if len(token) > 2 and token not in _STOP_WORDS
    ]


def hash_embedding(text: str, dimensions: int = EMBED_DIMENSIONS) -> list[float]:
    """Build a deterministic hashed bag-of-words embedding.

    Each token is hashed to a bucket and contributes its term frequency; the
    vector is then L2-normalised so that cosine similarity behaves as
    expected.

    The weights are unsigned.  Signed hashing (a +/- weight per token) is the
    usual choice for large corpora because it keeps the expected value of a
    bucket near zero, but for a single document it lets unrelated terms
    cancel each other out and pushes the similarity of a genuine match
    towards zero.  Unsigned frequencies give a score that tracks real lexical
    overlap, which is what the fallback needs to distinguish "the material
    covers this" from "it does not".
    """
    vector = [0.0] * dimensions
    tokens = tokenize(text)

    if not tokens:
        return vector

    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % dimensions
        vector[bucket] += 1.0

    norm = sum(value * value for value in vector) ** 0.5
    if norm > 0:
        vector = [value / norm for value in vector]
    return vector


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity between two vectors, clamped to ``[0, 1]``."""
    if not left or not right:
        return 0.0
    size = min(len(left), len(right))
    dot = sum(left[i] * right[i] for i in range(size))
    left_norm = sum(value * value for value in left[:size]) ** 0.5
    right_norm = sum(value * value for value in right[:size]) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))


def overlap_similarity(query: str, passage: str) -> float:
    """How much of the question the passage covers, as a fraction in ``[0, 1]``.

    This is the overlap coefficient: the share of the query's terms that also
    appear in the passage.  Cosine similarity is the wrong measure for the
    fallback provider because it divides by the length of the passage, so a
    long page dilutes the score of a good match down towards zero.  The
    question here is "does this material cover what was asked", and the
    overlap coefficient answers exactly that.

    Args:
        query: the student's question.
        passage: the retrieved passage.

    Returns:
        A score in ``[0, 1]``; 0 when the two share no meaningful terms.
    """
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return 0.0

    passage_tokens = set(tokenize(passage))
    if not passage_tokens:
        return 0.0

    shared = query_tokens & passage_tokens
    return len(shared) / len(query_tokens)


# --------------------------------------------------------------------------
# Extractive answer generation
# --------------------------------------------------------------------------


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+|\n+", text)
    return [part.strip() for part in parts if part and part.strip()]


def _score_sentence(sentence: str, query_tokens: set[str]) -> int:
    """Count how many query terms a sentence contains."""
    tokens = set(tokenize(sentence))
    return len(tokens & query_tokens)


def extractive_answer(question: str, contexts: list[dict], max_sentences: int = 6) -> str:
    """Answer by quoting the most relevant sentences from the material.

    The result is prefixed so it is never mistaken for a generated answer.
    """
    if not contexts:
        return "No relevant passages were found."

    query_tokens = set(tokenize(question))
    scored: list[tuple[int, int, str, int]] = []

    for index, context in enumerate(contexts, start=1):
        for sentence in _sentences(context.get("text", "")):
            score = _score_sentence(sentence, query_tokens)
            scored.append((score, index, sentence, context.get("page_number", 1)))

    if not scored:
        return "No relevant passages were found."

    # Prefer sentences that match the query, then keep document order.
    scored.sort(key=lambda item: (-item[0], item[1]))
    best = [item for item in scored if item[0] > 0][:max_sentences]

    if not best:
        # No lexical overlap: quote the opening of the top passage instead.
        top = contexts[0]
        text = top.get("text", "")
        opening = " ".join(_sentences(text)[:3])
        return (
            f"[Local fallback mode] The closest passage in your material is:\n\n"
            f"{opening}\n\n"
            f"({top.get('document_title', '')} · {top.get('page_label', 'Page')} "
            f"{top.get('page_number', 1)})"
        )

    best.sort(key=lambda item: (item[1],))
    lines = [
        f"- {sentence.strip()} [{index}]" for _score, index, sentence, _page in best
    ]
    return "[Local fallback mode] The relevant passages in your material are:\n\n" + "\n".join(lines)


_MATERIAL_LEAD_RE = re.compile(r"^\[Local fallback mode\] The (?:relevant passages|closest passage) in your material (?:are|is):")


def quoted_web_results(question: str, contexts: list[dict]) -> str:
    """The web results without the model: their closest lines, quoted - and said to be from the web.

    The quoting fallback used to call web snippets "the relevant passages in
    your material" under a "From the web" label.
    """
    if not contexts:
        return "[Local fallback mode] The AI model is not available right now, and the web search found nothing."
    quoted = _MATERIAL_LEAD_RE.sub("", extractive_answer(question, contexts), count=1)
    return ("[Local fallback mode] The AI model is not available right now, so these lines are quoted from the "
            "web results, not summarised:" + quoted)


def extractive_hint(question: str, contexts: list[dict], max_hints: int = 3) -> str:
    """Socratic hints: point at the right passages and ask guiding questions.

    The tutor's hint mode must not hand over the answer, so only the opening
    words of each relevant passage are shown, with its citation, followed by
    questions the student should answer themselves.
    """
    if not contexts:
        return "No relevant passages were found."

    query_tokens = set(tokenize(question))
    best_per_passage: dict[int, tuple[int, str]] = {}
    for index, context in enumerate(contexts, start=1):
        for sentence in _sentences(context.get("text", "")):
            score = _score_sentence(sentence, query_tokens)
            if index not in best_per_passage or score > best_per_passage[index][0]:
                best_per_passage[index] = (score, sentence)
    if not best_per_passage:
        return "No relevant passages were found."

    ranked = sorted(best_per_passage.items(), key=lambda item: (-item[1][0], item[0]))[:max_hints]
    hints = []
    for index, (_score, sentence) in ranked:
        context = contexts[index - 1]
        words = sentence.split()
        teaser = " ".join(words[:6]) + (" …" if len(words) > 6 else "")
        where = (
            f"{context.get('document_title', 'your material')} · "
            f"{context.get('page_label', 'Page')} {context.get('page_number', 1)}"
        )
        hints.append(f"- Re-read {where}, the part that begins “{teaser}” [{index}]")

    topic_words = [token for token in tokenize(question) if len(token) > 3]
    if not detect_language(question).is_english:
        # A Banglish question's function words ("keno", "lage") are not its topic.
        topic_words = [token for token in topic_words if token not in BANGLISH_STOP]
    topic = " ".join(topic_words[:3]) or "this idea"
    first = ranked[0][0]
    questions = [
        f"1. In your own words, what does the material say about “{topic}”? [{first}]",
        f"2. Which detail or example in [{first}] would you use to support your answer?",
    ]
    return (
        "[Local fallback mode] Hint mode — here is where to look, not the answer:\n\n"
        + "\n".join(hints)
        + "\n\nTry answering these yourself:\n"
        + "\n".join(questions)
    )


def extractive_summary(contexts: list[dict], max_sections: int = 6) -> dict:
    """Build a section-by-section summary by taking each passage's lead."""
    sections = []
    for context in contexts[:max_sections]:
        sentences = _sentences(context.get("text", ""))
        lead = " ".join(sentences[:2])
        if not lead:
            continue
        sections.append(
            {
                "heading": f"{context.get('document_title', 'Material')} — "
                           f"{context.get('page_label', 'Page')} {context.get('page_number', 1)}",
                "summary": lead,
                "key_points": sentences[2:5],
            }
        )
    overview = (
        f"Covered {len(contexts)} passage(s) from the uploaded material."
        if contexts
        else "No material was available."
    )
    return {"sections": sections, "overview": overview}


_QUIZ_MIX_RE = re.compile(
    r"Question mix: exactly (\d+) mcq, (\d+) true_false and (\d+) short_answer"
)


def quiz_mix_from_prompt(prompt: str) -> dict | None:
    """Read the question mix a quiz prompt asks for (``None`` = all MCQ)."""
    match = _QUIZ_MIX_RE.search(prompt or "")
    if not match:
        return None
    mcq, true_false, short_answer = (int(value) for value in match.groups())
    return {"mcq": mcq, "true_false": true_false, "short_answer": short_answer}


def extractive_quiz(contexts: list[dict], count: int = 10, mix: dict | None = None, avoid=()) -> dict:
    """Build quiz questions from the material, deterministically.

    Cloze multiple choice with key-term distractors, true/false statements
    made false by swapping a key term, and short answers with a model answer
    and rubric - see :mod:`apps.ai_engine.quiz_fallback`.

    ``mix`` gives the number of each type (``{"mcq", "true_false",
    "short_answer"}``); without it every question is multiple choice.
    ``avoid``: stems the student already had (none of them is repeated).
    """
    # Imported here: quiz_fallback builds on this module's tokenizer.
    from .quiz_fallback import build_quiz

    return build_quiz(contexts, count=count, mix=mix, avoid=avoid)


def extractive_flashcards(contexts: list[dict], count: int = 15) -> dict:
    """Build flashcards from the lead sentence of each passage."""
    cards = []
    for context in contexts:
        sentences = _sentences(context.get("text", ""))
        if not sentences:
            continue
        lead = sentences[0]
        cards.append(
            {
                "front": f"What does the material say about: {lead[:120]}?",
                "back": lead,
                "topic": _topic_from(context, lead),
                "source_page": context.get("page_number", 1),
            }
        )
        if len(cards) >= count:
            break
    return {"cards": cards}


def extractive_viva(contexts: list[dict], count: int = 10) -> dict:
    """Build viva questions from the material's lead sentences."""
    questions = []
    for context in contexts:
        sentences = _sentences(context.get("text", ""))
        if not sentences:
            continue
        questions.append(
            {
                "question": f"Explain the following from your material: {sentences[0][:140]}",
                "model_answer": " ".join(sentences[:4]),
                "follow_ups": ["Can you elaborate on that?", "Where is this used?"],
                "topic": _topic_from(context, sentences[0]),
                "source_page": context.get("page_number", 1),
            }
        )
        if len(questions) >= count:
            break
    return {"questions": questions}


def extractive_glossary(contexts: list[dict]) -> dict:
    """Collect the most frequent capitalised terms as glossary candidates."""
    counts: dict[str, int] = {}
    for context in contexts:
        for word in re.findall(r"\b[A-Z][A-Za-z]{3,}\b", context.get("text", "")):
            counts[word] = counts.get(word, 0) + 1

    terms = []
    for term, count in sorted(counts.items(), key=lambda item: -item[1])[:25]:
        if count < 2:
            continue
        definition = ""
        for context in contexts:
            for sentence in _sentences(context.get("text", "")):
                if term in sentence:
                    definition = sentence
                    break
            if definition:
                break
        terms.append(
            {
                "term": term,
                "definition": definition or f"Term appearing {count} times in the material.",
                "context": "Appears in the uploaded material.",
            }
        )
    return {"terms": terms}


def extractive_document_summary(contexts: list[dict]) -> dict:
    """Build a short 2-3 sentence summary and key terms from passages."""
    sentences: list[str] = []
    for context in contexts:
        sentences.extend(_sentences(context.get("text", "")))

    summary_sentences = sentences[:3]
    summary = " ".join(summary_sentences).strip()
    if not summary:
        summary = "No summary available."

    counts: dict[str, int] = {}
    for context in contexts:
        for word in re.findall(r"\b[A-Za-z][A-Za-z-]{3,}\b", context.get("text", "")):
            lowered = word.lower()
            counts[lowered] = counts.get(lowered, 0) + 1

    # Prefer terms that appear more than once; fall back to the most common
    # words so a short document still yields key terms.
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    key_terms: list[str] = []
    for term, count in ranked:
        if count < 2 and len(key_terms) >= 5:
            break
        if term in {"that", "this", "with", "from", "have", "will", "your", "their"}:
            continue
        key_terms.append(term)
        if len(key_terms) >= 10:
            break
    if not key_terms:
        key_terms = [word for word, _ in ranked[:5]]

    return {"summary": summary, "key_terms": key_terms}


def extractive_evaluation(question: str, student_answer: str, contexts: list[dict]) -> dict:
    """Score an answer by how much of the material's vocabulary it covers."""
    material_tokens: set[str] = set()
    for context in contexts:
        material_tokens.update(tokenize(context.get("text", "")))

    answer_tokens = set(tokenize(student_answer))
    if not answer_tokens:
        coverage = 0.0
    else:
        coverage = len(answer_tokens & material_tokens) / len(answer_tokens)

    # An answer that is not grounded in the material's vocabulary scores low.
    score = int(min(100, max(0, round(coverage * 110))))

    gaps = []
    if score < 60:
        gaps.append(
            "Your answer does not use the terminology of the material, which suggests "
            "key points from the source were missed."
        )
    if not student_answer.strip():
        gaps.append("No answer was provided.")

    model_answer = " ".join(_sentences(contexts[0].get("text", ""))[:4]) if contexts else ""

    return {
        "score": score,
        "max_score": 100,
        "verdict": (
            "The answer covers some of the material's key terms."
            if score >= 60
            else "The answer is missing content that is present in the material."
        ),
        "strengths": (
            ["You used terminology that appears in the material."] if score >= 60 else []
        ),
        "gaps": gaps,
        "errors": [],
        "model_answer": model_answer,
        "suggestions": [
            "Re-read the cited pages and include the specific terms the material uses.",
            "Structure the answer as definition, then key points, then an example.",
        ],
    }



def extractive_marking(question: str, student_answer: str, contexts: list[dict], marks: float = 10.0) -> dict:
    """Mark an answer offline: the scheme is the material's sentences closest to the question.

    A point is made when the answer has at least half of its words, partly made
    from a quarter; the post-processing in apps.learner.marking rescales the
    marks and rounds them to halves.
    """
    question_tokens = set(tokenize(question))
    candidates = []
    for index, context in enumerate(contexts, start=1):
        for sentence in _sentences(context.get("text", "")):
            tokens = set(tokenize(sentence))
            if len(tokens) < 3:
                continue
            candidates.append((len(tokens & question_tokens) / (len(question_tokens) or 1), -index, sentence, index, tokens))
    candidates.sort(reverse=True)
    wanted = max(2, min(6, round(marks / 2)))
    picked, seen = [], set()
    for _, _, sentence, index, tokens in candidates:
        key = frozenset(tokens)
        if key in seen:
            continue
        seen.add(key)
        picked.append((sentence, index, tokens))
        if len(picked) == wanted:
            break
    answer_sentences = _sentences(student_answer) or [student_answer]
    share = marks / (len(picked) or 1)
    points = []
    for sentence, index, tokens in picked:
        best, best_overlap = "", 0.0
        for line in answer_sentences:
            overlap = len(tokens & set(tokenize(line))) / len(tokens)
            if overlap > best_overlap:
                best, best_overlap = line, overlap
        status = "made" if best_overlap >= 0.5 else "partial" if best_overlap >= 0.25 else "missing"
        points.append({
            "point": sentence, "marks": share, "status": status,
            "awarded": share if status == "made" else share / 2 if status == "partial" else 0.0,
            "quote": best.strip() if status != "missing" else "", "source": index,
        })
    got = sum(p["awarded"] for p in points)
    missing = [p["point"] for p in points if p["status"] != "made"]
    return {
        "points": points,
        "errors": [],
        "comment": ("The answer covers the main points of the material." if got >= 0.7 * marks
                    else "Several points from the material are missing or only touched on."),
        "model_answer": " ".join(p["point"] for p in points),
        "next_time": f"Add: {missing[0]}" if missing else "Keep this structure and add an example.",
    }


def _topic_from(context: dict, sentence: str) -> str:
    """Derive a short topic tag for a passage."""
    title = context.get("document_title", "")
    if title:
        base = re.sub(r"\.[A-Za-z0-9]+$", "", title)
        return " ".join(base.split()[:4])[:60]
    words = tokenize(sentence)[:4]
    return " ".join(words)[:60] or "General"
