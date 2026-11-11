"""Export builders.

Turns the study material a student has generated into a PDF or a DOCX file.
Both formats are produced from the same intermediate representation so the
content stays identical between them.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

#: Colours used in the exported PDF.
PRIMARY = colors.HexColor("#4f46e5")
TEXT = colors.HexColor("#1c2333")
MUTED = colors.HexColor("#6b7280")
BORDER = colors.HexColor("#e6e8f0")
CORRECT = colors.HexColor("#059669")
WRONG = colors.HexColor("#e11d48")


@dataclass
class Block:
    """One element of an exported document."""

    kind: str  # heading | paragraph | bullet | numbered | table | quote | spacer | rule
    text: str = ""
    level: int = 1
    rows: list[list[str]] = field(default_factory=list)
    header: list[str] = field(default_factory=list)
    style: str = "normal"  # normal | correct | wrong | muted | question


@dataclass
class ExportDocument:
    """A document ready to be written out."""

    title: str
    subtitle: str = ""
    blocks: list[Block] = field(default_factory=list)
    footer: str = ""


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "SmTitle", parent=base["Title"], fontSize=20, leading=24,
            textColor=TEXT, spaceAfter=2, alignment=TA_LEFT,
        ),
        "subtitle": ParagraphStyle(
            "SmSubtitle", parent=base["Normal"], fontSize=10, leading=14,
            textColor=MUTED, spaceAfter=10,
        ),
        "h2": ParagraphStyle(
            "SmH2", parent=base["Heading2"], fontSize=13, leading=17,
            textColor=PRIMARY, spaceBefore=12, spaceAfter=5,
        ),
        "h3": ParagraphStyle(
            "SmH3", parent=base["Heading3"], fontSize=11, leading=15,
            textColor=TEXT, spaceBefore=9, spaceAfter=3,
        ),
        "body": ParagraphStyle(
            "SmBody", parent=base["Normal"], fontSize=10, leading=15,
            textColor=TEXT, spaceAfter=5,
        ),
        "bullet": ParagraphStyle(
            "SmBullet", parent=base["Normal"], fontSize=10, leading=15,
            textColor=TEXT, leftIndent=10, spaceAfter=2,
        ),
        "question": ParagraphStyle(
            "SmQuestion", parent=base["Normal"], fontSize=10.5, leading=15,
            textColor=TEXT, spaceAfter=4,
        ),
        "correct": ParagraphStyle(
            "SmCorrect", parent=base["Normal"], fontSize=9.5, leading=14,
            textColor=CORRECT, spaceAfter=3,
        ),
        "wrong": ParagraphStyle(
            "SmWrong", parent=base["Normal"], fontSize=9.5, leading=14,
            textColor=WRONG, spaceAfter=3,
        ),
        "muted": ParagraphStyle(
            "SmMuted", parent=base["Normal"], fontSize=9, leading=13,
            textColor=MUTED, spaceAfter=3,
        ),
        "cell": ParagraphStyle(
            "SmCell", parent=base["Normal"], fontSize=9, leading=12,
            textColor=TEXT,
        ),
        "cellHead": ParagraphStyle(
            "SmCellHead", parent=base["Normal"], fontSize=9, leading=12,
            textColor=colors.white,
        ),
    }


def _escape(text: str) -> str:
    """Escape XML-significant characters for reportlab's paragraph parser."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def render_pdf(document: ExportDocument) -> bytes:
    """Render an export document to PDF bytes."""
    styles = _styles()
    buffer = io.BytesIO()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=document.title,
        author="StudyMate AI",
    )

    story: list = []

    if document.title:
        story.append(Paragraph(_escape(document.title), styles["title"]))
    if document.subtitle:
        story.append(Paragraph(_escape(document.subtitle), styles["subtitle"]))
    if document.title or document.subtitle:
        story.append(HRFlowable(width="100%", thickness=0.7, color=BORDER, spaceAfter=10))

    for block in document.blocks:
        if block.kind == "heading":
            style = styles["h2"] if block.level == 1 else styles["h3"]
            story.append(Paragraph(_escape(block.text), style))
        elif block.kind == "paragraph":
            story.append(Paragraph(_escape(block.text), styles["body"]))
        elif block.kind == "question":
            story.append(Paragraph(_escape(block.text), styles["question"]))
        elif block.kind == "quote":
            story.append(Paragraph(_escape(block.text), styles["muted"]))
        elif block.kind == "bullet":
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(_escape(block.text), styles["bullet"]))],
                    bulletType="bullet",
                    start="•",
                    leftIndent=14,
                )
            )
        elif block.kind == "numbered":
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(_escape(block.text), styles["bullet"]))],
                    bulletType="1",
                    leftIndent=14,
                )
            )
        elif block.kind == "correct":
            story.append(Paragraph(_escape(block.text), styles["correct"]))
        elif block.kind == "wrong":
            story.append(Paragraph(_escape(block.text), styles["wrong"]))
        elif block.kind == "muted":
            story.append(Paragraph(_escape(block.text), styles["muted"]))
        elif block.kind == "rule":
            story.append(HRFlowable(width="100%", thickness=0.5, color=BORDER, spaceAfter=6))
        elif block.kind == "spacer":
            story.append(Spacer(1, 6))
        elif block.kind == "pagebreak":
            story.append(PageBreak())
        elif block.kind == "table":
            data = []
            if block.header:
                data.append(
                    [Paragraph(_escape(cell), styles["cellHead"]) for cell in block.header]
                )
            for row in block.rows:
                data.append([Paragraph(_escape(cell), styles["cell"]) for cell in row])

            # A table with neither a header nor any rows cannot be built:
            # ReportLab requires at least one row and one column.  The DOCX
            # renderer skips such a table for the same reason.
            if not data:
                continue

            table = Table(data, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY) if block.header else ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white) if block.header else ("TEXTCOLOR", (0, 0), (-1, -1), TEXT),
                        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafafe")]),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ]
                )
            )
            story.append(table)
            story.append(Spacer(1, 8))

    if not story:
        story.append(Paragraph("Nothing to export.", styles["body"]))

    def _footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, document.footer or "StudyMate AI")
        canvas.drawRightString(
            A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}"
        )
        canvas.restoreState()

    pdf.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()


