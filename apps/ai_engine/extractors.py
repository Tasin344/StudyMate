"""Text extraction for the supported document formats.

Each extractor returns a list of ``(page_number, text)`` pairs so that every
chunk keeps an accurate page (PDF/DOCX) or slide (PPTX) reference.
"""

from __future__ import annotations

import logging
import os
from typing import Callable

from django.conf import settings

from apps.core.utils import normalize_whitespace

logger = logging.getLogger("studymate.ai")

#: Characters per page when splitting a plain-text file, so that TXT uploads
#: still get meaningful "page" numbers for citation.
TEXT_PAGE_CHARS = 3000


class ExtractionError(Exception):
    """Raised when a document cannot be read."""


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def extract_pdf(path: str, *, max_pages: int | None = None,
                previous: dict[int, str] | None = None) -> list[tuple[int, str]]:
    """Extract text page by page from a PDF.

    Pages without selectable text (scans, photos of notes) are read by the AI
    model when it is available (:mod:`apps.ai_engine.ocr`); every page keeps
    its number in the original document.  ``max_pages`` (default
    ``MAX_DOCUMENT_PAGES``) is the caller's page limit: a longer PDF is
    refused by the caller, so its pages are never sent to the model.

    ``previous`` (re-processing an indexed document) maps page numbers to the
    text stored the last time: a page the model cannot read now keeps its
    earlier reading when that one was good, instead of falling back to a
    garbled text layer (a busy model must not make a document worse).
    """
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("pypdf is not installed.") from exc

    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            # An empty user password is common for "no copying" PDFs.
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError(
                    "This PDF is password protected and cannot be read."
                ) from exc

        pages: list[tuple[int, str]] = []
        for number, page in enumerate(reader.pages, start=1):
            try:
                raw = page.extract_text() or ""
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not extract text from PDF page %s: %s", number, exc)
                raw = ""
            text = normalize_whitespace(raw)
            pages.append((number, text))
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Failed to read the PDF: {exc}") from exc

    from . import ocr

    scanned = [number for number, text in pages if ocr.page_needs_reading(text)]
    if scanned:
        limit = int(settings.MAX_DOCUMENT_PAGES if max_pages is None else max_pages)
        pages = _read_scanned_pages(reader, pages, scanned, limit, previous or {})
    return pages


def _earlier_readings(pages, scanned, previous) -> list[tuple[int, str]]:
    """``pages`` with each unread page in ``scanned`` given its earlier reading, if that was good."""
    from . import ocr

    kept = []
    for number, text in pages:
        earlier = normalize_whitespace(previous.get(number) or "")
        if number in scanned and earlier and not ocr.page_needs_reading(earlier):
            kept.append((number, earlier))
        else:
            kept.append((number, text))
    return kept


def _unread(pages, unread) -> list[tuple[int, str]]:
    """The fallback ``unread`` (see :func:`_earlier_readings`), logging the pages that keep an earlier reading."""
    restored = sum(1 for (_, text), (_, kept) in zip(pages, unread) if text != kept)
    if restored:
        logger.info("Scanned PDF: %d page(s) keep their earlier reading.", restored)
    return unread


def _read_scanned_pages(reader, pages, scanned, limit, previous=None) -> list[tuple[int, str]]:
    """``pages`` with the scanned ones read by the model (see :func:`extract_pdf`).

    A PDF that also has selectable text keeps it when the model is not
    available or fails (a page read well the last time keeps that reading); a
    fully scanned one raises ``ExtractionError`` with a message for the
    student (the details are logged, never shown).
    """
    from . import ocr

    previous = previous or {}
    unread = _earlier_readings(pages, set(scanned), previous)  # what a page is when the model fails
    has_text = any(text for _, text in unread)
    if len(pages) > limit:
        if has_text:
            return _unread(pages, unread)  # the caller refuses it with its page-limit message
        raise ExtractionError(
            f"This document has {len(pages)} pages; the limit is {limit} pages per document. "
            "Split it into smaller files and upload them separately."
        )
    if not ocr.ocr_available():
        if has_text:
            return _unread(pages, unread)
        logger.warning("A scanned PDF cannot be read: the page reader is off or has no Gemini model.")
        raise ExtractionError(ocr.UNAVAILABLE_MESSAGE)

    try:
        read = ocr.transcribe_pages(reader, scanned)
    except Exception as exc:  # noqa: BLE001 - OCRUnavailable, or anything unexpected: logged, never shown
        logger.warning("Scanned PDF pages could not be read: %s", exc,
                       exc_info=not isinstance(exc, ocr.OCRUnavailable))
        if has_text:
            return _unread(pages, unread)
        raise ExtractionError(ocr.UNAVAILABLE_MESSAGE) from exc

    merged = []
    for number, text in unread:
        transcript = normalize_whitespace(read.get(number, ""))
        merged.append((number, transcript or text))
    if not any(text for _, text in merged):
        raise ExtractionError("No readable text was found in this PDF.")
    return merged


# --------------------------------------------------------------------------
# DOCX
# --------------------------------------------------------------------------
def extract_docx(path: str) -> list[tuple[int, str]]:
    """Extract text from a DOCX, grouping it into logical "pages".

    DOCX has no fixed page concept, so paragraphs are packed into
    page-sized blocks.  The numbers are still stable and citable.
    """
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("python-docx is not installed.") from exc

    try:
        document = docx.Document(path)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Failed to read the DOCX file: {exc}") from exc

    blocks: list[str] = []

    for paragraph in document.paragraphs:
        text = (paragraph.text or "").strip()
        if not text:
            continue
        style = (paragraph.style.name or "").lower() if paragraph.style else ""
        # Render headings with markdown so the LLM sees document structure.
        if style.startswith("heading"):
            level = "".join(ch for ch in style if ch.isdigit()) or "1"
            blocks.append(f"{'#' * min(int(level), 6)} {text}")
        elif "list" in style:
            blocks.append(f"- {text}")
        else:
            blocks.append(text)

    # Tables carry a lot of course material; flatten them row by row.
    for table in document.tables:
        for row in table.rows:
            cells = [(cell.text or "").strip() for cell in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))

    if not blocks:
        raise ExtractionError("No text could be extracted from this DOCX file.")

    return _paginate_blocks(blocks)


