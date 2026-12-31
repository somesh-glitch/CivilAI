"""Domain rules and persistence helpers for calculation runs and engineer approvals."""

from __future__ import annotations

import hmac
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.core.security import can_approve_safety_critical
from app.modules.projects.models import User
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.modules.validation.schemas import (
    ApprovalDecisionRequest,
    ApprovalRecordResponse,
    CalcRunResponse,
    ReviewQueueItem,
)
from app.shared.enums import UserRole, ValidationStatus
from app.shared.envelope import CalculationEnvelope

NON_DECIDABLE_STATUSES: frozenset[ValidationStatus] = frozenset(
    {
        ValidationStatus.STALE_SUPERSEDED,
        ValidationStatus.VERIFICATION_FAILED,
        ValidationStatus.NOT_RUN,
        ValidationStatus.REJECTED_BY_ENGINEER,
    }
)


def enforce_decision_rules(
    *,
    is_safety_critical: bool,
    current_status: ValidationStatus,
    stored_inputs_hash: str,
    reviewer_role: UserRole,
    reviewed_inputs_hash: str,
    rationale: str,
) -> None:
    """Enforce RBAC, lifecycle state, rationale, and inputs_hash integrity rules.

    Raises CivilAIError on any policy violation:
      - 403 FORBIDDEN_ROLE: non-ENGINEER role deciding a safety-critical run
      - 409 INVALID_STATE_FOR_APPROVAL: stale, failed, not-run, or already-rejected run
      - 400 RATIONALE_REQUIRED: empty or whitespace-only rationale
      - 409 INPUTS_HASH_MISMATCH: reviewed_inputs_hash differs from stored inputs_hash
    """
    if is_safety_critical and not can_approve_safety_critical(reviewer_role):
        raise CivilAIError(
            status_code=403,
            error_code="FORBIDDEN_ROLE",
            message="Only a licensed ENGINEER role may approve or reject a safety-critical calculation run.",
            details={
                "reviewer_role": reviewer_role.value,
                "required_role": UserRole.ENGINEER.value,
            },
        )

    if current_status in NON_DECIDABLE_STATUSES:
        raise CivilAIError(
            status_code=409,
            error_code="INVALID_STATE_FOR_APPROVAL",
            message=f"Calculation run in status '{current_status.value}' cannot be approved or decided.",
            details={"current_status": current_status.value},
        )

    if not rationale or not rationale.strip():
        raise CivilAIError(
            status_code=400,
            error_code="RATIONALE_REQUIRED",
            message="A non-empty engineering rationale is required for approval or rejection.",
        )

    normalized_reviewed = reviewed_inputs_hash.strip().lower()
    normalized_stored = stored_inputs_hash.strip().lower()
    if not hmac.compare_digest(normalized_reviewed, normalized_stored):
        raise CivilAIError(
            status_code=409,
            error_code="INPUTS_HASH_MISMATCH",
            message="The reviewed_inputs_hash does not match the stored calculation inputs_hash.",
            details={
                "expected_inputs_hash": stored_inputs_hash,
                "reviewed_inputs_hash": reviewed_inputs_hash,
            },
        )


def persist_calc_run(db: Session, envelope: CalculationEnvelope) -> CalcRun:
    """Persist a CalculationEnvelope and its linked element traceability rows.

    Flushes changes without committing so callers can commit atomically alongside
    audit events or module-specific records.
    """
    calc_run = CalcRun(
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
        assumptions_json=list(envelope.assumptions),
        limitations_json=list(envelope.limitations),
        warnings_json=[w.model_dump(mode="json") for w in envelope.warnings],
        inputs_hash=envelope.inputs_hash,
        is_safety_critical=envelope.is_safety_critical,
        is_synthetic_demo=envelope.is_synthetic_demo,
        validation_status=envelope.validation_status,
        stale_reason=envelope.stale_reason,
        executed_by=envelope.executed_by,
        executed_at=envelope.executed_at,
    )
    db.add(calc_run)
    db.flush()

    for element_id in dict.fromkeys(envelope.linked_element_ids):
        db.add(CalcRunElement(calc_run_id=calc_run.id, element_id=element_id))

    db.flush()
    return calc_run


def get_calc_run_or_404(
    db: Session,
    *,
    project_id: uuid.UUID,
    calc_run_id: uuid.UUID,
) -> CalcRun:
    """Fetch a CalcRun scoped strictly to project_id or raise HTTP 404."""
    calc_run = db.get(CalcRun, calc_run_id)
    if calc_run is None or calc_run.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="CALC_RUN_NOT_FOUND",
            message="Calculation run not found in this project.",
        )
    return calc_run


