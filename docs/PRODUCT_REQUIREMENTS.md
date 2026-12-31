# CivilAI — Product Requirements Document (PRD)

**Document Version:** 0.1.0-draft  
**Status:** Proposed Architecture Baseline (Not Yet Implemented)  
**Pilot Domain:** Commercial Building (Low-to-Mid-Rise Office / Retail Frame)  
**Primary Stakeholder:** Project Owner (non-civil-engineering specialist)

> [!IMPORTANT]
> This document defines what CivilAI will build, explicitly separating **MVP real functionality** from **MVP scaffolds** and **planned future integrations**. No module described here is claimed as implemented or verified until its code, tests, and validation records exist.

---

## 1. Vision & Problem Statement

Civil engineering projects typically fragment data across disconnected tools (CAD/BIM authoring, GIS, structural FEA solvers, spreadsheets for BOQ/cost, scheduling tools, and PDF markups). Changes in one tool silently invalidate outputs in another.

**CivilAI** unifies ten civil engineering workflows around one canonical project graph—persistent `project_id`, `revision_id`, and `element_id` identities—with strict engineering honesty:

1. Every computed output displays its **inputs, units, method, assumptions, limitations, and validation status**.
2. Missing engineering inputs are **blocked and requested**, never guessed.
3. Upstream model or input revisions **automatically mark downstream results stale** (`STALE_SUPERSEDED`).
4. Safety-critical outputs default to **`ENGINEER_REVIEW_REQUIRED`** and cannot be marked approved by a non-engineer user or AI agent.

---

## 2. Target Users & Roles (RBAC)

| Role | Code | Permissions & Responsibilities |
| :--- | :--- | :--- |
| **Project Owner** | `OWNER` | Creates projects, supplies business goals/rates/constraints, uploads models/site files, reviews dashboards, schedules, costs, and reports. **Cannot** approve safety-critical engineering calculations. |
| **Civil / Structural Engineer** | `ENGINEER` | Enters or verifies engineering parameters (loads, material grades, boundary conditions, design standards), reviews calculation runs, transitions `ENGINEER_REVIEW_REQUIRED` → `APPROVED_BY_ENGINEER` or `REJECTED_BY_ENGINEER` with rationale and license metadata. |
| **BIM / GIS Coordinator** | `COORDINATOR` | Manages IFC uploads, GIS parcels, CRS settings, element mappings, schedules, WBS links, and coordination issues/RFIs. |
| **Cost Estimator** | `ESTIMATOR` | Maintains unit-rate catalogs (user-supplied, sourced, dated), maps QTO items to cost codes, exports BOQ. |
| **Read-Only Viewer** | `VIEWER` | Views approved/draft dashboards, 3D viewer, and exported reports with visible status banners. |
| **AI Assistant Service** | `AI_AGENT` | Read-only synthesis and explanation with strict citations. **Cannot** fabricate inputs, alter verified values, or approve calculations. |

---

## 3. Pilot Project Scope: Commercial Building

The first demonstrable workflow targets a **commercial building** (e.g., multi-storey office/retail building with footings/foundation placeholders, columns, beams, slabs, core/shear walls, envelope walls, windows/doors, and stairs/roof).

- **Inputs MUST come from the user or an explicitly marked sample file.**
- If a synthetic demonstration model is provided later for onboarding/UI testing, it **must** carry `is_synthetic_demo = true`, `validation_status = NOT_RUN` or `ENGINEER_REVIEW_REQUIRED`, and a persistent banner: *"DEMO / SYNTHETIC DATA — NOT FOR CONSTRUCTION OR PERMITTING."*
- Design jurisdiction and code (e.g., IS 456 / IS 875 / ACI 318 / ASCE 7 / Eurocode 2) are **project configuration fields**, never silently defaulted.

---

## 4. Capability Matrix: MVP vs. Planned Integrations

Legend:
- **`MVP-REAL`**: Real deterministic logic backed by verified libraries, unit/integration tests, and reproducible outputs.
- **`MVP-SCAFFOLD`**: Data schema, API contract, upload/storage plumbing, and honest UI status ("Not computed / Integration planned") — **no simulated or fake results**.
- **`PLANNED-INTEGRATION`**: Deferred post-MVP; requires external binaries, isolated runtime workers, GPU compute, licensed APIs, or qualified engineering verification.

