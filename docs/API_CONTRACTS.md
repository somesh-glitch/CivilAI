# CivilAI — API Contracts

**Document Version:** 0.1.0-draft  
**Base URL:** `/api/v1`  
**Contract Source of Truth:** FastAPI OpenAPI 3.1 schema exported to `packages/contracts/openapi.json`  
**Serialization:** JSON (UTF-8), ISO-8601 UTC timestamps, UUIDv7 strings

> [!NOTE]
> These contracts specify the planned REST API across all 10 modules. Endpoints tagged `PLANNED-INTEGRATION` MUST return HTTP `501 Not Implemented` with an honest `INTEGRATION_NOT_CONFIGURED` envelope — never fabricated results.

---

## 1. Global Conventions

### Required & Standard Headers
- `Authorization: Bearer <jwt>` — required on all endpoints except `/api/v1/health` and `/api/v1/auth/login`.
- `X-Correlation-ID: <uuid>` — echoed back on every response (generated server-side if omitted).
- `Idempotency-Key: <string>` — supported on POST endpoints triggering uploads, calculations, or exports.

### Standard Success Envelope (Engineering Calculations)
Every endpoint that executes or retrieves an engineering calculation returns a `CalculationEnvelope`:

```json
{
  "calc_run_id": "0194f2a1-7b3c-7d10-8000-000000000042",
  "project_id": "0194f2a0-1000-7000-8000-000000000001",
  "revision_id": "0194f2a0-2000-7000-8000-000000000002",
  "module": "structural",
  "method_name": "simply_supported_beam_euler_bernoulli_2d",
  "method_version": "1.0.0",
  "standard_ref": null,
  "software_engine": "scipy==1.x.y;pint==0.x.y",
  "inputs": {
    "span": { "value": 6.0, "unit": "m", "source": "USER_MANUAL_INPUT", "verified_by_user": true },
    "uniform_load": { "value": 15.0, "unit": "kN/m", "source": "USER_MANUAL_INPUT", "verified_by_user": true }
  },
  "outputs": {
    "reaction_left": { "value": 45.0, "unit": "kN", "formula_note": "w*L/2" },
    "reaction_right": { "value": 45.0, "unit": "kN", "formula_note": "w*L/2" },
    "max_shear": { "value": 45.0, "unit": "kN", "formula_note": "w*L/2" },
    "max_moment": { "value": 67.5, "unit": "kN*m", "formula_note": "w*L^2/8" }
  },
  "assumptions": [
    "Linear-elastic, homogeneous, prismatic 1D beam under static loading",
    "Ideal pinned-roller boundary conditions; self-weight excluded unless added to uniform_load"
  ],
  "limitations": [
    "Does NOT perform concrete/steel code capacity design, cracking, shear stirrup, or deflection limit checks"
  ],
  "warnings": [
    { "code": "REVIEW_REQUIRED", "message": "Safety-critical output requires review by a licensed structural engineer." }
  ],
  "inputs_hash": "e3b0c44298fc1c149afbf4c8996fb924...",
  "is_safety_critical": true,
  "is_synthetic_demo": false,
  "validation_status": "ENGINEER_REVIEW_REQUIRED",
  "stale_reason": null,
  "linked_element_ids": ["0194f2a1-0000-7000-8000-000000000105"],
  "executed_by": "0194f299-0000-7000-8000-000000000009",
  "executed_at": "2026-12-31T12:00:00Z",
  "latest_approval": null
}
```
*(Numeric example above is strictly an illustration of the JSON schema format for a textbook `w*L/2` & `w*L^2/8` contract — not a live project calculation.)*

### Standard Error Envelope
```json
{
  "error_code": "MISSING_REQUIRED_INPUTS",
  "message": "Cannot execute calculation: required engineering inputs are missing.",
  "details": {
    "missing_fields": ["uniform_load", "support_type"]
  },
  "correlation_id": "0194f2a1-aaaa-7000-8000-0000000000ff",
  "recoverable": true
}
```

### Standard HTTP Status Codes
- `200 OK` / `201 Created` — success
- `400 Bad Request` — malformed payload, invalid geometry/CRS, unit dimension mismatch
- `401 Unauthorized` — missing/invalid auth token
- `403 Forbidden` — RBAC violation (e.g., `OWNER` attempting to approve safety-critical run)
- `404 Not Found` — unknown resource or cross-project mismatch
- `409 Conflict` — approving stale/failed calc, modifying locked revision, duplicate `project_code`
- `422 Unprocessable Entity` — missing required fields / Pydantic validation failure
- `501 Not Implemented` — `INTEGRATION_NOT_CONFIGURED` (OpenSeesPy worker, photogrammetry pipeline, LLM provider)

---

## 2. Endpoint Reference by Module

### 2.0 Health & Auth (`core`)
| Method | Path | Tier | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | `MVP-REAL` | Liveness + dependency availability (`db`, `postgis`, `storage`, `opensees_worker`, `photogrammetry_worker`, `llm_provider`). |
| `POST` | `/auth/login` | `MVP-REAL` | Authenticates user, returns JWT + role profile. |
| `GET` | `/auth/me` | `MVP-REAL` | Returns current user, role, and `license_ref`. |