def build_calc_run_response(db: Session, calc_run: CalcRun) -> CalcRunResponse:
    """Assemble CalcRunResponse with linked element IDs and approval history."""
    element_ids = list(
        db.scalars(
            select(CalcRunElement.element_id).where(CalcRunElement.calc_run_id == calc_run.id)
        ).all()
    )
    approval_rows = list(
        db.scalars(
            select(ApprovalRecord)
            .where(ApprovalRecord.calc_run_id == calc_run.id)
            .order_by(desc(ApprovalRecord.decided_at))
        ).all()
    )
    approvals = [ApprovalRecordResponse.model_validate(row) for row in approval_rows]
    return CalcRunResponse(
        calc_run_id=calc_run.id,
        project_id=calc_run.project_id,
        revision_id=calc_run.revision_id,
        module=calc_run.module,
        method_name=calc_run.method_name,
        method_version=calc_run.method_version,
        standard_ref=calc_run.standard_ref,
        software_engine=calc_run.software_engine,
        inputs=calc_run.inputs_json,
        outputs=calc_run.outputs_json,
        assumptions=calc_run.assumptions_json,
        limitations=calc_run.limitations_json,
        warnings=calc_run.warnings_json,
        inputs_hash=calc_run.inputs_hash,
        is_safety_critical=calc_run.is_safety_critical,
        is_synthetic_demo=calc_run.is_synthetic_demo,
        validation_status=calc_run.validation_status,
        stale_reason=calc_run.stale_reason,
        linked_element_ids=element_ids,
        executed_by=calc_run.executed_by,
        executed_at=calc_run.executed_at,
        latest_approval=approvals[0] if approvals else None,
        approvals=approvals,
    )


def list_review_queue(
    db: Session,
    *,
    project_id: uuid.UUID,
    limit: int = 100,
) -> list[ReviewQueueItem]:
    """List calculation runs currently awaiting licensed engineer review."""
    counts_subq = (
        select(
            CalcRunElement.calc_run_id,
            func.count(CalcRunElement.element_id).label("element_count"),
        )
        .group_by(CalcRunElement.calc_run_id)
        .subquery()
    )
    rows = db.execute(
        select(CalcRun, func.coalesce(counts_subq.c.element_count, 0))
        .outerjoin(counts_subq, counts_subq.c.calc_run_id == CalcRun.id)
        .where(
            CalcRun.project_id == project_id,
            CalcRun.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        )
        .order_by(desc(CalcRun.executed_at))
        .limit(limit)
    ).all()
    return [
        ReviewQueueItem(
            calc_run_id=run.id,
            project_id=run.project_id,
            revision_id=run.revision_id,
            module=run.module,
            method_name=run.method_name,
            method_version=run.method_version,
            software_engine=run.software_engine,
            inputs_hash=run.inputs_hash,
            is_safety_critical=run.is_safety_critical,
            is_synthetic_demo=run.is_synthetic_demo,
            validation_status=run.validation_status,
            warning_count=len(run.warnings_json or []),
            linked_element_count=int(element_count),
            executed_by=run.executed_by,
            executed_at=run.executed_at,
        )
        for run, element_count in rows
    ]


def record_approval_decision(
    db: Session,
    *,
    calc_run: CalcRun,
    payload: ApprovalDecisionRequest,
    reviewer: User,
    reviewer_role: UserRole,
) -> ApprovalRecord:
    """Validate and append an immutable ApprovalRecord, updating CalcRun.validation_status.

    Flushes without committing so callers can persist the audit event atomically.
    """
    enforce_decision_rules(
        is_safety_critical=calc_run.is_safety_critical,
        current_status=calc_run.validation_status,
        stored_inputs_hash=calc_run.inputs_hash,
        reviewer_role=reviewer_role,
        reviewed_inputs_hash=payload.reviewed_inputs_hash,
        rationale=payload.rationale,
    )

    approval = ApprovalRecord(
        id=new_uuid7(),
        project_id=calc_run.project_id,
        revision_id=calc_run.revision_id,
        calc_run_id=calc_run.id,
        reviewed_inputs_hash=payload.reviewed_inputs_hash.strip().lower(),
        decision=payload.decision,
        reviewer_user_id=reviewer.id,
        reviewer_role=reviewer_role,
        license_ref_snapshot=reviewer.license_ref,
        rationale=payload.rationale.strip(),
    )
    db.add(approval)
    calc_run.validation_status = ValidationStatus(payload.decision)
    db.flush()
    return approval
