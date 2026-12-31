"""Calculation runs, element traceability, and append-only engineer approvals."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    Boolean,
    DateTime,
    ForeignKey,
    Text,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import ModuleName, UserRole, ValidationStatus


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CalcRun(Base):
    __tablename__ = "calc_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    module: Mapped[ModuleName] = mapped_column(
        SAEnum(ModuleName, name="module_name", native_enum=True), nullable=False
    )
    method_name: Mapped[str] = mapped_column(Text, nullable=False)
    method_version: Mapped[str] = mapped_column(Text, nullable=False)
    standard_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    software_engine: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outputs_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    assumptions_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    limitations_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    warnings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    inputs_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    is_safety_critical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="validation_status", native_enum=True), nullable=False
    )
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CalcRunElement(Base):
    __tablename__ = "calc_run_elements"

    calc_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("calc_runs.id"), primary_key=True)
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), primary_key=True)


class ApprovalRecord(Base):
    """Append-only engineer decision record."""

    __tablename__ = "approval_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("project_revisions.id"), nullable=False)
    calc_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=False, index=True)
    reviewed_inputs_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    reviewer_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    reviewer_role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role", native_enum=True), nullable=False
    )
    license_ref_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