### 2.1 Projects, Revisions & Elements (`projects`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/projects` | `MVP-REAL` | Any | List accessible projects. |
| `POST` | `/projects` | `MVP-REAL` | `OWNER`, `COORDINATOR` | Create project + initial `rev_number = 1`. |
| `GET` | `/projects/{project_id}` | `MVP-REAL` | Member | Project details + active revision summary. |
| `GET` | `/projects/{project_id}/revisions` | `MVP-REAL` | Member | Revision lineage list. |
| `POST` | `/projects/{project_id}/revisions` | `MVP-REAL` | `OWNER`, `COORDINATOR`, `ENGINEER` | Create new draft revision from `parent_revision_id`. |
| `GET` | `/projects/{project_id}/revisions/{rev_a}/diff/{rev_b}` | `MVP-REAL` | Member | Element-level `ADDED/MODIFIED/REMOVED` diff + impacted downstream items. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/elements` | `MVP-REAL` | Member | Paginated elements filterable by `category`, `storey_name`, `change_type`. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/elements/{element_id}` | `MVP-REAL` | Member | Full cross-module element dossier (BIM props, QTO lines, linked tasks, issues, calc runs). |

### 2.2 BIM Generation & Inspection (`bim`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/bim/upload` | `MVP-REAL` | `OWNER`, `COORDINATOR`, `ENGINEER` | Multipart upload of `.ifc` file; validates & parses via `IfcOpenShell`, maps `GlobalId` ↔ `element_id`. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/bim/generate-concept` | `MVP-REAL` | `OWNER`, `COORDINATOR`, `ENGINEER` | Generates conceptual RC commercial building IFC4 from **explicit user dimensions/bays/storeys** (rejects missing fields with `422`), tagged `PARAMETRIC_GENERATOR_UNVERIFIED`. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/bim/model` | `MVP-REAL` | Member | Model metadata, units, spatial tree, warnings. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/bim/artifact` | `MVP-REAL` | Member | Streams raw IFC binary for `web-ifc` 3D viewer. |

### 2.3 GIS & Site Intelligence (`gis`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/gis/parcels/upload` | `MVP-REAL` | `COORDINATOR`, `ENGINEER`, `OWNER` | Upload parcel GeoJSON + explicit `source_epsg` + `projected_epsg`. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/gis/footprints/check` | `MVP-REAL` | `COORDINATOR`, `ENGINEER`, `OWNER` | Runs `Shapely`/`PyProj` containment & setback check against user-supplied setback rules. Returns `CalculationEnvelope`. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/gis/features` | `MVP-REAL` | Member | GeoJSON `FeatureCollection` (WGS84 display + metric properties). |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/gis/external-hazards` | `PLANNED-INTEGRATION` | — | Returns `501 INTEGRATION_NOT_CONFIGURED` (future seismic/flood/soil APIs). |

### 2.4 Structural Analysis & Design (`structural`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/structural/checks/beam-2d` | `MVP-REAL` | `ENGINEER`, `COORDINATOR` (or `OWNER` as draft) | Unit-checked (`Pint`) determinate 2D beam equilibrium check (`NumPy`/`SciPy`). Returns `CalculationEnvelope` (`is_safety_critical=true`, `ENGINEER_REVIEW_REQUIRED`). |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/structural/checks/tributary-loads` | `MVP-REAL` | `ENGINEER`, `COORDINATOR` | Compiles gravity tributary loads strictly from explicit user-supplied dead/live/SDL inputs. Returns `CalculationEnvelope`. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/structural/runs` | `MVP-REAL` | Member | Lists structural `calc_runs` with validation status. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/structural/opensees/analyze` | `PLANNED-INTEGRATION` | — | Returns `501 INTEGRATION_NOT_CONFIGURED` until Python 3.12 `OpenSeesPy` worker is deployed & benchmarked. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/structural/code-design` | `PLANNED-INTEGRATION` | — | Returns `501 INTEGRATION_NOT_CONFIGURED` (requires licensed engineer-verified code module). |

### 2.5 Photogrammetry & 3D Reconstruction (`photogrammetry`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/photogrammetry/datasets` | `MVP-SCAFFOLD` | `COORDINATOR`, `OWNER` | Upload manifest/image metadata batch; extracts EXIF/GPS if present. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/photogrammetry/datasets/{dataset_id}/mesh` | `MVP-SCAFFOLD` | `COORDINATOR`, `OWNER` | Upload user-supplied `.glb`/`.ply` mesh for viewer preview (`EXTERNAL_SOURCE_UNVERIFIED`). |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/photogrammetry/datasets/{dataset_id}/reconstruct` | `PLANNED-INTEGRATION` | — | Returns `501 INTEGRATION_NOT_CONFIGURED` (requires external GPU/ODM/COLMAP worker). |

