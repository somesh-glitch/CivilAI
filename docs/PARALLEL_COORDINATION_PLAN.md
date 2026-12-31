# CivilAI — Parallel Development Team Coordination Plan

**Coordinator:** Chief Software Architect & Lead Agent (main workspace `d:\CivilAI`)  
**First Priority:** Functioning commercial-building **BIM workflow** (generate/upload IFC4 → persist elements & revisions in PostgreSQL → inspect interactively in React Three Fiber / `web-ifc` 3D viewer → verified end-to-end).  
**Isolation Strategy:** Each authoring specialist runs in its own isolated Git worktree (`Workspace: "share"`), branched from the clean Stage 1 baseline commit.

---

## 1. Protected Shared Files (Coordinator-Only Write)

To prevent simultaneous-edit conflicts and schema drift, **no specialist agent** may edit:
- `services/api/app/main.py` (router mounting)
- `services/api/app/core/**` and `services/api/app/shared/**` (shared contracts, units, storage, envelope)
- `services/api/app/modules/*/models.py` and `services/api/alembic/**` (shared DB schema & migrations — single head policy)
- `packages/contracts/openapi.json` (exported by coordinator after merge)
- `apps/web/package.json`, `apps/web/src/App.tsx`, `apps/web/src/components/Layout.tsx`, `apps/web/src/lib/types.ts`, `apps/web/src/lib/api.ts`, `apps/web/src/pages/ModuleWorkspacePage.tsx`

---

## 2. Specialist Assignments, Ownership & Deliverables

| # | Agent | Priority | Exclusive Owned Paths (Write) | Deliverables | Status Classification |
| :- | :--- | :--- | :--- | :--- | :--- |
| 1 | **BIM Agent** | P0 (Wave 1A) | `services/api/app/modules/bim/**`<br>`services/api/tests/test_bim_module.py` | Real `IfcOpenShell` IFC4/2x3 parser & validator, parametric conceptual commercial building IFC4 generator (explicit user inputs required, tagged `PARAMETRIC_GENERATOR_UNVERIFIED`), `GlobalId ↔ element_id` revision-preserving sync, upload/generate/model/artifact FastAPI router + tests. | `WORKING` (upon passing acceptance tests) |
| 2 | **Backend Agent** | P0 (Wave 1A) | `services/api/app/modules/validation/router.py`<br>`services/api/app/modules/validation/schemas.py`<br>`services/api/app/modules/validation/__init__.py`<br>`services/api/tests/test_validation_module.py` | Calculation run read API, review queue, `ENGINEER`-only approval/rejection decision endpoint enforcing `reviewed_inputs_hash == inputs_hash`, append-only audit trail integration + tests. | `WORKING` / `PROTOTYPE` (pending full UI) |
| 3 | **GIS Agent** | P1 (Wave 1A) | `services/api/app/modules/gis/schemas.py`<br>`services/api/app/modules/gis/service.py`<br>`services/api/app/modules/gis/router.py`<br>`services/api/tests/test_gis_module.py` | Real CRS-safe `PyProj` + `Shapely` + `GeoPandas` parcel/footprint geometry check service (refuses metric calc on `EPSG:4326`), `CalculationEnvelope` output, PostGIS upload/check router + honest `501` external hazards stub + tests. | `PROTOTYPE` (real geometry checks; external APIs `UNAVAILABLE`) |
| 4 | **Structural Engineering Agent** | P1 (Wave 1A) | `services/api/app/modules/structural/**`<br>`services/api/tests/test_structural_module.py` | Unit-checked (`Pint`) determinate 2D Euler-Bernoulli beam equilibrium & deflection check + tributary gravity load compiler (`NumPy`/`SciPy`) returning `CalculationEnvelope` (`is_safety_critical=true`, `ENGINEER_REVIEW_REQUIRED`), plus honest `501` stubs for `OpenSeesPy` & code design + benchmark tests (`<= 0.1%`). | `PROTOTYPE` (determinate checks only; `OpenSeesPy` / code checks `UNAVAILABLE`) |
| 5 | **Quantity and Cost Agent** | P1 (Wave 1B) | `services/api/app/modules/qto_cost/schemas.py`<br>`services/api/app/modules/qto_cost/service.py`<br>`services/api/app/modules/qto_cost/router.py`<br>`services/api/tests/test_qto_cost_module.py` | Deterministic QTO extractor (`IFC_QTO_PSET` vs `GEOMETRY_DERIVED` provenance tag), user-supplied unit-rate catalog CRUD, BOQ pricing flagging missing rates `UNPRICED` (never inventing market rates) + router + tests. | `PROTOTYPE` (service foundation; full export UI later) |
| 6 | **Scheduling Agent** | P1 (Wave 1B) | `services/api/app/modules/schedule_4d/schemas.py`<br>`services/api/app/modules/schedule_4d/service.py`<br>`services/api/app/modules/schedule_4d/router.py`<br>`services/api/tests/test_schedule_4d_module.py` | `NetworkX` DAG cycle detection, deterministic CPM forward/backward pass (ES/EF/LS/LF/float/critical path), optional `OR-Tools` CP-SAT helper, 4D `timeline-state` query + router + benchmark tests. | `PROTOTYPE` (service foundation; Gantt/4D scrubber UI later) |
| 7 | **AI Assistant Agent** | P1 (Wave 1B) | `services/api/app/modules/ai_assistant/**`<br>`services/api/tests/test_ai_assistant_module.py` | Grounded read-only query service returning exact DB ID citations (`element_id`, `calc_run_id`, `revision_id`) and strict refusals on missing inputs / safety sign-off requests (`external_llm_configured: false`) + tests. | `PROTOTYPE` (deterministic read-only; external LLM `UNAVAILABLE`) |
| 8 | **Frontend Agent** | P0 (Wave 1B) | `apps/web/src/features/bim-viewer/**` | Real **React Three Fiber + Three.js + `web-ifc`** 3D IFC viewer (with clean geometry fallback & WebGL error boundary), parametric commercial building IFC4 generator form (explicit inputs only), IFC file upload UI, click-to-select element dossier panel + Vitest tests. | `WORKING` (upon passing integration & tests) |
| 9 | **QA and Integration Agent** | P0 (Wave 3) | `services/api/tests/test_e2e_bim_workflow.py` *(after Wave 2 merge)* | End-to-end commercial building BIM workflow test (generate Rev 1 IFC4 → parse/persist in PostgreSQL → inspect elements → upload modified Rev 2 preserving `element_id`s → check honest `501` guards & module statuses), full `ruff`, `pytest`, `tsc --noEmit`, `vitest`, `vite build` verification. | Independent Gatekeeper |

