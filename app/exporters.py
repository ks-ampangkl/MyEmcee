"""Bilingual .docx and .pdf export builders (SRS FR-4.3)."""

import html
import io
import re
from datetime import datetime, timedelta, timezone

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

CUE_PATTERN = re.compile(r"(\[[^\[\]]+\])")

CUE_LABELS = {
    "Idle": "Idle",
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


# ------------------------------------------------- postmortem (executive format, Phase 3.3)

NAVY = "#182232"
GOLD = "#B8924A"
ALABASTER = "#FAF9F6"
HAIRLINE = "#E5E2DC"
SLATE = "#57534E"


def _fmt_ts(value: str) -> str:
    """Human-readable 'DD MMM YYYY, HH:MM:SS' in Asia/Kuala_Lumpur (UTC+8)."""
    try:
        dt = datetime.fromisoformat(str(value))
    except (ValueError, TypeError):
        return str(value or "")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    kl = timezone(timedelta(hours=8))
    return dt.astimezone(kl).strftime("%d %b %Y, %H:%M:%S")


def _fmt_date(value: str | None) -> str:
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(str(value))
    except (ValueError, TypeError):
        return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=8))).strftime("%d %b %Y, %H:%M")


def _audit_rows(logs: list[dict]) -> list[list]:
    """4-column rows: Timestamp | Script Section | Input | Modification Summary."""
    rows = []
    for log in logs:
        rows.append([
            _fmt_ts(log["created_at"]),
            log["section_title"],
            str(log["input_modality"]).capitalize(),
            log["instruction_summary"],
        ])
    return rows


