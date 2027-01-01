"""Deterministic multi-format report renderers: PDF (ReportLab), XLSX (OpenPyXL), CSV, JSON, HTML.

Every renderer prominently displays:
- Project information, report date, model revision
- Data sources, units, calculation methods (where applicable)
- Validation status, missing information, review status
- Mandatory decision-support disclaimer
- Prominent SYNTHETIC / DEMONSTRATION DATA watermark when is_synthetic_demo is True
- Prominent UNAPPROVED SAFETY-CRITICAL banner when unapproved/unverified runs are present
"""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.reporting.schemas import DEMO_WATERMARK_TEXT, UNAPPROVED_BANNER_TEXT, ReportFormat


def _esc(val: Any) -> str:
    """Escape dynamic text safely for ReportLab Paragraph XML markup."""
    if val is None:
        return "—"
    return xml_escape(str(val)).replace("\n", "<br/>")


def _safe_sheet_name(title: str, used: set[str]) -> str:
    cleaned = "".join("_" if ch in '\\/?*[]:' else ch for ch in title).strip() or "Sheet"
    base = cleaned[:28]
    candidate = base
    idx = 2
    while candidate.lower() in used:
        suffix = f"_{idx}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        idx += 1
    used.add(candidate.lower())
    return candidate


# ---------------------------------------------------------------------------
# PDF Renderer (ReportLab) with running headers, footers & per-page watermarks
# ---------------------------------------------------------------------------


def _make_numbered_canvas_cls(doc: dict[str, Any]):
    proj_label = f"{doc['project']['project_code']} | Rev {doc['revision']['rev_number']}"
    title_label = doc["title"]
    generated_at = doc["generated_at"]
    is_demo = bool(doc["is_synthetic_demo"])
    unapproved_sc = bool(doc["contains_unapproved_safety_critical"])

    class ReportCanvas(Canvas):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict[str, Any]] = []

        def showPage(self) -> None:  # noqa: N802
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_chrome(total_pages)
                super().showPage()
            super().save()

        def _draw_chrome(self, total_pages: int) -> None:
            width, height = self._pagesize
            self.saveState()

            # Diagonal translucent watermark on EVERY page for demonstration data
            if is_demo:
                self.saveState()
                self.translate(width / 2, height / 2)
                self.rotate(30)
                self.setFont("Helvetica-Bold", 24)
                self.setFillColorRGB(0.85, 0.35, 0.08, alpha=0.14)
                self.drawCentredString(0, 12, "DEMONSTRATION DATA")
                self.setFont("Helvetica-Bold", 12)
                self.drawCentredString(0, -10, "NOT REAL PROJECT DATA — FOR WORKFLOW VERIFICATION ONLY")
                self.restoreState()

            # Running header bar
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(12 * mm, height - 10 * mm, width - 12 * mm, height - 10 * mm)
            self.setFont("Helvetica-Bold", 7.2)
            self.setFillColor(colors.HexColor("#0F172A"))
            self.drawString(12 * mm, height - 8 * mm, f"CivilAI  |  {title_label}")
            self.setFont("Helvetica", 7.2)
            self.setFillColor(colors.HexColor("#475569"))
            self.drawRightString(width - 12 * mm, height - 8 * mm, proj_label)

            if unapproved_sc:
                self.setFont("Helvetica-Bold", 6.5)
                self.setFillColor(colors.HexColor("#991B1B"))
                self.drawCentredString(width / 2, height - 8 * mm, "UNAPPROVED — REVIEW REQUIRED")

            # Running footer bar
            self.line(12 * mm, 10 * mm, width - 12 * mm, 10 * mm)
            self.setFont("Helvetica", 6.8)
            self.setFillColor(colors.HexColor("#64748B"))
            footer_left = (
                "CivilAI Decision-Support Output — Not a substitute for licensed engineer sign-off"
                f"  |  Generated: {generated_at}"
            )
            self.drawString(12 * mm, 6.2 * mm, footer_left)
            self.drawRightString(width - 12 * mm, 6.2 * mm, f"Page {self._pageNumber} of {total_pages}")

            self.restoreState()

    return ReportCanvas


