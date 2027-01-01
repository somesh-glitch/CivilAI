import type {
  ChangeImpactRecord,
  ElementChangeEvent,
  ElementTraceability,
  IssueItem,
  RevisionImpactReport,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

async function req<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    let msg = `Coordination request failed (${res.status})`;
    try {
      const body = (await res.json()) as { message?: string };
      if (body.message) msg = body.message;
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const coordinationApi = {
  getImpactReport: (token: string, projectId: string, revisionId: string) =>
    req<RevisionImpactReport>(
      `/projects/${projectId}/coordination/revisions/${revisionId}/impact`,
      token,
    ),

  analyzeImpact: (
    token: string,
    projectId: string,
    newRevisionId: string,
    previousRevisionId?: string | null,
  ) =>
    req<RevisionImpactReport>(`/projects/${projectId}/coordination/analyze-impact`, token, {
      method: "POST",
      body: JSON.stringify({
        new_revision_id: newRevisionId,
        previous_revision_id: previousRevisionId ?? null,
      }),
    }),

  listNotifications: (token: string, projectId: string, unreadOnly = false) =>
    req<ChangeImpactRecord[]>(
      `/projects/${projectId}/coordination/notifications?unread_only=${unreadOnly}`,
      token,
    ),

  acknowledgeImpact: (
    token: string,
    projectId: string,
    impactId: string,
    reviewStatus: "ACKNOWLEDGED" | "RESOLVED" = "ACKNOWLEDGED",
    note?: string,
  ) =>
    req<ChangeImpactRecord>(`/projects/${projectId}/coordination/impacts/${impactId}`, token, {
      method: "PATCH",
      body: JSON.stringify({ review_status: reviewStatus, acknowledgement_note: note ?? null }),
    }),

  getElementTraceability: (token: string, projectId: string, elementId: string) =>
    req<ElementTraceability>(
      `/projects/${projectId}/coordination/elements/${elementId}/traceability`,
      token,
    ),

  listChangeHistory: (token: string, projectId: string) =>
    req<ElementChangeEvent[]>(`/projects/${projectId}/coordination/change-history`, token),

  listIssues: (token: string, projectId: string) =>
    req<IssueItem[]>(`/projects/${projectId}/issues`, token),
};
