"""Bilingual .docx and .pdf export builders (SRS FR-4.3)."""

import html
import io
import re

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

CUE_PATTERN = re.compile(r"(\[[^\[\]]+\])")

CUE_LABELS = {
    "Preparation": "Preparation",
    "Live": "Live",
    "Ended": "Ended",
}


def _split_cues(script_body: str) -> list[tuple[str, bool]]:
    """Split a script body into (text, is_cue) fragments."""
    return [(frag, bool(CUE_PATTERN.fullmatch(frag))) for frag in CUE_PATTERN.split(script_body)]


def build_script_docx(event: dict, sections: list[dict]) -> bytes:
    doc = Document()
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(event["title"])
    run.bold = True
    run.font.size = Pt(18)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub = subtitle.add_run(
        f"{event['event_type']} | {'Bahasa Melayu' if event['language'] == 'BM' else 'English'} "
        f"| Status: {CUE_LABELS.get(event['status'], event['status'])}"
    )
    sub.font.size = Pt(11)

    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    header = table.rows[0].cells
    for i, head in enumerate(("Time & Stage Cues", "Spoken Script")):
        para = header[i].paragraphs[0]
        para.add_run(head).bold = True

    for section in sections:
        row = table.add_row()
        # Page-break protection: keep the section on one page.
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        cue_cell = row.cells[0]
        cue_cell.paragraphs[0].add_run(section["scheduled_time"]).bold = True
        body_cell = row.cells[1]
        para = body_cell.paragraphs[0]
        for frag, is_cue in _split_cues(section["script_body"]):
            r = para.add_run(frag)
            r.font.size = Pt(14)
            if is_cue:
                r.bold = True
                r.font.size = Pt(11)

    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if run.font.size is None:
                run.font.size = Pt(14)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_script_pdf(event: dict, sections: list[dict]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=event["title"])
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle("Body14", parent=styles["Normal"], fontSize=14, leading=19)
    cue_style = ParagraphStyle("Cue", parent=body_style, fontName="Helvetica-Bold", fontSize=10)
    head_style = ParagraphStyle("Head", parent=styles["Heading1"], fontSize=16, alignment=1)

    story = [Paragraph(html.escape(event["title"]), head_style)]
    # One table per section: each section stays intact on a page (page-break
    # protection), but pages can break BETWEEN sections. A single monolithic
    # table with NOSPLIT overflows when the script exceeds one page (LayoutError).
    rows = [[
        Paragraph("<b>Time & Stage Cues</b>", body_style),
        Paragraph("<b>Spoken Script</b>", body_style),
    ]]
    for section in sections:
        cues = Paragraph(
            f"<b>{html.escape(section['scheduled_time'])}</b>", body_style
        )
        script_html = ""
        for frag, is_cue in _split_cues(section["script_body"]):
            esc = html.escape(frag)
            script_html += (
                f'<font color="#0d47a1"><b>{esc}</b></font>' if is_cue else esc
            )
        rows.append([cues, Paragraph(script_html, body_style)])

        table = Table(rows, colWidths=[130, 400], repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f2fd")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            # Keep the current section's row intact.
            ("NOSPLIT", (0, 1), (-1, -1)),
        ]))
        story.append(table)
        story.append(Paragraph("", body_style))  # spacer between sections
        rows = rows[:1]  # retain header row for the next section
    doc.build(story)
    return buf.getvalue()


def build_postmortem_docx(event: dict, metrics: dict, prep_logs: list[dict],
                          live_logs: list[dict], ai_summary: str) -> bytes:
    doc = Document()
    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = head.add_run(f"Postmortem Report — {event['title']}")
    run.bold = True
    run.font.size = Pt(18)

    doc.add_heading("Metrics Summary", level=1)
    for line in (
        f"Total Edits: {metrics['total_edits']}",
        f"Pre-Event (Preparation) Edits: {metrics['preparation_edits']}",
        f"Live Edits: {metrics['live_edits']}",
        f"Script Modified: {metrics['percentage_modified']}%",
        f"Most Edited Section: {metrics['most_edited_section'] or 'N/A'}",
    ):
        doc.add_paragraph(line)

    doc.add_heading("Chapter 1: Pre-Event Script Adjustments", level=1)
    for log in prep_logs:
        doc.add_paragraph(
            f"[{log['created_at']}] {log['section_title']} ({log['input_modality']}): "
            f"{log['instruction_summary']}"
        )
    if not prep_logs:
        doc.add_paragraph("No pre-event edits recorded.")

    doc.add_heading("Chapter 2: Live Stage Incidents", level=1)
    for log in live_logs:
        doc.add_paragraph(
            f"[{log['created_at']}] {log['section_title']} ({log['input_modality']}): "
            f"{log['instruction_summary']}"
        )
    if not live_logs:
        doc.add_paragraph("No live edits recorded.")

    doc.add_heading("Chapter 3: AI Operational Review Summary", level=1)
    for para in (ai_summary or "").split("\n"):
        doc.add_paragraph(para)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_postmortem_pdf(event: dict, metrics: dict, prep_logs: list[dict],
                         live_logs: list[dict], ai_summary: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Postmortem — {event['title']}")
    styles = getSampleStyleSheet()
    story = [Paragraph(f"Postmortem Report — {html.escape(event['title'])}", styles["Title"])]

    def add_heading(text: str) -> None:
        story.append(Paragraph(html.escape(text), styles["Heading1"]))

    add_heading("Metrics Summary")
    for line in (
        f"Total Edits: {metrics['total_edits']}",
        f"Pre-Event (Preparation) Edits: {metrics['preparation_edits']}",
        f"Live Edits: {metrics['live_edits']}",
        f"Script Modified: {metrics['percentage_modified']}%",
        f"Most Edited Section: {metrics['most_edited_section'] or 'N/A'}",
    ):
        story.append(Paragraph(html.escape(line), styles["Normal"]))

    add_heading("Chapter 1: Pre-Event Script Adjustments")
    if prep_logs:
        for log in prep_logs:
            story.append(Paragraph(
                html.escape(f"[{log['created_at']}] {log['section_title']} "
                            f"({log['input_modality']}): {log['instruction_summary']}"),
                styles["Normal"]))
    else:
        story.append(Paragraph("No pre-event edits recorded.", styles["Normal"]))

    add_heading("Chapter 2: Live Stage Incidents")
    if live_logs:
        for log in live_logs:
            story.append(Paragraph(
                html.escape(f"[{log['created_at']}] {log['section_title']} "
                            f"({log['input_modality']}): {log['instruction_summary']}"),
                styles["Normal"]))
    else:
        story.append(Paragraph("No live edits recorded.", styles["Normal"]))

    add_heading("Chapter 3: AI Operational Review Summary")
    story.append(Paragraph(html.escape(ai_summary or "N/A"), styles["Normal"]))

    doc.build(story)
    return buf.getvalue()
