"""Pydantic request & response schemas for the structural module.

Engineering honesty policy:
- Every physical input requires an explicit numeric value AND explicit unit string.
- No default engineering load, span, stiffness, material, or section property values exist.
- Optional stiffness inputs (E, I) must be supplied as complete (value, unit) pairs.
- Result classification labels distinguish:
  DEMONSTRATION | CALCULATED | INDEPENDENTLY_CHECKED | ENGINEER_APPROVED
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.shared.enums import ValidationStatus


class SupportType(StrEnum):
    """Supported idealized 2D determinate beam boundary conditions."""

    SIMPLY_SUPPORTED = "SIMPLY_SUPPORTED"
    CANTILEVER = "CANTILEVER"


class ResultClassification(StrEnum):
    """Mandatory honest label distinguishing result provenance and verification state."""

    DEMONSTRATION = "DEMONSTRATION"
    CALCULATED = "CALCULATED"
    INDEPENDENTLY_CHECKED = "INDEPENDENTLY_CHECKED"
    ENGINEER_APPROVED = "ENGINEER_APPROVED"


class LoadDirection(StrEnum):
    """Coordinate system for distributed member loads."""

    GLOBAL_Y = "GLOBAL_Y"
    LOCAL_PERP = "LOCAL_PERP"


class LoadType(StrEnum):
    """Unfactored load category tag (no load combination factors are auto-applied)."""

    DEAD = "DEAD"
    SDL = "SDL"
    LIVE = "LIVE"
    WIND = "WIND"
    SEISMIC = "SEISMIC"
    OTHER = "OTHER"


def _strip_required_unit(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Unit string must not be empty or whitespace.")
    return cleaned


def _strip_optional_unit(value: str | None) -> str | None:
    if value is None:
        return None
    return _strip_required_unit(value)


def _strip_required_id(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Identifier must not be empty or whitespace.")
    return cleaned


# ---------------------------------------------------------------------------
# Determinate quick-check schemas (backward-compatible)
# ---------------------------------------------------------------------------


class Beam2DCheckRequest(BaseModel):
    """Explicit user-supplied inputs for a 2D determinate Euler-Bernoulli beam check."""

    support_type: SupportType
    span_value: float = Field(gt=0, allow_inf_nan=False)
    span_unit: str = Field(min_length=1)
    uniform_load_value: float = Field(ge=0, allow_inf_nan=False)
    uniform_load_unit: str = Field(min_length=1)
    elastic_modulus_value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    elastic_modulus_unit: str | None = Field(default=None, min_length=1)
    inertia_value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    inertia_unit: str | None = Field(default=None, min_length=1)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @field_validator("span_unit", "uniform_load_unit")
    @classmethod
    def validate_required_units(cls, v: str) -> str:
        return _strip_required_unit(v)

    @field_validator("elastic_modulus_unit", "inertia_unit")
    @classmethod
    def validate_optional_units(cls, v: str | None) -> str | None:
        return _strip_optional_unit(v)

    @model_validator(mode="after")
    def validate_optional_pairs(self) -> Beam2DCheckRequest:
        if (self.elastic_modulus_value is None) != (self.elastic_modulus_unit is None):
            raise ValueError(
                "elastic_modulus_value and elastic_modulus_unit must both be supplied or both omitted."
            )
        if (self.inertia_value is None) != (self.inertia_unit is None):
            raise ValueError(
                "inertia_value and inertia_unit must both be supplied or both omitted."
            )
        return self


class TributaryLoadRequest(BaseModel):
    """Explicit user-supplied gravity area loads compiled over a tributary width."""

    tributary_width_value: float = Field(gt=0, allow_inf_nan=False)
    tributary_width_unit: str = Field(min_length=1)
    dead_load_value: float = Field(ge=0, allow_inf_nan=False)
    dead_load_unit: str = Field(min_length=1)
    live_load_value: float = Field(ge=0, allow_inf_nan=False)
    live_load_unit: str = Field(min_length=1)
    superimposed_dead_load_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    superimposed_dead_load_unit: str | None = Field(default=None, min_length=1)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @field_validator("tributary_width_unit", "dead_load_unit", "live_load_unit")
    @classmethod
    def validate_required_units(cls, v: str) -> str:
        return _strip_required_unit(v)

    @field_validator("superimposed_dead_load_unit")
    @classmethod
    def validate_optional_units(cls, v: str | None) -> str | None:
        return _strip_optional_unit(v)

    @model_validator(mode="after")
    def validate_optional_sdl_pair(self) -> TributaryLoadRequest:
        if (self.superimposed_dead_load_value is None) != (
            self.superimposed_dead_load_unit is None
        ):
            raise ValueError(
                "superimposed_dead_load_value and superimposed_dead_load_unit must both be supplied or both omitted."
            )
        return self


# ---------------------------------------------------------------------------
# 2D Frame / Structural Model Preparation schemas (NumPy/SciPy DSM)
# ---------------------------------------------------------------------------


class MaterialInput(BaseModel):
    """Explicit user-supplied linear-elastic material definition."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    elastic_modulus_value: float = Field(gt=0, allow_inf_nan=False)
    elastic_modulus_unit: str = Field(min_length=1)
    design_standard_note: str | None = None
    source_note: str | None = None

    @field_validator("id", "name")
    @classmethod
    def validate_id_and_name(cls, v: str) -> str:
        return _strip_required_id(v)

    @field_validator("elastic_modulus_unit")
    @classmethod
    def validate_unit(cls, v: str) -> str:
        return _strip_required_unit(v)