def _compute_col_widths(columns: list[str], rows: list[list[Any]], total_width: float) -> list[float]:
    n = max(len(columns), 1)
    weights: list[float] = []
    for idx in range(n):
        hdr_len = len(str(columns[idx])) if idx < len(columns) else 8
        sample_max = max(
            (len(str(r[idx])) for r in rows[:40] if idx < len(r) and r[idx] is not None),
            default=0,
        )
        # Clamp per-column weight so one huge message doesn't crush all other columns
        w = max(8.0, min(38.0, max(hdr_len * 0.9, min(sample_max, 42) * 0.72)))
        weights.append(w)
    s = sum(weights) or 1.0
    return [(w / s) * total_width for w in weights]


def render_report_pdf(doc: dict[str, Any]) -> bytes:
    """Render structured report document as a multi-page ReportLab PDF."""
    is_landscape = bool(doc.get("landscape_pdf", False))
    pagesize = landscape(A4) if is_landscape else A4
    margin = 12 * mm
    usable_width = pagesize[0] - 2 * margin

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"CivilAI — {doc['title']} ({doc['project']['project_code']})",
        author="CivilAI Reporting Module",
        subject=doc["subtitle"],
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CivTitle",
        parent=styles["Heading1"],
        fontSize=15.5,
        leading=19,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=2,
    )
    sub_style = ParagraphStyle(
        "CivSub",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#334155"),
        spaceAfter=4,
    )
    h2_style = ParagraphStyle(
        "CivH2",
        parent=styles["Heading2"],
        fontSize=10.5,
        leading=13.5,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=8,
        spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "CivBody",
        parent=styles["Normal"],
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#1E293B"),
    )
    cell_style = ParagraphStyle(
        "CivCell",
        parent=styles["Normal"],
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#0F172A"),
    )
    hdr_cell_style = ParagraphStyle(
        "CivHdrCell",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=9,
        textColor=colors.white,
    )
    warn_style = ParagraphStyle(
        "CivWarn",
        parent=styles["Normal"],
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#92400E"),
    )
    danger_style = ParagraphStyle(
        "CivDanger",
        parent=styles["Normal"],
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#991B1B"),
    )

    def _banner(text: str, bg: str, border: str, style: ParagraphStyle) -> Table:
        tbl = Table([[Paragraph(_esc(text), style)]], colWidths=[usable_width])
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                    ("BOX", (0, 0), (-1, -1), 0.9, colors.HexColor(border)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        return tbl

    def _kv_table(pairs: list[list[str]]) -> Table:
        data = [
            [Paragraph(f"<b>{_esc(k)}</b>", cell_style), Paragraph(_esc(v), cell_style)]
            for k, v in pairs
        ]
        tbl = Table(data, colWidths=[usable_width * 0.30, usable_width * 0.70])
        tbl.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        return tbl

    def _data_table(columns: list[str], rows: list[list[Any]], max_rows: int = 250) -> list[Any]:
        out: list[Any] = []
        shown = rows[:max_rows]
        tbl_rows = [[Paragraph(f"<b>{_esc(c)}</b>", hdr_cell_style) for c in columns]]
        for r in shown:
            tbl_rows.append([Paragraph(_esc(v), cell_style) for v in r])
        col_widths = _compute_col_widths(columns, shown, usable_width)
        tbl = Table(tbl_rows, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ]
            )
        )
        out.append(tbl)
        if len(rows) > max_rows:
            out.append(Spacer(1, 1.5 * mm))
            out.append(
                Paragraph(
                    f"<i>Showing first {max_rows} of {len(rows)} rows in PDF. Use XLSX, CSV, or JSON export for the complete dataset.</i>",
                    body_style,
                )
            )
        return out

    story: list[Any] = []
    story.append(Paragraph(_esc(doc["title"]), title_style))
    story.append(Paragraph(_esc(doc["subtitle"]), sub_style))

    # Mandatory disclaimers & integrity banners
    story.append(_banner(f"DECISION-SUPPORT NOTICE: {doc['disclaimer']}", "#F1F5F9", "#64748B", body_style))
    story.append(Spacer(1, 2 * mm))

    if doc["is_synthetic_demo"]:
        reasons = "; ".join(doc.get("demo_reasons") or [])
        banner_txt = f"{DEMO_WATERMARK_TEXT}. {reasons}".strip()
        story.append(_banner(banner_txt, "#FEF3C7", "#D97706", warn_style))
        story.append(Spacer(1, 2 * mm))

    if doc["contains_unapproved_safety_critical"]:
        story.append(_banner(UNAPPROVED_BANNER_TEXT, "#FEE2E2", "#DC2626", danger_style))
        story.append(Spacer(1, 2 * mm))

    # Mandatory Cover Metadata Block: Project Info, Report Date, Model Revision, Validation & Review Status
    proj = doc["project"]
    rev = doc["revision"]
    gen_by = doc.get("generated_by")
    rs = doc["review_status_summary"]
    vs = doc["validation_status_summary"]

    story.append(Paragraph("Project Information, Report Date &amp; Model Revision", h2_style))
    story.append(
        _kv_table(
            [
                ["Report ID / Type", f"{doc['report_id']}  ({doc['report_type']})"],
                ["Report Date (UTC)", doc["generated_at"]],
                ["Generated By", f"{gen_by['full_name']} ({gen_by['role']})" if gen_by else "System"],
                ["Project Code & Name", f"{proj['project_code']} — {proj['name']}"],
                ["Project ID / Building Type", f"{proj['project_id']}  |  {proj['building_type']}"],
                ["Description", proj["description"]],
                ["Design Code Reference", proj["design_code_ref"]],
                ["Site CRS / Default Currency", f"{proj['site_crs_epsg']}  |  {proj['default_currency']}"],
                ["Model Revision", f"Rev {rev['rev_number']} — {rev['label']} (ID: {rev['revision_id']})"],
                ["Revision Status / Locked", f"{rev['status']}  |  Locked: {'Yes' if rev['is_locked'] else 'No'}"],
                ["Synthetic / Demo Data", "YES — DEMONSTRATION DATA ONLY" if doc["is_synthetic_demo"] else "NO — User / Project Data"],
                ["Validation Status", vs.get("overall_status", "UNKNOWN")],
                ["Review Status", f"{rs.get('overall_review_status', 'UNKNOWN')} — {rs.get('banner_text', '')}"],
                *([["Generator Notes", doc["notes"]]] if doc.get("notes") else []),
            ]
        )
    )

    # Report-specific Sections
    for sec in doc.get("sections", []):
        story.append(Paragraph(_esc(sec["heading"]), h2_style))
        kind = sec.get("kind")
        if kind == "kv":
            story.append(_kv_table(sec.get("rows", [])))
        elif kind == "table":
            if sec.get("rows"):
                story.extend(_data_table(sec.get("columns", []), sec.get("rows", [])))
            else:
                story.append(Paragraph("No records available for this section.", body_style))
        elif kind == "bullets":
            items = sec.get("items", [])
            if items:
                for it in items:
                    story.append(Paragraph(f"&bull;&nbsp;{_esc(it)}", body_style))
            else:
                story.append(Paragraph("None.", body_style))
        else:
            story.append(Paragraph(_esc(sec.get("text", "")), body_style))

    # Mandatory Data Sources
    story.append(Paragraph("Data Sources &amp; Provenance", h2_style))
    if doc["data_sources"]:
        story.extend(
            _data_table(
                ["Module", "Source Type", "Reference", "Origin / Authority", "Notes"],
                [
                    [s["module"], s["source_type"], s["reference"], s["origin"], s["note"]]
                    for s in doc["data_sources"]
                ],
            )
        )
    else:
        story.append(Paragraph("No persisted data sources were available for this report scope.", body_style))

    # Mandatory Units
    story.append(Paragraph("Units &amp; Coordinate Reference Summary", h2_style))
    if doc["units"]:
        story.extend(
            _data_table(
                ["Domain", "Quantity", "Unit / CRS", "Notes"],
                [[u["domain"], u["quantity"], u["unit"], u["note"]] for u in doc["units"]],
            )
        )
    else:
        story.append(Paragraph("No physical quantities or units recorded in this report scope.", body_style))

    # Mandatory Missing Information
    story.append(Paragraph("Missing Information &amp; Incomplete Items", h2_style))
    if doc["missing_information"]:
        for mi in doc["missing_information"]:
            story.append(Paragraph(f"&bull;&nbsp;{_esc(mi)}", body_style))
    else:
        story.append(Paragraph("No missing required information detected for this report scope.", body_style))

    # Warnings
    if doc["warnings"]:
        story.append(Paragraph("Warnings &amp; Notices", h2_style))
        for w in doc["warnings"]:
            story.append(Paragraph(f"&bull;&nbsp;{_esc(w)}", warn_style))

    # Review & Validation Integrity Summary
    story.append(Paragraph("Validation &amp; Review Status Summary", h2_style))
    story.append(
        _kv_table(
            [
                ["Overall Validation Status", vs.get("overall_status", "UNKNOWN")],
                ["Overall Review Status", rs.get("overall_review_status", "UNKNOWN")],
                ["Authorized Approvals Verified", str(rs.get("authorized_approved_count", 0))],
                ["Total Calculation Runs Included", str(rs.get("total_calc_runs", 0))],
                ["Safety-Critical Runs Included", str(rs.get("safety_critical_runs", 0))],
                ["Unapproved Safety-Critical Runs", str(rs.get("unapproved_safety_critical_count", 0))],
                ["Unverified Approval Claims", str(rs.get("unverified_approval_claim_count", 0))],
                ["Policy Statement", rs.get("banner_text", "")],
            ]
        )
    )

    pdf.build(story, canvasmaker=_make_numbered_canvas_cls(doc))
    return buf.getvalue()


