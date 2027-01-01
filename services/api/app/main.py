"""CivilAI FastAPI application entry point (Stage 1 core)."""

import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.db import probe_database
from app.core.errors import CivilAIError, register_exception_handlers
from app.core.ids import new_uuid7
from app.core.logging import configure_logging
from app.modules.ai_assistant.providers import get_capabilities_response, resolve_provider_status
from app.modules.ai_assistant.router import router as ai_assistant_router
from app.modules.auth.router import router as auth_router
from app.modules.bim.router import router as bim_router
from app.modules.coordination.router import router as coordination_router
from app.modules.gis.router import router as gis_router
from app.modules.projects.router import router as projects_router
from app.modules.qto_cost.router import router as qto_cost_router
from app.modules.reporting.router import router as reporting_router
from app.modules.schedule_4d.router import router as schedule_4d_router
from app.modules.standards.router import router as standards_router
from app.modules.structural.router import router as structural_router
from app.modules.validation.router import router as validation_router

settings = get_settings()
configure_logging(settings.civilai_log_level)
logger = logging.getLogger("civilai.api")

app = FastAPI(
    title="CivilAI API",
    version="0.1.0",
    description=(
        "Unified civil engineering workflow platform. "
        "Safety-critical outputs always require qualified civil/structural engineer review."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Correlation-ID",
        "X-Content-SHA256",
        "X-Report-Type",
        "X-Is-Synthetic-Demo",
        "X-Contains-Unapproved-Safety-Critical",
    ],
)