# --------------------------------------------------------------------------
# PPTX
# --------------------------------------------------------------------------
def extract_pptx(path: str) -> list[tuple[int, str]]:
    """Extract text slide by slide from a PPTX."""
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("python-pptx is not installed.") from exc

    try:
        presentation = Presentation(path)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Failed to read the PPTX file: {exc}") from exc

    slides: list[tuple[int, str]] = []
    for number, slide in enumerate(presentation.slides, start=1):
        parts: list[str] = []

        for shape in slide.shapes:
            # Slide title.
            if getattr(shape, "has_text_frame", False):
                text = (shape.text_frame.text or "").strip()
                if text:
                    parts.append(text)

            # Tables on slides.
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [(cell.text or "").strip() for cell in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))

            # Speaker notes carry content that is not on the slide itself.
            if getattr(shape, "has_notes_slide", False):
                try:
                    notes = shape.notes_slide.notes_text_frame.text
                    if notes and notes.strip():
                        parts.append(f"Notes: {notes.strip()}")
                except Exception:  # noqa: BLE001 - notes are optional
                    pass

        slides.append((number, normalize_whitespace("\n".join(parts))))

    if not any(text for _, text in slides):
        raise ExtractionError("No text could be extracted from this presentation.")

    return slides


# --------------------------------------------------------------------------
# TXT
# --------------------------------------------------------------------------
def extract_txt(path: str) -> list[tuple[int, str]]:
    """Extract text from a plain-text file, split into page-sized blocks."""
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            with open(path, "r", encoding=encoding) as handle:
                content = handle.read()
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 never fails
        raise ExtractionError("Could not decode the text file.")

    content = content.replace("\r\n", "\n").replace("\r", "\n")
    if not content.strip():
        raise ExtractionError("The text file is empty.")

    # A plain-text file has no pages of its own, so the content is cut into
    # page-sized pieces.  Handing the whole file to ``_paginate_blocks`` as
    # one block would always produce a single page, which leaves every
    # chunk numbered "Section 1" and makes the citation preview return the
    # entire file.
    return [
        (number, normalize_whitespace(text))
        for number, text in enumerate(_split_text_pages(content), start=1)
    ]


def _split_text_pages(content: str, page_chars: int = TEXT_PAGE_CHARS) -> list[str]:
    """Split plain text into page-sized pieces.

    The split prefers a paragraph boundary so that a section is not cut in
    the middle of a sentence.  A single paragraph that is longer than a page
    is cut at the page length.
    """
    pages: list[str] = []
    buffer: list[str] = []
    length = 0

    for paragraph in content.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        while len(paragraph) > page_chars:
            if buffer:
                pages.append("\n\n".join(buffer))
                buffer = []
                length = 0
            pages.append(paragraph[:page_chars])
            paragraph = paragraph[page_chars:].strip()
        if not paragraph:
            continue

        if buffer and length + len(paragraph) + 2 > page_chars:
            pages.append("\n\n".join(buffer))
            buffer = []
            length = 0

        buffer.append(paragraph)
        length += len(paragraph) + 2

    if buffer:
        pages.append("\n\n".join(buffer))

    return pages


# --------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------
_EXTRACTORS: dict[str, Callable[[str], list[tuple[int, str]]]] = {
    "pdf": extract_pdf,
    "docx": extract_docx,
    "pptx": extract_pptx,
    "txt": extract_txt,
}


def detect_file_type(filename: str) -> str | None:
    """Return the file type key for a filename, or None if unsupported."""
    _, extension = os.path.splitext(filename or "")
    extension = extension.lower().lstrip(".")
    if extension in _EXTRACTORS:
        return extension
    return None


def extract_text(path: str, file_type: str, *, max_pages: int | None = None,
                 previous: dict[int, str] | None = None) -> list[tuple[int, str]]:
    """Extract text from a document.

    Args:
        path: absolute path to the file on disk.
        file_type: one of ``pdf``, ``docx``, ``pptx``, ``txt``.
        max_pages: the caller's page limit for a PDF (see :func:`extract_pdf`).
        previous: a re-processed PDF's stored page texts (see :func:`extract_pdf`).

    Returns:
        A list of ``(page_number, text)`` pairs.
    """
    extractor = _EXTRACTORS.get((file_type or "").lower())
    if extractor is None:
        raise ExtractionError(f"Unsupported file type: {file_type!r}")
    if extractor is extract_pdf:
        return extract_pdf(path, max_pages=max_pages, previous=previous)
    return extractor(path)


def _paginate_blocks(blocks: list[str], page_chars: int = TEXT_PAGE_CHARS) -> list[tuple[int, str]]:
    """Pack text blocks into page-sized groups."""
    pages: list[tuple[int, str]] = []
    buffer: list[str] = []
    length = 0

    for block in blocks:
        block = block.strip()
        if not block:
            continue
        buffer.append(block)
        length += len(block) + 1
        if length >= page_chars:
            pages.append((len(pages) + 1, normalize_whitespace("\n".join(buffer))))
            buffer = []
            length = 0

    if buffer:
        pages.append((len(pages) + 1, normalize_whitespace("\n".join(buffer))))

    return pages
