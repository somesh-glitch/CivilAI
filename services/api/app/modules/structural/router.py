"""FastAPI router for structural model validation, DSM analysis, runs, reports, and honest 501 stubs.

Note: `/opensees/analyze` already exists in `app.main` and is intentionally not duplicated here.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.modules.projects.models import Element, ProjectRevision, User
from app.modules.structural.frame_solver import (
    build_demonstration_models,
    validate_structural_model,
)
from app.modules.structural.is_checks import (
    Is456BeamCheckRequest,
    Is456ColumnCheckRequest,
    Is875LoadCombinationsRequest,
    Is1893BaseShearRequest,
    compute_is456_beam_lsm_check,
    compute_is456_short_column_check,
    compute_is875_load_combinations,
    compute_is1893_base_shear,
)
from app.modules.structural.is_extended_checks import (
    Is456BeamDetailedRequest,
    Is875WindLoadRequest,
    Is6403BearingCapacityRequest,
    compute_is456_beam_detailed_check,
    compute_is875_wind_load,
    compute_is6403_bearing_capacity,
)
from app.modules.structural.is_geo_qto_checks import (
    Is1200DeductionRequest,
    Is1498SoilClassRequest,
    Is2911PileCapacityRequest,
    Is8009SettlementRequest,
    compute_is1200_deduction_check,
    compute_is1498_soil_classification,
    compute_is2911_pile_capacity,
    compute_is8009_elastic_settlement,
)
from app.modules.structural.is_rc_seismic_checks import (
    Is456BiaxialColumnRequest,
    Is456TBeamRequest,
    Is456TorsionCheckRequest,
    Is1893DistributionRequest,
    Is13920DuctileCheckRequest,
    compute_is456_biaxial_slender_column_check,
    compute_is456_flanged_beam_check,
    compute_is456_torsion_check,
    compute_is1893_distribution_and_drift,
    compute_is13920_ductile_check,
)
from app.modules.structural.is_steel_mix_checks import (
    Is800SteelCheckRequest,
    Is875GustCheckRequest,
    Is10262MixDesignRequest,
    compute_is800_steel_member_check,
    compute_is875_gust_factor,
    compute_is10262_mix_design,
)
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    DemonstrationModelResponse,
    EngineCapabilitiesResponse,
    ModelValidationResponse,
    StructuralModelRequest,
    StructuralRunSummary,
    TributaryLoadRequest,
)
from app.modules.structural.service import (
    EquilibriumCheckError,
    ModelValidationFailedError,
    check_determinate_beam_2d,
    classify_result_label,
    compile_tributary_gravity_loads,
    generate_calculation_report_html,
    generate_calculation_report_markdown,
    get_engine_capabilities,
    run_frame_2d_analysis,
)
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.modules.validation.service import build_calc_run_response, get_calc_run_or_404
from app.shared.enums import ModuleName, UserRole
from app.shared.envelope import CalculationEnvelope
from app.shared.units import UnitValidationError

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/structural",
    tags=["structural"],
)


def _ensure_revision_exists(db: Session, *, project_id: UUID, revision_id: UUID) -> ProjectRevision:
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Project revision not found.",
        )
    return rev


def _validate_linked_elements(
    db: Session, *, project_id: UUID, element_ids: list[UUID]
) -> list[UUID]:
    if not element_ids:
        return []
    unique_ids = list(dict.fromkeys(element_ids))
    found = set(
        db.scalars(
            select(Element.id).where(Element.project_id == project_id, Element.id.in_(unique_ids))
        ).all()
    )
    missing = [str(eid) for eid in unique_ids if eid not in found]
    if missing:
        raise CivilAIError(
            status_code=404,
            error_code="ELEMENT_NOT_FOUND",
            message="One or more linked elements were not found in this project.",
            details={"missing_element_ids": missing},
        )
    return unique_ids


def _persist_calc_run(
    db: Session,
    *,
    request: Request,
    actor: User,
    envelope: CalculationEnvelope,
    action: str,
) -> None:
    run = CalcRun(
        id=envelope.calc_run_id,
        project_id=envelope.project_id,
        revision_id=envelope.revision_id,
        module=envelope.module,
        method_name=envelope.method_name,
        method_version=envelope.method_version,
        standard_ref=envelope.standard_ref,
        software_engine=envelope.software_engine,
        inputs_json={k: v.model_dump(mode="json") for k, v in envelope.inputs.items()},
        outputs_json={k: v.model_dump(mode="json") for k, v in envelope.outputs.items()},
        assumptions_json=envelope.assumptions,
        limitations_json=envelope.limitations,
        warnings_json=[w.model_dump(mode="json") for w in envelope.warnings],
        inputs_hash=envelope.inputs_hash,
        is_safety_critical=envelope.is_safety_critical,
        is_synthetic_demo=envelope.is_synthetic_demo,
        validation_status=envelope.validation_status,
        stale_reason=envelope.stale_reason,
        executed_by=actor.id,
        executed_at=envelope.executed_at,
    )
    db.add(run)
    for element_id in dict.fromkeys(envelope.linked_element_ids):
        db.add(CalcRunElement(calc_run_id=run.id, element_id=element_id))

    record_audit_event(
        db,
        request=request,
        module=ModuleName.STRUCTURAL,
        action=action,
        entity_type="calc_run",
        entity_id=run.id,
        actor=actor,
        project_id=envelope.project_id,
        revision_id=envelope.revision_id,
        payload={
            "method_name": envelope.method_name,
            "inputs_hash": envelope.inputs_hash,
            "validation_status": envelope.validation_status.value,
            "is_safety_critical": envelope.is_safety_critical,
            "is_synthetic_demo": envelope.is_synthetic_demo,
        },
    )
    db.commit()


# ---------------------------------------------------------------------------
# Engine capabilities & explicitly labeled demonstration models
# ---------------------------------------------------------------------------


@router.get("/engines", response_model=EngineCapabilitiesResponse)
def list_engine_capabilities(
    project_id: UUID,
    revision_id: UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EngineCapabilitiesResponse:
    """Report live runtime availability of NumPy/SciPy DSM, Pint, OpenSeesPy, and code design."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    return get_engine_capabilities()


