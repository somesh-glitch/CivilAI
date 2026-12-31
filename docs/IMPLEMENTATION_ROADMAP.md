# CivilAI — Implementation Roadmap

**Document Version:** 0.1.0-draft  
**Approach:** Staged, verifiable vertical slices for a **commercial building** pilot. Each stage ends with runnable software, automated tests, and plain-English verification notes for the project owner.

> [!IMPORTANT]
> Stages are executed **sequentially by gate** — we do not jump ahead or declare a later stage complete until earlier gates pass automated checks.

---

## Stage Overview

```mermaid
flowchart LR
    S0["Stage 0: Architecture & Env Audit (CURRENT)"]
    S1["Stage 1: Env Bootstrap & Core Skeleton"]
    S2["Stage 2: BIM Vertical Slice + 3D Viewer"]
    S3["Stage 3: GIS & Site Intelligence"]
    S4["Stage 4: QTO & Cost Estimation"]
    S5["Stage 5: Scheduling & 4D BIM"]
    S6["Stage 6: Structural Checks + Validation/Approval"]
    S7["Stage 7: Coordination, Assistant Scaffold & Reporting"]
    S8["Stage 8: Post-MVP Integrations (OpenSeesPy / Photogrammetry / LLM)"]

    S0 --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8
```

---

## Detailed Stages & Exit Gates

