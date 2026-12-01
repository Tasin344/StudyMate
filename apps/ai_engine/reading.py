"""Read with the tutor: the document and page a question is asked from.

The reader's tutor panel sends the open document and page with every question
(``document`` + ``page`` on ask / ask_stream, validated in apps/api/chat_reading.py).
This module holds the pieces that need no database: the context itself, whether a
question is about "this page", and the order "the open page and its neighbours first".
Retrieval uses them in :meth:`apps.ai_engine.rag.RAGService.search`, the prompt in
:func:`apps.ai_engine.prompts.reading_instruction`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: How much of the open page's text goes into the prompt.
PAGE_TEXT_LIMIT = 3000


@dataclass(frozen=True)
class ReadingContext:
    """The document and page open in the reader when the question was asked."""

    document_id: str
    title: str
    page: int
    #: The page's extracted text (DocumentPage.text), untrusted material.
    page_text: str = ""
    #: "Page", or "Slide" for slides.
    page_label: str = "Page"
    #: How many pages the document has (0: unknown).
    page_count: int = 0
    #: Set by retrieval when the passages ARE pages of the document ("explain this page",
    #: "explain page 3"): those pages. Empty when the passages were searched for.
    focus: tuple[int, ...] = field(default=())
    #: The document is a question paper (:func:`looks_like_question_paper`): its questions are
    #: worked out by the model reading the pages (apps/api/chat_solve.py), not searched for.
    paper: bool = False

    def metadata(self) -> dict:
        """Stored on the answer (``Message.metadata["reading"]``)."""
        return {"document": str(self.document_id), "page": int(self.page)}


# "this page", "this slide", "the current page", "here" - and Bangla / Banglish
# ("এই পৃষ্ঠা", "এই পেজ", "এখানে", "ei page", "ekhane"). "the page" alone is NOT the open
# page: "What is the page table?" is an operating-systems question.
_THIS_PAGE_EN = re.compile(
    r"\b(?:this|current|that|present)\s+(?:page|slide|pg|section)\b(?!\s+(?:table|fault|rank|replacement|size))"
    r"|\bhere\b(?!\s+(?:is|are)\b)"
    r"|\bon\s+the\s+(?:current|open)\s+(?:page|slide)\b",
    re.IGNORECASE,
)
# Python's \b does not work in Bengali script (vowel signs are no \w): delimit by hand.
_THIS_PAGE_BN = re.compile(
    r"(?:^|[\s\"'(])(?:এই|এ)\s*(?:পৃষ্ঠা|পাতা|পেজ|স্লাইড)"
    r"|(?:^|[\s\"'(])এখানে(?=$|[\s?।!,.])"
)
_THIS_PAGE_BANGLISH = re.compile(r"\b(?:ei|e)\s+(?:page|pata|slide)\b|\bekhane\b", re.IGNORECASE)


def refers_to_this_page(text: str) -> bool:
    """Is the question about the page the student has open?"""
    text = text or ""
    return bool(_THIS_PAGE_EN.search(text) or _THIS_PAGE_BN.search(text) or _THIS_PAGE_BANGLISH.search(text))


def page_distance(chunk, page: int) -> int:
    try:
        return abs(int(getattr(chunk, "page_number", 0) or 0) - int(page))
    except (TypeError, ValueError):
        return 1_000_000


def near_page_first(chunks: list, page: int) -> list:
    """The open page's passages first, then its neighbours', then the rest - each group in its own order."""
    def bucket(chunk) -> int:
        distance = page_distance(chunk, page)
        return 0 if distance == 0 else 1 if distance == 1 else 2

    return sorted(chunks, key=bucket)  # sorted() is stable: relevance order within a group


# -- what a request from the reader is about ------------------------------------------------
#: Words of the reader's own requests that name no topic: the quick actions ("Summarise this
#: page", "Key terms on this page", "Quiz me on this page: ask me 2-3 short questions, one at a
#: time."), video requests ("suggest videos for this page") and complaints ("videos are wrong").
_PAGE_REQUEST_FILLER = frozenset("""
    summarise summarize summary summaries explain explanation key terms term terminology quiz me ask asking
    short questions question one at a time page pages slide slides this current present here that the
    of on for in about with to from please pls plz can could you u r your i we us my some any give show
    suggest suggesting suggested recommend find send share watch videos video vodeos vodeo youtube yt
    tutorials tutorial lectures lecture classes class wrong incorrect irrelevant unrelated not related
    relevant useless bad different nothing do have has are is be should must based course name topic
    topics giving gave and or it its them these those all
    ei e er pata ekhane dao daw den din koro korun chai lagbe niye gula gulo vul bhul
    এই এ পৃষ্ঠা পৃষ্ঠার পৃষ্ঠাটা পাতা পাতার পেজ পেজের স্লাইড এখানে জন্য ভিডিও ভিডিওগুলো সাজেস্ট করো করুন দাও দিন
    নিয়ে সম্পর্কে ব্যাখ্যা সারসংক্ষেপ মূল পরিভাষা কুইজ নাও থেকে ভুল সাথে মিলছে না
