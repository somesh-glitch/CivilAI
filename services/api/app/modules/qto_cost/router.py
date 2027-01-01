"""FastAPI routes for IfcOpenShell QTO extraction, versioned rate catalogs, estimates, and BOQ reports."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, Literal

import ifcopenshell
import pint
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.bim.models import BimModel
from app.modules.projects.models import (
    Artifact,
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
from app.modules.qto_cost.reports import (
    build_boq_report_payload,
    render_boq_csv,
    render_boq_json,
    render_boq_pdf,
    render_boq_xlsx,
)
from app.modules.qto_cost.schemas import (
    ESTIMATE_DISCLAIMER,
    CostCatalogCreateRequest,
    CostCatalogItemResponse,
    CostCatalogResponse,
    CostCatalogVersionCreateRequest,
    CostEstimateLineItem,
    CostEstimateRequest,
    CostEstimateResponse,
    CostEstimateSummaryItem,
    QtoExtractResponse,
    QtoLineItemResponse,
    QtoMissingFlag,
    QtoOrganizedSummary,
    QtoSnapshotSummaryResponse,
)
from app.modules.qto_cost.service import (
    METHOD_VERSION,
    build_organized_qto_summary,
    convert_decimal_quantity,
    extract_quantities_from_ifc_bytes,
    extract_quantities_with_report,
    normalize_unit_symbol,
    price_qto_lines,
    validate_unit_expression,
)
from app.modules.validation.models import CalcRun
from app.shared.enums import DataOrigin, ModuleName, QtoSource, UserRole, ValidationStatus
from app.shared.envelope import InputValue, compute_inputs_hash
from app.shared.storage import read_artifact_bytes
from app.shared.units import UnitValidationError

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["qto_cost"])


def _ensure_revision(db: Session, project_id: uuid.UUID, revision_id: uuid.UUID) -> ProjectRevision:
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )
    return rev


def _software_engine_tag(*, used_ifc_binary: bool) -> str:
    if used_ifc_binary:
        return f"ifcopenshell=={ifcopenshell.version};pint=={pint.__version__};decimal"
    return f"pint=={pint.__version__};decimal;qto_json_fallback"


def _catalog_to_response(catalog: CostCatalog, items: list[CostCatalogItem]) -> CostCatalogResponse:
    return CostCatalogResponse(
        id=catalog.id,
        project_id=catalog.project_id,
        name=catalog.name,
        version_number=catalog.version_number,
        parent_catalog_id=catalog.parent_catalog_id,
        currency=catalog.currency,
        source_reference=catalog.source_reference,
        effective_date=catalog.effective_date,
        notes=catalog.notes,
        created_by=catalog.created_by,
        created_at=catalog.created_at,
        items=[
            CostCatalogItemResponse(
                id=ci.id,
                catalog_id=ci.catalog_id,
                cost_code=ci.cost_code,
                description=ci.description,
                category=ci.category,
                metric_name=ci.metric_name,
                unit=ci.unit,
                unit_rate=ci.unit_rate,
                currency=catalog.currency,
                rate_source=ci.rate_source or catalog.source_reference,
                effective_date=ci.effective_date or catalog.effective_date,
                notes=ci.notes,
            )
            for ci in items
        ],
    )


def _line_to_response(line: QtoLine, *, rev_number: int | None = None) -> QtoLineItemResponse:
    return QtoLineItemResponse(
        id=line.id,
        snapshot_id=line.snapshot_id,
        project_id=line.project_id,
        revision_id=line.revision_id,
        rev_number=rev_number,
        element_id=line.element_id,
        ifc_global_id=line.ifc_global_id,
        ifc_class=line.ifc_class,
        element_name=line.element_name,
        category=line.category,
        storey_name=line.storey_name,
        metric_name=line.metric_name,
        quantity=line.quantity,
        unit=line.unit,
        source=line.source,
        calculation_method=line.calculation_method,
        source_property_ref=line.source_property_ref,
    )


def _hydrate_estimate_response(
    db: Session,
    *,
    estimate: CostEstimate,
    warnings: list[str] | None = None,
) -> CostEstimateResponse:
    project = db.get(Project, estimate.project_id)
    rev = db.get(ProjectRevision, estimate.revision_id)
    catalog = db.get(CostCatalog, estimate.catalog_id)

    est_lines = db.scalars(
        select(CostEstimateLine).where(CostEstimateLine.estimate_id == estimate.id)
    ).all()
    qto_ids = [el.qto_line_id for el in est_lines]
    qto_by_id: dict[uuid.UUID, QtoLine] = (
        {
            q.id: q
            for q in db.scalars(select(QtoLine).where(QtoLine.id.in_(qto_ids))).all()
        }
        if qto_ids
        else {}
    )
    ci_ids = [el.cost_item_id for el in est_lines if el.cost_item_id is not None]
    ci_by_id: dict[uuid.UUID, CostCatalogItem] = (
        {
            c.id: c
            for c in db.scalars(select(CostCatalogItem).where(CostCatalogItem.id.in_(ci_ids))).all()
        }
        if ci_ids
        else {}
    )

    priced_count = 0
    unpriced_count = 0
    mismatch_count = 0
    response_lines: list[CostEstimateLineItem] = []

    for el in est_lines:
        q = qto_by_id.get(el.qto_line_id)
        ci = ci_by_id.get(el.cost_item_id) if el.cost_item_id else None
        status = el.pricing_status
        if status == "PRICED":
            priced_count += 1
        elif status == "UNIT_MISMATCH":
            mismatch_count += 1
            unpriced_count += 1
        else:
            unpriced_count += 1

        qto_unit = el.qto_unit or (q.unit if q else "")
        cat_unit = el.catalog_unit or (ci.unit if ci else None)
        converted_qty = None
        if status == "PRICED":
            converted_qty = el.quantity
            orig_qty = q.quantity if q else el.quantity
        else:
            orig_qty = q.quantity if q else el.quantity

        response_lines.append(
            CostEstimateLineItem(
                id=el.id,
                qto_line_id=el.qto_line_id,
                element_id=q.element_id if q else None,
                ifc_global_id=q.ifc_global_id if q else None,
                ifc_class=q.ifc_class if q else None,
                element_name=q.element_name if q else None,
                storey_name=q.storey_name if q else None,
                qto_source=q.source.value if q else None,
                calculation_method=q.calculation_method if q else None,
                cost_item_id=el.cost_item_id,
                cost_code=ci.cost_code if ci else None,
                description=ci.description if ci else None,
                category=q.category if q else (ci.category if ci else None),
                metric_name=q.metric_name if q else (ci.metric_name if ci else None),
                quantity=orig_qty,
                qto_unit=qto_unit,
                catalog_unit=cat_unit,
                converted_quantity=converted_qty,
                unit_rate=el.unit_rate,
                rate_source=(
                    (ci.rate_source or (catalog.source_reference if catalog else None))
                    if ci
                    else None
                ),
                effective_date=(
                    (ci.effective_date or (catalog.effective_date if catalog else None))
                    if ci
                    else None
                ),
                line_total=el.line_total,
                pricing_status=status,  # type: ignore[arg-type]
                note=el.note,
            )
        )

    out_warnings = list(warnings or [])
    if not out_warnings:
        unmatched = unpriced_count - mismatch_count
        if unmatched > 0:
            out_warnings.append(
                f"{unmatched} line(s) are UNPRICED and excluded from total_priced_amount (never defaulted to 0)."
            )
        if mismatch_count > 0:
            out_warnings.append(
                f"{mismatch_count} line(s) have UNIT_MISMATCH and are excluded from total_priced_amount."
            )

    return CostEstimateResponse(
        estimate_id=estimate.id,
        project_id=estimate.project_id,
        revision_id=estimate.revision_id,
        rev_number=rev.rev_number if rev else None,
        qto_snapshot_id=estimate.qto_snapshot_id,
        catalog_id=estimate.catalog_id,
        catalog_name=catalog.name if catalog else None,
        catalog_version_number=estimate.catalog_version_number or (catalog.version_number if catalog else None),
        catalog_source_reference=catalog.source_reference if catalog else None,
        catalog_effective_date=catalog.effective_date if catalog else None,
        calc_run_id=estimate.calc_run_id,
        currency=estimate.currency,
        total_priced_amount=estimate.total_priced_amount,
        priced_line_count=priced_count,
        unpriced_line_count=unpriced_count,
        unit_mismatch_count=mismatch_count,
        validation_status=estimate.validation_status,
        report_classification="INDICATIVE_INTERNAL_ESTIMATE",
        disclaimer=estimate.report_disclaimer or ESTIMATE_DISCLAIMER,
        is_synthetic_demo=bool(project.is_synthetic_demo) if project else False,
        lines=response_lines,
        warnings=out_warnings,
        created_at=estimate.created_at,
    )


@router.post("/revisions/{revision_id}/qto/extract", response_model=QtoExtractResponse, status_code=201)
def extract_qto_for_revision(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QtoExtractResponse:
    """Extract deduplicated quantities from actual IFC geometry/properties via IfcOpenShell."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.COORDINATOR, UserRole.OWNER, UserRole.ENGINEER},
    )
    revision = _ensure_revision(db, project_id, revision_id)

    bim_model = db.scalar(
        select(BimModel)
        .where(BimModel.project_id == project_id, BimModel.revision_id == revision_id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )

    rows = db.execute(
        select(ElementVersion, Element, ElementExternalRef.external_key)
        .join(Element, Element.id == ElementVersion.element_id)
        .outerjoin(
            ElementExternalRef,
            (ElementExternalRef.element_id == Element.id)
            & (ElementExternalRef.project_id == project_id)
            & (ElementExternalRef.system == "IFC_GLOBAL_ID"),
        )
        .where(Element.project_id == project_id, ElementVersion.revision_id == revision_id)
    ).all()

    gid_to_eid: dict[str, uuid.UUID] = {}
    gid_to_material: dict[str, str | None] = {}
    for ev, el, ext_key in rows:
        if ext_key:
            gid_to_eid[ext_key] = el.id
            gid_to_material[ext_key] = ev.material_name

    used_ifc_binary = False
    warnings: list[str] = []
    duplicate_prevented = 0
    extracted_lines: list[dict[str, Any]] = []
    flagged_missing: list[dict[str, Any]] = []
    summary_dict: dict[str, Any] = {}

    if bim_model is not None and gid_to_eid:
        artifact = db.get(Artifact, bim_model.artifact_id)
        if artifact is not None:
            try:
                ifc_bytes = read_artifact_bytes(storage_key=artifact.storage_key)
                extracted_lines, flagged_missing, summary_dict = extract_quantities_from_ifc_bytes(
                    ifc_bytes,
                    project_id=project_id,
                    revision_id=revision_id,
                    element_id_by_global_id=gid_to_eid,
                    fallback_material_by_global_id=gid_to_material,
                )
                used_ifc_binary = True
                duplicate_prevented = int(summary_dict.get("duplicate_elements_prevented", 0))
            except (FileNotFoundError, ValueError) as exc:
                warnings.append(
                    f"IFC artifact could not be read for direct IfcOpenShell geometry extraction ({exc}); "
                    "falling back to persisted element_versions properties."
                )

    if not used_ifc_binary:
        element_dicts = [
            {
                "project_id": project_id,
                "revision_id": revision_id,
                "element_id": el.id,
                "ifc_global_id": ext_key,
                "ifc_class": el.ifc_class,
                "element_name": ev.name,
                "category": el.category,
                "storey_name": ev.storey_name,
                "qto_json": ev.qto_json or {},
                "length_unit": bim_model.length_unit if bim_model else None,
                "area_unit": bim_model.area_unit if bim_model else None,
                "volume_unit": bim_model.volume_unit if bim_model else None,
            }
            for ev, el, ext_key in rows
        ]
        extracted_lines, flagged_missing = extract_quantities_with_report(element_dicts)
        summary_dict = build_organized_qto_summary(
            extracted_lines,
            extraction_engine=_software_engine_tag(used_ifc_binary=False),
            duplicate_elements_prevented=max(0, len(element_dicts) - len({d["element_id"] for d in element_dicts})),
        )

    if not rows:
        warnings.append("No persisted elements found for this revision; snapshot contains zero lines.")
    if duplicate_prevented > 0:
        warnings.append(f"Prevented double-counting of {duplicate_prevented} duplicate IFC element(s).")
    if flagged_missing:
        warnings.append(
            f"{len(flagged_missing)} metric(s) skipped/flagged due to missing, non-positive, incompatible, or unverified quantities."
        )

    engine_tag = _software_engine_tag(used_ifc_binary=used_ifc_binary)
    method_name = "ifcopenshell_qto_extract" if used_ifc_binary else "deterministic_qto_extract"
    inputs_map = {
        "element_count": InputValue(
            value=summary_dict.get("element_count", 0),
            unit="count",
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
        "bim_model_id": InputValue(
            value=str(bim_model.id) if bim_model else None,
            unit=None,
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
        "used_ifc_binary": InputValue(
            value=used_ifc_binary,
            unit=None,
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
    }
    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=method_name,
        method_version=METHOD_VERSION,
        inputs=inputs_map,
    )

    calc_run = CalcRun(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.QTO_COST,
        method_name=method_name,
        method_version=METHOD_VERSION,
        standard_ref="IS 1200 (Part 2):2025 (disclosure annotation only — deductions not automated)",
        software_engine=engine_tag,
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs_map.items()},
        outputs_json={
            "line_count": len(extracted_lines),
            "skipped_count": len(flagged_missing),
            "duplicate_elements_prevented": duplicate_prevented,
            "summary": summary_dict,
        },
        assumptions_json=[
            "Discrete element counts are deduplicated strictly by IFC GlobalId / element_id (1 count per unique element).",
            "Physical quantities use IFC Qto base quantity property sets first, falling back to analytic IfcExtrudedAreaSolid or IfcOpenShell mesh volume when reliably available.",
            "Concrete volume is emitted only when the element's IFC material explicitly identifies concrete.",
            "Referenced against IS 1200 (Part 2):2025 (superseding 1974 edition) concrete measurement conventions (volume in m³).",
        ],
        limitations_json=[
            "Does not perform rebar/reinforcement detailing takeoff or formwork wastage allowances.",
            "Missing materials, units, or non-solid geometries are flagged explicitly rather than guessed.",
            "Automated IS 1200 (Part 2):2025 deduction rules (small voids <= 0.1 m², embedded pipes <= 100 cm², beam ends <= 500 cm²) are NOT automatically applied to IFC geometry; verify quantities manually before tender/billing.",
        ],
        warnings_json=[{"code": "QTO_FLAGGED", "message": w} for w in warnings],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        executed_by=current_user.id,
    )
    db.add(calc_run)
    db.flush()

    snapshot = QtoSnapshot(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        bim_model_id=bim_model.id if bim_model else None,
        calc_run_id=calc_run.id,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
    )
    db.add(snapshot)
    db.flush()

    orm_lines: list[QtoLine] = []
    for item in extracted_lines:
        qline = QtoLine(
            id=new_uuid7(),
            snapshot_id=snapshot.id,
            project_id=project_id,
            revision_id=revision_id,
            element_id=item["element_id"],
            ifc_global_id=item.get("ifc_global_id"),
            ifc_class=item.get("ifc_class"),
            element_name=item.get("element_name"),
            category=item["category"],
            storey_name=item.get("storey_name"),
            metric_name=item["metric_name"],
            quantity=item["quantity"],
            unit=item["unit"],
            source=QtoSource(item["source"]),
            calculation_method=item.get("calculation_method") or method_name,
            source_property_ref=item.get("source_property_ref"),
        )
        db.add(qline)
        orm_lines.append(qline)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.QTO_COST,
        action="QTO_EXTRACTED",
        entity_type="qto_snapshot",
        entity_id=snapshot.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "line_count": len(orm_lines),
            "skipped_count": len(flagged_missing),
            "duplicate_elements_prevented": duplicate_prevented,
            "used_ifc_binary": used_ifc_binary,
            "calc_run_id": str(calc_run.id),
        },
    )
    db.commit()
    db.refresh(snapshot)

    return QtoExtractResponse(
        snapshot_id=snapshot.id,
        project_id=project_id,
        revision_id=revision_id,
        rev_number=revision.rev_number,
        bim_model_id=snapshot.bim_model_id,
        calc_run_id=snapshot.calc_run_id,
        validation_status=snapshot.validation_status,
        extraction_engine=engine_tag,
        line_count=len(orm_lines),
        skipped_count=len(flagged_missing),
        duplicate_elements_prevented=duplicate_prevented,
        summary=QtoOrganizedSummary(**summary_dict),
        lines=[_line_to_response(line, rev_number=revision.rev_number) for line in orm_lines],
        flagged_missing=[QtoMissingFlag(**flag) for flag in flagged_missing],
        warnings=warnings,
        created_at=snapshot.created_at,
    )


