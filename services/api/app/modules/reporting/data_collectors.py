"""Database data collectors for all 10 CivilAI report types.

Honesty & integrity rules enforced across every collector:
1. NEVER represent demonstration/synthetic data as real project data.
2. NEVER describe an engineering calculation as approved unless an authorized
   append-only ApprovalRecord exists (role == ENGINEER, decision == APPROVED_BY_ENGINEER,
   matching SHA-256 inputs_hash, and run not STALE_SUPERSEDED / REJECTED_BY_ENGINEER).
3. Always populate: project info, report date, model revision, data sources, units,
   calculation methods (where applicable), validation status, missing information,
   and review status.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.modules.bim.models import BimModel
from app.modules.coordination.models import ChangeImpactRecord, ElementChangeEvent, Issue
from app.modules.gis.models import GisFootprint, GisParcel
from app.modules.projects.models import (
    Artifact,
    AuditEvent,
    Building,
    Element,
    ElementExternalRef,
    ElementVersion,
    Project,
    ProjectRevision,
    User,
)
from app.modules.qto_cost.models import (
    CostCatalog,
    CostCatalogItem,
    CostEstimate,
    CostEstimateLine,
    QtoLine,
    QtoSnapshot,
)
from app.modules.reporting.schemas import (
    DEMO_WATERMARK_TEXT,
    REPORT_CATALOG_BY_TYPE,
    REPORT_DISCLAIMER,
    UNAPPROVED_BANNER_TEXT,
    GenerateReportRequest,
    ReportType,
)
from app.modules.schedule_4d.models import (
    ScheduleDependency,
    ScheduleTask,
    ScheduleTaskElement,
    ScheduleVersion,
)
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.shared.enums import DataOrigin, ModuleName, UserRole, ValidationStatus


def _iso(val: Any) -> str:
    if val is None:
        return "Not provided"
    if isinstance(val, datetime):
        return val.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    if hasattr(val, "isoformat"):
        return str(val.isoformat())
    return str(val)


def _fmt_val(val: Any, unit: str | None = None) -> str:
    if val is None or val == "":
        return "Not provided"
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, dict):
        if "value" in val:
            v_str = _fmt_val(val.get("value"))
            u = val.get("unit")
            return f"{v_str} {u}".strip() if u else v_str
        return "; ".join(f"{k}: {_fmt_val(v)}" for k, v in list(val.items())[:8])
    if isinstance(val, list):
        if not val:
            return "None"
        return ", ".join(_fmt_val(x) for x in val[:10]) + (" ..." if len(val) > 10 else "")
    if isinstance(val, Decimal):
        s = f"{val:,.4f}".rstrip("0").rstrip(".")
        return f"{s} {unit}".strip() if unit else s
    if isinstance(val, float):
        s = f"{val:,.4f}".rstrip("0").rstrip(".")
        return f"{s} {unit}".strip() if unit else s
    s = str(val)
    return f"{s} {unit}".strip() if unit else s


def verify_calc_run_approval(
    calc_run: CalcRun,
    approvals: list[ApprovalRecord],
) -> dict[str, Any]:
    """Verify strictly whether an authorized ENGINEER approval record exists.

    A calculation run is ONLY reported as approved if ALL hold:
      1. calc_run.validation_status == APPROVED_BY_ENGINEER (not stale/rejected/failed)
      2. At least one ApprovalRecord exists for calc_run.id with:
         - decision == "APPROVED_BY_ENGINEER"
         - reviewer_role == UserRole.ENGINEER
         - reviewed_inputs_hash == calc_run.inputs_hash (case-insensitive)
    """
    ordered = sorted(approvals, key=lambda a: a.decided_at, reverse=True)
    latest = ordered[0] if ordered else None
    stored_hash = (calc_run.inputs_hash or "").strip().lower()

    authorized_record: ApprovalRecord | None = None
    hash_mismatch_found = False
    unauthorized_role_found = False

    for rec in ordered:
        if rec.decision == "APPROVED_BY_ENGINEER":
            rec_hash = (rec.reviewed_inputs_hash or "").strip().lower()
            if rec.reviewer_role != UserRole.ENGINEER:
                unauthorized_role_found = True
                continue
            if not stored_hash or rec_hash != stored_hash:
                hash_mismatch_found = True
                continue
            authorized_record = rec
            break

    status = calc_run.validation_status
    if status == ValidationStatus.STALE_SUPERSEDED:
        classification = "STALE_SUPERSEDED_RE_RUN_REQUIRED"
        is_approved = False
        detail = (
            f"Run is STALE_SUPERSEDED ({calc_run.stale_reason or 'upstream revision/input changed'}). "
            "Prior approval is NOT valid for current use."
        )
    elif status == ValidationStatus.REJECTED_BY_ENGINEER:
        classification = "REJECTED_BY_ENGINEER"
        is_approved = False
        detail = f"Rejected by {latest.reviewer_role.value if latest else 'ENGINEER'}."
    elif status == ValidationStatus.VERIFICATION_FAILED:
        classification = "VERIFICATION_FAILED"
        is_approved = False
        detail = "Internal verification failed; cannot be approved."
    elif status == ValidationStatus.APPROVED_BY_ENGINEER:
        if authorized_record is not None:
            classification = "APPROVED_BY_ENGINEER_VERIFIED"
            is_approved = True
            lic = f", License: {authorized_record.license_ref_snapshot}" if authorized_record.license_ref_snapshot else ""
            detail = (
                f"Authorized ENGINEER approval record verified (ID: {authorized_record.id}"
                f"{lic}, Decided: {_iso(authorized_record.decided_at)}, matching inputs_hash)."
            )
        elif unauthorized_role_found:
            classification = "UNVERIFIED_UNAUTHORIZED_APPROVER_ROLE"
            is_approved = False
            detail = (
                "NOT APPROVED: Status claims APPROVED_BY_ENGINEER, but approval record lacks "
                "authorized ENGINEER role."
            )
        elif hash_mismatch_found:
            classification = "UNVERIFIED_INPUTS_HASH_MISMATCH"
            is_approved = False
            detail = (
                "NOT APPROVED: Approval record reviewed_inputs_hash does not match stored "
                "calculation inputs_hash."
            )
        else:
            classification = "UNVERIFIED_MISSING_APPROVAL_RECORD"
            is_approved = False
            detail = (
                "NOT APPROVED: Status claims APPROVED_BY_ENGINEER, but no authorized "
                "append-only ApprovalRecord was found."
            )
    elif status == ValidationStatus.ENGINEER_REVIEW_REQUIRED:
        classification = "ENGINEER_REVIEW_REQUIRED"
        is_approved = False
        detail = "Awaiting independent review and approval by a licensed ENGINEER."
    elif status == ValidationStatus.DRAFT_COMPUTED:
        classification = "DRAFT_COMPUTED_NOT_APPROVED"
        is_approved = False
        detail = "Draft deterministic computation; not formally approved by an engineer."
    else:
        classification = f"{status.value}_NOT_APPROVED"
        is_approved = False
        detail = "Calculation has not completed review or approval."

    return {
        "is_authorized_approved": is_approved,
        "classification": classification,
        "detail": detail,
        "authorized_record": authorized_record,
        "latest_record": latest,
        "approval_count": len(ordered),
    }


def _load_approvals_map(
    db: Session,
    calc_run_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[ApprovalRecord]]:
    if not calc_run_ids:
        return {}
    rows = db.scalars(
        select(ApprovalRecord)
        .where(ApprovalRecord.calc_run_id.in_(calc_run_ids))
        .order_by(desc(ApprovalRecord.decided_at))
    ).all()
    mapping: dict[uuid.UUID, list[ApprovalRecord]] = defaultdict(list)
    for rec in rows:
        mapping[rec.calc_run_id].append(rec)
    return mapping


def _load_users_map(db: Session, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, User]:
    if not user_ids:
        return {}
    rows = db.scalars(select(User).where(User.id.in_(list(user_ids)))).all()
    return {u.id: u for u in rows}


def _summarize_calc_runs(
    db: Session,
    runs: list[CalcRun],
    *,
    demo_reasons: list[str],
    missing_info: list[str],
    warnings: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any], bool]:
    """Compute honest method records, approval verification summary, and safety flag."""
    approvals_map = _load_approvals_map(db, [r.id for r in runs])
    user_ids: set[uuid.UUID] = set()
    for r in runs:
        if r.executed_by:
            user_ids.add(r.executed_by)
    for recs in approvals_map.values():
        for rec in recs:
            user_ids.add(rec.reviewer_user_id)
    users_map = _load_users_map(db, user_ids)

    methods: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    safety_critical_count = 0
    approved_verified_count = 0
    unapproved_safety_count = 0
    unverified_claim_count = 0
    rejected_count = 0
    stale_count = 0

    for run in runs:
        status_counts[run.validation_status.value] += 1
        if run.is_synthetic_demo:
            demo_reasons.append(f"Calculation run {run.id} ({run.method_name}) is flagged is_synthetic_demo=true.")
        if run.is_safety_critical:
            safety_critical_count += 1
        if run.validation_status == ValidationStatus.STALE_SUPERSEDED:
            stale_count += 1
        elif run.validation_status == ValidationStatus.REJECTED_BY_ENGINEER:
            rejected_count += 1

        ver = verify_calc_run_approval(run, approvals_map.get(run.id, []))
        if ver["is_authorized_approved"]:
            approved_verified_count += 1
        else:
            if run.is_safety_critical:
                unapproved_safety_count += 1
            if ver["classification"].startswith("UNVERIFIED_"):
                unverified_claim_count += 1
                warnings.append(f"Run {run.id} ({run.method_name}): {ver['detail']}")
                missing_info.append(
                    f"Valid authorized ENGINEER ApprovalRecord missing/invalid for calculation run {run.id}."
                )

        auth_rec: ApprovalRecord | None = ver["authorized_record"]
        latest_rec: ApprovalRecord | None = ver["latest_record"]
        reviewer_user = users_map.get(latest_rec.reviewer_user_id) if latest_rec else None
        exec_user = users_map.get(run.executed_by) if run.executed_by else None

        methods.append(
            {
                "calc_run_id": str(run.id),
                "revision_id": str(run.revision_id),
                "module": run.module.value,
                "method_name": run.method_name,
                "method_version": run.method_version,
                "software_engine": run.software_engine,
                "standard_ref": run.standard_ref or "None (no code-compliance claim)",
                "inputs_hash": run.inputs_hash,
                "is_safety_critical": run.is_safety_critical,
                "is_synthetic_demo": run.is_synthetic_demo,
                "validation_status": run.validation_status.value,
                "approval_verified": ver["is_authorized_approved"],
                "review_classification": ver["classification"],
                "review_detail": ver["detail"],
                "approved_by": (
                    f"{users_map[auth_rec.reviewer_user_id].full_name} "
                    f"({auth_rec.reviewer_role.value})"
                    if auth_rec and auth_rec.reviewer_user_id in users_map
                    else (
                        f"{auth_rec.reviewer_user_id} ({auth_rec.reviewer_role.value})"
                        if auth_rec
                        else "None"
                    )
                ),
                "license_ref": (
                    auth_rec.license_ref_snapshot if auth_rec else None
                ),
                "latest_decision": latest_rec.decision if latest_rec else "None",
                "latest_reviewer": (
                    f"{reviewer_user.full_name} ({latest_rec.reviewer_role.value})"
                    if reviewer_user and latest_rec
                    else "None"
                ),
                "latest_rationale": latest_rec.rationale if latest_rec else "None",
                "latest_decided_at": _iso(latest_rec.decided_at) if latest_rec else "None",
                "executed_by": exec_user.full_name if exec_user else (str(run.executed_by) if run.executed_by else "System"),
                "executed_at": _iso(run.executed_at),
                "stale_reason": run.stale_reason,
                "run": run,
            }
        )

    contains_unapproved_safety = unapproved_safety_count > 0 or unverified_claim_count > 0

    if not runs:
        overall_review = "NO_CALCULATIONS_EXECUTED"
        banner = "No persisted calculation runs included in this report scope."
    elif unverified_claim_count > 0:
        overall_review = "UNVERIFIED_APPROVAL_CLAIMS_DETECTED"
        banner = UNAPPROVED_BANNER_TEXT
    elif unapproved_safety_count > 0:
        overall_review = "UNAPPROVED_SAFETY_CRITICAL_OUTPUTS"
        banner = UNAPPROVED_BANNER_TEXT
    elif safety_critical_count > 0 and approved_verified_count == len(runs):
        overall_review = "APPROVED_BY_ENGINEER_VERIFIED"
        banner = "All included safety-critical calculation runs have verified authorized ENGINEER approval records."
    elif stale_count > 0:
        overall_review = "CONTAINS_STALE_SUPERSEDED_RUNS"
        banner = "One or more included runs are STALE_SUPERSEDED and must be re-run for the current revision."
    elif rejected_count > 0:
        overall_review = "CONTAINS_REJECTED_RUNS"
        banner = "One or more included runs were REJECTED_BY_ENGINEER."
    else:
        overall_review = "DRAFT_NOT_ENGINEER_APPROVED"
        banner = "Calculations are draft/unapproved outputs for decision support only."

    review_summary = {
        "overall_review_status": overall_review,
        "total_calc_runs": len(runs),
        "safety_critical_runs": safety_critical_count,
        "authorized_approved_count": approved_verified_count,
        "unapproved_safety_critical_count": unapproved_safety_count,
        "unverified_approval_claim_count": unverified_claim_count,
        "rejected_count": rejected_count,
        "stale_count": stale_count,
        "status_counts": dict(status_counts),
        "banner_text": banner,
    }
    return methods, review_summary, contains_unapproved_safety


def _base_doc(
    *,
    report_id: uuid.UUID,
    report_type: ReportType,
    project: Project,
    revision: ProjectRevision,
    generated_by: User | None,
    generated_at: datetime,
    notes: str | None,
) -> dict[str, Any]:
    meta = REPORT_CATALOG_BY_TYPE[report_type]
    return {
        "report_id": str(report_id),
        "report_type": report_type.value,
        "title": meta.title,
        "subtitle": meta.description,
        "primary_module": meta.primary_module,
        "landscape_pdf": meta.landscape_pdf,
        "generated_at": _iso(generated_at),
        "generated_at_iso": generated_at.astimezone(UTC).isoformat(),
        "generated_by": (
            {
                "user_id": str(generated_by.id),
                "full_name": generated_by.full_name,
                "email": generated_by.email,
                "role": generated_by.global_role.value,
            }
            if generated_by
            else None
        ),
        "notes": notes.strip() if notes and notes.strip() else None,
        "project": {
            "project_id": str(project.id),
            "project_code": project.project_code,
            "name": project.name,
            "building_type": project.building_type,
            "description": project.description or "Not provided",
            "design_code_ref": project.design_code_ref or "Not specified",
            "site_crs_epsg": f"EPSG:{project.site_crs_epsg}" if project.site_crs_epsg else "Not specified",
            "default_currency": project.default_currency or "Not specified",
            "is_synthetic_demo": bool(project.is_synthetic_demo),
            "created_at": _iso(project.created_at),
        },
        "revision": {
            "revision_id": str(revision.id),
            "rev_number": revision.rev_number,
            "label": revision.label,
            "status": revision.status.value,
            "is_locked": bool(revision.is_locked),
            "parent_revision_id": str(revision.parent_revision_id) if revision.parent_revision_id else "None (initial baseline)",
            "change_summary": revision.change_summary or "Not provided",
            "created_at": _iso(revision.created_at),
        },
        "disclaimer": REPORT_DISCLAIMER,
        "demo_watermark": None,
        "is_synthetic_demo": bool(project.is_synthetic_demo),
        "demo_reasons": (
            ["Project record is flagged is_synthetic_demo=true."]
            if project.is_synthetic_demo
            else []
        ),
        "contains_unapproved_safety_critical": False,
        "data_sources": [],
        "units": [],
        "calculation_methods": [],
        "validation_status_summary": {},
        "review_status_summary": {},
        "missing_information": [],
        "warnings": [],
        "included_calc_run_ids": [],
        "sections": [],
    }


def _finalize_doc(
    doc: dict[str, Any],
    *,
    demo_reasons: list[str],
    missing_info: list[str],
    warnings: list[str],
    data_sources: list[dict[str, str]],
    units: list[dict[str, str]],
    methods: list[dict[str, Any]],
    review_summary: dict[str, Any],
    contains_unapproved_safety: bool,
    validation_overall: str,
    validation_notes: list[str] | None = None,
) -> dict[str, Any]:
    # Deduplicate preserving order
    def _dedup(seq: list[str]) -> list[str]:
        return list(dict.fromkeys(s for s in seq if s))

    unique_demo = _dedup(demo_reasons)
    is_demo = bool(doc["is_synthetic_demo"] or unique_demo)
    doc["is_synthetic_demo"] = is_demo
    doc["demo_reasons"] = unique_demo
    doc["demo_watermark"] = DEMO_WATERMARK_TEXT if is_demo else None
    doc["contains_unapproved_safety_critical"] = bool(contains_unapproved_safety)

    if not doc["project"]["design_code_ref"] or doc["project"]["design_code_ref"] == "Not specified":
        missing_info.append("Project design code reference is not specified.")
    if not doc["project"]["site_crs_epsg"] or doc["project"]["site_crs_epsg"] == "Not specified":
        missing_info.append("Project site CRS (EPSG) is not specified.")
    if not doc["project"]["default_currency"] or doc["project"]["default_currency"] == "Not specified":
        missing_info.append("Project default currency is not specified.")

    doc["missing_information"] = _dedup(missing_info)
    doc["warnings"] = _dedup(warnings)
    doc["data_sources"] = data_sources
    doc["units"] = units
    # Strip raw SQLAlchemy ORM object before serialization
    clean_methods = [{k: v for k, v in m.items() if k != "run"} for m in methods]
    doc["calculation_methods"] = clean_methods
    doc["included_calc_run_ids"] = [m["calc_run_id"] for m in clean_methods]
    doc["review_status_summary"] = review_summary
    doc["validation_status_summary"] = {
        "overall_status": validation_overall,
        "status_counts": review_summary.get("status_counts", {}),
        "notes": _dedup(validation_notes or []),
    }
    return doc


def _calc_method_table_section(methods: list[dict[str, Any]]) -> dict[str, Any]:
    if not methods:
        return {
            "heading": "Calculation Methods & Authorized Approval Check",
            "kind": "note",
            "text": "No calculation runs are recorded within the scope of this report.",
        }
    rows = [
        [
            m["calc_run_id"][:8] + "...",
            m["module"],
            f"{m['method_name']} v{m['method_version']}",
            m["software_engine"],
            m["standard_ref"],
            "YES" if m["is_safety_critical"] else "NO",
            m["validation_status"],
            "VERIFIED APPROVED" if m["approval_verified"] else m["review_classification"],
            m["approved_by"],
            m["inputs_hash"][:16] + "...",
        ]
        for m in methods
    ]
    return {
        "heading": "Calculation Methods & Authorized Approval Check",
        "kind": "table",
        "columns": [
            "Run ID",
            "Module",
            "Method & Version",
            "Software Engine",
            "Standard Ref",
            "Safety Critical",
            "Stored Status",
            "Verified Review Status",
            "Authorized Approver",
            "Inputs SHA-256",
        ],
        "rows": rows,
    }


def collect_report_document(
    db: Session,
    *,
    report_id: uuid.UUID,
    project: Project,
    revision: ProjectRevision,
    payload: GenerateReportRequest,
    generated_by: User | None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the complete structured report document dictionary from live PostgreSQL state."""
    ts = generated_at or datetime.now(UTC)
    doc = _base_doc(
        report_id=report_id,
        report_type=payload.report_type,
        project=project,
        revision=revision,
        generated_by=generated_by,
        generated_at=ts,
        notes=payload.notes,
    )
    demo_reasons: list[str] = list(doc["demo_reasons"])
    missing_info: list[str] = []
    warnings: list[str] = []
    data_sources: list[dict[str, str]] = []
    units: list[dict[str, str]] = []
    val_notes: list[str] = []
    runs: list[CalcRun] = []

    rt = payload.report_type

    # ------------------------------------------------------------------
    # 1. PROJECT OVERVIEW
    # ------------------------------------------------------------------
    if rt == ReportType.PROJECT_OVERVIEW:
        buildings = list(
            db.scalars(
                select(Building).where(Building.project_id == project.id).order_by(Building.created_at)
            ).all()
        )
        all_revs = list(
            db.scalars(
                select(ProjectRevision)
                .where(ProjectRevision.project_id == project.id)
                .order_by(ProjectRevision.rev_number)
            ).all()
        )
        bim_count = int(
            db.scalar(select(func.count()).select_from(BimModel).where(BimModel.project_id == project.id, BimModel.revision_id == revision.id)) or 0
        )
        elem_count = int(
            db.scalar(select(func.count()).select_from(ElementVersion).where(ElementVersion.revision_id == revision.id)) or 0
        )
        qto_snap_count = int(
            db.scalar(select(func.count()).select_from(QtoSnapshot).where(QtoSnapshot.project_id == project.id, QtoSnapshot.revision_id == revision.id)) or 0
        )
        est_count = int(
            db.scalar(select(func.count()).select_from(CostEstimate).where(CostEstimate.project_id == project.id, CostEstimate.revision_id == revision.id)) or 0
        )
        parcel_count = int(
            db.scalar(select(func.count()).select_from(GisParcel).where(GisParcel.project_id == project.id, GisParcel.revision_id == revision.id)) or 0
        )
        sched_count = int(
            db.scalar(select(func.count()).select_from(ScheduleVersion).where(ScheduleVersion.project_id == project.id, ScheduleVersion.revision_id == revision.id)) or 0
        )
        open_issues = int(
            db.scalar(select(func.count()).select_from(Issue).where(Issue.project_id == project.id)) or 0
        )
        artifact_count = int(
            db.scalar(select(func.count()).select_from(Artifact).where(Artifact.project_id == project.id)) or 0
        )
        runs = list(
            db.scalars(
                select(CalcRun)
                .where(CalcRun.project_id == project.id)
                .order_by(desc(CalcRun.executed_at))
            ).all()
        )
        for b in buildings:
            if b.data_origin == DataOrigin.SYNTHETIC_DEMO:
                demo_reasons.append(f"Building '{b.name}' is marked SYNTHETIC_DEMO.")
        if not buildings:
            missing_info.append("No building metadata records have been added to this project.")
        if bim_count == 0:
            missing_info.append(f"No BIM/IFC model uploaded or generated for Rev {revision.rev_number}.")
        if qto_snap_count == 0:
            missing_info.append(f"No QTO snapshot extracted for Rev {revision.rev_number}.")
        if est_count == 0:
            missing_info.append(f"No cost estimate recorded for Rev {revision.rev_number}.")
        if parcel_count == 0:
            missing_info.append(f"No GIS site parcel imported for Rev {revision.rev_number}.")
        if sched_count == 0:
            missing_info.append(f"No construction schedule defined for Rev {revision.rev_number}.")
        if not runs:
            missing_info.append("No engineering calculation runs recorded for this project.")

        data_sources.append(
            {
                "module": "projects",
                "source_type": "PostgreSQL",
                "reference": f"projects/{project.project_code}",
                "origin": DataOrigin.SYNTHETIC_DEMO.value if project.is_synthetic_demo else DataOrigin.USER_MANUAL_INPUT.value,
                "note": f"{len(all_revs)} revisions, {len(buildings)} buildings, {artifact_count} artifacts",
            }
        )
        units.extend(
            [
                {"domain": "Building Area", "quantity": "Gross Floor Area", "unit": "m^2", "note": "Building metadata table"},
                {"domain": "Building Height", "quantity": "Height", "unit": "m", "note": "Building metadata table"},
                {"domain": "Cost Currency", "quantity": "Project Default Currency", "unit": project.default_currency or "Not set", "note": "Project settings"},
                {"domain": "GIS CRS", "quantity": "Coordinate Reference System", "unit": doc["project"]["site_crs_epsg"], "note": "Project settings"},
            ]
        )
        doc["sections"].append(
            {
                "heading": "Project Snapshot & Module Data Counts (Selected Revision)",
                "kind": "kv",
                "rows": [
                    ["Total Project Revisions", str(len(all_revs))],
                    ["Selected Revision", f"Rev {revision.rev_number} — {revision.label} ({revision.status.value})"],
                    ["Buildings Registered", str(len(buildings))],
                    ["BIM Models (This Revision)", str(bim_count)],
                    ["IFC Elements (This Revision)", str(elem_count)],
                    ["QTO Snapshots (This Revision)", str(qto_snap_count)],
                    ["Cost Estimates (This Revision)", str(est_count)],
                    ["GIS Parcels (This Revision)", str(parcel_count)],
                    ["Schedules (This Revision)", str(sched_count)],
                    ["Total Calculation Runs (Project)", str(len(runs))],
                    ["Total Project Issues / RFIs", str(open_issues)],
                    ["Stored Artifacts (Project)", str(artifact_count)],
                ],
            }
        )
        if buildings:
            doc["sections"].append(
                {
                    "heading": "Registered Buildings",
                    "kind": "table",
                    "columns": ["Name", "Type", "Storeys", "Gross Floor Area (m^2)", "Height (m)", "Data Origin", "Notes"],
                    "rows": [
                        [
                            b.name,
                            b.building_type,
                            _fmt_val(b.storey_count),
                            _fmt_val(b.gross_floor_area_m2),
                            _fmt_val(b.height_m),
                            b.data_origin.value,
                            b.notes or "—",
                        ]
                        for b in buildings
                    ],
                }
            )
        else:
            doc["sections"].append(
                {
                    "heading": "Registered Buildings",
                    "kind": "note",
                    "text": "No buildings are registered yet for this project.",
                }
            )
        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )
        doc["sections"].append(_calc_method_table_section(methods))
        validation_overall = review_summary["overall_review_status"]

    # ------------------------------------------------------------------
    # 2. BIM MODEL SUMMARY
    # ------------------------------------------------------------------
    elif rt == ReportType.BIM_MODEL_SUMMARY:
        bim_models = list(
            db.scalars(
                select(BimModel)
                .where(BimModel.project_id == project.id, BimModel.revision_id == revision.id)
                .order_by(desc(BimModel.created_at))
            ).all()
        )
        ev_rows = db.execute(
            select(ElementVersion, Element)
            .join(Element, Element.id == ElementVersion.element_id)
            .where(ElementVersion.revision_id == revision.id)
        ).all()
        runs = list(
            db.scalars(
                select(CalcRun).where(
                    CalcRun.project_id == project.id,
                    CalcRun.revision_id == revision.id,
                    CalcRun.module == ModuleName.BIM,
                )
            ).all()
        )

        if not bim_models:
            missing_info.append(f"No BIM/IFC model record exists for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "BIM Model Status",
                    "kind": "note",
                    "text": f"No IFC model has been uploaded or generated for Rev {revision.rev_number}. Upload or generate an IFC model first.",
                }
            )
            validation_overall = "NO_DATA"
        else:
            bm = bim_models[0]
            art = db.get(Artifact, bm.artifact_id)
            if art:
                if art.data_origin == DataOrigin.SYNTHETIC_DEMO:
                    demo_reasons.append(f"IFC artifact '{art.original_filename}' is tagged SYNTHETIC_DEMO.")
                if art.data_origin == DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED:
                    warnings.append(
                        "BIM model was generated by the conceptual parametric generator "
                        "(PARAMETRIC_GENERATOR_UNVERIFIED) — NOT a verified authoring-tool model."
                    )
                data_sources.append(
                    {
                        "module": "bim",
                        "source_type": art.kind,
                        "reference": f"{art.original_filename} (SHA-256: {art.sha256[:16]}...)",
                        "origin": art.data_origin.value,
                        "note": f"Size: {art.size_bytes:,} bytes; Parser: {bm.parser_engine}",
                    }
                )
            units.extend(
                [
                    {"domain": "BIM Length", "quantity": "Linear dimensions", "unit": bm.length_unit or "Not reported", "note": bm.ifc_schema},
                    {"domain": "BIM Area", "quantity": "Surface areas", "unit": bm.area_unit or "Not reported", "note": bm.ifc_schema},
                    {"domain": "BIM Volume", "quantity": "Solid volumes", "unit": bm.volume_unit or "Not reported", "note": bm.ifc_schema},
                ]
            )
            if not bm.length_unit:
                missing_info.append("BIM length unit was not reported by the IFC parser.")
            if not bm.area_unit:
                missing_info.append("BIM area unit was not reported by the IFC parser.")
            if not bm.volume_unit:
                missing_info.append("BIM volume unit was not reported by the IFC parser.")

            for w in bm.parse_warnings_json or []:
                warnings.append(f"IFC parse warning: {w}")

            doc["sections"].append(
                {
                    "heading": "Active BIM Model Metadata",
                    "kind": "kv",
                    "rows": [
                        ["BIM Model ID", str(bm.id)],
                        ["IFC Schema", bm.ifc_schema],
                        ["Parser Engine", bm.parser_engine],
                        ["Source Filename", art.original_filename if art else "Unknown"],
                        ["Artifact SHA-256", art.sha256 if art else "Unknown"],
                        ["Data Origin", art.data_origin.value if art else "Unknown"],
                        ["Reported Element Count", str(bm.element_count)],
                        ["Persisted Element Versions (Rev)", str(len(ev_rows))],
                        ["Length / Area / Volume Units", f"{bm.length_unit or 'N/A'} / {bm.area_unit or 'N/A'} / {bm.volume_unit or 'N/A'}"],
                        ["Parse Warnings Count", str(len(bm.parse_warnings_json or []))],
                        ["Created At", _iso(bm.created_at)],
                    ],
                }
            )

            cat_counts: Counter[tuple[str, str]] = Counter()
            storey_counts: Counter[str] = Counter()
            origin_counts: Counter[str] = Counter()
            for ev, el in ev_rows:
                cat_counts[(el.category, el.ifc_class)] += 1
                storey_counts[ev.storey_name or "Unassigned"] += 1
                origin_counts[ev.data_origin.value] += 1
                if ev.data_origin == DataOrigin.SYNTHETIC_DEMO:
                    demo_reasons.append("One or more element versions in this revision are tagged SYNTHETIC_DEMO.")

            doc["sections"].append(
                {
                    "heading": "Element Breakdown by Category & IFC Class",
                    "kind": "table",
                    "columns": ["Category", "IFC Class", "Count"],
                    "rows": [[cat, cls, str(cnt)] for (cat, cls), cnt in sorted(cat_counts.items())],
                }
            )
            doc["sections"].append(
                {
                    "heading": "Element Breakdown by Building Storey",
                    "kind": "table",
                    "columns": ["Storey", "Element Count"],
                    "rows": [[st, str(cnt)] for st, cnt in sorted(storey_counts.items())],
                }
            )
            doc["sections"].append(
                {
                    "heading": "Element Data Origin Summary",
                    "kind": "table",
                    "columns": ["Data Origin", "Element Count"],
                    "rows": [[orig, str(cnt)] for orig, cnt in sorted(origin_counts.items())],
                }
            )
            if bm.parse_warnings_json:
                doc["sections"].append(
                    {
                        "heading": "IFC Parser Warnings",
                        "kind": "bullets",
                        "items": [str(w) for w in bm.parse_warnings_json],
                    }
                )
            if bm.spatial_tree_json:
                sp_items = [
                    f"{k}: {_fmt_val(v)}" for k, v in list(bm.spatial_tree_json.items())[:15]
                ]
                doc["sections"].append(
                    {
                        "heading": "Spatial Hierarchy Summary",
                        "kind": "bullets",
                        "items": sp_items,
                    }
                )
            validation_overall = "PARSED_WITH_WARNINGS" if bm.parse_warnings_json else "PARSED_NO_WARNINGS"
            if art and art.data_origin == DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED:
                val_notes.append("Conceptual parametric IFC generator output — verify geometry and properties before downstream engineering use.")

        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )

    # ------------------------------------------------------------------
    # 3. IFC ELEMENT INVENTORY
    # ------------------------------------------------------------------
    elif rt == ReportType.IFC_ELEMENT_INVENTORY:
        bm = db.scalar(
            select(BimModel)
            .where(BimModel.project_id == project.id, BimModel.revision_id == revision.id)
            .order_by(desc(BimModel.created_at))
            .limit(1)
        )
        rows = db.execute(
            select(ElementVersion, Element, ElementExternalRef.external_key)
            .join(Element, Element.id == ElementVersion.element_id)
            .outerjoin(
                ElementExternalRef,
                (ElementExternalRef.element_id == Element.id)
                & (ElementExternalRef.project_id == project.id)
                & (ElementExternalRef.system == "IFC_GLOBAL_ID"),
            )
            .where(ElementVersion.revision_id == revision.id)
            .order_by(Element.category, ElementVersion.storey_name, ElementVersion.name)
        ).all()

        if bm:
            art = db.get(Artifact, bm.artifact_id)
            if art:
                if art.data_origin == DataOrigin.SYNTHETIC_DEMO:
                    demo_reasons.append(f"Source IFC artifact '{art.original_filename}' is SYNTHETIC_DEMO.")
                data_sources.append(
                    {
                        "module": "bim",
                        "source_type": "IFC Model",
                        "reference": f"{art.original_filename} ({bm.ifc_schema})",
                        "origin": art.data_origin.value,
                        "note": f"Parser: {bm.parser_engine}",
                    }
                )
            units.append(
                {"domain": "BIM Coordinates/Length", "quantity": "Model Length", "unit": bm.length_unit or "Not reported", "note": bm.ifc_schema}
            )
        else:
            missing_info.append(f"No BIM model metadata found for Rev {revision.rev_number}.")

        if not rows:
            missing_info.append(f"No IFC elements found in Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "Element Inventory",
                    "kind": "note",
                    "text": f"No persisted element versions exist for Rev {revision.rev_number}.",
                }
            )
            validation_overall = "NO_DATA"
        else:
            missing_mat = sum(1 for ev, _, _ in rows if not ev.material_name)
            missing_gid = sum(1 for _, _, gid in rows if not gid)
            missing_storey = sum(1 for ev, _, _ in rows if not ev.storey_name)
            if missing_mat:
                missing_info.append(f"{missing_mat} of {len(rows)} elements are missing material assignments.")
            if missing_gid:
                missing_info.append(f"{missing_gid} of {len(rows)} elements are missing IFC GlobalId mappings.")
            if missing_storey:
                missing_info.append(f"{missing_storey} of {len(rows)} elements have no assigned storey.")
            for ev, _, _ in rows:
                if ev.data_origin == DataOrigin.SYNTHETIC_DEMO:
                    demo_reasons.append("One or more elements in the inventory are tagged SYNTHETIC_DEMO.")
                    break

            doc["sections"].append(
                {
                    "heading": "Inventory Summary",
                    "kind": "kv",
                    "rows": [
                        ["Total Elements", str(len(rows))],
                        ["Missing Material Name", str(missing_mat)],
                        ["Missing IFC GlobalId", str(missing_gid)],
                        ["Missing Storey Assignment", str(missing_storey)],
                    ],
                }
            )
            doc["sections"].append(
                {
                    "heading": "Element Register",
                    "kind": "table",
                    "columns": [
                        "Element ID",
                        "IFC GlobalId",
                        "IFC Class",
                        "Category",
                        "Name",
                        "Storey",
                        "Material",
                        "Change",
                        "Data Origin",
                        "Validation Status",
                    ],
                    "rows": [
                        [
                            str(ev.element_id)[:13] + "...",
                            gid or "MISSING",
                            el.ifc_class,
                            el.category,
                            ev.name or "Unnamed",
                            ev.storey_name or "Unassigned",
                            ev.material_name or "Not specified",
                            ev.change_type.value,
                            ev.data_origin.value,
                            ev.validation_status.value,
                        ]
                        for ev, el, gid in rows
                    ],
                }
            )
            validation_overall = "INVENTORY_COMPLETE" if missing_mat == 0 and missing_gid == 0 else "INVENTORY_WITH_MISSING_FIELDS"

        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )

    # ------------------------------------------------------------------
    # 4. QUANTITY TAKE-OFF
    # ------------------------------------------------------------------
    elif rt == ReportType.QUANTITY_TAKEOFF:
        snap: QtoSnapshot | None = None
        if payload.qto_snapshot_id:
            snap = db.get(QtoSnapshot, payload.qto_snapshot_id)
            if snap is None or snap.project_id != project.id:
                raise CivilAIError(status_code=404, error_code="QTO_SNAPSHOT_NOT_FOUND", message="QTO snapshot not found in this project.")
        else:
            snap = db.scalar(
                select(QtoSnapshot)
                .where(QtoSnapshot.project_id == project.id, QtoSnapshot.revision_id == revision.id)
                .order_by(desc(QtoSnapshot.created_at))
                .limit(1)
            )
        if snap is None:
            missing_info.append(f"No QTO snapshot extracted for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "Quantity Take-Off Status",
                    "kind": "note",
                    "text": f"No QTO snapshot exists for Rev {revision.rev_number}. Run QTO extraction first.",
                }
            )
            validation_overall = "NO_DATA"
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, [], demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
        else:
            lines = list(
                db.scalars(
                    select(QtoLine)
                    .where(QtoLine.snapshot_id == snap.id)
                    .order_by(QtoLine.category, QtoLine.storey_name, QtoLine.metric_name)
                ).all()
            )
            if snap.calc_run_id:
                cr = db.get(CalcRun, snap.calc_run_id)
                if cr:
                    runs.append(cr)

            source_counts: Counter[str] = Counter()
            method_counts: Counter[str] = Counter()
            unit_set: set[tuple[str, str]] = set()
            rollup: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: Decimal("0"))
            for ln in lines:
                source_counts[ln.source.value] += 1
                method_counts[ln.calculation_method] += 1
                unit_set.add((ln.metric_name, ln.unit))
                rollup[(ln.category, ln.metric_name, ln.unit)] += Decimal(str(ln.quantity))

            data_sources.append(
                {
                    "module": "qto_cost",
                    "source_type": "QTO Snapshot",
                    "reference": f"snapshot {snap.id}",
                    "origin": ", ".join(sorted(source_counts.keys())) or "EMPTY",
                    "note": f"{len(lines)} deduplicated lines; methods: {', '.join(sorted(method_counts.keys())) or 'N/A'}",
                }
            )
            for metric, u in sorted(unit_set):
                units.append({"domain": "QTO", "quantity": metric, "unit": u, "note": "Extracted snapshot unit"})

            if not lines:
                missing_info.append("QTO snapshot contains zero quantity lines.")
            if source_counts.get("GEOMETRY_DERIVED", 0) > 0:
                val_notes.append(
                    "Includes GEOMETRY_DERIVED quantities computed from bounding/solid geometry — verify against author Qto property sets."
                )

            doc["sections"].append(
                {
                    "heading": "QTO Snapshot Summary",
                    "kind": "kv",
                    "rows": [
                        ["Snapshot ID", str(snap.id)],
                        ["BIM Model ID", str(snap.bim_model_id) if snap.bim_model_id else "Not linked"],
                        ["Validation Status", snap.validation_status.value],
                        ["Total Quantity Lines", str(len(lines))],
                        ["Source Breakdown", ", ".join(f"{k}: {v}" for k, v in sorted(source_counts.items())) or "None"],
                        ["Created At", _iso(snap.created_at)],
                    ],
                }
            )
            doc["sections"].append(
                {
                    "heading": "Category & Metric Rollup",
                    "kind": "table",
                    "columns": ["Category", "Metric", "Total Quantity", "Unit"],
                    "rows": [
                        [cat, metric, _fmt_val(qty), u]
                        for (cat, metric, u), qty in sorted(rollup.items())
                    ],
                }
            )
            doc["sections"].append(
                {
                    "heading": "Detailed Quantity Take-Off Register",
                    "kind": "table",
                    "columns": [
                        "Category",
                        "IFC Class",
                        "IFC GlobalId",
                        "Element Name",
                        "Storey",
                        "Metric",
                        "Quantity",
                        "Unit",
                        "Source",
                        "Calculation Method",
                    ],
                    "rows": [
                        [
                            ln.category,
                            ln.ifc_class or "—",
                            ln.ifc_global_id or "—",
                            ln.element_name or "Unnamed",
                            ln.storey_name or "Unassigned",
                            ln.metric_name,
                            _fmt_val(ln.quantity),
                            ln.unit,
                            ln.source.value,
                            ln.calculation_method,
                        ]
                        for ln in lines
                    ],
                }
            )
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
            validation_overall = snap.validation_status.value

    # ------------------------------------------------------------------
    # 5. COST ESTIMATE
    # ------------------------------------------------------------------
    elif rt == ReportType.COST_ESTIMATE:
        est: CostEstimate | None = None
        if payload.cost_estimate_id:
            est = db.get(CostEstimate, payload.cost_estimate_id)
            if est is None or est.project_id != project.id:
                raise CivilAIError(status_code=404, error_code="COST_ESTIMATE_NOT_FOUND", message="Cost estimate not found in this project.")
        else:
            est = db.scalar(
                select(CostEstimate)
                .where(CostEstimate.project_id == project.id, CostEstimate.revision_id == revision.id)
                .order_by(desc(CostEstimate.created_at))
                .limit(1)
            )
        if est is None:
            missing_info.append(f"No cost estimate exists for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "Cost Estimate Status",
                    "kind": "note",
                    "text": f"No cost estimate has been computed for Rev {revision.rev_number}. Create a user-supplied rate catalog and run estimation first.",
                }
            )
            validation_overall = "NO_DATA"
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, [], demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
        else:
            catalog = db.get(CostCatalog, est.catalog_id)
            est_lines = list(
                db.execute(
                    select(CostEstimateLine, QtoLine, CostCatalogItem)
                    .join(QtoLine, QtoLine.id == CostEstimateLine.qto_line_id)
                    .outerjoin(CostCatalogItem, CostCatalogItem.id == CostEstimateLine.cost_item_id)
                    .where(CostEstimateLine.estimate_id == est.id)
                    .order_by(QtoLine.category, QtoLine.element_name)
                ).all()
            )
            if est.calc_run_id:
                cr = db.get(CalcRun, est.calc_run_id)
                if cr:
                    runs.append(cr)

            priced_count = sum(1 for eln, _, _ in est_lines if eln.pricing_status == "PRICED")
            unpriced_count = sum(1 for eln, _, _ in est_lines if eln.pricing_status == "UNPRICED")
            mismatch_count = sum(1 for eln, _, _ in est_lines if eln.pricing_status == "UNIT_MISMATCH")

            warnings.append(
                est.report_disclaimer
                or "INDICATIVE INTERNAL ESTIMATE ONLY — NOT a contractor quotation or certified BOQ."
            )
            if unpriced_count > 0:
                missing_info.append(f"{unpriced_count} BOQ line(s) are UNPRICED (missing matching rate; NOT defaulted to zero).")
            if mismatch_count > 0:
                missing_info.append(f"{mismatch_count} BOQ line(s) have UNIT_MISMATCH between QTO unit and rate catalog unit.")

            data_sources.append(
                {
                    "module": "qto_cost",
                    "source_type": "Cost Rate Catalog",
                    "reference": f"{catalog.name} v{catalog.version_number}" if catalog else str(est.catalog_id),
                    "origin": catalog.source_reference if catalog else "UNKNOWN",
                    "note": f"Currency: {est.currency}; Effective date: {_iso(catalog.effective_date) if catalog else 'Unknown'}",
                }
            )
            units.append({"domain": "Cost Estimate", "quantity": "Monetary Subtotal", "unit": est.currency, "note": "Excludes unpriced/mismatched lines"})

            doc["sections"].append(
                {
                    "heading": "Indicative Cost Estimate Summary",
                    "kind": "kv",
                    "rows": [
                        ["Estimate ID", str(est.id)],
                        ["Classification", "INDICATIVE INTERNAL ESTIMATE (NOT a certified BOQ or quotation)"],
                        ["Rate Catalog", f"{catalog.name} v{catalog.version_number}" if catalog else str(est.catalog_id)],
                        ["Rate Source Reference", catalog.source_reference if catalog else "Unknown"],
                        ["Rate Effective Date", _iso(catalog.effective_date) if catalog else "Unknown"],
                        ["Currency", est.currency],
                        ["Priced Subtotal (excl. missing/mismatch)", f"{est.currency} {Decimal(str(est.total_priced_amount)):,.2f}"],
                        ["Priced Lines", str(priced_count)],
                        ["Unpriced Lines (NOT defaulted to 0)", str(unpriced_count)],
                        ["Unit Mismatch Lines", str(mismatch_count)],
                        ["Validation Status", est.validation_status.value],
                    ],
                }
            )
            doc["sections"].append(
                {
                    "heading": "BOQ Line Items",
                    "kind": "table",
                    "columns": [
                        "Pricing Status",
                        "Category",
                        "Element / Metric",
                        "Qty & QTO Unit",
                        "QTO Source",
                        "Cost Code",
                        "Rate & Unit",
                        f"Line Total ({est.currency})",
                        "Note",
                    ],
                    "rows": [
                        [
                            eln.pricing_status,
                            ql.category,
                            f"{ql.element_name or ql.ifc_global_id or 'Element'} ({ql.metric_name})",
                            f"{_fmt_val(eln.quantity)} {eln.qto_unit or ql.unit}",
                            ql.source.value,
                            ci.cost_code if ci else "MISSING",
                            f"{_fmt_val(eln.unit_rate)} / {eln.catalog_unit or ''}" if eln.unit_rate is not None else "UNPRICED",
                            f"{Decimal(str(eln.line_total)):,.2f}" if eln.line_total is not None else "—",
                            eln.note or "—",
                        ]
                        for eln, ql, ci in est_lines
                    ],
                }
            )
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
            validation_overall = est.validation_status.value

    # ------------------------------------------------------------------
    # 6. STRUCTURAL CALCULATION RECORD
    # ------------------------------------------------------------------
    elif rt == ReportType.STRUCTURAL_CALCULATION_RECORD:
        if payload.calc_run_id:
            single = db.get(CalcRun, payload.calc_run_id)
            if single is None or single.project_id != project.id or single.module.value != "structural":
                raise CivilAIError(
                    status_code=404,
                    error_code="CALC_RUN_NOT_FOUND",
                    message="Structural calculation run not found in this project.",
                )
            runs = [single]
        else:
            runs = list(
                db.scalars(
                    select(CalcRun)
                    .where(
                        CalcRun.project_id == project.id,
                        CalcRun.revision_id == revision.id,
                        CalcRun.module == ModuleName.STRUCTURAL,
                    )
                    .order_by(desc(CalcRun.executed_at))
                ).all()
            )
        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )
        if not runs:
            missing_info.append(f"No structural calculation runs recorded for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "Structural Calculation Record",
                    "kind": "note",
                    "text": "No structural calculations have been executed for this revision. OpenSeesPy 3D FEA and code-capacity design modules are not configured.",
                }
            )
            validation_overall = "NO_DATA"
        else:
            doc["sections"].append(_calc_method_table_section(methods))
            for m in methods:
                run: CalcRun = m["run"]
                data_sources.append(
                    {
                        "module": "structural",
                        "source_type": "CalculationRun",
                        "reference": f"{run.id} ({run.method_name} v{run.method_version})",
                        "origin": DataOrigin.SYNTHETIC_DEMO.value if run.is_synthetic_demo else DataOrigin.USER_MANUAL_INPUT.value,
                        "note": f"Engine: {run.software_engine}; Hash: {run.inputs_hash[:16]}...",
                    }
                )
                for k, v in (run.inputs_json or {}).items():
                    if isinstance(v, dict) and v.get("unit"):
                        units.append({"domain": f"Structural Input ({run.method_name})", "quantity": k, "unit": str(v["unit"]), "note": str(v.get("source") or "")})
                for k, v in (run.outputs_json or {}).items():
                    if isinstance(v, dict) and v.get("unit"):
                        units.append({"domain": f"Structural Output ({run.method_name})", "quantity": k, "unit": str(v["unit"]), "note": str(v.get("formula_note") or "")})

                linked_ids = list(
                    db.scalars(select(CalcRunElement.element_id).where(CalcRunElement.calc_run_id == run.id)).all()
                )
                doc["sections"].append(
                    {
                        "heading": f"Calculation Run Detail: {run.method_name} ({str(run.id)[:8]})",
                        "kind": "kv",
                        "rows": [
                            ["Calc Run ID", str(run.id)],
                            ["Method & Version", f"{run.method_name} v{run.method_version}"],
                            ["Software Engine", run.software_engine],
                            ["Standard Reference", run.standard_ref or "None (no code design check performed)"],
                            ["Safety Critical", "YES" if run.is_safety_critical else "NO"],
                            ["Synthetic / Demo Data", "YES — DEMONSTRATION ONLY" if run.is_synthetic_demo else "NO"],
                            ["Stored Validation Status", run.validation_status.value],
                            ["Verified Review Status", m["review_classification"]],
                            ["Approval Verification Detail", m["review_detail"]],
                            ["Authorized Approver", m["approved_by"]],
                            ["Approver License Ref", m["license_ref"] or "Not recorded"],
                            ["Inputs SHA-256", run.inputs_hash],
                            ["Linked BIM Elements", ", ".join(str(x) for x in linked_ids) if linked_ids else "None linked"],
                            ["Executed By / At", f"{m['executed_by']} at {m['executed_at']}"],
                        ],
                    }
                )
                input_rows = [
                    [
                        k,
                        _fmt_val(v.get("value") if isinstance(v, dict) else v),
                        str(v.get("unit") or "—") if isinstance(v, dict) else "—",
                        str(v.get("source") or "—") if isinstance(v, dict) else "—",
                        _fmt_val(v.get("verified_by_user")) if isinstance(v, dict) and "verified_by_user" in v else "—",
                    ]
                    for k, v in sorted((run.inputs_json or {}).items())
                ]
                if input_rows:
                    doc["sections"].append(
                        {
                            "heading": f"Inputs — {str(run.id)[:8]}",
                            "kind": "table",
                            "columns": ["Parameter", "Value", "Unit", "Source", "Verified by User"],
                            "rows": input_rows,
                        }
                    )
                output_rows = [
                    [
                        k,
                        _fmt_val(v.get("value") if isinstance(v, dict) else v),
                        str(v.get("unit") or "—") if isinstance(v, dict) else "—",
                        str(v.get("formula_note") or "—") if isinstance(v, dict) else "—",
                    ]
                    for k, v in sorted((run.outputs_json or {}).items())
                ]
                if output_rows:
                    doc["sections"].append(
                        {
                            "heading": f"Outputs — {str(run.id)[:8]}",
                            "kind": "table",
                            "columns": ["Output", "Value", "Unit", "Formula / Method Note"],
                            "rows": output_rows,
                        }
                    )
                if run.assumptions_json:
                    doc["sections"].append(
                        {"heading": f"Assumptions — {str(run.id)[:8]}", "kind": "bullets", "items": list(run.assumptions_json)}
                    )
                if run.limitations_json:
                    doc["sections"].append(
                        {"heading": f"Limitations — {str(run.id)[:8]}", "kind": "bullets", "items": list(run.limitations_json)}
                    )
                for w in run.warnings_json or []:
                    warnings.append(f"[{w.get('code', 'WARN')}] {w.get('message', str(w))}")
            validation_overall = review_summary["overall_review_status"]

    # ------------------------------------------------------------------
    # 7. GIS SITE SUMMARY
    # ------------------------------------------------------------------
    elif rt == ReportType.GIS_SITE_SUMMARY:
        parcels = list(
            db.scalars(
                select(GisParcel).where(GisParcel.project_id == project.id, GisParcel.revision_id == revision.id)
            ).all()
        )
        footprints = list(
            db.scalars(
                select(GisFootprint).where(GisFootprint.project_id == project.id, GisFootprint.revision_id == revision.id)
            ).all()
        )
        run_ids = list(
            dict.fromkeys(
                [p.calc_run_id for p in parcels if p.calc_run_id]
                + [f.calc_run_id for f in footprints if f.calc_run_id]
            )
        )
        runs = list(db.scalars(select(CalcRun).where(CalcRun.id.in_(run_ids))).all()) if run_ids else []
        if not parcels:
            missing_info.append(f"No GIS site parcels imported for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "GIS Site Status",
                    "kind": "note",
                    "text": f"No GIS site parcels or building footprints exist for Rev {revision.rev_number}.",
                }
            )
            validation_overall = "NO_DATA"
        else:
            for p in parcels:
                if p.data_origin == DataOrigin.SYNTHETIC_DEMO:
                    demo_reasons.append(f"GIS parcel '{p.name}' is marked SYNTHETIC_DEMO.")
                data_sources.append(
                    {
                        "module": "gis",
                        "source_type": "GIS Parcel",
                        "reference": f"{p.name} (source EPSG:{p.source_epsg})",
                        "origin": p.data_origin.value,
                        "note": f"Projected CRS: EPSG:{p.projected_epsg}" if p.projected_epsg else "Not projected",
                    }
                )
                if not p.projected_epsg:
                    missing_info.append(f"GIS parcel '{p.name}' has no confirmed projected metric CRS (EPSG).")
                if not p.setback_rules_json:
                    missing_info.append(f"GIS parcel '{p.name}' has no user-supplied setback rules recorded.")
            units.extend(
                [
                    {"domain": "GIS Area", "quantity": "Parcel Area", "unit": "m^2", "note": "Projected metric CRS"},
                    {"domain": "GIS Length", "quantity": "Perimeter / Clearance", "unit": "m", "note": "Projected metric CRS"},
                ]
            )
            doc["sections"].append(
                {
                    "heading": "Site Parcels",
                    "kind": "table",
                    "columns": ["Parcel Name", "Source EPSG", "Projected EPSG", "Area (m^2)", "Perimeter (m)", "Setback Rules", "Origin"],
                    "rows": [
                        [
                            p.name,
                            f"EPSG:{p.source_epsg}",
                            f"EPSG:{p.projected_epsg}" if p.projected_epsg else "NOT SET",
                            _fmt_val(p.area_m2),
                            _fmt_val(p.perimeter_m),
                            _fmt_val(p.setback_rules_json) if p.setback_rules_json else "Not provided",
                            p.data_origin.value,
                        ]
                        for p in parcels
                    ],
                }
            )
            if footprints:
                doc["sections"].append(
                    {
                        "heading": "Building Footprints & Setback Compliance",
                        "kind": "table",
                        "columns": ["Footprint Name", "Source EPSG", "Min Clearance (m)", "Within Parcel", "Within Setbacks", "Calc Run ID"],
                        "rows": [
                            [
                                f.name,
                                f"EPSG:{f.source_epsg}",
                                _fmt_val(f.min_clearance_m),
                                _fmt_val(f.is_within_parcel),
                                _fmt_val(f.is_within_setbacks),
                                str(f.calc_run_id)[:8] + "..." if f.calc_run_id else "Not checked",
                            ]
                            for f in footprints
                        ],
                    }
                )
            else:
                missing_info.append("No building footprints checked against the imported parcel.")
            warnings.append("External seismic/flood/soil hazard APIs are NOT configured in CivilAI.")
            validation_overall = "SITE_CHECKED" if footprints else "PARCEL_IMPORTED_NO_FOOTPRINT_CHECK"

        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )
        doc["sections"].append(_calc_method_table_section(methods))

    # ------------------------------------------------------------------
    # 8. CONSTRUCTION SCHEDULE
    # ------------------------------------------------------------------
    elif rt == ReportType.CONSTRUCTION_SCHEDULE:
        sched: ScheduleVersion | None = None
        if payload.schedule_id:
            sched = db.get(ScheduleVersion, payload.schedule_id)
            if sched is None or sched.project_id != project.id:
                raise CivilAIError(status_code=404, error_code="SCHEDULE_NOT_FOUND", message="Schedule not found in this project.")
        else:
            sched = db.scalar(
                select(ScheduleVersion)
                .where(ScheduleVersion.project_id == project.id, ScheduleVersion.revision_id == revision.id)
                .order_by(desc(ScheduleVersion.created_at))
                .limit(1)
            )
        if sched is None:
            missing_info.append(f"No construction schedule exists for Rev {revision.rev_number}.")
            doc["sections"].append(
                {
                    "heading": "Construction Schedule Status",
                    "kind": "note",
                    "text": f"No construction schedule has been created for Rev {revision.rev_number}.",
                }
            )
            validation_overall = "NO_DATA"
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, [], demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
        else:
            if sched.is_demo_data:
                demo_reasons.append(f"Schedule '{sched.name}' is explicitly flagged is_demo_data=true (demonstration sequence).")
            tasks = list(
                db.scalars(
                    select(ScheduleTask)
                    .where(ScheduleTask.schedule_version_id == sched.id)
                    .order_by(ScheduleTask.wbs_code, ScheduleTask.name)
                ).all()
            )
            deps = list(
                db.scalars(
                    select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == sched.id)
                ).all()
            )
            task_ids = [t.id for t in tasks]
            links = (
                list(
                    db.scalars(
                        select(ScheduleTaskElement).where(ScheduleTaskElement.task_id.in_(task_ids))
                    ).all()
                )
                if task_ids
                else []
            )
            link_counts: Counter[uuid.UUID] = Counter(lk.task_id for lk in links)
            orphaned_links = sum(1 for lk in links if lk.link_status != "ACTIVE")
            if orphaned_links:
                warnings.append(f"{orphaned_links} 4D task-to-element link(s) are not ACTIVE (e.g., ORPHANED_4D_LINK).")
            missing_dur = sum(1 for t in tasks if not t.is_milestone and t.duration_days is None)
            if missing_dur:
                missing_info.append(f"{missing_dur} non-milestone task(s) are missing duration_days.")
            unlinked_tasks = sum(1 for t in tasks if link_counts[t.id] == 0)
            if unlinked_tasks and tasks:
                missing_info.append(f"{unlinked_tasks} of {len(tasks)} task(s) have no linked 4D IFC elements.")
            for t in tasks:
                if t.data_origin == "SYNTHETIC_DEMO":
                    demo_reasons.append("One or more schedule tasks have data_origin=SYNTHETIC_DEMO.")
                    break
            if sched.calc_run_id:
                cr = db.get(CalcRun, sched.calc_run_id)
                if cr:
                    runs.append(cr)

            data_sources.append(
                {
                    "module": "schedule_4d",
                    "source_type": "ScheduleVersion",
                    "reference": f"{sched.name} ({sched.id})",
                    "origin": "SYNTHETIC_DEMO" if sched.is_demo_data else "USER_MANUAL_INPUT",
                    "note": f"Solver: {sched.solver_engine or 'Not yet run'}; Approval: {sched.approval_status}",
                }
            )
            units.extend(
                [
                    {"domain": "Schedule Duration", "quantity": "Task Duration / Float", "unit": "days", "note": sched.calendar_type},
                    {"domain": "Schedule Dates", "quantity": "Start / Finish", "unit": "ISO-8601 date", "note": "Working calendar"},
                ]
            )
            doc["sections"].append(
                {
                    "heading": "Schedule Metadata",
                    "kind": "kv",
                    "rows": [
                        ["Schedule ID", str(sched.id)],
                        ["Name", sched.name],
                        ["Start Date", _iso(sched.start_date)],
                        ["Calendar Type", sched.calendar_type],
                        ["Approval Status", sched.approval_status],
                        ["Demonstration Data", "YES — SAMPLE DATA" if sched.is_demo_data else "NO"],
                        ["Solver Engine", sched.solver_engine or "Not yet run"],
                        ["Validation Status", sched.validation_status.value],
                        ["Tasks / Dependencies", f"{len(tasks)} / {len(deps)}"],
                        ["4D Linked Elements", f"{len(links)} ({orphaned_links} non-active)"],
                    ],
                }
            )
            wbs_by_id = {t.id: t.wbs_code for t in tasks}
            doc["sections"].append(
                {
                    "heading": "Activities & CPM Schedule",
                    "kind": "table",
                    "columns": [
                        "WBS",
                        "Activity Name",
                        "Type",
                        "Duration (d)",
                        "ES / EF",
                        "Total Float (d)",
                        "Critical",
                        "Planned Start",
                        "Planned Finish",
                        "4D Links",
                        "Origin",
                    ],
                    "rows": [
                        [
                            t.wbs_code,
                            t.name,
                            "Milestone" if t.is_milestone else "Task",
                            _fmt_val(t.duration_days),
                            f"{t.early_start_day} / {t.early_finish_day}" if t.early_start_day is not None else "Not computed",
                            _fmt_val(t.total_float_days),
                            "YES" if t.is_critical else ("NO" if t.is_critical is False else "—"),
                            _iso(t.planned_start_date or t.manual_start_date),
                            _iso(t.planned_finish_date or t.manual_finish_date),
                            str(link_counts[t.id]),
                            t.data_origin,
                        ]
                        for t in tasks
                    ],
                }
            )
            if deps:
                doc["sections"].append(
                    {
                        "heading": "Logic Dependencies",
                        "kind": "table",
                        "columns": ["Predecessor WBS", "Successor WBS", "Type", "Lag (d)"],
                        "rows": [
                            [
                                wbs_by_id.get(d.predecessor_task_id, str(d.predecessor_task_id)[:8]),
                                wbs_by_id.get(d.successor_task_id, str(d.successor_task_id)[:8]),
                                d.dep_type,
                                str(d.lag_days),
                            ]
                            for d in deps
                        ],
                    }
                )
            warnings.append("Oracle Primavera P6 direct integration is NOT supported or tested.")
            methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
                db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
            )
            validation_overall = sched.validation_status.value

    # ------------------------------------------------------------------
    # 9. REVISION HISTORY
    # ------------------------------------------------------------------
    elif rt == ReportType.REVISION_HISTORY:
        revs = list(
            db.scalars(
                select(ProjectRevision)
                .where(ProjectRevision.project_id == project.id)
                .order_by(ProjectRevision.rev_number)
            ).all()
        )
        changes = list(
            db.scalars(
                select(ElementChangeEvent)
                .where(ElementChangeEvent.project_id == project.id)
                .order_by(desc(ElementChangeEvent.created_at))
                .limit(200)
            ).all()
        )
        impacts = list(
            db.scalars(
                select(ChangeImpactRecord)
                .where(ChangeImpactRecord.project_id == project.id)
                .order_by(desc(ChangeImpactRecord.created_at))
                .limit(200)
            ).all()
        )
        audits = list(
            db.scalars(
                select(AuditEvent)
                .where(AuditEvent.project_id == project.id)
                .order_by(desc(AuditEvent.created_at))
                .limit(100)
            ).all()
        )
        rev_num_map = {r.id: f"Rev {r.rev_number}" for r in revs}

        data_sources.append(
            {
                "module": "coordination",
                "source_type": "Revision & Coordination Ledger",
                "reference": f"project {project.project_code}",
                "origin": "PostgreSQL append-only history",
                "note": f"{len(revs)} revisions, {len(changes)} change events, {len(impacts)} impact records",
            }
        )
        units.append({"domain": "Timestamps", "quantity": "Revision / Event Time", "unit": "UTC ISO-8601", "note": "Server clock"})

        if len(revs) <= 1:
            missing_info.append("Only one revision exists; no inter-revision comparison history yet.")

        doc["sections"].append(
            {
                "heading": "Project Revision Lineage",
                "kind": "table",
                "columns": ["Rev #", "Label", "Status", "Locked", "Parent Rev", "Change Summary", "Created At"],
                "rows": [
                    [
                        f"Rev {r.rev_number}",
                        r.label,
                        r.status.value,
                        "Yes" if r.is_locked else "No",
                        rev_num_map.get(r.parent_revision_id, "None") if r.parent_revision_id else "None",
                        r.change_summary or "—",
                        _iso(r.created_at),
                    ]
                    for r in revs
                ],
            }
        )
        if changes:
            doc["sections"].append(
                {
                    "heading": "Element Change Events (Up to 200 Latest)",
                    "kind": "table",
                    "columns": ["From → To", "IFC Class", "GlobalId / Name", "Change Type", "Geom?", "Props?", "Changed Fields"],
                    "rows": [
                        [
                            f"{rev_num_map.get(c.previous_revision_id, '—') if c.previous_revision_id else 'New'} → {rev_num_map.get(c.new_revision_id, '?')}",
                            c.ifc_class,
                            c.element_name or c.ifc_global_id or str(c.element_id)[:8],
                            c.change_type.value,
                            "Yes" if c.geometry_changed else "No",
                            "Yes" if c.properties_changed else "No",
                            ", ".join(c.changed_fields_json or []) or "—",
                        ]
                        for c in changes
                    ],
                }
            )
        else:
            doc["sections"].append(
                {"heading": "Element Change Events", "kind": "note", "text": "No element-level change events recorded yet."}
            )
        if impacts:
            doc["sections"].append(
                {
                    "heading": "Cross-Module Change Impact Records",
                    "kind": "table",
                    "columns": ["To Rev", "Affected Module", "Entity Type", "Reason Code", "Recalc Status", "Review Status", "Message"],
                    "rows": [
                        [
                            rev_num_map.get(i.new_revision_id, "?"),
                            i.affected_module.value,
                            i.affected_entity_type,
                            i.reason_code,
                            i.recalculation_status,
                            i.review_status,
                            i.reason_message,
                        ]
                        for i in impacts
                    ],
                }
            )
        doc["sections"].append(
            {
                "heading": "Recent Audit Trail Excerpt (Up to 100 Latest)",
                "kind": "table",
                "columns": ["Timestamp (UTC)", "Module", "Action", "Actor Role", "Entity Type", "Entity ID"],
                "rows": [
                    [
                        _iso(a.created_at),
                        a.module.value,
                        a.action,
                        a.actor_role,
                        a.entity_type,
                        str(a.entity_id)[:13] + "..." if a.entity_id else "—",
                    ]
                    for a in audits
                ],
            }
        )
        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, [], demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )
        validation_overall = "HISTORY_RECORDED"

    # ------------------------------------------------------------------
    # 10. VALIDATION & APPROVAL STATUS
    # ------------------------------------------------------------------
    else:  # ReportType.VALIDATION_APPROVAL_STATUS
        runs = list(
            db.scalars(
                select(CalcRun)
                .where(CalcRun.project_id == project.id)
                .order_by(desc(CalcRun.executed_at))
            ).all()
        )
        approvals = list(
            db.scalars(
                select(ApprovalRecord)
                .where(ApprovalRecord.project_id == project.id)
                .order_by(desc(ApprovalRecord.decided_at))
            ).all()
        )
        users_map = _load_users_map(db, {a.reviewer_user_id for a in approvals})

        data_sources.append(
            {
                "module": "validation",
                "source_type": "CalcRun & Append-Only ApprovalRecord Ledger",
                "reference": f"project {project.project_code}",
                "origin": "PostgreSQL immutability-enforced tables",
                "note": f"{len(runs)} calculation runs, {len(approvals)} approval records",
            }
        )
        units.append({"domain": "Integrity", "quantity": "Inputs Digest", "unit": "SHA-256 (64 hex chars)", "note": "Cryptographic binding"})

        methods, review_summary, has_unapproved_sc = _summarize_calc_runs(
            db, runs, demo_reasons=demo_reasons, missing_info=missing_info, warnings=warnings
        )
        if not runs:
            missing_info.append("No calculation runs recorded in this project for validation/approval review.")

        doc["sections"].append(
            {
                "heading": "Validation & Approval Gate Summary",
                "kind": "kv",
                "rows": [
                    ["Total Calculation Runs", str(review_summary["total_calc_runs"])],
                    ["Safety-Critical Runs", str(review_summary["safety_critical_runs"])],
                    ["Verified Authorized Approvals (ENGINEER + hash match)", str(review_summary["authorized_approved_count"])],
                    ["Unapproved Safety-Critical Runs", str(review_summary["unapproved_safety_critical_count"])],
                    ["Unverified Approval Claims (Missing/Invalid Record)", str(review_summary["unverified_approval_claim_count"])],
                    ["Stale / Superseded Runs", str(review_summary["stale_count"])],
                    ["Rejected Runs", str(review_summary["rejected_count"])],
                    ["Append-Only Approval Records", str(len(approvals))],
                ],
            }
        )
        doc["sections"].append(_calc_method_table_section(methods))
        if approvals:
            doc["sections"].append(
                {
                    "heading": "Append-Only Engineer Approval Records",
                    "kind": "table",
                    "columns": [
                        "Decision",
                        "Calc Run ID",
                        "Reviewer",
                        "Role",
                        "License Ref",
                        "Reviewed Hash",
                        "Rationale",
                        "Decided At (UTC)",
                    ],
                    "rows": [
                        [
                            a.decision,
                            str(a.calc_run_id)[:13] + "...",
                            users_map[a.reviewer_user_id].full_name if a.reviewer_user_id in users_map else str(a.reviewer_user_id)[:8],
                            a.reviewer_role.value,
                            a.license_ref_snapshot or "Not recorded",
                            a.reviewed_inputs_hash[:16] + "...",
                            a.rationale,
                            _iso(a.decided_at),
                        ]
                        for a in approvals
                    ],
                }
            )
        else:
            doc["sections"].append(
                {
                    "heading": "Append-Only Engineer Approval Records",
                    "kind": "note",
                    "text": "No approval or rejection records have been logged yet.",
                }
            )
        validation_overall = review_summary["overall_review_status"]

    return _finalize_doc(
        doc,
        demo_reasons=demo_reasons,
        missing_info=missing_info,
        warnings=warnings,
        data_sources=data_sources,
        units=units,
        methods=methods,
        review_summary=review_summary,
        contains_unapproved_safety=has_unapproved_sc,
        validation_overall=validation_overall,
        validation_notes=val_notes,
    )
