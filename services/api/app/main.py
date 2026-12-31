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
from app.modules.ai_assistant.router import router as ai_assistant_router
from app.modules.auth.router import router as auth_router
from app.modules.bim.router import router as bim_router
from app.modules.gis.router import router as gis_router
from app.modules.projects.router import router as projects_router
from app.modules.qto_cost.router import router as qto_cost_router
from app.modules.schedule_4d.router import router as schedule_4d_router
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
)

register_exception_handlers(app)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(bim_router)
app.include_router(validation_router)
app.include_router(gis_router)
app.include_router(structural_router)
app.include_router(qto_cost_router)
app.include_router(schedule_4d_router)
app.include_router(ai_assistant_router)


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
                "readiness": "PROTOTYPE",
                "stage": "Stage 3",
                "summary": "PostGIS 3.4.2, GeoPandas, Shapely, and PyProj verified; parcel upload & setback routes next.",
                "real_capabilities": ["PostGIS 3.4.2 live", "PyProj CRS transform verified", "Shapely geometry verified"],
                "planned_integrations": ["Live cadastral/hazard/soil APIs"],
            },
            {
                "id": "structural",
                "name": "Structural Analysis & Design",
                "readiness": "UNAVAILABLE",
                "stage": "Stage 6 / 8",
                "summary": "No structural outputs produced yet. OpenSeesPy requires isolated Python 3.12 worker on Windows.",
                "real_capabilities": ["Pint unit enforcement", "NumPy/SciPy installed", "Honest HTTP 501 stub"],
                "planned_integrations": ["Python 3.12 OpenSeesPy FEA worker", "Code checks (IS/ACI/Eurocode)"],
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
                "readiness": "PLANNED",
                "stage": "Stage 4",
                "summary": "Database schema migrated (`qto_lines`, `cost_catalog_items`, `cost_estimates`). Engine pending Stage 4.",
                "real_capabilities": ["Schema live", "Pandas/OpenPyXL verified"],
                "planned_integrations": ["Licensed market cost rate feeds"],
            },
            {
                "id": "schedule_4d",
                "name": "Construction Scheduling & 4D BIM",
                "readiness": "PLANNED",
                "stage": "Stage 5",
                "summary": "Database schema migrated (`schedule_tasks`, `schedule_dependencies`). CPM/OR-Tools engine pending Stage 5.",
                "real_capabilities": ["Schema live", "NetworkX + OR-Tools CP-SAT verified"],
                "planned_integrations": ["P6/MS Project import/export"],
            },
            {
                "id": "ai_assistant",
                "name": "AI Engineering Assistant",
                "readiness": "PROTOTYPE",
                "stage": "Stage 7",
                "summary": "Read-only capability contract active. External LLM disabled; cannot invent inputs or approve runs.",
                "real_capabilities": ["Capabilities endpoint", "Strict refusal policy"],
                "planned_integrations": ["LLM provider + code-clause RAG"],
            },
            {
                "id": "coordination",
                "name": "Cross-Module Coordination",
                "readiness": "PLANNED",
                "stage": "Stage 7",
                "summary": "Database schema migrated (`issues`, `issue_elements`). Staleness propagation engine pending Stage 7.",
                "real_capabilities": ["Schema live"],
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
                "readiness": "PLANNED",
                "stage": "Stage 7",
                "summary": "Database schema migrated (`reports`, `artifacts`). ReportLab PDF/XLSX exporter pending Stage 7.",
                "real_capabilities": ["Schema live", "ReportLab + OpenPyXL verified"],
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
    """Report honest AI assistant mode."""
    return {
        "mode": "DETERMINISTIC_READ_ONLY",
        "external_llm_configured": bool(settings.civilai_llm_enabled and settings.civilai_llm_provider),
        "can_approve_engineering": False,
        "can_invent_inputs": False,
    }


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
