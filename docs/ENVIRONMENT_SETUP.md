# CivilAI — Environment Setup & Installation Guide

This guide is completely **portable** (no machine-specific paths). It works on **Windows 10/11**, **macOS**, and **Linux**.

---

## 1. Software the Receiving Person Must Install Manually

| Software | Version | Required? | Free / Licensed | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Git** | 2.40+ | **Required** | Free / OSS | Clone repository |
| **Python** | **3.12 (recommended)** or 3.13 (64-bit) | **Required** | Free / OSS | FastAPI backend, `IfcOpenShell`, `GeoPandas`, `OR-Tools`, `NumPy`/`SciPy` *(use 3.12 if you later plan to run `OpenSeesPy`)* |
| **Node.js + npm** | **Node 20 LTS+** (tested on `24.18.0`) | **Required** | Free / OSS | React + TypeScript + Vite + Three.js + `web-ifc` frontend |
| **Docker Desktop / Engine** *(Option A)* | Compose v2+ | **Choose A or B** | Free for personal/small business *(check Docker license terms for large orgs)* | Runs `postgis/postgis:16-3.4` cleanly via `docker-compose.yml` |
| **Native PostgreSQL 16 + PostGIS 3.4** *(Option B)* | PostgreSQL 16.x + PostGIS 3.4.x | **Choose A or B** | Free / OSS | Lightweight alternative to Docker (saves RAM/disk) |
| **VC++ 2015–2022 x64 Redistributable** *(Windows only)* | Latest x64 | **Required on Windows** | Free (Microsoft) | Native C++ runtime needed by `ortools` |
| **Gemini API Key** *(optional)* | — | Optional | Paid / Free tier (Google AI Studio) | Enables live LLM inside AI Assistant (otherwise runs in `LOCAL_DEMONSTRATION_MODE`) |
| **COLMAP / OpenDroneMap** *(external GPU host)* | — | Post-MVP only | Free / OSS | Real photogrammetry reconstruction (not suited for integrated GPUs) |

---

## 2. Backend Dependency Groups (`services/api/pyproject.toml`)

Do **not** install everything blindly into global Python — always use `services/api/.venv`.

| Group | Packages | Notes |
| :--- | :--- | :--- |
| **default (core)** | `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `psycopg[binary]`, `python-multipart`, `pyjwt`, `argon2-cffi`, `pint`, `email-validator` | Core API, DB, auth, units |
| `bim` | `ifcopenshell` | Win/macOS/Linux wheels for Python 3.10–3.15 |
| `gis` | `geoalchemy2`, `shapely`, `pyproj`, `geopandas` (+ `pyogrio` GDAL) | Wheels bundle GEOS/PROJ/GDAL |
| `engineering` | `numpy`, `scipy`, `pandas` | 2D DSM solver, QTO tables, schedule validation |
| `scheduling` | `networkx`, `ortools` | CPM & CP-SAT solver |
| `reporting` | `openpyxl`, `jinja2`, `reportlab` | XLSX, HTML, and PDF exports (no GTK needed) |
| `dev` | `pytest`, `httpx`, `ruff` | Testing and linting |
| `mvp` | Convenience bundle of all groups above **except** `structural-fea` | Recommended local install |
| `structural-fea` | `openseespy` *(guarded: `python_version == '3.12'`)* | **Post-MVP only.** On Windows, `openseespywin` binds to `python312.dll` and fails on Python 3.13+. |

---

## 3. Step-by-Step Setup on a Second Computer

### Step 1: Clone & Create `.env`
```bash
git clone <REPO_URL> CivilAI
cd CivilAI
cp .env.example .env
```
Generate a real random secret key and update `CIVILAI_SECRET_KEY`, `POSTGRES_PASSWORD`, and `DATABASE_URL` in `.env`:
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```
*(Never commit `.env` — it is listed in `.gitignore`.)*

### Step 2: Start PostgreSQL 16 + PostGIS 3.4
- **Docker (recommended):**
  ```bash
  docker compose up -d db
  ```
- **Native PostgreSQL 16 + PostGIS 3.4:**  
  Create role `civilai`, database `civilai` owned by `civilai`, and run `CREATE EXTENSION IF NOT EXISTS postgis;` on `civilai`. Point `DATABASE_URL` in `.env` to it.
  - *Windows note:* If overlaying OSGeo PostGIS zip binaries onto EDB PostgreSQL 16, use **PostGIS `3.4.2`** (`postgis-bundle-pg16-3.4.2x64.zip`) rather than `3.7.0` (which had missing transitive `libcurl` DLLs), and do not enable `pgcrypto` (not needed; CivilAI uses Python UUIDv7 + Argon2).

### Step 3: Install Backend & Apply Database Migrations
```bash
cd services/api
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[mvp]"
alembic upgrade head
```

### Step 4: Install Frontend
```bash
cd apps/web
npm install      # On Windows PowerShell if ExecutionPolicy blocks npm.ps1, use: npm.cmd install
```
*(Offline `web-ifc` WASM assets are already bundled in `apps/web/public/wasm/`.)*

### Step 5: Verify Installed Libraries (Optional)
```bash
# From repo root, using venv python:
services/api/.venv/Scripts/python.exe scripts/verify_imports.py   # Windows
services/api/.venv/bin/python scripts/verify_imports.py           # macOS / Linux
```

---

## 4. Environment Variables Reference (`.env.example`)

| Variable | Default / Example | Purpose |
| :--- | :--- | :--- |
| `CIVILAI_SECRET_KEY` | `CHANGE_ME_...` | JWT signing key (generate random string) |
| `CIVILAI_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | CORS origins |
| `DATABASE_URL` | `postgresql+psycopg://civilai:CHANGE_ME@localhost:5432/civilai` | PostgreSQL + PostGIS connection URL |
| `CIVILAI_STORAGE_ROOT` | `./data/artifacts` | Artifact directory (relative paths resolve against repo root; absolute paths used as-is) |
| `CIVILAI_MAX_UPLOAD_MB` | `50` | Max upload size in MB |
| `VITE_API_BASE_URL` | `http://localhost:8000/api/v1` | Frontend API base URL |
| `CIVILAI_OPENSEES_WORKER_URL` | *(empty)* | Future isolated Python 3.12 FEA worker |
| `CIVILAI_PHOTOGRAMMETRY_WORKER_URL` | *(empty)* | Future external GPU photogrammetry worker |
| `CIVILAI_LLM_ENABLED` | `false` | Set `true` only when configuring a live LLM |
| `CIVILAI_LLM_PROVIDER` | *(empty)* | Set `gemini` to enable Google Gemini |
| `CIVILAI_LLM_MODEL` | `gemini-2.0-flash` | Gemini model ID |
| `CIVILAI_LLM_API_KEY` | *(empty)* | Optional Gemini API key (keep secret in `.env`) |

---

## 5. Verification, Startup & Shutdown Commands

```bash
# Backend checks (from services/api with .venv active)
ruff check app tests alembic
pytest -v

# Frontend checks (from apps/web)
npm run typecheck    # Windows PS alternative: npm.cmd run typecheck
npm run test
npm run build

# Start backend (http://127.0.0.1:8000/docs)
cd services/api
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Start frontend (http://localhost:5173)
cd apps/web
npm run dev          # Windows PS alternative: npm.cmd run dev

# Shutdown
# Ctrl+C in backend & frontend terminals, then:
docker compose down  # (Docker users)
```

*(Windows convenience scripts: `scripts/install.ps1`, `scripts/check-env.ps1`, `scripts/start-dev.ps1`, `scripts/stop-dev.ps1`.)*
