import type { ValidationStatus } from "../../components/ValidationStatusBadge";
import type { UserRole } from "../../lib/types";

export type ResultClassification =
  | "DEMONSTRATION"
  | "CALCULATED"
  | "INDEPENDENTLY_CHECKED"
  | "ENGINEER_APPROVED";

export type LoadDirection = "GLOBAL_Y" | "LOCAL_PERP";

export type LoadType = "DEAD" | "SDL" | "LIVE" | "WIND" | "SEISMIC" | "OTHER";

export interface MaterialInput {
  id: string;
  name: string;
  elastic_modulus_value: number;
  elastic_modulus_unit: string;
  design_standard_note?: string | null;
  source_note?: string | null;
}

export interface SectionInput {
  id: string;
  name: string;
  area_value: number;
  area_unit: string;
  inertia_value: number;
  inertia_unit: string;
  depth_value?: number | null;
  depth_unit?: string | null;
  source_note?: string | null;
}

export interface NodeInput {
  id: string;
  label?: string | null;
  x_value: number;
  y_value: number;
  coord_unit: string;
  restraint_ux: boolean;
  restraint_uy: boolean;
  restraint_rz: boolean;
}

export interface MemberInput {
  id: string;
  label?: string | null;
  start_node_id: string;
  end_node_id: string;
  material_id: string;
  section_id: string;
  linked_element_id?: string | null;
}

export interface NodalLoadInput {
  id: string;
  node_id: string;
  fx_value: number;
  fy_value: number;
  mz_value: number;
  force_unit: string;
  moment_unit: string;
  load_type: LoadType;
  note?: string | null;
}

export interface MemberUniformLoadInput {
  id: string;
  member_id: string;
  w_value: number;
  load_unit: string;
  direction: LoadDirection;
  load_type: LoadType;
  note?: string | null;
}

export interface StructuralModelRequest {
  model_name: string;
  description?: string | null;
  design_code_note?: string | null;
  is_synthetic_demo: boolean;
  demo_label?: string | null;
  verified_by_user: boolean;
  materials: MaterialInput[];
  sections: SectionInput[];
  nodes: NodeInput[];
  members: MemberInput[];
  nodal_loads: NodalLoadInput[];
  member_loads: MemberUniformLoadInput[];
}

export interface ValidationIssue {
  severity: "ERROR" | "WARNING";
  code: string;
  field: string;
  message: string;
}

export interface ModelValidationResponse {
  is_valid: boolean;
  ready_for_analysis: boolean;
  stage: "INPUT_VALIDATION";
  node_count: number;
  member_count: number;
  material_count: number;
  section_count: number;
  load_count: number;
  dof_count: number;
  free_dof_count: number;
  restrained_dof_count: number;
  stiffness_condition_number: number | null;
  checks_passed: string[];
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  normalized_summary: Record<string, unknown>;
}

export interface EngineCapabilitiesResponse {
  python_version: string;
  active_engines: Array<{
    id: string;
    name: string;
    status: string;
    software_engine: string;
    capabilities: string[];
    limitations: string[];
  }>;
  openseespy: {
    available: boolean;
    status: string;
    package_installed: boolean;
    worker_url_configured: boolean;
    python_version: string;
    required_windows_python: string;
    reason: string;
    recommended_integration: string;
    endpoint_behavior: string;
  };
  code_design: {
    available: boolean;
    status: string;
    reason: string;
    endpoint_behavior: string;
  };
}

export interface DemonstrationModelResponse {
  id: string;
  title: string;
  classification: ResultClassification;
  scope_note: string;
  reference_source: string;
  reference_expectations: Record<string, unknown>;
  model: StructuralModelRequest;
}

export interface ApprovalRecordResponse {
  id: string;
  project_id: string;
  revision_id: string;
  calc_run_id: string;
  reviewed_inputs_hash: string;
  decision: string;
  reviewer_user_id: string;
  reviewer_role: UserRole;
  license_ref_snapshot: string | null;
  rationale: string;
  decided_at: string;
}

