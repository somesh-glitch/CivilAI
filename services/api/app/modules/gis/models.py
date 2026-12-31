"""GIS parcels and building footprints backed by PostGIS geometries."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, Text, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid7
from app.shared.enums import DataOrigin


class GisParcel(Base):
    __tablename__ = "gis_parcels"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    artifact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("artifacts.id"), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_epsg: Mapped[int] = mapped_column(Integer, nullable=False)
    geom_wgs84: Mapped[Any] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=True), nullable=False
    )
    geom_projected: Mapped[Any | None] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=0, spatial_index=False), nullable=True
    )
    projected_epsg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    area_m2: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    perimeter_m: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    setback_rules_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    calc_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=True)
    data_origin: Mapped[DataOrigin] = mapped_column(
        SAEnum(DataOrigin, name="data_origin", native_enum=True), nullable=False
    )


class GisFootprint(Base):
    __tablename__ = "gis_footprints"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id"), nullable=False, index=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("project_revisions.id"), nullable=False, index=True
    )
    parcel_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gis_parcels.id"), nullable=False)
    element_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("elements.id"), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_epsg: Mapped[int] = mapped_column(Integer, nullable=False)
    geom_wgs84: Mapped[Any] = mapped_column(
        Geometry(geometry_type="POLYGON", srid=4326, spatial_index=True), nullable=False
    )
    min_clearance_m: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    is_within_parcel: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_within_setbacks: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    calc_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("calc_runs.id"), nullable=True)
