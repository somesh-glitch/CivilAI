import type {
  ApiErrorBody,
  AuthResponse,
  AuditEvent,
  Building,
  HealthResponse,
  ModuleStatusInfo,
  Project,
  ProjectCreateInput,
  ProjectSummary,
  ProjectUpdateInput,
  Revision,
  User,
  UserRole,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class ApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.correlationId = body?.correlation_id;
  }
}

async function request<T>(path: string, options: RequestInit = {}, token?: string | null): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let errBody: ApiErrorBody | null = null;
    try {
      errBody = (await res.json()) as ApiErrorBody;
    } catch {
      errBody = null;
    }
    throw new ApiError(res.status, errBody, `Request failed with status ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/health"),
  modulesStatus: () => request<{ modules: ModuleStatusInfo[] }>("/modules/status"),

  register: (input: {
    email: string;
    full_name: string;
    password: string;
    global_role: UserRole;
    license_ref?: string | null;
  }) =>
    request<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  login: (input: { email: string; password: string }) =>
    request<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  me: (token: string) => request<User>("/auth/me", {}, token),

  listProjects: (token: string) => request<Project[]>("/projects", {}, token),
  getProject: (token: string, projectId: string) => request<Project>(`/projects/${projectId}`, {}, token),
  createProject: (token: string, input: ProjectCreateInput) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify(input) }, token),
  updateProject: (token: string, projectId: string, input: ProjectUpdateInput) =>
    request<Project>(`/projects/${projectId}`, { method: "PATCH", body: JSON.stringify(input) }, token),
  archiveProject: (token: string, projectId: string) =>
    request<{ status: string; project_id: string }>(`/projects/${projectId}`, { method: "DELETE" }, token),

  getProjectSummary: (token: string, projectId: string) =>
    request<ProjectSummary>(`/projects/${projectId}/summary`, {}, token),

  listRevisions: (token: string, projectId: string) =>
    request<Revision[]>(`/projects/${projectId}/revisions`, {}, token),
  createRevision: (
    token: string,
    projectId: string,
    input: { parent_revision_id?: string | null; label: string; change_summary?: string | null },
  ) =>
    request<Revision>(`/projects/${projectId}/revisions`, { method: "POST", body: JSON.stringify(input) }, token),

  listBuildings: (token: string, projectId: string) =>
    request<Building[]>(`/projects/${projectId}/buildings`, {}, token),
  createBuilding: (
    token: string,
    projectId: string,
    input: {
      name: string;
      building_type: string;
      revision_id?: string | null;
      storey_count?: number | null;
      gross_floor_area_m2?: number | null;
      height_m?: number | null;
      notes?: string | null;
    },
  ) =>
    request<Building>(`/projects/${projectId}/buildings`, { method: "POST", body: JSON.stringify(input) }, token),

  listAuditEvents: (token: string, projectId: string) =>
    request<AuditEvent[]>(`/projects/${projectId}/audit-events`, {}, token),

  probeOpenSeesStub: (token: string, projectId: string, revisionId: string) =>
    request<unknown>(
      `/projects/${projectId}/revisions/${revisionId}/structural/opensees/analyze`,
      { method: "POST" },
      token,
    ),

  probePhotogrammetryStub: (token: string, projectId: string, revisionId: string) =>
    request<unknown>(
      `/projects/${projectId}/revisions/${revisionId}/photogrammetry/datasets/demo/reconstruct`,
      { method: "POST" },
      token,
    ),
};