@router.get("/demonstrations", response_model=list[DemonstrationModelResponse])
def list_demonstration_models(
    project_id: UUID,
    revision_id: UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[DemonstrationModelResponse]:
    """Return clearly scoped synthetic DEMONSTRATION models (opt-in only, never auto-run)."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    return build_demonstration_models()


# ---------------------------------------------------------------------------
# Stage 2: Input validation  |  Stage 3: Analysis execution (2D Frame DSM)
# ---------------------------------------------------------------------------


@router.post("/model/validate", response_model=ModelValidationResponse)
def validate_model_endpoint(
    project_id: UUID,
    revision_id: UUID,
    payload: StructuralModelRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ModelValidationResponse:
    """Stage 2: Validate completeness, Pint units, geometry, connectivity, and static stability."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    report, _ = validate_structural_model(payload)
    return report


@router.post("/model/analyze", response_model=CalculationEnvelope)
def analyze_frame_model_endpoint(
    project_id: UUID,
    revision_id: UUID,
    payload: StructuralModelRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Stage 3: Solve a validated 2D structural model via NumPy/SciPy Direct Stiffness Method."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)

    linked_ids = [m.linked_element_id for m in payload.members if m.linked_element_id is not None]
    _validate_linked_elements(db, project_id=project_id, element_ids=linked_ids)

    try:
        envelope = run_frame_2d_analysis(
            project_id=project_id,
            revision_id=revision_id,
            payload=payload,
            executed_by=current_user.id,
        )
    except ModelValidationFailedError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="MODEL_VALIDATION_FAILED",
            message="Structural model failed Stage 2 validation checks; resolve errors before running analysis.",
            details=exc.validation_payload,
            recoverable=True,
        ) from exc
    except (UnitValidationError, ValueError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNIT_VALIDATION_ERROR",
            message=str(exc),
            details={"module": "structural", "check": "frame-2d-dsm"},
            recoverable=True,
        ) from exc
    except (EquilibriumCheckError, RuntimeError) as exc:
        raise CivilAIError(
            status_code=500,
            error_code="VERIFICATION_FAILED",
            message=str(exc),
            details={"module": "structural", "check": "frame-2d-dsm"},
            recoverable=False,
        ) from exc

    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.frame_2d_analyzed",
    )
    return envelope


# ---------------------------------------------------------------------------
# Stage 4: Stored runs list & calculation reports
# ---------------------------------------------------------------------------


