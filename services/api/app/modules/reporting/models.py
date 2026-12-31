"""Exported report snapshot ORM model."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("project_revisions.id"), nullable=False)
    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("artifacts.id"), nullable=False)
    report_type: Mapped[str] = mapped_column(Text, nullable=False)
    contains_unapproved_safety_critical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    included_calc_run_ids_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    generated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