def build_postmortem_docx(event: dict, metrics: dict, prep_logs: list[dict],
                          live_logs: list[dict], ai_summary: str) -> bytes:
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()

    def set_cell_bg(cell, hex_color: str) -> None:
        shading = OxmlElement("w:shd")
        shading.set(qn("w:val"), "clear")
        shading.set(qn("w:fill"), hex_color)
        cell._tc.get_or_add_tcPr().append(shading)

    def repeat_header(row) -> None:
        tr_pr = row._tr.get_or_add_trPr()
        el = OxmlElement("w:tblHeader")
        el.set(qn("w:val"), "true")
        tr_pr.append(el)
        cant = OxmlElement("w:cantSplit")
        tr_pr.append(cant)

    # --- Title block ---
    overline = doc.add_paragraph()
    ov = overline.add_run("MYEMCEE • PROTOCOL & STAGE AUDIT REPORT")
    ov.font.size = Pt(8.5)
    ov.font.bold = True
    ov.font.color.rgb = RGBColor.from_string(GOLD.lstrip("#"))

    title = doc.add_paragraph()
    tr = title.add_run(f"Postmortem Report — {event['title']}")
    tr.bold = True
    tr.font.size = Pt(18)
    tr.font.color.rgb = RGBColor.from_string(NAVY.lstrip("#"))

    meta = doc.add_paragraph()
    mr = meta.add_run(
        f"Event Type: {event['event_type']}  |  Language: {event['language']}  |  "
        f"Conducted: {_fmt_date(event.get('start_datetime'))}  |  "
        f"Generated: {_fmt_ts(datetime.now(timezone.utc).isoformat())}"
    )
    mr.font.size = Pt(9)
    mr.font.color.rgb = RGBColor.from_string(SLATE.lstrip("#"))

    # Gold divider
    divider = doc.add_paragraph()
    dr = divider.add_run("─" * 88)
    dr.font.color.rgb = RGBColor.from_string(GOLD.lstrip("#"))
    dr.font.size = Pt(6)

    # --- KPI grid: 1 row x 5 cells ---
    kpi_labels = ["TOTAL EDITS", "PRE-EVENT (IDLE)", "LIVE STAGE EDITS", "SCRIPT MODIFIED", "MOST EDITED SECTION"]
    kpi_values = [str(metrics["total_edits"]), str(metrics["idle_edits"]), str(metrics["live_edits"]),
                  f"{metrics['percentage_modified']}%", metrics["most_edited_section"] or "N/A"]
    kpi_table = doc.add_table(rows=2, cols=5)
    kpi_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    kpi_table.style = "Table Grid"
    for i, label in enumerate(kpi_labels):
        cell = kpi_table.rows[0].cells[i]
        set_cell_bg(cell, ALABASTER.lstrip("#"))
        run = cell.paragraphs[0].add_run(label)
        run.bold = True
        run.font.size = Pt(7.5)
        val = kpi_table.rows[1].cells[i]
        set_cell_bg(val, ALABASTER.lstrip("#"))
        vrun = val.paragraphs[0].add_run(kpi_values[i])
        vrun.bold = True
        vrun.font.size = Pt(16 if i < 4 else 11)

    # --- Chapter audit tables ---
    def chapter_table(doc, heading: str, logs: list[dict]) -> None:
        h = doc.add_heading(heading, level=1)
        for run in h.runs:
            run.font.size = Pt(14)
            run.font.color.rgb = RGBColor.from_string(NAVY.lstrip("#"))
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        widths = [Pt(100), Pt(120), Pt(55), Pt(225)]
        headers = ["Timestamp", "Script Section", "Input", "Modification Summary"]
        hdr = table.rows[0]
        repeat_header(hdr)
        for i, text in enumerate(headers):
            cell = hdr.cells[i]
            set_cell_bg(cell, NAVY.lstrip("#"))
            run = cell.paragraphs[0].add_run(text)
            run.bold = True
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        if not logs:
            row = table.add_row()
            repeat_header(row)  # cantSplit keeps empty row intact too
            merged = row.cells[0].merge(row.cells[1]).merge(row.cells[2]).merge(row.cells[3])
            run = merged.paragraphs[0].add_run("No script modifications recorded during this stage.")
            run.italic = True
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor.from_string(SLATE.lstrip("#"))
        for idx, r in enumerate(_audit_rows(logs)):
            row = table.add_row()
            repeat_header(row)
            for i, text in enumerate(r):
                cell = row.cells[i]
                if idx % 2 == 0:
                    set_cell_bg(cell, ALABASTER.lstrip("#"))
                run = cell.paragraphs[0].add_run(text)
                run.font.size = Pt(9.5 if i == 3 else 8.5)
                if i == 1:
                    run.bold = True
                if i == 2:
                    run.bold = True
                    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER

    chapter_table(doc, "Chapter 1 — Pre-Event (Idle) Script Adjustments", prep_logs)
    chapter_table(doc, "Chapter 2 — Live Stage Incidents & Adjustments", live_logs)

    # --- Chapter 3: gold callout ---
    h = doc.add_heading("Chapter 3 — AI Operational Review", level=1)
    for run in h.runs:
        run.font.size = Pt(14)
        run.font.color.rgb = RGBColor.from_string(NAVY.lstrip("#"))
    callout = doc.add_table(rows=1, cols=1)
    callout.style = "Table Grid"
    cell = callout.rows[0].cells[0]
    set_cell_bg(cell, "FAF6EE")  # gold-surface
    cell.paragraphs[0].text = ""
    for para in _split_review_paragraphs(ai_summary):
        p = cell.add_paragraph()
        run = p.add_run(para)
        run.font.size = Pt(10)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _split_review_paragraphs(ai_summary: str) -> list[str]:
    """Split the AI review into titled paragraphs; fall back to single block."""
    text = (ai_summary or "").strip()
    if not text:
        return ["AI summary unavailable."]
    # The prompt asks for "Title: paragraph" blocks; split on sentence-ending periods
    # followed by a capitalized title + colon, or on newlines.
    parts = [p.strip() for p in text.split("\n") if p.strip()]
    if len(parts) >= 2:
        return parts
    import re
    matches = re.split(r"(?<=\.)\s+(?=[A-Z][A-Za-z &]+:)", text)
    return [p.strip() for p in matches if p.strip()] or [text]


