# CivilAI — System Architecture

**Document Version:** 0.1.0-draft  
**Architecture Style:** Modular Monolith API + React/R3F SPA + Optional Isolated Engineering Workers

> [!NOTE]
> A **modular monolith** is intentionally chosen for the MVP over microservices to minimize operational overhead on local hardware, enforce strict database transactions across revisions/approvals, and allow clean extraction of heavy/incompatible engines (`OpenSeesPy`, photogrammetry) into isolated workers later.

---

## 1. High-Level Context Diagram

```mermaid
flowchart TB
    User["Users: Owner / Engineer / Coordinator / Estimator"]
    Web["Frontend SPA: React + TS + Vite + Tailwind + R3F + web-ifc"]
    API["Backend Modular Monolith: FastAPI + Pydantic v2 + SQLAlchemy 2"]
    DB[("PostgreSQL + PostGIS")]
    Store[("Artifact Storage: Local FS (Dev) / S3-Compatible (Prod)")]
    Py312["Future Worker: Python 3.12 + OpenSeesPy (Structural FEA)"]
    PhotoW["Future Worker: GPU Container (COLMAP / ODM Photogrammetry)"]
    LLMW["Future Adapter: External LLM + RAG (Strictly Read-Only/Cited)"]

    User --> Web
    Web -- "REST JSON + OpenAPI Types" --> API
    Web -. "Direct IFC binary fetch (signed/authed URL)" .-> API
    API --> DB
    API --> Store
    API -. "Job queue (planned)" .-> Py312
    API -. "Job queue (planned)" .-> PhotoW
    API -. "Read-only tool interface (planned)" .-> LLMW
```

---

## 2. Proposed Repository Structure

*(Proposed layout — directories will be created only during implementation stages, not in this first architecture task.)*

```text
CivilAI/
├── docs/                          # Architecture, PRD, contracts, policies, guides
├── apps/
│   └── web/                       # React + TypeScript + Vite + Tailwind + R3F + web-ifc
│       ├── src/
│       │   ├── app/               # Routing, layout shell, auth/role context, providers
│       │   ├── components/        # Shared UI primitives (StatusBadge, EnvelopeCard, DataTable)
│       │   ├── features/
│       │   │   ├── projects/      # Project list, revision selector & diff view
│       │   │   ├── bim-viewer/    # R3F + web-ifc canvas, selection, 4D coloring, layers
│       │   │   ├── gis/           # Parcel map, CRS display, setback check UI
│       │   │   ├── structural/    # Unit-checked input forms, deterministic checks, status banners
│       │   │   ├── photogrammetry/# Manifest upload, mesh preview, honest scaffold notice
│       │   │   ├── qto-cost/      # BOQ table, unit-rate catalog, revision delta
│       │   │   ├── schedule-4d/   # WBS/Gantt, CPM view, element linking, 4D scrubber
│       │   │   ├── ai-assistant/  # Grounded query panel & refusal notices
│       │   │   ├── coordination/  # Issues/RFIs, staleness banner, dependency graph
│       │   │   ├── validation/    # Engineer review queue, approve/reject modals, audit log
│       │   │   └── reporting/     # Export builder, preview, watermarked downloads
│       │   └── lib/               # API client, generated OpenAPI types, formatting helpers
│       └── tests/                 # Vitest unit/component tests
├── services/
│   ├── api/                       # Primary FastAPI service
│   │   ├── alembic/               # Database migrations
│   │   ├── app/
│   │   │   ├── core/              # Config, security/RBAC, logging, errors, IDs, storage, DB
│   │   │   ├── shared/            # CalcEnvelope, units (Pint), hashing, audit helper, event bus
│   │   │   └── modules/
│   │   │       ├── projects/      # Projects, revisions, element registry, external refs
│   │   │       ├── bim/           # IfcOpenShell parser, validator, conceptual IFC generator
│   │   │       ├── gis/           # GeoPandas/Shapely/PyProj + PostGIS queries
│   │   │       ├── structural/    # Tributary loads, 2D determinate mechanics, OpenSees adapter stub
│   │   │       ├── photogrammetry/# Manifest, EXIF metadata, external job stub
│   │   │       ├── qto_cost/      # QTO extraction (Pandas/Pint), rate catalog, BOQ diff
│   │   │       ├── schedule_4d/   # WBS, NetworkX CPM, OR-Tools CP-SAT, 4D mapping
│   │   │       ├── ai_assistant/  # Grounded retrieval & refusal guardrails
│   │   │       ├── coordination/  # Staleness propagation, issues/RFIs, AABB checks
│   │   │       ├── validation/    # Approval state machine, engineer gate, audit log
│   │   │       └── reporting/     # JSON/CSV/XLSX/HTML/PDF deterministic exporters
│   │   └── tests/                 # pytest unit, benchmark, contract & integration tests
│   └── workers/                   # Post-MVP isolated runtimes
│       ├── opensees_worker/       # Dedicated Python 3.12 env for openseespy
│       └── photogrammetry_worker/ # Containerized COLMAP/ODM worker (optional GPU)
├── packages/
│   └── contracts/                 # Exported openapi.json, JSON Schemas, shared enum docs
├── infra/                         # docker-compose.yml (PostgreSQL+PostGIS), CI workflows
└── tests/
    └── e2e/                       # Playwright end-to-end tests
```

