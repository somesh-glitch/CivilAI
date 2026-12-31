# CivilAI — Environment Setup & Verification Report

**Verification Date:** 2026-12-31  
**Workspace Path:** `d:\CivilAI`  
**Git Status:** Initialized (`git init`), `.gitignore` and `.env.example` created (no real secrets stored).  
**Environment Policy:** Dedicated Python virtual environment (`services/api/.venv`) isolated from global site-packages; **no licensed or system-level software was installed without permission**.

---

## 1. Inspected Computer Environment

### Hardware, OS, Ports & Disk Space
| Property | Verified Value | Status / Notes |
| :--- | :--- | :--- |
| **Operating System** | Microsoft Windows 11 (`NT 10.0.22631.0`, `AMD64`) | Verified |
| **CPU / RAM** | 12 logical processors / 15.63 GB RAM | Suitable for Stage 1–7 dev; tight for heavy SfM photogrammetry |
| **GPU** | Intel(R) Iris(R) Xe Graphics (1 GB reported) | Fine for WebGL / R3F; **not** suitable for local GPU photogrammetry |
| **Python (Global PATH)** | `Python 3.13.7` (`py -0p`: `3.14` default, `3.13`) | Python `3.12` is **not** installed |
| **Backend venv Python** | `Python 3.13.7` at `services/api/.venv\Scripts\python.exe` | Active isolated environment (`pip 26.3.1`) |
| **Node.js** | `v24.18.0` | Verified |
| **npm** | `npm.cmd 11.16.0` | Works; bare `npm` is blocked by default PowerShell ExecutionPolicy (`Undefined` / `Restricted` for `npm.ps1`) |
| **Git** | `git version 2.55.0.windows.2` | Ready; repo initialized at `d:\CivilAI\.git` |
| **Docker / Compose** | **NOT INSTALLED** | `docker-compose.yml` is ready for CI/optional container usage; local dev uses portable PostgreSQL 16 + PostGIS 3.4.2 on `D:` |
| **PostgreSQL + PostGIS (Local Portable)** | **PostgreSQL 16.16 + PostGIS 3.4.2** | Installed (no admin needed) at `D:\CivilAI\data\tools\pgsql`, cluster at `D:\CivilAI\data\pgdata`, running on `127.0.0.1:5432`. Note: `pgcrypto` DLL is incompatible after PostGIS 3.4.2 `libcrypto-3-x64.dll` overlay and is NOT needed (UUIDv7 + Argon2 run in Python). |
| **Alembic Migration** | `bb1d9d2801ab (initial_schema)` | **Applied** — all **29 CivilAI tables** + `alembic_version` + `spatial_ref_sys` (`31` total) + append-only triggers on `audit_events` & `approval_records`. |
| **VC++ 2015–2022 x64 Redistributable** | **Installed** (`v14.51.36247.00`) | Verified via registry; enables `ortools` native binaries |
| **Available Ports** | `5173`, `8000` **AVAILABLE**; `5432` used by local CivilAI PostgreSQL 16 | Verified |
| **Disk Free Space (After PostgreSQL + PostGIS)** | `C:` **26.88 GB** free (211.61 GB total) / `D:` **34.34 GB** free (263.67 GB total) | Temporary download zips removed after extraction |

---

## 2. Backend Dependency Verification Matrix (`services/api/pyproject.toml`)

Every installed package below was verified by `scripts/verify_imports.py` inside `services/api/.venv` (`Python 3.13.7`, Windows `AMD64`).