### 2.6 QTO & Cost Estimation (`qto_cost`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/qto/extract` | `MVP-REAL` | `ESTIMATOR`, `COORDINATOR`, `OWNER` | Extracts quantities via `IfcOpenShell`/`Pandas`/`Pint`, tagging `IFC_QTO_PSET` vs `GEOMETRY_DERIVED`. |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/qto/snapshots/{snapshot_id}` | `MVP-REAL` | Member | Paginated QTO lines + rollup by category/storey. |
| `POST` | `/projects/{project_id}/cost-catalogs` | `MVP-REAL` | `ESTIMATOR`, `OWNER` | Create user-supplied unit-rate catalog (currency, source, effective date required). |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/cost-estimates` | `MVP-REAL` | `ESTIMATOR`, `OWNER` | Computes BOQ cost estimate; flags unmatched items `UNPRICED`. Returns `CalculationEnvelope`. |
| `GET` | `/projects/{project_id}/cost-estimates/{est_a}/diff/{est_b}` | `MVP-REAL` | Member | Revision cost & quantity delta breakdown. |

### 2.7 Construction Scheduling & 4D BIM (`schedule_4d`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/schedules` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Create schedule version with start date & calendar. |
| `POST` | `/schedules/{schedule_id}/tasks` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Add/update WBS task. |
| `POST` | `/schedules/{schedule_id}/dependencies` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Add dependency edge; `NetworkX` rejects cycles with exact path (`400`). |
| `POST` | `/schedules/{schedule_id}/compute-cpm` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Runs deterministic CPM pass; returns `CalculationEnvelope` + critical path. |
| `POST` | `/schedules/{schedule_id}/optimize-resources` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Runs `OR-Tools` CP-SAT solver; returns feasible schedule or `INFEASIBLE`. |
| `PUT` | `/schedules/{schedule_id}/tasks/{task_id}/elements` | `MVP-REAL` | `COORDINATOR`, `OWNER` | Replace/add linked `element_id`s for 4D mapping. |
| `GET` | `/schedules/{schedule_id}/timeline-state?date=YYYY-MM-DD` | `MVP-REAL` | Member | Returns `{element_id: "NOT_STARTED" | "IN_PROGRESS" | "COMPLETED"}`. |

### 2.8 AI Engineering Assistant (`ai_assistant`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/assistant/query` | `MVP-SCAFFOLD` | Member | Deterministic grounded lookup with exact ID citations and strict refusal when inputs/reviews are missing. |
| `GET` | `/assistant/capabilities` | `MVP-SCAFFOLD` | Member | Reports `mode: "DETERMINISTIC_READ_ONLY"`, `external_llm_configured: false`. |

### 2.9 Coordination (`coordination`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/projects/{project_id}/revisions/{revision_id}/staleness` | `MVP-REAL` | Member | Lists all `STALE_SUPERSEDED` downstream records + causal revision triggers. |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/checks/aabb-overlaps` | `MVP-REAL` | `COORDINATOR`, `ENGINEER` | Bounding-box overlap check (`CANDIDATE_CHECK_NOT_FULL_CLASH`). |
| `GET` | `/projects/{project_id}/issues` | `MVP-REAL` | Member | List issues/RFIs filterable by status, severity, category, `element_id`. |
| `POST` | `/projects/{project_id}/issues` | `MVP-REAL` | Member (non-Viewer) | Create issue/RFI linked to `element_id`s / `calc_run_id`. |
| `PATCH` | `/projects/{project_id}/issues/{issue_id}` | `MVP-REAL` | Assigned/Coordinator/Engineer | Transition issue status or update resolution note. |

### 2.10 Validation, Approval & Audit (`validation`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/projects/{project_id}/calc-runs/{calc_run_id}` | `MVP-REAL` | Member | Full `CalculationEnvelope` + approval history. |
| `GET` | `/projects/{project_id}/review-queue` | `MVP-REAL` | `ENGINEER`, `OWNER`, `COORDINATOR` | Lists all `ENGINEER_REVIEW_REQUIRED` runs. |
| `POST` | `/projects/{project_id}/calc-runs/{calc_run_id}/decisions` | `MVP-REAL` | **`ENGINEER` only** (for safety-critical) | Records `APPROVED_BY_ENGINEER` or `REJECTED_BY_ENGINEER` with rationale & matching `reviewed_inputs_hash`. |
| `GET` | `/projects/{project_id}/audit-events` | `MVP-REAL` | Member (`OWNER`, `ENGINEER`, `COORDINATOR`) | Paginated append-only audit log. |

### 2.11 Reporting & Document Export (`reporting`)
| Method | Path | Tier | Roles | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/projects/{project_id}/revisions/{revision_id}/reports` | `MVP-REAL` | Member (non-Viewer) | Generates deterministic JSON/CSV/XLSX/HTML/PDF snapshot with mandatory status banners & watermarks. |
| `GET` | `/projects/{project_id}/reports/{report_id}/download` | `MVP-REAL` | Member | Downloads immutable artifact with `X-Content-SHA256` header. |