@router.get("/runs", response_model=list[StructuralRunSummary])
def list_structural_runs(
    project_id: UUID,
    revision_id: UUID,
    include_all_revisions: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[StructuralRunSummary]:
    """List persisted structural calculation runs with honest classification labels."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)

    stmt = select(CalcRun).where(
        CalcRun.project_id == project_id,
        CalcRun.module == ModuleName.STRUCTURAL,
    )
    if not include_all_revisions:
        stmt = stmt.where(CalcRun.revision_id == revision_id)
    runs = list(db.scalars(stmt.order_by(desc(CalcRun.executed_at)).limit(limit)).all())

    summaries: list[StructuralRunSummary] = []
    for run in runs:
        latest_ap = db.scalar(
            select(ApprovalRecord)
            .where(ApprovalRecord.calc_run_id == run.id)
            .order_by(desc(ApprovalRecord.decided_at))
            .limit(1)
        )
        outputs = run.outputs_json or {}
        inputs = run.inputs_json or {}
        model_name_raw = inputs.get("model_name")
        model_name = (
            model_name_raw.get("value")
            if isinstance(model_name_raw, dict)
            else model_name_raw
        )
        ind_raw = outputs.get("independent_check")
        ind_val = ind_raw.get("value") if isinstance(ind_raw, dict) else ind_raw
        has_ind = isinstance(ind_val, dict)
        ind_passed = bool(ind_val.get("passed")) if has_ind else None

        summaries.append(
            StructuralRunSummary(
                calc_run_id=run.id,
                project_id=run.project_id,
                revision_id=run.revision_id,
                method_name=run.method_name,
                method_version=run.method_version,
                software_engine=run.software_engine,
                model_name=str(model_name) if model_name is not None else None,
                result_classification=classify_result_label(
                    is_synthetic_demo=run.is_synthetic_demo,
                    validation_status=run.validation_status,
                    outputs=outputs,
                ),
                validation_status=run.validation_status,
                is_safety_critical=run.is_safety_critical,
                is_synthetic_demo=run.is_synthetic_demo,
                has_independent_check=has_ind,
                independent_check_passed=ind_passed,
                warning_count=len(run.warnings_json or []),
                inputs_hash=run.inputs_hash,
                executed_by=run.executed_by,
                executed_at=run.executed_at,
                latest_approval_decision=latest_ap.decision if latest_ap else None,
                latest_reviewer_role=latest_ap.reviewer_role.value if latest_ap else None,
                latest_decided_at=latest_ap.decided_at if latest_ap else None,
            )
        )
    return summaries


@router.get("/runs/{calc_run_id}/report")
def get_structural_run_report(
    project_id: UUID,
    revision_id: UUID,
    calc_run_id: UUID,
    format: Literal["html", "markdown", "json"] = Query(default="html"),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
):
    """Export a self-contained structural calculation report (HTML, Markdown, or JSON)."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    calc_run = get_calc_run_or_404(db, project_id=project_id, calc_run_id=calc_run_id)
    if calc_run.module != ModuleName.STRUCTURAL:
        raise CivilAIError(
            status_code=404,
            error_code="CALC_RUN_NOT_FOUND",
            message="Structural calculation run not found in this project.",
        )
    resp = build_calc_run_response(db, calc_run)

    if format == "json":
        payload = resp.model_dump(mode="json")
        payload["result_classification"] = classify_result_label(
            is_synthetic_demo=resp.is_synthetic_demo,
            validation_status=resp.validation_status,
            outputs=resp.outputs,
        ).value
        return payload
    if format == "markdown":
        md = generate_calculation_report_markdown(resp)
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="structural-report-{calc_run_id}.md"',
                "X-Inputs-SHA256": resp.inputs_hash,
            },
        )
    html_doc = generate_calculation_report_html(resp)
    return HTMLResponse(
        content=html_doc,
        headers={
            "X-Inputs-SHA256": resp.inputs_hash,
        },
    )


# ---------------------------------------------------------------------------
# Existing determinate quick-check routes (backward-compatible)
# ---------------------------------------------------------------------------


@router.post("/checks/beam-2d", response_model=CalculationEnvelope)
def run_beam_2d_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Beam2DCheckRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Execute unit-checked 2D determinate Euler-Bernoulli beam equilibrium & optional deflection check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})

    try:
        envelope = check_determinate_beam_2d(
            project_id=project_id,
            revision_id=revision_id,
            payload=payload,
            executed_by=current_user.id,
        )
    except UnitValidationError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNIT_VALIDATION_ERROR",
            message=str(exc),
            details={"module": "structural", "check": "beam-2d"},
            recoverable=True,
        ) from exc
    except EquilibriumCheckError as exc:
        raise CivilAIError(
            status_code=500,
            error_code="VERIFICATION_FAILED",
            message=str(exc),
            details={"module": "structural", "check": "beam-2d"},
            recoverable=False,
        ) from exc

    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.beam_2d_checked",
    )
    return envelope


