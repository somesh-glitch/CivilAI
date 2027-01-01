import type { ApiErrorBody } from "../../lib/types";
import type {
  ApprovalRecordResponse,
  DemonstrationModelResponse,
  EngineCapabilitiesResponse,
  ModelValidationResponse,
  RevisionStructuralElement,
  StructuralModelRequest,
  StructuralRunEnvelope,
  StructuralRunSummary,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class StructuralApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;
  details?: Record<string, unknown>;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "StructuralApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.correlationId = body?.correlation_id;
    this.details = body?.details;
  }
}

async function parseError(res: Response): Promise<StructuralApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new StructuralApiError(res.status, errBody, `Structural request failed with status ${res.status}`);
}

function structuralPath(projectId: string, revisionId: string, suffix: string): string {
  return `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/structural${suffix}`;
}

function authHeaders(token: string, json = false): Headers {
  const headers = new Headers();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (json) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

export const structuralApi = {
  async getEngines(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<EngineCapabilitiesResponse> {
    const res = await fetch(structuralPath(projectId, revisionId, "/engines"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as EngineCapabilitiesResponse;
  },

  async getDemonstrations(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<DemonstrationModelResponse[]> {
    const res = await fetch(structuralPath(projectId, revisionId, "/demonstrations"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as DemonstrationModelResponse[];
  },

  async listRevisionElements(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<RevisionStructuralElement[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/elements?limit=200`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as RevisionStructuralElement[];
  },

  async validateModel(
    projectId: string,
    revisionId: string,
    payload: StructuralModelRequest,
    token: string,
  ): Promise<ModelValidationResponse> {
    const res = await fetch(structuralPath(projectId, revisionId, "/model/validate"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ModelValidationResponse;
  },

  async analyzeModel(
    projectId: string,
    revisionId: string,
    payload: StructuralModelRequest,
    token: string,
  ): Promise<StructuralRunEnvelope> {
    const res = await fetch(structuralPath(projectId, revisionId, "/model/analyze"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as StructuralRunEnvelope;
  },

  async listRuns(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<StructuralRunSummary[]> {
    const res = await fetch(structuralPath(projectId, revisionId, "/runs?limit=50"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as StructuralRunSummary[];
  },

  async getCalcRun(
    projectId: string,
    calcRunId: string,
    token: string,
  ): Promise<StructuralRunEnvelope> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/calc-runs/${encodeURIComponent(calcRunId)}`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as StructuralRunEnvelope;
  },

  async fetchReportText(
    projectId: string,
    revisionId: string,
    calcRunId: string,
    format: "html" | "markdown" | "json",
    token: string,
  ): Promise<string> {
    const res = await fetch(
      structuralPath(
        projectId,
        revisionId,
        `/runs/${encodeURIComponent(calcRunId)}/report?format=${format}`,
      ),
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return await res.text();
  },

  async submitDecision(
    projectId: string,
    calcRunId: string,
    payload: {
      decision: "APPROVED_BY_ENGINEER" | "REJECTED_BY_ENGINEER";
      reviewed_inputs_hash: string;
      rationale: string;
    },
    token: string,
  ): Promise<ApprovalRecordResponse> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/calc-runs/${encodeURIComponent(calcRunId)}/decisions`,
      {
        method: "POST",
        headers: authHeaders(token, true),
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ApprovalRecordResponse;
  },

  async probeOpenSees(projectId: string, revisionId: string, token: string): Promise<unknown> {
    const res = await fetch(structuralPath(projectId, revisionId, "/opensees/analyze"), {
      method: "POST",
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return res.json();
  },

  async probeCodeDesign(projectId: string, revisionId: string, token: string): Promise<unknown> {
    const res = await fetch(structuralPath(projectId, revisionId, "/code-design"), {
      method: "POST",
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return res.json();
  },
};
