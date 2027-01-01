import type { ApiErrorBody } from "../../lib/types";
import type {
  CostCatalog,
  CostCatalogItemInput,
  CostEstimate,
  CostEstimateSummary,
  QtoExtractResponse,
  QtoLineItem,
  QtoOrganizedSummary,
  QtoSnapshotSummary,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class QtoCostApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "QtoCostApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
  }
}

async function parseError(res: Response): Promise<QtoCostApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new QtoCostApiError(res.status, errBody, `QTO/Cost request failed (${res.status})`);
}

function headers(token: string, json = false): Headers {
  const h = new Headers();
  if (token) h.set("Authorization", `Bearer ${token}`);
  if (json) h.set("Content-Type", "application/json");
  return h;
}

export const qtoCostApi = {
  async extractQto(projectId: string, revisionId: string, token: string): Promise<QtoExtractResponse> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/qto/extract`,
      { method: "POST", headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as QtoExtractResponse;
  },

  async listSnapshots(projectId: string, revisionId: string, token: string): Promise<QtoSnapshotSummary[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/qto/snapshots`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as QtoSnapshotSummary[];
  },

  async getSummary(
    projectId: string,
    revisionId: string,
    token: string,
    snapshotId?: string,
  ): Promise<QtoOrganizedSummary> {
    const qs = snapshotId ? `?snapshot_id=${encodeURIComponent(snapshotId)}` : "";
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/qto/summary${qs}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as QtoOrganizedSummary;
  },

  async listQtoLines(
    projectId: string,
    revisionId: string,
    token: string,
    params: { snapshotId?: string; category?: string; metricName?: string; source?: string } = {},
  ): Promise<QtoLineItem[]> {
    const q = new URLSearchParams();
    q.set("limit", "500");
    if (params.snapshotId) q.set("snapshot_id", params.snapshotId);
    if (params.category) q.set("category", params.category);
    if (params.metricName) q.set("metric_name", params.metricName);
    if (params.source) q.set("source", params.source);
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/qto/lines?${q.toString()}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as QtoLineItem[];
  },

  async listCatalogs(projectId: string, token: string): Promise<CostCatalog[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/cost-catalogs`, {
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostCatalog[];
  },

  async createCatalog(
    projectId: string,
    payload: {
      name: string;
      currency: string;
      source_reference: string;
      effective_date: string;
      notes?: string;
      items: CostCatalogItemInput[];
    },
    token: string,
  ): Promise<CostCatalog> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/cost-catalogs`, {
      method: "POST",
      headers: headers(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostCatalog;
  },

  async createCatalogVersion(
    projectId: string,
    catalogId: string,
    payload: {
      currency?: string;
      source_reference: string;
      effective_date: string;
      notes?: string;
      items: CostCatalogItemInput[];
    },
    token: string,
  ): Promise<CostCatalog> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/cost-catalogs/${encodeURIComponent(catalogId)}/versions`,
      {
        method: "POST",
        headers: headers(token, true),
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostCatalog;
  },

  async listEstimates(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<CostEstimateSummary[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/cost-estimates`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostEstimateSummary[];
  },

  async getEstimate(projectId: string, estimateId: string, token: string): Promise<CostEstimate> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/cost-estimates/${encodeURIComponent(estimateId)}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostEstimate;
  },

  async createEstimate(
    projectId: string,
    revisionId: string,
    payload: { catalog_id: string; qto_snapshot_id?: string },
    token: string,
  ): Promise<CostEstimate> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/cost-estimates`,
      {
        method: "POST",
        headers: headers(token, true),
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CostEstimate;
  },

  async downloadReport(
    projectId: string,
    estimateId: string,
    format: "json" | "csv" | "xlsx" | "pdf",
    token: string,
  ): Promise<{ blob: Blob; filename: string; sha256: string | null }> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/cost-estimates/${encodeURIComponent(estimateId)}/report?format=${format}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") ?? "";
    const match = disp.match(/filename="([^"]+)"/);
    return {
      blob,
      filename: match ? match[1] : `indicative_boq_estimate.${format}`,
      sha256: res.headers.get("X-Content-SHA256"),
    };
  },
};
