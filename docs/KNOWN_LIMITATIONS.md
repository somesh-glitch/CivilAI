# CivilAI — Known Limitations & Scope Boundaries

**Last Verified:** 2027-01-01  
Read this document before deploying, demonstrating, or relying on CivilAI outputs.

---

## 1. Engineering & Safety Limitations
- **Not a licensed engineer:** CivilAI is decision-support software. No report, IFC file, schedule, BOQ, or calculation output may be used for construction, permitting, fabrication, or procurement sign-off without independent review by a qualified civil/structural engineer.
- **No design code capacity checks:** `IS 456`, `IS 800`, `ACI 318`, `AISC 360`, and `Eurocode` member capacity checks, reinforcement detailing, shear stirrup checks, cracking, punching shear, and deflection limit checks are **not implemented** (HTTP `501`).
- **2D linear-elastic structural solver only:** The `NumPy`/`SciPy` DSM solver handles small-displacement 2D Euler-Bernoulli plane frames and beams under user-supplied unfactored loads. It does **not** perform P-Delta, buckling, Timoshenko shear deformation, seismic/dynamic modal analysis, or 3D torsional FEA.
- **No `OpenSeesPy` in Python 3.13 on Windows:** `openseespywin` links directly to `python312.dll` and fails on Python `3.13`/`3.14`. Deploy an isolated **Python `3.12` worker** (or Linux container) before enabling `structural-fea`.
- **No automatic market pricing or load assumptions:** Cost estimates require user-supplied unit rates (`UNPRICED` items are never filled with `$0`). Structural loads, concrete grades, setbacks, and CRS values are never silently invented.

## 2. Module-Specific Limitations
- **BIM (`bim`):**
  - Conceptual IFC4 generator produces framing geometry only (columns, beams, slabs, `IfcGrid`) — no foundations/footings, walls, windows/doors, stairs, MEP, or rebar.
  - Analytic bounding-box extraction covers `IfcExtrudedAreaSolid` with `IfcRectangleProfileDef`; arbitrary B-reps fall back to placement hash for change detection.
  - Opening the BIM tab on a fresh revision with no uploaded model triggers an expected `GET .../bim/model -> 404` handled gracefully in the UI.
- **GIS (`gis`):**
  - Vector imports only (`GeoJSON`, `GPKG`, zipped `Shapefile`, `KML`, `FlatGeobuf`).
  - `rasterio` is **not installed**; **terrain/DEM analysis**, **flood/hydraulic modelling**, **geotechnical suitability**, and live cadastral/seismic APIs are **`UNAVAILABLE`**.
  - Setback checks apply a single uniform `min_setback_m` (no differential front/side/rear setbacks or easements).
- **QTO & Cost (`qto_cost`):**
  - Indicative internal estimates only — not contractor quotations or certified BOQs.
  - Missing quantities/materials are flagged rather than guessed (`concrete_volume` requires explicit concrete material metadata).
- **Scheduling & 4D (`schedule_4d`):**
  - Supports Finish-to-Start (`FS`) dependencies with non-negative integer `lag_days` only (`SS`/`FF`/`SF` and negative lead times are rejected with HTTP `400`).
  - `WORKING_DAYS_MON_FRI` skips weekends only (no public holiday calendars).
  - **Direct Oracle Primavera P6 integration is NOT implemented or tested.** `.xer` export is intentionally omitted; `p6_xml_draft` is marked *untested in Oracle Primavera P6*.
- **AI Assistant (`ai_assistant`):**
  - Without `CIVILAI_LLM_ENABLED=true` and a valid `CIVILAI_LLM_API_KEY`, the assistant runs in **`LOCAL_DEMONSTRATION_MODE`** (deterministic keyword/tool routing; no live LLM calls).
  - Live Gemini integration was tested via `httpx.MockTransport` only, not against a live remote API key.
  - No building-code PDF RAG is configured yet.
- **Photogrammetry (`photogrammetry`):**
  - Returns honest HTTP `501 INTEGRATION_NOT_CONFIGURED`. Real SfM/MVS reconstruction (COLMAP/OpenDroneMap) requires an external GPU worker.
- **Reporting (`reporting`):**
  - Inline PDF tables cap at 250 rows (full registers are always available in `XLSX`, `CSV`, and `JSON`).
- **Validation (`validation`):**
  - No standalone cross-project review queue page yet (review/approval UI lives inside Structural Stage 5 and API endpoints).
  - No external legal digital signature / eIDAS / DocuSign integration.
- **Coordination (`coordination`):**
  - No HTTP API yet for inviting/assigning `project_members` (currently seeded directly in DB when testing multi-user approval flows).
  - Full 3D mesh-to-mesh clash detection and BCF export are post-MVP.

## 3. Infrastructure & Packaging Limitations
- **Frontend chunk sizes:** Vite builds cleanly (`dist/`) with a non-blocking chunk size warning (`index-*.js` ~1.57 MB, `web-ifc-api-*.js` ~3.75 MB). Route-level code splitting is recommended for production.
- **No production hardening yet:** Local development uses HS256 JWT tokens stored in `sessionStorage` and permissive dev CORS. Production deployments require HTTPS, secret rotation, managed PostgreSQL backups, rate limiting, and audit review.
- **npm audit notices:** Initial `npm install` reported advisory notices; do not blindly run `npm audit fix --force` (may introduce breaking major updates). Triage advisories intentionally before production.
- **Starlette test warning:** `pytest` emits a non-blocking `StarletteDeprecationWarning` regarding `httpx` vs `httpx2` in `TestClient`.
- **Docker Compose not executed on source workstation:** `docker-compose.yml` was YAML-validated; Docker Engine was not installed on the original authoring machine, so verify container build/startup once Docker Desktop is available on the target machine.
