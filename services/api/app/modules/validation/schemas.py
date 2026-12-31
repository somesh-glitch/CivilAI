"""Pydantic v2 schemas for validation, calculation runs, review queue, and engineer approvals."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import ModuleName, UserRole, ValidationStatus

DecisionType = Literal["APPROVED_BY_ENGINEER", "REJECTED_BY_ENGINEER"]


class ApprovalDecisionRequest(BaseModel):
    """Engineer approval or rejection payload bound cryptographically to inputs_hash."""

    decision: DecisionType
    reviewed_inputs_hash: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )
    rationale: str = Field(min_length=5)


class ApprovalRecordResponse(BaseModel):
    """Serialized append-only engineer approval decision record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    calc_run_id: uuid.UUID
    reviewed_inputs_hash: str
    decision: str
    reviewer_user_id: uuid.UUID
    reviewer_role: UserRole
    license_ref_snapshot: str | None = None
    rationale: str
    decided_at: datetime


class CalcRunResponse(BaseModel):
    """Full calculation transparency envelope plus approval history."""

    calc_run_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    module: ModuleName
    method_name: str
    method_version: str
    standard_ref: str | None = None
    software_engine: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    assumptions: list[str]
    limitations: list[str]
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    inputs_hash: str
    is_safety_critical: bool
    is_synthetic_demo: bool = False
    validation_status: ValidationStatus
    stale_reason: str | None = None
    linked_element_ids: list[uuid.UUID] = Field(default_factory=list)
    executed_by: uuid.UUID | None = None
    executed_at: datetime
    latest_approval: ApprovalRecordResponse | None = None
    approvals: list[ApprovalRecordResponse] = Field(default_factory=list)


class ReviewQueueItem(BaseModel):
    """Summary row for calculation runs awaiting licensed engineer review."""

    calc_run_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    module: ModuleName
    method_name: str
    method_version: str
    software_engine: str
    inputs_hash: str
    is_safety_critical: bool
    is_synthetic_demo: bool = False
    validation_status: ValidationStatus
    warning_count: int = 0
    linked_element_count: int = 0
    executed_by: uuid.UUID | None = None
    executed_at: datetime
