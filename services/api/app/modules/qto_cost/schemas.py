"""Pydantic schemas for IfcOpenShell QTO extraction, versioned rate catalogs, and indicative BOQ estimates."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.shared.enums import QtoSource, ValidationStatus

PricingStatus = Literal["PRICED", "UNPRICED", "UNIT_MISMATCH"]

ESTIMATE_DISCLAIMER = (
    "INDICATIVE INTERNAL ESTIMATE — NOT A CONTRACTOR QUOTATION OR CERTIFIED BOQ. "
    "All unit rates are strictly user-supplied; CivilAI never invents local market rates. "
    "Unpriced and unit-mismatched items are excluded from the priced subtotal and must be "
    "reviewed before commercial use."
)


class QtoMissingFlag(BaseModel):
    """Explicit record of a skipped, missing, invalid, or unverified element quantity."""

    element_id: str
    ifc_global_id: str | None = None
    category: str
    metric_name: str
    reason: str
    source_property_ref: str | None = None


class QtoLineItemResponse(BaseModel):
    """Persisted quantity takeoff line with full element, revision, and calculation provenance."""

    id: uuid.UUID
    snapshot_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    rev_number: int | None = None
    element_id: uuid.UUID
    ifc_global_id: str | None = None
    ifc_class: str | None = None
    element_name: str | None = None
    category: str
    storey_name: str | None = None
    metric_name: str
    quantity: Decimal
    unit: str
    source: QtoSource
    calculation_method: str
    source_property_ref: str | None = None


class QtoOrganizedSummary(BaseModel):
    """Structured rollup of extracted quantities by category, storey, metric, and source."""

    element_count: int = 0
    element_counts_by_category: dict[str, int] = Field(default_factory=dict)
    totals_by_metric: dict[str, dict[str, str]] = Field(default_factory=dict)
    floor_area_by_storey: dict[str, dict[str, str]] = Field(default_factory=dict)
    concrete_volume_summary: dict[str, Any] = Field(default_factory=dict)
    structural_member_quantities: dict[str, dict[str, dict[str, str]]] = Field(default_factory=dict)
    sources_breakdown: dict[str, int] = Field(default_factory=dict)
    duplicate_elements_prevented: int = 0
    extraction_engine: str = "unknown"


class QtoSnapshotSummaryResponse(BaseModel):
    """Summary metadata for a persisted QTO snapshot."""

    snapshot_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    rev_number: int | None = None
    bim_model_id: uuid.UUID | None = None
    calc_run_id: uuid.UUID | None = None
    validation_status: ValidationStatus
    line_count: int
    element_count: int
    created_at: datetime


class QtoExtractResponse(BaseModel):
    """Result envelope for deterministic IfcOpenShell QTO extraction on a project revision."""

    snapshot_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    rev_number: int | None = None
    bim_model_id: uuid.UUID | None = None
    calc_run_id: uuid.UUID | None = None
    validation_status: ValidationStatus
    extraction_engine: str
    line_count: int
    skipped_count: int
    duplicate_elements_prevented: int = 0
    summary: QtoOrganizedSummary
    lines: list[QtoLineItemResponse] = Field(default_factory=list)
    flagged_missing: list[QtoMissingFlag] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime


class CostCatalogItemCreate(BaseModel):
    """User-supplied unit rate line item inside a versioned cost catalog."""

    cost_code: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=500)
    category: str = Field(min_length=1, max_length=120)
    metric_name: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=32)
    unit_rate: Decimal = Field(ge=0)
    rate_source: str | None = Field(default=None, max_length=500)
    effective_date: date | None = None
    notes: str | None = None

    @field_validator("cost_code", "description", "category", "metric_name", "unit")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned

    @field_validator("rate_source")
    @classmethod
    def _strip_optional_source(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CostCatalogCreateRequest(BaseModel):
    """Create a user-supplied versioned unit-rate cost catalog (never fabricated market rates)."""

    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    source_reference: str = Field(min_length=1, max_length=500)
    effective_date: date
    notes: str | None = None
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


class CostCatalogVersionCreateRequest(BaseModel):
    """Create a new immutable version of an existing cost catalog."""

    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    source_reference: str = Field(min_length=1, max_length=500)
    effective_date: date
    notes: str | None = None
    items: list[CostCatalogItemCreate]

    @field_validator("currency")
    @classmethod
    def _upper_currency_opt(cls, value: str | None) -> str | None:
        return value.upper() if value is not None else None

    @field_validator("source_reference")
    @classmethod
    def _strip_source(cls, value: str) -> str:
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
    currency: str | None = None
    rate_source: str | None = None
    effective_date: date | None = None
    notes: str | None = None


class CostCatalogResponse(BaseModel):
    """Persisted versioned user-supplied unit-rate cost catalog."""

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    version_number: int = 1
    parent_catalog_id: uuid.UUID | None = None
    currency: str
    source_reference: str
    effective_date: date
    notes: str | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime | None = None
    items: list[CostCatalogItemResponse] = Field(default_factory=list)


class CostEstimateRequest(BaseModel):
    """Request payload to price a QTO snapshot against a versioned user-supplied cost catalog."""

    catalog_id: uuid.UUID
    qto_snapshot_id: uuid.UUID | None = None


class CostEstimateLineItem(BaseModel):
    """Single priced, unpriced, or unit-mismatched indicative BOQ estimate line."""

    id: uuid.UUID | None = None
    qto_line_id: uuid.UUID | None = None
    element_id: uuid.UUID | None = None
    ifc_global_id: str | None = None
    ifc_class: str | None = None
    element_name: str | None = None
    storey_name: str | None = None
    qto_source: str | None = None
    calculation_method: str | None = None
    cost_item_id: uuid.UUID | None = None
    cost_code: str | None = None
    description: str | None = None
    category: str | None = None
    metric_name: str | None = None
    quantity: Decimal
    qto_unit: str
    catalog_unit: str | None = None
    converted_quantity: Decimal | None = None
    unit_rate: Decimal | None = None
    rate_source: str | None = None
    effective_date: date | None = None
    line_total: Decimal | None = None
    pricing_status: PricingStatus
    note: str | None = None


class CostEstimateResponse(BaseModel):
    """Indicative internal BOQ estimate summary (NOT a contractor quotation or certified BOQ)."""

    estimate_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    rev_number: int | None = None
    qto_snapshot_id: uuid.UUID
    catalog_id: uuid.UUID
    catalog_name: str | None = None
    catalog_version_number: int | None = None
    catalog_source_reference: str | None = None
    catalog_effective_date: date | None = None
    calc_run_id: uuid.UUID | None = None
    currency: str
    total_priced_amount: Decimal
    priced_line_count: int
    unpriced_line_count: int
    unit_mismatch_count: int
    validation_status: ValidationStatus
    report_classification: Literal["INDICATIVE_INTERNAL_ESTIMATE"] = "INDICATIVE_INTERNAL_ESTIMATE"
    disclaimer: str = ESTIMATE_DISCLAIMER
    is_synthetic_demo: bool = False
    lines: list[CostEstimateLineItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class CostEstimateSummaryItem(BaseModel):
    """Compact summary row when listing cost estimates for a revision."""

    estimate_id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    qto_snapshot_id: uuid.UUID
    catalog_id: uuid.UUID
    catalog_name: str | None = None
    catalog_version_number: int | None = None
    currency: str
    total_priced_amount: Decimal
    priced_line_count: int
    unpriced_line_count: int
    unit_mismatch_count: int
    validation_status: ValidationStatus
    report_classification: Literal["INDICATIVE_INTERNAL_ESTIMATE"] = "INDICATIVE_INTERNAL_ESTIMATE"
    created_at: datetime | None = None
