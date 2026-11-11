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
def extract_pdf(path: str) -> list[tuple[int, str]]:
    """Extract text page by page from a PDF."""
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

        if not any(text for _, text in pages):
            raise ExtractionError(
                "No selectable text was found in this PDF. It is probably a "
                "scanned image; OCR is not supported yet."
            )
        return pages
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Failed to read the PDF: {exc}") from exc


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


def extract_text(path: str, file_type: str) -> list[tuple[int, str]]:
    """Extract text from a document.

    Args:
        path: absolute path to the file on disk.
        file_type: one of ``pdf``, ``docx``, ``pptx``, ``txt``.

    Returns:
        A list of ``(page_number, text)`` pairs.
    """
    extractor = _EXTRACTORS.get((file_type or "").lower())
    if extractor is None:
        raise ExtractionError(f"Unsupported file type: {file_type!r}")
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
