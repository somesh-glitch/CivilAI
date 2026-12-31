# CivilAI — Database Schema Design

**Document Version:** 0.1.0-draft  
**Target Engine:** PostgreSQL 16+ with PostGIS 3.4+  
**ORM / Migrations:** SQLAlchemy 2.0 + GeoAlchemy2 + Alembic

> [!NOTE]
> All primary keys use **UUIDv7** (time-ordered, globally unique). All timestamps are `TIMESTAMPTZ` stored in UTC. All physical quantities stored in JSON/numeric fields carry explicit unit codes (SI normalized internally). Spatial columns use explicit SRIDs.

---

## 1. Core Entity Relationship Overview

```mermaid
erDiagram
    users ||--o{ project_members : "has"
    projects ||--o{ project_members : "grants"
    projects ||--o{ project_revisions : "versions"
    projects ||--o{ elements : "owns"
    project_revisions ||--o{ element_versions : "snapshots"
    elements ||--o{ element_versions : "evolves"
    elements ||--o{ element_external_refs : "maps"
    project_revisions ||--o{ artifacts : "attaches"
    project_revisions ||--o{ gis_parcels : "defines"
    project_revisions ||--o{ calc_runs : "executes"
    calc_runs ||--o{ approval_records : "reviewed_by"
    project_revisions ||--o{ qto_snapshots : "extracts"
    qto_snapshots ||--o{ qto_lines : "contains"
    elements ||--o{ qto_lines : "quantified"
    cost_catalogs ||--o{ cost_catalog_items : "lists"
    qto_snapshots ||--o{ cost_estimates : "prices"
    projects ||--o{ schedule_versions : "plans"
    schedule_versions ||--o{ schedule_tasks : "contains"
    schedule_tasks ||--o{ schedule_dependencies : "precedes"
    schedule_tasks ||--o{ schedule_task_elements : "builds"
    elements ||--o{ schedule_task_elements : "linked_to"
    projects ||--o{ issues : "tracks"
    projects ||--o{ reports : "exports"
    projects ||--o{ audit_events : "logs"
```

---

## 2. Enumerations (Canonical PostgreSQL Enums / Check Constraints)

- `user_role`: `OWNER`, `ENGINEER`, `COORDINATOR`, `ESTIMATOR`, `VIEWER`
- `revision_status`: `DRAFT`, `IN_REVIEW`, `APPROVED`, `SUPERSEDED`, `REJECTED`
- `element_change_type`: `ADDED`, `MODIFIED`, `REMOVED`, `UNCHANGED`
- `validation_status`:
  - `NOT_RUN`
  - `DRAFT_COMPUTED`
  - `VERIFICATION_FAILED`
  - `ENGINEER_REVIEW_REQUIRED`
  - `APPROVED_BY_ENGINEER`
  - `REJECTED_BY_ENGINEER`
  - `STALE_SUPERSEDED`
- `data_origin`: `USER_UPLOAD`, `USER_MANUAL_INPUT`, `PARAMETRIC_GENERATOR_UNVERIFIED`, `SYNTHETIC_DEMO`, `EXTERNAL_INTEGRATION`
- `qto_source`: `IFC_QTO_PSET`, `GEOMETRY_DERIVED`, `MANUAL_OVERRIDE`
- `issue_status`: `OPEN`, `IN_REVIEW`, `RESOLVED`, `CLOSED`
- `issue_severity`: `INFO`, `WARNING`, `CRITICAL`
- `module_name`: `projects`, `bim`, `gis`, `structural`, `photogrammetry`, `qto_cost`, `schedule_4d`, `ai_assistant`, `coordination`, `validation`, `reporting`

---

## 3. Table Specifications

### 3.1 Identity, Projects & Revisions

#### `users`
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | User UUIDv7 |
| `email` | `TEXT` | UNIQUE, NOT NULL | Login email |
| `full_name` | `TEXT` | NOT NULL | Display name |
| `password_hash` | `TEXT` | NOT NULL | Argon2/bcrypt hash |
| `global_role` | `user_role` | NOT NULL | Default system role |
| `license_ref` | `TEXT` | NULL | Optional PE/SE/Chartered Engineer registration string |
| `jurisdiction` | `TEXT` | NULL | Licensing jurisdiction (e.g., state/country board) |
| `is_active` | `BOOLEAN` | NOT NULL DEFAULT TRUE | Account enabled flag |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | UTC creation timestamp |

