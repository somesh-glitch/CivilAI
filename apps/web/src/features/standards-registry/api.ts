const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export interface ClauseEntry {
  clause_ref: string;
  title: string;
  formula_summary: string | null;
  inputs_required: string[];
  applicability: string;
  limits_note: string | null;
  implemented_in_engine: boolean;
}

export interface StandardEntry {
  id: string;
  code_number: string;
  title: string;
  edition_year: number | null;
  revision_label: string;
  amendments: string[];
  status: "ACTIVE" | "CONCURRENT_TRANSITION" | "WITHDRAWN" | "SUPERSEDED" | "DRAFT";
  verification_status:
    | "VERIFIED_EDITION_AND_CLAUSE"
    | "EDITION_VERIFIED_CLAUSE_PENDING"
    | "UNVERIFIED_REQUIRES_OFFICIAL_BIS_CHECK";
  category: string;
  applicable_modules: string[];
  clauses: ClauseEntry[];
  formula_references: string[];
  input_requirements: string[];
  applicability_conditions: string;
  superseded_or_transition_note: string | null;
  engine_implementation_status: string;
  source_note: string;
  verified_date: string;
}

export interface StandardsListResponse {
  total: number;
  registry_version: string;
  verified_date: string;
  copyright_notice: string;
  standards: StandardEntry[];
}

export interface CalculationStepTrace {
  step: number;
  clause: string;
  title: string;
  formula: string;
  substituted_values: string;
  result: number | string | null;
  unit: string | null;
  permissible_limit: string | null;
  status: "PASS" | "FAIL" | "REVIEW_REQUIRED" | "INFO";
}

export interface IsCalcEnvelope {
  calc_run_id: string;
  method_name: string;
  method_version: string;
  standard_ref: string | null;
  validation_status: string;
  is_safety_critical: boolean;
  inputs_hash: string;
  outputs: Record<string, { value: unknown; unit?: string | null; formula_note?: string | null }>;
  assumptions: string[];
  limitations: string[];
  warnings: Array<{ code: string; message: string }>;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `Request failed (HTTP ${res.status})`;
    try {
      const body = (await res.json()) as { message?: string };
      if (body?.message) msg = body.message;
    } catch {
      // ignore non-json body
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const standardsApi = {
  listStandards(): Promise<StandardsListResponse> {
    return fetchJson<StandardsListResponse>(`${API_BASE}/standards`);
  },

  lookupStandards(query: string, moduleFilter?: string): Promise<{ match_count: number; matches: StandardEntry[]; disclaimer: string }> {
    const params = new URLSearchParams();
    if (query.trim()) params.set("query", query.trim());
    if (moduleFilter) params.set("module", moduleFilter);
    return fetchJson(`${API_BASE}/standards/lookup?${params.toString()}`);
  },

  runIsCheck(
    token: string,
    projectId: string,
    revisionId: string,
    endpoint:
      | "beam-lsm"
      | "beam-detailed"
      | "short-column"
      | "load-combinations"
      | "wind-load"
      | "seismic-base-shear"
      | "bearing-capacity"
      | "torsion"
      | "t-beam"
      | "biaxial-column"
      | "ductile-is13920"
      | "seismic-distribution"
      | "wind-gust"
      | "steel-member"
      | "mix-design"
      | "soil-classification"
      | "settlement"
      | "pile-capacity"
      | "qto-deductions",
    payload: Record<string, unknown>,
  ): Promise<IsCalcEnvelope> {
    return fetchJson<IsCalcEnvelope>(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/structural/is/${endpoint}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      },
    );
  },
};