| # | Module | MVP Tier | Real MVP Functionality | Planned Post-MVP Integrations |
| :- | :--- | :--- | :--- | :--- |
| 1 | **BIM Generation** (`bim`) | `MVP-REAL` | IFC4/IFC2x3 upload, validation, parsing via `IfcOpenShell`, spatial hierarchy & property extraction, `element_id` assignment, 3D viewing via `web-ifc` + R3F; parametric conceptual RC grid/frame IFC export **strictly from user-supplied dimensions** (tagged `UNVERIFIED_CONCEPT`). | Full architectural/MEP authoring, automated code-compliant detailing, reinforcement/rebar generation, Revit/DWG live sync. |
| 2 | **GIS & Site Intelligence** (`gis`) | `MVP-REAL` | GeoJSON/polygon upload for parcel & building footprint, CRS transformation via `PyProj`, PostGIS spatial storage, deterministic area/perimeter/setback/containment checks via `Shapely`/`GeoPandas`. | Live cadastral/parcel APIs, DEM/terrain ingestion, flood/seismic hazard zone APIs, geotechnical borehole DBs, weather/wind station APIs. |
| 3 | **Structural Analysis & Design** (`structural`) | `MVP-REAL` (basic mechanics) + `MVP-SCAFFOLD` (FEA/design) | Unit-checked (`Pint`) structural input registry, load combination template entry (user-confirmed), deterministic tributary-area gravity load compilation & statically determinate 2D beam equilibrium checks (`NumPy`/`SciPy`) with explicit `ENGINEER_REVIEW_REQUIRED` status. | **Isolated Python 3.12 `OpenSeesPy` worker** for 3D linear/nonlinear FEA & modal/seismic analysis; formal RC/steel/foundation code checks (IS/ACI/Eurocode) verified by a licensed structural engineer. |
| 4 | **Photogrammetry & 3D Reconstruction** (`photogrammetry`) | `MVP-SCAFFOLD` | Photo batch manifest upload, EXIF/GPS metadata check, storage hashing, viewing of **user-supplied** `.ply`/`.glb`/`.obj` meshes or point clouds in 3D canvas with explicit `EXTERNAL_RECONSTRUCTION_REQUIRED` state. | COLMAP / OpenDroneMap / AliceVision containerized reconstruction pipeline on dedicated GPU worker; ortho-mosaic & DSM generation; scan-vs-BIM deviation analysis. |
| 5 | **Quantity Take-Off & Cost Estimation** (`qto_cost`) | `MVP-REAL` | Deterministic extraction of counts, lengths, areas, and volumes from BIM elements via `IfcOpenShell`/`Pandas`/`Pint`, explicitly tagging quantity source (`IFC_QTO_PSET` vs `GEOMETRY_DERIVED`), user-supplied unit-rate catalog CRUD, BOQ rollups & revision cost delta. | Automated market rate feeds, RSMeans/CPWD/DSR licensed catalogs, waste/contingency probabilistic modeling, vendor quote workflows. |
| 6 | **Construction Scheduling & 4D BIM** (`schedule_4d`) | `MVP-REAL` | WBS task CRUD, Finish-to-Start/Start-to-Start/Finish-to-Finish/Start-to-Finish DAG validation (`NetworkX` cycle detection), deterministic CPM forward/backward pass (ES/EF/LS/LF/Total Float/Critical Path), optional resource-constrained solver (`OR-Tools` CP-SAT), task-to-`element_id` linking, 4D timeline playback in 3D viewer. | Weather-risk Monte Carlo simulation, Primavera P6/MS Project `.xer`/`.mpp` import/export, automated productivity estimation, live site progress tracking. |
| 7 | **AI Engineering Assistant** (`ai_assistant`) | `MVP-SCAFFOLD` | Grounded Q&A API contract that retrieves structured facts (`element_id`, `calc_run_id`, `revision_id`, `validation_status`) and enforces refusal when data is missing or unverified. Deterministic command/lookup helpers work without an external LLM. | Live LLM provider integration with tool-calling, building-code document RAG with page/clause citations, natural-language model querying, anomaly summarization. |
| 8 | **Cross-Module Project Coordination** (`coordination`) | `MVP-REAL` | Revision diffing, automated staleness propagation graph (`BIM → QTO/Cost`, `BIM → Schedule`, `BIM/GIS/Loads → Structural`), issues/RFIs linked to `element_id` + `revision_id`, axis-aligned bounding-box (AABB) overlap & parcel setback conflict checks. | Full mesh-to-mesh/BCF clash detection engine, automated notification routing, multi-disciplinary comment threads & email/webhook connectors. |
| 9 | **Engineering Validation & Approval** (`validation`) | `MVP-REAL` | Mandatory calculation envelope validation, `inputs_hash` integrity check, state machine (`DRAFT_COMPUTED → ENGINEER_REVIEW_REQUIRED → APPROVED_BY_ENGINEER / REJECTED_BY_ENGINEER / STALE_SUPERSEDED`), RBAC enforcement, immutable audit log. | Qualified external e-signature provider (e.g., DocuSign/eIDAS), digital PE stamp verification, regulatory submission package automation. |
| 10 | **Reporting & Document Export** (`reporting`) | `MVP-REAL` | Deterministic exports: JSON package, CSV/XLSX BOQ & schedule, HTML/PDF engineering summary report containing all inputs, units, methods, assumptions, validation badges, and approval signatures (or prominent `NOT APPROVED / ENGINEER REVIEW REQUIRED` banners). | Custom branded templates, signed PDF/A archival format, automated regulatory submittal checklists, IFC + BCF bundle export. |