#### `projects`
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `project_id` |
| `project_code` | `TEXT` | UNIQUE, NOT NULL | Human code (e.g., `CIV-COM-0001`) |
| `name` | `TEXT` | NOT NULL | Project name |
| `building_type` | `TEXT` | NOT NULL | Pilot: `COMMERCIAL_BUILDING` |
| `description` | `TEXT` | NULL | Scope summary |
| `design_code_ref` | `TEXT` | NULL | Explicit user-selected code (e.g., `IS_456_2000`, `ACI_318_19`); never silently assumed |
| `site_crs_epsg` | `INTEGER` | NULL | Projected metric CRS EPSG code chosen for site calculations |
| `default_currency` | `CHAR(3)` | NULL | ISO-4217 currency (e.g., `USD`, `INR`, `EUR`) — user-supplied |
| `is_synthetic_demo` | `BOOLEAN` | NOT NULL DEFAULT FALSE | Triggers permanent watermark & warning banner |
| `created_by` | `UUID` | FK `users(id)` | Creator |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | UTC |
| `archived_at` | `TIMESTAMPTZ` | NULL | Soft archive only (never hard delete engineering history) |

#### `project_members`
- PK `(project_id, user_id)`, `role user_role NOT NULL`, `assigned_at TIMESTAMPTZ NOT NULL`.

#### `project_revisions`
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `revision_id` |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Owning project |
| `rev_number` | `INTEGER` | NOT NULL | Monotonic per project (`UNIQUE(project_id, rev_number)`) |
| `parent_revision_id` | `UUID` | FK `project_revisions(id)`, NULL | Lineage pointer |
| `label` | `TEXT` | NOT NULL | e.g., `Rev 1 - Initial IFC Upload` |
| `change_summary` | `TEXT` | NULL | Summary of changes |
| `status` | `revision_status` | NOT NULL DEFAULT `DRAFT` | Lifecycle status |
| `is_locked` | `BOOLEAN` | NOT NULL DEFAULT FALSE | Immutable once locked/published |
| `created_by` | `UUID` | FK `users(id)` | Author |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | UTC |

#### `artifacts`
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `artifact_id` |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Project scope |
| `revision_id` | `UUID` | FK `project_revisions(id)`, NULL | Associated revision |
| `module` | `module_name` | NOT NULL | Originating module |
| `kind` | `TEXT` | NOT NULL | `IFC`, `GEOJSON`, `GLB`, `PLY`, `PHOTO_BATCH_MANIFEST`, `CSV`, `XLSX`, `PDF`, `HTML`, `JSON` |
| `original_filename` | `TEXT` | NOT NULL | Sanitized user filename (display only) |
| `storage_key` | `TEXT` | UNIQUE, NOT NULL | Safe internal storage key (`{artifact_id}.{ext}`) |
| `mime_type` | `TEXT` | NOT NULL | Verified MIME type |
| `size_bytes` | `BIGINT` | NOT NULL | Byte length |
| `sha256` | `CHAR(64)` | NOT NULL | Integrity checksum |
| `data_origin` | `data_origin` | NOT NULL | Provenance tag |
| `uploaded_by` | `UUID` | FK `users(id)` | Actor |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | UTC |

---

### 3.2 Shared Element Registry & BIM Module (`bim`)

#### `elements` (Persistent Identity Across Revisions)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `element_id` |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Owning project |
| `ifc_class` | `TEXT` | NOT NULL | e.g., `IfcColumn`, `IfcBeam`, `IfcSlab`, `IfcWall`, `IfcFooting` |
| `category` | `TEXT` | NOT NULL | Normalized CivilAI category (`COLUMN`, `BEAM`, `SLAB`, `WALL`, `FOOTING`, etc.) |
| `created_in_revision_id` | `UUID` | FK `project_revisions(id)` | First appearance |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | UTC |

