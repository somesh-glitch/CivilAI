"""BIM model metadata ORM table."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7


def _utcnow() -> datetime:
    return datetime.now(UTC)


class BimModel(Base):
    __tablename__ = "bim_models"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("artifacts.id"), nullable=False)
    ifc_schema: Mapped[str] = mapped_column(Text, nullable=False)
    spatial_tree_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    element_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    length_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    area_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    volume_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    parser_engine: Mapped[str] = mapped_column(Text, nullable=False)
    parse_warnings_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
