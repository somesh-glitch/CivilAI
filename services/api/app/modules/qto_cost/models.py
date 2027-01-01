"""QTO snapshots, versioned unit-rate cost catalogs, and indicative BOQ estimate ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import QtoSource, ValidationStatus


def _utcnow() -> datetime:
    return datetime.now(UTC)


class QtoSnapshot(Base):
    __tablename__ = "qto_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    bim_model_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("bim_models.id"), nullable=True)
    calc_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=True)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="validation_status", native_enum=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class QtoLine(Base):
    __tablename__ = "qto_lines"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id",
            "element_id",
            "metric_name",
            name="uq_qto_line_snapshot_element_metric",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("qto_snapshots.id"), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=False, index=True)
    ifc_global_id: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    ifc_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    element_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    storey_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric_name: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[QtoSource] = mapped_column(
        SAEnum(QtoSource, name="qto_source", native_enum=True), nullable=False
    )
    calculation_method: Mapped[str] = mapped_column(Text, nullable=False, default="legacy_extraction")
    source_property_ref: Mapped[str | None] = mapped_column(Text, nullable=True)


class CostCatalog(Base):
    __tablename__ = "cost_catalogs"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "name",
            "version_number",
            name="uq_cost_catalog_project_name_version",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("cost_catalogs.id"), nullable=True
    )
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    source_reference: Mapped[str] = mapped_column(Text, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CostCatalogItem(Base):
    __tablename__ = "cost_catalog_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    catalog_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("cost_catalogs.id"), nullable=False, index=True)
    cost_code: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    unit_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rate_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class CostEstimate(Base):
    __tablename__ = "cost_estimates"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("project_revisions.id"), nullable=False)
    qto_snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("qto_snapshots.id"), nullable=False)
    catalog_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("cost_catalogs.id"), nullable=False)
    catalog_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    total_priced_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    unpriced_line_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    calc_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=True)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="validation_status", native_enum=True), nullable=False
    )
    report_disclaimer: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CostEstimateLine(Base):
    __tablename__ = "cost_estimate_lines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    estimate_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("cost_estimates.id"), nullable=False, index=True)
    qto_line_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("qto_lines.id"), nullable=False)
    cost_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("cost_catalog_items.id"), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    qto_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalog_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    pricing_status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