### Stage 0 — Architecture, Policies & Environment Inspection *(Current Stage)*
- **Status:** Complete upon user review of these 8 documents.
- **Deliverables:**
  - Inspected workspace (`d:\CivilAI` empty, not yet a Git repo) and local toolchain.
  - Verified Windows wheel compatibility (`openseespy` vs `ifcopenshell`, `ortools`, `geopandas`, `shapely`, `pyproj`).
  - Authored `docs/PRODUCT_REQUIREMENTS.md`, `SYSTEM_ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `API_CONTRACTS.md`, `ENGINEERING_CALCULATION_POLICY.md`, `AGENT_RESPONSIBILITIES.md`, `IMPLEMENTATION_ROADMAP.md`, `ENVIRONMENT_SETUP.md`.
- **Owner Decisions Needed Before Stage 1:**
  1. Confirm Python runtime choice (install **Python 3.12** for seamless future `OpenSeesPy` support vs. start on installed **Python 3.13.7** and add Python 3.12 later for the isolated solver worker).
  2. Confirm PostgreSQL + PostGIS local setup choice (install **Docker Desktop** vs. install native **PostgreSQL + PostGIS** vs. cloud dev DB URL).
  3. Approve initializing a Git repository (`git init`) and creating the `apps/web/`, `services/api/`, `packages/contracts/`, `infra/` directories.

### Stage 1 — Environment Bootstrap, Auth, Projects & Revision Core
- **Owners:** `architect`, `db_platform`, `frontend_shell_agent`, `qa_verification_agent`
- **Scope:**
  - Initialize Git repo + `.gitignore` (ignore `data/`, `.venv/`, `node_modules/`, `.env`).
  - Provision PostgreSQL + PostGIS (`infra/docker-compose.yml` or native install).
  - Scaffold FastAPI (`services/api/`) with SQLAlchemy 2, Alembic initial migration (`users`, `projects`, `project_members`, `project_revisions`, `elements`, `element_external_refs`, `element_versions`, `artifacts`, `audit_events`).
  - Implement UUIDv7 IDs, `shared/units.py` (`Pint`), `CalculationEnvelope` base schema, JWT + RBAC auth, error envelope, `/api/v1/health`.
  - Scaffold React + TypeScript + Vite + Tailwind (`apps/web/`) with responsive dashboard shell, login, role switcher display, project list, revision selector, `ValidationStatusBadge`, `SyntheticDemoBanner`.
  - Export initial `packages/contracts/openapi.json` and generated TS types.
- **Exit Gate:** `ruff check`, `tsc --noEmit`, `pytest` (auth/RBAC/projects/revisions/unit tests), `Vitest`, and healthy `/api/v1/health` reporting connected PostgreSQL + PostGIS.

### Stage 2 — BIM Generation & 3D Viewer Vertical Slice (`bim`)
- **Owners:** `bim_agent`, `qa_verification_agent`
- **Scope:**
  - `IfcOpenShell` upload, validation, SHA-256 artifact storage, spatial hierarchy & element extraction, `GlobalId ↔ element_id` mapping across revisions.
  - Parametric conceptual commercial building RC grid/frame IFC4 generator requiring explicit user inputs (tagged `PARAMETRIC_GENERATOR_UNVERIFIED`).
  - React Three Fiber + `web-ifc` interactive 3D viewer with element selection drawer showing `element_id`, IFC class, `GlobalId`, storey, properties, and status.
  - Photogrammetry **scaffold** tab (manifest upload + EXIF metadata + optional user `.glb`/`.ply` preview + honest `INTEGRATION_NOT_CONFIGURED` notice).
- **Exit Gate:** AC-02.1 through AC-02.5 and AC-05.1 through AC-05.3 pass. Test uploading `rev 1` and modified `rev 2` preserving `element_id`s.

### Stage 3 — GIS & Site Intelligence (`gis`)
- **Owners:** `gis_agent`, `qa_verification_agent`
- **Scope:**
  - GeoJSON parcel upload with explicit `source_epsg` & `projected_epsg`.
  - PostGIS storage + `PyProj` transform + `Shapely`/`GeoPandas` area, perimeter, containment, and setback clearance checks emitting `CalculationEnvelope`.
  - Frontend parcel/footprint overlay map with explicit CRS and setback warnings.
  - External hazards endpoint returning honest `501 INTEGRATION_NOT_CONFIGURED`.
- **Exit Gate:** AC-03.1 through AC-03.4 pass, including rejection of metric measurement on `EPSG:4326` and self-intersecting polygon handling.

### Stage 4 — Quantity Take-Off & Cost Estimation (`qto_cost`)
- **Owners:** `qto_cost_agent`, `qa_verification_agent`
- **Scope:**
  - `IfcOpenShell` + `Pandas` + `Pint` QTO extraction tagging `IFC_QTO_PSET` vs `GEOMETRY_DERIVED`.
  - User-supplied unit-rate catalog CRUD (currency, source, effective date required).
  - BOQ cost estimate computation flagging missing rates as `UNPRICED`.
  - Revision-to-revision cost delta view and CSV/XLSX download.
- **Exit Gate:** AC-06.1 through AC-06.4 pass; arithmetic sums verified to exact precision; zero invented unit rates.

### Stage 5 — Construction Scheduling & 4D BIM (`schedule_4d`)
- **Owners:** `schedule_4d_agent`, `qa_verification_agent`
- **Scope:**
  - WBS tasks CRUD, dependency edge management with `NetworkX` cycle rejection.
  - Deterministic CPM forward/backward pass + critical path calculation.
  - Optional `OR-Tools` CP-SAT resource-constrained solver (returns feasible schedule or explicit `INFEASIBLE`).
  - Task-to-`element_id` linking and 4D timeline scrubber driving colors inside the 3D viewer.
- **Exit Gate:** AC-07.1 through AC-07.4 pass against textbook CPM benchmark networks.

### Stage 6 — Structural Checks, Engineering Validation & Approval (`structural`, `validation`)
- **Owners:** `structural_agent`, `coord_validation_agent`, `qa_verification_agent`
- **Scope:**
  - Unit-checked structural input forms (`Pint`), tributary-area gravity load compiler, determinate 2D beam equilibrium check (`NumPy`/`SciPy`) emitting `is_safety_critical = true`, `ENGINEER_REVIEW_REQUIRED`.
  - Honest `501` stubs for `OpenSeesPy` FEA and code-compliance design.
  - Review queue, `ENGINEER`-only approval/rejection gate enforcing `reviewed_inputs_hash == inputs_hash` and non-empty rationale, append-only `approval_records` & `audit_events`.
  - Full `CalculationEnvelopePanel` UI with plain-English *"What this checks / does NOT check"* sections.
- **Exit Gate:** AC-04.1 through AC-04.5 and AC-10.1 through AC-10.4 pass; textbook equilibrium benchmarks pass within `<= 0.1%`; `OWNER` approval returns HTTP `403`.

### Stage 7 — Coordination, AI Assistant Scaffold & Reporting (`coordination`, `ai_assistant`, `reporting`)
- **Owners:** `coord_validation_agent`, `ai_reporting_agent`, `qa_verification_agent`
- **Scope:**
  - Automated staleness propagation (`STALE_SUPERSEDED`) whenever a new revision/input supersedes upstream data.
  - Issues/RFIs workflow + AABB bounding-box overlap candidate checks (`CANDIDATE_CHECK_NOT_FULL_CLASH`).
  - Grounded read-only AI assistant query endpoint returning exact ID citations and strict refusals on missing/unverified inputs.
  - Deterministic JSON, CSV/XLSX, and HTML/PDF report exports with mandatory `DRAFT — QUALIFIED ENGINEER REVIEW REQUIRED` banner and `SYNTHETIC DEMO DATA` watermark when applicable.
  - End-to-end **Playwright** walkthrough across a pilot commercial building revision lifecycle.
- **Exit Gate:** AC-08.1 through AC-09.3 and AC-11.1 through AC-11.4 pass; Playwright E2E green.

### Stage 8 — Post-MVP Real Integrations *(Separately Scoped & Verified)*
Each integration requires its own design review, benchmark suite, and real-environment test before flipping status from `PLANNED-INTEGRATION`:
1. **Isolated Python 3.12 `OpenSeesPy` Structural Worker** (3D frame linear/modal/seismic FEA, benchmarked against analytical & SAP2000/ETABS reference models, reviewed by licensed structural engineer).
2. **Code-Compliance Design Modules** (e.g., IS 456 / ACI 318 / Eurocode 2 checks with clause-by-clause citations & PE review).
3. **Photogrammetry Worker** (containerized COLMAP / OpenDroneMap on external GPU host — not recommended on the current local integrated GPU).
4. **Live External GIS & Hazard Feeds** (cadastral, DEM, seismic, flood, geotechnical APIs with caching & provenance dates).
5. **Grounded LLM + Code-RAG Assistant** (configured provider with tool-calling, evaluation suite verifying zero hallucinated calculations, strict read-only permissions).
6. **Legal Digital Signature / eIDAS / DocuSign** + **Full Mesh Clash Detection / BCF Export**.

---

## Pilot Demo Script (End of Stage 7)

Once Stage 7 completes, the Project Owner can run one cohesive commercial building walkthrough:
1. Log in as `OWNER` → create commercial building project (explicit user inputs, zero fabricated defaults).
2. Generate or upload `Rev 1` IFC4 model → inspect in 3D viewer.
3. Upload parcel GeoJSON + setback rules → run CRS-verified GIS containment check.
4. Extract QTO → supply unit-rate catalog → view BOQ (seeing explicit `UNPRICED` warnings if any).
5. Create WBS schedule → link tasks to floors/columns/slabs → compute CPM → scrub 4D timeline.
6. Run determinate 2D beam check & tributary loads → confirm `ENGINEER_REVIEW_REQUIRED` blocks `OWNER` sign-off.
7. Log in as `ENGINEER` → review envelope (inputs, units, assumptions, method) → approve `Rev 1`.
8. Upload `Rev 2` modifying one storey → observe automatic `STALE_SUPERSEDED` propagation on affected QTO, cost, and structural runs.
9. Export summary PDF → inspect mandatory status banners, audit trail, inputs, and SHA-256 hash.
