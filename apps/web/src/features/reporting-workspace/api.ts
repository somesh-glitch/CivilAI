import type { ApiErrorBody } from "../../lib/types";
import type { GenerateReportPayload, ReportCatalogItem, ReportSnapshot } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class ReportingApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "ReportingApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
  }
}

async function parseError(res: Response): Promise<ReportingApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new ReportingApiError(res.status, errBody, `Reporting request failed (${res.status})`);
}

function authHeaders(token: string, json = false): Headers {
  const h = new Headers();
  if (token) h.set("Authorization", `Bearer ${token}`);
  if (json) h.set("Content-Type", "application/json");
  return h;
}

export const reportingApi = {
  async getCatalog(projectId: string, token: string): Promise<ReportCatalogItem[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/reports/catalog`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ReportCatalogItem[];
  },

  async listReports(
    projectId: string,
    token: string,
    revisionId?: string | null,
  ): Promise<ReportSnapshot[]> {
    const qs = revisionId ? `?revision_id=${encodeURIComponent(revisionId)}` : "";
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/reports${qs}`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ReportSnapshot[];
  },

  async generateReport(
    projectId: string,
    revisionId: string,
    payload: GenerateReportPayload,
    token: string,
  ): Promise<ReportSnapshot> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/reports`,
      {
        method: "POST",
        headers: authHeaders(token, true),
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ReportSnapshot;
  },

  async downloadReport(
    projectId: string,
    reportId: string,
    fallbackFilename: string,
    token: string,
  ): Promise<{ blob: Blob; filename: string; sha256: string | null }> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/reports/${encodeURIComponent(reportId)}/download`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") ?? "";
    const match = disp.match(/filename="([^"]+)"/);
    return {
      blob,
      filename: match ? match[1] : fallbackFilename,
      sha256: res.headers.get("X-Content-SHA256"),
    };
  },
};