---

## 3. Inter-Agent Dependencies

```mermaid
flowchart LR
    Base["Stage 1 Baseline (committed)"]
    Base --> BIM["1. BIM Agent"]
    Base --> BE["2. Backend Agent"]
    Base --> GIS["3. GIS Agent"]
    Base --> ST["4. Structural Agent"]
    Base --> QC["5. QTO & Cost Agent"]
    Base --> SC["6. Scheduling Agent"]
    Base --> AI["7. AI Assistant Agent"]
    Base --> FE["8. Frontend Agent"]
    BIM --> Merge["Coordinator Merge + main.py/api.ts/OpenAPI Wiring"]
    BE --> Merge
    GIS --> Merge
    ST --> Merge
    QC --> Merge
    SC --> Merge
    AI --> Merge
    FE --> Merge
    Merge --> QA["9. QA & Integration Agent"]
```

- All Wave 1 agents depend **only** on the committed Stage 1 baseline (existing SQLAlchemy models, `app.shared.units`, `app.shared.envelope`, `app.shared.storage`, `app.core.deps`, and `docs/API_CONTRACTS.md`).
- **Router mount contract:** Every backend agent exports `router = APIRouter(...)` using its canonical `/api/v1/...` prefix from `docs/API_CONTRACTS.md`. Only the Coordinator registers routers inside `services/api/app/main.py`.
- **Frontend integration contract:** `Frontend Agent` exports `BimWorkspace` component from `apps/web/src/features/bim-viewer/index.ts` accepting `{ projectId: string; revisionId: string | null; token: string; onModelUpdated?: () => void }`. Only the Coordinator mounts it inside `ModuleWorkspacePage.tsx`.

---

## 4. Mandatory Agent Completion Report

Every agent MUST return:
1. Exact list of **changed/created files** (confirming strict adherence to owned paths).
2. Exact **tests written and run** (with pass/fail command output).
3. Any **limitations, assumptions, or unresolved risks** (never claim an untested feature works).
