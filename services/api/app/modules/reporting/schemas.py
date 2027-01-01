"""Pydantic v2 schemas and catalog definitions for CivilAI Reporting & Document Export."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class ReportType(StrEnum):
    PROJECT_OVERVIEW = "PROJECT_OVERVIEW"
    BIM_MODEL_SUMMARY = "BIM_MODEL_SUMMARY"
    IFC_ELEMENT_INVENTORY = "IFC_ELEMENT_INVENTORY"
    QUANTITY_TAKEOFF = "QUANTITY_TAKEOFF"
    COST_ESTIMATE = "COST_ESTIMATE"
    STRUCTURAL_CALCULATION_RECORD = "STRUCTURAL_CALCULATION_RECORD"
    GIS_SITE_SUMMARY = "GIS_SITE_SUMMARY"
    CONSTRUCTION_SCHEDULE = "CONSTRUCTION_SCHEDULE"
    REVISION_HISTORY = "REVISION_HISTORY"
    VALIDATION_APPROVAL_STATUS = "VALIDATION_APPROVAL_STATUS"


class ReportFormat(StrEnum):
    PDF = "pdf"
    XLSX = "xlsx"
    CSV = "csv"
    JSON = "json"
    HTML = "html"


REPORT_DISCLAIMER = (
    "CivilAI is decision-support and engineering workflow software — NOT a licensed professional "
    "engineer. No output in this report may be used for construction, permitting, fabrication, "
    "procurement sign-off, or life-safety decisions without independent verification and approval "
    "by a qualified, licensed civil/structural engineer in the applicable jurisdiction."
)

DEMO_WATERMARK_TEXT = "SYNTHETIC / DEMONSTRATION DATA — NOT REAL PROJECT DATA"

UNAPPROVED_BANNER_TEXT = (
    "UNAPPROVED SAFETY-CRITICAL OUTPUTS INCLUDED — ENGINEER REVIEW & AUTHORIZED APPROVAL REQUIRED"
)


class ReportCatalogItem(BaseModel):
    report_type: ReportType
    number: int
    title: str
    description: str
    primary_module: str
    landscape_pdf: bool = False
    supported_formats: list[ReportFormat] = Field(
        default_factory=lambda: [
            ReportFormat.PDF,
            ReportFormat.XLSX,
            ReportFormat.CSV,
            ReportFormat.JSON,
            ReportFormat.HTML,
        ]
    )


REPORT_CATALOG: list[ReportCatalogItem] = [
    ReportCatalogItem(
        report_type=ReportType.PROJECT_OVERVIEW,
        number=1,
        title="Project Overview Report",
        description=(
            "Executive snapshot of project metadata, buildings, active revision, module data counts, "
            "open issues, data sources, units, validation status, and missing information."
        ),
        primary_module="projects",
        landscape_pdf=False,
    ),
    ReportCatalogItem(
        report_type=ReportType.BIM_MODEL_SUMMARY,
        number=2,
        title="BIM Model Summary Report",
        description=(
            "Summary of the persisted IFC model schema, units, parser engine, spatial hierarchy, "
            "element category/storey distribution, parse warnings, and data provenance."
        ),
        primary_module="bim",
        landscape_pdf=False,
    ),
    ReportCatalogItem(
        report_type=ReportType.IFC_ELEMENT_INVENTORY,
        number=3,
        title="IFC Element Inventory Report",
        description=(
            "Structured register of BIM elements for the selected revision including persistent "
            "element_id, IFC GlobalId, class, category, storey, material, change type, origin, "
            "and validation status."
        ),
        primary_module="bim",
        landscape_pdf=True,
    ),
    ReportCatalogItem(
        report_type=ReportType.QUANTITY_TAKEOFF,
        number=4,
        title="Quantity Take-Off (QTO) Report",
        description=(
            "Deduplicated quantity take-off summary and element-level register with explicit units, "
            "provenance tags (IFC_QTO_PSET vs GEOMETRY_DERIVED), and extraction methods."
        ),
        primary_module="qto_cost",
        landscape_pdf=True,
    ),
    ReportCatalogItem(
        report_type=ReportType.COST_ESTIMATE,
        number=5,
        title="Cost Estimate & Indicative BOQ Report",
        description=(
            "Indicative internal cost estimate tied to versioned user-supplied rate catalogs, "
            "explicitly flagging UNPRICED and UNIT_MISMATCH lines without defaulting to zero."
        ),
        primary_module="qto_cost",
        landscape_pdf=True,
    ),
    ReportCatalogItem(
        report_type=ReportType.STRUCTURAL_CALCULATION_RECORD,
        number=6,
        title="Structural Calculation Record",
        description=(
            "Traceable record of structural calculation runs including method, engine versions, "
            "inputs/outputs with units, assumptions, limitations, SHA-256 inputs hash, and "
            "authorized approval verification."
        ),
        primary_module="structural",
        landscape_pdf=False,
    ),
    ReportCatalogItem(
        report_type=ReportType.GIS_SITE_SUMMARY,
        number=7,
        title="GIS Site Summary Report",
        description=(
            "Summary of imported parcels, footprints, source/projected CRS EPSG codes, metric "
            "areas/perimeters, setback compliance checks, and linked calculation provenance."
        ),
        primary_module="gis",
        landscape_pdf=False,
    ),
    ReportCatalogItem(
        report_type=ReportType.CONSTRUCTION_SCHEDULE,
        number=8,
        title="Construction Schedule Report",
        description=(
            "Schedule metadata, WBS activities, CPM dates/float/critical path, FS dependencies, "
            "4D IFC element links, solver engine, approval status, and demo data labelling."
        ),
        primary_module="schedule_4d",
        landscape_pdf=True,
    ),
    ReportCatalogItem(
        report_type=ReportType.REVISION_HISTORY,
        number=9,
        title="Revision History & Change Impact Report",
        description=(
            "Complete project revision lineage, element-level change events, cross-module change "
            "impact records, and audit trail excerpt showing historical preservation."
        ),
        primary_module="coordination",
        landscape_pdf=True,
    ),
    ReportCatalogItem(
        report_type=ReportType.VALIDATION_APPROVAL_STATUS,
        number=10,
        title="Engineering Validation & Approval Status Report",
        description=(
            "Audit-ready register of all calculation runs verifying authorized ENGINEER approval "
            "records, matching SHA-256 inputs_hash values, stale/rejected runs, and review gaps."
        ),
        primary_module="validation",
        landscape_pdf=True,
    ),
]

REPORT_CATALOG_BY_TYPE: dict[ReportType, ReportCatalogItem] = {
    item.report_type: item for item in REPORT_CATALOG
}


class GenerateReportRequest(BaseModel):
    """Parameters to generate and store an immutable report snapshot."""

    report_type: ReportType
    format: ReportFormat = ReportFormat.PDF
    calc_run_id: uuid.UUID | None = None
    cost_estimate_id: uuid.UUID | None = None
    qto_snapshot_id: uuid.UUID | None = None
    schedule_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=1000)


class ReportResponse(BaseModel):
    """Serialized immutable report snapshot metadata returned by the API."""

    id: uuid.UUID
    project_id: uuid.UUID
    revision_id: uuid.UUID
    rev_number: int | None = None
    artifact_id: uuid.UUID
    report_type: ReportType
    title: str
    format: ReportFormat
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    contains_unapproved_safety_critical: bool
    is_synthetic_demo: bool
    included_calc_run_ids: list[str] = Field(default_factory=list)
    generated_by: uuid.UUID | None = None
    generated_at: datetime
    download_url: str
