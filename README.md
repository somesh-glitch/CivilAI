# CivilAI — Unified Civil Engineering Platform

> [!CAUTION]
> **ENGINEERING SAFETY NOTICE:** CivilAI is decision-support and workflow software — **it is NOT a licensed professional engineer**.
> It never invents engineering inputs or fabricates calculation results. Safety-critical calculations default to **`ENGINEER_REVIEW_REQUIRED`** and must be independently verified and approved by a qualified civil/structural engineer before real-world use.

CivilAI integrates **10 civil engineering workflows** around a single PostgreSQL + PostGIS database with globally unique `project_id`, persistent `element_id` (1:1 mapped to IFC `GlobalId`), revision tracking, cross-module change-impact propagation, and append-only audit logs.

---

## Module Readiness Summary

| Module | Status | What Works Today |
| :--- | :--- | :--- |
| **Projects, Buildings & Revisions** | **`WORKING`** | Argon2/JWT auth, RBAC, Project/Building CRUD, revision lineage & diff, append-only audit trail |
| **BIM Generation & 3D Viewer** | **`WORKING`** | `IfcOpenShell` IFC4 concept generator (`IfcGrid`, `IfcExtrudedAreaSolid`, round-trip verified), `.ifc` upload/export, offline `web-ifc` + React Three Fiber 3D viewer |
| **GIS & Site Intelligence** | **`WORKING`** | GeoJSON, GeoPackage, zipped Shapefile, KML, FlatGeobuf import, strict `PyProj` CRS inspection/transform, `Shapely` setbacks, PostGIS dual storage *(terrain/flood/geotech unavailable)* |
| **QTO & Cost Estimation** | **`WORKING`** | `IfcOpenShell` quantity extraction, duplicate prevention, versioned user-supplied rate database, exact `Decimal` BOQ pricing with explicit `UNPRICED` warnings, JSON/CSV/XLSX/PDF export |
| **Cross-Module Coordination** | **`WORKING`** | Element change history, automatic downstream staleness flagging (`STALE_SUPERSEDED` / `REVIEW_REQUIRED` / `ORPHANED_4D_LINK`), notifications, element traceability dossier, Issues/RFIs |
| **AI Engineering Assistant** | **`WORKING`** *(Demo Mode)* | Grounded tool-calling chat & strict refusal guardrails; runs in `LOCAL_DEMONSTRATION_MODE` until optional Gemini API key is configured |
| **Reporting & Document Export** | **`WORKING`** | 10 report types × 5 formats (`PDF`, `XLSX`, `CSV`, `JSON`, `HTML`) with SHA-256 checksums, `DEMONSTRATION DATA` watermarks & verified approval gating |
| **Structural Analysis** | **`PROTOTYPE`** | 5-stage 2D linear-elastic Euler-Bernoulli frame DSM (`NumPy`/`SciPy` + `Pint`), reports, `ENGINEER` approval gate *(no OpenSeesPy 3D FEA or design code checks)* |
| **Construction Scheduling & 4D** | **`PROTOTYPE`** | `NetworkX` CPM (`FS` deps), cycle detection, `OR-Tools` CP-SAT leveling, `Pandas` validation, Gantt chart *(no `SS`/`FF`/`SF` deps or verified Primavera P6 `.xer`)* |
| **Validation & Approval** | **`PROTOTYPE`** | Append-only DB triggers, RBAC gate, Structural Stage 5 review UI *(no standalone cross-project review queue page yet)* |
| **Photogrammetry & 3D Recon** | **`UNAVAILABLE`** | Honest HTTP `501` stub (requires external GPU worker: COLMAP/OpenDroneMap) |

---

## Quick Start (On a New Computer)

### 1. Clone & Configure Environment
```bash
git clone <REPO_URL> CivilAI
cd CivilAI
cp .env.example .env
```
Edit `.env` and set **unique local values** for `CIVILAI_SECRET_KEY` and `POSTGRES_PASSWORD` (and matching password inside `DATABASE_URL`). Generate a random secret key with:
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 2. Start PostgreSQL 16 + PostGIS 3.4

**Option A — Docker Desktop / Docker Engine (Recommended):**
```bash
docker compose up -d db
```

**Option B — Native PostgreSQL 16 + PostGIS 3.4:**  
Create database `civilai`, enable `CREATE EXTENSION postgis;`, and update `DATABASE_URL` in `.env`.

### 3. Install Backend Dependencies & Run Migrations
Use **Python 3.12** (recommended if you plan to add `OpenSeesPy` later) or **Python 3.13**.
```bash
cd services/api
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[mvp]"
alembic upgrade head
```

### 4. Install Frontend Dependencies
Requires **Node.js 20+** (verified on Node `24.18.0`).
```bash
cd apps/web
npm install      # On Windows PowerShell with default ExecutionPolicy, use: npm.cmd install
```

### 5. Start the Application

**Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`, Swagger docs at `/docs`):**
```bash
cd services/api
# Activate .venv first, or call .venv\Scripts\python.exe (Windows) / .venv/bin/python (Unix)
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — React + Vite Frontend (`http://localhost:5173`):**
```bash
cd apps/web
npm run dev      # Windows PowerShell alternative: npm.cmd run dev
```

*(Windows shortcut: `powershell -ExecutionPolicy Bypass -File scripts\start-dev.ps1`)*

### 6. Shut Down Cleanly
1. Press `Ctrl+C` in both the `uvicorn` and `vite` terminal windows.
2. Stop the database:
   - Docker: `docker compose down` *(add `-v` **only** if you want to erase local database data)*
   - Portable Windows PostgreSQL: `powershell -ExecutionPolicy Bypass -File scripts\stop-dev.ps1`

---

## Testing Instructions

```bash
# Backend lint, unit & live PostgreSQL/PostGIS integration tests (from services/api with .venv active)
ruff check app tests alembic
pytest -v

# Frontend typecheck, unit tests & production build (from apps/web)
npm run typecheck    # or npm.cmd run typecheck
npm run test         # or npm.cmd run test
npm run build        # or npm.cmd run build
```

---

## Repository Structure & Documentation

```text
CivilAI/
├── apps/web/               # React 19 + TypeScript + Vite + Tailwind + Three.js/R3F + web-ifc
├── services/api/           # FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic + engineering engines
├── packages/contracts/     # Exported OpenAPI 3.1 schema (openapi.json)
├── infra/postgres/         # PostGIS initialization SQL for Docker
├── samples/                # Clearly marked SYNTHETIC DEMONSTRATION data (see samples/README.md)
├── scripts/                # Install, env check, start/stop, import audit & OpenAPI export scripts
├── docker-compose.yml      # PostGIS DB + optional full-stack app containers
├── .env.example            # Safe environment template (no real credentials)
└── docs/
    ├── USER_GUIDE.md
    ├── ENVIRONMENT_SETUP.md
    ├── SYSTEM_ARCHITECTURE.md
    ├── DATABASE_SCHEMA.md
    ├── API_CONTRACTS.md
    ├── ENGINEERING_CALCULATION_POLICY.md
    ├── KNOWN_LIMITATIONS.md
    ├── PRODUCT_REQUIREMENTS.md
    ├── AGENT_RESPONSIBILITIES.md
    ├── IMPLEMENTATION_ROADMAP.md
    ├── PARALLEL_COORDINATION_PLAN.md
    └── HANDOVER_CHECKLIST.md
```
