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
ValidationSeverity = Literal["ERROR", "WARNING", "INFO"]
ExportFormat = Literal["csv", "xlsx", "json", "p6_csv", "p6_xml_draft"]

SCHEDULE_DISCLAIMER = (
    "UNAPPROVED DRAFT PROGRAMME — Planning and coordination workspace output only. "
    "Not an approved construction baseline, contractual schedule, or PE-certified programme."
)
DEMO_DATA_LABEL = (
    "DEMONSTRATION DATA — Sample conceptual commercial-building construction sequence. "
    "Replace durations, logic, calendars, and resources with verified project-specific inputs."
)


class ScheduleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    start_date: date
    calendar_type: CalendarType = "WORKING_DAYS_MON_FRI"


class DemoScheduleCreateRequest(BaseModel):
    name: str = Field(
        default="Demo Commercial Building Sequence (Unapproved)",
        min_length=2,
        max_length=200,
    )
    start_date: date | None = None
    calendar_type: CalendarType = "WORKING_DAYS_MON_FRI"
    auto_map_ifc_elements: bool = True


class ScheduleResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    name: str
    description: str | None = None
    start_date: date
    calendar_type: str
    is_demo_data: bool = False
    approval_status: str = "UNAPPROVED_DRAFT"
    solver_engine: str | None = None
    calc_run_id: uuid.UUID | None = None
    validation_status: ValidationStatus
    created_at: datetime
    disclaimer: str = SCHEDULE_DISCLAIMER


class TaskCreateRequest(BaseModel):
    wbs_code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_milestone: bool = False
    duration_days: int | None = Field(default=None, ge=0)
    manual_start_date: date | None = None
    manual_finish_date: date | None = None
    resource_demand_json: dict[str, Any] | None = None
    element_ids: list[uuid.UUID] = Field(default_factory=list)


class TaskUpdateRequest(BaseModel):
    wbs_code: str | None = Field(default=None, min_length=1, max_length=80)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_milestone: bool | None = None
    duration_days: int | None = Field(default=None, ge=0)
    manual_start_date: date | None = None
    manual_finish_date: date | None = None
    resource_demand_json: dict[str, Any] | None = None


class TaskElementLinksUpdateRequest(BaseModel):
    element_ids: list[uuid.UUID] = Field(default_factory=list)


class LinkedElementSummary(BaseModel):
    element_id: uuid.UUID
    ifc_global_id: str | None = None
    ifc_class: str
    category: str
    name: str | None = None
    storey_name: str | None = None


class TaskResponse(BaseModel):
    id: uuid.UUID
    schedule_version_id: uuid.UUID
    wbs_code: str
    name: str
    description: str | None = None
    is_milestone: bool = False
    duration_days: int | None = None
    manual_start_date: date | None = None
    manual_finish_date: date | None = None
    data_origin: str = "USER_MANUAL_INPUT"
    resource_demand_json: dict[str, Any] | None = None
    early_start_day: int | None = None
    early_finish_day: int | None = None
    late_start_day: int | None = None
    late_finish_day: int | None = None
    total_float_days: int | None = None
    free_float_days: int | None = None
    is_critical: bool | None = None
    planned_start_date: date | None = None
    planned_finish_date: date | None = None
    element_ids: list[uuid.UUID] = Field(default_factory=list)
    linked_elements: list[LinkedElementSummary] = Field(default_factory=list)
    predecessors: list[str] = Field(default_factory=list)
    successors: list[str] = Field(default_factory=list)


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
    predecessor_wbs_code: str | None = None
    successor_wbs_code: str | None = None


class ValidationIssue(BaseModel):
    code: str
    severity: ValidationSeverity
    message: str
    task_id: str | None = None
    wbs_code: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ScheduleSummaryMetrics(BaseModel):
    total_activities: int
    milestone_count: int
    task_count: int
    critical_count: int
    missing_duration_count: int
    invalid_date_count: int
    logic_unlinked_count: int
    bim_unlinked_count: int
    dependency_count: int
    total_task_days: int
    average_duration_days: float | None = None
    project_duration_days: int | None = None
    pandas_version: str
    networkx_version: str


class ScheduleValidationResponse(BaseModel):
    schedule_id: uuid.UUID
    is_valid: bool
    has_warnings: bool
    error_count: int
    warning_count: int
    info_count: int
    cycle_detected: bool = False
    cycle_display: str | None = None
    issues: list[ValidationIssue]
    summary: ScheduleSummaryMetrics


class ScheduleDetailResponse(BaseModel):
    schedule: ScheduleResponse
    tasks: list[TaskResponse]
    dependencies: list[DependencyResponse]
    validation: ScheduleValidationResponse
    demo_label: str | None = None


class CpmTaskResult(BaseModel):
    task_id: uuid.UUID
    wbs_code: str
    name: str
    is_milestone: bool = False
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


class ResourceOptimizeRequest(BaseModel):
    resource_limits: dict[str, int] = Field(
        default_factory=dict,
        description="Maximum concurrent resource capacity per named resource, e.g. {'crew': 6}.",
    )
    max_time_seconds: float = Field(default=10.0, gt=0.1, le=60.0)


class ResourceOptimizedTask(BaseModel):
    task_id: uuid.UUID
    wbs_code: str
    name: str
    is_milestone: bool
    duration_days: int
    start_day: int
    finish_day: int
    planned_start_date: date
    planned_finish_date: date
    resource_demand: dict[str, int] = Field(default_factory=dict)


class ResourceOptimizeResponse(BaseModel):
    schedule_id: uuid.UUID
    solver_engine: str
    status: str
    unconstrained_duration_days: int
    optimized_duration_days: int | None = None
    resource_limits: dict[str, int]
    tasks: list[ResourceOptimizedTask]
    notes: list[str]
    disclaimer: str = SCHEDULE_DISCLAIMER


class TimelineStateResponse(BaseModel):
    schedule_id: uuid.UUID
    target_date: date
    element_states: dict[str, TimelineState]
    linked_task_count: int


class PrimaveraFormatInfo(BaseModel):
    format_name: str
    extension: str
    support_status: Literal["EXPORT_ONLY_UNTESTED_IN_P6", "LOCAL_TABULAR_EXPORT", "NOT_IMPLEMENTED"]
    tested_with_primavera_software: bool
    notes: str


class PrimaveraCompatibilityResponse(BaseModel):
    direct_integration_supported: bool = False
    tested_with_primavera_software: bool = False
    summary: str
    formats_investigated: list[PrimaveraFormatInfo]
    recommended_exchange_workflow: list[str]
