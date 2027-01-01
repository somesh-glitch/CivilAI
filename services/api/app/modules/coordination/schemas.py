"""Pydantic v2 schemas for Cross-Module Coordination, Revision Impact & Traceability."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.shared.enums import ElementChangeType, IssueSeverity, IssueStatus, ModuleName, UserRole


class RevisionBrief(BaseModel):
    id: uuid.UUID
    rev_number: int
    label: str
    status: str
    parent_revision_id: uuid.UUID | None = None
    created_at: datetime


class AnalyzeImpactRequest(BaseModel):
    new_revision_id: uuid.UUID
    previous_revision_id: uuid.UUID | None = None


class ElementChangeEventResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    previous_revision_id: uuid.UUID | None
    new_revision_id: uuid.UUID
    element_id: uuid.UUID
    ifc_global_id: str | None
    ifc_class: str
    category: str
    element_name: str | None
    storey_name: str | None
    change_type: ElementChangeType
    geometry_changed: bool
    properties_changed: bool
    changed_fields: list[str]
    previous_bbox: dict[str, Any] | None = None
    new_bbox: dict[str, Any] | None = None
    created_at: datetime


class ChangeImpactRecordResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    previous_revision_id: uuid.UUID
    new_revision_id: uuid.UUID
    previous_rev_number: int | None = None
    new_rev_number: int | None = None
    element_id: uuid.UUID | None
    affected_module: ModuleName
    affected_entity_type: str
    affected_entity_id: uuid.UUID
    reason_code: str
    reason_message: str
    recalculation_status: str
    review_status: str
    is_read: bool
    acknowledged_by: uuid.UUID | None = None
    acknowledged_at: datetime | None = None
    acknowledgement_note: str | None = None
    created_at: datetime


class AffectedModuleSummary(BaseModel):
    module: ModuleName
    impact_count: int
    recalculation_status: str
    review_status: str
    reasons: list[str]


class RevisionImpactReportResponse(BaseModel):
    project_id: uuid.UUID
    previous_revision: RevisionBrief | None
    new_revision: RevisionBrief
    total_changed_elements: int
    added_count: int
    modified_count: int
    removed_count: int
    unchanged_count: int
    recalculation_status: str
    review_status: str
    changed_elements: list[ElementChangeEventResponse]
    affected_modules: list[AffectedModuleSummary]
    impacts: list[ChangeImpactRecordResponse]
    policy_notice: str = (
        "CivilAI never silently recalculates or approves engineering outputs. "
        "Affected records stay linked to their original revision and require explicit re-run or engineer review."
    )


class AcknowledgeImpactRequest(BaseModel):
    review_status: Literal["ACKNOWLEDGED", "RESOLVED"] = "ACKNOWLEDGED"
    acknowledgement_note: str | None = Field(default=None, max_length=1000)


class ElementTraceabilityResponse(BaseModel):
    project_id: uuid.UUID
    element_id: uuid.UUID
    ifc_global_id: str | None
    ifc_class: str
    category: str
    created_in_revision_id: uuid.UUID | None
    revisions: list[dict[str, Any]]
    change_history: list[ElementChangeEventResponse]
    quantity_links: list[dict[str, Any]]
    cost_links: list[dict[str, Any]]
    calculation_links: list[dict[str, Any]]
    schedule_links: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    impacts: list[ChangeImpactRecordResponse]


class IssueCreateRequest(BaseModel):
    revision_id: uuid.UUID
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=2, max_length=4000)
    category: str = Field(default="RFI", max_length=64)
    severity: IssueSeverity = IssueSeverity.WARNING
    assigned_role: UserRole | None = None
    linked_calc_run_id: uuid.UUID | None = None
    element_ids: list[uuid.UUID] = Field(default_factory=list)


class IssueUpdateRequest(BaseModel):
    status: IssueStatus | None = None
    severity: IssueSeverity | None = None
    assigned_role: UserRole | None = None
    description: str | None = None


class IssueResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    title: str
    description: str
    category: str
    severity: IssueSeverity
    status: IssueStatus
    assigned_role: UserRole | None
    linked_calc_run_id: uuid.UUID | None
    element_ids: list[uuid.UUID]
    created_at: datetime
    resolved_at: datetime | None
