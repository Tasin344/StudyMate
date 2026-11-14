"""Past exam papers of the showcase course (``BIO 101 - Photosynthesis``).

Four finals, 2021-2024, written in the style of a Bangladeshi university
paper (header, "Answer any FIVE questions", marks in the right margin or in
brackets, sub-questions (a)/(b)/(c), short notes with "2×6=12").  The topics
drift the way real papers do: the early papers ask mostly about pigments,
the chloroplast and the Calvin cycle; the recent ones about the
light-dependent reactions (photolysis, the electron transport chain, ATP
synthase) and the limiting factors - the chapters the showcase student is
weakest in, so the forecast ranks them as "likely to cost you marks".

Three papers are uploaded as text; the 2024 paper is rendered to a PDF with
reportlab (marks drawn in the right margin) so the PDF extractor is used too.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile

logger = logging.getLogger("studymate.learner")

PAPERS_DIR = Path(__file__).resolve().parent / "papers"


@dataclass(frozen=True)
class PaperSource:
    source: str  # file name in papers/
    year: int
    term: str
    file_type: str  # "txt" (uploaded as is) or "pdf" (rendered)

    @property
    def filename(self) -> str:
        return f"{self.source.rsplit('.', 1)[0]}.{self.file_type}"


PAST_PAPERS = (
    PaperSource("bio101-final-2021.txt", 2021, "Final", "txt"),
    PaperSource("bio101-final-2022.txt", 2022, "Final", "txt"),
    PaperSource("bio101-final-2023.txt", 2023, "Final", "txt"),
    PaperSource("bio101-final-2024.txt", 2024, "Final", "pdf"),
)


def read_paper(source: PaperSource) -> str:
    return (PAPERS_DIR / source.source).read_text(encoding="utf-8")


def build_paper_pdf(text: str) -> bytes:
    """Render a paper: centred header lines, questions on the left, marks in the right margin."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    from apps.learner.papers import split_marks

    width, height = A4
    margin, size, leading = 56, 11, 16
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle("BIO 101 Final Examination")
    pdf.setAuthor("StudyMate showcase")
    y = height - margin
    in_header = True
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            y -= leading / 2
            continue
        if in_header and line[0].isdigit():
            in_header = False
            y -= leading / 2
        if in_header:
            pdf.setFont("Helvetica-Bold" if y > height - margin - 3 * leading else "Helvetica", size)
            pdf.drawCentredString(width / 2, y, " ".join(line.split()))
            y -= leading
            continue
        body, marks, group = split_marks(line)
        mark_text = ""
        if marks is not None:
            mark_text = line[len(body):].strip()
        pdf.setFont("Helvetica", size)
        indent = 0 if line[0].isdigit() else 18
        wrapped = simpleSplit(body, "Helvetica", size, width - 2 * margin - indent - 60) or [""]
        for index, part in enumerate(wrapped):
            if y < margin + leading:
                pdf.showPage()
                y = height - margin
                pdf.setFont("Helvetica", size)
            pdf.drawString(margin + indent, y, part)
            if mark_text and index == len(wrapped) - 1:
                pdf.drawRightString(width - margin, y, mark_text)
            y -= leading
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def paper_bytes(source: PaperSource) -> bytes:
    """The file a student would upload for ``source``."""
    text = read_paper(source)
    if source.file_type == "pdf":
        return build_paper_pdf(text)
    return text.encode("utf-8")


def ensure_past_papers(user, course, log=logger.info) -> int:
    """Upload and process the showcase papers that are missing (idempotent); returns the ready papers."""
    from apps.learner import papers
    from apps.learner.models import PastPaper

    for source in PAST_PAPERS:
        paper = PastPaper.objects.filter(owner=user, course=course, year=source.year, term=source.term).first()
        if paper is not None and paper.status == PastPaper.Status.READY:
            continue
        if paper is None:
            payload = paper_bytes(source)
            paper = PastPaper(owner=user, course=course, year=source.year, term=source.term,
                              original_filename=source.filename, file_type=source.file_type, file_size=len(payload))
            paper.file.save(source.filename, ContentFile(payload), save=True)
        paper = papers.process_paper(paper)
        log(f"Past paper {paper.label}: {paper.status}, {paper.question_count} questions.")
    papers.relink_if_stale(course)
    return PastPaper.objects.filter(owner=user, course=course, status=PastPaper.Status.READY).count()
