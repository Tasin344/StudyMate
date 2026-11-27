"""Follow-up messages: "explain it more simply", "and NADPH?", "আরও সহজ করে বলো".

The tutor answered every message on its own (live QA run, 2026-11-24): a follow-up was searched
in the material - and on the web - word for word. :func:`is_follow_up` recognises a message that
leans on the previous turn (a lead such as "and"/"what about", or a reference such as "it"/"this"/
"এটা" or a cue such as "more simply"/"again"/"example", with at most one word of its own topic);
:func:`standalone_question` rewrites it with one short model call into a question that stands on
its own ("Why is the Calvin cycle important?"), which is then searched and answered as usual. Without
a model the previous question is attached instead (:func:`fallback_standalone`).
"""

from __future__ import annotations

import logging
import re
import unicodedata

logger = logging.getLogger("studymate.ai")

_LEAD = re.compile(r"^(?:and|but|what about|how about|and what about|what if|then what about|ar|aar)\b|^(?:আর|তাহলে|এবং)(?=\s|$)|^এর(?=\s)")
_PRONOUN = frozenset("""it its it's this that these those they them their theirs one ones above same former latter
    এটা এটি ওটা ওটি সেটা সেটি এগুলো ওগুলো এদের ওদের তাদের eta eti ota sheta segula egula ogula""".split())
_CUE = re.compile(
    r"\b(?:more\s+simply|simpler|simply|in\s+simple\s+(?:words|terms)|again|once\s+more|elaborate|more\s+detail"
    r"|in\s+detail|further|expand|examples?|analogy|continue|go\s+on|keep\s+going|next\s+one|the\s+rest"
    r"|step\s+\d+|(?:first|second|third|fourth|fifth|sixth|last|previous|next)\s+step|previous\s+answer|you\s+said"
    r"|your\s+(?:answer|explanation)|what\s+do\s+you\s+mean|mean\s+by\s+that|shorter|briefly|aro|abar|shohoj|sohoj"
    r"|udahoron|bistarito|porer|ager|bujhini|mane\s+ki)\b"
    r"|আরও|আরো|আবার|সহজ\s*করে|উদাহরণ|বিস্তারিত|পরের|আগের|ধাপ|মানে\s*কী|বুঝিনি"
)
_FILLER = frozenset(unicodedata.normalize("NFC", word) for word in """
    what why how when where which who whose is are was were be been do does did can could would will should shall
    please pls plz me i you your we us my a an the of in on at for to from with by or and but so also then just now ok okay
    give show tell explain describe say said mean means meaning make more most very again simply simple simpler terms words
    example examples analogy everyday step steps one ones about important work works working happen happens use uses used
    need needs further detail details elaborate expand continue go keep going next rest previous last first second third
    fourth fifth sixth answer explanation short shorter briefly brief bit little real life it its it's this that these those
    they them their same above
    কেন কী কি কিভাবে কীভাবে কোথায় কখন বলো বলুন বল দাও দিন দেখাও করে করো করুন একটা একটি আরও আরো আবার সহজ উদাহরণ গুরুত্বপূর্ণ
    বিস্তারিত পরের আগের ধাপ মানে বুঝিনি বুঝিয়ে একটু হয় হলো এটা এটি ওটা ওটি সেটা সেটি এগুলো ওগুলো এদের ওদের তাদের আর তাহলে এবং এর
    kore koro bolo bol dao den eta eti ota sheta aro abar shohoj sohoj ki keno kivabe kibhabe bujhiye bujhini ektu mane
    udahoron example ar aar porer ager""".split())
_WORDS = re.compile(r"[\w\u0980-\u09ff'’-]+")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").strip().lower().replace("’", "'")
    return re.sub(r"\s+", " ", text)


def is_follow_up(text: str) -> bool:
    """Does this message lean on the previous turn ("and NADPH?", "explain it more simply")?"""
    norm = _norm(text)
    if not norm or len(norm) > 200:
        return False
    if _LEAD.search(norm):
        return True
    words = _WORDS.findall(norm)
    cue = bool(_CUE.search(norm)) or any(word in _PRONOUN for word in words)
    if not cue:
        return False
    own = [w for w in words if w not in _FILLER and not w.isdigit() and len(w) > 1]
    return len(own) <= 1


_ABOUT = re.compile(r"\(about: (.+)\)$", re.S)


def fallback_standalone(question: str, previous_question: str) -> str:
    """Without a model: the follow-up with the previous question attached (for search and prompt).

    A chain of follow-ups keeps the question it started from ("why is it important? (about: What is
    the Calvin cycle?)"), not a nest of "(about: ... (about: ...))".
    """
    previous = previous_question.strip()
    nested = _ABOUT.search(previous)
    if nested:
        previous = nested.group(1).strip()
    return f"{question.strip()} (about: {previous})" if previous else question.strip()


REWRITE_SYSTEM = ("You rewrite a student's follow-up message in a tutoring chat as one standalone question. "
                  "You never answer it.")
REWRITE_PROMPT = """Earlier in the chat:
Student: {previous_question}
Tutor: {previous_answer}

The student's new message: {question}

Rewrite the new message as ONE standalone question or request that makes sense without the earlier chat:
replace words such as it, this, that, they, এটা, এর with what they refer to, and otherwise keep the student's
wording (a request to "explain more simply" stays a request for a simpler explanation of the same thing).
Write it in the same language as the new message. If the new message already stands on its own, return it
unchanged. Reply with the question only."""

_LABEL = re.compile(r"^(?:standalone\s+question|rewritten(?:\s+question)?|question|answer)\s*:\s*", re.I)


def _clean(raw: str) -> str:
    lines = [line.strip() for line in (raw or "").strip().splitlines() if line.strip()]
    if not lines:
        return ""
    text = _LABEL.sub("", lines[0].lstrip("#*- ").strip())
    return text.strip(" \"'“”‘’*`").strip()


def standalone_question(question: str, previous_question: str, previous_answer: str, *, client) -> tuple[str, str]:
    """``(question that stands on its own, "model" | "fallback")``."""
    from .prompts import sanitize_untrusted_text

    fallback = fallback_standalone(question, previous_question)
    if client is None or getattr(client, "use_fallback", True):
        return fallback, "fallback"
    prompt = REWRITE_PROMPT.format(
        previous_question=sanitize_untrusted_text(previous_question, max_length=400),
        previous_answer=sanitize_untrusted_text(previous_answer, max_length=1200),
        question=sanitize_untrusted_text(question, max_length=400),
    )
    try:
        raw = client.generate(prompt, system_instruction=REWRITE_SYSTEM, temperature=0.0, max_output_tokens=200)
    except Exception as exc:  # noqa: BLE001 - any failure means "use the fallback"
        logger.warning("Could not rewrite the follow-up %r: %s", question[:80], exc)
        return fallback, "fallback"
    if getattr(client, "use_fallback", False):
        return fallback, "fallback"  # the chain fell through to the local provider
    text = _clean(raw)
    if not text or len(text) > 300:
        return fallback, "fallback"
    return text, "model"