""".split())


def page_request_topic(text: str) -> str:
    """The topic words of a request from the reader; "" when it only points at the page.

    "Summarise this page", "suggest videos for this page" and "videos are wrong" name no topic:
    their topic is the page's. "videos on photosynthesis" and "What do ribosomes do?" keep theirs.
    """
    words = re.findall(r"[\w\u0980-\u09FF+#]+", (text or "").casefold())
    kept = [w for w in words if w not in _PAGE_REQUEST_FILLER and not w.isdigit() and len(w) > 1
            and not re.fullmatch(r"\d+-\d+|[\u09E6-\u09EF]+", w)]
    return " ".join(kept)


# "question 3", "Q5", "MCQ 4", "creative question 1 part kha", "2(b)", "number 7", "4 no proshner",
# "৩ নং প্রশ্নের", "প্রশ্ন ৫": one of the paper's questions. "page 3", "the 3 laws", "chapter 2" are not.
_NUM = r"(?:\d{1,3}|[\u09E6-\u09EF]{1,3})"
_QUESTION_REF_RE = re.compile(
    rf"\b(?:questions?|ques|qn|q|mcqs?|cqs?|problems?|exercises?|ex|sums?|numbers?|no)\s*\.?\s*{_NUM}\b"
    rf"|(?:^|[\s(])\d{{1,2}}\s*\(\s*(?:[a-h]|i{{1,3}}|iv|ka|kha|ga|gha|[কখগঘ])\s*\)"
    rf"|(?:^|\s){_NUM}\s*(?:no|nong|num|number)\.?\s+(?:proshn|proshno|question|q\b|qs?\b|mcq|cq)"
    rf"|\bpart\s+(?:[a-h]|ka|kha|ga|gha)\b"
    rf"|(?:^|\s){_NUM}\s*(?:নং|নম্বর)"
    rf"|প্রশ্ন\S*\s+{_NUM}(?=$|[\s?।,.(])"
    rf"|(?:সৃজনশীল|বহুনির্বাচনি)\s+(?:প্রশ্ন\S*\s+)?{_NUM}",
    re.IGNORECASE,
)


def names_a_question(text: str) -> bool:
    """Does the request point at one of the paper's questions ("question 3", "৩ নং", "2(b)")?"""
    return bool(_QUESTION_REF_RE.search(text or ""))


# Titles of papers. Not "test" / "final" / "mid" / "quiz": "Software testing", "Midterm review notes".
_PAPER_TITLE_RE = re.compile(
    r"question|\bpaper\b|\bexam|assignment|worksheet|problem[\s_-]*set|homework|model[\s_-]*test|\bmcq"
    r"|প্রশ্ন|পরীক্ষা",
    re.IGNORECASE,
)
_OPTION_RE = re.compile(r"\(\s*(?:[a-d]|[কখগঘ])\s*\)", re.IGNORECASE)
_NUMBERED_QUESTION_RE = re.compile(r"(?:^|\s)(?:\d{1,2}|[\u09E6-\u09EF]{1,2})[.)]\s+[^\n]{4,200}?(?:\?|।|\[\s*\d+\s*\])",
                                   re.MULTILINE)
_TASK_RE = re.compile(r"(?:^|\s)(?:\d{1,2}|[\u09E6-\u09EF]{1,2})[.)]\s+(?:find|show|prove|solve|factori[sz]e|calculate|"
                      r"evaluate|determine|simplify|write|draw|what|which|নির্ণয়|দেখাও|প্রমাণ)", re.IGNORECASE)


def looks_like_question_paper(title: str, page_text: str) -> bool:
    """Is the document a question paper (exam, model test, assignment), by its title or its page?"""
    if _PAPER_TITLE_RE.search(title or ""):
        return True
    text = page_text or ""
    if len(_OPTION_RE.findall(text)) >= 6:  # multiple-choice options: (a)-(d), (ক)-(ঘ)
        return True
    return len(_NUMBERED_QUESTION_RE.findall(text)) + len(_TASK_RE.findall(text)) >= 3