export interface OutputEntry {
  value: unknown;
  unit?: string | null;
  formula_note?: string | null;
}

export interface InputEntry {
  value: unknown;
  unit?: string | null;
  source?: string;
  verified_by_user?: boolean;
}

export interface WarningEntry {
  code: string;
  message: string;
}

export interface StructuralRunEnvelope {
  calc_run_id: string;
  project_id: string;
  revision_id: string;
  module: string;
  method_name: string;
  method_version: string;
  standard_ref: string | null;
  software_engine: string;
  inputs: Record<string, InputEntry>;
  outputs: Record<string, OutputEntry>;
  assumptions: string[];
  limitations: string[];
  warnings: WarningEntry[];
  inputs_hash: string;
  is_safety_critical: boolean;
  is_synthetic_demo: boolean;
  validation_status: ValidationStatus;
  stale_reason: string | null;
  linked_element_ids: string[];
  executed_by: string | null;
  executed_at: string;
  latest_approval?: ApprovalRecordResponse | null;
  approvals?: ApprovalRecordResponse[];
}

export interface StructuralRunSummary {
  calc_run_id: string;
  project_id: string;
  revision_id: string;
  method_name: string;
  method_version: string;
  software_engine: string;
  model_name: string | null;
  result_classification: ResultClassification;
  validation_status: ValidationStatus;
  is_safety_critical: boolean;
  is_synthetic_demo: boolean;
  has_independent_check: boolean;
  independent_check_passed: boolean | null;
  warning_count: number;
  inputs_hash: string;
  executed_by: string | null;
  executed_at: string;
  latest_approval_decision: string | null;
  latest_reviewer_role: string | null;
  latest_decided_at: string | null;
}

export interface DiagramSample {
  x_m: number;
  xi: number;
  axial_kn: number;
  shear_kn: number;
  moment_kn_m: number;
  local_deflection_mm: number;
  global_ux_mm: number;
  global_uy_mm: number;
}

export interface MemberResult {
  label: string;
  start_node_id: string;
  end_node_id: string;
  material_id: string;
  section_id: string;
  linked_element_id: string | null;
  length_m: number;
  angle_deg: number;
  end_forces_local: {
    start_axial_kn: number;
    start_shear_kn: number;
    start_moment_kn_m: number;
    end_axial_kn: number;
    end_shear_kn: number;
    end_moment_kn_m: number;
  };
  max_abs_axial_kn: number;
  max_abs_shear_kn: number;
  max_positive_moment_kn_m: number;
  min_negative_moment_kn_m: number;
  max_abs_moment_kn_m: number;
  midspan_deflection_mm: number;
  diagrams: DiagramSample[];
}

export interface NodeDisplacement {
  x_m: number;
  y_m: number;
  ux_mm: number;
  uy_mm: number;
  rz_mrad: number;
  rz_rad: number;
}

export interface SupportReaction {
  rx_kn: number;
  ry_kn: number;
  rmz_kn_m: number;
  restraint_ux: boolean;
  restraint_uy: boolean;
  restraint_rz: boolean;
}

export interface IndependentCheckResult {
  case_name: string;
  reference_source: string;
  tolerance_pct: number;
  max_relative_error_pct: number;
  passed: boolean;
  comparisons: Array<{
    metric: string;
    reference_value: number;
    dsm_value: number;
    relative_error_pct: number;
  }>;
  note: string;
}

export interface RevisionStructuralElement {
  element_id: string;
  revision_id: string;
  ifc_class: string;
  category: string;
  ifc_global_id: string | null;
  change_type: string;
  name: string | null;
  storey_name: string | null;
  material_name: string | null;
  properties_json: Record<string, unknown>;
}

export interface StructuralWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  userRole?: UserRole | null;
  onDataUpdated?: () => void;
}
