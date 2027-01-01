export interface RevisionBrief {
  id: string;
  rev_number: number;
  label: string;
  status: string;
  parent_revision_id: string | null;
  created_at: string;
}

export interface ElementChangeEvent {
  id: string;
  project_id: string;
  previous_revision_id: string | null;
  new_revision_id: string;
  element_id: string;
  ifc_global_id: string | null;
  ifc_class: string;
  category: string;
  element_name: string | null;
  storey_name: string | null;
  change_type: "ADDED" | "MODIFIED" | "REMOVED" | "UNCHANGED";
  geometry_changed: boolean;
  properties_changed: boolean;
  changed_fields: string[];
  previous_bbox: { min?: number[] | null; max?: number[] | null } | null;
  new_bbox: { min?: number[] | null; max?: number[] | null } | null;
  created_at: string;
}

export interface ChangeImpactRecord {
  id: string;
  project_id: string;
  previous_revision_id: string;
  new_revision_id: string;
  previous_rev_number: number | null;
  new_rev_number: number | null;
  element_id: string | null;
  affected_module: string;
  affected_entity_type: string;
  affected_entity_id: string;
  reason_code: string;
  reason_message: string;
  recalculation_status: string;
  review_status: string;
  is_read: boolean;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  acknowledgement_note: string | null;
  created_at: string;
}

export interface AffectedModuleSummary {
  module: string;
  impact_count: number;
  recalculation_status: string;
  review_status: string;
  reasons: string[];
}

export interface RevisionImpactReport {
  project_id: string;
  previous_revision: RevisionBrief | null;
  new_revision: RevisionBrief;
  total_changed_elements: number;
  added_count: number;
  modified_count: number;
  removed_count: number;
  unchanged_count: number;
  recalculation_status: string;
  review_status: string;
  changed_elements: ElementChangeEvent[];
  affected_modules: AffectedModuleSummary[];
  impacts: ChangeImpactRecord[];
  policy_notice: string;
}

export interface ElementTraceability {
  project_id: string;
  element_id: string;
  ifc_global_id: string | null;
  ifc_class: string;
  category: string;
  created_in_revision_id: string | null;
  revisions: Array<Record<string, unknown>>;
  change_history: ElementChangeEvent[];
  quantity_links: Array<Record<string, unknown>>;
  cost_links: Array<Record<string, unknown>>;
  calculation_links: Array<Record<string, unknown>>;
  schedule_links: Array<Record<string, unknown>>;
  issues: Array<Record<string, unknown>>;
  impacts: ChangeImpactRecord[];
}

export interface IssueItem {
  id: string;
  project_id: string;
  revision_id: string;
  title: string;
  description: string;
  category: string;
  severity: "INFO" | "WARNING" | "CRITICAL";
  status: "OPEN" | "IN_REVIEW" | "RESOLVED" | "CLOSED";
  assigned_role: string | null;
  linked_calc_run_id: string | null;
  element_ids: string[];
  created_at: string;
  resolved_at: string | null;
}

export interface CoordinationWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onDataUpdated?: () => void;
}
