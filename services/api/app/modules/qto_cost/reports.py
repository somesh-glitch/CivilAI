"""Indicative Bill of Quantities (BOQ) report exporters: JSON, CSV, XLSX, and PDF.

CRITICAL POLICY:
- NEVER describe or title any generated output as a "contractor quotation" or "certified BOQ".
- Always display prominent disclaimer, source of every quantity, rate catalog version & source,
  and explicit UNPRICED / UNIT_MISMATCH items (never silently defaulted to $0).
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.qto_cost.schemas import ESTIMATE_DISCLAIMER

REPORT_TITLE = "Indicative Internal Cost Estimate & Bill of Quantities Summary"


def build_boq_report_payload(
    *,
    project_code: str,
    project_name: str,
    is_synthetic_demo: bool,
    estimate: dict[str, Any],
    lines: list[dict[str, Any]],
    catalog_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble structured, JSON-serializable BOQ report payload from persisted records."""
    category_rollup: dict[str, dict[str, Any]] = {}
    missing_or_mismatch: list[dict[str, Any]] = []
    source_counts: dict[str, int] = defaultdict(int)

    for line in lines:
        cat = str(line.get("category") or "UNCLASSIFIED")
        bucket = category_rollup.setdefault(
            cat,
            {
                "category": cat,
                "priced_count": 0,
                "unpriced_count": 0,
                "unit_mismatch_count": 0,
                "priced_subtotal": Decimal("0.00"),
            },
        )
        status = str(line.get("pricing_status") or "UNPRICED")
        if status == "PRICED":
            bucket["priced_count"] += 1
            lt = line.get("line_total")
            if lt is not None:
                bucket["priced_subtotal"] += Decimal(str(lt))
        elif status == "UNIT_MISMATCH":
            bucket["unit_mismatch_count"] += 1
            missing_or_mismatch.append(line)
        else:
            bucket["unpriced_count"] += 1
            missing_or_mismatch.append(line)

        src = str(line.get("qto_source") or "UNKNOWN")
        source_counts[src] += 1

    rollup_list = [
        {
            "category": b["category"],
            "priced_count": b["priced_count"],
            "unpriced_count": b["unpriced_count"],
            "unit_mismatch_count": b["unit_mismatch_count"],
            "priced_subtotal": str(b["priced_subtotal"].quantize(Decimal("0.01"))),
        }
        for b in sorted(category_rollup.values(), key=lambda x: x["category"])
    ]

    def _serialize_line(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "qto_line_id": str(row["qto_line_id"]) if row.get("qto_line_id") else None,
            "element_id": str(row["element_id"]) if row.get("element_id") else None,
            "ifc_global_id": row.get("ifc_global_id"),
            "ifc_class": row.get("ifc_class"),
            "element_name": row.get("element_name"),
            "storey_name": row.get("storey_name"),
            "category": row.get("category"),
            "quantity_type": row.get("metric_name"),
            "quantity": str(row["quantity"]) if row.get("quantity") is not None else None,
            "qto_unit": row.get("qto_unit"),
            "qto_source": row.get("qto_source"),
            "calculation_method": row.get("calculation_method"),
            "cost_code": row.get("cost_code"),
            "description": row.get("description"),
            "catalog_unit": row.get("catalog_unit"),
            "converted_quantity": (
                str(row["converted_quantity"]) if row.get("converted_quantity") is not None else None
            ),
            "unit_rate": str(row["unit_rate"]) if row.get("unit_rate") is not None else None,
            "rate_source": row.get("rate_source"),
            "effective_date": (
                row["effective_date"].isoformat()
                if hasattr(row.get("effective_date"), "isoformat")
                else row.get("effective_date")
            ),
            "line_total": str(row["line_total"]) if row.get("line_total") is not None else None,
            "pricing_status": row.get("pricing_status"),
            "note": row.get("note"),
        }

    return {
        "title": REPORT_TITLE,
        "report_classification": "INDICATIVE_INTERNAL_ESTIMATE",
        "disclaimer": ESTIMATE_DISCLAIMER,
        "is_synthetic_demo": is_synthetic_demo,
        "demo_watermark": (
            "SYNTHETIC DEMO DATA — FOR WORKFLOW VERIFICATION ONLY" if is_synthetic_demo else None
        ),
        "project": {
            "project_id": str(estimate["project_id"]),
            "project_code": project_code,
            "name": project_name,
            "revision_id": str(estimate["revision_id"]),
            "rev_number": estimate.get("rev_number"),
        },
        "estimate_metadata": {
            "estimate_id": str(estimate["estimate_id"]),
            "qto_snapshot_id": str(estimate["qto_snapshot_id"]),
            "calc_run_id": str(estimate["calc_run_id"]) if estimate.get("calc_run_id") else None,
            "validation_status": str(estimate["validation_status"]),
            "created_at": (
                estimate["created_at"].isoformat()
                if hasattr(estimate.get("created_at"), "isoformat")
                else estimate.get("created_at")
            ),
        },
        "rate_database_version": {
            "catalog_id": str(estimate["catalog_id"]),
            "name": estimate.get("catalog_name"),
            "version_number": estimate.get("catalog_version_number"),
            "currency": estimate["currency"],
            "source_reference": estimate.get("catalog_source_reference"),
            "effective_date": (
                estimate["catalog_effective_date"].isoformat()
                if hasattr(estimate.get("catalog_effective_date"), "isoformat")
                else estimate.get("catalog_effective_date")
            ),
            "item_count": len(catalog_items),
        },
        "totals": {
            "currency": estimate["currency"],
            "total_priced_amount": str(estimate["total_priced_amount"]),
            "priced_line_count": estimate["priced_line_count"],
            "unpriced_line_count": estimate["unpriced_line_count"],
            "unit_mismatch_count": estimate["unit_mismatch_count"],
            "quantity_source_breakdown": dict(sorted(source_counts.items())),
        },
        "category_rollup": rollup_list,
        "missing_and_mismatched_lines": [_serialize_line(r) for r in missing_or_mismatch],
        "lines": [_serialize_line(r) for r in lines],
        "catalog_items_snapshot": [
            {
                "cost_code": ci["cost_code"],
                "description": ci["description"],
                "category": ci.get("category"),
                "metric_name": ci.get("metric_name"),
                "unit": ci["unit"],
                "unit_rate": str(ci["unit_rate"]),
                "rate_source": ci.get("rate_source") or estimate.get("catalog_source_reference"),
                "effective_date": (
                    ci["effective_date"].isoformat()
                    if hasattr(ci.get("effective_date"), "isoformat")
                    else (
                        estimate["catalog_effective_date"].isoformat()
                        if hasattr(estimate.get("catalog_effective_date"), "isoformat")
                        else estimate.get("catalog_effective_date")
                    )
                ),
            }
            for ci in catalog_items
        ],
        "warnings": list(estimate.get("warnings") or []),
    }


