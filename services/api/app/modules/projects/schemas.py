"""Pydantic schemas for authentication, projects, revisions, elements, and audit events."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field

from app.shared.enums import (
    DataOrigin,
    ElementChangeType,
    ModuleName,
    RevisionStatus,
    UserRole,
    ValidationStatus,
)


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    global_role: UserRole = UserRole.OWNER
    license_ref: str | None = None
    jurisdiction: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    global_role: UserRole
    license_ref: str | None
    jurisdiction: str | None
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class ProjectCreateRequest(BaseModel):
    project_code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9\-_]+$")
    name: str = Field(min_length=2, max_length=200)
    building_type: str = "COMMERCIAL_BUILDING"
    description: str | None = None
    design_code_ref: str | None = None
    site_crs_epsg: int | None = None
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_synthetic_demo: bool = False


class ProjectResponse(BaseModel):
    id: uuid.UUID
    project_code: str
    name: str
    building_type: str
    description: str | None
    design_code_ref: str | None
    site_crs_epsg: int | None
    default_currency: str | None
    is_synthetic_demo: bool
    created_at: datetime
    active_revision_id: uuid.UUID | None = None
    active_rev_number: int | None = None


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    building_type: str | None = None
    description: str | None = None
    design_code_ref: str | None = None
    site_crs_epsg: int | None = None
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_synthetic_demo: bool | None = None


class BuildingCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    building_type: str = "COMMERCIAL_BUILDING"
    revision_id: uuid.UUID | None = None
    storey_count: int | None = Field(default=None, ge=1, le=200)
    gross_floor_area_m2: float | None = Field(default=None, gt=0)
    height_m: float | None = Field(default=None, gt=0)
    notes: str | None = None


class BuildingResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID | None
    name: str
    building_type: str
    storey_count: int | None
    gross_floor_area_m2: float | None
    height_m: float | None
    notes: str | None
    data_origin: DataOrigin
    created_at: datetime
    updated_at: datetime


class ProjectEntityCountsResponse(BaseModel):
    project_id: uuid.UUID
    revisions: int
    buildings: int
    building_elements: int
    engineering_calculations: int
    quantity_items: int
    cost_items: int
    schedule_activities: int
    project_documents: int
    validation_records: int
    issues: int


class RevisionCreateRequest(BaseModel):
    parent_revision_id: uuid.UUID | None = None
    label: str = Field(min_length=2, max_length=200)
    change_summary: str | None = None


class RevisionResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    rev_number: int
    parent_revision_id: uuid.UUID | None
    label: str
    change_summary: str | None
    status: RevisionStatus
    is_locked: bool
    created_at: datetime


class ElementVersionResponse(BaseModel):
    element_id: uuid.UUID
    revision_id: uuid.UUID
    ifc_class: str
    category: str
    ifc_global_id: str | None = None
    change_type: ElementChangeType
    name: str | None
    storey_name: str | None
    material_name: str | None
    properties_json: dict[str, Any]
    qto_json: dict[str, Any]
    data_origin: DataOrigin
    validation_status: ValidationStatus


class RevisionDiffResponse(BaseModel):
    project_id: uuid.UUID
    rev_a: uuid.UUID
    rev_b: uuid.UUID
    added_count: int
    modified_count: int
    removed_count: int
    unchanged_count: int
    changes: list[dict[str, Any]]


class AuditEventResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    revision_id: uuid.UUID | None
    correlation_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_role: str
    module: ModuleName
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    payload_json: dict[str, Any]
    created_at: datetime