register_exception_handlers(app)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(bim_router)
app.include_router(coordination_router)
app.include_router(validation_router)
app.include_router(gis_router)
app.include_router(structural_router)
app.include_router(qto_cost_router)
app.include_router(schedule_4d_router)
app.include_router(reporting_router)
app.include_router(ai_assistant_router)
app.include_router(standards_router)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next) -> Response:
    corr_id = request.headers.get("X-Correlation-ID") or str(new_uuid7())
    request.state.correlation_id = corr_id
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Correlation-ID"] = corr_id
    logger.info(
        "http_request",
        extra={
            "correlation_id": corr_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


@app.get("/api/v1/modules/status", tags=["core"])
def module_status() -> dict[str, Any]:
    """Honest module readiness registry distinguishing WORKING, PROTOTYPE, UNAVAILABLE, and PLANNED."""
    db_info = probe_database()
    db_ok = db_info["status"] == "CONNECTED"
    return {
        "modules": [
            {
                "id": "projects",
                "name": "Projects, Buildings & Revisions",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 1",
                "summary": "Real PostgreSQL CRUD, revision lineage, element diff, RBAC, and append-only audit trail.",
                "real_capabilities": ["Auth (Argon2 + JWT)", "Project CRUD", "Building registry", "Revision lineage", "Audit events"],
                "planned_integrations": [],
            },
            {
                "id": "bim",
                "name": "BIM Generation & 3D Viewer",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 2",
                "summary": "IFC4 concept generator, IfcOpenShell parser, revision-preserving element_id sync, and offline web-ifc/R3F 3D viewer verified.",
                "real_capabilities": [
                    "Generate valid IFC4 commercial frame (0 validation issues)",
                    "Upload/parse IFC with SHA-256 checksum",
                    "Revision-preserving GlobalId <-> element_id sync",
                    "Offline web-ifc + React Three Fiber 3D viewer",
                ],
                "planned_integrations": ["Full authoring", "MEP/rebar detailing", "Revit live sync"],
            },
            {
                "id": "gis",
                "name": "GIS & Site Intelligence",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 3",
                "summary": "Site boundary & GeoJSON import (GeoPandas + GDAL/pyogrio), PyProj CRS inspection & transformation, Shapely validation, PostGIS storage, and interactive map workspace.",
                "real_capabilities": [
                    "GeoJSON, GPKG, zipped Shapefile, KML, FlatGeobuf import",
                    "Strict PyProj CRS identification & transformation",
                    "Shapely geometry validation & 2D setback check",
                    "PostGIS 3.4.2 dual WGS84/projected storage",
                    "Actual vs SYNTHETIC_DEMO origin tracking",
                ],
                "planned_integrations": [
                    "Terrain/DEM analysis (requires Rasterio + DEM dataset)",
                    "Flood/drainage hydraulic modelling",
                    "Geotechnical suitability & borehole datasets",
                    "Live cadastral/seismic hazard APIs",
                ],
            },
            {
                "id": "structural",
                "name": "Structural Analysis & Design",
                "readiness": "PROTOTYPE" if db_ok else "UNAVAILABLE",
                "stage": "Stage 6 + IS Upgrade",
                "summary": "2D Euler-Bernoulli DSM solver plus preliminary IS 456:2000 (Am. 1-6), IS 875, and IS 1893 (Part 1):2016 checks with step-by-step clause traces and ENGINEER_REVIEW_REQUIRED gate. Full certified design & OpenSeesPy remain unavailable.",
                "real_capabilities": [
                    "NumPy + SciPy 2D plane frame & beam DSM solver",
                    "IS 456:2000 preliminary beam LSM & short axial column checks",
                    "IS 456 Table 18 / IS 875 limit state load combinations",
                    "IS 1893 (Part 1):2016 equivalent static base shear check",
                    "Strict Pint unit, completeness & matrix stability validation",
                    "Stored calculation runs & HTML/Markdown/JSON reports",
                    "ENGINEER-only approval gate with SHA-256 inputs hash",
                ],
                "planned_integrations": [
                    "Python 3.12 OpenSeesPy 3D FEA worker",
                    "IS 13920 ductile detailing & IS 800 steel design",
                    "IS 6403 / IS 2911 geotechnical & foundation solvers",
                ],
            },
            {
                "id": "photogrammetry",
                "name": "Photogrammetry & 3D Reconstruction",
                "readiness": "UNAVAILABLE",
                "stage": "Post-MVP",
                "summary": "External GPU worker (COLMAP/ODM) not configured; local integrated GPU unsuitable for SfM.",
                "real_capabilities": ["Honest HTTP 501 stub"],
                "planned_integrations": ["External GPU COLMAP/OpenDroneMap pipeline"],
            },
            {
                "id": "qto_cost",
                "name": "Quantity Take-Off & Cost Estimation",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 4",
                "summary": "IfcOpenShell QTO extraction (deduplicated, provenance-tracked), versioned user-supplied rate database, exact Decimal/Pint cost estimation, and indicative BOQ reports (JSON/CSV/XLSX/PDF).",
                "real_capabilities": [
                    "IfcOpenShell geometry & Qto pset extraction",
                    "Duplicate element counting prevention (DB + engine)",
                    "Versioned user-supplied rate database (never invented)",
                    "Pint unit conversions & exact Decimal arithmetic",
                    "Indicative BOQ report export (JSON, CSV, XLSX, PDF)",
                ],
                "planned_integrations": ["Licensed market cost rate feeds", "Rebar detailing takeoff"],
            },
            {
                "id": "schedule_4d",
                "name": "Construction Scheduling & 4D BIM",
                "readiness": "PROTOTYPE" if db_ok else "UNAVAILABLE",
                "stage": "Stage 5",
                "summary": "NetworkX CPM engine, OR-Tools CP-SAT resource leveling, Pandas schedule validation & exports, interactive SVG Gantt chart, 4D IFC element mapping, and explicitly labeled demonstration commercial-building sequence (UNAPPROVED_DRAFT). Direct Primavera P6 integration is NOT supported or tested.",
                "real_capabilities": [
                    "Activities, descriptions, milestones, durations, manual & CPM dates",
                    "NetworkX FS dependency graph, cycle path detection & forward/backward CPM",
                    "OR-Tools CP-SAT cumulative resource-constrained leveling",
                    "Pandas schedule validation (missing durations, cycles, invalid dates, unlinked tasks)",
                    "Interactive Gantt chart with critical path, float, FS arrows & 4D date scrubber",
                    "IFC element-to-activity 4D mapping (real revision elements only)",
                    "Exportable schedules (XLSX, CSV, JSON, P6-mapping CSV, untested P6 XML draft)",
                ],
                "planned_integrations": [
                    "Verified Oracle Primavera P6 XER/XML import & export (requires P6 test environment)",
                    "SS/FF/SF dependency types, lead times & holiday calendars",
                ],
            },
            {
                "id": "ai_assistant",
                "name": "AI Engineering Assistant",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 7",
                "summary": (
                    "Controlled chat interface with project-aware context, structured requirement "
                    "interpretation, real deterministic tool calling, and configurable Gemini API. "
                    + (
                        "Gemini API connected."
                        if resolve_provider_status(settings).live_ai_connected
                        else "Running in clearly labelled LOCAL DEMONSTRATION MODE (no live AI credentials configured)."
                    )
                ),
                "real_capabilities": [
                    "Project-aware chat interface (/assistant/chat)",
                    "Structured requirement & missing-input interpretation",
                    "Real tool calling: project info, BIM IFC4, QTO, 2D beam, tributary loads, calc status",
                    "Provenance cards (units, engine, assumptions, review/approval status)",
                    "Strict refusal guardrails (cannot invent inputs or approve runs)",
                    "Configurable Gemini API + honest LOCAL DEMONSTRATION MODE",
                ],
                "planned_integrations": ["Code-clause RAG", "Multi-provider adapters (OpenAI/Anthropic)"],
            },
            {
                "id": "coordination",
                "name": "Cross-Module Coordination",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 7",
                "summary": "Revision lineage, persistent element IDs, element change history, cross-module traceability links, change impact propagation (never silently recalculating or approving), notifications, and issues/RFIs.",
                "real_capabilities": [
                    "Persistent UUIDv7 project_id & element_id across revisions",
                    "Element-level change history (geometry vs property diffs)",
                    "Automatic downstream impact detection (QTO, Cost, Structural, Schedule 4D)",
                    "Marks affected outputs STALE_SUPERSEDED / REVIEW_REQUIRED / ORPHANED_4D_LINK",
                    "Element traceability dossier across all linked modules",
                    "Change impact notifications & Issues/RFIs",
                ],
                "planned_integrations": ["Mesh clash detection & BCF export"],
            },
            {
                "id": "validation",
                "name": "Engineering Validation & Approval",
                "readiness": "PROTOTYPE",
                "stage": "Stage 6",
                "summary": "Append-only `approval_records` & `audit_events` DB triggers and RBAC gate active; review queue UI pending.",
                "real_capabilities": ["DB immutability triggers live", "ENGINEER-only RBAC rule tested"],
                "planned_integrations": ["External PE e-signature / eIDAS"],
            },
            {
                "id": "reporting",
                "name": "Reporting & Document Export",
                "readiness": "WORKING" if db_ok else "UNAVAILABLE",
                "stage": "Stage 7",
                "summary": (
                    "Generates and persists immutable downloadable reports across all 10 CivilAI "
                    "domains (PDF via ReportLab, XLSX via OpenPyXL, CSV, JSON, HTML) with SHA-256 "
                    "checksums, mandatory project/revision/source/unit/gap metadata, synthetic demo "
                    "watermarks, and strict ApprovalRecord verification."
                ),
                "real_capabilities": [
                    "10 report types (overview, BIM, inventory, QTO, cost, structural, GIS, schedule, revisions, approvals)",
                    "Multi-format export: PDF (ReportLab), XLSX (OpenPyXL), CSV, JSON, HTML",
                    "Immutable artifact storage with SHA-256 verification headers",
                    "Per-page DEMONSTRATION DATA watermarks & unapproved safety-critical banners",
                    "Strict authorized ENGINEER ApprovalRecord check (never trusts bare status)",
                ],
                "planned_integrations": ["Signed PDF/A archival bundles"],
            },
        ]
    }


@app.get("/api/v1/health", tags=["core"])
def health() -> dict[str, Any]:
    """Return honest live status of core services and optional integrations."""
    db_info = probe_database()
    storage_path = Path(settings.civilai_storage_root)
    return {
        "status": "ok",
        "service": "civilai-api",
        "version": "0.1.0",
        "environment": settings.civilai_env,
        "python_version": sys.version.split()[0],
        "dependencies": {
            "database": db_info,
            "storage": {
                "root": str(storage_path),
                "exists": storage_path.exists(),
                "writable": os.access(storage_path, os.W_OK) if storage_path.exists() else False,
            },
            "opensees_worker": {
                "status": "CONFIGURED" if settings.civilai_opensees_worker_url else "NOT_CONFIGURED",
                "note": "Post-MVP isolated Python 3.12 worker required on Windows.",
            },
            "photogrammetry_worker": {
                "status": (
                    "CONFIGURED" if settings.civilai_photogrammetry_worker_url else "NOT_CONFIGURED"
                ),
                "note": "Post-MVP external GPU worker (COLMAP/ODM).",
            },
            "llm_provider": {
                "status": "CONFIGURED" if settings.civilai_llm_enabled and settings.civilai_llm_provider else "NOT_CONFIGURED",
                "note": "Read-only grounded assistant; disabled by default.",
            },
        },
    }


@app.get("/api/v1/assistant/capabilities", tags=["ai_assistant"])
def assistant_capabilities() -> dict[str, Any]:
    """Report honest AI assistant provider mode and safety capabilities."""
    return get_capabilities_response(settings).model_dump()


@app.post("/api/v1/projects/{project_id}/revisions/{revision_id}/structural/opensees/analyze", tags=["structural"])
def opensees_not_configured(project_id: str, revision_id: str) -> None:
    """Honest stub: never invent FEA results before the Python 3.12 worker exists."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message="OpenSeesPy 3D FEA worker is not configured in Stage 1.",
        details={
            "project_id": project_id,
            "revision_id": revision_id,
            "required_runtime": "Python 3.12 isolated worker (openseespywin requires python312.dll on Windows)",
        },
        recoverable=False,
    )


@app.post("/api/v1/projects/{project_id}/revisions/{revision_id}/photogrammetry/datasets/{dataset_id}/reconstruct", tags=["photogrammetry"])
def photogrammetry_not_configured(project_id: str, revision_id: str, dataset_id: str) -> None:
    """Honest stub: never fake 3D reconstruction results."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message="Photogrammetry reconstruction worker (COLMAP/ODM) is not configured.",
        details={"project_id": project_id, "revision_id": revision_id, "dataset_id": dataset_id},
        recoverable=False,
    )
