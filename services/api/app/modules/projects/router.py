"""Projects, revisions, elements, revision diff, and audit trail routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.coordination.models import Issue
from app.modules.projects.models import (
    Artifact,
    AuditEvent,
    Building,
    Element,
    ElementExternalRef,
    ElementVersion,
    Project,
    ProjectMember,
    ProjectRevision,
    User,
)
from app.modules.projects.schemas import (
    AuditEventResponse,
    BuildingCreateRequest,
    BuildingResponse,
    ElementVersionResponse,
    ProjectCreateRequest,
    ProjectEntityCountsResponse,
    ProjectResponse,
    ProjectUpdateRequest,
    RevisionCreateRequest,
    RevisionDiffResponse,
    RevisionResponse,
)
from app.modules.qto_cost.models import CostCatalog, CostCatalogItem, QtoLine, QtoSnapshot
from app.modules.schedule_4d.models import ScheduleTask, ScheduleVersion
from app.modules.validation.models import ApprovalRecord, CalcRun
from app.shared.enums import DataOrigin, ElementChangeType, ModuleName, RevisionStatus, UserRole

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _project_response(db: Session, proj: Project) -> ProjectResponse:
    latest_rev = db.scalar(
        select(ProjectRevision)
        .where(ProjectRevision.project_id == proj.id)
        .order_by(desc(ProjectRevision.rev_number))
        .limit(1)
    )
    return ProjectResponse(
        id=proj.id,
        project_code=proj.project_code,
        name=proj.name,
        building_type=proj.building_type,
        description=proj.description,
        design_code_ref=proj.design_code_ref,
        site_crs_epsg=proj.site_crs_epsg,
        default_currency=proj.default_currency,
        is_synthetic_demo=proj.is_synthetic_demo,
        created_at=proj.created_at,
        active_revision_id=latest_rev.id if latest_rev else None,
        active_rev_number=latest_rev.rev_number if latest_rev else None,
    )


def _revision_response(rev: ProjectRevision) -> RevisionResponse:
    return RevisionResponse(
        id=rev.id,
        project_id=rev.project_id,
        rev_number=rev.rev_number,
        parent_revision_id=rev.parent_revision_id,
        label=rev.label,
        change_summary=rev.change_summary,
        status=rev.status,
        is_locked=rev.is_locked,
        created_at=rev.created_at,
    )


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ProjectResponse]:
    projects = db.scalars(
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == current_user.id, Project.archived_at.is_(None))
        .order_by(desc(Project.created_at))
    ).all()
    return [_project_response(db, p) for p in projects]


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(
    payload: ProjectCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProjectResponse:
    if current_user.global_role not in {UserRole.OWNER, UserRole.COORDINATOR}:
        raise CivilAIError(
            status_code=403,
            error_code="FORBIDDEN_ROLE",
            message="Only OWNER or COORDINATOR accounts can create projects.",
        )

    existing = db.scalar(select(Project).where(Project.project_code == payload.project_code))
    if existing is not None:
        raise CivilAIError(
            status_code=409,
            error_code="DUPLICATE_PROJECT_CODE",
            message=f"Project code '{payload.project_code}' already exists.",
        )

    proj = Project(
        id=new_uuid7(),
        project_code=payload.project_code,
        name=payload.name.strip(),
        building_type=payload.building_type,
        description=payload.description,
        design_code_ref=payload.design_code_ref,
        site_crs_epsg=payload.site_crs_epsg,
        default_currency=payload.default_currency.upper() if payload.default_currency else None,
        is_synthetic_demo=payload.is_synthetic_demo,
        created_by=current_user.id,
    )
    db.add(proj)
    db.flush()

    db.add(
        ProjectMember(
            project_id=proj.id,
            user_id=current_user.id,
            role=current_user.global_role,
        )
    )

    rev1 = ProjectRevision(
        id=new_uuid7(),
        project_id=proj.id,
        rev_number=1,
        parent_revision_id=None,
        label="Rev 1 — Initial Project Baseline",
        change_summary="Initial revision created with project.",
        status=RevisionStatus.DRAFT,
        is_locked=False,
        created_by=current_user.id,
    )
    db.add(rev1)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="PROJECT_CREATED",
        entity_type="project",
        entity_id=proj.id,
        actor=current_user,
        project_id=proj.id,
        revision_id=rev1.id,
        payload={"project_code": proj.project_code, "is_synthetic_demo": proj.is_synthetic_demo},
    )
    db.commit()
    db.refresh(proj)
    return _project_response(db, proj)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProjectResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    proj = db.get(Project, project_id)
    if proj is None or proj.archived_at is not None:
        raise CivilAIError(status_code=404, error_code="PROJECT_NOT_FOUND", message="Project not found.")
    return _project_response(db, proj)


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProjectResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.OWNER, UserRole.COORDINATOR},
    )
    proj = db.get(Project, project_id)
    if proj is None or proj.archived_at is not None:
        raise CivilAIError(status_code=404, error_code="PROJECT_NOT_FOUND", message="Project not found.")

    changed: dict[str, object] = {}
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if field == "name" and value is not None:
            value = value.strip()
        if field == "default_currency" and value is not None:
            value = value.upper()
        setattr(proj, field, value)
        changed[field] = value

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="PROJECT_UPDATED",
        entity_type="project",
        entity_id=proj.id,
        actor=current_user,
        project_id=proj.id,
        payload={"changed_fields": changed},
    )
    db.commit()
    db.refresh(proj)
    return _project_response(db, proj)


@router.delete("/{project_id}", status_code=200)
def archive_project(
    project_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str]:
    """Soft-archive a project (never hard-delete engineering audit history)."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.OWNER},
    )
    proj = db.get(Project, project_id)
    if proj is None or proj.archived_at is not None:
        raise CivilAIError(status_code=404, error_code="PROJECT_NOT_FOUND", message="Project not found.")

    proj.archived_at = datetime.now(UTC)
    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="PROJECT_ARCHIVED",
        entity_type="project",
        entity_id=proj.id,
        actor=current_user,
        project_id=proj.id,
    )
    db.commit()
    return {"status": "ARCHIVED", "project_id": str(proj.id)}


