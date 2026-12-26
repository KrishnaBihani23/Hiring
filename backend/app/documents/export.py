"""Writing a document out as DOCX and PDF.

One column, ordinary paragraphs, selectable text - nothing drawn as an image,
so a recruiter's software can read it. Both libraries allow commercial use:
python-docx is MIT, ReportLab's open-source toolkit is BSD 3-clause.

Long lines wrap and pages break on their own; a heading is kept with the line
after it. Text is written as Unicode, so accents and symbols survive.
"""

from __future__ import annotations

import io
import re
import unicodedata

from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MIME = "application/pdf"

# Characters a PDF font may not hold, mapped to something it does.
_REPLACEMENTS = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2022": "-", "\u00a0": " ",
    "\u2026": "...", "\u20b9": "INR ", "\u2192": "->", "\u00ad": "",
}


def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    for bad, good in _REPLACEMENTS.items():
        text = text.replace(bad, good)
    # Control characters are not allowed in either format. A tab becomes a
    # space rather than vanishing, which would run two words together.
    text = text.replace("\t", " ").replace("\r", " ")
    text = "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")
    return re.sub(r"[ ]+", " ", text).strip()


def _escape(text: str) -> str:
    return clean(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _visible(blocks: list[dict]) -> list[dict]:
    return [b for b in blocks if clean(b.get("text") or "")]


def to_docx(title: str, blocks: list[dict], questions: list[dict] | None = None) -> bytes:
    from docx import Document
    from docx.shared import Pt

    document = Document()
    for section in document.sections:
        section.left_margin = section.right_margin = Pt(54)
        section.top_margin = section.bottom_margin = Pt(54)

    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    first = True
    for block in _visible(blocks):
        text = clean(block["text"])
        category = block.get("category")
        if category == "heading":
            paragraph = document.add_paragraph()
            run = paragraph.add_run(text.upper())
            run.bold = True
            run.font.size = Pt(11)
            paragraph.paragraph_format.space_before = Pt(0 if first else 10)
            paragraph.paragraph_format.space_after = Pt(2)
            # A heading stays with the line that follows it.
            paragraph.paragraph_format.keep_with_next = True
        elif category == "contact" and first:
            paragraph = document.add_paragraph()
            run = paragraph.add_run(text)
            run.bold = True
            run.font.size = Pt(14)
            paragraph.paragraph_format.space_after = Pt(1)
        elif block.get("origin") == "code":
            paragraph = document.add_paragraph()
            run = paragraph.add_run(text)
            run.bold = category not in ("contact",)
            paragraph.paragraph_format.space_after = Pt(1)
            paragraph.paragraph_format.keep_with_next = True
        else:
            paragraph = document.add_paragraph(text, style="List Bullet"
                                               if category not in ("body", "summary") else None)
            paragraph.paragraph_format.space_after = Pt(3)
        first = False

    for question in questions or []:
        if not clean(question.get("answer") or ""):
            continue
        heading = document.add_paragraph()
        run = heading.add_run(clean(question.get("question") or ""))
        run.bold = True
        heading.paragraph_format.keep_with_next = True
        document.add_paragraph(clean(question["answer"]))

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def to_pdf(title: str, blocks: list[dict], questions: list[dict] | None = None) -> bytes:
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm, title=clean(title), author="",
        subject="", creator="Hiring Copilot")

    name_style = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=15, leading=18,
                                spaceAfter=2, alignment=TA_LEFT)
    heading_style = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=10.5, leading=13,
                                   spaceBefore=9, spaceAfter=2, alignment=TA_LEFT)
    fact_style = ParagraphStyle("fact", fontName="Helvetica-Bold", fontSize=10, leading=13,
                                spaceAfter=1, alignment=TA_LEFT)
    body_style = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=13.5,
                                spaceAfter=3, leftIndent=8, alignment=TA_LEFT)

    story: list = []
    first = True
    for block in _visible(blocks):
        text = _escape(block["text"])
        category = block.get("category")
        if category == "heading":
            story.append(KeepTogether([Paragraph(text.upper(), heading_style)]))
        elif category == "contact" and first:
            story.append(Paragraph(text, name_style))
        elif block.get("origin") == "code":
            story.append(Paragraph(text, fact_style))
        else:
            story.append(Paragraph(text, body_style))
        first = False

    for question in questions or []:
        if not clean(question.get("answer") or ""):
            continue
        story.append(Spacer(1, 6))
        story.append(Paragraph(_escape(question.get("question") or ""), heading_style))
        story.append(Paragraph(_escape(question["answer"]), body_style))

    if not story:
        story.append(Paragraph("This document is empty.", body_style))
    document.build(story)
    return buffer.getvalue()