---

## 3. Canonical Data Identity & Revision Model

Every module communicates through **shared, immutable identifiers** rather than fragile filenames or module-local row integers.

| Identifier | Format | Lifetime | Purpose |
| :--- | :--- | :--- | :--- |
| `project_id` | UUIDv7 | Permanent | Global root scope for tenant isolation and authorization. |
| `project_code` | String (`CIV-COM-XXXX`) | Permanent | Human-readable display reference. |
| `revision_id` | UUIDv7 | Immutable | Point-in-time snapshot of a project's model/inputs (`rev_number`, `parent_revision_id`). |
| `element_id` | UUIDv7 | Persistent across revisions | Single canonical identity for a building column, beam, slab, wall, footing, window, door, or space. |
| `ifc_global_id` | 22-char IFC Base64 | External (1:1 per project) | Maps IFC elements deterministically back to `element_id`. |
| `artifact_id` | UUIDv7 | Immutable | Binary artifact (IFC, GeoJSON, CSV, PDF, GLB, PLY, photo) + `sha256` checksum. |
| `calc_run_id` | UUIDv7 | Immutable | Any engineering calculation execution with inputs, units, method, assumptions, and `inputs_hash`. |
| `task_id` | UUIDv7 | Persistent across revisions | WBS/schedule activity linked to `element_id`s via M:N table. |
| `cost_item_id` | UUIDv7 | Persistent | Unit-rate catalog entry (user-supplied, currency, effective date, source). |
| `qto_line_id` | UUIDv7 | Per snapshot | Extracted quantity line linked to `element_id` and `calc_run_id`/extraction run. |
| `issue_id` | UUIDv7 | Mutable workflow | Coordination issue / RFI / conflict candidate. |
| `approval_id` | UUIDv7 | Append-only | Engineer review decision record (`APPROVED_BY_ENGINEER` / `REJECTED_BY_ENGINEER`). |
| `report_id` | UUIDv7 | Immutable | Exported document bundle + `sha256` + watermark metadata. |
| `correlation_id` | UUIDv7 | Per request/job | End-to-end tracing across API, logs, and audit events. |

### Revision Lifecycle & Change Propagation

```mermaid
flowchart LR
    Rev1["Revision N (BIM / GIS / Inputs)"]
    Calc["calc_runs (Structural / GIS checks)"]
    QTO["qto_snapshots & cost_estimates"]
    Sched["schedule_versions (4D links)"]
    App["approval_records"]
    Rev2["Revision N+1 Created (parent=N)"]
    Stale["Affected downstream marked STALE_SUPERSEDED"]

    Rev1 --> Calc
    Rev1 --> QTO
    Rev1 --> Sched
    Calc --> App
    Rev1 --> Rev2
    Rev2 -- "dependency graph diff" --> Stale
    Stale -. "Blocks new approval & warns exports" .-> App
```

