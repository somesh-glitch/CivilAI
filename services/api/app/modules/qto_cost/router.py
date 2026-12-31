"""FastAPI routes for deterministic QTO extraction, cost catalogs, and BOQ estimates."""

from __future__ import annotations

import uuid

import pint
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.bim.models import BimModel
from app.modules.projects.models import Element, ElementVersion, ProjectRevision, User
from app.modules.qto_cost.models import (
    CostCatalog,
    CostCatalogItem,
    CostEstimate,
    CostEstimateLine,
    QtoLine,
    QtoSnapshot,
)
from app.modules.qto_cost.schemas import (
    CostCatalogCreateRequest,
    CostCatalogItemResponse,
    CostCatalogResponse,
    CostEstimateLineItem,
    CostEstimateRequest,
    CostEstimateResponse,
    QtoExtractResponse,
    QtoLineItemResponse,
    QtoMissingFlag,
)
from app.modules.qto_cost.service import (
    METHOD_VERSION,
    extract_quantities_with_report,
    price_qto_lines,
    validate_unit_expression,
)
from app.modules.validation.models import CalcRun
from app.shared.enums import DataOrigin, ModuleName, QtoSource, UserRole, ValidationStatus
from app.shared.envelope import InputValue, compute_inputs_hash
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


def _software_engine_tag() -> str:
    return f"pint=={pint.__version__};decimal"