#### `element_external_refs`
- `id UUID PK`
- `project_id UUID FK`, `element_id UUID FK`
- `system TEXT NOT NULL` (`IFC_GLOBAL_ID`, `GIS_FEATURE_ID`, `REVIT_UNIQUE_ID`, `USER_TAG`)
- `external_key TEXT NOT NULL`
- `UNIQUE (project_id, system, external_key)` — guarantees strict 1:1 IFC `GlobalId` mapping per project.

#### `element_versions` (Snapshot State per Revision)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Surrogate version ID |
| `element_id` | `UUID` | FK `elements(id)`, NOT NULL | Canonical element |
| `revision_id` | `UUID` | FK `project_revisions(id)`, NOT NULL | Snapshot revision (`UNIQUE(element_id, revision_id)`) |
| `change_type` | `element_change_type` | NOT NULL | Delta vs parent revision |
| `name` | `TEXT` | NULL | Element name |
| `storey_name` | `TEXT` | NULL | Parent `IfcBuildingStorey` |
| `material_name` | `TEXT` | NULL | Reported material (unverified unless linked to approved spec) |
| `properties_json` | `JSONB` | NOT NULL DEFAULT `{}` | Extracted IFC property sets (raw + normalized) |
| `qto_json` | `JSONB` | NOT NULL DEFAULT `{}` | Reported IFC base quantities with units |
| `bbox_min_json` | `JSONB` | NULL | `[x, y, z]` in project meters (for AABB check) |
| `bbox_max_json` | `JSONB` | NULL | `[x, y, z]` in project meters |
| `geometry_hash` | `CHAR(64)` | NULL | Hash of geometry/placement for change detection |
| `properties_hash` | `CHAR(64)` | NOT NULL | Hash of canonical properties JSON |
| `data_origin` | `data_origin` | NOT NULL | Provenance |
| `validation_status` | `validation_status` | NOT NULL DEFAULT `NOT_RUN` | Element status |

#### `bim_models`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `artifact_id UUID FK`
- `ifc_schema TEXT` (`IFC2X3`, `IFC4`, `IFC4X3`)
- `spatial_tree_json JSONB`
- `element_count INTEGER NOT NULL`
- `length_unit TEXT`, `area_unit TEXT`, `volume_unit TEXT`
- `parser_engine TEXT NOT NULL` (e.g., `ifcopenshell==0.x.y`)
- `parse_warnings_json JSONB NOT NULL DEFAULT '[]'`
- `created_at TIMESTAMPTZ NOT NULL`

Indexes: `GIN` on `properties_json`, B-tree on `(revision_id, storey_name)`, `(revision_id, category)`.

---

### 3.3 GIS & Site Intelligence (`gis`)

#### `gis_parcels`
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Parcel feature ID |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Project |
| `revision_id` | `UUID` | FK `project_revisions(id)`, NOT NULL | Snapshot |
| `artifact_id` | `UUID` | FK `artifacts(id)`, NULL | Source GeoJSON |
| `name` | `TEXT` | NOT NULL | Parcel name/ID |
| `source_epsg` | `INTEGER` | NOT NULL | Original CRS (e.g., `4326`) |
| `geom_wgs84` | `GEOMETRY(MultiPolygon, 4326)` | NOT NULL | GIST-indexed display geometry |
| `geom_projected` | `GEOMETRY(MultiPolygon, 0)` | NULL | Projected geometry (SRID stored in `projected_epsg`; alternatively cast/validated via `PyProj` before measurement) |
| `projected_epsg` | `INTEGER` | NULL | Explicit metric SRID used for measurement |
| `area_m2` | `NUMERIC(18,4)` | NULL | Computed in projected CRS only |
| `perimeter_m` | `NUMERIC(18,4)` | NULL | Computed in projected CRS only |
| `setback_rules_json` | `JSONB` | NULL | User-supplied front/rear/side setbacks with units |
| `calc_run_id` | `UUID` | FK `calc_runs(id)`, NULL | Linked measurement envelope |
| `data_origin` | `data_origin` | NOT NULL | Provenance |