---

## 5. MVP Acceptance Criteria (Feature-by-Feature)

Every MVP feature is "Done" **only** when all listed criteria pass automated tests and manual verification.

### MVP-01: Project, Revision & Identity Foundation
- [ ] **AC-01.1:** Creating a project generates a unique UUIDv7 `project_id`, unique `project_code`, and initial `revision_id` (`rev_number = 1`, `status = DRAFT`).
- [ ] **AC-01.2:** Every domain entity (`element`, `gis_feature`, `calc_run`, `qto_line`, `schedule_task`, `issue`, `approval`, `report`) references valid `project_id` and `revision_id`.
- [ ] **AC-01.3:** Revisions are immutable once locked/published; modifying elements creates a new `revision_id` referencing `parent_revision_id`.
- [ ] **AC-01.4:** Cross-origin/invalid UUIDs or mismatched `project_id`/`revision_id` return HTTP `400`/`404`/`409` with the standard error envelope.

### MVP-02: BIM Generation & Inspection (`bim`)
- [ ] **AC-02.1:** Uploading a valid IFC4 or IFC2x3 file stores its SHA-256 hash, parses it via `IfcOpenShell`, persists spatial hierarchy (`IfcSite → IfcBuilding → IfcBuildingStorey`) and physical elements (`IfcColumn`, `IfcBeam`, `IfcSlab`, `IfcWall`, `IfcFooting`, `IfcWindow`, `IfcDoor`, `IfcStair`), and maps each IFC `GlobalId` 1:1 to a stable `element_id`.
- [ ] **AC-02.2:** Re-uploading a modified IFC preserving `GlobalId`s links modified objects to the **same `element_id`** under the new `revision_id` and records `ADDED | MODIFIED | REMOVED | UNCHANGED` deltas.
- [ ] **AC-02.3:** Invalid/corrupted/oversized IFC uploads fail cleanly with actionable validation messages and leave the previous revision untouched.
- [ ] **AC-02.4:** Parametric conceptual commercial building generator requires explicit user inputs (footprint width/length, bay counts, storey count, storey height, member section sizes) — rejecting missing fields with HTTP `422` — outputs a valid IFC4 file verified by `IfcOpenShell`, and tags every generated element `UNVERIFIED_CONCEPT`.
- [ ] **AC-02.5:** Frontend 3D viewer renders uploaded/generated IFC geometry via `web-ifc` + React Three Fiber, supports click-to-select displaying `element_id`, IFC class, `GlobalId`, storey, properties, and validation status.

### MVP-03: GIS & Site Intelligence (`gis`)
- [ ] **AC-03.1:** Uploading a GeoJSON parcel polygon with an explicit CRS (e.g., `EPSG:4326`) stores geometry in PostGIS and transforms to a user-selected projected metric CRS via `PyProj` before calculating area/perimeter/distances.
- [ ] **AC-03.2:** Refuses to compute metric area/setbacks directly in geographic degrees (`EPSG:4326`); rejects invalid/self-intersecting polygons or identifies repair warning via `Shapely`.
- [ ] **AC-03.3:** Building footprint containment and setback checks return exact computed clearance distances with units, CRS, inputs, assumptions, and `validation_status`.
- [ ] **AC-03.4:** Missing parcel or setback values return `MISSING_INPUTS` — never guessed setbacks.