@router.get("/revisions/{revision_id}/qto/snapshots", response_model=list[QtoSnapshotSummaryResponse])
def list_qto_snapshots(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[QtoSnapshotSummaryResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    revision = _ensure_revision(db, project_id, revision_id)

    snapshots = db.scalars(
        select(QtoSnapshot)
        .where(QtoSnapshot.project_id == project_id, QtoSnapshot.revision_id == revision_id)
        .order_by(desc(QtoSnapshot.created_at))
    ).all()
    results: list[QtoSnapshotSummaryResponse] = []
    for snap in snapshots:
        line_count = int(
            db.scalar(select(func.count()).select_from(QtoLine).where(QtoLine.snapshot_id == snap.id)) or 0
        )
        el_count = int(
            db.scalar(
                select(func.count(func.distinct(QtoLine.element_id))).where(QtoLine.snapshot_id == snap.id)
            )
            or 0
        )
        results.append(
            QtoSnapshotSummaryResponse(
                snapshot_id=snap.id,
                project_id=snap.project_id,
                revision_id=snap.revision_id,
                rev_number=revision.rev_number,
                bim_model_id=snap.bim_model_id,
                calc_run_id=snap.calc_run_id,
                validation_status=snap.validation_status,
                line_count=line_count,
                element_count=el_count,
                created_at=snap.created_at,
            )
        )
    return results


@router.get("/revisions/{revision_id}/qto/summary", response_model=QtoOrganizedSummary)
def get_qto_summary(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    snapshot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QtoOrganizedSummary:
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision(db, project_id, revision_id)

    if snapshot_id is not None:
        snapshot = db.get(QtoSnapshot, snapshot_id)
        if snapshot is None or snapshot.project_id != project_id or snapshot.revision_id != revision_id:
            raise CivilAIError(
                status_code=404,
                error_code="QTO_SNAPSHOT_NOT_FOUND",
                message="QTO snapshot not found for this revision.",
            )
    else:
        snapshot = db.scalar(
            select(QtoSnapshot)
            .where(QtoSnapshot.project_id == project_id, QtoSnapshot.revision_id == revision_id)
            .order_by(desc(QtoSnapshot.created_at))
            .limit(1)
        )
        if snapshot is None:
            return QtoOrganizedSummary()

    calc_run = db.get(CalcRun, snapshot.calc_run_id) if snapshot.calc_run_id else None
    lines = db.scalars(select(QtoLine).where(QtoLine.snapshot_id == snapshot.id)).all()
    summary_dict = build_organized_qto_summary(
        [
            {
                "element_id": line.element_id,
                "category": line.category,
                "storey_name": line.storey_name,
                "metric_name": line.metric_name,
                "quantity": line.quantity,
                "unit": line.unit,
                "source": line.source.value,
            }
            for line in lines
        ],
        extraction_engine=calc_run.software_engine if calc_run else "persisted_snapshot",
        duplicate_elements_prevented=(
            int(calc_run.outputs_json.get("duplicate_elements_prevented", 0))
            if calc_run and isinstance(calc_run.outputs_json, dict)
            else 0
        ),
        concrete_unverified_count=(
            int(
                (calc_run.outputs_json.get("summary") or {})
                .get("concrete_volume_summary", {})
                .get("structural_elements_missing_material_label", 0)
            )
            if calc_run and isinstance(calc_run.outputs_json, dict)
            else 0
        ),
    )
    return QtoOrganizedSummary(**summary_dict)


@router.get("/revisions/{revision_id}/qto/lines", response_model=list[QtoLineItemResponse])
def list_qto_lines(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    snapshot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    category: str | None = Query(default=None),
    metric_name: str | None = Query(default=None),
    storey_name: str | None = Query(default=None),
    source: QtoSource | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[QtoLineItemResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    revision = _ensure_revision(db, project_id, revision_id)

    if snapshot_id is not None:
        snapshot = db.get(QtoSnapshot, snapshot_id)
        if snapshot is None or snapshot.project_id != project_id or snapshot.revision_id != revision_id:
            raise CivilAIError(
                status_code=404,
                error_code="QTO_SNAPSHOT_NOT_FOUND",
                message="QTO snapshot not found for this revision.",
            )
    else:
        snapshot = db.scalar(
            select(QtoSnapshot)
            .where(QtoSnapshot.project_id == project_id, QtoSnapshot.revision_id == revision_id)
            .order_by(desc(QtoSnapshot.created_at))
            .limit(1)
        )
        if snapshot is None:
            return []

    stmt = select(QtoLine).where(QtoLine.snapshot_id == snapshot.id)
    if category:
        stmt = stmt.where(QtoLine.category == category)
    if metric_name:
        stmt = stmt.where(QtoLine.metric_name == metric_name)
    if storey_name:
        stmt = stmt.where(QtoLine.storey_name == storey_name)
    if source:
        stmt = stmt.where(QtoLine.source == source)
    stmt = stmt.order_by(QtoLine.category, QtoLine.storey_name, QtoLine.metric_name).offset(offset).limit(limit)

    lines = db.scalars(stmt).all()
    return [_line_to_response(line, rev_number=revision.rev_number) for line in lines]


@router.get("/cost-catalogs", response_model=list[CostCatalogResponse])
def list_cost_catalogs(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[CostCatalogResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    catalogs = db.scalars(
        select(CostCatalog)
        .where(CostCatalog.project_id == project_id)
        .order_by(CostCatalog.name, desc(CostCatalog.version_number))
    ).all()
    results: list[CostCatalogResponse] = []
    for cat in catalogs:
        items = db.scalars(
            select(CostCatalogItem)
            .where(CostCatalogItem.catalog_id == cat.id)
            .order_by(CostCatalogItem.cost_code)
        ).all()
        results.append(_catalog_to_response(cat, list(items)))
    return results


@router.get("/cost-catalogs/{catalog_id}", response_model=CostCatalogResponse)
def get_cost_catalog(
    project_id: uuid.UUID,
    catalog_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostCatalogResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    catalog = db.get(CostCatalog, catalog_id)
    if catalog is None or catalog.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="COST_CATALOG_NOT_FOUND",
            message="Cost catalog not found in this project.",
        )
    items = db.scalars(
        select(CostCatalogItem)
        .where(CostCatalogItem.catalog_id == catalog.id)
        .order_by(CostCatalogItem.cost_code)
    ).all()
    return _catalog_to_response(catalog, list(items))


@router.post("/cost-catalogs", response_model=CostCatalogResponse, status_code=201)
def create_cost_catalog(
    project_id: uuid.UUID,
    payload: CostCatalogCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostCatalogResponse:
    """Create a user-supplied versioned unit-rate catalog (auto-increments version if name exists)."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.OWNER, UserRole.COORDINATOR},
    )

    normalized_units: list[str] = []
    for item in payload.items:
        try:
            normalized_units.append(validate_unit_expression(item.unit))
        except UnitValidationError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_UNIT",
                message=str(exc),
                details={"cost_code": item.cost_code, "unit": item.unit},
            ) from exc

    latest = db.scalar(
        select(CostCatalog)
        .where(CostCatalog.project_id == project_id, CostCatalog.name == payload.name)
        .order_by(desc(CostCatalog.version_number))
        .limit(1)
    )
    next_version = (latest.version_number + 1) if latest else 1
    parent_id = latest.id if latest else None

    catalog = CostCatalog(
        id=new_uuid7(),
        project_id=project_id,
        name=payload.name,
        version_number=next_version,
        parent_catalog_id=parent_id,
        currency=payload.currency,
        source_reference=payload.source_reference,
        effective_date=payload.effective_date,
        notes=payload.notes,
        created_by=current_user.id,
    )
    db.add(catalog)
    db.flush()

    orm_items: list[CostCatalogItem] = []
    for item, norm_unit in zip(payload.items, normalized_units, strict=True):
        ci = CostCatalogItem(
            id=new_uuid7(),
            catalog_id=catalog.id,
            cost_code=item.cost_code,
            description=item.description,
            category=item.category,
            metric_name=item.metric_name,
            unit=norm_unit,
            unit_rate=item.unit_rate,
            rate_source=item.rate_source or catalog.source_reference,
            effective_date=item.effective_date or catalog.effective_date,
            notes=item.notes,
        )
        db.add(ci)
        orm_items.append(ci)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.QTO_COST,
        action="COST_CATALOG_CREATED",
        entity_type="cost_catalog",
        entity_id=catalog.id,
        actor=current_user,
        project_id=project_id,
        payload={
            "name": catalog.name,
            "version_number": catalog.version_number,
            "parent_catalog_id": str(parent_id) if parent_id else None,
            "currency": catalog.currency,
            "source_reference": catalog.source_reference,
            "item_count": len(orm_items),
        },
    )
    db.commit()
    db.refresh(catalog)
    return _catalog_to_response(catalog, orm_items)


@router.post("/cost-catalogs/{catalog_id}/versions", response_model=CostCatalogResponse, status_code=201)
def create_cost_catalog_version(
    project_id: uuid.UUID,
    catalog_id: uuid.UUID,
    payload: CostCatalogVersionCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostCatalogResponse:
    """Create a new immutable version of an existing rate catalog (never mutates historical versions)."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.OWNER, UserRole.COORDINATOR},
    )
    base_catalog = db.get(CostCatalog, catalog_id)
    if base_catalog is None or base_catalog.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="COST_CATALOG_NOT_FOUND",
            message="Cost catalog not found in this project.",
        )

    normalized_units: list[str] = []
    for item in payload.items:
        try:
            normalized_units.append(validate_unit_expression(item.unit))
        except UnitValidationError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_UNIT",
                message=str(exc),
                details={"cost_code": item.cost_code, "unit": item.unit},
            ) from exc

    max_ver = int(
        db.scalar(
            select(func.max(CostCatalog.version_number)).where(
                CostCatalog.project_id == project_id,
                CostCatalog.name == base_catalog.name,
            )
        )
        or base_catalog.version_number
    )
    new_catalog = CostCatalog(
        id=new_uuid7(),
        project_id=project_id,
        name=base_catalog.name,
        version_number=max_ver + 1,
        parent_catalog_id=base_catalog.id,
        currency=payload.currency or base_catalog.currency,
        source_reference=payload.source_reference,
        effective_date=payload.effective_date,
        notes=payload.notes,
        created_by=current_user.id,
    )
    db.add(new_catalog)
    db.flush()

    orm_items: list[CostCatalogItem] = []
    for item, norm_unit in zip(payload.items, normalized_units, strict=True):
        ci = CostCatalogItem(
            id=new_uuid7(),
            catalog_id=new_catalog.id,
            cost_code=item.cost_code,
            description=item.description,
            category=item.category,
            metric_name=item.metric_name,
            unit=norm_unit,
            unit_rate=item.unit_rate,
            rate_source=item.rate_source or new_catalog.source_reference,
            effective_date=item.effective_date or new_catalog.effective_date,
            notes=item.notes,
        )
        db.add(ci)
        orm_items.append(ci)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.QTO_COST,
        action="COST_CATALOG_VERSION_CREATED",
        entity_type="cost_catalog",
        entity_id=new_catalog.id,
        actor=current_user,
        project_id=project_id,
        payload={
            "name": new_catalog.name,
            "version_number": new_catalog.version_number,
            "parent_catalog_id": str(base_catalog.id),
            "currency": new_catalog.currency,
            "source_reference": new_catalog.source_reference,
            "item_count": len(orm_items),
        },
    )
    db.commit()
    db.refresh(new_catalog)
    return _catalog_to_response(new_catalog, orm_items)


@router.get("/revisions/{revision_id}/cost-estimates", response_model=list[CostEstimateSummaryItem])
def list_cost_estimates(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[CostEstimateSummaryItem]:
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision(db, project_id, revision_id)

    rows = db.scalars(
        select(CostEstimate)
        .where(CostEstimate.project_id == project_id, CostEstimate.revision_id == revision_id)
        .order_by(desc(CostEstimate.created_at))
    ).all()
    out: list[CostEstimateSummaryItem] = []
    for est in rows:
        cat = db.get(CostCatalog, est.catalog_id)
        priced = int(
            db.scalar(
                select(func.count())
                .select_from(CostEstimateLine)
                .where(CostEstimateLine.estimate_id == est.id, CostEstimateLine.pricing_status == "PRICED")
            )
            or 0
        )
        mismatched = int(
            db.scalar(
                select(func.count())
                .select_from(CostEstimateLine)
                .where(
                    CostEstimateLine.estimate_id == est.id,
                    CostEstimateLine.pricing_status == "UNIT_MISMATCH",
                )
            )
            or 0
        )
        out.append(
            CostEstimateSummaryItem(
                estimate_id=est.id,
                project_id=est.project_id,
                revision_id=est.revision_id,
                qto_snapshot_id=est.qto_snapshot_id,
                catalog_id=est.catalog_id,
                catalog_name=cat.name if cat else None,
                catalog_version_number=est.catalog_version_number or (cat.version_number if cat else None),
                currency=est.currency,
                total_priced_amount=est.total_priced_amount,
                priced_line_count=priced,
                unpriced_line_count=est.unpriced_line_count,
                unit_mismatch_count=mismatched,
                validation_status=est.validation_status,
                created_at=est.created_at,
            )
        )
    return out


@router.get("/cost-estimates/{estimate_id}", response_model=CostEstimateResponse)
def get_cost_estimate(
    project_id: uuid.UUID,
    estimate_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostEstimateResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    estimate = db.get(CostEstimate, estimate_id)
    if estimate is None or estimate.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="COST_ESTIMATE_NOT_FOUND",
            message="Cost estimate not found in this project.",
        )
    return _hydrate_estimate_response(db, estimate=estimate)


@router.post(
    "/revisions/{revision_id}/cost-estimates",
    response_model=CostEstimateResponse,
    status_code=201,
)
def create_cost_estimate(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: CostEstimateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostEstimateResponse:
    """Compute an indicative internal BOQ cost estimate (NOT a contractor quotation or certified BOQ)."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.OWNER, UserRole.COORDINATOR},
    )
    revision = _ensure_revision(db, project_id, revision_id)
    project = db.get(Project, project_id)

    if payload.qto_snapshot_id is not None:
        snapshot = db.get(QtoSnapshot, payload.qto_snapshot_id)
        if snapshot is None or snapshot.project_id != project_id or snapshot.revision_id != revision_id:
            raise CivilAIError(
                status_code=404,
                error_code="QTO_SNAPSHOT_NOT_FOUND",
                message="QTO snapshot not found for this revision.",
            )
    else:
        snapshot = db.scalar(
            select(QtoSnapshot)
            .where(QtoSnapshot.project_id == project_id, QtoSnapshot.revision_id == revision_id)
            .order_by(desc(QtoSnapshot.created_at))
            .limit(1)
        )
        if snapshot is None:
            raise CivilAIError(
                status_code=404,
                error_code="QTO_SNAPSHOT_NOT_FOUND",
                message="No QTO snapshot exists for this revision; run QTO extraction first.",
            )

    catalog = db.get(CostCatalog, payload.catalog_id)
    if catalog is None or catalog.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="COST_CATALOG_NOT_FOUND",
            message="Cost catalog not found in this project.",
        )

    qto_rows = db.scalars(select(QtoLine).where(QtoLine.snapshot_id == snapshot.id)).all()
    catalog_rows = db.scalars(
        select(CostCatalogItem).where(CostCatalogItem.catalog_id == catalog.id)
    ).all()

    pricing = price_qto_lines(
        [
            {
                "id": q.id,
                "element_id": q.element_id,
                "ifc_global_id": q.ifc_global_id,
                "ifc_class": q.ifc_class,
                "element_name": q.element_name,
                "storey_name": q.storey_name,
                "source": q.source.value,
                "calculation_method": q.calculation_method,
                "category": q.category,
                "metric_name": q.metric_name,
                "quantity": q.quantity,
                "unit": q.unit,
            }
            for q in qto_rows
        ],
        [
            {
                "id": c.id,
                "cost_code": c.cost_code,
                "description": c.description,
                "category": c.category,
                "metric_name": c.metric_name,
                "unit": c.unit,
                "unit_rate": c.unit_rate,
                "rate_source": c.rate_source or catalog.source_reference,
                "effective_date": c.effective_date or catalog.effective_date,
            }
            for c in catalog_rows
        ],
    )

    warnings: list[str] = []
    if pricing["unmatched_count"] > 0:
        warnings.append(
            f"{pricing['unmatched_count']} line(s) are UNPRICED and excluded from total_priced_amount (never defaulted to 0)."
        )
    if pricing["unit_mismatch_count"] > 0:
        warnings.append(
            f"{pricing['unit_mismatch_count']} line(s) have UNIT_MISMATCH and are excluded from total_priced_amount."
        )

    method_name = "deterministic_boq_pricing"
    inputs_map = {
        "qto_snapshot_id": InputValue(
            value=str(snapshot.id),
            unit=None,
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
        "catalog_id": InputValue(
            value=str(catalog.id),
            unit=None,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
        "catalog_version": InputValue(
            value=catalog.version_number,
            unit=None,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
        "currency": InputValue(
            value=catalog.currency,
            unit=None,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
    }
    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=method_name,
        method_version=METHOD_VERSION,
        inputs=inputs_map,
    )

    calc_run = CalcRun(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.QTO_COST,
        method_name=method_name,
        method_version=METHOD_VERSION,
        standard_ref="IS 1200 (Part 2):2025 (indicative BOQ only — NOT a certified CPWD/DSR quotation)",
        software_engine=_software_engine_tag(used_ifc_binary=False),
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs_map.items()},
        outputs_json={
            "currency": catalog.currency,
            "total_priced_amount": str(pricing["total_priced_amount"]),
            "priced_line_count": pricing["priced_line_count"],
            "unpriced_line_count": pricing["unpriced_line_count"],
            "unit_mismatch_count": pricing["unit_mismatch_count"],
            "report_classification": "INDICATIVE_INTERNAL_ESTIMATE",
        },
        assumptions_json=[
            f"All unit rates come strictly from user-supplied catalog '{catalog.name}' v{catalog.version_number} (source: {catalog.source_reference}).",
            "Compatible physical units are converted using Pint with exact Decimal line-total rounding (0.01 ROUND_HALF_UP).",
        ],
        limitations_json=[
            "Indicative internal estimate only — NOT a contractor quotation or certified BOQ.",
            "Does not fetch external market pricing, escalation indices, taxes, overhead, or contingency.",
            "Unmatched and unit-mismatched lines are excluded from total_priced_amount rather than priced at 0.",
        ],
        warnings_json=[{"code": "BOQ_PRICING_WARNING", "message": w} for w in warnings],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=bool(project.is_synthetic_demo) if project else False,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        executed_by=current_user.id,
    )
    db.add(calc_run)
    db.flush()

    estimate = CostEstimate(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        qto_snapshot_id=snapshot.id,
        catalog_id=catalog.id,
        catalog_version_number=catalog.version_number,
        currency=catalog.currency,
        total_priced_amount=pricing["total_priced_amount"],
        unpriced_line_count=pricing["unpriced_line_count"],
        calc_run_id=calc_run.id,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        report_disclaimer=ESTIMATE_DISCLAIMER,
    )
    db.add(estimate)
    db.flush()

    response_lines: list[CostEstimateLineItem] = []
    for pl in pricing["lines"]:
        persisted_qty = pl["converted_quantity"] if pl["converted_quantity"] is not None else pl["quantity"]
        est_line = CostEstimateLine(
            id=new_uuid7(),
            estimate_id=estimate.id,
            qto_line_id=pl["qto_line_id"],
            cost_item_id=pl["cost_item_id"],
            quantity=persisted_qty,
            qto_unit=pl["qto_unit"],
            catalog_unit=pl["catalog_unit"],
            unit_rate=pl["unit_rate"],
            line_total=pl["line_total"],
            pricing_status=pl["pricing_status"],
            note=pl["note"],
        )
        db.add(est_line)
        response_lines.append(
            CostEstimateLineItem(
                id=est_line.id,
                qto_line_id=pl["qto_line_id"],
                element_id=pl["element_id"],
                ifc_global_id=pl["ifc_global_id"],
                ifc_class=pl["ifc_class"],
                element_name=pl["element_name"],
                storey_name=pl["storey_name"],
                qto_source=pl["qto_source"],
                calculation_method=pl["calculation_method"],
                cost_item_id=pl["cost_item_id"],
                cost_code=pl["cost_code"],
                description=pl["description"],
                category=pl["category"],
                metric_name=pl["metric_name"],
                quantity=pl["quantity"],
                qto_unit=pl["qto_unit"],
                catalog_unit=pl["catalog_unit"],
                converted_quantity=pl["converted_quantity"],
                unit_rate=pl["unit_rate"],
                rate_source=pl["rate_source"],
                effective_date=pl["effective_date"],
                line_total=pl["line_total"],
                pricing_status=pl["pricing_status"],
                note=pl["note"],
            )
        )
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.QTO_COST,
        action="COST_ESTIMATE_CREATED",
        entity_type="cost_estimate",
        entity_id=estimate.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "catalog_id": str(catalog.id),
            "catalog_version_number": catalog.version_number,
            "qto_snapshot_id": str(snapshot.id),
            "currency": catalog.currency,
            "total_priced_amount": str(pricing["total_priced_amount"]),
            "unpriced_line_count": pricing["unpriced_line_count"],
        },
    )
    db.commit()
    db.refresh(estimate)

    return CostEstimateResponse(
        estimate_id=estimate.id,
        project_id=project_id,
        revision_id=revision_id,
        rev_number=revision.rev_number,
        qto_snapshot_id=snapshot.id,
        catalog_id=catalog.id,
        catalog_name=catalog.name,
        catalog_version_number=catalog.version_number,
        catalog_source_reference=catalog.source_reference,
        catalog_effective_date=catalog.effective_date,
        calc_run_id=estimate.calc_run_id,
        currency=estimate.currency,
        total_priced_amount=estimate.total_priced_amount,
        priced_line_count=pricing["priced_line_count"],
        unpriced_line_count=pricing["unpriced_line_count"],
        unit_mismatch_count=pricing["unit_mismatch_count"],
        validation_status=estimate.validation_status,
        report_classification="INDICATIVE_INTERNAL_ESTIMATE",
        disclaimer=ESTIMATE_DISCLAIMER,
        is_synthetic_demo=bool(project.is_synthetic_demo) if project else False,
        lines=response_lines,
        warnings=warnings,
        created_at=estimate.created_at,
    )


@router.get("/cost-estimates/{estimate_id}/report")
def export_boq_report(
    project_id: uuid.UUID,
    estimate_id: uuid.UUID,
    report_format: Literal["json", "csv", "xlsx", "pdf"] = Query(default="json", alias="format"),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Export an indicative internal BOQ report (JSON, CSV, XLSX, or PDF) with SHA-256 header."""
    require_project_role(db, project_id=project_id, user=current_user)
    estimate = db.get(CostEstimate, estimate_id)
    if estimate is None or estimate.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="COST_ESTIMATE_NOT_FOUND",
            message="Cost estimate not found in this project.",
        )

    project = db.get(Project, project_id)
    hydrated = _hydrate_estimate_response(db, estimate=estimate)
    catalog_items = db.scalars(
        select(CostCatalogItem)
        .where(CostCatalogItem.catalog_id == estimate.catalog_id)
        .order_by(CostCatalogItem.cost_code)
    ).all()

    report_payload = build_boq_report_payload(
        project_code=project.project_code if project else str(project_id),
        project_name=project.name if project else "Project",
        is_synthetic_demo=bool(project.is_synthetic_demo) if project else False,
        estimate=hydrated.model_dump(mode="python"),
        lines=[line.model_dump(mode="python") for line in hydrated.lines],
        catalog_items=[
            {
                "cost_code": ci.cost_code,
                "description": ci.description,
                "category": ci.category,
                "metric_name": ci.metric_name,
                "unit": ci.unit,
                "unit_rate": ci.unit_rate,
                "rate_source": ci.rate_source,
                "effective_date": ci.effective_date,
            }
            for ci in catalog_items
        ],
    )

    if report_format == "json":
        content = render_boq_json(report_payload)
        media_type = "application/json"
        ext = "json"
    elif report_format == "csv":
        content = render_boq_csv(report_payload)
        media_type = "text/csv; charset=utf-8"
        ext = "csv"
    elif report_format == "xlsx":
        content = render_boq_xlsx(report_payload)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        content = render_boq_pdf(report_payload)
        media_type = "application/pdf"
        ext = "pdf"

    digest = hashlib.sha256(content).hexdigest()
    filename = f"indicative_boq_estimate_{str(estimate.id)[:8]}.{ext}"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "X-Content-SHA256": digest,
            "X-Report-Classification": "INDICATIVE_INTERNAL_ESTIMATE",
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.get("/units/convert")
def convert_unit_endpoint(
    project_id: uuid.UUID,
    value: str = Query(...),
    from_unit: str = Query(...),
    to_unit: str = Query(...),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Utility endpoint for validated Pint/Decimal unit conversions used in QTO and Cost forms."""
    require_project_role(db, project_id=project_id, user=current_user)
    from decimal import Decimal, InvalidOperation

    try:
        dec_val = Decimal(value)
    except InvalidOperation as exc:
        raise CivilAIError(status_code=400, error_code="INVALID_VALUE", message="Numeric value required.") from exc
    if not dec_val.is_finite():
        raise CivilAIError(status_code=400, error_code="INVALID_VALUE", message="Finite numeric value required.")
    try:
        converted = convert_decimal_quantity(dec_val, from_unit, to_unit)
    except UnitValidationError as exc:
        raise CivilAIError(status_code=400, error_code="UNIT_MISMATCH", message=str(exc)) from exc
    return {
        "input_value": str(dec_val),
        "from_unit": normalize_unit_symbol(from_unit),
        "to_unit": normalize_unit_symbol(to_unit),
        "converted_value": str(converted),
    }
