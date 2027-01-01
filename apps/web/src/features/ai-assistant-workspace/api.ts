import type { ApiErrorBody } from "../../lib/types";
import type {
  AssistantCapabilitiesResponse,
  AssistantChatResponse,
  ChatTurn,
  ProjectContextSnapshot,
  ToolDefinitionResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class AssistantApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "AssistantApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.correlationId = body?.correlation_id;
  }
}

async function parseError(res: Response): Promise<AssistantApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new AssistantApiError(res.status, errBody, `Assistant request failed with status ${res.status}`);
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

function assistantPath(projectId: string, revisionId: string, suffix: string): string {
  return `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/assistant${suffix}`;
}

export const aiAssistantApi = {
  async getCapabilities(): Promise<AssistantCapabilitiesResponse> {
    const res = await fetch(`${API_BASE}/assistant/capabilities`);
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as AssistantCapabilitiesResponse;
  },

  async getContext(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<ProjectContextSnapshot> {
    const res = await fetch(assistantPath(projectId, revisionId, "/context"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ProjectContextSnapshot;
  },

  async listTools(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<ToolDefinitionResponse[]> {
    const res = await fetch(assistantPath(projectId, revisionId, "/tools"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ToolDefinitionResponse[];
  },

  async sendChat(
    projectId: string,
    revisionId: string,
    payload: {
      message: string;
      history: ChatTurn[];
      structured_inputs?: Record<string, unknown>;
      requested_tool?: string | null;
    },
    token: string,
  ): Promise<AssistantChatResponse> {
    const res = await fetch(assistantPath(projectId, revisionId, "/chat"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as AssistantChatResponse;
  },
};
