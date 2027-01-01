import type { ApiErrorBody } from "../../lib/types";
import type {
  CoordinateTransformRequest,
  CoordinateTransformResponse,
  CrsInspectResponse,
  GisCalculationEnvelope,
  GisCapabilitiesResponse,
  GisFeatureCollectionResponse,
  ParcelImportRequest,
  ParcelImportResponse,
  SetbackCheckRequest,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class GisApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;
  details?: Record<string, unknown>;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "GisApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.correlationId = body?.correlation_id;
    this.details = body?.details;
  }
}

async function parseError(res: Response): Promise<GisApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new GisApiError(res.status, errBody, `GIS request failed with status ${res.status}`);
}

function gisPath(projectId: string, revisionId: string, suffix: string): string {
  return `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/gis${suffix}`;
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

export const gisApi = {
  async getCapabilities(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<GisCapabilitiesResponse> {
    const res = await fetch(gisPath(projectId, revisionId, "/capabilities"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as GisCapabilitiesResponse;
  },

  async getFeatures(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<GisFeatureCollectionResponse> {
    const res = await fetch(gisPath(projectId, revisionId, "/features"), {
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as GisFeatureCollectionResponse;
  },

  async inspectFileCrs(
    projectId: string,
    revisionId: string,
    file: File,
    token: string,
  ): Promise<CrsInspectResponse> {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(gisPath(projectId, revisionId, "/crs/inspect"), {
      method: "POST",
      headers: authHeaders(token),
      body: form,
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CrsInspectResponse;
  },

  async uploadParcelFile(
    projectId: string,
    revisionId: string,
    params: {
      file: File;
      projectedEpsg: number;
      sourceEpsg?: number | null;
      parcelName?: string;
      minSetbackM?: number | null;
      allowCrsOverride?: boolean;
      isSyntheticDemo: boolean;
    },
    token: string,
  ): Promise<ParcelImportResponse> {
    const form = new FormData();
    form.append("file", params.file);
    form.append("projected_epsg", String(params.projectedEpsg));
    if (params.sourceEpsg != null) {
      form.append("source_epsg", String(params.sourceEpsg));
    }
    if (params.parcelName?.trim()) {
      form.append("parcel_name", params.parcelName.trim());
    }
    if (params.minSetbackM != null && !Number.isNaN(params.minSetbackM)) {
      form.append("min_setback_m", String(params.minSetbackM));
    }
    form.append("allow_crs_override", String(Boolean(params.allowCrsOverride)));
    form.append("is_synthetic_demo", String(params.isSyntheticDemo));

    const res = await fetch(gisPath(projectId, revisionId, "/parcels/upload"), {
      method: "POST",
      headers: authHeaders(token),
      body: form,
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ParcelImportResponse;
  },

  async importParcelGeoJson(
    projectId: string,
    revisionId: string,
    payload: ParcelImportRequest,
    token: string,
  ): Promise<ParcelImportResponse> {
    const res = await fetch(gisPath(projectId, revisionId, "/parcels/import"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ParcelImportResponse;
  },

  async transformCoordinates(
    projectId: string,
    revisionId: string,
    payload: CoordinateTransformRequest,
    token: string,
  ): Promise<CoordinateTransformResponse> {
    const res = await fetch(gisPath(projectId, revisionId, "/transform"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CoordinateTransformResponse;
  },

  async checkFootprintSetbacks(
    projectId: string,
    revisionId: string,
    payload: SetbackCheckRequest,
    token: string,
  ): Promise<GisCalculationEnvelope> {
    const res = await fetch(gisPath(projectId, revisionId, "/footprints/check"), {
      method: "POST",
      headers: authHeaders(token, true),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as GisCalculationEnvelope;
  },

  async probeExternalHazards(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<unknown> {
    const res = await fetch(gisPath(projectId, revisionId, "/external-hazards"), {
      method: "POST",
      headers: authHeaders(token),
    });
    if (!res.ok) throw await parseError(res);
    return res.json();
  },
};
