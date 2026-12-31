"""Validation, calculation run read API, review queue, and engineer approval gate routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.modules.projects.models import User
from app.modules.validation.schemas import (
    ApprovalDecisionRequest,
    ApprovalRecordResponse,
    CalcRunResponse,
    ReviewQueueItem,
)
from app.modules.validation.service import (
    build_calc_run_response,
    get_calc_run_or_404,
    list_review_queue,
    record_approval_decision,
)
from app.shared.enums import ModuleName, UserRole

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["validation"])


@router.get("/calc-runs/{calc_run_id}", response_model=CalcRunResponse)
def get_calc_run(
    project_id: uuid.UUID,
    calc_run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalcRunResponse:
    """Return full calculation transparency envelope and approval history."""
    require_project_role(db, project_id=project_id, user=current_user)
    calc_run = get_calc_run_or_404(db, project_id=project_id, calc_run_id=calc_run_id)
    return build_calc_run_response(db, calc_run)


@router.get("/review-queue", response_model=list[ReviewQueueItem])
def get_review_queue(
    project_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ReviewQueueItem]:
    """List calculation runs awaiting licensed engineer review."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.ENGINEER, UserRole.OWNER, UserRole.COORDINATOR},
    )
    return list_review_queue(db, project_id=project_id, limit=limit)


@router.post(
    "/calc-runs/{calc_run_id}/decisions",
    response_model=ApprovalRecordResponse,
    status_code=201,
)
def submit_approval_decision(
    project_id: uuid.UUID,
    calc_run_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ApprovalRecordResponse:
    """Record an append-only engineer approval or rejection decision."""
    member = require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={
            UserRole.ENGINEER,
            UserRole.OWNER,
            UserRole.COORDINATOR,
            UserRole.ESTIMATOR,
        },
    )
    calc_run = get_calc_run_or_404(db, project_id=project_id, calc_run_id=calc_run_id)
    approval = record_approval_decision(
        db,
        calc_run=calc_run,
        payload=payload,
        reviewer=current_user,
        reviewer_role=member.role,
    )
    record_audit_event(
        db,
        request=request,
        module=ModuleName.VALIDATION,
        action=f"CALC_RUN_{approval.decision}",
        entity_type="calc_run",
        entity_id=calc_run.id,
        actor=current_user,
        project_id=project_id,
        revision_id=calc_run.revision_id,
        payload={
            "approval_record_id": str(approval.id),
            "decision": approval.decision,
            "reviewed_inputs_hash": approval.reviewed_inputs_hash,
            "reviewer_role": member.role.value,
            "license_ref_snapshot": approval.license_ref_snapshot,
            "is_safety_critical": calc_run.is_safety_critical,
        },
    )
    db.commit()
    db.refresh(approval)
    return ApprovalRecordResponse.model_validate(approval)
