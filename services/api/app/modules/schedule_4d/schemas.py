"""Pydantic request and response schemas for construction scheduling and 4D BIM."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.shared.enums import ValidationStatus
from app.shared.envelope import CalculationEnvelope

TimelineState = Literal["NOT_STARTED", "IN_PROGRESS", "COMPLETED"]
CalendarType = Literal["WORKING_DAYS_MON_FRI", "CALENDAR_DAYS"]


class ScheduleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    start_date: date
    calendar_type: CalendarType = "WORKING_DAYS_MON_FRI"


class ScheduleResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    name: str
    start_date: date
    calendar_type: str
    solver_engine: str | None
    calc_run_id: uuid.UUID | None
    validation_status: ValidationStatus
    created_at: datetime


class TaskCreateRequest(BaseModel):
    wbs_code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    duration_days: int = Field(ge=0)
    resource_demand_json: dict[str, Any] | None = None
    element_ids: list[uuid.UUID] = Field(default_factory=list)


class TaskResponse(BaseModel):
    id: uuid.UUID
    schedule_version_id: uuid.UUID
    wbs_code: str
    name: str
    duration_days: int
    resource_demand_json: dict[str, Any] | None
    early_start_day: int | None
    early_finish_day: int | None
    late_start_day: int | None
    late_finish_day: int | None
    total_float_days: int | None
    free_float_days: int | None
    is_critical: bool | None
    planned_start_date: date | None
    planned_finish_date: date | None
    element_ids: list[uuid.UUID] = Field(default_factory=list)


class DependencyCreateRequest(BaseModel):
    predecessor_task_id: uuid.UUID
    successor_task_id: uuid.UUID
    dep_type: str = Field(
        default="FS",
        min_length=1,
        max_length=16,
        description="Dependency relationship type. Only 'FS' (Finish-to-Start) is currently supported.",
    )
    lag_days: int = Field(default=0, ge=0)


class DependencyResponse(BaseModel):
    id: uuid.UUID
    schedule_version_id: uuid.UUID
    predecessor_task_id: uuid.UUID
    successor_task_id: uuid.UUID
    dep_type: str
    lag_days: int


class CpmTaskResult(BaseModel):
    task_id: uuid.UUID
    wbs_code: str
    name: str
    duration_days: int
    early_start_day: int
    early_finish_day: int
    late_start_day: int
    late_finish_day: int
    total_float_days: int
    free_float_days: int
    is_critical: bool
    planned_start_date: date
    planned_finish_date: date


class CpmResultResponse(BaseModel):
    schedule_version_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    start_date: date
    calendar_type: str
    solver_engine: str
    project_duration_days: int
    critical_task_ids: list[uuid.UUID]
    critical_path_wbs_codes: list[str]
    tasks: list[CpmTaskResult]
    calc_run_id: uuid.UUID | None = None
    calculation_envelope: CalculationEnvelope | None = None


class TimelineStateResponse(BaseModel):
    schedule_id: uuid.UUID
    target_date: date
    element_states: dict[str, TimelineState]
    linked_task_count: int