### MVP-04: Structural Mechanics & Input Registry (`structural`)
- [ ] **AC-04.1:** Unit-checked (`Pint`) input forms enforce physical dimensions (e.g., rejects length units where force/pressure is required).
- [ ] **AC-04.2:** Determinate 2D simply-supported/cantilever beam check (`NumPy`/`SciPy`) matches hand-calculated textbook values for reactions, peak shear, peak moment, and elastic deflection within `<= 0.1%` relative tolerance in `pytest` benchmark tests.
- [ ] **AC-04.3:** Tributary area gravity load compilation sums only explicitly entered dead/live/superimposed loads and reports exact formula, load list, and total per element/level.
- [ ] **AC-04.4:** Every structural `calc_run` sets `is_safety_critical = true` and `validation_status = ENGINEER_REVIEW_REQUIRED` upon completion.
- [ ] **AC-04.5:** Requesting 3D FEA (`OpenSeesPy`) or code-compliance design returns an honest `PLANNED_INTEGRATION` / `NOT_AVAILABLE` response — zero fabricated numbers.

### MVP-05: Photogrammetry Scaffold (`photogrammetry`)
- [ ] **AC-05.1:** Image batch manifest upload records file names, sizes, SHA-256 hashes, and available EXIF/GPS metadata without claiming reconstruction ran.
- [ ] **AC-05.2:** User-supplied `.glb`/`.ply` preview renders in the viewer with an explicit `EXTERNAL_SOURCE_UNVERIFIED` badge.
- [ ] **AC-05.3:** Triggering automated 3D reconstruction reports status `INTEGRATION_NOT_CONFIGURED` until the isolated worker exists and passes tests.

### MVP-06: Quantity Take-Off & Cost Estimation (`qto_cost`)
- [ ] **AC-06.1:** QTO extracts counts, lengths, areas, and volumes from the active revision's IFC elements via `IfcOpenShell`, displaying for each line whether the value came from `IFC_QTO_PSET` or `GEOMETRY_DERIVED` (with units normalized via `Pint`).
- [ ] **AC-06.2:** Cost estimation requires a user-supplied rate catalog (currency, unit, rate, source note, effective date). Elements without a matching rate are flagged `UNPRICED` — never filled with `$0` silently or guessed rates.
- [ ] **AC-06.3:** Revision cost diff compares `rev N` vs `rev N-1` by `element_id` / category showing quantity delta, rate delta, and cost delta.
- [ ] **AC-06.4:** CSV and XLSX exports preserve formulas/totals, units, revision ID, currency, and `UNPRICED` / `STALE_SUPERSEDED` warnings.

### MVP-07: Construction Scheduling & 4D BIM (`schedule_4d`)
- [ ] **AC-07.1:** Creating circular task dependencies is rejected by `NetworkX` cycle detection with the exact cycle path returned.
- [ ] **AC-07.2:** CPM forward/backward pass computes `ES`, `EF`, `LS`, `LF`, `total_float`, `free_float`, and `is_critical`, matching reference benchmark networks in `pytest`.
- [ ] **AC-07.3:** Optional `OR-Tools` CP-SAT resource-constrained scheduling produces a feasible schedule or returns `INFEASIBLE` with constraint explanation (never drops constraints silently).
- [ ] **AC-07.4:** Linking schedule tasks to `element_id`s drives a 4D timeline slider in the 3D viewer showing elements as `NOT_STARTED | IN_PROGRESS | COMPLETED` for any selected project date.

### MVP-08: AI Engineering Assistant Scaffold (`ai_assistant`)
- [ ] **AC-08.1:** Deterministic query endpoint answers structured lookups (e.g., "List unapproved structural runs", "Show elements missing cost rates", "Explain revision changes") citing exact `element_id`, `calc_run_id`, and `revision_id`.
- [ ] **AC-08.2:** Requests asking for unprovided engineering values, safety sign-off, or code-compliant design return an explicit refusal explaining which human inputs or engineer reviews are required.
- [ ] **AC-08.3:** External LLM mode is disabled by default and clearly marked `NOT_CONFIGURED` until tested with credentials and evaluation tests.