# ---------------------------------------------------------------------------
# XLSX Renderer (OpenPyXL)
# ---------------------------------------------------------------------------


def render_report_xlsx(doc: dict[str, Any]) -> bytes:
    """Render structured report document as a multi-sheet OpenPyXL XLSX workbook."""
    wb = Workbook()
    used_names: set[str] = set()

    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)
    warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    warn_font = Font(color="92400E", bold=True)
    danger_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    danger_font = Font(color="991B1B", bold=True)
    bold_font = Font(bold=True)

    ws_cover = wb.active
    assert ws_cover is not None
    ws_cover.title = _safe_sheet_name("Cover & Metadata", used_names)
    ws_cover.append([f"CivilAI — {doc['title']}"])
    ws_cover["A1"].font = Font(size=14, bold=True)
    ws_cover.append(["DISCLAIMER", doc["disclaimer"]])
    ws_cover.cell(2, 1).fill = warn_fill
    ws_cover.cell(2, 2).fill = warn_fill
    ws_cover.cell(2, 1).font = warn_font
    ws_cover.cell(2, 2).alignment = Alignment(wrap_text=True)

    if doc["is_synthetic_demo"]:
        ws_cover.append(["DEMO WATERMARK", f"{DEMO_WATERMARK_TEXT}. {'; '.join(doc['demo_reasons'])}"])
        r = ws_cover.max_row
        ws_cover.cell(r, 1).fill = warn_fill
        ws_cover.cell(r, 2).fill = warn_fill
        ws_cover.cell(r, 1).font = warn_font
        ws_cover.cell(r, 2).font = warn_font
    if doc["contains_unapproved_safety_critical"]:
        ws_cover.append(["APPROVAL WARNING", UNAPPROVED_BANNER_TEXT])
        r = ws_cover.max_row
        ws_cover.cell(r, 1).fill = danger_fill
        ws_cover.cell(r, 2).fill = danger_fill
        ws_cover.cell(r, 1).font = danger_font
        ws_cover.cell(r, 2).font = danger_font

    ws_cover.append([])
    proj = doc["project"]
    rev = doc["revision"]
    gen_by = doc.get("generated_by")
    meta_rows = [
        ("Report ID", doc["report_id"]),
        ("Report Type", doc["report_type"]),
        ("Report Date (UTC)", doc["generated_at"]),
        ("Generated By", f"{gen_by['full_name']} ({gen_by['role']})" if gen_by else "System"),
        ("Project Code", proj["project_code"]),
        ("Project Name", proj["name"]),
        ("Project ID", proj["project_id"]),
        ("Building Type", proj["building_type"]),
        ("Design Code Reference", proj["design_code_ref"]),
        ("Site CRS (EPSG)", proj["site_crs_epsg"]),
        ("Default Currency", proj["default_currency"]),
        ("Model Revision", f"Rev {rev['rev_number']} — {rev['label']} ({rev['revision_id']})"),
        ("Revision Status", rev["status"]),
        ("Synthetic / Demo Data", "YES" if doc["is_synthetic_demo"] else "NO"),
        ("Validation Status", doc["validation_status_summary"].get("overall_status")),
        ("Review Status", doc["review_status_summary"].get("overall_review_status")),
        ("Review Banner", doc["review_status_summary"].get("banner_text")),
        ("Unapproved Safety-Critical", "YES" if doc["contains_unapproved_safety_critical"] else "NO"),
    ]
    for label, val in meta_rows:
        ws_cover.append([label, val])
        ws_cover.cell(ws_cover.max_row, 1).font = bold_font
        ws_cover.cell(ws_cover.max_row, 2).alignment = Alignment(wrap_text=True)
    ws_cover.column_dimensions["A"].width = 32
    ws_cover.column_dimensions["B"].width = 88

    # Governance sheet: Data Sources, Units, Missing Information, Warnings
    ws_gov = wb.create_sheet(_safe_sheet_name("Sources Units & Gaps", used_names))
    ws_gov.append(["DATA SOURCES"])
    ws_gov.cell(ws_gov.max_row, 1).font = Font(size=11, bold=True)
    ws_gov.append(["Module", "Source Type", "Reference", "Origin / Authority", "Notes"])
    for ci in range(1, 6):
        c = ws_gov.cell(ws_gov.max_row, ci)
        c.fill = hdr_fill
        c.font = hdr_font
    for s in doc["data_sources"]:
        ws_gov.append([s["module"], s["source_type"], s["reference"], s["origin"], s["note"]])

    ws_gov.append([])
    ws_gov.append(["UNITS & CRS"])
    ws_gov.cell(ws_gov.max_row, 1).font = Font(size=11, bold=True)
    ws_gov.append(["Domain", "Quantity", "Unit / CRS", "Notes"])
    for ci in range(1, 5):
        c = ws_gov.cell(ws_gov.max_row, ci)
        c.fill = hdr_fill
        c.font = hdr_font
    for u in doc["units"]:
        ws_gov.append([u["domain"], u["quantity"], u["unit"], u["note"]])

    ws_gov.append([])
    ws_gov.append(["MISSING INFORMATION"])
    ws_gov.cell(ws_gov.max_row, 1).font = Font(size=11, bold=True)
    if doc["missing_information"]:
        for mi in doc["missing_information"]:
            ws_gov.append([mi])
    else:
        ws_gov.append(["None detected."])

    ws_gov.append([])
    ws_gov.append(["WARNINGS & NOTICES"])
    ws_gov.cell(ws_gov.max_row, 1).font = Font(size=11, bold=True)
    if doc["warnings"]:
        for w in doc["warnings"]:
            ws_gov.append([w])
    else:
        ws_gov.append(["None."])

    for col_idx in range(1, 6):
        ws_gov.column_dimensions[get_column_letter(col_idx)].width = 28

    # Report sections -> dedicated sheets for tables, or summary rows
    for sec in doc.get("sections", []):
        ws = wb.create_sheet(_safe_sheet_name(sec["heading"], used_names))
        kind = sec.get("kind")
        if kind == "kv":
            ws.append(["Field", "Value"])
            for ci in (1, 2):
                ws.cell(1, ci).fill = hdr_fill
                ws.cell(1, ci).font = hdr_font
            for k, v in sec.get("rows", []):
                ws.append([k, v])
            ws.column_dimensions["A"].width = 36
            ws.column_dimensions["B"].width = 72
        elif kind == "table":
            cols = sec.get("columns", [])
            if cols:
                ws.append(cols)
                for ci in range(1, len(cols) + 1):
                    ws.cell(1, ci).fill = hdr_fill
                    ws.cell(1, ci).font = hdr_font
                    ws.column_dimensions[get_column_letter(ci)].width = min(40, max(14, len(str(cols[ci - 1])) + 4))
            for row in sec.get("rows", []):
                ws.append([str(x) if x is not None else "" for x in row])
        elif kind == "bullets":
            ws.append([sec["heading"]])
            ws.cell(1, 1).fill = hdr_fill
            ws.cell(1, 1).font = hdr_font
            for it in sec.get("items", []):
                ws.append([str(it)])
            ws.column_dimensions["A"].width = 96
        else:
            ws.append([sec.get("text", "")])
            ws.column_dimensions["A"].width = 96

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------
# CSV, JSON & HTML Renderers
# ---------------------------------------------------------------------------


