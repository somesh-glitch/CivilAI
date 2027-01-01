export type ReportType =
  | "PROJECT_OVERVIEW"
  | "BIM_MODEL_SUMMARY"
  | "IFC_ELEMENT_INVENTORY"
  | "QUANTITY_TAKEOFF"
  | "COST_ESTIMATE"
  | "STRUCTURAL_CALCULATION_RECORD"
  | "GIS_SITE_SUMMARY"
  | "CONSTRUCTION_SCHEDULE"
  | "REVISION_HISTORY"
  | "VALIDATION_APPROVAL_STATUS";

export type ReportFormat = "pdf" | "xlsx" | "csv" | "json" | "html";

export interface ReportCatalogItem {
  report_type: ReportType;
  number: number;
  title: string;
  description: string;
  primary_module: string;
  landscape_pdf: boolean;
  supported_formats: ReportFormat[];
}

export interface GenerateReportPayload {
  report_type: ReportType;
  format: ReportFormat;
  calc_run_id?: string | null;
  cost_estimate_id?: string | null;
  qto_snapshot_id?: string | null;
  schedule_id?: string | null;
  notes?: string | null;
}

export interface ReportSnapshot {
  id: string;
  project_id: string;
  revision_id: string;
  rev_number: number | null;
  artifact_id: string;
  report_type: ReportType;
  title: string;
  format: ReportFormat;
  filename: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  contains_unapproved_safety_critical: boolean;
  is_synthetic_demo: boolean;
  included_calc_run_ids: string[];
  generated_by: string | null;
  generated_at: string;
  download_url: string;
}
