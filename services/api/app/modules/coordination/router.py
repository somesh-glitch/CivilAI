"""Cross-Module Coordination, Revision Impact & Issues FastAPI router."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.coordination.models import (
    ChangeImpactRecord,
    ElementChangeEvent,
    Issue,
    IssueElement,
)
from app.modules.coordination.schemas import (
    AcknowledgeImpactRequest,
    AnalyzeImpactRequest,
    ChangeImpactRecordResponse,
    ElementChangeEventResponse,
    ElementTraceabilityResponse,
    IssueCreateRequest,
    IssueResponse,
    IssueUpdateRequest,
    RevisionImpactReportResponse,
)
from app.modules.coordination.service import (
    _to_change_event_response,
    _to_impact_response,
    analyze_and_record_revision_impact,
    get_element_traceability,
    get_revision_impact_report,
)
from app.modules.projects.models import Element, ProjectRevision, User
from app.shared.enums import IssueStatus, ModuleName, UserRole

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["coordination"])

_MUTATION_ROLES = {UserRole.OWNER, UserRole.COORDINATOR, UserRole.ENGINEER}


@router.post("/coordination/analyze-impact", response_model=RevisionImpactReportResponse)
def analyze_impact(
    project_id: uuid.UUID,
    payload: AnalyzeImpactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RevisionImpactReportResponse:
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=_MUTATION_ROLES)
    corr_raw = getattr(request.state, "correlation_id", None)
    try:
        corr_id = uuid.UUID(str(corr_raw)) if corr_raw else new_uuid7()
    except ValueError:
        corr_id = new_uuid7()
    report = analyze_and_record_revision_impact(
        db,
        project_id=project_id,
        new_revision_id=payload.new_revision_id,
        previous_revision_id=payload.previous_revision_id,
        actor=current_user,
        correlation_id=corr_id,
    )
    db.commit()
    return report


@router.get(
    "/coordination/revisions/{revision_id}/impact",
    response_model=RevisionImpactReportResponse,
)
def revision_impact_report(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RevisionImpactReportResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    return get_revision_impact_report(db, project_id=project_id, new_revision_id=revision_id)


@router.get(
    "/coordination/notifications",
    response_model=list[ChangeImpactRecordResponse],
)
def list_change_notifications(
    project_id: uuid.UUID,
    unread_only: bool = Query(default=False),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ChangeImpactRecordResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    revs = db.scalars(select(ProjectRevision).where(ProjectRevision.project_id == project_id)).all()
    rev_numbers = {r.id: r.rev_number for r in revs}

    stmt = (
        select(ChangeImpactRecord)
        .where(ChangeImpactRecord.project_id == project_id)
        .order_by(desc(ChangeImpactRecord.created_at))
    )
    if unread_only:
        stmt = stmt.where(ChangeImpactRecord.is_read.is_(False))
    rows = db.scalars(stmt).all()
    return [_to_impact_response(r, rev_numbers) for r in rows]


@router.patch(
    "/coordination/impacts/{impact_id}",
    response_model=ChangeImpactRecordResponse,
)
def acknowledge_impact(
    project_id: uuid.UUID,
    impact_id: uuid.UUID,
    payload: AcknowledgeImpactRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ChangeImpactRecordResponse:
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=_MUTATION_ROLES)
    rec = db.get(ChangeImpactRecord, impact_id)
    if rec is None or rec.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="IMPACT_RECORD_NOT_FOUND",
            message="Change impact record not found in this project.",
        )
    rec.review_status = payload.review_status
    rec.is_read = True
    rec.acknowledged_by = current_user.id
    rec.acknowledged_at = datetime.now(UTC)
    rec.acknowledgement_note = payload.acknowledgement_note

    record_audit_event(
        db,
        request=request,
        module=ModuleName.COORDINATION,
        action="CHANGE_IMPACT_ACKNOWLEDGED",
        entity_type="change_impact_record",
        entity_id=rec.id,
        actor=current_user,
        project_id=project_id,
        revision_id=rec.new_revision_id,
        payload={
            "review_status": rec.review_status,
            "affected_module": rec.affected_module.value,
            "note": "Acknowledgement does NOT recalculate or approve engineering outputs.",
        },
    )
    db.commit()
    db.refresh(rec)

    revs = db.scalars(select(ProjectRevision).where(ProjectRevision.project_id == project_id)).all()
    return _to_impact_response(rec, {r.id: r.rev_number for r in revs})


@router.get(
    "/coordination/elements/{element_id}/traceability",
    response_model=ElementTraceabilityResponse,
)
def element_traceability(
    project_id: uuid.UUID,
    element_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ElementTraceabilityResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    return get_element_traceability(db, project_id=project_id, element_id=element_id)


@router.get(
    "/coordination/change-history",
    response_model=list[ElementChangeEventResponse],
)
def project_change_history(
    project_id: uuid.UUID,
    limit: int = Query(default=200, ge=1, le=500),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ElementChangeEventResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    events = db.scalars(
        select(ElementChangeEvent)
        .where(ElementChangeEvent.project_id == project_id)
        .order_by(desc(ElementChangeEvent.created_at))
        .limit(limit)
    ).all()
    return [_to_change_event_response(e) for e in events]


def _issue_response(db: Session, issue: Issue) -> IssueResponse:
    eids = list(
        db.scalars(select(IssueElement.element_id).where(IssueElement.issue_id == issue.id)).all()
    )
    return IssueResponse(
        id=issue.id,
        project_id=issue.project_id,
        revision_id=issue.revision_id,
        title=issue.title,
        description=issue.description,
        category=issue.category,
        severity=issue.severity,
        status=issue.status,
        assigned_role=issue.assigned_role,
        linked_calc_run_id=issue.linked_calc_run_id,
        element_ids=eids,
        created_at=issue.created_at,
        resolved_at=issue.resolved_at,
    )


@router.get("/issues", response_model=list[IssueResponse])
def list_issues(
    project_id: uuid.UUID,
    status: IssueStatus | None = Query(default=None),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[IssueResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    stmt = select(Issue).where(Issue.project_id == project_id).order_by(desc(Issue.created_at))
    if status is not None:
        stmt = stmt.where(Issue.status == status)
    return [_issue_response(db, i) for i in db.scalars(stmt).all()]


@router.post("/issues", response_model=IssueResponse, status_code=201)
def create_issue(
    project_id: uuid.UUID,
    payload: IssueCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IssueResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    if current_user.global_role == UserRole.VIEWER:
        raise CivilAIError(
            status_code=403,
            error_code="FORBIDDEN_ROLE",
            message="VIEWER accounts cannot create issues.",
        )
    rev = db.get(ProjectRevision, payload.revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(status_code=404, error_code="REVISION_NOT_FOUND", message="Revision not found.")

    issue = Issue(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=payload.revision_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        category=payload.category,
        severity=payload.severity,
        status=IssueStatus.OPEN,
        assigned_role=payload.assigned_role,
        linked_calc_run_id=payload.linked_calc_run_id,
        created_by=current_user.id,
    )
    db.add(issue)
    db.flush()

    for eid in set(payload.element_ids):
        el = db.get(Element, eid)
        if el is None or el.project_id != project_id:
            raise CivilAIError(
                status_code=404,
                error_code="ELEMENT_NOT_FOUND",
                message=f"Element {eid} not found in this project.",
            )
        db.add(IssueElement(issue_id=issue.id, element_id=eid))

    record_audit_event(
        db,
        request=request,
        module=ModuleName.COORDINATION,
        action="ISSUE_CREATED",
        entity_type="issue",
        entity_id=issue.id,
        actor=current_user,
        project_id=project_id,
        revision_id=payload.revision_id,
        payload={"title": issue.title, "category": issue.category},
    )
    db.commit()
    db.refresh(issue)
    return _issue_response(db, issue)


@router.patch("/issues/{issue_id}", response_model=IssueResponse)
def update_issue(
    project_id: uuid.UUID,
    issue_id: uuid.UUID,
    payload: IssueUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IssueResponse:
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=_MUTATION_ROLES)
    issue = db.get(Issue, issue_id)
    if issue is None or issue.project_id != project_id:
        raise CivilAIError(status_code=404, error_code="ISSUE_NOT_FOUND", message="Issue not found.")
    updates = payload.model_dump(exclude_unset=True)
    for field, val in updates.items():
        setattr(issue, field, val)
    if payload.status in {IssueStatus.RESOLVED, IssueStatus.CLOSED} and issue.resolved_at is None:
        issue.resolved_at = datetime.now(UTC)

    record_audit_event(
        db,
        request=request,
        module=ModuleName.COORDINATION,
        action="ISSUE_UPDATED",
        entity_type="issue",
        entity_id=issue.id,
        actor=current_user,
        project_id=project_id,
        revision_id=issue.revision_id,
        payload={k: str(v) for k, v in updates.items()},
    )
    db.commit()
    db.refresh(issue)
    return _issue_response(db, issue)