#### `gis_footprints`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `parcel_id UUID FK`
- `element_id UUID FK NULL` (optional link to site/building element)
- `name TEXT NOT NULL`, `source_epsg INTEGER NOT NULL`
- `geom_wgs84 GEOMETRY(Polygon, 4326) NOT NULL`
- `min_clearance_m NUMERIC(12,4) NULL`, `is_within_parcel BOOLEAN NULL`, `is_within_setbacks BOOLEAN NULL`
- `calc_run_id UUID FK NULL`

Spatial Indexes: `GIST(geom_wgs84)` on `gis_parcels` and `gis_footprints`.

> [!NOTE]
> Storing `geom_projected` with SRID `0` avoids forcing one global projected EPSG at DDL time across worldwide sites while keeping `projected_epsg` explicitly recorded and validated by `PyProj` before every metric operation. Never mix geometries with differing `projected_epsg` values.

---

### 3.4 Engineering Calculation Envelope & Approval (`structural`, `validation`)

#### `calc_runs` (Immutable Engineering Audit Record)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `calc_run_id` |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Project |
| `revision_id` | `UUID` | FK `project_revisions(id)`, NOT NULL | Revision snapshot |
| `module` | `module_name` | NOT NULL | `gis`, `structural`, `qto_cost`, `schedule_4d`, `coordination` |
| `method_name` | `TEXT` | NOT NULL | e.g., `simply_supported_beam_euler_bernoulli_2d` |
| `method_version` | `TEXT` | NOT NULL | Semantic version (e.g., `1.0.0`) |
| `standard_ref` | `TEXT` | NULL | Referenced code/standard if applicable |
| `software_engine` | `TEXT` | NOT NULL | e.g., `scipy==1.x.y;pint==0.x.y` |
| `inputs_json` | `JSONB` | NOT NULL | Map of `{name: {value, unit, source, verified_by_user}}` |
| `outputs_json` | `JSONB` | NOT NULL | Map of `{name: {value, unit, formula_note}}` |
| `assumptions_json` | `JSONB` | NOT NULL | Array of explicit assumptions |
| `limitations_json` | `JSONB` | NOT NULL | Array of explicit limitations |
| `warnings_json` | `JSONB` | NOT NULL DEFAULT `[]` | Array of structured warnings |
| `inputs_hash` | `CHAR(64)` | NOT NULL | SHA-256 of canonical `(revision_id, method_name, method_version, inputs_json)` |
| `is_safety_critical` | `BOOLEAN` | NOT NULL | True for structural/foundation/life-safety/setback compliance |
| `is_synthetic_demo` | `BOOLEAN` | NOT NULL DEFAULT FALSE | Demo provenance flag |
| `validation_status` | `validation_status` | NOT NULL | State machine field (only mutable via `validation` service transitions) |
| `stale_reason` | `TEXT` | NULL | Populated when transitioned to `STALE_SUPERSEDED` |
| `executed_by` | `UUID` | FK `users(id)` | Actor |
| `executed_at` | `TIMESTAMPTZ` | NOT NULL | UTC |

#### `calc_run_elements` (Traceability Link)
- PK `(calc_run_id, element_id)` — links calculation runs to affected `elements` for staleness propagation.

#### `approval_records` (Append-Only)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | PK | Canonical `approval_id` |
| `project_id` | `UUID` | FK `projects(id)`, NOT NULL | Project |
| `revision_id` | `UUID` | FK `project_revisions(id)`, NOT NULL | Exact revision reviewed |
| `calc_run_id` | `UUID` | FK `calc_runs(id)`, NOT NULL | Reviewed calculation |
| `reviewed_inputs_hash` | `CHAR(64)` | NOT NULL | Must equal `calc_runs.inputs_hash` at decision time |
| `decision` | `TEXT` | NOT NULL | `APPROVED_BY_ENGINEER` or `REJECTED_BY_ENGINEER` |
| `reviewer_user_id` | `UUID` | FK `users(id)`, NOT NULL | Must have role `ENGINEER` for safety-critical |
| `reviewer_role` | `user_role` | NOT NULL | Captured at decision time |
| `license_ref_snapshot` | `TEXT` | NULL | Captured PE/SE license string |
| `rationale` | `TEXT` | NOT NULL | Required non-empty review note |
| `decided_at` | `TIMESTAMPTZ` | NOT NULL | UTC |