@router.get("/{project_id}/summary", response_model=ProjectEntityCountsResponse)
def get_project_summary(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProjectEntityCountsResponse:
    """Return real persisted database row counts for all core CivilAI entities."""
    require_project_role(db, project_id=project_id, user=current_user)
    return ProjectEntityCountsResponse(
        project_id=project_id,
        revisions=int(db.scalar(select(func.count()).select_from(ProjectRevision).where(ProjectRevision.project_id == project_id)) or 0),
        buildings=int(db.scalar(select(func.count()).select_from(Building).where(Building.project_id == project_id)) or 0),
        building_elements=int(db.scalar(select(func.count()).select_from(Element).where(Element.project_id == project_id)) or 0),
        engineering_calculations=int(db.scalar(select(func.count()).select_from(CalcRun).where(CalcRun.project_id == project_id)) or 0),
        quantity_items=int(
            db.scalar(
                select(func.count())
                .select_from(QtoLine)
                .join(QtoSnapshot, QtoSnapshot.id == QtoLine.snapshot_id)
                .where(QtoSnapshot.project_id == project_id)
            )
            or 0
        ),
        cost_items=int(
            db.scalar(
                select(func.count())
                .select_from(CostCatalogItem)
                .join(CostCatalog, CostCatalog.id == CostCatalogItem.catalog_id)
                .where(CostCatalog.project_id == project_id)
            )
            or 0
        ),
        schedule_activities=int(
            db.scalar(
                select(func.count())
                .select_from(ScheduleTask)
                .join(ScheduleVersion, ScheduleVersion.id == ScheduleTask.schedule_version_id)
                .where(ScheduleVersion.project_id == project_id)
            )
            or 0
        ),
        project_documents=int(db.scalar(select(func.count()).select_from(Artifact).where(Artifact.project_id == project_id)) or 0),
        validation_records=int(db.scalar(select(func.count()).select_from(ApprovalRecord).where(ApprovalRecord.project_id == project_id)) or 0),
        issues=int(db.scalar(select(func.count()).select_from(Issue).where(Issue.project_id == project_id)) or 0),
    )


def _building_response(b: Building) -> BuildingResponse:
    return BuildingResponse(
        id=b.id,
        project_id=b.project_id,
        revision_id=b.revision_id,
        name=b.name,
        building_type=b.building_type,
        storey_count=b.storey_count,
        gross_floor_area_m2=float(b.gross_floor_area_m2) if b.gross_floor_area_m2 is not None else None,
        height_m=float(b.height_m) if b.height_m is not None else None,
        notes=b.notes,
        data_origin=b.data_origin,
        created_at=b.created_at,
        updated_at=b.updated_at,
    )


@router.get("/{project_id}/buildings", response_model=list[BuildingResponse])
def list_buildings(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[BuildingResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    rows = db.scalars(
        select(Building).where(Building.project_id == project_id).order_by(desc(Building.created_at))
    ).all()
    return [_building_response(b) for b in rows]


@router.post("/{project_id}/buildings", response_model=BuildingResponse, status_code=201)
def create_building(
    project_id: uuid.UUID,
    payload: BuildingCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BuildingResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.OWNER, UserRole.COORDINATOR, UserRole.ENGINEER},
    )
    if payload.revision_id is not None:
        rev = db.get(ProjectRevision, payload.revision_id)
        if rev is None or rev.project_id != project_id:
            raise CivilAIError(status_code=404, error_code="REVISION_NOT_FOUND", message="Revision not found.")

    building = Building(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=payload.revision_id,
        name=payload.name.strip(),
        building_type=payload.building_type,
        storey_count=payload.storey_count,
        gross_floor_area_m2=(
            Decimal(str(payload.gross_floor_area_m2)) if payload.gross_floor_area_m2 is not None else None
        ),
        height_m=Decimal(str(payload.height_m)) if payload.height_m is not None else None,
        notes=payload.notes,
        data_origin=DataOrigin.USER_MANUAL_INPUT,
        created_by=current_user.id,
    )
    db.add(building)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="BUILDING_CREATED",
        entity_type="building",
        entity_id=building.id,
        actor=current_user,
        project_id=project_id,
        revision_id=payload.revision_id,
        payload={"name": building.name, "storey_count": building.storey_count},
    )
    db.commit()
    db.refresh(building)
    return _building_response(building)


@router.get("/{project_id}/revisions", response_model=list[RevisionResponse])
def list_revisions(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[RevisionResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    revs = db.scalars(
        select(ProjectRevision)
        .where(ProjectRevision.project_id == project_id)
        .order_by(ProjectRevision.rev_number)
    ).all()
    return [_revision_response(r) for r in revs]


@router.post("/{project_id}/revisions", response_model=RevisionResponse, status_code=201)
def create_revision(
    project_id: uuid.UUID,
    payload: RevisionCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RevisionResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.OWNER, UserRole.COORDINATOR, UserRole.ENGINEER},
    )
    latest = db.scalar(
        select(ProjectRevision)
        .where(ProjectRevision.project_id == project_id)
        .order_by(desc(ProjectRevision.rev_number))
        .limit(1)
    )
    next_num = (latest.rev_number + 1) if latest else 1
    parent_id = payload.parent_revision_id or (latest.id if latest else None)

    if parent_id is not None:
        parent = db.get(ProjectRevision, parent_id)
        if parent is None or parent.project_id != project_id:
            raise CivilAIError(
                status_code=404,
                error_code="REVISION_NOT_FOUND",
                message="Parent revision not found in this project.",
            )

    rev = ProjectRevision(
        id=new_uuid7(),
        project_id=project_id,
        rev_number=next_num,
        parent_revision_id=parent_id,
        label=payload.label.strip(),
        change_summary=payload.change_summary,
        status=RevisionStatus.DRAFT,
        is_locked=False,
        created_by=current_user.id,
    )
    db.add(rev)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="REVISION_CREATED",
        entity_type="project_revision",
        entity_id=rev.id,
        actor=current_user,
        project_id=project_id,
        revision_id=rev.id,
        payload={"rev_number": rev.rev_number, "parent_revision_id": str(parent_id) if parent_id else None},
    )
    db.commit()
    db.refresh(rev)
    return _revision_response(rev)


@router.get("/{project_id}/revisions/{revision_id}/elements", response_model=list[ElementVersionResponse])
def list_revision_elements(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    category: str | None = Query(default=None),
    storey_name: str | None = Query(default=None),
    change_type: ElementChangeType | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ElementVersionResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(status_code=404, error_code="REVISION_NOT_FOUND", message="Revision not found.")

    stmt = (
        select(ElementVersion, Element, ElementExternalRef.external_key)
        .join(Element, Element.id == ElementVersion.element_id)
        .outerjoin(
            ElementExternalRef,
            (ElementExternalRef.element_id == Element.id)
            & (ElementExternalRef.project_id == project_id)
            & (ElementExternalRef.system == "IFC_GLOBAL_ID"),
        )
        .where(ElementVersion.revision_id == revision_id)
    )
    if category:
        stmt = stmt.where(Element.category == category)
    if storey_name:
        stmt = stmt.where(ElementVersion.storey_name == storey_name)
    if change_type:
        stmt = stmt.where(ElementVersion.change_type == change_type)
    stmt = stmt.offset(offset).limit(limit)

    rows = db.execute(stmt).all()
    return [
        ElementVersionResponse(
            element_id=ev.element_id,
            revision_id=ev.revision_id,
            ifc_class=el.ifc_class,
            category=el.category,
            ifc_global_id=ext_key,
            change_type=ev.change_type,
            name=ev.name,
            storey_name=ev.storey_name,
            material_name=ev.material_name,
            properties_json=ev.properties_json,
            qto_json=ev.qto_json,
            data_origin=ev.data_origin,
            validation_status=ev.validation_status,
        )
        for ev, el, ext_key in rows
    ]


@router.get("/{project_id}/revisions/{rev_a}/diff/{rev_b}", response_model=RevisionDiffResponse)
def diff_revisions(
    project_id: uuid.UUID,
    rev_a: uuid.UUID,
    rev_b: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RevisionDiffResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    ra = db.get(ProjectRevision, rev_a)
    rb = db.get(ProjectRevision, rev_b)
    if ra is None or rb is None or ra.project_id != project_id or rb.project_id != project_id:
        raise CivilAIError(status_code=404, error_code="REVISION_NOT_FOUND", message="Revision not found.")

    vers_a = {ev.element_id: ev for ev in db.scalars(select(ElementVersion).where(ElementVersion.revision_id == rev_a))}
    vers_b = {ev.element_id: ev for ev in db.scalars(select(ElementVersion).where(ElementVersion.revision_id == rev_b))}
    all_ids = set(vers_a) | set(vers_b)

    added = modified = removed = unchanged = 0
    changes: list[dict[str, str]] = []
    for eid in sorted(all_ids, key=str):
        ea, eb = vers_a.get(eid), vers_b.get(eid)
        if ea is None and eb is not None:
            added += 1
            changes.append({"element_id": str(eid), "change_type": ElementChangeType.ADDED.value})
        elif ea is not None and eb is None:
            removed += 1
            changes.append({"element_id": str(eid), "change_type": ElementChangeType.REMOVED.value})
        elif ea is not None and eb is not None:
            if ea.properties_hash != eb.properties_hash or ea.geometry_hash != eb.geometry_hash:
                modified += 1
                changes.append({"element_id": str(eid), "change_type": ElementChangeType.MODIFIED.value})
            else:
                unchanged += 1

    return RevisionDiffResponse(
        project_id=project_id,
        rev_a=rev_a,
        rev_b=rev_b,
        added_count=added,
        modified_count=modified,
        removed_count=removed,
        unchanged_count=unchanged,
        changes=changes,
    )


@router.get("/{project_id}/audit-events", response_model=list[AuditEventResponse])
def list_audit_events(
    project_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[AuditEventResponse]:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles={UserRole.OWNER, UserRole.ENGINEER, UserRole.COORDINATOR},
    )
    events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.project_id == project_id)
        .order_by(desc(AuditEvent.created_at))
        .limit(limit)
    ).all()
    return [
        AuditEventResponse(
            id=e.id,
            project_id=e.project_id,
            revision_id=e.revision_id,
            correlation_id=e.correlation_id,
            actor_user_id=e.actor_user_id,
            actor_role=e.actor_role,
            module=e.module,
            action=e.action,
            entity_type=e.entity_type,
            entity_id=e.entity_id,
            payload_json=e.payload_json,
            created_at=e.created_at,
        )
        for e in events
    ]
