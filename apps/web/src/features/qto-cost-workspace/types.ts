export type QtoSource = "IFC_QTO_PSET" | "GEOMETRY_DERIVED" | "MANUAL_OVERRIDE";
export type PricingStatus = "PRICED" | "UNPRICED" | "UNIT_MISMATCH";

export interface QtoCostWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onDataUpdated?: () => void;
}

export interface QtoMissingFlag {
  element_id: string;
  ifc_global_id?: string | null;
  category: string;
  metric_name: string;
  reason: string;
  source_property_ref?: string | null;
}

export interface QtoLineItem {
  id: string;
  snapshot_id: string;
  project_id: string;
  revision_id: string;
  rev_number?: number | null;
  element_id: string;
  ifc_global_id?: string | null;
  ifc_class?: string | null;
  element_name?: string | null;
  category: string;
  storey_name?: string | null;
  metric_name: string;
  quantity: string;
  unit: string;
  source: QtoSource;
  calculation_method: string;
  source_property_ref?: string | null;
}

export interface QtoOrganizedSummary {
  element_count: number;
  element_counts_by_category: Record<string, number>;
  totals_by_metric: Record<string, { value: string; unit: string }>;
  floor_area_by_storey: Record<string, { value: string; unit: string }>;
  concrete_volume_summary: {
    verified_concrete_volume_m3?: string;
    verified_element_count?: number;
    structural_elements_missing_material_label?: number;
    note?: string;
  };
  structural_member_quantities: Record<string, Record<string, { value: string; unit: string }>>;
  sources_breakdown: Record<string, number>;
  duplicate_elements_prevented: number;
  extraction_engine: string;
}

export interface QtoExtractResponse {
  snapshot_id: string;
  project_id: string;
  revision_id: string;
  rev_number?: number | null;
  bim_model_id?: string | null;
  calc_run_id?: string | null;
  validation_status: string;
  extraction_engine: string;
  line_count: number;
  skipped_count: number;
  duplicate_elements_prevented: number;
  summary: QtoOrganizedSummary;
  lines: QtoLineItem[];
  flagged_missing: QtoMissingFlag[];
  warnings: string[];
  created_at: string;
}

export interface QtoSnapshotSummary {
  snapshot_id: string;
  project_id: string;
  revision_id: string;
  rev_number?: number | null;
  line_count: number;
  element_count: number;
  validation_status: string;
  created_at: string;
}

export interface CostCatalogItemInput {
  cost_code: string;
  description: string;
  category: string;
  metric_name: string;
  unit: string;
  unit_rate: string;
  rate_source?: string;
  effective_date?: string;
  notes?: string;
}

export interface CostCatalogItem {
  id: string;
  catalog_id: string;
  cost_code: string;
  description: string;
  category?: string | null;
  metric_name?: string | null;
  unit: string;
  unit_rate: string;
  currency?: string | null;
  rate_source?: string | null;
  effective_date?: string | null;
  notes?: string | null;
}

export interface CostCatalog {
  id: string;
  project_id: string;
  name: string;
  version_number: number;
  parent_catalog_id?: string | null;
  currency: string;
  source_reference: string;
  effective_date: string;
  notes?: string | null;
  created_at?: string | null;
  items: CostCatalogItem[];
}

export interface CostEstimateLine {
  id?: string | null;
  qto_line_id?: string | null;
  element_id?: string | null;
  ifc_global_id?: string | null;
  ifc_class?: string | null;
  element_name?: string | null;
  storey_name?: string | null;
  qto_source?: string | null;
  calculation_method?: string | null;
  cost_code?: string | null;
  description?: string | null;
  category?: string | null;
  metric_name?: string | null;
  quantity: string;
  qto_unit: string;
  catalog_unit?: string | null;
  converted_quantity?: string | null;
  unit_rate?: string | null;
  rate_source?: string | null;
  effective_date?: string | null;
  line_total?: string | null;
  pricing_status: PricingStatus;
  note?: string | null;
}

export interface CostEstimate {
  estimate_id: string;
  project_id: string;
  revision_id: string;
  rev_number?: number | null;
  qto_snapshot_id: string;
  catalog_id: string;
  catalog_name?: string | null;
  catalog_version_number?: number | null;
  catalog_source_reference?: string | null;
  catalog_effective_date?: string | null;
  currency: string;
  total_priced_amount: string;
  priced_line_count: number;
  unpriced_line_count: number;
  unit_mismatch_count: number;
  validation_status: string;
  report_classification: string;
  disclaimer: string;
  is_synthetic_demo: boolean;
  lines: CostEstimateLine[];
  warnings: string[];
  created_at?: string | null;
}

export interface CostEstimateSummary {
  estimate_id: string;
  catalog_name?: string | null;
  catalog_version_number?: number | null;
  currency: string;
  total_priced_amount: string;
  priced_line_count: number;
  unpriced_line_count: number;
  unit_mismatch_count: number;
  created_at?: string | null;
}
