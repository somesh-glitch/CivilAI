"""Schedule export generators (CSV, XLSX, JSON, P6-friendly CSV, and untested PMXML draft)."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date, datetime
from typing import Any
from xml.etree.ElementTree import Element, SubElement, tostring

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.modules.schedule_4d.schemas import DEMO_DATA_LABEL, SCHEDULE_DISCLAIMER
from app.modules.schedule_4d.service import (
    build_schedule_dataframe,
    get_primavera_compatibility_report,
)


def _iso(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    if isinstance(val, (date, datetime)):
        return val.isoformat()
    return str(val)


def _content_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def export_schedule(
    *,
    fmt: str,
    schedule: dict[str, Any],
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    validation: dict[str, Any],
) -> tuple[bytes, str, str, str]:
    """Return (bytes, media_type, filename, sha256) for the requested export format."""
    slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(schedule["name"])).strip("_")[:48] or "schedule"
    df = build_schedule_dataframe(tasks, dependencies)
    primavera_info = get_primavera_compatibility_report()
    is_demo = bool(schedule.get("is_demo_data", False))

    if fmt == "json":
        payload = {
            "metadata": {
                "schedule_id": str(schedule["id"]),
                "project_id": str(schedule["project_id"]),
                "revision_id": str(schedule["revision_id"]),
                "name": schedule["name"],
                "description": schedule.get("description"),
                "start_date": _iso(schedule["start_date"]),
                "calendar_type": schedule["calendar_type"],
                "is_demo_data": is_demo,
                "demo_label": DEMO_DATA_LABEL if is_demo else None,
                "approval_status": schedule.get("approval_status", "UNAPPROVED_DRAFT"),
                "solver_engine": schedule.get("solver_engine"),
                "disclaimer": SCHEDULE_DISCLAIMER,
                "primavera_compatibility": primavera_info,
            },
            "activities": [
                {k: _iso(v) if isinstance(v, (date, datetime)) else (None if pd.isna(v) else v) for k, v in rec.items()}
                for rec in df.to_dict(orient="records")
            ],
            "dependencies": [
                {
                    "id": str(d.get("id", "")),
                    "predecessor_task_id": str(d.get("predecessor_task_id", "")),
                    "successor_task_id": str(d.get("successor_task_id", "")),
                    "predecessor_wbs_code": d.get("predecessor_wbs_code"),
                    "successor_wbs_code": d.get("successor_wbs_code"),
                    "dep_type": d.get("dep_type", "FS"),
                    "lag_days": int(d.get("lag_days", 0) or 0),
                }
                for d in dependencies
            ],
            "validation": validation,
        }
        data = json.dumps(payload, indent=2, default=str).encode("utf-8")
        return data, "application/json; charset=utf-8", f"{slug}_schedule.json", _content_sha256(data)

    if fmt == "csv":
        export_df = df.copy()
        export_df["schedule_approval_status"] = schedule.get("approval_status", "UNAPPROVED_DRAFT")
        export_df["is_demo_data"] = is_demo
        export_df["disclaimer"] = SCHEDULE_DISCLAIMER
        buf = io.StringIO()
        export_df.to_csv(buf, index=False)
        data = buf.getvalue().encode("utf-8-sig")
        return data, "text/csv; charset=utf-8", f"{slug}_schedule.csv", _content_sha256(data)

    if fmt == "p6_csv":
        p6_rows = []
        for rec in df.to_dict(orient="records"):
            is_ms = bool(rec["is_milestone"])
            p6_rows.append(
                {
                    "Activity ID": rec["wbs_code"],
                    "Activity Name": rec["name"],
                    "Activity Type": "Start Milestone" if is_ms else "Task Dependent",
                    "WBS Code": rec["wbs_code"],
                    "Original Duration": "" if pd.isna(rec["duration_days"]) else int(rec["duration_days"]),
                    "Start": _iso(rec["planned_start_date"] or rec["manual_start_date"]),
                    "Finish": _iso(rec["planned_finish_date"] or rec["manual_finish_date"]),
                    "Total Float": "" if pd.isna(rec["total_float_days"]) else int(rec["total_float_days"]),
                    "Free Float": "" if pd.isna(rec["free_float_days"]) else int(rec["free_float_days"]),
                    "Critical": "" if rec["is_critical"] is None else ("Yes" if rec["is_critical"] else "No"),
                    "Predecessors": rec["predecessors"],
                    "Successors": rec["successors"],
                    "IFC Element Count": int(rec["linked_element_count"]),
                    "IFC GlobalIds": rec["linked_ifc_global_ids"],
                    "Description": rec["description"],
                    "Data Origin": rec["data_origin"],
                    "CivilAI Status": "UNAPPROVED_DRAFT (UNTESTED_IN_PRIMAVERA_P6)",
                }
            )
        p6_df = pd.DataFrame(p6_rows)
        buf = io.StringIO()
        p6_df.to_csv(buf, index=False)
        data = buf.getvalue().encode("utf-8-sig")
        return data, "text/csv; charset=utf-8", f"{slug}_p6_mapping_draft.csv", _content_sha256(data)

    if fmt == "xlsx":
        wb = Workbook()
        header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        crit_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

        # Sheet 1: Overview & Disclaimer
        ws_meta = wb.active
        ws_meta.title = "Overview & Disclaimer"
        meta_rows = [
            ("Schedule Name", schedule["name"]),
            ("Approval Status", schedule.get("approval_status", "UNAPPROVED_DRAFT")),
            ("Demonstration Data", "YES — SAMPLE DATA" if is_demo else "NO — USER INPUT"),
            ("Disclaimer", SCHEDULE_DISCLAIMER),
            ("Demo Label", DEMO_DATA_LABEL if is_demo else "N/A"),
            ("Start Date", _iso(schedule["start_date"])),
            ("Calendar Type", schedule["calendar_type"]),
            ("Solver Engine", schedule.get("solver_engine") or "Not yet run"),
            ("Validation Valid", str(validation["is_valid"])),
            ("Errors / Warnings / Info", f"{validation['error_count']} / {validation['warning_count']} / {validation['info_count']}"),
            ("Primavera Direct Integration", "NOT SUPPORTED / NOT TESTED IN PRIMAVERA P6"),
            ("Primavera Note", primavera_info["summary"]),
        ]
        ws_meta.append(["Field", "Value"])
        ws_meta.cell(1, 1).fill = header_fill
        ws_meta.cell(1, 1).font = header_font
        ws_meta.cell(1, 2).fill = header_fill
        ws_meta.cell(1, 2).font = header_font
        for row_idx, (k, v) in enumerate(meta_rows, start=2):
            ws_meta.append([k, v])
            if k in ("Approval Status", "Disclaimer", "Primavera Direct Integration"):
                ws_meta.cell(row_idx, 2).fill = warn_fill
            ws_meta.cell(row_idx, 2).alignment = Alignment(wrap_text=True)
        ws_meta.column_dimensions["A"].width = 30
        ws_meta.column_dimensions["B"].width = 90

        # Sheet 2: Activities & CPM
        ws_act = wb.create_sheet("Activities & CPM")
        cols = [
            "WBS Code",
            "Activity Name",
            "Type",
            "Duration (d)",
            "Predecessors",
            "Successors",
            "ES Day",
            "EF Day",
            "LS Day",
            "LF Day",
            "Total Float",
            "Free Float",
            "Critical",
            "Planned Start",
            "Planned Finish",
            "Manual Start",
            "Manual Finish",
            "IFC Count",
            "IFC GlobalIds",
            "Description",
            "Origin",
        ]
        ws_act.append(cols)
        for ci in range(1, len(cols) + 1):
            cell = ws_act.cell(1, ci)
            cell.fill = header_fill
            cell.font = header_font
        for ri, rec in enumerate(df.to_dict(orient="records"), start=2):
            row_vals = [
                rec["wbs_code"],
                rec["name"],
                rec["activity_type"],
                None if pd.isna(rec["duration_days"]) else int(rec["duration_days"]),
                rec["predecessors"],
                rec["successors"],
                None if pd.isna(rec["early_start_day"]) else int(rec["early_start_day"]),
                None if pd.isna(rec["early_finish_day"]) else int(rec["early_finish_day"]),
                None if pd.isna(rec["late_start_day"]) else int(rec["late_start_day"]),
                None if pd.isna(rec["late_finish_day"]) else int(rec["late_finish_day"]),
                None if pd.isna(rec["total_float_days"]) else int(rec["total_float_days"]),
                None if pd.isna(rec["free_float_days"]) else int(rec["free_float_days"]),
                "" if rec["is_critical"] is None else ("YES" if rec["is_critical"] else "NO"),
                _iso(rec["planned_start_date"]),
                _iso(rec["planned_finish_date"]),
                _iso(rec["manual_start_date"]),
                _iso(rec["manual_finish_date"]),
                int(rec["linked_element_count"]),
                rec["linked_ifc_global_ids"],
                rec["description"],
                rec["data_origin"],
            ]
            ws_act.append(row_vals)
            if rec["is_critical"] is True:
                ws_act.cell(ri, 13).fill = crit_fill

        # Sheet 3: Dependencies
        ws_dep = wb.create_sheet("Dependencies")
        dep_cols = ["Predecessor WBS", "Successor WBS", "Type", "Lag (d)"]
        ws_dep.append(dep_cols)
        for ci in range(1, len(dep_cols) + 1):
            ws_dep.cell(1, ci).fill = header_fill
            ws_dep.cell(1, ci).font = header_font
        for d in dependencies:
            ws_dep.append(
                [
                    d.get("predecessor_wbs_code") or str(d.get("predecessor_task_id", "")),
                    d.get("successor_wbs_code") or str(d.get("successor_task_id", "")),
                    d.get("dep_type", "FS"),
                    int(d.get("lag_days", 0) or 0),
                ]
            )

        # Sheet 4: Validation Issues
        ws_val = wb.create_sheet("Validation Issues")
        val_cols = ["Severity", "Code", "WBS Code", "Message"]
        ws_val.append(val_cols)
        for ci in range(1, len(val_cols) + 1):
            ws_val.cell(1, ci).fill = header_fill
            ws_val.cell(1, ci).font = header_font
        for issue in validation.get("issues", []):
            ws_val.append(
                [issue["severity"], issue["code"], issue.get("wbs_code") or "", issue["message"]]
            )

        out = io.BytesIO()
        wb.save(out)
        data = out.getvalue()
        return (
            data,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"{slug}_schedule.xlsx",
            _content_sha256(data),
        )

    if fmt == "p6_xml_draft":
        root = Element("APIBusinessObjects")
        root.set("CivilAIStatus", "UNAPPROVED_DRAFT_UNTESTED_IN_PRIMAVERA_P6")
        proj = SubElement(root, "Project")
        SubElement(proj, "Id").text = str(schedule["id"])
        SubElement(proj, "Name").text = str(schedule["name"])
        SubElement(proj, "PlannedStartDate").text = _iso(schedule["start_date"])
        SubElement(proj, "CivilAIDisclaimer").text = SCHEDULE_DISCLAIMER
        SubElement(proj, "CivilAIDemoData").text = "true" if is_demo else "false"

        obj_id_by_task: dict[str, int] = {}
        for idx, rec in enumerate(df.to_dict(orient="records"), start=1):
            obj_id_by_task[str(rec["task_id"])] = idx
            act = SubElement(proj, "Activity")
            SubElement(act, "ObjectId").text = str(idx)
            SubElement(act, "Id").text = str(rec["wbs_code"])
            SubElement(act, "Name").text = str(rec["name"])
            SubElement(act, "Type").text = "Start Milestone" if rec["is_milestone"] else "Task Dependent"
            if not pd.isna(rec["duration_days"]):
                SubElement(act, "PlannedDuration").text = str(int(rec["duration_days"]))
            if rec["planned_start_date"]:
                SubElement(act, "PlannedStartDate").text = _iso(rec["planned_start_date"])
            if rec["planned_finish_date"]:
                SubElement(act, "PlannedFinishDate").text = _iso(rec["planned_finish_date"])
            if not pd.isna(rec["total_float_days"]):
                SubElement(act, "TotalFloat").text = str(int(rec["total_float_days"]))

        for d in dependencies:
            pid = str(d.get("predecessor_task_id", ""))
            sid = str(d.get("successor_task_id", ""))
            if pid in obj_id_by_task and sid in obj_id_by_task:
                rel = SubElement(proj, "Relationship")
                SubElement(rel, "PredecessorActivityObjectId").text = str(obj_id_by_task[pid])
                SubElement(rel, "SuccessorActivityObjectId").text = str(obj_id_by_task[sid])
                SubElement(rel, "Type").text = "Finish to Start"
                SubElement(rel, "Lag").text = str(int(d.get("lag_days", 0) or 0))

        xml_body = tostring(root, encoding="unicode")
        xml_text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<!-- UNTESTED IN ORACLE PRIMAVERA P6: Draft XML exchange structure only. "
            "Not certified for P6 import or contractual submission. -->\n"
            f"<!-- {SCHEDULE_DISCLAIMER} -->\n"
            f"{xml_body}\n"
        )
        data = xml_text.encode("utf-8")
        return data, "application/xml; charset=utf-8", f"{slug}_p6_xml_draft.xml", _content_sha256(data)

    raise ValueError(f"Unsupported export format: {fmt}")