@router.post("/revisions/{revision_id}/qto/extract", response_model=QtoExtractResponse, status_code=201)
def extract_qto_for_revision(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QtoExtractResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision(db, project_id, revision_id)

    bim_model = db.scalar(
        select(BimModel)
        .where(BimModel.project_id == project_id, BimModel.revision_id == revision_id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )

    rows = db.execute(
        select(ElementVersion, Element)
        .join(Element, Element.id == ElementVersion.element_id)
        .where(Element.project_id == project_id, ElementVersion.revision_id == revision_id)
    ).all()

    element_dicts = [
        {
            "element_id": el.id,
            "category": el.category,
            "storey_name": ev.storey_name,
            "qto_json": ev.qto_json or {},
            "length_unit": bim_model.length_unit if bim_model else None,
            "area_unit": bim_model.area_unit if bim_model else None,
            "volume_unit": bim_model.volume_unit if bim_model else None,
        }
        for ev, el in rows
    ]

    extracted_lines, flagged_missing = extract_quantities_with_report(element_dicts)

    warnings: list[str] = []
    if not element_dicts:
        warnings.append("No persisted elements found for this revision; snapshot contains zero lines.")
    if flagged_missing:
        warnings.append(
            f"{len(flagged_missing)} metric(s) skipped/flagged due to missing, non-positive, or incompatible quantities."
        )

    method_name = "deterministic_qto_extract"
    inputs_map = {
        "element_count": InputValue(
            value=len(element_dicts),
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
        standard_ref=None,
        software_engine=_software_engine_tag(),
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs_map.items()},
        outputs_json={
            "line_count": len(extracted_lines),
            "skipped_count": len(flagged_missing),
        },
        assumptions_json=[
            "Discrete element counts are derived directly from persisted revision elements (1 count per element).",
            "Length, area, and volume are taken strictly from element qto_json properties normalized to SI units via Pint.",
        ],
        limitations_json=[
            "Does not perform geometry mesh slicing or estimate missing IFC quantity sets.",
            "Missing or invalid quantities are skipped and flagged rather than interpolated.",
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
            element_id=item["element_id"],
            category=item["category"],
            storey_name=item["storey_name"],
            metric_name=item["metric_name"],
            quantity=item["quantity"],
            unit=item["unit"],
            source=QtoSource(item["source"]),
            source_property_ref=item["source_property_ref"],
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
            "calc_run_id": str(calc_run.id),
        },
    )
    db.commit()
    db.refresh(snapshot)

    return QtoExtractResponse(
        snapshot_id=snapshot.id,
        project_id=project_id,
        revision_id=revision_id,
        bim_model_id=snapshot.bim_model_id,
        calc_run_id=snapshot.calc_run_id,
        validation_status=snapshot.validation_status,
        line_count=len(orm_lines),
        skipped_count=len(flagged_missing),
        lines=[
            QtoLineItemResponse(
                id=line.id,
                snapshot_id=line.snapshot_id,
                element_id=line.element_id,
                category=line.category,
                storey_name=line.storey_name,
                metric_name=line.metric_name,
                quantity=line.quantity,
                unit=line.unit,
                source=line.source,
                source_property_ref=line.source_property_ref,
            )
            for line in orm_lines
        ],
        flagged_missing=[QtoMissingFlag(**flag) for flag in flagged_missing],
        warnings=warnings,
        created_at=snapshot.created_at,
    )


@router.get("/revisions/{revision_id}/qto/lines", response_model=list[QtoLineItemResponse])
def list_qto_lines(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    snapshot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    category: str | None = Query(default=None),
    metric_name: str | None = Query(default=None),
    storey_name: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[QtoLineItemResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision(db, project_id, revision_id)

    if snapshot_id is not None:
        snapshot = db.get(QtoSnapshot, snapshot_id)
        if (
            snapshot is None
            or snapshot.project_id != project_id
            or snapshot.revision_id != revision_id
        ):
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
    stmt = stmt.offset(offset).limit(limit)

    lines = db.scalars(stmt).all()
    return [
        QtoLineItemResponse(
            id=line.id,
            snapshot_id=line.snapshot_id,
            element_id=line.element_id,
            category=line.category,
            storey_name=line.storey_name,
            metric_name=line.metric_name,
            quantity=line.quantity,
            unit=line.unit,
            source=line.source,
            source_property_ref=line.source_property_ref,
        )
        for line in lines
    ]


@router.post("/cost-catalogs", response_model=CostCatalogResponse, status_code=201)
def create_cost_catalog(
    project_id: uuid.UUID,
    payload: CostCatalogCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CostCatalogResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.OWNER},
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

    catalog = CostCatalog(
        id=new_uuid7(),
        project_id=project_id,
        name=payload.name,
        currency=payload.currency,
        source_reference=payload.source_reference,
        effective_date=payload.effective_date,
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
            "currency": catalog.currency,
            "source_reference": catalog.source_reference,
            "item_count": len(orm_items),
        },
    )
    db.commit()
    db.refresh(catalog)

    return CostCatalogResponse(
        id=catalog.id,
        project_id=catalog.project_id,
        name=catalog.name,
        currency=catalog.currency,
        source_reference=catalog.source_reference,
        effective_date=catalog.effective_date,
        created_by=catalog.created_by,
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
                notes=ci.notes,
            )
            for ci in orm_items
        ],
    )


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
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ESTIMATOR, UserRole.OWNER},
    )
    _ensure_revision(db, project_id, revision_id)

    if payload.qto_snapshot_id is not None:
        snapshot = db.get(QtoSnapshot, payload.qto_snapshot_id)
        if (
            snapshot is None
            or snapshot.project_id != project_id
            or snapshot.revision_id != revision_id
        ):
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
                "category": c.category,
                "metric_name": c.metric_name,
                "unit": c.unit,
                "unit_rate": c.unit_rate,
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
        standard_ref=None,
        software_engine=_software_engine_tag(),
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs_map.items()},
        outputs_json={
            "currency": catalog.currency,
            "total_priced_amount": str(pricing["total_priced_amount"]),
            "priced_line_count": pricing["priced_line_count"],
            "unpriced_line_count": pricing["unpriced_line_count"],
            "unit_mismatch_count": pricing["unit_mismatch_count"],
        },
        assumptions_json=[
            f"All unit rates come strictly from user-supplied catalog '{catalog.name}' (source: {catalog.source_reference}).",
            "Compatible physical units are converted using Pint with exact Decimal line-total rounding (0.01).",
        ],
        limitations_json=[
            "Does not fetch external market pricing, escalation indices, taxes, overhead, or contingency.",
            "Unmatched and unit-mismatched lines are excluded from total_priced_amount rather than priced at 0.",
        ],
        warnings_json=[{"code": "BOQ_PRICING_WARNING", "message": w} for w in warnings],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=False,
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
        currency=catalog.currency,
        total_priced_amount=pricing["total_priced_amount"],
        unpriced_line_count=pricing["unpriced_line_count"],
        calc_run_id=calc_run.id,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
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
            unit_rate=pl["unit_rate"],
            line_total=pl["line_total"],
            pricing_status=pl["pricing_status"],
        )
        db.add(est_line)
        response_lines.append(
            CostEstimateLineItem(
                id=est_line.id,
                qto_line_id=pl["qto_line_id"],
                cost_item_id=pl["cost_item_id"],
                cost_code=pl["cost_code"],
                category=pl["category"],
                metric_name=pl["metric_name"],
                quantity=pl["quantity"],
                qto_unit=pl["qto_unit"],
                catalog_unit=pl["catalog_unit"],
                converted_quantity=pl["converted_quantity"],
                unit_rate=pl["unit_rate"],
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
        qto_snapshot_id=snapshot.id,
        catalog_id=catalog.id,
        calc_run_id=estimate.calc_run_id,
        currency=estimate.currency,
        total_priced_amount=estimate.total_priced_amount,
        priced_line_count=pricing["priced_line_count"],
        unpriced_line_count=pricing["unpriced_line_count"],
        unit_mismatch_count=pricing["unit_mismatch_count"],
        validation_status=estimate.validation_status,
        lines=response_lines,
        warnings=warnings,
    )
