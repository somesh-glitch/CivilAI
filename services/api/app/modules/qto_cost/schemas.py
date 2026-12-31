"""Pydantic schemas for QTO extraction, unit-rate cost catalogs, and BOQ estimates."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.shared.enums import QtoSource, ValidationStatus

PricingStatus = Literal["PRICED", "UNPRICED", "UNIT_MISMATCH"]


class QtoMissingFlag(BaseModel):
    """Explicit record of a skipped/missing/invalid element quantity."""

    element_id: str
    category: str
    metric_name: str
    reason: str
    source_property_ref: str | None = None


class QtoLineItemResponse(BaseModel):
    """Persisted quantity takeoff line."""

    id: uuid.UUID
    snapshot_id: uuid.UUID
    element_id: uuid.UUID
    category: str
    storey_name: str | None = None
    metric_name: str
    quantity: Decimal
    unit: str
    source: QtoSource
    source_property_ref: str | None = None


class QtoExtractResponse(BaseModel):
    """Result envelope for deterministic QTO extraction on a project revision."""

    snapshot_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    bim_model_id: uuid.UUID | None = None
    calc_run_id: uuid.UUID | None = None
    validation_status: ValidationStatus
    line_count: int
    skipped_count: int
    lines: list[QtoLineItemResponse] = Field(default_factory=list)
    flagged_missing: list[QtoMissingFlag] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime


class CostCatalogItemCreate(BaseModel):
    """User-supplied unit rate line item inside a cost catalog."""

    cost_code: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=500)
    category: str = Field(min_length=1, max_length=120)
    metric_name: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=32)
    unit_rate: Decimal = Field(ge=0)
    notes: str | None = None

    @field_validator("cost_code", "description", "category", "metric_name", "unit")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned


class CostCatalogCreateRequest(BaseModel):
    """Create a user-supplied unit-rate cost catalog (never fabricated market rates)."""

    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    source_reference: str = Field(min_length=1, max_length=500)
    effective_date: date
    items: list[CostCatalogItemCreate]

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("name", "source_reference")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned


class CostCatalogItemResponse(BaseModel):
    """Persisted unit-rate cost catalog item."""

    id: uuid.UUID
    catalog_id: uuid.UUID
    cost_code: str
    description: str
    category: str | None = None
    metric_name: str | None = None
    unit: str
    unit_rate: Decimal
    notes: str | None = None


class CostCatalogResponse(BaseModel):
    """Persisted user-supplied unit-rate cost catalog."""

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    currency: str
    source_reference: str
    effective_date: date
    created_by: uuid.UUID | None = None
    items: list[CostCatalogItemResponse] = Field(default_factory=list)


class CostEstimateRequest(BaseModel):
    """Request payload to price a QTO snapshot against a user-supplied cost catalog."""

    catalog_id: uuid.UUID
    qto_snapshot_id: uuid.UUID | None = None


class CostEstimateLineItem(BaseModel):
    """Single priced, unpriced, or unit-mismatched BOQ estimate line."""

    id: uuid.UUID | None = None
    qto_line_id: uuid.UUID | None = None
    cost_item_id: uuid.UUID | None = None
    cost_code: str | None = None
    category: str | None = None
    metric_name: str | None = None
    quantity: Decimal
    qto_unit: str
    catalog_unit: str | None = None
    converted_quantity: Decimal | None = None
    unit_rate: Decimal | None = None
    line_total: Decimal | None = None
    pricing_status: PricingStatus
    note: str | None = None


class CostEstimateResponse(BaseModel):
    """BOQ cost estimate summary with explicit unpriced/unit-mismatch accounting."""

    estimate_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    qto_snapshot_id: uuid.UUID
    catalog_id: uuid.UUID
    calc_run_id: uuid.UUID | None = None
    currency: str
    total_priced_amount: Decimal
    priced_line_count: int
    unpriced_line_count: int
    unit_mismatch_count: int
    validation_status: ValidationStatus
    lines: list[CostEstimateLineItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
