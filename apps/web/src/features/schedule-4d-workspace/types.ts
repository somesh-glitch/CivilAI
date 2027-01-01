export type TimelineState = "NOT_STARTED" | "IN_PROGRESS" | "COMPLETED";
export type CalendarType = "WORKING_DAYS_MON_FRI" | "CALENDAR_DAYS";
export type ValidationSeverity = "ERROR" | "WARNING" | "INFO";
export type ScheduleExportFormat = "csv" | "xlsx" | "json" | "p6_csv" | "p6_xml_draft";

export interface Schedule4dWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onDataUpdated?: () => void;
}

export interface ScheduleSummary {
  id: string;
  project_id: string;
  revision_id: string;
  name: string;
  description: string | null;
  start_date: string;
  calendar_type: CalendarType | string;
  is_demo_data: boolean;
  approval_status: string;
  solver_engine: string | null;
  calc_run_id: string | null;
  validation_status: string;
  created_at: string;
  disclaimer: string;
}

export interface LinkedElementSummary {
  element_id: string;
  ifc_global_id: string | null;
  ifc_class: string;
  category: string;
  name: string | null;
  storey_name: string | null;
}

export interface ScheduleTask {
  id: string;
  schedule_version_id: string;
  wbs_code: string;
  name: string;
  description: string | null;
  is_milestone: boolean;
  duration_days: number | null;
  manual_start_date: string | null;
  manual_finish_date: string | null;
  data_origin: string;
  resource_demand_json: Record<string, number> | null;
  early_start_day: number | null;
  early_finish_day: number | null;
  late_start_day: number | null;
  late_finish_day: number | null;
  total_float_days: number | null;
  free_float_days: number | null;
  is_critical: boolean | null;
  planned_start_date: string | null;
  planned_finish_date: string | null;
  element_ids: string[];
  linked_elements: LinkedElementSummary[];
  predecessors: string[];
  successors: string[];
}

export interface ScheduleDependency {
  id: string;
  schedule_version_id: string;
  predecessor_task_id: string;
  successor_task_id: string;
  dep_type: string;
  lag_days: number;
  predecessor_wbs_code: string | null;
  successor_wbs_code: string | null;
}

export interface ValidationIssue {
  code: string;
  severity: ValidationSeverity;
  message: string;
  task_id: string | null;
  wbs_code: string | null;
  details: Record<string, unknown>;
}

export interface ScheduleSummaryMetrics {
  total_activities: number;
  milestone_count: number;
  task_count: number;
  critical_count: number;
  missing_duration_count: number;
  invalid_date_count: number;
  logic_unlinked_count: number;
  bim_unlinked_count: number;
  dependency_count: number;
  total_task_days: number;
  average_duration_days: number | null;
  project_duration_days: number | null;
  pandas_version: string;
  networkx_version: string;
}

export interface ScheduleValidationReport {
  schedule_id: string;
  is_valid: boolean;
  has_warnings: boolean;
  error_count: number;
  warning_count: number;
  info_count: number;
  cycle_detected: boolean;
  cycle_display: string | null;
  issues: ValidationIssue[];
  summary: ScheduleSummaryMetrics;
}

export interface ScheduleDetail {
  schedule: ScheduleSummary;
  tasks: ScheduleTask[];
  dependencies: ScheduleDependency[];
  validation: ScheduleValidationReport;
  demo_label: string | null;
}

export interface TaskFormInput {
  wbs_code: string;
  name: string;
  description?: string | null;
  is_milestone: boolean;
  duration_days: number | null;
  manual_start_date?: string | null;
  manual_finish_date?: string | null;
  resource_demand_json?: Record<string, number> | null;
  element_ids?: string[];
}

export interface CpmResultResponse {
  schedule_version_id: string;
  project_duration_days: number;
  critical_task_ids: string[];
  critical_path_wbs_codes: string[];
  solver_engine: string;
  calc_run_id: string | null;
}

export interface ResourceOptimizedTask {
  task_id: string;
  wbs_code: string;
  name: string;
  is_milestone: boolean;
  duration_days: number;
  start_day: number;
  finish_day: number;
  planned_start_date: string;
  planned_finish_date: string;
  resource_demand: Record<string, number>;
}

export interface ResourceOptimizeResponse {
  schedule_id: string;
  solver_engine: string;
  status: string;
  unconstrained_duration_days: number;
  optimized_duration_days: number | null;
  resource_limits: Record<string, number>;
  tasks: ResourceOptimizedTask[];
  notes: string[];
  disclaimer: string;
}

export interface TimelineStateResponse {
  schedule_id: string;
  target_date: string;
  element_states: Record<string, TimelineState>;
  linked_task_count: number;
}

export interface PrimaveraFormatInfo {
  format_name: string;
  extension: string;
  support_status: "EXPORT_ONLY_UNTESTED_IN_P6" | "LOCAL_TABULAR_EXPORT" | "NOT_IMPLEMENTED";
  tested_with_primavera_software: boolean;
  notes: string;
}

export interface PrimaveraCompatibilityReport {
  direct_integration_supported: boolean;
  tested_with_primavera_software: boolean;
  summary: string;
  formats_investigated: PrimaveraFormatInfo[];
  recommended_exchange_workflow: string[];
}

export interface BimElementRow {
  element_id: string;
  revision_id: string;
  ifc_class: string;
  category: string;
  ifc_global_id: string | null;
  name: string | null;
  storey_name: string | null;
}