### MVP-09: Cross-Module Coordination (`coordination`)
- [ ] **AC-09.1:** Creating a new BIM/GIS/load revision automatically transitions affected downstream `calc_run`, `qto_snapshot`, `cost_estimate`, and `schedule` records to `STALE_SUPERSEDED` and records the dependency trigger.
- [ ] **AC-09.2:** Issues/RFIs can be created against one or more `element_id`s or `calc_run_id`s, assigned to a role, tracked (`OPEN → IN_REVIEW → RESOLVED → CLOSED`), and linked in the 3D viewer.
- [ ] **AC-09.3:** Simple AABB bounding-box overlap and parcel-setback violation checks produce reproducible issue candidates tagged `CANDIDATE_CHECK_NOT_FULL_CLASH`.

### MVP-10: Engineering Validation, Approval & Audit (`validation`)
- [ ] **AC-10.1:** API rejects any calculation result missing `inputs`, `units`, `method_name`, `method_version`, `assumptions`, `validation_status`, or `inputs_hash`.
- [ ] **AC-10.2:** An `OWNER` or `COORDINATOR` attempting to approve a `is_safety_critical = true` run receives HTTP `403 Forbidden`.
- [ ] **AC-10.3:** Approving a `STALE_SUPERSEDED` or `VERIFICATION_FAILED` run is rejected with HTTP `409 Conflict`.
- [ ] **AC-10.4:** Every approval/rejection stores actor ID, role, optional engineer license reference, timestamp, decision note, `inputs_hash`, and `revision_id` in an append-only audit log.

### MVP-11: Reporting & Document Export (`reporting`)
- [ ] **AC-11.1:** Exported JSON/HTML/PDF reports always include: project metadata, `revision_id`, timestamp, all calculation inputs with units, methods, assumptions, limitations, warnings, and approval status.
- [ ] **AC-11.2:** Any report containing unapproved safety-critical items displays a prominent cover banner: **"DRAFT — QUALIFIED ENGINEER REVIEW REQUIRED."**
- [ ] **AC-11.3:** Any report generated from `is_synthetic_demo = true` data displays a repeating watermark/label: **"SYNTHETIC DEMO DATA — NOT FOR REAL-WORLD USE."**
- [ ] **AC-11.4:** Export record stores SHA-256 hash of generated file and exact `revision_id` / `calc_run_id` snapshot for reproducibility.

---

## 6. Non-Functional Requirements

- **Auditability & Reproducibility:** Re-running a deterministic module with identical `inputs`, `method_version`, and `software_engine` produces identical outputs and matching `inputs_hash`.
- **Honesty in UI/UX:** Status chips (`DRAFT_COMPUTED`, `ENGINEER_REVIEW_REQUIRED`, `APPROVED_BY_ENGINEER`, `STALE_SUPERSEDED`, `PLANNED_INTEGRATION`) are never hidden inside tooltips.
- **Performance (Pilot Commercial Building Scale):** On the inspected development machine (12 threads, 15.63 GB RAM, integrated GPU), target interactive loading of commercial IFC models up to ~5,000–15,000 elements (<50 MB IFC), API reads <300 ms p95, and background job execution for long parses/exports.
- **Security & Access Control:** JWT/session auth (local dev seed with explicit roles), server-side RBAC on every route, file upload extension/MIME/size checks, sanitized file paths (no traversal), parameterized SQL only, strict CORS.
- **Local Disk & Memory Awareness:** Development machine has ~36.9 GB free on `D:` and ~27.6 GB free on `C:`; large photogrammetry datasets, Docker image bloat, and model caches must be bounded/configurable.
- **Accessibility & Responsiveness:** Responsive dashboard usable on desktop (1280px–1920px primary for 3D BIM) and tablet viewports; keyboard-accessible navigation and high-contrast status indicators.

---

## 7. Explicitly Out of Scope for MVP

- Automated permit-ready / stamped construction drawings.
- Black-box AI generation of structural member sizes or reinforcement.
- Real-time multi-user CRDT/collaborative 3D editing.
- Full photogrammetry SfM/MVS execution on the local integrated GPU.
- Live third-party ERP, accounting, municipal permitting, or paid seismic/soil APIs.