@router.post("/checks/tributary-loads", response_model=CalculationEnvelope)
def run_tributary_load_check(
    project_id: UUID,
    revision_id: UUID,
    payload: TributaryLoadRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Compile unfactored gravity line load from explicit user-supplied area loads and tributary width."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})

    try:
        envelope = compile_tributary_gravity_loads(
            project_id=project_id,
            revision_id=revision_id,
            payload=payload,
            executed_by=current_user.id,
        )
    except UnitValidationError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNIT_VALIDATION_ERROR",
            message=str(exc),
            details={"module": "structural", "check": "tributary-loads"},
            recoverable=True,
        ) from exc
    except EquilibriumCheckError as exc:
        raise CivilAIError(
            status_code=500,
            error_code="VERIFICATION_FAILED",
            message=str(exc),
            details={"module": "structural", "check": "tributary-loads"},
            recoverable=False,
        ) from exc

    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.tributary_loads_compiled",
    )
    return envelope


@router.post("/is/beam-lsm", response_model=CalculationEnvelope)
def run_is456_beam_lsm_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is456BeamCheckRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Preliminary IS 456:2000 (Am. 1-6) singly reinforced rectangular RC beam LSM check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is456_beam_lsm_check(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is456_beam_lsm_checked",
    )
    return envelope


@router.post("/is/short-column", response_model=CalculationEnvelope)
def run_is456_short_column_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is456ColumnCheckRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Preliminary IS 456:2000 Cl. 39.3 / 25.4 short axially loaded RC column check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is456_short_column_check(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is456_short_column_checked",
    )
    return envelope


@router.post("/is/load-combinations", response_model=CalculationEnvelope)
def run_is875_load_combinations(
    project_id: UUID,
    revision_id: UUID,
    payload: Is875LoadCombinationsRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Generate IS 456:2000 Table 18 / IS 875 limit state load combinations from explicit inputs."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    try:
        envelope = compute_is875_load_combinations(
            project_id=project_id,
            revision_id=revision_id,
            payload=payload,
            executed_by=current_user.id,
        )
    except UnitValidationError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNIT_VALIDATION_ERROR",
            message=str(exc),
            details={"module": "structural", "check": "is-load-combinations"},
            recoverable=True,
        ) from exc
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is_load_combinations_generated",
    )
    return envelope


@router.post("/is/seismic-base-shear", response_model=CalculationEnvelope)
def run_is1893_base_shear_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is1893BaseShearRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Preliminary IS 1893 (Part 1):2016 equivalent static base shear check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is1893_base_shear(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is1893_base_shear_checked",
    )
    return envelope


@router.post("/is/beam-detailed", response_model=CalculationEnvelope)
def run_is456_beam_detailed_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is456BeamDetailedRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """IS 456:2000 Annex G.1.2 doubly reinforced flexure + Cl. 40.4 vertical stirrup design."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is456_beam_detailed_check(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is456_beam_detailed_checked",
    )
    return envelope


@router.post("/is/wind-load", response_model=CalculationEnvelope)
def run_is875_wind_load_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is875WindLoadRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """IS 875 (Part 3):2015 static design wind speed, pressure & optional force check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is875_wind_load(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is875_wind_load_checked",
    )
    return envelope