# --------------------------------------------------------------------------
# DOCX
# --------------------------------------------------------------------------


def render_docx(document: ExportDocument) -> bytes:
    """Render an export document to DOCX bytes."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    buffer = io.BytesIO()
    doc = docx.Document()

    # Match the PDF's margins.
    for section in doc.sections:
        section.top_margin = docx.shared.Cm(1.6)
        section.bottom_margin = docx.shared.Cm(1.6)
        section.left_margin = docx.shared.Cm(1.8)
        section.right_margin = docx.shared.Cm(1.8)

    def _add(text: str, *, size=10, bold=False, italic=False, color=None, space_after=6, style=None):
        paragraph = doc.add_paragraph(style=style)
        run = paragraph.add_run(text)
        run.font.size = Pt(size)
        run.bold = bold
        run.italic = italic
        if color:
            run.font.color.rgb = RGBColor(*color)
        paragraph.paragraph_format.space_after = Pt(space_after)
        return paragraph

    if document.title:
        heading = _add(document.title, size=19, bold=True, color=(0x1C, 0x23, 0x33), space_after=2)
        heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if document.subtitle:
        _add(document.subtitle, size=9.5, color=(0x6B, 0x72, 0x80), space_after=12)

    for block in document.blocks:
        if block.kind == "heading":
            _add(
                block.text,
                size=13 if block.level == 1 else 11,
                bold=True,
                color=(0x4F, 0x46, 0xE5) if block.level == 1 else (0x1C, 0x23, 0x33),
                space_after=4,
            )
        elif block.kind == "paragraph":
            _add(block.text, size=10)
        elif block.kind == "question":
            _add(block.text, size=10.5, bold=True, space_after=3)
        elif block.kind == "quote":
            _add(block.text, size=9, italic=True, color=(0x6B, 0x72, 0x80))
        elif block.kind == "bullet":
            _add(block.text, size=10, style="List Bullet", space_after=2)
        elif block.kind == "numbered":
            _add(block.text, size=10, style="List Number", space_after=2)
        elif block.kind == "correct":
            _add(block.text, size=9.5, color=(0x05, 0x96, 0x69))
        elif block.kind == "wrong":
            _add(block.text, size=9.5, color=(0xE1, 0x1D, 0x48))
        elif block.kind == "muted":
            _add(block.text, size=9, color=(0x6B, 0x72, 0x80))
        elif block.kind == "rule":
            doc.add_paragraph("_" * 60).alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif block.kind == "spacer":
            doc.add_paragraph()
        elif block.kind == "pagebreak":
            doc.add_page_break()
        elif block.kind == "table":
            rows = block.rows
            if not rows and not block.header:
                continue
            table = doc.add_table(rows=0, cols=len(block.header) if block.header else len(rows[0]))
            table.style = "Table Grid"

            if block.header:
                cells = table.add_row().cells
                for index, text in enumerate(block.header):
                    cells[index].text = text
                    for paragraph in cells[index].paragraphs:
                        for run in paragraph.runs:
                            run.bold = True
                            run.font.size = Pt(9)
                            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

            for row in rows:
                cells = table.add_row().cells
                for index, text in enumerate(row):
                    if index < len(cells):
                        cells[index].text = text
                        for paragraph in cells[index].paragraphs:
                            for run in paragraph.runs:
                                run.font.size = Pt(9)

            doc.add_paragraph()

    if document.footer:
        _add(document.footer, size=8, color=(0x6B, 0x72, 0x80))

    doc.save(buffer)
    return buffer.getvalue()
