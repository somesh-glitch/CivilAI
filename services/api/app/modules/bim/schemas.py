"""Pydantic v2 schemas for BIM model generation, upload, inspection, and artifact metadata."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.shared.enums import DataOrigin, ValidationStatus


class ConceptBuildingRequest(BaseModel):
    """Explicit user-supplied geometry parameters for a conceptual commercial building RC frame.

    Every structural/dimensional input is strictly required with NO hidden engineering defaults.
    Generated output is tagged PARAMETRIC_GENERATOR_UNVERIFIED and is NOT a verified structural design.
    """

    name: str = Field(min_length=2, max_length=200)
    footprint_width_m: float = Field(gt=0, description="Total building footprint width along X (m).")
    footprint_length_m: float = Field(gt=0, description="Total building footprint length along Y (m).")
    bays_x: int = Field(ge=1, le=50, description="Number of structural bays along X.")
    bays_y: int = Field(ge=1, le=50, description="Number of structural bays along Y.")
    storey_count: int = Field(ge=1, le=100, description="Total number of storeys above base.")
    storey_height_m: float = Field(gt=0, description="Floor-to-floor storey height (m).")
    column_width_m: float = Field(gt=0, description="Column cross-section width along X (m).")
    column_depth_m: float = Field(gt=0, description="Column cross-section depth along Y (m).")
    beam_width_m: float = Field(gt=0, description="Beam cross-section width (m).")
    beam_depth_m: float = Field(gt=0, description="Beam cross-section overall depth (m).")
    slab_thickness_m: float = Field(gt=0, description="Floor/roof slab thickness (m).")
    concrete_grade_label: str | None = Field(
        default=None,
        max_length=64,
        description="Optional user-supplied concrete grade label (never defaulted silently).",
    )

    @model_validator(mode="after")
    def _validate_vertical_clearances(self) -> ConceptBuildingRequest:
        if self.slab_thickness_m >= self.storey_height_m:
            raise ValueError("slab_thickness_m must be strictly less than storey_height_m.")
        if self.slab_thickness_m + self.beam_depth_m >= self.storey_height_m:
            raise ValueError(
                "slab_thickness_m + beam_depth_m must be strictly less than storey_height_m "
                "to preserve positive clear height below beams."
            )
        return self


class BimRevisionSyncSummary(BaseModel):
    """Element change counts produced when syncing an IFC model into a revision."""

    added_count: int
    modified_count: int
    removed_count: int
    unchanged_count: int


class BimModelResponse(BaseModel):
    """Active BIM model metadata, units, spatial hierarchy, counts, and parse warnings."""

    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    artifact_id: uuid.UUID
    ifc_schema: str
    spatial_tree_json: dict[str, Any]
    element_count: int
    length_unit: str | None = None
    area_unit: str | None = None
    volume_unit: str | None = None
    parser_engine: str
    parse_warnings_json: list[Any] = Field(default_factory=list)
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    counts_by_storey: dict[str, int] = Field(default_factory=dict)
    data_origin: DataOrigin | None = None
    sha256: str | None = None
    original_filename: str | None = None
    created_at: datetime


class BimUploadResponse(BaseModel):
    """Response envelope for multipart IFC file upload and revision synchronization."""

    bim_model: BimModelResponse
    artifact_id: uuid.UUID
    sha256: str
    size_bytes: int
    original_filename: str
    data_origin: DataOrigin
    validation_status: ValidationStatus = ValidationStatus.NOT_RUN
    sync_summary: BimRevisionSyncSummary
    warnings: list[str] = Field(default_factory=list)


class BimGenerateResponse(BaseModel):
    """Response envelope for conceptual IFC4 generation and persistence."""

    bim_model: BimModelResponse
    artifact_id: uuid.UUID
    sha256: str
    size_bytes: int
    original_filename: str
    data_origin: DataOrigin = DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED
    validation_status: ValidationStatus = ValidationStatus.NOT_RUN
    summary: dict[str, Any]
    sync_summary: BimRevisionSyncSummary
    warnings: list[str] = Field(default_factory=list)
