"""Pydantic request and response schemas for the GIS & Site Intelligence module."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.shared.enums import DataOrigin


class SetbackCheckRequest(BaseModel):
    """Explicit user-supplied geometry and CRS parameters for a 2D parcel/footprint check.

    No engineering defaults are supplied for geometries, CRS codes, or setbacks.
    Either parcel_geojson or parcel_id must be provided.
    """

    parcel_geojson: dict[str, Any] | None = Field(
        default=None,
        description="GeoJSON Polygon or MultiPolygon geometry representing the site parcel.",
    )
    parcel_id: uuid.UUID | None = Field(
        default=None,
        description="Optional persisted GisParcel UUID to check against instead of inline parcel_geojson.",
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
    persist_footprint: bool = Field(
        default=False,
        description="When True and parcel_id is provided, persist the checked footprint in PostGIS.",
    )
    verified_by_user: bool = Field(
        default=False,
        description="Whether the user has verified the supplied geometries, CRS codes, and setback rule.",
    )
    is_synthetic_demo: bool = Field(
        default=False,
        description="Flag indicating synthetic demonstration data rather than real survey geometry.",
    )
    linked_element_ids: list[uuid.UUID] = Field(default_factory=list)


class ParcelImportRequest(BaseModel):
    """Direct GeoJSON site boundary import request with mandatory explicit CRS codes."""

    name: str = Field(..., min_length=1, max_length=200)
    geojson: dict[str, Any] = Field(
        ...,
        description="GeoJSON Polygon, MultiPolygon, Feature, or FeatureCollection.",
    )
    source_epsg: int | None = Field(
        default=None,
        gt=0,
        description="Explicit source EPSG code. Required unless embedded unambiguously in the GeoJSON.",
    )
    projected_epsg: int = Field(
        ...,
        gt=0,
        description="Explicit projected metric EPSG code for accurate area and perimeter computation.",
    )
    min_setback_m: float | None = Field(
        default=None,
        ge=0.0,
        allow_inf_nan=False,
        description="Optional user-supplied uniform setback reference stored with the parcel metadata.",
    )
    allow_crs_override: bool = Field(
        default=False,
        description="Explicitly allow source_epsg to override a conflicting embedded CRS.",
    )
    is_synthetic_demo: bool = Field(
        default=False,
        description="Must be True for synthetic demonstration datasets and False for actual imported site data.",
    )
    verified_by_user: bool = Field(default=False)


class CrsInfo(BaseModel):
    """Resolved coordinate reference system metadata from PyProj."""

    epsg: int | None = None
    name: str
    authority: str | None = None
    is_projected: bool
    is_geographic: bool
    axis_units: list[str]
    is_metric: bool
    wkt: str | None = None


class UtmSuggestion(BaseModel):
    """Advisory UTM EPSG suggestion derived from WGS84 centroid — never auto-applied."""

    suggested_epsg: int
    zone_name: str
    note: str = "Suggestion only — engineer/user must explicitly confirm projected_epsg before metric calculations."


class GeometryValidationSummary(BaseModel):
    """Summary of Shapely/GeoPandas geometry validation checks."""

    feature_count: int
    valid_count: int
    invalid_count: int
    geometry_types: list[str]
    issues: list[str] = Field(default_factory=list)


class CrsInspectResponse(BaseModel):
    """Result of inspecting an uploaded spatial file or GeoJSON payload."""

    filename: str
    detected_driver: str
    detected_crs: CrsInfo | None = None
    crs_source: Literal["EMBEDDED", "MISSING", "UNSUPPORTED"]
    feature_count: int
    geometry_types: list[str]
    bbox: list[float] | None = None
    utm_suggestion: UtmSuggestion | None = None
    validation: GeometryValidationSummary
    warnings: list[str] = Field(default_factory=list)


class ImportedParcelSummary(BaseModel):
    """Persisted PostGIS parcel summary returned after import or upload."""

    parcel_id: uuid.UUID
    name: str
    source_epsg: int
    projected_epsg: int
    area_m2: float
    perimeter_m: float
    data_origin: DataOrigin
    is_synthetic_demo: bool
    geometry_wgs84: dict[str, Any]
    bbox_wgs84: list[float]
    crs_detection_note: str
    warnings: list[str] = Field(default_factory=list)


class ParcelImportResponse(BaseModel):
    """Response for site boundary upload or GeoJSON import."""

    artifact_id: uuid.UUID | None = None
    sha256: str | None = None
    driver: str
    source_crs: CrsInfo
    projected_crs: CrsInfo
    parcels: list[ImportedParcelSummary]
    validation: GeometryValidationSummary
    data_origin: DataOrigin
    is_synthetic_demo: bool
    warnings: list[str] = Field(default_factory=list)


class CoordinateTransformRequest(BaseModel):
    """Standalone PyProj coordinate/geometry transformation request."""

    geojson: dict[str, Any] = Field(
        ...,
        description="GeoJSON geometry, Feature, or FeatureCollection to transform.",
    )
    source_epsg: int = Field(..., gt=0)
    target_epsg: int = Field(..., gt=0)


class CoordinateTransformResponse(BaseModel):
    """Result of transforming GeoJSON coordinates between two explicit EPSG CRSs."""

    source_crs: CrsInfo
    target_crs: CrsInfo
    transformed_geojson: dict[str, Any]
    bbox: list[float]
    area_m2: float | None = None
    perimeter_m: float | None = None
    metric_note: str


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
    bbox: list[float] | None = None
    features: list[GisFeature] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AnalysisCapabilityStatus(BaseModel):
    """Honest availability state for a GIS analysis capability."""

    id: str
    name: str
    status: Literal["AVAILABLE", "UNAVAILABLE"]
    requires_engineer_review: bool
    reason: str


class GisCapabilitiesResponse(BaseModel):
    """Live GIS stack, GDAL/Rasterio/PostGIS availability, and honest analysis matrix."""

    geopandas_version: str
    shapely_version: str
    pyproj_version: str
    pyogrio_version: str
    gdal_version: str
    supported_vector_drivers: dict[str, str]
    rasterio_available: bool
    rasterio_version: str | None = None
    rasterio_note: str
    postgis_status: dict[str, Any]
    analyses: list[AnalysisCapabilityStatus]