class SectionInput(BaseModel):
    """Explicit user-supplied 2D frame cross-section properties."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    area_value: float = Field(gt=0, allow_inf_nan=False)
    area_unit: str = Field(min_length=1)
    inertia_value: float = Field(gt=0, allow_inf_nan=False)
    inertia_unit: str = Field(min_length=1)
    depth_value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    depth_unit: str | None = Field(default=None, min_length=1)
    source_note: str | None = None

    @field_validator("id", "name")
    @classmethod
    def validate_id_and_name(cls, v: str) -> str:
        return _strip_required_id(v)

    @field_validator("area_unit", "inertia_unit")
    @classmethod
    def validate_units(cls, v: str) -> str:
        return _strip_required_unit(v)

    @field_validator("depth_unit")
    @classmethod
    def validate_optional_depth_unit(cls, v: str | None) -> str | None:
        return _strip_optional_unit(v)

    @model_validator(mode="after")
    def validate_depth_pair(self) -> SectionInput:
        if (self.depth_value is None) != (self.depth_unit is None):
            raise ValueError("depth_value and depth_unit must both be supplied or both omitted.")
        return self


class NodeInput(BaseModel):
    """2D structural node with explicit coordinates and translational/rotational restraints."""

    id: str = Field(min_length=1, max_length=64)
    label: str | None = None
    x_value: float = Field(allow_inf_nan=False)
    y_value: float = Field(allow_inf_nan=False)
    coord_unit: str = Field(min_length=1)
    restraint_ux: bool = False
    restraint_uy: bool = False
    restraint_rz: bool = False

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        return _strip_required_id(v)

    @field_validator("coord_unit")
    @classmethod
    def validate_unit(cls, v: str) -> str:
        return _strip_required_unit(v)


class MemberInput(BaseModel):
    """2D Euler-Bernoulli frame member connecting two nodes."""

    id: str = Field(min_length=1, max_length=64)
    label: str | None = None
    start_node_id: str = Field(min_length=1, max_length=64)
    end_node_id: str = Field(min_length=1, max_length=64)
    material_id: str = Field(min_length=1, max_length=64)
    section_id: str = Field(min_length=1, max_length=64)
    linked_element_id: UUID | None = None

    @field_validator("id", "start_node_id", "end_node_id", "material_id", "section_id")
    @classmethod
    def validate_ids(cls, v: str) -> str:
        return _strip_required_id(v)


class NodalLoadInput(BaseModel):
    """Explicit unfactored nodal point load in global 2D coordinates (+X right, +Y up, +Mz CCW)."""

    id: str = Field(min_length=1, max_length=64)
    node_id: str = Field(min_length=1, max_length=64)
    fx_value: float = Field(allow_inf_nan=False)
    fy_value: float = Field(allow_inf_nan=False)
    mz_value: float = Field(allow_inf_nan=False)
    force_unit: str = Field(min_length=1)
    moment_unit: str = Field(min_length=1)
    load_type: LoadType
    note: str | None = None

    @field_validator("id", "node_id")
    @classmethod
    def validate_ids(cls, v: str) -> str:
        return _strip_required_id(v)

    @field_validator("force_unit", "moment_unit")
    @classmethod
    def validate_units(cls, v: str) -> str:
        return _strip_required_unit(v)


class MemberUniformLoadInput(BaseModel):
    """Explicit unfactored uniform distributed load along a member."""

    id: str = Field(min_length=1, max_length=64)
    member_id: str = Field(min_length=1, max_length=64)
    w_value: float = Field(allow_inf_nan=False)
    load_unit: str = Field(min_length=1)
    direction: LoadDirection = LoadDirection.GLOBAL_Y
    load_type: LoadType
    note: str | None = None

    @field_validator("id", "member_id")
    @classmethod
    def validate_ids(cls, v: str) -> str:
        return _strip_required_id(v)

    @field_validator("load_unit")
    @classmethod
    def validate_unit(cls, v: str) -> str:
        return _strip_required_unit(v)


class StructuralModelRequest(BaseModel):
    """Complete user-supplied 2D structural frame/beam model definition.

    All collections default to empty so the system never invents loads, materials,
    sections, nodes, members, or boundary conditions.
    """

    model_name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    design_code_note: str | None = None
    is_synthetic_demo: bool = False
    demo_label: str | None = None
    verified_by_user: bool = False
    materials: list[MaterialInput] = Field(default_factory=list)
    sections: list[SectionInput] = Field(default_factory=list)
    nodes: list[NodeInput] = Field(default_factory=list)
    members: list[MemberInput] = Field(default_factory=list)
    nodal_loads: list[NodalLoadInput] = Field(default_factory=list)
    member_loads: list[MemberUniformLoadInput] = Field(default_factory=list)

    @field_validator("model_name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return _strip_required_id(v)


class ValidationIssue(BaseModel):
    severity: Literal["ERROR", "WARNING"]
    code: str
    field: str
    message: str


class ModelValidationResponse(BaseModel):
    """Stage 2 structured validation report for a 2D structural model."""

    is_valid: bool
    ready_for_analysis: bool
    stage: Literal["INPUT_VALIDATION"] = "INPUT_VALIDATION"
    node_count: int
    member_count: int
    material_count: int
    section_count: int
    load_count: int
    dof_count: int
    free_dof_count: int
    restrained_dof_count: int
    stiffness_condition_number: float | None = None
    checks_passed: list[str] = Field(default_factory=list)
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)
    normalized_summary: dict[str, Any] = Field(default_factory=dict)


class EngineCapabilitiesResponse(BaseModel):
    """Honest runtime status of numerical analysis engines."""

    python_version: str
    active_engines: list[dict[str, Any]]
    openseespy: dict[str, Any]
    code_design: dict[str, Any]


class DemonstrationModelResponse(BaseModel):
    """Clearly scoped synthetic demonstration model with documented reference solution."""

    id: str
    title: str
    classification: ResultClassification = ResultClassification.DEMONSTRATION
    scope_note: str
    reference_source: str
    reference_expectations: dict[str, Any]
    model: StructuralModelRequest


class StructuralRunSummary(BaseModel):
    """Stored structural calculation run row with honest classification & status labels."""

    calc_run_id: UUID
    project_id: UUID
    revision_id: UUID
    method_name: str
    method_version: str
    software_engine: str
    model_name: str | None = None
    result_classification: ResultClassification
    validation_status: ValidationStatus
    is_safety_critical: bool
    is_synthetic_demo: bool
    has_independent_check: bool = False
    independent_check_passed: bool | None = None
    warning_count: int = 0
    inputs_hash: str
    executed_by: UUID | None = None
    executed_at: datetime
    latest_approval_decision: str | None = None
    latest_reviewer_role: str | None = None
    latest_decided_at: datetime | None = None