def build_postmortem_pdf(event: dict, metrics: dict, prep_logs: list[dict],
                         live_logs: list[dict], ai_summary: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Postmortem — {event['title']}",
                            topMargin=50, bottomMargin=40, leftMargin=45, rightMargin=45)
    styles = getSampleStyleSheet()
    story = []

    def para(text: str, size: float = 9.5, color: str = "141413", bold: bool = False,
             leading: float | None = None, space_after: float = 2) -> Paragraph:
        style = ParagraphStyle(
            f"p{size}{color}{bold}", parent=styles["Normal"], fontSize=size,
            leading=leading or size * 1.45, textColor=colors.HexColor(f"#{color}"),
            spaceAfter=space_after, fontName="Helvetica-Bold" if bold else "Helvetica",
        )
        return Paragraph(text, style)

    # --- Title block ---
    story.append(para("MYEMCEE • PROTOCOL &amp; STAGE AUDIT REPORT", 8.5, GOLD.lstrip("#"), bold=True, space_after=3))
    story.append(para(html.escape(f"Postmortem Report — {event['title']}"), 18, NAVY.lstrip("#"), bold=True, leading=24, space_after=3))
    meta = (f"Event Type: {html.escape(event['event_type'])}  |  Language: {event['language']}  |  "
            f"Conducted: {_fmt_date(event.get('start_datetime'))}  |  "
            f"Generated: {_fmt_ts(datetime.now(timezone.utc).isoformat())}")
    story.append(para(meta, 9, SLATE.lstrip("#"), space_after=4))

    # Gold divider
    divider_table = Table([[""]], colWidths=[505], rowHeights=[2])
    divider_table.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, -1), 1.5, colors.HexColor(GOLD)),
    ]))
    story.append(divider_table)
    story.append(para("", 6, space_after=6))

    # --- KPI grid: 1 row x 5 cells ---
    kpi_labels = ["TOTAL EDITS", "PRE-EVENT (IDLE)", "LIVE STAGE EDITS", "SCRIPT MODIFIED", "MOST EDITED SECTION"]
    kpi_values = [str(metrics["total_edits"]), str(metrics["idle_edits"]), str(metrics["live_edits"]),
                  f"{metrics['percentage_modified']}%", html.escape(metrics["most_edited_section"] or "N/A")]
    kpi_row = [
        Paragraph(f"<font size=7.5><b>{lbl}</b></font><br/><font size='{(16 if i < 4 else 11)}'><b>{val}</b></font>",
                  styles["Normal"])
        for i, (lbl, val) in enumerate(zip(kpi_labels, kpi_values))
    ]
    kpi_table = Table([kpi_row], colWidths=[101] * 5)
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(ALABASTER)),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor(HAIRLINE)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(kpi_table)
    story.append(para("", 8, space_after=8))

    # --- Chapter audit tables ---
    def chapter(heading: str, logs: list[dict]) -> None:
        story.append(para(html.escape(heading), 14, NAVY.lstrip("#"), bold=True, space_after=5))
        header = [
            Paragraph("<font color='#FFFFFF'><b>Timestamp</b></font>", styles["Normal"]),
            Paragraph("<font color='#FFFFFF'><b>Script Section</b></font>", styles["Normal"]),
            Paragraph("<font color='#FFFFFF'><b>Input</b></font>", styles["Normal"]),
            Paragraph("<font color='#FFFFFF'><b>Modification Summary</b></font>", styles["Normal"]),
        ]
        data = [header]
        if not logs:
            data.append([Paragraph(
                "<i>No script modifications recorded during this stage.</i>",
                ParagraphStyle("empty", parent=styles["Normal"], textColor=colors.HexColor(SLATE)),
            ), "", "", ""])
        for idx, r in enumerate(_audit_rows(logs)):
            zebra = colors.HexColor(ALABASTER) if idx % 2 == 0 else colors.white
            row_style_bg = zebra
            data.append([
                Paragraph(html.escape(r[0]), ParagraphStyle("ts", parent=styles["Normal"], fontSize=8.5, leading=11)),
                Paragraph(f"<b>{html.escape(r[1])}</b>", ParagraphStyle("sec", parent=styles["Normal"], fontSize=9, leading=12, textColor=colors.HexColor(NAVY))),
                Paragraph(f"<b>{html.escape(r[2])}</b>", ParagraphStyle("mod", parent=styles["Normal"], fontSize=8.5, leading=11, alignment=1)),
                Paragraph(html.escape(r[3]), ParagraphStyle("sum", parent=styles["Normal"], fontSize=9.5, leading=13)),
            ])
        table = Table(data, colWidths=[101, 121, 55, 228], repeatRows=1)
        style_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor(HAIRLINE)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        # zebra striping for data rows
        for i in range(len(logs)):
            if i % 2 == 0:
                style_cmds.append(("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor(ALABASTER)))
        table.setStyle(TableStyle(style_cmds))
        story.append(table)
        story.append(para("", 8, space_after=8))

    chapter("Chapter 1 — Pre-Event (Idle) Script Adjustments", prep_logs)
    chapter("Chapter 2 — Live Stage Incidents & Adjustments", live_logs)

    # --- Chapter 3: gold callout ---
    story.append(para("Chapter 3 — AI Operational Review", 14, NAVY.lstrip("#"), bold=True, space_after=5))
    callout_rows = [[Paragraph(html.escape(p), ParagraphStyle(
        "review", parent=styles["Normal"], fontSize=10, leading=15, spaceAfter=6))]
        for p in _split_review_paragraphs(ai_summary)]
    callout = Table(callout_rows, colWidths=[505])
    callout.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAF6EE")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor(GOLD)),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(callout)

    doc.build(story)
    return buf.getvalue()
