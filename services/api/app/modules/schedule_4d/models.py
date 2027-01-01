"""Construction scheduling and 4D BIM element linking ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import ValidationStatus


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ScheduleVersion(Base):
    __tablename__ = "schedule_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("project_revisions.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    calendar_type: Mapped[str] = mapped_column(Text, nullable=False, default="WORKING_DAYS_MON_FRI")
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_status: Mapped[str] = mapped_column(Text, nullable=False, default="UNAPPROVED_DRAFT")
    solver_engine: Mapped[str | None] = mapped_column(Text, nullable=True)
    calc_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=True)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="validation_status", native_enum=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ScheduleTask(Base):
    __tablename__ = "schedule_tasks"
    __table_args__ = (
        CheckConstraint(
            "duration_days IS NULL OR duration_days >= 0",
            name="ck_task_duration_nonneg",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    schedule_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("schedule_versions.id"), nullable=False, index=True
    )
    wbs_code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_milestone: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manual_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    manual_finish_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    data_origin: Mapped[str] = mapped_column(Text, nullable=False, default="USER_MANUAL_INPUT")
    resource_demand_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    early_start_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    early_finish_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    late_start_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    late_finish_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_float_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    free_float_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_critical: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    planned_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_finish_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class ScheduleDependency(Base):
    __tablename__ = "schedule_dependencies"
    __table_args__ = (
        CheckConstraint("predecessor_task_id <> successor_task_id", name="ck_dep_no_self_loop"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    schedule_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("schedule_versions.id"), nullable=False, index=True
    )
    predecessor_task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("schedule_tasks.id"), nullable=False)
    successor_task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("schedule_tasks.id"), nullable=False)
    dep_type: Mapped[str] = mapped_column(Text, nullable=False, default="FS")
    lag_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ScheduleTaskElement(Base):
    __tablename__ = "schedule_task_elements"

    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("schedule_tasks.id"), primary_key=True)
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), primary_key=True)
    link_status: Mapped[str] = mapped_column(Text, nullable=False, default="ACTIVE")