**Propagation Rules:**
1. Geometry/property change to an `element_id` in `rev N+1` marks linked `qto_snapshots`, `cost_estimates`, and structural `calc_runs` referencing that element (or project-level aggregates) as `STALE_SUPERSEDED`.
2. Parcel/CRS/setback change marks GIS check `calc_runs` and site-linked structural wind/seismic placeholder records as `STALE_SUPERSEDED`.
3. Deleting an `element_id` linked to a `schedule_task` creates a coordination issue (`ORPHANED_4D_LINK`) rather than silently dropping the link.
4. Any `APPROVED_BY_ENGINEER` decision stays historically attached to its original `revision_id` and `inputs_hash`; it **never** carries over silently to `rev N+1`.

---

## 4. Shared Module Boundary Rules

1. **No Cross-Module Direct Table Writes:** Each module owns its SQLAlchemy models and repository methods. Cross-module mutations occur only through public service interfaces (e.g., `validation.record_approval(...)`, `coordination.mark_downstream_stale(...)`).
2. **Contract-First API:** FastAPI generates `openapi.json`; the frontend consumes generated TypeScript types from `packages/contracts/`. Hand-duplicated interfaces are prohibited.
3. **Mandatory Units Layer:** Physical calculations **must** use `Pint` quantities inside `services/api/app/shared/units.py`, converting to explicit SI base units internally (`m`, `m^2`, `m^3`, `kN`, `kPa`, `MPa`, `kg`, `s`) and storing explicit unit strings in JSON outputs.
4. **Honest Storage of Binary Artifacts:** Files are written outside the database (local disk directory configurable via `CIVILAI_STORAGE_ROOT`, defaulting to `./data/artifacts` relative to the repository root, gitignored) with metadata + `sha256` in PostgreSQL. Filenames on disk are `{artifact_id}.{ext}`, preventing path traversal.
5. **Dual-Runtime Strategy for Incompatible Engineering Packages:**
   - Primary API environment: **Python 3.12** (recommended standardized runtime across backend + OpenSeesPy) OR **Python 3.13** for core API while isolating `OpenSeesPy` into a dedicated **Python 3.12** worker subprocess/service.
   - Verified compatibility facts (from live inspection on 2026-12-31):
     - `openseespywin` on Windows **requires exact Python 3.12** (`opensees.pyd` links to `python312.dll`; Python 3.13/3.14 fail with DLL load errors).
     - `ifcopenshell`, `ortools`, `geopandas`, `shapely`, and `pyproj` all ship Windows x64 wheels for both Python 3.12 and 3.13.
   - **Architectural Recommendation:** Standardize the project venv on **Python 3.12** once installed so `openseespy` compatibility is seamless, while keeping `OpenSeesPy` isolated behind an adapter interface (`StructuralSolverPort`) so it runs in a subprocess/worker and can never crash the FastAPI process.

---

## 5. Dependency Grouping & Compatibility Matrix

Dependencies are grouped by module so the environment stays lean and reproducible (do **not** install everything blindly).

