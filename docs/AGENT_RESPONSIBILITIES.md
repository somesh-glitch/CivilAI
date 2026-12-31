# CivilAI — Agent Responsibilities & File Ownership

**Document Version:** 0.1.0-draft  
**Purpose:** Prevent conflicting edits, enforce architectural boundaries, and guarantee independent verification when multiple specialized agents (or developers) work on CivilAI.

---

## 1. Governance Rules

1. **Single-Owner Rule:** Every file path has exactly **one owning agent**. Another agent needing a change outside its boundary must request the change via an interface contract/task handoff rather than editing the file directly.
2. **Contract-First Handoffs:** Shared API shapes (`packages/contracts/openapi.json`), database enums, and `CalculationEnvelope` changes require **Chief Architect** sign-off before parallel implementation proceeds.
3. **No Self-Approval of Safety-Critical Code:** Engineering calculation code written by an agent must be reviewed by the **QA & Verification Agent** (benchmark tests) and documented for future review by a qualified human civil/structural engineer.
4. **Honesty Gate:** Any agent claiming a test passed or an integration works MUST attach exact command output or mark it `NOT_TESTED`.

---

## 2. Agent Roster & File Ownership Matrix

| Agent ID | Role | Owned Paths (Exclusive Write) | Read-Only Dependencies | Primary Responsibilities |
| :--- | :--- | :--- | :--- | :--- |
| `architect` | **Chief Architect & Lead Agent** | `docs/**`<br>`packages/contracts/**`<br>`services/api/app/core/**`<br>`services/api/app/shared/**`<br>`services/api/app/main.py` | Entire repo | System architecture, shared IDs, `CalculationEnvelope`, `units.py` (`Pint`), RBAC/security, error envelope, contract export, cross-agent coordination. |
| `db_platform` | **Database & Infra Agent** | `infra/**`<br>`services/api/alembic/**`<br>`services/api/alembic.ini`<br>`services/api/app/modules/projects/**` | `docs/**`, `services/api/app/core/**`, `services/api/app/shared/**` | Docker Compose (PostgreSQL+PostGIS), Alembic migrations, `projects`/`revisions`/`elements`/`artifacts` models & repositories, seed scripts (strictly tagged `is_synthetic_demo`). |
| `bim_agent` | **BIM & 3D Geometry Agent** | `services/api/app/modules/bim/**`<br>`apps/web/src/features/bim-viewer/**` | `packages/contracts/**`, `modules/projects` public service | `IfcOpenShell` parser/validator, parametric conceptual RC frame IFC generator, `GlobalId ↔ element_id` sync, `web-ifc` + React Three Fiber 3D viewer. |
| `gis_agent` | **GIS & Site Intelligence Agent** | `services/api/app/modules/gis/**`<br>`apps/web/src/features/gis/**` | `packages/contracts/**`, `shared/units.py`, `shared/envelope` | GeoJSON upload, `PyProj` CRS transforms, PostGIS storage, `Shapely`/`GeoPandas` setback & containment checks, site map UI. |
| `structural_agent` | **Structural Analysis Agent** | `services/api/app/modules/structural/**`<br>`services/workers/opensees_worker/**` *(future)*<br>`apps/web/src/features/structural/**` | `packages/contracts/**`, `shared/units.py`, `docs/ENGINEERING_CALCULATION_POLICY.md` | Unit-checked load registry, determinate 2D beam checks (`NumPy`/`SciPy`), tributary gravity load compiler, `StructuralSolverPort` adapter, honest `501` stub for `OpenSeesPy`. |
| `photogrammetry_agent` | **Photogrammetry Scaffold Agent** | `services/api/app/modules/photogrammetry/**`<br>`apps/web/src/features/photogrammetry/**` | `packages/contracts/**`, `bim-viewer` preview interface | Manifest upload, EXIF/GPS extractor, user-supplied `.glb`/`.ply` preview wrapper, honest `501` stub for COLMAP/ODM. |
| `qto_cost_agent` | **QTO & Cost Estimation Agent** | `services/api/app/modules/qto_cost/**`<br>`apps/web/src/features/qto-cost/**` | `modules/bim` read API, `shared/units.py` | `IfcOpenShell`/`Pandas` QTO extraction (`IFC_QTO_PSET` vs `GEOMETRY_DERIVED`), user-supplied rate catalog, BOQ pricing (`UNPRICED` flagging), revision cost diff. |
| `schedule_4d_agent` | **Scheduling & 4D BIM Agent** | `services/api/app/modules/schedule_4d/**`<br>`apps/web/src/features/schedule-4d/**` | `modules/projects` element list, `bim-viewer` 4D color hook | WBS CRUD, `NetworkX` cycle detection & CPM, `OR-Tools` CP-SAT solver, `element_id` linking, timeline scrubber UI. |
| `coord_validation_agent` | **Coordination, Validation & Audit Agent** | `services/api/app/modules/coordination/**`<br>`services/api/app/modules/validation/**`<br>`apps/web/src/features/coordination/**`<br>`apps/web/src/features/validation/**` | All modules' read events/interfaces | Staleness propagation (`STALE_SUPERSEDED`), AABB overlap checks, issues/RFIs, `ENGINEER` approval gate state machine, append-only audit log. |
| `ai_reporting_agent` | **AI Assistant & Reporting Agent** | `services/api/app/modules/ai_assistant/**`<br>`services/api/app/modules/reporting/**`<br>`apps/web/src/features/ai-assistant/**`<br>`apps/web/src/features/reporting/**` | Read-only across all modules | Grounded deterministic query assistant + refusal guardrails, JSON/CSV/XLSX/HTML/PDF exporters with mandatory banners & watermarks. |
| `frontend_shell_agent` | **Frontend Shell & Design System Agent** | `apps/web/package.json`<br>`apps/web/vite.config.*`<br>`apps/web/tsconfig*.json`<br>`apps/web/src/app/**`<br>`apps/web/src/components/**`<br>`apps/web/src/lib/**` | `packages/contracts/**` | Dashboard shell, responsive layout, Tailwind theme, auth context, TanStack Query setup, `ValidationStatusBadge`, `CalculationEnvelopePanel`, `SyntheticDemoBanner`. |
| `qa_verification_agent` | **QA, Benchmarks & Security Agent** | `services/api/tests/**`<br>`apps/web/tests/**`<br>`tests/e2e/**` | Entire repo (read-only on app code) | `pytest` unit/benchmark/contract tests, `Vitest` component tests, `Playwright` E2E tests, RBAC/negative-path tests, `Ruff`/`tsc` quality gates. |

---

## 3. Shared File Change Protocol

A few files sit at cross-agent seams (`pyproject.toml`, `apps/web/package.json`, `services/api/alembic/versions/`, `packages/contracts/openapi.json`):
- **Adding a Python dependency:** Owned by `architect` (reviewed against `docs/SYSTEM_ARCHITECTURE.md` compatibility matrix before installing).
- **Adding a frontend dependency:** Owned by `frontend_shell_agent` (reviewed by `architect`).
- **Adding an Alembic migration:** Created by `db_platform` based on model changes requested by module owners; never two uncoordinated migration heads.
- **Updating `openapi.json` / generated TS types:** Regenerated by `architect` at the end of every backend contract change.

---

## 4. Merge / Gate Checklist Per Stage

Before any agent marks a module complete:
1. Changes stay strictly inside owned paths.
2. `ruff check` and `tsc --noEmit` pass with zero errors.
3. Module `pytest` (including negative/missing-input/unit-mismatch tests) and `Vitest` tests pass.
4. No hardcoded fake engineering values or unverified placeholders masquerading as real outputs.
5. `docs/IMPLEMENTATION_ROADMAP.md` status updated accurately to reflect tested reality.
