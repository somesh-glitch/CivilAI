"""Standardized CalculationEnvelope schema and deterministic input hashing."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.shared.enums import DataOrigin, ModuleName, ValidationStatus


class InputValue(BaseModel):
    value: Any
    unit: str | None = None
    source: DataOrigin
    verified_by_user: bool = False


class OutputValue(BaseModel):
    value: Any
    unit: str | None = None
    formula_note: str | None = None


class WarningItem(BaseModel):
    code: str
    message: str


class CalculationEnvelope(BaseModel):
    """Mandatory transparency envelope for every CivilAI engineering output."""

    calc_run_id: UUID
    project_id: UUID
    revision_id: UUID
    module: ModuleName
    method_name: str
    method_version: str
    standard_ref: str | None = None
    software_engine: str
    inputs: dict[str, InputValue]
    outputs: dict[str, OutputValue]
    assumptions: list[str] = Field(min_length=1)
    limitations: list[str] = Field(min_length=1)
    warnings: list[WarningItem] = Field(default_factory=list)
    inputs_hash: str = Field(min_length=64, max_length=64)
    is_safety_critical: bool
    is_synthetic_demo: bool = False
    validation_status: ValidationStatus
    stale_reason: str | None = None
    linked_element_ids: list[UUID] = Field(default_factory=list)
    executed_by: UUID | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def compute_inputs_hash(
    *,
    revision_id: UUID,
    method_name: str,
    method_version: str,
    inputs: dict[str, InputValue],
) -> str:
    """Compute canonical SHA-256 hash tying outputs to exact inputs and revision."""
    canonical = {
        "revision_id": str(revision_id),
        "method_name": method_name,
        "method_version": method_version,
        "inputs": {k: v.model_dump(mode="json") for k, v in sorted(inputs.items())},
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
