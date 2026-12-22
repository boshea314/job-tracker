"""One-page, text-based PDF. From build_letter_pdf.py in the cover letter editor handoff.

The signer's name comes from config/profile.local.yaml (see `jobapp.profile.full_name`).
"""

import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate


def pdf_name(company: str, name: str) -> str:
    # Windows refuses these characters and trailing dots in file names.
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", company)
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    signer = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .")
    return f"{safe or 'Company'} Cover Letter - {signer}.pdf"


def build_pdf(company: str, salutation: str, paragraphs: list[str], out_dir: Path, *,
              name: str, closing: str = "Best,") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / pdf_name(company, name)
    style = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=16, spaceAfter=12)
    doc = SimpleDocTemplate(str(out), pagesize=letter, leftMargin=inch, rightMargin=inch,
                            topMargin=inch, bottomMargin=inch, title=out.stem, author=name)
    story = [Paragraph(escape(t), style) for t in (salutation, *paragraphs)]
    story.append(Paragraph(f"{escape(closing)}<br/>{escape(name)}", style))
    doc.build(story)
    if doc.page > 1:
        raise ValueError(f"The letter runs to {doc.page} pages; it must fit on one.")
    return out
