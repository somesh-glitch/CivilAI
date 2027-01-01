"""Pydantic schemas for the central Indian Standards (IS/BIS) registry."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class StandardStatus(StrEnum):
    """BIS publication lifecycle status."""

    ACTIVE = "ACTIVE"
    CONCURRENT_TRANSITION = "CONCURRENT_TRANSITION"
    WITHDRAWN = "WITHDRAWN"
    SUPERSEDED = "SUPERSEDED"
    DRAFT = "DRAFT"


class StandardVerificationStatus(StrEnum):
    """Honest verification depth inside CivilAI."""

    VERIFIED_EDITION_AND_CLAUSE = "VERIFIED_EDITION_AND_CLAUSE"
    EDITION_VERIFIED_CLAUSE_PENDING = "EDITION_VERIFIED_CLAUSE_PENDING"
    UNVERIFIED_REQUIRES_OFFICIAL_BIS_CHECK = "UNVERIFIED_REQUIRES_OFFICIAL_BIS_CHECK"


class StandardCategory(StrEnum):
    STRUCTURAL = "STRUCTURAL"
    LOADS = "LOADS"
    SEISMIC = "SEISMIC"
    STEEL = "STEEL"
    MATERIALS = "MATERIALS"
    GEOTECHNICAL = "GEOTECHNICAL"
    MEASUREMENT_QTO = "MEASUREMENT_QTO"
    BUILDING_CODE = "BUILDING_CODE"


class ClauseEntry(BaseModel):
    """Structured reference to a single BIS clause/table/annex (no copyrighted reproduction)."""

    clause_ref: str
    title: str
    formula_summary: str | None = None
    inputs_required: list[str] = Field(default_factory=list)
    applicability: str
    limits_note: str | None = None
    implemented_in_engine: bool = False


class StandardEntry(BaseModel):
    """Metadata record for an Indian Standard in CivilAI's central registry."""

    id: str
    code_number: str
    title: str
    edition_year: int | None = None
    revision_label: str
    amendments: list[str] = Field(default_factory=list)
    status: StandardStatus
    verification_status: StandardVerificationStatus
    category: StandardCategory
    applicable_modules: list[str] = Field(default_factory=list)
    clauses: list[ClauseEntry] = Field(default_factory=list)
    formula_references: list[str] = Field(default_factory=list)
    input_requirements: list[str] = Field(default_factory=list)
    applicability_conditions: str
    superseded_or_transition_note: str | None = None
    engine_implementation_status: str
    source_note: str
    verified_date: str


class StandardsListResponse(BaseModel):
    total: int
    registry_version: str
    verified_date: str
    copyright_notice: str
    standards: list[StandardEntry]


class StandardsLookupResponse(BaseModel):
    query: str
    module: str | None = None
    match_count: int
    matches: list[StandardEntry]
    disclaimer: str


class ReferenceTablesResponse(BaseModel):
    """Structured BIS lookup tables exposed transparently for UI/API inspection."""

    is456_tau_c_max_mpa: dict[str, float]
    is456_tau_c_table_19: dict[str, Any]
    is456_load_combinations_table_18: list[dict[str, Any]]
    is875_part1_unit_weights_kn_m3: dict[str, dict[str, Any]]
    is875_part2_commercial_imposed_loads_kn_m2: list[dict[str, Any]]
    is1893_zone_factors_table_3: dict[str, float]
    is1893_importance_factors_table_8: dict[str, float]
    is1893_response_reduction_table_9: dict[str, float]
    disclaimer: str