def render_report_csv(doc: dict[str, Any]) -> bytes:
    """Render report document as UTF-8-SIG CSV for clean spreadsheet import."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["CivilAI Report", doc["title"]])
    writer.writerow(["Report Type", doc["report_type"]])
    writer.writerow(["Report ID", doc["report_id"]])
    writer.writerow(["Report Date (UTC)", doc["generated_at"]])
    writer.writerow(["Project", f"{doc['project']['project_code']} — {doc['project']['name']}"])
    writer.writerow(["Model Revision", f"Rev {doc['revision']['rev_number']} ({doc['revision']['revision_id']})"])
    writer.writerow(["Synthetic Demo Data", "YES" if doc["is_synthetic_demo"] else "NO"])
    if doc["demo_watermark"]:
        writer.writerow(["DEMO WATERMARK", doc["demo_watermark"]])
    if doc["contains_unapproved_safety_critical"]:
        writer.writerow(["APPROVAL WARNING", UNAPPROVED_BANNER_TEXT])
    writer.writerow(["Validation Status", doc["validation_status_summary"].get("overall_status")])
    writer.writerow(["Review Status", doc["review_status_summary"].get("overall_review_status")])
    writer.writerow(["Disclaimer", doc["disclaimer"]])
    writer.writerow([])

    for sec in doc.get("sections", []):
        writer.writerow([f"=== {sec['heading']} ==="])
        kind = sec.get("kind")
        if kind == "kv":
            for k, v in sec.get("rows", []):
                writer.writerow([k, v])
        elif kind == "table":
            writer.writerow(sec.get("columns", []))
            for r in sec.get("rows", []):
                writer.writerow(["" if x is None else str(x) for x in r])
        elif kind == "bullets":
            for it in sec.get("items", []):
                writer.writerow([str(it)])
        else:
            writer.writerow([sec.get("text", "")])
        writer.writerow([])

    writer.writerow(["=== Data Sources ==="])
    writer.writerow(["Module", "Source Type", "Reference", "Origin", "Notes"])
    for s in doc["data_sources"]:
        writer.writerow([s["module"], s["source_type"], s["reference"], s["origin"], s["note"]])
    writer.writerow([])

    writer.writerow(["=== Units & CRS ==="])
    writer.writerow(["Domain", "Quantity", "Unit", "Notes"])
    for u in doc["units"]:
        writer.writerow([u["domain"], u["quantity"], u["unit"], u["note"]])
    writer.writerow([])

    writer.writerow(["=== Missing Information ==="])
    for mi in doc["missing_information"]:
        writer.writerow([mi])

    return buf.getvalue().encode("utf-8-sig")


def render_report_json(doc: dict[str, Any]) -> bytes:
    """Render report document as deterministic UTF-8 JSON."""
    return json.dumps(doc, indent=2, sort_keys=False, default=str).encode("utf-8")


def render_report_html(doc: dict[str, Any]) -> bytes:
    """Render report document as a self-contained printable HTML document."""
    e = html.escape
    proj = doc["project"]
    rev = doc["revision"]
    vs = doc["validation_status_summary"]
    rs = doc["review_status_summary"]

    banners = [f'<div class="banner info"><strong>Decision-Support Notice:</strong> {e(doc["disclaimer"])}</div>']
    if doc["is_synthetic_demo"]:
        banners.append(
            f'<div class="banner warn"><strong>{e(DEMO_WATERMARK_TEXT)}</strong><br/>{e("; ".join(doc["demo_reasons"]))}</div>'
        )
    if doc["contains_unapproved_safety_critical"]:
        banners.append(f'<div class="banner danger"><strong>{e(UNAPPROVED_BANNER_TEXT)}</strong></div>')

    sections_html: list[str] = []
    for sec in doc.get("sections", []):
        kind = sec.get("kind")
        body = ""
        if kind == "kv":
            rows = "".join(
                f"<tr><th>{e(str(k))}</th><td>{e(str(v))}</td></tr>" for k, v in sec.get("rows", [])
            )
            body = f'<table class="kv">{rows}</table>'
        elif kind == "table":
            cols = "".join(f"<th>{e(str(c))}</th>" for c in sec.get("columns", []))
            rows = "".join(
                "<tr>" + "".join(f"<td>{e('' if x is None else str(x))}</td>" for x in r) + "</tr>"
                for r in sec.get("rows", [])
            )
            body = f'<table><thead><tr>{cols}</tr></thead><tbody>{rows}</tbody></table>' if sec.get("rows") else "<p>No records.</p>"
        elif kind == "bullets":
            items = "".join(f"<li>{e(str(x))}</li>" for x in sec.get("items", []))
            body = f"<ul>{items}</ul>"
        else:
            body = f"<p>{e(str(sec.get('text', '')))}</p>"
        sections_html.append(f"<section><h2>{e(sec['heading'])}</h2>{body}</section>")

    sources_rows = "".join(
        f"<tr><td>{e(s['module'])}</td><td>{e(s['source_type'])}</td><td>{e(s['reference'])}</td><td>{e(s['origin'])}</td><td>{e(s['note'])}</td></tr>"
        for s in doc["data_sources"]
    )
    units_rows = "".join(
        f"<tr><td>{e(u['domain'])}</td><td>{e(u['quantity'])}</td><td>{e(u['unit'])}</td><td>{e(u['note'])}</td></tr>"
        for u in doc["units"]
    )
    missing_items = "".join(f"<li>{e(m)}</li>" for m in doc["missing_information"]) or "<li>None detected.</li>"
    warn_items = "".join(f"<li>{e(w)}</li>" for w in doc["warnings"])

    watermark_css = (
        'body::before { content: "DEMONSTRATION DATA"; position: fixed; top: 45%; left: 10%; '
        "transform: rotate(-30deg); font-size: 4rem; font-weight: 800; color: rgba(217,119,6,0.08); "
        "pointer-events: none; z-index: 0; white-space: nowrap; }"
        if doc["is_synthetic_demo"]
        else ""
    )

    html_text = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>CivilAI — {e(doc["title"])} ({e(proj["project_code"])})</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; margin: 24px auto; max-width: 1120px; padding: 0 20px; line-height: 1.45; }}
  {watermark_css}
  h1 {{ font-size: 1.55rem; margin-bottom: 4px; }}
  h2 {{ font-size: 1.05rem; margin-top: 22px; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
  .subtitle {{ color: #475569; font-size: 0.9rem; margin-top: 0; }}
  .banner {{ border-radius: 6px; padding: 10px 14px; margin: 10px 0; font-size: 0.85rem; border: 1px solid; }}
  .banner.info {{ background: #f1f5f9; border-color: #64748b; }}
  .banner.warn {{ background: #fef3c7; border-color: #d97706; color: #92400e; }}
  .banner.danger {{ background: #fee2e2; border-color: #dc2626; color: #991b1b; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.8rem; margin: 8px 0; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px 8px; text-align: left; vertical-align: top; }}
  thead th {{ background: #0f172a; color: #ffffff; }}
  table.kv th {{ width: 28%; background: #f1f5f9; color: #0f172a; }}
  ul {{ font-size: 0.85rem; padding-left: 20px; }}
  footer {{ margin-top: 28px; padding-top: 10px; border-top: 1px solid #cbd5e1; font-size: 0.78rem; color: #64748b; }}
</style>
</head>
<body>
<h1>{e(doc["title"])}</h1>
<p class="subtitle">{e(doc["subtitle"])}</p>
{"".join(banners)}
<section>
  <h2>Project Information, Report Date &amp; Model Revision</h2>
  <table class="kv">
    <tr><th>Report ID / Type</th><td>{e(doc["report_id"])} ({e(doc["report_type"])})</td></tr>
    <tr><th>Report Date (UTC)</th><td>{e(doc["generated_at"])}</td></tr>
    <tr><th>Project</th><td>{e(proj["project_code"])} — {e(proj["name"])}</td></tr>
    <tr><th>Model Revision</th><td>Rev {e(str(rev["rev_number"]))} — {e(rev["label"])} ({e(rev["revision_id"])})</td></tr>
    <tr><th>Validation Status</th><td>{e(str(vs.get("overall_status")))}</td></tr>
    <tr><th>Review Status</th><td>{e(str(rs.get("overall_review_status")))} — {e(str(rs.get("banner_text")))}</td></tr>
    <tr><th>Synthetic Demo Data</th><td>{"YES — DEMONSTRATION DATA ONLY" if doc["is_synthetic_demo"] else "NO"}</td></tr>
  </table>
</section>
{"".join(sections_html)}
<section><h2>Data Sources</h2><table><thead><tr><th>Module</th><th>Type</th><th>Reference</th><th>Origin</th><th>Notes</th></tr></thead><tbody>{sources_rows or '<tr><td colspan="5">No data sources.</td></tr>'}</tbody></table></section>
<section><h2>Units &amp; CRS</h2><table><thead><tr><th>Domain</th><th>Quantity</th><th>Unit / CRS</th><th>Notes</th></tr></thead><tbody>{units_rows or '<tr><td colspan="4">No units recorded.</td></tr>'}</tbody></table></section>
<section><h2>Missing Information</h2><ul>{missing_items}</ul></section>
{f"<section><h2>Warnings</h2><ul>{warn_items}</ul></section>" if warn_items else ""}
<footer>CivilAI Reporting &amp; Document Export — Generated {e(doc["generated_at"])} — Not a licensed engineering approval.</footer>
</body>
</html>"""
    return html_text.encode("utf-8")


