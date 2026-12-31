"""Projects, users, revisions, elements, artifacts, and append-only audit ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import (
    DataOrigin,
    ElementChangeType,
    ModuleName,
    RevisionStatus,
    UserRole,
    ValidationStatus,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    global_role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role", native_enum=True), nullable=False
    )
    license_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_code: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    building_type: Mapped[str] = mapped_column(Text, nullable=False, default="COMMERCIAL_BUILDING")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    design_code_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    site_crs_epsg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectMember(Base):
    __tablename__ = "project_members"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), primary_key=True)
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role", native_enum=True), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ProjectRevision(Base):
    __tablename__ = "project_revisions"
    __table_args__ = (UniqueConstraint("project_id", "rev_number", name="uq_project_rev_number"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    rev_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    change_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[RevisionStatus] = mapped_column(
        SAEnum(RevisionStatus, name="revision_status", native_enum=True),
        nullable=False,
        default=RevisionStatus.DRAFT,
    )
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True, index=True
    )
    module: Mapped[ModuleName] = mapped_column(
        SAEnum(ModuleName, name="module_name", native_enum=True), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    data_origin: Mapped[DataOrigin] = mapped_column(
        SAEnum(DataOrigin, name="data_origin", native_enum=True), nullable=False
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class Element(Base):
    __tablename__ = "elements"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    ifc_class: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    created_in_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ElementExternalRef(Base):
    __tablename__ = "element_external_refs"
    __table_args__ = (
        UniqueConstraint("project_id", "system", "external_key", name="uq_element_ext_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False)
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=False, index=True)
    system: Mapped[str] = mapped_column(Text, nullable=False)
    external_key: Mapped[str] = mapped_column(Text, nullable=False)


class ElementVersion(Base):
    __tablename__ = "element_versions"
    __table_args__ = (
        UniqueConstraint("element_id", "revision_id", name="uq_element_version_rev"),
        Index("ix_element_versions_rev_storey", "revision_id", "storey_name"),
        Index("ix_element_versions_props_gin", "properties_json", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    element_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    change_type: Mapped[ElementChangeType] = mapped_column(
        SAEnum(ElementChangeType, name="element_change_type", native_enum=True), nullable=False
    )
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    storey_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    material_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    properties_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    qto_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    bbox_min_json: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)
    bbox_max_json: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)
    geometry_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    properties_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    data_origin: Mapped[DataOrigin] = mapped_column(
        SAEnum(DataOrigin, name="data_origin", native_enum=True), nullable=False
    )
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="validation_status", native_enum=True),
        nullable=False,
        default=ValidationStatus.NOT_RUN,
    )


class AuditEvent(Base):
    """Append-only audit trail. Mutations blocked by DB trigger & service policy."""

    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=True, index=True)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True, index=True
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    actor_role: Mapped[str] = mapped_column(Text, nullable=False)
    module: Mapped[ModuleName] = mapped_column(
        SAEnum(ModuleName, name="module_name", native_enum=True), nullable=False
    )
    action: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class Building(Base):
    """Logical building entity belonging to a Project (user-supplied metadata only)."""

    __tablename__ = "buildings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    building_type: Mapped[str] = mapped_column(Text, nullable=False, default="COMMERCIAL_BUILDING")
    storey_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gross_floor_area_m2: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    height_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[DataOrigin] = mapped_column(
        SAEnum(DataOrigin, name="data_origin", native_enum=True),
        nullable=False,
        default=DataOrigin.USER_MANUAL_INPUT,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