| Name | Group | Version | Installation Status | Compatibility Status | Test Result | Remaining Manual Requirement |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `fastapi` | `core` | `0.170.8` | Installed | Compatible (Py 3.13) | `PASS: FastAPI(FastAPI) ok` | None |
| `uvicorn` | `core` | `0.58.0` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `pydantic` | `core` | `2.14.4` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `pydantic-settings` | `core` | `2.16.4` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `sqlalchemy` | `core` | `2.1.10` | Installed | Compatible (Py 3.13) | `PASS: import ok` | Running PostgreSQL server for live queries |
| `alembic` | `core` | `1.20.1` | Installed | Compatible (Py 3.13) | `PASS: import ok` | Running PostgreSQL server for migrations |
| `psycopg` (+ `psycopg-binary`) | `core` | `3.3.11` | Installed | Compatible (Py 3.13) | `PASS: psycopg module loaded (3.3.11)` | Running PostgreSQL + PostGIS instance |
| `python-multipart` | `core` | `0.0.37` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `pyjwt` | `core` | `2.15.1` | Installed | Compatible (Py 3.13) | `PASS: JWT encode/decode ok` | Set real `CIVILAI_SECRET_KEY` in `.env` |
| `argon2-cffi` | `core` | `25.1.0` | Installed | Compatible (Py 3.13) | `PASS: Argon2 hash/verify ok` | None |
| `pint` | `core` | `0.26.2` | Installed | Compatible (Py 3.13) | `PASS: 6 m == 6000 mm` | None |
| `email-validator` | `core` | `2.4.0` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `ifcopenshell` | `bim` | `0.9.0.post1` | Installed | Compatible (Py 3.13 Win x64 wheel) | `PASS: IFC4 file created (IfcProject)` | None |
| `geoalchemy2` | `gis` | `0.21.0` | Installed | Compatible (Py 3.13) | `PASS: import ok` | PostGIS extension enabled on DB |
| `shapely` | `gis` | `2.2.0` | Installed | Compatible (Py 3.13, bundled GEOS) | `PASS: polygon area=50.0` | None |
| `pyproj` | `gis` | `3.8.0` | Installed | Compatible (Py 3.13, bundled PROJ) | `PASS: EPSG:4326->3857 transform ok` | None |
| `geopandas` | `gis` | `1.2.1` | Installed | Compatible (Py 3.13, `pyogrio 0.13.0`) | `PASS: GeoDataFrame rows=1` | None |
| `numpy` | `engineering` | `2.6.0` | Installed | Compatible (Py 3.13) | `PASS: sum=6.0` | None |
| `scipy` | `engineering` | `1.18.1` | Installed | Compatible (Py 3.13) | `PASS: linear solve ok` | None |
| `pandas` | `engineering` | `2.3.3` | Installed | Compatible (Py 3.13) | `PASS: BOQ sum=35.0` | None |
| `networkx` | `scheduling` | `3.7` | Installed | Compatible (Py 3.13) | `PASS: DAG check ok` | None |
| `ortools` | `scheduling` | `9.15.6755` | Installed | Compatible (Py 3.13 + VC++ Redist) | `PASS: CP-SAT ok (x=3)` | VC++ 2022 x64 Redistributable (already present) |
| `openpyxl` | `reporting` | `3.1.5` | Installed | Compatible (Py 3.13) | `PASS: Workbook ok` | None |
| `jinja2` | `reporting` | `3.1.6` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `reportlab` | `reporting` | `4.5.1` | Installed | Compatible (Py 3.13) | `PASS: PDF bytes=1360` | None |
| `pytest` | `dev` | `9.2.0` | Installed | Compatible (Py 3.13) | `PASS` (6/6 tests passed) | Note: Starlette warned `httpx` deprecation vs `httpx2` (non-blocking) |
| `httpx` | `dev` | `0.29.0` | Installed | Compatible (Py 3.13) | `PASS: import ok` | None |
| `ruff` | `dev` | `0.17.8` | Installed | Compatible (Py 3.13) | `PASS` (0 errors) | None |
| `openseespy` | `structural-fea` | — | **NOT INSTALLED** (by design) | **Incompatible with Py 3.13 on Windows** (`openseespywin` binds to `python312.dll`) | `NOT_INSTALLED` | Install **Python 3.12** + isolated worker venv in Stage 8 |

---

## 3. Frontend Dependency Verification Matrix (`apps/web/package.json`)

Installed via `npm.cmd install` (`241 packages added`). Verified with `tsc --noEmit`, `vitest run`, `vite build`, and Node smoke checks.

