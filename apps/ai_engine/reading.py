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