FORMAT_MEDIA_TYPES: dict[ReportFormat, str] = {
    ReportFormat.PDF: "application/pdf",
    ReportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ReportFormat.CSV: "text/csv; charset=utf-8",
    ReportFormat.JSON: "application/json; charset=utf-8",
    ReportFormat.HTML: "text/html; charset=utf-8",
}


def render_report(doc: dict[str, Any], fmt: ReportFormat) -> tuple[bytes, str, str]:
    """Return (bytes, media_type, extension) for the requested ReportFormat."""
    if fmt == ReportFormat.PDF:
        return render_report_pdf(doc), FORMAT_MEDIA_TYPES[fmt], ".pdf"
    if fmt == ReportFormat.XLSX:
        return render_report_xlsx(doc), FORMAT_MEDIA_TYPES[fmt], ".xlsx"
    if fmt == ReportFormat.CSV:
        return render_report_csv(doc), FORMAT_MEDIA_TYPES[fmt], ".csv"
    if fmt == ReportFormat.JSON:
        return render_report_json(doc), FORMAT_MEDIA_TYPES[fmt], ".json"
    if fmt == ReportFormat.HTML:
        return render_report_html(doc), FORMAT_MEDIA_TYPES[fmt], ".html"
    raise ValueError(f"Unsupported report format: {fmt}")