@router.post("/is/bearing-capacity", response_model=CalculationEnvelope)
def run_is6403_bearing_capacity_check(
    project_id: UUID,
    revision_id: UUID,
    payload: Is6403BearingCapacityRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """IS 6403:1981 (Am. 1 & 2) shallow foundation shear bearing capacity check."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER},
    )
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    linked_ids = _validate_linked_elements(
        db, project_id=project_id, element_ids=payload.linked_element_ids
    )
    if linked_ids != payload.linked_element_ids:
        payload = payload.model_copy(update={"linked_element_ids": linked_ids})
    envelope = compute_is6403_bearing_capacity(
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        executed_by=current_user.id,
    )
    _persist_calc_run(
        db,
        request=request,
        actor=current_user,
        envelope=envelope,
        action="structural.is6403_bearing_capacity_checked",
    )
    return envelope


def _run_and_persist_is(
    *,
    db: Session,
    request: Request,
    current_user: User,
    project_id: UUID,
    revision_id: UUID,
    linked_element_ids: list[UUID],
    action: str,
    envelope_fn,
    allow_estimator: bool = False,
) -> CalculationEnvelope:
    roles = {UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER}
    if allow_estimator:
        roles.add(UserRole.ESTIMATOR)
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=roles)
    _ensure_revision_exists(db, project_id=project_id, revision_id=revision_id)
    _validate_linked_elements(db, project_id=project_id, element_ids=linked_element_ids)
    try:
        envelope = envelope_fn()
    except ValueError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="ENGINEERING_INPUT_ERROR",
            message=str(exc),
            recoverable=True,
        ) from exc
    _persist_calc_run(db, request=request, actor=current_user, envelope=envelope, action=action)
    return envelope


@router.post("/is/torsion", response_model=CalculationEnvelope)
def run_is456_torsion(
    project_id: UUID, revision_id: UUID, payload: Is456TorsionCheckRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is456_torsion_checked",
        envelope_fn=lambda: compute_is456_torsion_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/t-beam", response_model=CalculationEnvelope)
def run_is456_t_beam(
    project_id: UUID, revision_id: UUID, payload: Is456TBeamRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is456_t_beam_checked",
        envelope_fn=lambda: compute_is456_flanged_beam_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/biaxial-column", response_model=CalculationEnvelope)
def run_is456_biaxial_column(
    project_id: UUID, revision_id: UUID, payload: Is456BiaxialColumnRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is456_biaxial_column_checked",
        envelope_fn=lambda: compute_is456_biaxial_slender_column_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/ductile-is13920", response_model=CalculationEnvelope)
def run_is13920_ductile(
    project_id: UUID, revision_id: UUID, payload: Is13920DuctileCheckRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is13920_ductile_checked",
        envelope_fn=lambda: compute_is13920_ductile_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/seismic-distribution", response_model=CalculationEnvelope)
def run_is1893_distribution(
    project_id: UUID, revision_id: UUID, payload: Is1893DistributionRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is1893_distribution_checked",
        envelope_fn=lambda: compute_is1893_distribution_and_drift(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/wind-gust", response_model=CalculationEnvelope)
def run_is875_gust(
    project_id: UUID, revision_id: UUID, payload: Is875GustCheckRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is875_gust_checked",
        envelope_fn=lambda: compute_is875_gust_factor(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/steel-member", response_model=CalculationEnvelope)
def run_is800_steel(
    project_id: UUID, revision_id: UUID, payload: Is800SteelCheckRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is800_steel_checked",
        envelope_fn=lambda: compute_is800_steel_member_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/mix-design", response_model=CalculationEnvelope)
def run_is10262_mix(
    project_id: UUID, revision_id: UUID, payload: Is10262MixDesignRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is10262_mix_designed",
        envelope_fn=lambda: compute_is10262_mix_design(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/soil-classification", response_model=CalculationEnvelope)
def run_is1498_soil(
    project_id: UUID, revision_id: UUID, payload: Is1498SoilClassRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is1498_soil_classified",
        envelope_fn=lambda: compute_is1498_soil_classification(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/settlement", response_model=CalculationEnvelope)
def run_is8009_settlement(
    project_id: UUID, revision_id: UUID, payload: Is8009SettlementRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is8009_settlement_checked",
        envelope_fn=lambda: compute_is8009_elastic_settlement(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/pile-capacity", response_model=CalculationEnvelope)
def run_is2911_pile(
    project_id: UUID, revision_id: UUID, payload: Is2911PileCapacityRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="structural.is2911_pile_checked",
        envelope_fn=lambda: compute_is2911_pile_capacity(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/is/qto-deductions", response_model=CalculationEnvelope)
def run_is1200_deductions(
    project_id: UUID, revision_id: UUID, payload: Is1200DeductionRequest, request: Request,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    return _run_and_persist_is(
        db=db, request=request, current_user=current_user, project_id=project_id, revision_id=revision_id,
        linked_element_ids=payload.linked_element_ids, action="qto_cost.is1200_deductions_checked",
        allow_estimator=True,
        envelope_fn=lambda: compute_is1200_deduction_check(project_id=project_id, revision_id=revision_id, payload=payload, executed_by=current_user.id),
    )


@router.post("/code-design")
def code_design_not_configured(project_id: str, revision_id: str) -> None:
    """Honest stub: full certified multi-standard code design (IS 800, IS 13920, ACI, Eurocode) is not configured."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message=(
            "Full automated code design (doubly reinforced/flanged/torsion RC, IS 13920 ductile detailing, "
            "IS 800 steel, IS 6403 foundations, ACI/Eurocode) is not configured. Preliminary IS 456/875/1893 "
            "checks are available under /structural/is/* and require qualified engineer review."
        ),
        details={
            "project_id": project_id,
            "revision_id": revision_id,
            "module": "structural",
            "capability": "code-design",
        },
        recoverable=False,
    )
