"""Cross-module coordination issues and RFIs ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Text, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import IssueSeverity, IssueStatus, UserRole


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
