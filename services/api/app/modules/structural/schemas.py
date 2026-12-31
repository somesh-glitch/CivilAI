"""Pydantic request schemas for the structural module.

Engineering honesty policy:
- Every physical input requires an explicit numeric value AND explicit unit string.
- No default engineering load, span, stiffness, or section property values exist.
- Optional stiffness inputs (E, I) must be supplied as complete (value, unit) pairs.
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


class SupportType(StrEnum):
    """Supported idealized 2D determinate beam boundary conditions."""

    SIMPLY_SUPPORTED = "SIMPLY_SUPPORTED"
    CANTILEVER = "CANTILEVER"


def _strip_required_unit(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Unit string must not be empty or whitespace.")
    return cleaned


def _strip_optional_unit(value: str | None) -> str | None:
    if value is None:
        return None
    return _strip_required_unit(value)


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
