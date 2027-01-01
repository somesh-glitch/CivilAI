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

export interface IfcGridAxis {
  tag: string;
  coord_m?: number;
  start?: [number, number];
  end?: [number, number];
}

export interface IfcGridMetadata {
  global_id: string;
  name: string | null;
  u_axes: IfcGridAxis[];
  v_axes: IfcGridAxis[];
}

export interface IfcExportVerification {
  reopened_and_parsed: boolean;
  schema_validation_issues: number;
  schema_validation_messages: string[];
  verified_element_count: number;
  verified_unique_global_ids: number;
  verified_storeys: number;
  verified_grid_u_axes: number;
  verified_grid_v_axes: number;
}

export interface BimModelMetadata {
  id: string;
  project_id: string;
  revision_id: string;
  artifact_id: string;
  ifc_schema: string;
  spatial_tree_json: {
    project?: { global_id: string; name: string | null } | null;
    sites?: unknown[];
    grids?: IfcGridMetadata[];
    [key: string]: unknown;
  };
  element_count: number;
  length_unit: string | null;
  area_unit: string | null;
  volume_unit: string | null;
  parser_engine: string;
  parse_warnings_json: Array<BimParseWarning | string>;
  counts_by_category?: Record<string, number>;
  counts_by_storey?: Record<string, number>;
  data_origin?: DataOrigin | string | null;
  sha256?: string | null;
  original_filename?: string | null;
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
  grid_spacing_x_m?: number;
  grid_spacing_y_m?: number;
  bays_x?: number;
  bays_y?: number;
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
  export_verification?: IfcExportVerification | null;
  sha256?: string;
  original_filename?: string;
  [key: string]: unknown;
}

export interface BimWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onModelUpdated?: () => void;
}
