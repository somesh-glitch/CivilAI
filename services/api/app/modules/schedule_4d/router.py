"""Construction scheduling and 4D BIM timeline API routes."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.projects.models import Element, ProjectRevision, User
from app.modules.schedule_4d.models import (
    ScheduleDependency,
    ScheduleTask,
    ScheduleTaskElement,
    ScheduleVersion,
)
from app.modules.schedule_4d.schemas import (
    CpmResultResponse,
    CpmTaskResult,
    DependencyCreateRequest,
    DependencyResponse,
    ScheduleCreateRequest,
    ScheduleResponse,
    TaskCreateRequest,
    TaskResponse,
    TimelineStateResponse,
)
from app.modules.schedule_4d.service import (
    METHOD_NAME,
    METHOD_VERSION,
    assert_acyclic,
    compute_cpm,
    compute_timeline_state,
    solver_engine_id,
    validate_calendar_type,
    validate_dep_type,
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


def _task_to_dict(task: ScheduleTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "wbs_code": task.wbs_code,
        "name": task.name,
        "duration_days": task.duration_days,
    }


def _dep_to_dict(dep: ScheduleDependency) -> dict[str, Any]:
    return {
        "predecessor_task_id": dep.predecessor_task_id,
        "successor_task_id": dep.successor_task_id,
        "dep_type": dep.dep_type,
        "lag_days": dep.lag_days,
    }


def _schedule_response(schedule: ScheduleVersion) -> ScheduleResponse:
    return ScheduleResponse(
        id=schedule.id,
        project_id=schedule.project_id,
        revision_id=schedule.revision_id,
        name=schedule.name,
        start_date=schedule.start_date,
        calendar_type=schedule.calendar_type,
        solver_engine=schedule.solver_engine,
        calc_run_id=schedule.calc_run_id,
        validation_status=schedule.validation_status,
        created_at=schedule.created_at,
    )


def _task_response(task: ScheduleTask, element_ids: list[uuid.UUID]) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        schedule_version_id=task.schedule_version_id,
        wbs_code=task.wbs_code,
        name=task.name,
        duration_days=task.duration_days,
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
    )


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
        start_date=payload.start_date,
        calendar_type=calendar_type,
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
        },
    )
    db.commit()
    db.refresh(schedule)
    return _schedule_response(schedule)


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

    task = ScheduleTask(
        id=new_uuid7(),
        schedule_version_id=schedule.id,
        wbs_code=payload.wbs_code.strip(),
        name=payload.name.strip(),
        duration_days=payload.duration_days,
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
            "duration_days": task.duration_days,
            "linked_element_count": len(unique_element_ids),
        },
    )
    db.commit()
    db.refresh(task)
    return _task_response(task, unique_element_ids)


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
    task_dicts = [_task_to_dict(t) for t in tasks]

    existing_deps = db.scalars(
        select(ScheduleDependency).where(ScheduleDependency.schedule_version_id == schedule.id)
    ).all()
    candidate_deps = [_dep_to_dict(d) for d in existing_deps]
    candidate_deps.append(
        {
            "predecessor_task_id": payload.predecessor_task_id,
            "successor_task_id": payload.successor_task_id,
            "dep_type": dep_type,
            "lag_days": payload.lag_days,
        }
    )

    # Validates task membership, supported dep_type, lag >= 0, and rejects cycles via NetworkX.
    assert_acyclic(task_dicts, candidate_deps)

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
    )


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
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
        "start_date": InputValue(
            value=schedule.start_date.isoformat(),
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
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
                    "duration_days": t["duration_days"],
                }
                for t in sorted(task_dicts, key=lambda x: (x["wbs_code"], str(x["id"])))
            ],
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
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
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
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
        "Unconstrained resource availability (no crew/equipment leveling applied).",
    ]
    limitations = [
        "Does not support SS, FF, SF dependencies or negative lead times.",
        "Does not perform OR-Tools CP-SAT resource-constrained leveling.",
        "Planned dates reflect early-start schedule only.",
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
        is_synthetic_demo=False,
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
        is_synthetic_demo=False,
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