| Group | Packages | Python 3.12 (Win x64) | Python 3.13 (Win x64) | Verified Note |
| :--- | :--- | :--- | :--- | :--- |
| **Core API** | `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `psycopg[binary]` | Compatible | Compatible | `fastapi`, `pydantic`, `sqlalchemy` already in sys Py3.13; use project `.venv`. |
| **Geo / PostGIS** | `geoalchemy2`, `geopandas`, `shapely`, `pyproj`, `pyogrio` | Compatible | Compatible | Wheels bundle GEOS/PROJ on Win x64 (`search_web` verified 2026-12-31). |
| **BIM** | `ifcopenshell` | Compatible | Compatible | Official Win x64 PyPI wheels for `>=3.10, <3.16` (verified 2026-12-31). |
| **Numerics & Units** | `numpy`, `scipy`, `pandas`, `pint` | Compatible | Compatible | Core scientific stack. Pin versions during Stage 1 lock. |
| **Scheduling** | `networkx`, `ortools` | Compatible | Compatible | `ortools` requires Win x64 + VC++ 2022 Redistributable (verified 2026-12-31). |
| **Structural FEA Worker** | `openseespy` (`openseespywin`) | **YES (exact 3.12)** | **NO (DLL error)** | Links against `python312.dll` on Windows (verified 2026-12-31). **Install in worker/Py3.12 only.** |
| **Reporting** | `openpyxl`, `jinja2`, `weasyprint` or `reportlab` | Verify at Stage 2 | Verify at Stage 2 | Note: `weasyprint` requires GTK/Pango DLLs on Windows; `reportlab` or Playwright-HTML-to-PDF is often cleaner on Windows. |
| **Frontend Core** | `react`, `typescript`, `vite`, `tailwindcss`, `@tanstack/react-query` | Node 24 LTS/current | — | Node `v24.18.0` & `npm.cmd 11.16.0` detected. |
| **Frontend 3D/BIM** | `three`, `@react-three/fiber`, `@react-three/drei`, `web-ifc` | Node 24 | — | Verify `web-ifc` WASM asset serving in Vite during Stage 2. |
| **Testing & QA** | `pytest`, `httpx`, `ruff`, `vitest`, `@playwright/test` | Compatible | Compatible | `ruff` not yet installed globally; install in `.venv`. |

> [!WARNING]
> **Database Note:** Neither Docker nor PostgreSQL (`psql`/service) is currently installed on this workstation. Local dev options are documented in `docs/ENVIRONMENT_SETUP.md`. SQLAlchemy models will target **PostgreSQL + PostGIS** as the authoritative schema; SQLite may **never** replace PostGIS for spatial tests (mark spatial tests cleanly as requiring PostGIS rather than faking spatial behavior).

---

## 6. Frontend Architecture

- **State Strategy:**
  - Server state: TanStack Query keyed by `[projectId, revisionId, module, ...]`.
  - Selection / UI state: lightweight Zustand store holding `activeProjectId`, `activeRevisionId`, `selectedElementIds`, `viewerMode` (`BIM | 4D | COORDINATION`), and `timelineDate`.
- **3D Viewer Architecture (`features/bim-viewer`):**
  - Uses `web-ifc` (WASM) to parse the active revision's IFC binary directly in the browser for responsive client-side geometry rendering inside React Three Fiber.
  - Every rendered mesh group carries metadata linking back to CivilAI `element_id` + IFC `GlobalId` fetched from the backend element registry.
  - Color overlays represent:
    - Default: Discipline/IFC class material styling
    - 4D Mode: `NOT_STARTED` (hidden/ghost), `IN_PROGRESS` (amber), `COMPLETED` (solid/green)
    - Coordination Mode: `STALE_SUPERSEDED`, `UNPRICED`, or open `issue_id` highlight
- **Safety UX Components (`src/components/`):**
  - `ValidationStatusBadge`: Always-visible pill with distinct color + icon + text (never color-alone).
  - `CalculationEnvelopePanel`: Expandable standardized view showing Inputs (with units & source), Method & Version, Assumptions, Limitations, Warnings, `inputs_hash`, and Approval Gate action (disabled with explanation for non-`ENGINEER` roles).
  - `SyntheticDemoBanner`: Full-width non-dismissible header whenever `is_synthetic_demo === true`.

---

## 7. Security, Observability & Failure Handling

- **Structured Error Envelope:** All errors return JSON with `error_code`, `message`, `details`, `correlation_id`, and `recoverable`.
- **Authentication (MVP → Prod):** Password hashing (`argon2`/`bcrypt`) + signed JWT access tokens with `role` claims enforced server-side on every endpoint. Never trust client-supplied role headers.
- **File Upload Safety:** Allowlisted extensions (`.ifc`, `.geojson`, `.json`, `.csv`, `.xlsx`, `.glb`, `.ply`, `.jpg`, `.png`), max byte size limits per type, content validation (e.g., `IfcOpenShell` parse check), server-assigned UUID filename on disk.
- **Logging & Audit:** Structured JSON logs including `correlation_id`, `user_id`, `project_id`, `revision_id`, `duration_ms`. All state-changing engineering actions write append-only `audit_events`.
- **Graceful Degradation:** Missing optional integrations (`OpenSeesPy`, photogrammetry worker, external LLM) report structured `501 NOT_IMPLEMENTED` / `INTEGRATION_NOT_CONFIGURED` responses and never silently fall back to invented data.