| Name | Type | Version | Installation Status | Compatibility Status | Test Result | Remaining Manual Requirement |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `react` | dep | `19.3.1` | Installed | Compatible (R3F v9 / drei v10) | `PASS` (Vitest + build) | None |
| `react-dom` | dep | `19.3.1` | Installed | Compatible | `PASS` (Vitest + build) | None |
| `three` | dep | `0.176.0` | Installed | Compatible | `PASS: THREE.REVISION=176` | None |
| `@react-three/fiber` | dep | `9.8.2` | Installed | Compatible (`react >=19 <19.4`) | `PASS` (peer check + build) | Interactive WebGL test in Stage 2 |
| `@react-three/drei` | dep | `10.7.9` | Installed | Compatible (`react ^19`, `r3f ^9`) | `PASS` (peer check + build) | Interactive WebGL test in Stage 2 |
| `web-ifc` | dep | `0.0.81` | Installed | Compatible (`web-ifc.wasm` present) | `PASS: IfcAPI loaded=true` | Configure WASM static copy/serving in Stage 2 |
| `@tanstack/react-query` | dep | `5.109.0` | Installed | Compatible | `PASS` (Vitest + build) | None |
| `zustand` | dep | `5.1.1` | Installed | Compatible | `PASS` (installed) | None |
| `lucide-react` | dep | `0.503.0` | Installed | Compatible | `PASS` (Vitest + build) | None |
| `typescript` | dev | `5.9.3` | Installed | Compatible | `PASS: tsc --noEmit (0 errors)` | None |
| `vite` | dev | `6.4.6` | Installed | Compatible | `PASS: dist built in 3.18s` | Review `esbuild` `allowScripts` notice if desired |
| `@vitejs/plugin-react` | dev | `4.7.0` | Installed | Compatible | `PASS` (build) | None |
| `tailwindcss` | dev | `4.3.5` | Installed | Compatible | `PASS` (CSS 16.96 kB) | None |
| `@tailwindcss/vite` | dev | `4.3.5` | Installed | Compatible | `PASS` (build) | None |
| `vitest` | dev | `3.2.7` | Installed | Compatible | `PASS: 1 passed (1)` | None |
| `@testing-library/react` | dev | `16.3.3` | Installed | Compatible | `PASS` (Vitest) | None |
| `@testing-library/jest-dom` | dev | `6.9.1` | Installed | Compatible | `PASS` (Vitest) | None |
| `jsdom` | dev | `26.1.0` | Installed | Compatible | `PASS` (Vitest) | None |
| `@types/react` / `@types/react-dom` / `@types/three` | dev | `19.3.4` / `19.3.0` / `0.176.0` | Installed | Compatible | `PASS` (`tsc`) | None |

> [!NOTE]
> `npm.cmd install` reported `5 vulnerabilities (1 moderate, 2 high, 2 critical)` and an `npm warn allow-scripts` notice for `esbuild@0.25.12`. Do **not** blindly run `npm audit fix --force` (which can introduce breaking major updates); triage advisories in a dedicated dependency security pass once Stage 2 stabilizes.

---

## 4. System-Level Dependencies (Cannot Be Installed via pip / npm)

| Dependency | Purpose | Status on This Machine | Free / Licensed | Action Required |
| :--- | :--- | :--- | :--- | :--- |
| **PostgreSQL 16 + PostGIS 3.4** *(portable local install OR Docker)* | Persistent database + spatial geometry engine | **Installed & Verified** (portable `16.16` + PostGIS `3.4.2` at `D:\CivilAI\data\tools\pgsql`) | Free / Open Source | Use `scripts\start-db.ps1` / `scripts\stop-db.ps1` (Docker Desktop optional for CI/containers) |
| **Docker Desktop (WSL2 backend)** | Runs `postgis/postgis:16-3.4` container defined in `docker-compose.yml` | **Not installed** | Free for personal/small business (license terms apply for large orgs) | Optional if installing native PostgreSQL+PostGIS |
| **Python 3.12 (x64)** | Required solely for Windows `openseespy` isolated FEA worker (`python312.dll`) | **Not installed** | Free / Open Source | Needed before Stage 8 (`structural-fea` group) |
| **VC++ 2015–2022 x64 Redistributable** | Native runtime for `ortools` and C++ wheels | **Installed** (`v14.51.36247.00`) | Free (Microsoft) | None |
| **COLMAP / OpenDroneMap (Optional GPU host)** | Real photogrammetry 3D reconstruction | **Not installed** | Free / Open Source | Post-MVP only — run on external GPU machine/cloud worker (local Intel Iris Xe is unsuitable) |
| **Playwright Chromium browser** | E2E browser testing (Stage 7) | **Not installed** | Free / Open Source | Install via `npx.cmd playwright install chromium` in Stage 7 |

