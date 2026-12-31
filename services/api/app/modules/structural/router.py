"""FastAPI router for deterministic structural checks and honest 501 integration stubs.

Note: `/opensees/analyze` already exists in `app.main` and is intentionally not duplicated here.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.modules.projects.models import Element, ProjectRevision, User
from app.modules.structural.schemas import Beam2DCheckRequest, TributaryLoadRequest
from app.modules.structural.service import (
    EquilibriumCheckError,
    check_determinate_beam_2d,
    compile_tributary_gravity_loads,
)
from app.modules.validation.models import CalcRun, CalcRunElement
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
    for element_id in envelope.linked_element_ids:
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
        },
    )
    db.commit()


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


@router.post("/code-design")
def code_design_not_configured(project_id: str, revision_id: str) -> None:
    """Honest stub: never invent code-compliant RC/steel/foundation design outputs."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message=(
            "Structural code capacity design (IS/ACI/Eurocode) is not configured. "
            "Requires a licensed engineer-verified design module."
        ),
        details={
            "project_id": project_id,
            "revision_id": revision_id,
            "module": "structural",
            "capability": "code-design",
        },
        recoverable=False,
    )
