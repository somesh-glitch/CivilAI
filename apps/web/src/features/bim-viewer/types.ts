import type { ValidationStatus } from "../../components/ValidationStatusBadge";

export type DataOrigin =
  | "USER_UPLOAD"
  | "USER_MANUAL_INPUT"
  | "PARAMETRIC_GENERATOR_UNVERIFIED"
  | "SYNTHETIC_DEMO"
  | "EXTERNAL_INTEGRATION";

export type ElementChangeType = "ADDED" | "MODIFIED" | "REMOVED" | "UNCHANGED";

export interface BimParseWarning {
  code?: string;
  message: string;
  express_id?: number;
  [key: string]: unknown;
}

export interface BimModelMetadata {
  id: string;
  project_id: string;
  revision_id: string;
  artifact_id: string;
  ifc_schema: string;
  spatial_tree_json: Record<string, unknown>;
  element_count: number;
  length_unit: string | null;
  area_unit: string | null;
  volume_unit: string | null;
  parser_engine: string;
  parse_warnings_json: Array<BimParseWarning | string>;
  data_origin?: DataOrigin | string | null;
  created_at: string;
}

export interface BimElement {
  element_id: string;
  ifc_global_id: string;
  ifc_class: string;
  category: string;
  name: string | null;
  storey_name: string | null;
  material_name: string | null;
  change_type: ElementChangeType | string;
  validation_status: ValidationStatus;
  data_origin: DataOrigin | string;
  properties_json: Record<string, unknown>;
  qto_json: Record<string, unknown>;
  bbox_min_json?: number[] | null;
  bbox_max_json?: number[] | null;
}

export interface ConceptBuildingInput {
  name: string;
  footprint_width_m: number;
  footprint_length_m: number;
  bays_x: number;
  bays_y: number;
  storey_count: number;
  storey_height_m: number;
  column_width_m: number;
  column_depth_m: number;
  beam_width_m: number;
  beam_depth_m: number;
  slab_thickness_m: number;
  concrete_grade_label?: string | null;
}

export interface BimActionResult {
  model: BimModelMetadata;
  element_count?: number;
  warnings?: Array<BimParseWarning | string>;
  data_origin?: DataOrigin | string;
  [key: string]: unknown;
}

export interface BimWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onModelUpdated?: () => void;
}