---

### 3.5 Photogrammetry Scaffold (`photogrammetry`)

#### `photogrammetry_datasets`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`
- `name TEXT NOT NULL`, `image_count INTEGER NOT NULL DEFAULT 0`
- `status TEXT NOT NULL` (`MANIFEST_UPLOADED`, `EXTERNAL_RECONSTRUCTION_REQUIRED`, `MESH_IMPORTED_UNVERIFIED`)
- `manifest_json JSONB NOT NULL` (file names, hashes, EXIF/GPS metadata if present)
- `preview_mesh_artifact_id UUID FK NULL` (user-supplied `.glb`/`.ply`)
- `data_origin data_origin NOT NULL`, `created_at TIMESTAMPTZ NOT NULL`

---

### 3.6 QTO & Cost Estimation (`qto_cost`)

#### `qto_snapshots`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `bim_model_id UUID FK`
- `calc_run_id UUID FK`, `validation_status validation_status NOT NULL`
- `created_at TIMESTAMPTZ NOT NULL`

#### `qto_lines`
- `id UUID PK`, `snapshot_id UUID FK`, `element_id UUID FK`
- `category TEXT NOT NULL`, `storey_name TEXT NULL`, `metric_name TEXT NOT NULL` (`count`, `length`, `area`, `volume`)
- `quantity NUMERIC(18,4) NOT NULL`, `unit TEXT NOT NULL`
- `source qto_source NOT NULL` (`IFC_QTO_PSET` | `GEOMETRY_DERIVED` | `MANUAL_OVERRIDE`)
- `source_property_ref TEXT NULL`

#### `cost_catalogs` & `cost_catalog_items`
- `cost_catalogs`: `id UUID PK`, `project_id UUID FK`, `name TEXT`, `currency CHAR(3) NOT NULL`, `source_reference TEXT NOT NULL`, `effective_date DATE NOT NULL`, `created_by UUID FK`
- `cost_catalog_items`: `id UUID PK`, `catalog_id UUID FK`, `cost_code TEXT NOT NULL`, `description TEXT NOT NULL`, `category TEXT`, `metric_name TEXT`, `unit TEXT NOT NULL`, `unit_rate NUMERIC(18,4) NOT NULL`, `notes TEXT`

