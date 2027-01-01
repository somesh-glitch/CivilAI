"""Pydantic v2 schemas for BIM model generation, upload, inspection, and artifact metadata."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.shared.enums import DataOrigin, ValidationStatus

_GRID_DIVISIBILITY_TOL = 1e-6
_MAX_BAYS = 50


class ConceptBuildingRequest(BaseModel):
    """Explicit user-supplied geometry parameters for a conceptual commercial building RC frame.

    Every structural/dimensional input is strictly required with NO hidden engineering defaults.
    Grid layout may be specified using explicit ``grid_spacing_x_m`` / ``grid_spacing_y_m``
    (checked for exact consistency with building dimensions) or ``bays_x`` / ``bays_y``.
    Generated output is tagged PARAMETRIC_GENERATOR_UNVERIFIED and is NOT a verified structural design.
    """

    name: str = Field(min_length=2, max_length=200)
    footprint_width_m: float = Field(gt=0, description="Total building footprint width along X (m).")
    footprint_length_m: float = Field(gt=0, description="Total building footprint length along Y (m).")
    grid_spacing_x_m: float | None = Field(
        default=None,
        gt=0,
        description="Explicit structural grid spacing along X (m). Must evenly divide footprint_width_m.",
    )
    grid_spacing_y_m: float | None = Field(
        default=None,
        gt=0,
        description="Explicit structural grid spacing along Y (m). Must evenly divide footprint_length_m.",
    )
    bays_x: int | None = Field(
        default=None,
        ge=1,
        le=_MAX_BAYS,
        description="Number of structural bays along X (alternative or cross-check for grid_spacing_x_m).",
    )
    bays_y: int | None = Field(
        default=None,
        ge=1,
        le=_MAX_BAYS,
        description="Number of structural bays along Y (alternative or cross-check for grid_spacing_y_m).",
    )
    storey_count: int = Field(ge=1, le=100, description="Total number of floors/storeys above base.")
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

    @staticmethod
    def _resolve_axis_grid(
        *,
        axis_label: str,
        total_m: float,
        spacing_m: float | None,
        bays: int | None,
        spacing_field: str,
        dim_field: str,
        bays_field: str,
    ) -> tuple[int, float]:
        if spacing_m is None and bays is None:
            raise ValueError(
                f"Missing {axis_label}-direction grid input: supply explicit {spacing_field} (m) "
                f"or {bays_field}."
            )

        if spacing_m is not None:
            if spacing_m > total_m + _GRID_DIVISIBILITY_TOL:
                raise ValueError(
                    f"{spacing_field} ({spacing_m} m) cannot exceed {dim_field} ({total_m} m)."
                )
            ratio = total_m / spacing_m
            nearest_bays = round(ratio)
            if nearest_bays < 1 or abs(ratio - nearest_bays) > _GRID_DIVISIBILITY_TOL:
                remainder = total_m - math_floor_multiple(total_m, spacing_m)
                raise ValueError(
                    f"{spacing_field} ({spacing_m} m) is inconsistent with {dim_field} ({total_m} m): "
                    f"ratio = {ratio:.4f} (remainder {remainder:.4f} m). "
                    f"Dimensions must be an exact whole multiple of grid spacing."
                )
            if nearest_bays > _MAX_BAYS:
                raise ValueError(
                    f"{spacing_field} ({spacing_m} m) produces {nearest_bays} bays along {axis_label}, "
                    f"exceeding maximum {_MAX_BAYS} bays."
                )
            if bays is not None and bays != nearest_bays:
                raise ValueError(
                    f"Inconsistent {axis_label}-direction grid inputs: {dim_field} ({total_m} m) / "
                    f"{spacing_field} ({spacing_m} m) = {nearest_bays} bays, but {bays_field} = {bays}."
                )
            return int(nearest_bays), float(spacing_m)

        assert bays is not None
        return int(bays), float(total_m / bays)

    @property
    def resolved_bays_x(self) -> int:
        if self.bays_x is not None:
            return self.bays_x
        assert self.grid_spacing_x_m is not None
        return int(round(self.footprint_width_m / self.grid_spacing_x_m))

    @property
    def resolved_bays_y(self) -> int:
        if self.bays_y is not None:
            return self.bays_y
        assert self.grid_spacing_y_m is not None
        return int(round(self.footprint_length_m / self.grid_spacing_y_m))

    @property
    def resolved_grid_spacing_x_m(self) -> float:
        if self.grid_spacing_x_m is not None:
            return float(self.grid_spacing_x_m)
        assert self.bays_x is not None
        return float(self.footprint_width_m / self.bays_x)

    @property
    def resolved_grid_spacing_y_m(self) -> float:
        if self.grid_spacing_y_m is not None:
            return self.grid_spacing_y_m
        assert self.bays_y is not None
        return float(self.footprint_length_m / self.bays_y)

    @model_validator(mode="after")
    def _validate_geometry_consistency(self) -> ConceptBuildingRequest:
        bays_x, spacing_x = self._resolve_axis_grid(
            axis_label="X",
            total_m=self.footprint_width_m,
            spacing_m=self.grid_spacing_x_m,
            bays=self.bays_x,
            spacing_field="grid_spacing_x_m",
            dim_field="footprint_width_m",
            bays_field="bays_x",
        )
        bays_y, spacing_y = self._resolve_axis_grid(
            axis_label="Y",
            total_m=self.footprint_length_m,
            spacing_m=self.grid_spacing_y_m,
            bays=self.bays_y,
            spacing_field="grid_spacing_y_m",
            dim_field="footprint_length_m",
            bays_field="bays_y",
        )
        # Keep resolved values consistent on the model instance for downstream consumers
        self.bays_x = bays_x
        self.bays_y = bays_y
        self.grid_spacing_x_m = round(spacing_x, 6)
        self.grid_spacing_y_m = round(spacing_y, 6)

        if self.column_width_m >= spacing_x:
            raise ValueError(
                f"column_width_m ({self.column_width_m} m) must be strictly less than "
                f"X grid spacing ({spacing_x:.4f} m)."
            )
        if self.column_depth_m >= spacing_y:
            raise ValueError(
                f"column_depth_m ({self.column_depth_m} m) must be strictly less than "
                f"Y grid spacing ({spacing_y:.4f} m)."
            )
        if self.beam_width_m >= min(spacing_x, spacing_y):
            raise ValueError(
                f"beam_width_m ({self.beam_width_m} m) must be strictly less than the smallest "
                f"grid spacing ({min(spacing_x, spacing_y):.4f} m)."
            )
        if self.slab_thickness_m >= self.storey_height_m:
            raise ValueError("slab_thickness_m must be strictly less than storey_height_m.")
        if self.slab_thickness_m + self.beam_depth_m >= self.storey_height_m:
            raise ValueError(
                "slab_thickness_m + beam_depth_m must be strictly less than storey_height_m "
                "to preserve positive clear height below beams."
            )
        return self


def math_floor_multiple(total: float, step: float) -> float:
    return int(total // step) * step


class IfcExportVerification(BaseModel):
    """Result of reopening and validating the exported IFC binary via IfcOpenShell."""

    reopened_and_parsed: bool
    schema_validation_issues: int
    schema_validation_messages: list[str] = Field(default_factory=list)
    verified_element_count: int
    verified_unique_global_ids: int
    verified_storeys: int
    verified_grid_u_axes: int
    verified_grid_v_axes: int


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
    export_verification: IfcExportVerification | None = None
    warnings: list[str] = Field(default_factory=list)
