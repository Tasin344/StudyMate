"""The showcase course: original BIO 101 photosynthesis material.

Slide decks are kept as plain text (``materials/*.txt``: ``#`` deck title,
``##`` slide title, ``-`` bullet) and rendered to PDF with reportlab when the
course is seeded, so the repository holds reviewable text rather than binary
files.  The notes and the Bangla handout are uploaded as plain text.

Used by ``manage.py seed_showcase``, by ``seed_e2e`` and by the labelled
concept-extraction check in ``apps/learner/tests/test_extraction_quality.py``.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

MATERIALS_DIR = Path(__file__).resolve().parent / "materials"

COURSE_CODE = "BIO 101"
COURSE_TITLE = "Photosynthesis"
COURSE_DESCRIPTION = (
    "How plants turn light into sugar: light and pigments, the light-dependent reactions, the Calvin cycle "
    "and the limiting factors of photosynthesis."
)


@dataclass(frozen=True)
class Material:
    source: str  # file name in materials/
    title: str
    file_type: str  # "pdf" (rendered from the slide source) or "txt" (uploaded as is)

    @property
    def filename(self) -> str:
        stem = self.source.rsplit(".", 1)[0]
        return f"{stem}.{self.file_type}"


MATERIALS = (
    Material("01-light-and-pigments.txt", "Lecture 1 - Light and pigments", "pdf"),
    Material("02-light-dependent-reactions.txt", "Lecture 2 - The light-dependent reactions", "pdf"),
    Material("03-calvin-cycle.txt", "Lecture 3 - The Calvin cycle", "pdf"),
    Material("04-limiting-factors.txt", "Revision notes - Limiting factors", "txt"),
    Material("05-bangla-handout.txt", "সালোকসংশ্লেষণ: এক নজরে (Bangla handout)", "txt"),
)


def read_source(material: Material) -> str:
    return (MATERIALS_DIR / material.source).read_text(encoding="utf-8")


def parse_slides(text: str) -> tuple[str, list[tuple[str, list[str]]]]:
    """``(deck title, [(slide title, [bullet, ...]), ...])`` of a slide source."""
    deck, slides = "", []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            slides.append((line[3:].strip(), []))
        elif line.startswith("# "):
            deck = line[2:].strip()
        elif line.startswith("- ") and slides:
            slides[-1][1].append(line[2:].strip())
    return deck, slides


def build_pdf(text: str) -> bytes:
    """Render a slide source as a landscape slide deck (one slide per page)."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    deck, slides = parse_slides(text)
    width, height = landscape(A4)
    margin = 56
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(width, height))
    pdf.setTitle(deck)
    pdf.setAuthor("StudyMate showcase")
    for number, (title, bullets) in enumerate(slides, start=1):
        y = height - margin
        if number == 1 and deck:
            pdf.setFont("Helvetica", 13)
            pdf.setFillColor(HexColor("#6b7280"))
            pdf.drawString(margin, y, deck)
            y -= 34
        pdf.setFillColor(HexColor("#111827"))
        pdf.setFont("Helvetica-Bold", 28)
        pdf.drawString(margin, y, title)
        y -= 48
        pdf.setFont("Helvetica", 17)
        for bullet in bullets:
            lines = simpleSplit(bullet, "Helvetica", 17, width - 2 * margin - 24)
            # The bullet is drawn, not typed, so the text layer holds only the sentence.
            pdf.setFillColor(HexColor("#f97316"))
            pdf.circle(margin + 5, y + 5, 3, stroke=0, fill=1)
            pdf.setFillColor(HexColor("#111827"))
            for line in lines:
                pdf.drawString(margin + 24, y, line)
                y -= 24
            y -= 12
        pdf.setFont("Helvetica", 10)
        pdf.setFillColor(HexColor("#6b7280"))
        pdf.drawRightString(width - margin, 30, f"{number} / {len(slides)}")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def material_bytes(material: Material) -> bytes:
    """The file a student would upload for ``material``."""
    text = read_source(material)
    if material.file_type == "pdf":
        return build_pdf(text)
    return text.encode("utf-8")


def extracted_pages(material: Material) -> list[tuple[int, str]]:
    """The pages the real text extractor reads from ``material``'s file."""
    from apps.ai_engine.extractors import extract_text

    fd, path = tempfile.mkstemp(suffix=f".{material.file_type}")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(material_bytes(material))
        return extract_text(path, material.file_type)
    finally:
        os.unlink(path)