#### `cost_estimates` & `cost_estimate_lines`
- `cost_estimates`: `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `qto_snapshot_id UUID FK`, `catalog_id UUID FK`, `currency CHAR(3) NOT NULL`, `total_priced_amount NUMERIC(18,2) NOT NULL`, `unpriced_line_count INTEGER NOT NULL`, `calc_run_id UUID FK`, `validation_status validation_status NOT NULL`
- `cost_estimate_lines`: `id UUID PK`, `estimate_id UUID FK`, `qto_line_id UUID FK`, `cost_item_id UUID FK NULL`, `quantity NUMERIC(18,4)`, `unit_rate NUMERIC(18,4) NULL`, `line_total NUMERIC(18,2) NULL`, `pricing_status TEXT NOT NULL` (`PRICED` | `UNPRICED` | `UNIT_MISMATCH`)

---

### 3.7 Construction Scheduling & 4D BIM (`schedule_4d`)

#### `schedule_versions`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `name TEXT NOT NULL`, `start_date DATE NOT NULL`, `calendar_type TEXT NOT NULL DEFAULT 'WORKING_DAYS_MON_FRI'`, `solver_engine TEXT`, `calc_run_id UUID FK`, `validation_status validation_status NOT NULL`, `created_at TIMESTAMPTZ NOT NULL`

#### `schedule_tasks`
- `id UUID PK`, `schedule_version_id UUID FK`, `wbs_code TEXT NOT NULL`, `name TEXT NOT NULL`, `duration_days INTEGER NOT NULL CHECK (duration_days >= 0)`, `resource_demand_json JSONB NULL`
- Computed CPM outputs: `early_start_day INTEGER`, `early_finish_day INTEGER`, `late_start_day INTEGER`, `late_finish_day INTEGER`, `total_float_days INTEGER`, `free_float_days INTEGER`, `is_critical BOOLEAN`, `planned_start_date DATE`, `planned_finish_date DATE`

#### `schedule_dependencies`
- `id UUID PK`, `schedule_version_id UUID FK`, `predecessor_task_id UUID FK`, `successor_task_id UUID FK`, `dep_type TEXT NOT NULL` (`FS` | `SS` | `FF` | `SF`), `lag_days INTEGER NOT NULL DEFAULT 0`
- `CHECK (predecessor_task_id <> successor_task_id)`

#### `schedule_task_elements` (4D Link)
- PK `(task_id, element_id)` — plus `link_status TEXT` (`ACTIVE` | `ORPHANED_BY_REVISION`).

---

### 3.8 Coordination, Reporting & Audit

#### `issues`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `title TEXT NOT NULL`, `description TEXT NOT NULL`
- `category TEXT NOT NULL` (`RFI`, `AABB_OVERLAP_CANDIDATE`, `SETBACK_VIOLATION`, `ORPHANED_4D_LINK`, `STALE_CALC`, `MISSING_INPUT`, `UNPRICED_ELEMENT`)
- `severity issue_severity NOT NULL`, `status issue_status NOT NULL DEFAULT 'OPEN'`
- `assigned_role user_role NULL`, `assigned_user_id UUID FK NULL`
- `linked_calc_run_id UUID FK NULL`, `created_by UUID FK`, `created_at TIMESTAMPTZ`, `resolved_at TIMESTAMPTZ NULL`

#### `issue_elements`
- PK `(issue_id, element_id)`

#### `reports`
- `id UUID PK`, `project_id UUID FK`, `revision_id UUID FK`, `artifact_id UUID FK`
- `report_type TEXT NOT NULL` (`ENGINEERING_SUMMARY_PDF`, `BOQ_XLSX`, `BOQ_CSV`, `SCHEDULE_CSV`, `SNAPSHOT_JSON`)
- `contains_unapproved_safety_critical BOOLEAN NOT NULL`
- `is_synthetic_demo BOOLEAN NOT NULL`
- `included_calc_run_ids_json JSONB NOT NULL`
- `generated_by UUID FK`, `generated_at TIMESTAMPTZ NOT NULL`

#### `audit_events` (Append-Only — No UPDATE/DELETE Permitted)
- `id UUID PK`, `project_id UUID FK NULL`, `revision_id UUID FK NULL`, `correlation_id UUID NOT NULL`
- `actor_user_id UUID FK NULL`, `actor_role TEXT NOT NULL`, `module module_name NOT NULL`
- `action TEXT NOT NULL` (e.g., `PROJECT_CREATED`, `IFC_UPLOADED`, `CALC_EXECUTED`, `CALC_MARKED_STALE`, `APPROVAL_RECORDED`, `APPROVAL_DENIED`, `REPORT_EXPORTED`)
- `entity_type TEXT NOT NULL`, `entity_id UUID NULL`, `payload_json JSONB NOT NULL`, `created_at TIMESTAMPTZ NOT NULL`

---

## 4. Data Integrity & Retention Rules

1. **No Destructive Deletes on Engineering Records:** `project_revisions`, `calc_runs`, `approval_records`, `reports`, and `audit_events` are immutable/append-only. Database triggers or service-level guards block `UPDATE`/`DELETE` on `audit_events` and `approval_records`.
2. **Foreign-Key Strictness:** Composite uniqueness checks ensure every linked `element_id` belongs to the same `project_id` as the referencing `calc_run`, `issue`, `qto_line`, or `schedule_task`.
3. **Migration Hygiene:** Every schema change requires a versioned Alembic migration reviewed for reversible `downgrade()` where safe and zero silent data coercion.
