"""Cross-module coordination issues, element change history, and change-impact ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import ElementChangeType, IssueSeverity, IssueStatus, ModuleName, UserRole


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("project_revisions.id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[IssueSeverity] = mapped_column(
        SAEnum(IssueSeverity, name="issue_severity", native_enum=True), nullable=False
    )
    status: Mapped[IssueStatus] = mapped_column(
        SAEnum(IssueStatus, name="issue_status", native_enum=True),
        nullable=False,
        default=IssueStatus.OPEN,
    )
    assigned_role: Mapped[UserRole | None] = mapped_column(
        SAEnum(UserRole, name="user_role", native_enum=True), nullable=True
    )
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    linked_calc_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("calc_runs.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IssueElement(Base):
    __tablename__ = "issue_elements"

    issue_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("issues.id"), primary_key=True)
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), primary_key=True)


class ElementChangeEvent(Base):
    """Durable element-level change history between two project revisions."""

    __tablename__ = "element_change_events"
    __table_args__ = (
        UniqueConstraint(
            "previous_revision_id",
            "new_revision_id",
            "element_id",
            name="uq_elem_change_rev_pair",
        ),
        Index("ix_elem_change_proj_new_rev", "project_id", "new_revision_id"),
        Index("ix_elem_change_element_created", "element_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    previous_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True, index=True
    )
    new_revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=False, index=True)
    ifc_global_id: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    ifc_class: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    element_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    storey_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    change_type: Mapped[ElementChangeType] = mapped_column(
        SAEnum(ElementChangeType, name="element_change_type", native_enum=True), nullable=False
    )
    geometry_changed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    properties_changed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    changed_fields_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    previous_bbox_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    new_bbox_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ChangeImpactRecord(Base):
    """Cross-module change impact record & notification ledger.

    Records downstream artifacts affected by a revision change WITHOUT silently
    recalculating or approving engineering outputs.
    """

    __tablename__ = "change_impact_records"
    __table_args__ = (
        UniqueConstraint(
            "new_revision_id",
            "affected_module",
            "affected_entity_type",
            "affected_entity_id",
            "reason_code",
            name="uq_change_impact_dedup",
        ),
        Index("ix_change_impact_proj_new_rev", "project_id", "new_revision_id"),
        Index("ix_change_impact_element", "element_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    previous_revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    new_revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    element_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=True)
    affected_module: Mapped[ModuleName] = mapped_column(
        SAEnum(ModuleName, name="module_name", native_enum=True), nullable=False
    )
    affected_entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    affected_entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    reason_code: Mapped[str] = mapped_column(Text, nullable=False)
    reason_message: Mapped[str] = mapped_column(Text, nullable=False)
    recalculation_status: Mapped[str] = mapped_column(Text, nullable=False, default="REQUIRED")
    review_status: Mapped[str] = mapped_column(Text, nullable=False, default="REVIEW_REQUIRED")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledgement_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
