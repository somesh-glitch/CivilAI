"""Pydantic request and response schemas for the GIS & Site Intelligence module."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field


class SetbackCheckRequest(BaseModel):
    """Explicit user-supplied geometry and CRS parameters for a 2D parcel/footprint check.

    No engineering defaults are supplied for geometries, CRS codes, or setbacks.
    """

    parcel_geojson: dict[str, Any] = Field(
        ...,
        description="GeoJSON Polygon or MultiPolygon geometry representing the site parcel.",
    )
    footprint_geojson: dict[str, Any] = Field(
        ...,
        description="GeoJSON Polygon or MultiPolygon geometry representing the building footprint.",
    )
    source_epsg: int = Field(
        ...,
        gt=0,
        description="EPSG code of the input GeoJSON coordinates (e.g., 4326 for WGS84 or 32643 for UTM 43N).",
    )
    projected_epsg: int = Field(
        ...,
        gt=0,
        description="Explicit projected metric EPSG code used for area, perimeter, and clearance measurements.",
    )
    min_setback_m: float = Field(
        ...,
        ge=0.0,
        allow_inf_nan=False,
        description="User-supplied uniform minimum setback distance from parcel boundary in metres.",
    )
    parcel_name: str | None = Field(default=None, max_length=200)
    footprint_name: str | None = Field(default=None, max_length=200)
    verified_by_user: bool = Field(
        default=False,
        description="Whether the user has verified the supplied geometries, CRS codes, and setback rule.",
    )
    is_synthetic_demo: bool = Field(
        default=False,
        description="Flag indicating synthetic demonstration data rather than real survey geometry.",
    )
    linked_element_ids: list[uuid.UUID] = Field(default_factory=list)


class GisFeature(BaseModel):
    """Single GeoJSON Feature serialized in WGS84 (EPSG:4326) with metric properties."""

    type: Literal["Feature"] = "Feature"
    id: str | None = None
    geometry: dict[str, Any]
    properties: dict[str, Any] = Field(default_factory=dict)


class GisFeatureCollectionResponse(BaseModel):
    """GeoJSON FeatureCollection response for persisted parcel and footprint geometries."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    crs_epsg: int = 4326
    features: list[GisFeature] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
