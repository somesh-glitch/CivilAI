"""Construction scheduling, 4D BIM timeline, validation, OR-Tools optimization, and export routes."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.projects.models import (
    Element,
    ElementExternalRef,
    ElementVersion,
    ProjectRevision,
    User,
)
from app.modules.schedule_4d.exports import export_schedule
from app.modules.schedule_4d.models import (
    ScheduleDependency,
    ScheduleTask,
    ScheduleTaskElement,
    ScheduleVersion,
)
from app.modules.schedule_4d.schemas import (
    DEMO_DATA_LABEL,
    CpmResultResponse,
    CpmTaskResult,
    DemoScheduleCreateRequest,
    DependencyCreateRequest,
    DependencyResponse,
    ExportFormat,
    LinkedElementSummary,
    PrimaveraCompatibilityResponse,
    ResourceOptimizedTask,
    ResourceOptimizeRequest,
    ResourceOptimizeResponse,
    ScheduleCreateRequest,
    ScheduleDetailResponse,
    ScheduleResponse,
    ScheduleSummaryMetrics,
    ScheduleValidationResponse,
    TaskCreateRequest,
    TaskElementLinksUpdateRequest,
    TaskResponse,
    TaskUpdateRequest,
    TimelineStateResponse,
    ValidationIssue,
)
from app.modules.schedule_4d.service import (
    METHOD_NAME,
    METHOD_VERSION,
    ORTOOLS_METHOD_NAME,
    ORTOOLS_METHOD_VERSION,
    assert_acyclic,
    build_relationship_maps,
    compute_cpm,
    compute_timeline_state,
    demo_commercial_building_template,
    get_primavera_compatibility_report,
    optimize_schedule_cp_sat,
    solver_engine_id,
    validate_calendar_type,
    validate_dep_type,
    validate_schedule,
)
from app.modules.validation.models import CalcRun, CalcRunElement
from app.shared.enums import DataOrigin, ModuleName, UserRole, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    compute_inputs_hash,
)

router = APIRouter(prefix="/api/v1", tags=["schedule_4d"])

_EDIT_ROLES = {UserRole.COORDINATOR, UserRole.OWNER}


def _get_schedule_or_404(db: Session, schedule_id: uuid.UUID) -> ScheduleVersion:
    schedule = db.get(ScheduleVersion, schedule_id)
    if schedule is None:
        raise CivilAIError(
            status_code=404,
            error_code="SCHEDULE_NOT_FOUND",
            message="Schedule version not found.",
        )
    return schedule


def _task_to_dict(
    task: ScheduleTask,
    *,
    element_ids: list[uuid.UUID] | None = None,
    linked_elements: list[LinkedElementSummary] | None = None,
) -> dict[str, Any]:
    return {
        "id": task.id,
        "wbs_code": task.wbs_code,
        "name": task.name,
        "description": task.description,
        "is_milestone": task.is_milestone,
        "duration_days": task.duration_days,
        "manual_start_date": task.manual_start_date,
        "manual_finish_date": task.manual_finish_date,
        "data_origin": task.data_origin,
        "resource_demand_json": task.resource_demand_json,
        "early_start_day": task.early_start_day,
        "early_finish_day": task.early_finish_day,
        "late_start_day": task.late_start_day,
        "late_finish_day": task.late_finish_day,
        "total_float_days": task.total_float_days,
        "free_float_days": task.free_float_days,
        "is_critical": task.is_critical,
        "planned_start_date": task.planned_start_date,
        "planned_finish_date": task.planned_finish_date,
        "element_ids": [str(e) for e in (element_ids or [])],
        "linked_elements": [le.model_dump(mode="json") for le in (linked_elements or [])],
    }


def _dep_to_dict(
    dep: ScheduleDependency,
    wbs_by_id: dict[uuid.UUID, str] | None = None,
) -> dict[str, Any]:
    return {
        "id": dep.id,
        "predecessor_task_id": dep.predecessor_task_id,
        "successor_task_id": dep.successor_task_id,
        "dep_type": dep.dep_type,
        "lag_days": dep.lag_days,
        "predecessor_wbs_code": wbs_by_id.get(dep.predecessor_task_id) if wbs_by_id else None,
        "successor_wbs_code": wbs_by_id.get(dep.successor_task_id) if wbs_by_id else None,
    }


def _schedule_response(schedule: ScheduleVersion) -> ScheduleResponse:
    return ScheduleResponse(
        id=schedule.id,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        name=schedule.name,
        description=schedule.description,
        start_date=schedule.start_date,
        calendar_type=schedule.calendar_type,
        is_demo_data=schedule.is_demo_data,
        approval_status=schedule.approval_status,
        solver_engine=schedule.solver_engine,
        calc_run_id=schedule.calc_run_id,
        validation_status=schedule.validation_status,
        created_at=schedule.created_at,
    )


def _load_element_links_for_tasks(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    task_ids: list[uuid.UUID],
) -> tuple[dict[uuid.UUID, list[uuid.UUID]], dict[uuid.UUID, list[LinkedElementSummary]]]:
    ids_by_task: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    summaries_by_task: dict[uuid.UUID, list[LinkedElementSummary]] = defaultdict(list)
    if not task_ids:
        return ids_by_task, summaries_by_task

    rows = db.execute(
        select(
            ScheduleTaskElement.task_id,
            Element.id,
            Element.ifc_class,
            Element.category,
            ElementExternalRef.external_key,
            ElementVersion.name,
            ElementVersion.storey_name,
        )
        .join(Element, Element.id == ScheduleTaskElement.element_id)
        .outerjoin(
            ElementExternalRef,
            (ElementExternalRef.element_id == Element.id)
            & (ElementExternalRef.project_id == project_id)
            & (ElementExternalRef.system == "IFC_GLOBAL_ID"),
        )
        .outerjoin(
            ElementVersion,
            (ElementVersion.element_id == Element.id)
            & (ElementVersion.revision_id == revision_id),
        )
        .where(
            ScheduleTaskElement.task_id.in_(task_ids),
            ScheduleTaskElement.link_status == "ACTIVE",
        )
    ).all()

    for task_id, elem_id, ifc_class, category, ext_key, name, storey_name in rows:
        ids_by_task[task_id].append(elem_id)
        summaries_by_task[task_id].append(
            LinkedElementSummary(
                element_id=elem_id,
                ifc_global_id=ext_key,
                ifc_class=ifc_class,
                category=category,
                name=name,
                storey_name=storey_name,
            )
        )
    return ids_by_task, summaries_by_task


def _task_response(
    task: ScheduleTask,
    element_ids: list[uuid.UUID],
    linked_elements: list[LinkedElementSummary] | None = None,
    predecessors: list[str] | None = None,
    successors: list[str] | None = None,
) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        schedule_version_id=task.schedule_version_id,
        wbs_code=task.wbs_code,
        name=task.name,
        description=task.description,
        is_milestone=task.is_milestone,
        duration_days=task.duration_days,
        manual_start_date=task.manual_start_date,
        manual_finish_date=task.manual_finish_date,
        data_origin=task.data_origin,
        resource_demand_json=task.resource_demand_json,
        early_start_day=task.early_start_day,
        early_finish_day=task.early_finish_day,
        late_start_day=task.late_start_day,
        late_finish_day=task.late_finish_day,
        total_float_days=task.total_float_days,
        free_float_days=task.free_float_days,
        is_critical=task.is_critical,
        planned_start_date=task.planned_start_date,
        planned_finish_date=task.planned_finish_date,
        element_ids=element_ids,
        linked_elements=linked_elements or [],
        predecessors=predecessors or [],
        successors=successors or [],
    )


def _assemble_schedule_bundle(
    db: Session,
    schedule: ScheduleVersion,
) -> tuple[
    list[ScheduleTask],
    list[ScheduleDependency],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[uuid.UUID, list[uuid.UUID]],
    dict[uuid.UUID, list[LinkedElementSummary]],
    dict[str, Any],
]:
    tasks = list(
        db.scalars(
            select(ScheduleTask)
            .where(ScheduleTask.schedule_version_id == schedule.id)
            .order_by(ScheduleTask.wbs_code, ScheduleTask.name)
        ).all()
    )
    deps = list(
        db.scalars(
            select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
        ).all()
    )
    ids_by_task, summaries_by_task = _load_element_links_for_tasks(
        db,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        task_ids=[t.id for t in tasks],
    )
    wbs_by_id = {t.id: t.wbs_code for t in tasks}
    task_dicts = [
        _task_to_dict(
            t,
            element_ids=ids_by_task.get(t.id, []),
            linked_elements=summaries_by_task.get(t.id, []),
        )
        for t in tasks
    ]
    dep_dicts = [_dep_to_dict(d, wbs_by_id) for d in deps]
    validation = validate_schedule(task_dicts, dep_dicts, schedule.start_date)
    return tasks, deps, task_dicts, dep_dicts, ids_by_task, summaries_by_task, validation


def _validation_response(schedule_id: uuid.UUID, validation: dict[str, Any]) -> ScheduleValidationResponse:
    return ScheduleValidationResponse(
        schedule_id=schedule_id,
        is_valid=validation["is_valid"],
        has_warnings=validation["has_warnings"],
        error_count=validation["error_count"],
        warning_count=validation["warning_count"],
        info_count=validation["info_count"],
        cycle_detected=validation["cycle_detected"],
        cycle_display=validation["cycle_display"],
        issues=[ValidationIssue(**issue) for issue in validation["issues"]],
        summary=ScheduleSummaryMetrics(**validation["summary"]),
    )


def _match_elements_to_demo_categories(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> dict[str, list[uuid.UUID]]:
    """Map real persisted IFC elements from this revision onto demo sequence buckets.

    Never fabricates element IDs. Returns empty lists for buckets with no matching IFC elements.
    """
    rows = db.execute(
        select(Element.id, Element.category, Element.ifc_class, ElementVersion.storey_name)
        .join(ElementVersion, ElementVersion.element_id == Element.id)
        .where(Element.project_id == project_id, ElementVersion.revision_id == revision_id)
    ).all()

    buckets: dict[str, list[uuid.UUID]] = defaultdict(list)
    storeys = sorted({(s or "").strip() for _, _, _, s in rows if (s or "").strip()})
    lowest_storey = storeys[0] if storeys else None

    for eid, category, ifc_class, storey_name in rows:
        cat = (category or "").upper()
        cls = (ifc_class or "").upper()
        st = (storey_name or "").strip()
        is_lower = (lowest_storey is None) or (st == lowest_storey) or ("GROUND" in st.upper()) or ("0" in st and "1" not in st and "2" not in st)

        if "FOOTING" in cat or "FOUNDATION" in cat or "FOOTING" in cls:
            buckets["FOUNDATION"].append(eid)
        elif "SLAB" in cat or "SLAB" in cls:
            if "ROOF" in cat or "ROOF" in st.upper():
                buckets["ROOF"].append(eid)
            elif is_lower:
                buckets["SLAB_GROUND"].append(eid)
            else:
                buckets["SLAB_UPPER"].append(eid)
        elif "COLUMN" in cat or "COLUMN" in cls:
            buckets["COLUMN_LOWER" if is_lower else "COLUMN_UPPER"].append(eid)
        elif "BEAM" in cat or "BEAM" in cls:
            buckets["BEAM_LOWER" if is_lower else "BEAM_UPPER"].append(eid)
        elif "WALL" in cat or "CURTAIN" in cls:
            if "CURTAIN" in cat or "CURTAIN" in cls:
                buckets["CURTAINWALL"].append(eid)
            else:
                buckets["WALL"].append(eid)
        elif "WINDOW" in cat or "WINDOW" in cls:
            buckets["WINDOW"].append(eid)
        elif "DOOR" in cat or "DOOR" in cls:
            buckets["DOOR"].append(eid)
        elif "ROOF" in cat or "ROOF" in cls:
            buckets["ROOF"].append(eid)
        elif "SITE" in cat or "SITE" in cls:
            buckets["SITE"].append(eid)
        elif any(k in cat for k in ("MEP", "PIPE", "DUCT", "HVAC", "ELECTRIC")):
            buckets["MEP"].append(eid)
    return buckets


# Keep static path BEFORE /schedules/{schedule_id}
@router.get("/schedules/primavera-compatibility", response_model=PrimaveraCompatibilityResponse)
def get_primavera_compatibility(
    current_user: User = Depends(get_current_user),  # noqa: B008
) -> PrimaveraCompatibilityResponse:
    """Return honest Primavera P6 data exchange investigation status."""
    _ = current_user
    return PrimaveraCompatibilityResponse(**get_primavera_compatibility_report())


@router.get(
    "/projects/{project_id}/revisions/{revision_id}/schedules",
    response_model=list[ScheduleResponse],
)
def list_schedules(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ScheduleResponse]:
    require_project_role(db, project_id=project_id, user=current_user)
    schedules = db.scalars(
        select(ScheduleVersion)
        .where(
            ScheduleVersion.project_id == project_id,
            ScheduleVersion.revision_id == revision_id,
        )
        .order_by(desc(ScheduleVersion.created_at))
    ).all()
    return [_schedule_response(s) for s in schedules]


@router.post(
    "/projects/{project_id}/revisions/{revision_id}/schedules",
    response_model=ScheduleResponse,
    status_code=201,
)
def create_schedule(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: ScheduleCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScheduleResponse:
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=_EDIT_ROLES)
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )

    calendar_type = validate_calendar_type(payload.calendar_type)
    schedule = ScheduleVersion(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        start_date=payload.start_date,
        calendar_type=calendar_type,
        is_demo_data=False,
        approval_status="UNAPPROVED_DRAFT",
        solver_engine=None,
        calc_run_id=None,
        validation_status=ValidationStatus.NOT_RUN,
    )
    db.add(schedule)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_CREATED",
        entity_type="schedule_version",
        entity_id=schedule.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "name": schedule.name,
            "start_date": schedule.start_date.isoformat(),
            "calendar_type": schedule.calendar_type,
            "approval_status": schedule.approval_status,
        },
    )
    db.commit()
    db.refresh(schedule)
    return _schedule_response(schedule)


@router.post(
    "/projects/{project_id}/revisions/{revision_id}/schedules/demo-commercial",
    response_model=ScheduleDetailResponse,
    status_code=201,
)
def create_demo_commercial_schedule(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: DemoScheduleCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScheduleDetailResponse:
    """Create a clearly labeled DEMONSTRATION commercial-building construction sequence."""
    require_project_role(db, project_id=project_id, user=current_user, allowed_roles=_EDIT_ROLES)
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )

    start_dt = payload.start_date or date(2027, 1, 4)  # Monday
    calendar_type = validate_calendar_type(payload.calendar_type)

    schedule = ScheduleVersion(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        name=payload.name.strip(),
        description=DEMO_DATA_LABEL,
        start_date=start_dt,
        calendar_type=calendar_type,
        is_demo_data=True,
        approval_status="UNAPPROVED_DRAFT",
        solver_engine=None,
        calc_run_id=None,
        validation_status=ValidationStatus.NOT_RUN,
    )
    db.add(schedule)
    db.flush()

    templates, dep_tuples = demo_commercial_building_template()
    element_buckets = (
        _match_elements_to_demo_categories(db, project_id=project_id, revision_id=revision_id)
        if payload.auto_map_ifc_elements
        else {}
    )

    task_by_wbs: dict[str, ScheduleTask] = {}
    for tpl in templates:
        task = ScheduleTask(
            id=new_uuid7(),
            schedule_version_id=schedule.id,
            wbs_code=tpl["wbs_code"],
            name=tpl["name"],
            description=tpl["description"],
            is_milestone=tpl["is_milestone"],
            duration_days=tpl["duration_days"],
            data_origin=DataOrigin.SYNTHETIC_DEMO.value,
            resource_demand_json=tpl["resource_demand_json"],
        )
        db.add(task)
        db.flush()
        task_by_wbs[tpl["wbs_code"]] = task

        matched_eids: list[uuid.UUID] = []
        for bucket_name in tpl["match_categories"]:
            matched_eids.extend(element_buckets.get(bucket_name, []))
        for eid in dict.fromkeys(matched_eids):
            db.add(ScheduleTaskElement(task_id=task.id, element_id=eid, link_status="ACTIVE"))

    orm_deps: list[ScheduleDependency] = []
    for pred_wbs, succ_wbs, lag in dep_tuples:
        dep = ScheduleDependency(
            id=new_uuid7(),
            schedule_version_id=schedule.id,
            predecessor_task_id=task_by_wbs[pred_wbs].id,
            successor_task_id=task_by_wbs[succ_wbs].id,
            dep_type="FS",
            lag_days=lag,
        )
        db.add(dep)
        orm_deps.append(dep)
    db.flush()

    task_dicts = [_task_to_dict(t) for t in task_by_wbs.values()]
    dep_dicts = [_dep_to_dict(d) for d in orm_deps]
    cpm = compute_cpm(task_dicts, dep_dicts, start_date=start_dt, calendar_type=calendar_type)
    task_by_id = {str(t.id): t for t in task_by_wbs.values()}
    for row in cpm["tasks"]:
        orm_task = task_by_id[row["task_id"]]
        orm_task.early_start_day = row["early_start_day"]
        orm_task.early_finish_day = row["early_finish_day"]
        orm_task.late_start_day = row["late_start_day"]
        orm_task.late_finish_day = row["late_finish_day"]
        orm_task.total_float_days = row["total_float_days"]
        orm_task.free_float_days = row["free_float_days"]
        orm_task.is_critical = row["is_critical"]
        orm_task.planned_start_date = row["planned_start_date"]
        orm_task.planned_finish_date = row["planned_finish_date"]

    schedule.solver_engine = solver_engine_id()
    schedule.validation_status = ValidationStatus.DRAFT_COMPUTED

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="DEMO_SCHEDULE_CREATED",
        entity_type="schedule_version",
        entity_id=schedule.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "is_demo_data": True,
            "activity_count": len(task_by_wbs),
            "dependency_count": len(orm_deps),
            "project_duration_days": cpm["project_duration_days"],
        },
    )
    db.commit()
    db.refresh(schedule)
    return _build_schedule_detail(db, schedule)


def _build_schedule_detail(db: Session, schedule: ScheduleVersion) -> ScheduleDetailResponse:
    tasks, deps, task_dicts, dep_dicts, ids_by_task, summaries_by_task, validation = (
        _assemble_schedule_bundle(db, schedule)
    )
    preds_map, succs_map = build_relationship_maps(task_dicts, dep_dicts)
    wbs_by_id = {t.id: t.wbs_code for t in tasks}
    return ScheduleDetailResponse(
        schedule=_schedule_response(schedule),
        tasks=[
            _task_response(
                t,
                ids_by_task.get(t.id, []),
                summaries_by_task.get(t.id, []),
                preds_map.get(str(t.id), []),
                succs_map.get(str(t.id), []),
            )
            for t in tasks
        ],
        dependencies=[
            DependencyResponse(
                id=d.id,
                schedule_version_id=d.schedule_version_id,
                predecessor_task_id=d.predecessor_task_id,
                successor_task_id=d.successor_task_id,
                dep_type=d.dep_type,
                lag_days=d.lag_days,
                predecessor_wbs_code=wbs_by_id.get(d.predecessor_task_id),
                successor_wbs_code=wbs_by_id.get(d.successor_task_id),
            )
            for d in deps
        ],
        validation=_validation_response(schedule.id, validation),
        demo_label=DEMO_DATA_LABEL if schedule.is_demo_data else None,
    )


@router.get("/schedules/{schedule_id}", response_model=ScheduleDetailResponse)
def get_schedule_detail(
    schedule_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScheduleDetailResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(db, project_id=schedule.project_id, user=current_user)
    return _build_schedule_detail(db, schedule)


@router.delete("/schedules/{schedule_id}", status_code=200)
def delete_schedule(
    schedule_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str]:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    task_ids = list(
        db.scalars(select(ScheduleTask.id).where(ScheduleTask.schedule_version_id == schedule.id)).all()
    )
    if task_ids:
        db.execute(delete(ScheduleTaskElement).where(ScheduleTaskElement.task_id.in_(task_ids)))
    db.execute(
        delete(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
    )
    db.execute(delete(ScheduleTask).where(ScheduleTask.schedule_version_id == schedule.id))
    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_DELETED",
        entity_type="schedule_version",
        entity_id=schedule.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={"name": schedule.name},
    )
    db.delete(schedule)
    db.commit()
    return {"status": "DELETED", "schedule_id": str(schedule_id)}


@router.post("/schedules/{schedule_id}/tasks", response_model=TaskResponse, status_code=201)
def create_task(
    schedule_id: uuid.UUID,
    payload: TaskCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TaskResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )

    unique_element_ids = list(dict.fromkeys(payload.element_ids))
    if unique_element_ids:
        found_ids = set(
            db.scalars(
                select(Element.id).where(
                    Element.project_id == schedule.project_id,
                    Element.id.in_(unique_element_ids),
                )
            ).all()
        )
        missing = [str(eid) for eid in unique_element_ids if eid not in found_ids]
        if missing:
            raise CivilAIError(
                status_code=404,
                error_code="ELEMENT_NOT_FOUND",
                message="One or more linked elements were not found in this project.",
                details={"missing_element_ids": missing},
            )

    duration = 0 if (payload.is_milestone and payload.duration_days is None) else payload.duration_days
    task = ScheduleTask(
        id=new_uuid7(),
        schedule_version_id=schedule.id,
        wbs_code=payload.wbs_code.strip(),
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_milestone=payload.is_milestone,
        duration_days=duration,
        manual_start_date=payload.manual_start_date,
        manual_finish_date=payload.manual_finish_date,
        data_origin=DataOrigin.USER_MANUAL_INPUT.value,
        resource_demand_json=payload.resource_demand_json,
    )
    db.add(task)
    db.flush()

    for element_id in unique_element_ids:
        db.add(
            ScheduleTaskElement(
                task_id=task.id,
                element_id=element_id,
                link_status="ACTIVE",
            )
        )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_TASK_CREATED",
        entity_type="schedule_task",
        entity_id=task.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={
            "schedule_id": str(schedule.id),
            "wbs_code": task.wbs_code,
            "is_milestone": task.is_milestone,
            "duration_days": task.duration_days,
            "linked_element_count": len(unique_element_ids),
        },
    )
    db.commit()
    db.refresh(task)
    return _task_response(task, unique_element_ids)


@router.patch("/schedules/{schedule_id}/tasks/{task_id}", response_model=TaskResponse)
def update_task(
    schedule_id: uuid.UUID,
    task_id: uuid.UUID,
    payload: TaskUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TaskResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    task = db.get(ScheduleTask, task_id)
    if task is None or task.schedule_version_id != schedule.id:
        raise CivilAIError(
            status_code=404,
            error_code="TASK_NOT_FOUND",
            message="Schedule activity not found.",
        )

    fields_set = payload.model_fields_set
    if "wbs_code" in fields_set and payload.wbs_code is not None:
        task.wbs_code = payload.wbs_code.strip()
    if "name" in fields_set and payload.name is not None:
        task.name = payload.name.strip()
    if "description" in fields_set:
        task.description = payload.description.strip() if payload.description else None
    if "is_milestone" in fields_set and payload.is_milestone is not None:
        task.is_milestone = payload.is_milestone
    if "duration_days" in fields_set:
        task.duration_days = payload.duration_days
    if "manual_start_date" in fields_set:
        task.manual_start_date = payload.manual_start_date
    if "manual_finish_date" in fields_set:
        task.manual_finish_date = payload.manual_finish_date
    if "resource_demand_json" in fields_set:
        task.resource_demand_json = payload.resource_demand_json

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_TASK_UPDATED",
        entity_type="schedule_task",
        entity_id=task.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={"schedule_id": str(schedule.id), "updated_fields": sorted(fields_set)},
    )
    db.commit()
    db.refresh(task)
    ids_by_task, summaries_by_task = _load_element_links_for_tasks(
        db,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        task_ids=[task.id],
    )
    return _task_response(task, ids_by_task.get(task.id, []), summaries_by_task.get(task.id, []))


@router.delete("/schedules/{schedule_id}/tasks/{task_id}", status_code=200)
def delete_task(
    schedule_id: uuid.UUID,
    task_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str]:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    task = db.get(ScheduleTask, task_id)
    if task is None or task.schedule_version_id != schedule.id:
        raise CivilAIError(
            status_code=404,
            error_code="TASK_NOT_FOUND",
            message="Schedule activity not found.",
        )

    db.execute(delete(ScheduleTaskElement).where(ScheduleTaskElement.task_id == task.id))
    db.execute(
        delete(ScheduleDependency).where(
            (ScheduleDependency.predecessor_task_id == task.id)
            | (ScheduleDependency.successor_task_id == task.id)
        )
    )
    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_TASK_DELETED",
        entity_type="schedule_task",
        entity_id=task.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={"schedule_id": str(schedule.id), "wbs_code": task.wbs_code},
    )
    db.delete(task)
    db.commit()
    return {"status": "DELETED", "task_id": str(task_id)}


@router.put("/schedules/{schedule_id}/tasks/{task_id}/elements", response_model=TaskResponse)
def replace_task_element_links(
    schedule_id: uuid.UUID,
    task_id: uuid.UUID,
    payload: TaskElementLinksUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TaskResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    task = db.get(ScheduleTask, task_id)
    if task is None or task.schedule_version_id != schedule.id:
        raise CivilAIError(
            status_code=404,
            error_code="TASK_NOT_FOUND",
            message="Schedule activity not found.",
        )

    unique_element_ids = list(dict.fromkeys(payload.element_ids))
    if unique_element_ids:
        found_ids = set(
            db.scalars(
                select(Element.id).where(
                    Element.project_id == schedule.project_id,
                    Element.id.in_(unique_element_ids),
                )
            ).all()
        )
        missing = [str(eid) for eid in unique_element_ids if eid not in found_ids]
        if missing:
            raise CivilAIError(
                status_code=404,
                error_code="ELEMENT_NOT_FOUND",
                message="One or more linked elements were not found in this project.",
                details={"missing_element_ids": missing},
            )

    db.execute(delete(ScheduleTaskElement).where(ScheduleTaskElement.task_id == task.id))
    for element_id in unique_element_ids:
        db.add(ScheduleTaskElement(task_id=task.id, element_id=element_id, link_status="ACTIVE"))

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_TASK_ELEMENTS_UPDATED",
        entity_type="schedule_task",
        entity_id=task.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={"linked_element_count": len(unique_element_ids)},
    )
    db.commit()
    ids_by_task, summaries_by_task = _load_element_links_for_tasks(
        db,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        task_ids=[task.id],
    )
    return _task_response(task, ids_by_task.get(task.id, []), summaries_by_task.get(task.id, []))


@router.post(
    "/schedules/{schedule_id}/dependencies",
    response_model=DependencyResponse,
    status_code=201,
)
def create_dependency(
    schedule_id: uuid.UUID,
    payload: DependencyCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DependencyResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )

    dep_type = validate_dep_type(payload.dep_type)
    tasks = db.scalars(
        select(ScheduleTask).where(ScheduleTask.schedule_version_id == schedule.id)
    ).all()
    wbs_by_id = {t.id: t.wbs_code for t in tasks}
    task_dicts = [_task_to_dict(t) for t in tasks]

    existing_deps = db.scalars(
        select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
    ).all()
    candidate_deps = [_dep_to_dict(d, wbs_by_id) for d in existing_deps]
    candidate_deps.append(
        {
            "predecessor_task_id": payload.predecessor_task_id,
            "successor_task_id": payload.successor_task_id,
            "dep_type": dep_type,
            "lag_days": payload.lag_days,
        }
    )

    assert_acyclic(task_dicts, candidate_deps, allow_missing_duration=True)

    dep = ScheduleDependency(
        id=new_uuid7(),
        schedule_version_id=schedule.id,
        predecessor_task_id=payload.predecessor_task_id,
        successor_task_id=payload.successor_task_id,
        dep_type=dep_type,
        lag_days=payload.lag_days,
    )
    db.add(dep)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_DEPENDENCY_CREATED",
        entity_type="schedule_dependency",
        entity_id=dep.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={
            "schedule_id": str(schedule.id),
            "predecessor_task_id": str(dep.predecessor_task_id),
            "successor_task_id": str(dep.successor_task_id),
            "dep_type": dep.dep_type,
            "lag_days": dep.lag_days,
        },
    )
    db.commit()
    db.refresh(dep)
    return DependencyResponse(
        id=dep.id,
        schedule_version_id=dep.schedule_version_id,
        predecessor_task_id=dep.predecessor_task_id,
        successor_task_id=dep.successor_task_id,
        dep_type=dep.dep_type,
        lag_days=dep.lag_days,
        predecessor_wbs_code=wbs_by_id.get(dep.predecessor_task_id),
        successor_wbs_code=wbs_by_id.get(dep.successor_task_id),
    )


@router.delete("/schedules/{schedule_id}/dependencies/{dependency_id}", status_code=200)
def delete_dependency(
    schedule_id: uuid.UUID,
    dependency_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, str]:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    dep = db.get(ScheduleDependency, dependency_id)
    if dep is None or dep.schedule_version_id != schedule.id:
        raise CivilAIError(
            status_code=404,
            error_code="DEPENDENCY_NOT_FOUND",
            message="Schedule dependency not found.",
        )
    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_DEPENDENCY_DELETED",
        entity_type="schedule_dependency",
        entity_id=dep.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
    )
    db.delete(dep)
    db.commit()
    return {"status": "DELETED", "dependency_id": str(dependency_id)}


@router.post("/schedules/{schedule_id}/validate", response_model=ScheduleValidationResponse)
def run_validate_schedule(
    schedule_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScheduleValidationResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(db, project_id=schedule.project_id, user=current_user)
    _, _, _, _, _, _, validation = _assemble_schedule_bundle(db, schedule)
    return _validation_response(schedule.id, validation)


@router.post("/schedules/{schedule_id}/compute-cpm", response_model=CpmResultResponse)
def run_compute_cpm(
    schedule_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CpmResultResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )

    tasks = db.scalars(
        select(ScheduleTask).where(ScheduleTask.schedule_version_id == schedule.id)
    ).all()
    deps = db.scalars(
        select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
    ).all()

    task_dicts = [_task_to_dict(t) for t in tasks]
    dep_dicts = [_dep_to_dict(d) for d in deps]
    cpm = compute_cpm(
        task_dicts,
        dep_dicts,
        start_date=schedule.start_date,
        calendar_type=schedule.calendar_type,
    )

    task_by_id = {str(t.id): t for t in tasks}
    for row in cpm["tasks"]:
        orm_task = task_by_id[row["task_id"]]
        orm_task.early_start_day = row["early_start_day"]
        orm_task.early_finish_day = row["early_finish_day"]
        orm_task.late_start_day = row["late_start_day"]
        orm_task.late_finish_day = row["late_finish_day"]
        orm_task.total_float_days = row["total_float_days"]
        orm_task.free_float_days = row["free_float_days"]
        orm_task.is_critical = row["is_critical"]
        orm_task.planned_start_date = row["planned_start_date"]
        orm_task.planned_finish_date = row["planned_finish_date"]

    linked_element_ids: list[uuid.UUID] = []
    if tasks:
        linked_element_ids = sorted(
            set(
                db.scalars(
                    select(ScheduleTaskElement.element_id).where(
                        ScheduleTaskElement.task_id.in_([t.id for t in tasks])
                    )
                ).all()
            ),
            key=str,
        )

    engine = solver_engine_id()
    inputs: dict[str, InputValue] = {
        "schedule_version_id": InputValue(
            value=str(schedule.id),
            source=DataOrigin.SYNTHETIC_DEMO if schedule.is_demo_data else DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=not schedule.is_demo_data,
        ),
        "start_date": InputValue(
            value=schedule.start_date.isoformat(),
            source=DataOrigin.SYNTHETIC_DEMO if schedule.is_demo_data else DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=not schedule.is_demo_data,
        ),
        "calendar_type": InputValue(
            value=schedule.calendar_type,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
        "tasks": InputValue(
            value=[
                {
                    "id": str(t["id"]),
                    "wbs_code": t["wbs_code"],
                    "is_milestone": t["is_milestone"],
                    "duration_days": t["duration_days"],
                }
                for t in sorted(task_dicts, key=lambda x: (x["wbs_code"], str(x["id"])))
            ],
            source=DataOrigin.SYNTHETIC_DEMO if schedule.is_demo_data else DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=not schedule.is_demo_data,
        ),
        "dependencies": InputValue(
            value=[
                {
                    "predecessor_task_id": str(d["predecessor_task_id"]),
                    "successor_task_id": str(d["successor_task_id"]),
                    "dep_type": d["dep_type"],
                    "lag_days": d["lag_days"],
                }
                for d in sorted(
                    dep_dicts,
                    key=lambda x: (
                        str(x["predecessor_task_id"]),
                        str(x["successor_task_id"]),
                        x["lag_days"],
                    ),
                )
            ],
            source=DataOrigin.SYNTHETIC_DEMO if schedule.is_demo_data else DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=not schedule.is_demo_data,
        ),
    }
    outputs: dict[str, OutputValue] = {
        "project_duration_days": OutputValue(
            value=cpm["project_duration_days"],
            unit="day",
            formula_note="max(early_finish_day)",
        ),
        "critical_path_wbs_codes": OutputValue(
            value=cpm["critical_path_wbs_codes"],
            formula_note="tasks where total_float_days == 0",
        ),
        "task_count": OutputValue(value=len(cpm["tasks"])),
    }
    assumptions = [
        "Deterministic Finish-to-Start (FS) network logic with integer day durations and lag >= 0.",
        f"Calendar mapping uses '{schedule.calendar_type}' with no public holiday exclusions.",
        "Unconstrained resource availability (use OR-Tools resource leveling endpoint for crew caps).",
    ]
    limitations = [
        "Does not support SS, FF, SF dependencies or negative lead times.",
        "Planned dates reflect early-start schedule only.",
        "UNAPPROVED DRAFT — not an approved construction programme or contract baseline.",
    ]
    inputs_hash = compute_inputs_hash(
        revision_id=schedule.revision_id,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        inputs=inputs,
    )
    calc_run_id = new_uuid7()
    executed_at = datetime.now(UTC)

    calc_run = CalcRun(
        id=calc_run_id,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        module=ModuleName.SCHEDULE_4D,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        standard_ref=None,
        software_engine=engine,
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs.items()},
        outputs_json={k: v.model_dump(mode="json") for k, v in outputs.items()},
        assumptions_json=assumptions,
        limitations_json=limitations,
        warnings_json=[],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=schedule.is_demo_data,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        executed_by=current_user.id,
        executed_at=executed_at,
    )
    db.add(calc_run)
    db.flush()

    for element_id in linked_element_ids:
        db.add(CalcRunElement(calc_run_id=calc_run.id, element_id=element_id))

    schedule.solver_engine = engine
    schedule.calc_run_id = calc_run.id
    schedule.validation_status = ValidationStatus.DRAFT_COMPUTED

    record_audit_event(
        db,
        request=request,
        module=ModuleName.SCHEDULE_4D,
        action="SCHEDULE_CPM_COMPUTED",
        entity_type="schedule_version",
        entity_id=schedule.id,
        actor=current_user,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        payload={
            "calc_run_id": str(calc_run.id),
            "project_duration_days": cpm["project_duration_days"],
            "critical_task_count": len(cpm["critical_task_ids"]),
        },
    )
    db.commit()

    envelope = CalculationEnvelope(
        calc_run_id=calc_run.id,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        module=ModuleName.SCHEDULE_4D,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        standard_ref=None,
        software_engine=engine,
        inputs=inputs,
        outputs=outputs,
        assumptions=assumptions,
        limitations=limitations,
        warnings=[],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=schedule.is_demo_data,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        linked_element_ids=linked_element_ids,
        executed_by=current_user.id,
        executed_at=executed_at,
    )

    return CpmResultResponse(
        schedule_version_id=schedule.id,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        start_date=schedule.start_date,
        calendar_type=schedule.calendar_type,
        solver_engine=engine,
        project_duration_days=cpm["project_duration_days"],
        critical_task_ids=[uuid.UUID(tid) for tid in cpm["critical_task_ids"]],
        critical_path_wbs_codes=cpm["critical_path_wbs_codes"],
        tasks=[
            CpmTaskResult(
                task_id=uuid.UUID(row["task_id"]),
                wbs_code=row["wbs_code"],
                name=row["name"],
                is_milestone=row["is_milestone"],
                duration_days=row["duration_days"],
                early_start_day=row["early_start_day"],
                early_finish_day=row["early_finish_day"],
                late_start_day=row["late_start_day"],
                late_finish_day=row["late_finish_day"],
                total_float_days=row["total_float_days"],
                free_float_days=row["free_float_days"],
                is_critical=row["is_critical"],
                planned_start_date=row["planned_start_date"],
                planned_finish_date=row["planned_finish_date"],
            )
            for row in cpm["tasks"]
        ],
        calc_run_id=calc_run.id,
        calculation_envelope=envelope,
    )


@router.post("/schedules/{schedule_id}/optimize-resources", response_model=ResourceOptimizeResponse)
def run_optimize_resources(
    schedule_id: uuid.UUID,
    payload: ResourceOptimizeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ResourceOptimizeResponse:
    """Run OR-Tools CP-SAT cumulative resource-constrained scheduling."""
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(
        db,
        project_id=schedule.project_id,
        user=current_user,
        allowed_roles=_EDIT_ROLES,
    )
    tasks = db.scalars(
        select(ScheduleTask).where(ScheduleTask.schedule_version_id == schedule.id)
    ).all()
    deps = db.scalars(
        select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
    ).all()
    task_dicts = [_task_to_dict(t) for t in tasks]
    dep_dicts = [_dep_to_dict(d) for d in deps]

    result = optimize_schedule_cp_sat(
        task_dicts,
        dep_dicts,
        start_date=schedule.start_date,
        resource_limits=payload.resource_limits,
        calendar_type=schedule.calendar_type,
        max_time_seconds=payload.max_time_seconds,
    )

    if result["status"] in ("OPTIMAL", "FEASIBLE") and result["tasks"]:
        inputs: dict[str, InputValue] = {
            "schedule_version_id": InputValue(
                value=str(schedule.id),
                source=DataOrigin.SYNTHETIC_DEMO if schedule.is_demo_data else DataOrigin.USER_MANUAL_INPUT,
                verified_by_user=not schedule.is_demo_data,
            ),
            "resource_limits": InputValue(
                value=result["resource_limits"],
                source=DataOrigin.USER_MANUAL_INPUT,
                verified_by_user=True,
            ),
        }
        calc_run = CalcRun(
            id=new_uuid7(),
            project_id=schedule.project_id,
            revision_id=schedule.revision_id,
            module=ModuleName.SCHEDULE_4D,
            method_name=ORTOOLS_METHOD_NAME,
            method_version=ORTOOLS_METHOD_VERSION,
            standard_ref=None,
            software_engine=result["solver_engine"],
            inputs_json={k: v.model_dump(mode="json") for k, v in inputs.items()},
            outputs_json={
                "status": result["status"],
                "unconstrained_duration_days": result["unconstrained_duration_days"],
                "optimized_duration_days": result["optimized_duration_days"],
            },
            assumptions_json=[
                "Non-preemptive activities with constant integer resource demand over duration.",
                "Cumulative resource capacity applied across all tasks referencing each named resource.",
            ],
            limitations_json=[
                "Single-mode FS dependencies only; no resource calendars or overtime modeling.",
                "UNAPPROVED DRAFT — does not overwrite CPM baseline automatically.",
            ],
            warnings_json=[],
            inputs_hash=compute_inputs_hash(
                revision_id=schedule.revision_id,
                method_name=ORTOOLS_METHOD_NAME,
                method_version=ORTOOLS_METHOD_VERSION,
                inputs=inputs,
            ),
            is_safety_critical=False,
            is_synthetic_demo=schedule.is_demo_data,
            validation_status=ValidationStatus.DRAFT_COMPUTED,
            executed_by=current_user.id,
            executed_at=datetime.now(UTC),
        )
        db.add(calc_run)
        record_audit_event(
            db,
            request=request,
            module=ModuleName.SCHEDULE_4D,
            action="SCHEDULE_ORTOOLS_OPTIMIZED",
            entity_type="schedule_version",
            entity_id=schedule.id,
            actor=current_user,
            project_id=schedule.project_id,
            revision_id=schedule.revision_id,
            payload={
                "status": result["status"],
                "unconstrained_duration_days": result["unconstrained_duration_days"],
                "optimized_duration_days": result["optimized_duration_days"],
                "resource_limits": result["resource_limits"],
            },
        )
        db.commit()

    return ResourceOptimizeResponse(
        schedule_id=schedule.id,
        solver_engine=result["solver_engine"],
        status=result["status"],
        unconstrained_duration_days=result["unconstrained_duration_days"],
        optimized_duration_days=result["optimized_duration_days"],
        resource_limits=result["resource_limits"],
        tasks=[
            ResourceOptimizedTask(
                task_id=uuid.UUID(row["task_id"]),
                wbs_code=row["wbs_code"],
                name=row["name"],
                is_milestone=row["is_milestone"],
                duration_days=row["duration_days"],
                start_day=row["start_day"],
                finish_day=row["finish_day"],
                planned_start_date=row["planned_start_date"],
                planned_finish_date=row["planned_finish_date"],
                resource_demand=row["resource_demand"],
            )
            for row in result["tasks"]
        ],
        notes=result["notes"],
    )


@router.get("/schedules/{schedule_id}/export")
def download_schedule_export(
    schedule_id: uuid.UUID,
    fmt: ExportFormat = Query(default="xlsx", alias="format"),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(db, project_id=schedule.project_id, user=current_user)
    _, _, task_dicts, dep_dicts, _, _, validation = _assemble_schedule_bundle(db, schedule)

    schedule_dict = {
        "id": schedule.id,
        "project_id": schedule.project_id,
        "revision_id": schedule.revision_id,
        "name": schedule.name,
        "description": schedule.description,
        "start_date": schedule.start_date,
        "calendar_type": schedule.calendar_type,
        "is_demo_data": schedule.is_demo_data,
        "approval_status": schedule.approval_status,
        "solver_engine": schedule.solver_engine,
    }
    data, media_type, filename, sha256 = export_schedule(
        fmt=fmt,
        schedule=schedule_dict,
        tasks=task_dicts,
        dependencies=dep_dicts,
        validation=validation,
    )
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-SHA256": sha256,
            "X-Schedule-Approval-Status": schedule.approval_status,
        },
    )


@router.get("/schedules/{schedule_id}/timeline-state", response_model=TimelineStateResponse)
def get_timeline_state(
    schedule_id: uuid.UUID,
    target_date: date = Query(..., alias="date"),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TimelineStateResponse:
    schedule = _get_schedule_or_404(db, schedule_id)
    require_project_role(db, project_id=schedule.project_id, user=current_user)

    tasks = db.scalars(
        select(ScheduleTask).where(ScheduleTask.schedule_version_id == schedule.id)
    ).all()
    if not tasks:
        return TimelineStateResponse(
            schedule_id=schedule.id,
            target_date=target_date,
            element_states={},
            linked_task_count=0,
        )

    links = db.scalars(
        select(ScheduleTaskElement).where(
            ScheduleTaskElement.task_id.in_([t.id for t in tasks]),
            ScheduleTaskElement.link_status == "ACTIVE",
        )
    ).all()
    elements_by_task: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for link in links:
        elements_by_task[link.task_id].append(link.element_id)

    task_dicts = [
        {
            "id": str(t.id),
            "planned_start_date": t.planned_start_date,
            "planned_finish_date": t.planned_finish_date,
            "element_ids": [str(eid) for eid in elements_by_task.get(t.id, [])],
        }
        for t in tasks
        if t.id in elements_by_task
    ]
    element_states = compute_timeline_state(task_dicts, target_date)
    return TimelineStateResponse(
        schedule_id=schedule.id,
        target_date=target_date,
        element_states=element_states,  # type: ignore[arg-type]
        linked_task_count=len(task_dicts),
    )
