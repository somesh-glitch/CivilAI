export type UserRole = "OWNER" | "ENGINEER" | "COORDINATOR" | "ESTIMATOR" | "VIEWER";

export type ModuleReadiness = "WORKING" | "PROTOTYPE" | "UNAVAILABLE" | "PLANNED";

export interface User {
  id: string;
  email: string;
  full_name: string;
  global_role: UserRole;
  license_ref: string | null;
  jurisdiction: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface Project {
  id: string;
  project_code: string;
  name: string;
  building_type: string;
  description: string | null;
  design_code_ref: string | null;
  site_crs_epsg: number | null;
  default_currency: string | null;
  is_synthetic_demo: boolean;
  created_at: string;
  active_revision_id: string | null;
  active_rev_number: number | null;
}

export interface ProjectCreateInput {
  project_code: string;
  name: string;
  building_type: string;
  description?: string | null;
  design_code_ref?: string | null;
  site_crs_epsg?: number | null;
  default_currency?: string | null;
  is_synthetic_demo: boolean;
}

export interface ProjectUpdateInput {
  name?: string;
  description?: string | null;
  design_code_ref?: string | null;
  site_crs_epsg?: number | null;
  default_currency?: string | null;
}

export interface Revision {
  id: string;
  project_id: string;
  rev_number: number;
  parent_revision_id: string | null;
  label: string;
  change_summary: string | null;
  status: string;
  is_locked: boolean;
  created_at: string;
}

export interface Building {
  id: string;
  project_id: string;
  revision_id: string | null;
  name: string;
  building_type: string;
  storey_count: number | null;
  gross_floor_area_m2: number | null;
  height_m: number | null;
  notes: string | null;
  data_origin: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary {
  project_id: string;
  revisions: number;
  buildings: number;
  building_elements: number;
  engineering_calculations: number;
  quantity_items: number;
  cost_items: number;
  schedule_activities: number;
  project_documents: number;
  validation_records: number;
  issues: number;
}

export interface AuditEvent {
  id: string;
  project_id: string | null;
  revision_id: string | null;
  correlation_id: string;
  actor_user_id: string | null;
  actor_role: string;
  module: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  payload_json: Record<string, unknown>;
  created_at: string;
}

export interface ModuleStatusInfo {
  id: string;
  name: string;
  readiness: ModuleReadiness;
  stage: string;
  summary: string;
  real_capabilities: string[];
  planned_integrations: string[];
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  python_version: string;
  dependencies: {
    database: {
      status: string;
      postgres_version: string | null;
      postgis: string;
      postgis_version: string | null;
      detail?: string;
    };
    storage: {
      root: string;
      exists: boolean;
      writable: boolean;
    };
    opensees_worker: { status: string; note: string };
    photogrammetry_worker: { status: string; note: string };
    llm_provider: { status: string; note: string };
  };
}

export interface ApiErrorBody {
  error_code?: string;
  message?: string;
  details?: Record<string, unknown>;
  correlation_id?: string;
}