---

## 5. Configuration & Scripts Created

- [`.env.example`](file:///d:/CivilAI/.env.example) — Safe configuration template with placeholder credentials only (copy to `.env` for local overrides; `.env` is gitignored).
- [`docker-compose.yml`](file:///d:/CivilAI/docker-compose.yml) — Configures `postgis/postgis:16-3.4` (`db` service on port `5432`) plus optional `--profile app` containers (`api`, `web`).
- [`infra/postgres/init.sql`](file:///d:/CivilAI/infra/postgres/init.sql) — Enables `postgis` and `pgcrypto` extensions on first container start.
- [`services/api/pyproject.toml`](file:///d:/CivilAI/services/api/pyproject.toml) — Core + grouped optional deps (`bim`, `gis`, `engineering`, `scheduling`, `reporting`, `structural-fea`, `dev`, `mvp`).
- [`apps/web/package.json`](file:///d:/CivilAI/apps/web/package.json) — React 19, R3F v9, Three.js, `web-ifc`, Tailwind v4, TanStack Query, Zustand, Vitest.
- [`scripts/install.ps1`](file:///d:/CivilAI/scripts/install.ps1) — Idempotent environment install script.
- [`scripts/check-env.ps1`](file:///d:/CivilAI/scripts/check-env.ps1) — Read-only OS/tool/port/disk check.
- [`scripts/start-dev.ps1`](file:///d:/CivilAI/scripts/start-dev.ps1) — Launches DB container (if Docker is available), FastAPI (`:8000`), and Vite (`:5173`).
- [`scripts/verify_imports.py`](file:///d:/CivilAI/scripts/verify_imports.py) — Reproducible import + smoke test audit script.

---

## 6. Exact Commands to Start & Verify the Development Environment

### A. One-Time Local `.env` Creation (No Real Secrets Committed)
```powershell
Copy-Item d:\CivilAI\.env.example d:\CivilAI\.env
# Generate a local secret key:
d:\CivilAI\services\api\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

### B. Start / Stop Local Portable PostgreSQL 16 + PostGIS 3.4.2
```powershell
# Start DB on 127.0.0.1:5432
powershell -ExecutionPolicy Bypass -File d:\CivilAI\scripts\start-db.ps1

# Stop DB cleanly
powershell -ExecutionPolicy Bypass -File d:\CivilAI\scripts\stop-db.ps1

# Run / check Alembic migrations
cd d:\CivilAI\services\api
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe upgrade head
```
*(Alternatively, if Docker Desktop is installed later, run `docker compose up -d db`.)*

### C. Start Backend & Frontend (Two Terminals)
```powershell
# Terminal 1 — FastAPI backend (http://localhost:8000/docs)
cd d:\CivilAI\services\api
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — React + Vite frontend (http://localhost:5173)
cd d:\CivilAI\apps\web
npm.cmd run dev
```
*(Or launch both at once: `powershell -ExecutionPolicy Bypass -File d:\CivilAI\scripts\start-dev.ps1`)*

### D. Verification Commands
```powershell
# Import & engineering smoke tests
d:\CivilAI\services\api\.venv\Scripts\python.exe d:\CivilAI\scripts\verify_imports.py

# Backend lint & tests
cd d:\CivilAI\services\api
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\pytest.exe -v

# Frontend typecheck, unit tests & production build
cd d:\CivilAI\apps\web
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build
```

> [!IMPORTANT]
> **Verified Live Status:** PostgreSQL `16.16` + PostGIS `3.4.2` is installed, migrated (`bb1d9d2801ab`, 29 CivilAI tables + append-only triggers), and verified via `pytest -v` (**9 passed**, including live PostGIS `ST_Area`/`ST_Transform`, Auth/JWT/RBAC, Projects/Revisions lineage & diff, and DB trigger tamper protection). Local `.env` already exists with generated random secrets (gitignored). Do **not** commit `.env` or `data/`.
