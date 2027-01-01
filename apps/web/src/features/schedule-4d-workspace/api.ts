import type { ApiErrorBody } from "../../lib/types";
import type {
  BimElementRow,
  CalendarType,
  CpmResultResponse,
  PrimaveraCompatibilityReport,
  ResourceOptimizeResponse,
  ScheduleDependency,
  ScheduleDetail,
  ScheduleExportFormat,
  ScheduleSummary,
  ScheduleTask,
  ScheduleValidationReport,
  TaskFormInput,
  TimelineStateResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class ScheduleApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.message ?? fallback);
    this.name = "ScheduleApiError";
    this.status = status;
    this.code = body?.error_code ?? `HTTP_${status}`;
    this.details = body?.details ?? {};
  }
}

async function parseError(res: Response): Promise<ScheduleApiError> {
  let errBody: ApiErrorBody | null = null;
  try {
    errBody = (await res.json()) as ApiErrorBody;
  } catch {
    errBody = null;
  }
  return new ScheduleApiError(res.status, errBody, `Schedule request failed (${res.status})`);
}

function headers(token: string, json = false): Headers {
  const h = new Headers();
  if (token) h.set("Authorization", `Bearer ${token}`);
  if (json) h.set("Content-Type", "application/json");
  return h;
}

export const schedule4dApi = {
  async listSchedules(projectId: string, revisionId: string, token: string): Promise<ScheduleSummary[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/schedules`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleSummary[];
  },

  async createSchedule(
    projectId: string,
    revisionId: string,
    token: string,
    input: { name: string; description?: string | null; start_date: string; calendar_type: CalendarType },
  ): Promise<ScheduleSummary> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/schedules`,
      { method: "POST", headers: headers(token, true), body: JSON.stringify(input) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleSummary;
  },

  async createDemoCommercialSchedule(
    projectId: string,
    revisionId: string,
    token: string,
    input: { name?: string; start_date?: string; calendar_type?: CalendarType; auto_map_ifc_elements?: boolean } = {},
  ): Promise<ScheduleDetail> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/schedules/demo-commercial`,
      { method: "POST", headers: headers(token, true), body: JSON.stringify(input) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleDetail;
  },

  async getScheduleDetail(scheduleId: string, token: string): Promise<ScheduleDetail> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}`, {
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleDetail;
  },

  async deleteSchedule(scheduleId: string, token: string): Promise<void> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}`, {
      method: "DELETE",
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
  },

  async createTask(scheduleId: string, token: string, input: TaskFormInput): Promise<ScheduleTask> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/tasks`, {
      method: "POST",
      headers: headers(token, true),
      body: JSON.stringify(input),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleTask;
  },

  async updateTask(
    scheduleId: string,
    taskId: string,
    token: string,
    input: Partial<TaskFormInput>,
  ): Promise<ScheduleTask> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/tasks/${encodeURIComponent(taskId)}`,
      { method: "PATCH", headers: headers(token, true), body: JSON.stringify(input) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleTask;
  },

  async deleteTask(scheduleId: string, taskId: string, token: string): Promise<void> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/tasks/${encodeURIComponent(taskId)}`,
      { method: "DELETE", headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
  },

  async replaceTaskElements(
    scheduleId: string,
    taskId: string,
    token: string,
    elementIds: string[],
  ): Promise<ScheduleTask> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/tasks/${encodeURIComponent(taskId)}/elements`,
      {
        method: "PUT",
        headers: headers(token, true),
        body: JSON.stringify({ element_ids: elementIds }),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleTask;
  },

  async createDependency(
    scheduleId: string,
    token: string,
    input: { predecessor_task_id: string; successor_task_id: string; dep_type: string; lag_days: number },
  ): Promise<ScheduleDependency> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/dependencies`, {
      method: "POST",
      headers: headers(token, true),
      body: JSON.stringify(input),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleDependency;
  },

  async deleteDependency(scheduleId: string, dependencyId: string, token: string): Promise<void> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/dependencies/${encodeURIComponent(dependencyId)}`,
      { method: "DELETE", headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
  },

  async computeCpm(scheduleId: string, token: string): Promise<CpmResultResponse> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/compute-cpm`, {
      method: "POST",
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as CpmResultResponse;
  },

  async validateSchedule(scheduleId: string, token: string): Promise<ScheduleValidationReport> {
    const res = await fetch(`${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/validate`, {
      method: "POST",
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ScheduleValidationReport;
  },

  async optimizeResources(
    scheduleId: string,
    token: string,
    resourceLimits: Record<string, number>,
  ): Promise<ResourceOptimizeResponse> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/optimize-resources`,
      {
        method: "POST",
        headers: headers(token, true),
        body: JSON.stringify({ resource_limits: resourceLimits, max_time_seconds: 10 }),
      },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as ResourceOptimizeResponse;
  },

  async getTimelineState(
    scheduleId: string,
    targetDate: string,
    token: string,
  ): Promise<TimelineStateResponse> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/timeline-state?date=${encodeURIComponent(targetDate)}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as TimelineStateResponse;
  },

  async downloadExport(
    scheduleId: string,
    fmt: ScheduleExportFormat,
    token: string,
  ): Promise<{ blob: Blob; filename: string; sha256: string | null }> {
    const res = await fetch(
      `${API_BASE}/schedules/${encodeURIComponent(scheduleId)}/export?format=${encodeURIComponent(fmt)}`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") ?? "";
    const match = disp.match(/filename="?([^"]+)"?/i);
    return {
      blob,
      filename: match?.[1] ?? `schedule.${fmt === "p6_xml_draft" ? "xml" : fmt === "p6_csv" ? "csv" : fmt}`,
      sha256: res.headers.get("X-Content-SHA256"),
    };
  },

  async getPrimaveraCompatibility(token: string): Promise<PrimaveraCompatibilityReport> {
    const res = await fetch(`${API_BASE}/schedules/primavera-compatibility`, {
      headers: headers(token),
    });
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as PrimaveraCompatibilityReport;
  },

  async listRevisionElements(
    projectId: string,
    revisionId: string,
    token: string,
  ): Promise<BimElementRow[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revisionId)}/elements?limit=500`,
      { headers: headers(token) },
    );
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as BimElementRow[];
  },
};
