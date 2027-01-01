# CivilAI — Final Handover Checklist

**Handover Date:** 2027-01-01  
**Baseline Scope:** Complete CivilAI MVP (11 modules integrated, PostgreSQL 16 + PostGIS 3.4.2, offline `web-ifc` 3D viewer, sample demonstration data, tests & documentation).

---

## 1. Included Package Checklist

- [x] Full source code (`apps/web/`, `services/api/`, `packages/contracts/`, `scripts/`)
- [x] [`README.md`](../README.md) (overview, quick-start, startup/shutdown, tests)
- [x] [`docs/ENVIRONMENT_SETUP.md`](ENVIRONMENT_SETUP.md) (portable setup & manual prerequisites)
- [x] [`docs/USER_GUIDE.md`](USER_GUIDE.md) (non-specialist walkthrough)
- [x] [`docs/SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md) (portable architecture diagram & layout)
- [x] [`docs/KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) (honest scope limits & post-MVP gaps)
- [x] [`docs/ENGINEERING_CALCULATION_POLICY.md`](ENGINEERING_CALCULATION_POLICY.md)
- [x] [`.env.example`](../.env.example) (zero real secrets; relative `./data/artifacts` storage path)
- [x] Docker configuration (`docker-compose.yml`, `services/api/Dockerfile`, `apps/web/Dockerfile`, `infra/postgres/init.sql`)
- [x] Dependency manifests (`services/api/pyproject.toml`, `apps/web/package.json`, `apps/web/package-lock.json`)
- [x] Offline `web-ifc` WASM files (`apps/web/public/wasm/*.wasm`)
- [x] Database migrations (`bb1d9d2801ab` → `8e21c13dc1af` → `c4f1a9b8e201` → `d7a3c9e1f402` → `e3b8d2f6a910`, round-trip verified `upgrade → downgrade base → upgrade`)
- [x] Sample demonstration data (`samples/` — clearly marked `SYNTHETIC DEMONSTRATION DATA`)
- [x] Startup & shutdown scripts (`scripts/install.ps1`, `start-dev.ps1`, `stop-dev.ps1`, `start-db.ps1`, `stop-db.ps1`, `check-env.ps1`, `verify_imports.py`, `export_openapi.py`)
- [x] Test suites (`pytest` 163/163 passed, `vitest` 24/24 passed, `tsc --noEmit` 0 errors, `ruff` 0 errors, live browser E2E 9/9 passed)

## 2. Security & Cleanliness Audit

- [x] Secret scan across repository (excluding gitignored `.env` / `data/`): **0 secret/API key hits**
- [x] `.env`, `data/`, `.venv/`, `node_modules/`, `dist/` verified gitignored
- [x] Hard-coded machine paths removed from source code (`config.py`, `.env.example`, `App.test.tsx`, `SYSTEM_ARCHITECTURE.md`, `ENVIRONMENT_SETUP.md`)
- [x] Clean Git repository with all verified work committed (no uncommitted changes)
- [x] Clean clone verification test executed (all required manifests, migrations, samples, docs, and source files present)

## 3. Software the Receiving Person Must Install Manually

1. **Git** (`2.40+`)
2. **Python** (**`3.12` x64 recommended** for future `OpenSeesPy` compatibility, or **`3.13` x64**)
3. **Node.js `20 LTS+`** (with `npm`)
4. **Either** **Docker Desktop / Docker Engine (Compose v2+)** **or** **native PostgreSQL 16 + PostGIS 3.4**
5. **Windows only:** Microsoft **Visual C++ 2015–2022 x64 Redistributable** (required by `ortools`)
6. **Optional (only if enabling live AI):** Google **Gemini API key** added to local `.env`
7. **Post-MVP only (not needed for current MVP):** Isolated Python `3.12` worker for `OpenSeesPy`, external GPU host for COLMAP/OpenDroneMap, `rasterio` + DEM datasets for terrain/flood analysis.
