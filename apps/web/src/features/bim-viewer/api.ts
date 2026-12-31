import type { ApiErrorBody } from "../../lib/types";
import type {
  BimActionResult,
  BimElement,
  BimModelMetadata,
  ConceptBuildingInput,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class BimApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;
  details?: Record<string, unknown>;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "BimApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.correlationId = body?.correlation_id;
    this.details = body?.details;
  }
}

async function parseError(res: Response): Promise<BimApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new BimApiError(res.status, errBody, `BIM request failed with status ${res.status}`);
}

function authHeaders(token: string, extra?: Record<string, string>): Headers {
  const headers = new Headers(extra);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  return headers;
}

function normalizeElement(raw: Record<string, unknown>): BimElement {
  return {
    element_id: String(raw.element_id ?? raw.id ?? ""),
    ifc_global_id: String(raw.ifc_global_id ?? raw.global_id ?? ""),
    ifc_class: String(raw.ifc_class ?? "IfcBuildingElement"),
    category: String(raw.category ?? "Uncategorized"),
    name: raw.name != null ? String(raw.name) : null,
    storey_name: raw.storey_name != null ? String(raw.storey_name) : null,
    material_name: raw.material_name != null ? String(raw.material_name) : null,
    change_type: String(raw.change_type ?? "ADDED"),
    validation_status: String(raw.validation_status ?? "NOT_RUN") as BimElement["validation_status"],
    data_origin: String(raw.data_origin ?? "USER_UPLOAD"),
    properties_json:
      raw.properties_json && typeof raw.properties_json === "object"
        ? (raw.properties_json as Record<string, unknown>)
        : raw.properties && typeof raw.properties === "object"
          ? (raw.properties as Record<string, unknown>)
          : {},
    qto_json:
      raw.qto_json && typeof raw.qto_json === "object"
        ? (raw.qto_json as Record<string, unknown>)
        : raw.base_quantities && typeof raw.base_quantities === "object"
          ? (raw.base_quantities as Record<string, unknown>)
          : {},
    bbox_min_json: Array.isArray(raw.bbox_min_json) ? (raw.bbox_min_json as number[]) : null,
    bbox_max_json: Array.isArray(raw.bbox_max_json) ? (raw.bbox_max_json as number[]) : null,
  };
}

export const bimApi = {
  async getModel(projectId: string, revisionId: string, token: string): Promise<BimModelMetadata> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/bim/model`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as BimModelMetadata;
  },

  async getArtifact(projectId: string, revisionId: string, token: string): Promise<ArrayBuffer> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/bim/artifact`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    return res.arrayBuffer();
  },

  async uploadIfc(
    projectId: string,
    revisionId: string,
    file: File,
    token: string,
  ): Promise<BimActionResult> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/bim/upload`,
      {
        method: "POST",
        headers: authHeaders(token),
        body: formData,
      },
    );
    if (!res.ok) throw await parseError(res);
    const raw = (await res.json()) as Record<string, unknown>;
    const model = (raw.bim_model ?? raw.model ?? raw) as BimModelMetadata;
    return {
      ...raw,
      model,
      element_count: typeof model?.element_count === "number" ? model.element_count : undefined,
      warnings: Array.isArray(raw.warnings) ? raw.warnings : undefined,
      data_origin: typeof raw.data_origin === "string" ? raw.data_origin : undefined,
    } as BimActionResult;
  },

  async generateConcept(
    projectId: string,
    revisionId: string,
    payload: ConceptBuildingInput,
    token: string,
  ): Promise<BimActionResult> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/bim/generate-concept`,
      {
        method: "POST",
        headers: authHeaders(token, { "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseError(res);
    const raw = (await res.json()) as Record<string, unknown>;
    const model = (raw.bim_model ?? raw.model ?? raw) as BimModelMetadata;
    return {
      ...raw,
      model,
      element_count: typeof model?.element_count === "number" ? model.element_count : undefined,
      warnings: Array.isArray(raw.warnings) ? raw.warnings : undefined,
      data_origin: typeof raw.data_origin === "string" ? raw.data_origin : undefined,
    } as BimActionResult;
  },

  async listElements(
    projectId: string,
    revisionId: string,
    token: string,
    limit = 500,
  ): Promise<BimElement[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/elements?limit=${limit}`,
      { headers: authHeaders(token) },
    );
    if (!res.ok) throw await parseError(res);
    const data: unknown = await res.json();
    const list = Array.isArray(data)
      ? data
      : data && typeof data === "object" && Array.isArray((data as { items?: unknown[] }).items)
        ? (data as { items: unknown[] }).items
        : [];
    return list
      .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
      .map(normalizeElement);
  },
};
