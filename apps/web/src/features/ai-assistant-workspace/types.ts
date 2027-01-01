export type AssistantProviderMode =
  | "LOCAL_DEMONSTRATION_MODE"
  | "LIVE_GEMINI"
  | "UNAVAILABLE_PROVIDER";

export type ResultProvenanceLabel =
  | "CALCULATED"
  | "ESTIMATED"
  | "PARAMETRIC_UNVERIFIED"
  | "INDEPENDENTLY_CHECKED"
  | "ENGINEER_APPROVED"
  | "SYNTHETIC_DEMO"
  | "NOT_APPLICABLE";

export interface CitationItem {
  entity_type: string;
  entity_id: string;
  label: string;
}

export interface AssistantCapabilitiesResponse {
  mode: AssistantProviderMode;
  provider: string;
  model: string | null;
  external_llm_configured: boolean;
  live_ai_connected: boolean;
  demonstration_mode: boolean;
  can_approve_engineering: boolean;
  can_invent_inputs: boolean;
  provider_note: string;
  supported_tools: string[];
}

export interface ToolDefinitionResponse {
  name: string;
  description: string;
  category: "read" | "bim" | "qto" | "structural" | "status" | "guard";
  mutates_state: boolean;
  safety_critical: boolean;
  allowed_roles: string[];
  required_inputs: string[];
  parameters_schema: Record<string, unknown>;
}

export interface ProjectContextBimSummary {
  bim_model_id: string;
  ifc_schema: string;
  element_count: number;
  length_unit: string | null;
  area_unit: string | null;
  volume_unit: string | null;
  parser_engine: string;
  data_origin: string | null;
  counts_by_category: Record<string, number>;
  counts_by_storey: Record<string, number>;
}

export interface ProjectContextQtoSummary {
  snapshot_id: string;
  line_count: number;
  element_count: number;
  validation_status: string;
  sources_breakdown: Record<string, number>;
}

export interface ProjectContextCalcRunItem {
  calc_run_id: string;
  module: string;
  method_name: string;
  software_engine: string;
  validation_status: string;
  is_safety_critical: boolean;
  is_synthetic_demo: boolean;
  reviewed: boolean;
  approved_by_engineer: boolean;
  latest_decision: string | null;
  latest_reviewer_role: string | null;
}

export interface ProjectContextSnapshot {
  project_id: string;
  project_code: string;
  project_name: string;
  building_type: string;
  design_code_ref: string | null;
  site_crs_epsg: number | null;
  default_currency: string | null;
  is_synthetic_demo: boolean;
  revision_id: string;
  rev_number: number;
  revision_label: string;
  revision_status: string;
  revision_locked: boolean;
  total_revisions: number;
  buildings_count: number;
  element_count: number;
  element_counts_by_category: Record<string, number>;
  open_issues_count: number;
  bim_model: ProjectContextBimSummary | null;
  latest_qto: ProjectContextQtoSummary | null;
  calc_run_counts_by_status: Record<string, number>;
  recent_calc_runs: ProjectContextCalcRunItem[];
  captured_at: string;
}

export interface MissingInputItem {
  name: string;
  description: string;
  expected_unit: string | null;
  value_type: "number" | "string" | "integer" | "enum";
  allowed_values?: string[] | null;
}

export interface ExtractedParameter {
  value: unknown;
  unit: string | null;
  source: "USER_MESSAGE" | "STRUCTURED_INPUT";
}

export interface InterpretedRequirement {
  intent: string;
  domain: string;
  requested_action: string;
  extracted_params: Record<string, ExtractedParameter>;
  missing_required_inputs: MissingInputItem[];
  assumptions_identified: string[];
  ambiguities: string[];
  target_tool: string | null;
  interpreter_source: "GEMINI_API" | "LOCAL_DEMO_RULE_PARSER" | "SAFETY_GUARDRAIL";
}

export interface ValueWithUnit {
  name: string;
  value: unknown;
  unit: string | null;
  formula_note?: string | null;
  provenance: ResultProvenanceLabel;
}

export interface CalculationResultCard {
  calc_run_id: string | null;
  module: string;
  method_name: string;
  method_version: string | null;
  software_engine: string;
  result_classification: ResultProvenanceLabel;
  validation_status: string;
  is_safety_critical: boolean;
  is_synthetic_demo: boolean;
  reviewed: boolean;
  approved_by_engineer: boolean;
  approval_note: string;
  inputs: ValueWithUnit[];
  outputs: ValueWithUnit[];
  assumptions: string[];
  limitations: string[];
  warnings: string[];
  inputs_hash: string | null;
  extra_metadata: Record<string, unknown>;
}

export interface ToolCallTrace {
  tool_name: string;
  arguments: Record<string, unknown>;
  status: "SUCCEEDED" | "MISSING_INPUTS" | "VALIDATION_ERROR" | "UNAVAILABLE" | "FORBIDDEN" | "ERROR";
  error_code: string | null;
  error_message: string | null;
  duration_ms: number;
  summary: string;
  missing_inputs: MissingInputItem[];
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AssistantChatResponse {
  mode: AssistantProviderMode;
  provider: string;
  model: string | null;
  live_ai_connected: boolean;
  external_llm_configured: boolean;
  demonstration_mode: boolean;
  answered: boolean;
  refused: boolean;
  refusal_reason: string | null;
  error_code: string | null;
  error_message: string | null;
  reply: string;
  interpretation: InterpretedRequirement;
  tool_calls: ToolCallTrace[];
  calculation_results: CalculationResultCard[];
  missing_required_inputs: MissingInputItem[];
  assumptions: string[];
  citations: CitationItem[];
  context_summary: ProjectContextSnapshot | null;
  can_approve_engineering: boolean;
  can_invent_inputs: boolean;
  timestamp: string;
}

export interface ChatMessageEntry {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  response?: AssistantChatResponse;
  errorText?: string;
}