def render_boq_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, indent=2, sort_keys=False).encode("utf-8")


def render_boq_csv(payload: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([payload["title"]])
    writer.writerow(["DISCLAIMER", payload["disclaimer"]])
    if payload.get("demo_watermark"):
        writer.writerow(["WATERMARK", payload["demo_watermark"]])
    writer.writerow(
        [
            "Project",
            f"{payload['project']['project_code']} — {payload['project']['name']}",
            "Revision",
            f"Rev {payload['project'].get('rev_number') or ''} ({payload['project']['revision_id']})",
        ]
    )
    rd = payload["rate_database_version"]
    writer.writerow(
        [
            "Rate Database",
            f"{rd.get('name')} v{rd.get('version_number')}",
            "Rate Source",
            rd.get("source_reference"),
            "Effective Date",
            rd.get("effective_date"),
            "Currency",
            rd.get("currency"),
        ]
    )
    writer.writerow(
        [
            "Priced Subtotal (Excludes Missing/Mismatched)",
            f"{payload['totals']['currency']} {payload['totals']['total_priced_amount']}",
            "Priced Lines",
            payload["totals"]["priced_line_count"],
            "Unpriced Lines",
            payload["totals"]["unpriced_line_count"],
            "Unit Mismatch Lines",
            payload["totals"]["unit_mismatch_count"],
        ]
    )
    writer.writerow([])
    headers = [
        "Pricing Status",
        "Category",
        "Storey",
        "Element ID",
        "IFC GlobalId",
        "IFC Class",
        "Element Name",
        "Quantity Type",
        "QTO Quantity",
        "QTO Unit",
        "QTO Source",
        "Calculation Method",
        "Cost Code",
        "Description",
        "Catalog Unit",
        "Converted Quantity",
        "Unit Rate",
        "Currency",
        "Rate Source",
        "Effective Date",
        "Line Total",
        "Note",
    ]
    writer.writerow(headers)
    currency = payload["totals"]["currency"]
    for row in payload["lines"]:
        writer.writerow(
            [
                row["pricing_status"],
                row["category"] or "",
                row["storey_name"] or "",
                row["element_id"] or "",
                row["ifc_global_id"] or "",
                row["ifc_class"] or "",
                row["element_name"] or "",
                row["quantity_type"] or "",
                row["quantity"] or "",
                row["qto_unit"] or "",
                row["qto_source"] or "",
                row["calculation_method"] or "",
                row["cost_code"] or "",
                row["description"] or "",
                row["catalog_unit"] or "",
                row["converted_quantity"] or "",
                row["unit_rate"] if row["unit_rate"] is not None else "",
                currency if row["unit_rate"] is not None else "",
                row["rate_source"] or "",
                row["effective_date"] or "",
                row["line_total"] if row["line_total"] is not None else "",
                row["note"] or "",
            ]
        )
    return buf.getvalue().encode("utf-8")


def render_boq_xlsx(payload: dict[str, Any]) -> bytes:
    wb = Workbook()

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    warn_font = Font(color="92400E", bold=True)
    bold_font = Font(bold=True)

    # Sheet 1: Summary & Disclaimer
    ws_sum = wb.active
    assert ws_sum is not None
    ws_sum.title = "Summary & Disclaimer"
    ws_sum.append([payload["title"]])
    ws_sum["A1"].font = Font(size=14, bold=True)
    ws_sum.append(["DISCLAIMER", payload["disclaimer"]])
    ws_sum["A2"].fill = warn_fill
    ws_sum["B2"].fill = warn_fill
    ws_sum["A2"].font = warn_font
    ws_sum["B2"].font = warn_font
    ws_sum["B2"].alignment = Alignment(wrap_text=True)

    if payload.get("demo_watermark"):
        ws_sum.append(["WATERMARK", payload["demo_watermark"]])
        ws_sum["A3"].fill = warn_fill
        ws_sum["B3"].fill = warn_fill

    ws_sum.append([])
    rd = payload["rate_database_version"]
    meta_rows = [
        ("Project Code", payload["project"]["project_code"]),
        ("Project Name", payload["project"]["name"]),
        ("Revision", f"Rev {payload['project'].get('rev_number') or ''} ({payload['project']['revision_id']})"),
        ("Estimate ID", payload["estimate_metadata"]["estimate_id"]),
        ("QTO Snapshot ID", payload["estimate_metadata"]["qto_snapshot_id"]),
        ("Rate Catalog", f"{rd.get('name')} v{rd.get('version_number')}"),
        ("Rate Source Reference", rd.get("source_reference")),
        ("Rate Effective Date", rd.get("effective_date")),
        ("Currency", payload["totals"]["currency"]),
        ("Priced Subtotal (excl. unpriced/mismatch)", payload["totals"]["total_priced_amount"]),
        ("Priced Lines", payload["totals"]["priced_line_count"]),
        ("Unpriced Lines (NOT defaulted to 0)", payload["totals"]["unpriced_line_count"]),
        ("Unit Mismatch Lines", payload["totals"]["unit_mismatch_count"]),
    ]
    for label, val in meta_rows:
        ws_sum.append([label, val])
        ws_sum.cell(row=ws_sum.max_row, column=1).font = bold_font

    ws_sum.append([])
    ws_sum.append(["Category", "Priced Lines", "Unpriced Lines", "Unit Mismatch", f"Priced Subtotal ({payload['totals']['currency']})"])
    for c_idx in range(1, 6):
        cell = ws_sum.cell(row=ws_sum.max_row, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font
    for r in payload["category_rollup"]:
        ws_sum.append(
            [
                r["category"],
                r["priced_count"],
                r["unpriced_count"],
                r["unit_mismatch_count"],
                float(r["priced_subtotal"]),
            ]
        )
    ws_sum.column_dimensions["A"].width = 38
    ws_sum.column_dimensions["B"].width = 58

    # Sheet 2: BOQ Line Items
    ws_lines = wb.create_sheet("BOQ Line Items")
    line_headers = [
        "Status",
        "Category",
        "Storey",
        "Element ID",
        "IFC GlobalId",
        "IFC Class",
        "Element Name",
        "Quantity Type",
        "Quantity",
        "QTO Unit",
        "QTO Source",
        "Calculation Method",
        "Cost Code",
        "Description",
        "Catalog Unit",
        "Converted Qty",
        "Unit Rate",
        "Rate Source",
        "Effective Date",
        "Line Total",
        "Note",
    ]
    ws_lines.append(line_headers)
    for c_idx in range(1, len(line_headers) + 1):
        cell = ws_lines.cell(row=1, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font
    for row in payload["lines"]:
        ws_lines.append(
            [
                row["pricing_status"],
                row["category"],
                row["storey_name"],
                row["element_id"],
                row["ifc_global_id"],
                row["ifc_class"],
                row["element_name"],
                row["quantity_type"],
                float(row["quantity"]) if row["quantity"] is not None else None,
                row["qto_unit"],
                row["qto_source"],
                row["calculation_method"],
                row["cost_code"],
                row["description"],
                row["catalog_unit"],
                float(row["converted_quantity"]) if row["converted_quantity"] is not None else None,
                float(row["unit_rate"]) if row["unit_rate"] is not None else None,
                row["rate_source"],
                row["effective_date"],
                float(row["line_total"]) if row["line_total"] is not None else None,
                row["note"],
            ]
        )

    # Sheet 3: Missing & Mismatched
    ws_miss = wb.create_sheet("Missing & Mismatched")
    miss_headers = [
        "Status",
        "Category",
        "Element ID",
        "IFC GlobalId",
        "Quantity Type",
        "Quantity",
        "QTO Unit",
        "Catalog Unit",
        "Reason / Note",
    ]
    ws_miss.append(miss_headers)
    for c_idx in range(1, len(miss_headers) + 1):
        cell = ws_miss.cell(row=1, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font
    for row in payload["missing_and_mismatched_lines"]:
        ws_miss.append(
            [
                row["pricing_status"],
                row["category"],
                row["element_id"],
                row["ifc_global_id"],
                row["quantity_type"],
                float(row["quantity"]) if row["quantity"] is not None else None,
                row["qto_unit"],
                row["catalog_unit"],
                row["note"],
            ]
        )

    # Sheet 4: Rate Schedule Snapshot
    ws_rates = wb.create_sheet("Rate Schedule Snapshot")
    rate_headers = [
        "Cost Code",
        "Description",
        "Category",
        "Quantity Type",
        "Unit",
        "Unit Rate",
        "Currency",
        "Rate Source",
        "Effective Date",
    ]
    ws_rates.append(rate_headers)
    for c_idx in range(1, len(rate_headers) + 1):
        cell = ws_rates.cell(row=1, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font
    for ci in payload["catalog_items_snapshot"]:
        ws_rates.append(
            [
                ci["cost_code"],
                ci["description"],
                ci["category"],
                ci["metric_name"],
                ci["unit"],
                float(ci["unit_rate"]),
                payload["totals"]["currency"],
                ci["rate_source"],
                ci["effective_date"],
            ]
        )

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_boq_pdf(payload: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=REPORT_TITLE,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "BoqTitle",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "BoqSub",
        parent=styles["Normal"],
        fontSize=8.5,
        textColor=colors.HexColor("#334155"),
        spaceAfter=4,
    )
    warn_style = ParagraphStyle(
        "BoqWarn",
        parent=styles["Normal"],
        fontSize=8.5,
        textColor=colors.HexColor("#92400E"),
        leading=11,
    )
    cell_style = ParagraphStyle(
        "BoqCell",
        parent=styles["Normal"],
        fontSize=6.8,
        leading=8.5,
        textColor=colors.HexColor("#0F172A"),
    )

    story: list[Any] = []
    story.append(Paragraph(payload["title"], title_style))

    # Prominent disclaimer box (never contractor quotation / certified BOQ)
    disc_tbl = Table([[Paragraph(f"<b>DISCLAIMER:</b> {payload['disclaimer']}", warn_style)]], colWidths=[270 * mm])
    disc_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#D97706")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(disc_tbl)
    if payload.get("demo_watermark"):
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(f"<b>WATERMARK:</b> {payload['demo_watermark']}", warn_style))
    story.append(Spacer(1, 3 * mm))

    rd = payload["rate_database_version"]
    t = payload["totals"]
    summary_text = (
        f"<b>Project:</b> {payload['project']['project_code']} — {payload['project']['name']} &nbsp;|&nbsp; "
        f"<b>Revision:</b> Rev {payload['project'].get('rev_number') or ''} ({payload['project']['revision_id']}) &nbsp;|&nbsp; "
        f"<b>Rate Catalog:</b> {rd.get('name')} v{rd.get('version_number')} ({rd.get('source_reference')}, eff. {rd.get('effective_date')})<br/>"
        f"<b>Priced Subtotal (excl. missing/mismatched):</b> {t['currency']} {t['total_priced_amount']} &nbsp;|&nbsp; "
        f"<b>Priced Lines:</b> {t['priced_line_count']} &nbsp;|&nbsp; "
        f"<b>Unpriced Lines:</b> {t['unpriced_line_count']} &nbsp;|&nbsp; "
        f"<b>Unit Mismatches:</b> {t['unit_mismatch_count']}"
    )
    story.append(Paragraph(summary_text, sub_style))
    story.append(Spacer(1, 3 * mm))

    # Category Rollup Table
    story.append(Paragraph("<b>Category Rollup</b>", styles["Heading3"]))
    rollup_data = [["Category", "Priced Lines", "Unpriced Lines", "Unit Mismatch", f"Priced Subtotal ({t['currency']})"]]
    for r in payload["category_rollup"]:
        rollup_data.append(
            [
                r["category"],
                str(r["priced_count"]),
                str(r["unpriced_count"]),
                str(r["unit_mismatch_count"]),
                r["priced_subtotal"],
            ]
        )
    rollup_tbl = Table(rollup_data, colWidths=[65 * mm, 35 * mm, 35 * mm, 35 * mm, 50 * mm])
    rollup_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    story.append(rollup_tbl)
    story.append(Spacer(1, 4 * mm))

    # Detailed BOQ Lines Table
    story.append(Paragraph("<b>Detailed Line Items (Linked to IFC Elements & Sources)</b>", styles["Heading3"]))
    col_widths = [20 * mm, 19 * mm, 29 * mm, 19 * mm, 22 * mm, 24 * mm, 34 * mm, 20 * mm, 22 * mm, 21 * mm, 40 * mm]
    detail_rows: list[list[Any]] = [
        [
            Paragraph("<b>Status</b>", cell_style),
            Paragraph("<b>Category</b>", cell_style),
            Paragraph("<b>IFC GlobalId / Name</b>", cell_style),
            Paragraph("<b>Metric</b>", cell_style),
            Paragraph("<b>Qty & Unit</b>", cell_style),
            Paragraph("<b>Source</b>", cell_style),
            Paragraph("<b>Method</b>", cell_style),
            Paragraph("<b>Rate</b>", cell_style),
            Paragraph("<b>Total</b>", cell_style),
            Paragraph("<b>Cost Code</b>", cell_style),
            Paragraph("<b>Note</b>", cell_style),
        ]
    ]
    for row in payload["lines"][:300]:
        gid_label = f"{row['ifc_global_id'] or ''}<br/>{row['element_name'] or ''}"
        rate_str = f"{row['unit_rate']} / {row['catalog_unit']}" if row["unit_rate"] is not None else "MISSING"
        total_str = f"{t['currency']} {row['line_total']}" if row["line_total"] is not None else "—"
        detail_rows.append(
            [
                Paragraph(str(row["pricing_status"]), cell_style),
                Paragraph(str(row["category"] or ""), cell_style),
                Paragraph(gid_label, cell_style),
                Paragraph(str(row["quantity_type"] or ""), cell_style),
                Paragraph(f"{row['quantity']} {row['qto_unit']}", cell_style),
                Paragraph(str(row["qto_source"] or ""), cell_style),
                Paragraph(str(row["calculation_method"] or ""), cell_style),
                Paragraph(rate_str, cell_style),
                Paragraph(total_str, cell_style),
                Paragraph(str(row["cost_code"] or "—"), cell_style),
                Paragraph(str(row["note"] or ""), cell_style),
            ]
        )
    if len(payload["lines"]) > 300:
        story.append(
            Paragraph(
                f"<i>Showing first 300 of {len(payload['lines'])} lines in PDF. Use XLSX/CSV/JSON export for the complete line register.</i>",
                sub_style,
            )
        )

    detail_tbl = Table(detail_rows, colWidths=col_widths, repeatRows=1)
    detail_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(detail_tbl)

    doc.build(story)
    return buf.getvalue()
