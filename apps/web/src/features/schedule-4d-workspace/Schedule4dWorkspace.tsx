import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Cpu,
  Download,
  Flag,
  Layers,
  Link2,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Trash2,
} from "lucide-react";
import { schedule4dApi, ScheduleApiError } from "./api";
import { GanttChart } from "./GanttChart";
import type {
  CalendarType,
  ResourceOptimizeResponse,
  Schedule4dWorkspaceProps,
  ScheduleExportFormat,
  ScheduleTask,
  TaskFormInput,
} from "./types";

type TabId = "gantt" | "activities" | "validation" | "mapping" | "export";

function shiftIsoDate(iso: string, deltaDays: number): string {
  const parts = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + deltaDays));
  return dt.toISOString().slice(0, 10);
}

export function Schedule4dWorkspace({
  projectId,
  revisionId,
  token,
  onDataUpdated,
}: Schedule4dWorkspaceProps) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabId>("gantt");
  const [selectedScheduleId, setSelectedScheduleId] = useState<string | null>(null);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusInfo, setStatusInfo] = useState<string | null>(null);

  // Create schedule form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newSchedName, setNewSchedName] = useState("");
  const [newSchedStart, setNewSchedStart] = useState("2027-01-04");
  const [newSchedCal, setNewSchedCal] = useState<CalendarType>("WORKING_DAYS_MON_FRI");

  // Activity form (add / edit)
  const [editingTaskId, setEditingTaskId] = useState<string | null>(null);
  const [wbsCode, setWbsCode] = useState("");
  const [taskName, setTaskName] = useState("");
  const [taskDesc, setTaskDesc] = useState("");
  const [isMilestone, setIsMilestone] = useState(false);
  const [durationStr, setDurationStr] = useState("");
  const [manualStart, setManualStart] = useState("");
  const [manualFinish, setManualFinish] = useState("");
  const [crewDemandStr, setCrewDemandStr] = useState("");

  // Dependency form
  const [predId, setPredId] = useState("");
  const [succId, setSuccId] = useState("");
  const [lagDaysStr, setLagDaysStr] = useState("0");

  // 4D timeline scrubber
  const [targetDate, setTargetDate] = useState<string>("2027-01-20");

  // OR-Tools state
  const [crewLimitStr, setCrewLimitStr] = useState("8");
  const [optResult, setOptResult] = useState<ResourceOptimizeResponse | null>(null);

  // IFC element mapping state
  const [mappingTaskId, setMappingTaskId] = useState<string>("");
  const [selectedElementIds, setSelectedElementIds] = useState<string[]>([]);
  const [elemCategoryFilter, setElemCategoryFilter] = useState<string>("");

  // Export feedback
  const [lastExportMeta, setLastExportMeta] = useState<{ filename: string; sha256: string | null } | null>(null);

  const canQuery = Boolean(token && projectId && revisionId);

  const schedulesQ = useQuery({
    queryKey: ["schedules", projectId, revisionId],
    queryFn: () => schedule4dApi.listSchedules(projectId, revisionId!, token),
    enabled: canQuery,
  });

  const activeScheduleId = useMemo(() => {
    const list = schedulesQ.data ?? [];
    if (selectedScheduleId && list.some((s) => s.id === selectedScheduleId)) {
      return selectedScheduleId;
    }
    return list[0]?.id ?? null;
  }, [schedulesQ.data, selectedScheduleId]);

  const detailQ = useQuery({
    queryKey: ["schedule-detail", activeScheduleId],
    queryFn: () => schedule4dApi.getScheduleDetail(activeScheduleId!, token),
    enabled: Boolean(token && activeScheduleId),
  });

  const primaveraQ = useQuery({
    queryKey: ["primavera-compatibility"],
    queryFn: () => schedule4dApi.getPrimaveraCompatibility(token),
    enabled: Boolean(token),
  });

  const elementsQ = useQuery({
    queryKey: ["revision-elements", projectId, revisionId],
    queryFn: () => schedule4dApi.listRevisionElements(projectId, revisionId!, token),
    enabled: Boolean(canQuery && activeTab === "mapping"),
  });

  const timelineQ = useQuery({
    queryKey: ["schedule-timeline", activeScheduleId, targetDate],
    queryFn: () => schedule4dApi.getTimelineState(activeScheduleId!, targetDate, token),
    enabled: Boolean(
      token &&
        activeScheduleId &&
        targetDate &&
        detailQ.data?.tasks.some((t) => t.element_ids.length > 0 && t.planned_start_date && t.planned_finish_date),
    ),
    retry: false,
  });

  const detail = detailQ.data ?? null;
  const tasks = detail?.tasks ?? [];
  const deps = detail?.dependencies ?? [];
  const validation = detail?.validation ?? null;

  const selectedTask = useMemo(
    () => tasks.find((t) => t.id === selectedTaskId) ?? null,
    [tasks, selectedTaskId],
  );

  const timelineCounts = useMemo(() => {
    const states = Object.values(timelineQ.data?.element_states ?? {});
    return {
      completed: states.filter((s) => s === "COMPLETED").length,
      inProgress: states.filter((s) => s === "IN_PROGRESS").length,
      notStarted: states.filter((s) => s === "NOT_STARTED").length,
    };
  }, [timelineQ.data]);

  function refreshAll() {
    queryClient.invalidateQueries({ queryKey: ["schedules", projectId, revisionId] });
    if (activeScheduleId) {
      queryClient.invalidateQueries({ queryKey: ["schedule-detail", activeScheduleId] });
      queryClient.invalidateQueries({ queryKey: ["schedule-timeline", activeScheduleId] });
    }
    onDataUpdated?.();
  }

  function handleError(err: unknown) {
    setStatusInfo(null);
    if (err instanceof ScheduleApiError) {
      setStatusError(`${err.code}: ${err.message}`);
    } else if (err instanceof Error) {
      setStatusError(err.message);
    } else {
      setStatusError("Unexpected scheduling error.");
    }
  }

  const demoMut = useMutation({
    mutationFn: () =>
      schedule4dApi.createDemoCommercialSchedule(projectId, revisionId!, token, {
        name: "Demo Commercial Building Sequence (Unapproved)",
        start_date: "2027-01-04",
        calendar_type: "WORKING_DAYS_MON_FRI",
        auto_map_ifc_elements: true,
      }),
    onSuccess: (res) => {
      setStatusError(null);
      setSelectedScheduleId(res.schedule.id);
      setTargetDate(res.schedule.start_date);
      setOptResult(null);
      const mappedCount = res.tasks.filter((t) => t.element_ids.length > 0).length;
      setStatusInfo(
        `Loaded DEMONSTRATION commercial-building sequence (${res.tasks.length} items, ${res.dependencies.length} FS links, ${mappedCount} activities auto-mapped to existing IFC elements). Marked UNAPPROVED_DRAFT.`,
      );
      refreshAll();
    },
    onError: handleError,
  });

  const createSchedMut = useMutation({
    mutationFn: () =>
      schedule4dApi.createSchedule(projectId, revisionId!, token, {
        name: newSchedName.trim(),
        start_date: newSchedStart,
        calendar_type: newSchedCal,
      }),
    onSuccess: (res) => {
      setStatusError(null);
      setSelectedScheduleId(res.id);
      setTargetDate(res.start_date);
      setShowCreateForm(false);
      setNewSchedName("");
      setOptResult(null);
      setStatusInfo(`Created empty draft schedule "${res.name}" (${res.approval_status}).`);
      refreshAll();
    },
    onError: handleError,
  });

  const saveTaskMut = useMutation({
    mutationFn: async () => {
      if (!activeScheduleId) throw new Error("No schedule selected.");
      const parsedDuration =
        durationStr.trim() === "" ? null : Number.parseInt(durationStr.trim(), 10);
      if (parsedDuration !== null && (Number.isNaN(parsedDuration) || parsedDuration < 0)) {
        throw new Error("Duration must be a non-negative integer (or left blank to test missing duration validation).");
      }
      const crewQty = crewDemandStr.trim() ? Number.parseInt(crewDemandStr.trim(), 10) : null;
      const resourceDemand =
        crewQty !== null && !Number.isNaN(crewQty) && crewQty > 0 ? { crew: crewQty } : null;

      const body: TaskFormInput = {
        wbs_code: wbsCode.trim(),
        name: taskName.trim(),
        description: taskDesc.trim() || null,
        is_milestone: isMilestone,
        duration_days: isMilestone && parsedDuration === null ? 0 : parsedDuration,
        manual_start_date: manualStart.trim() || null,
        manual_finish_date: manualFinish.trim() || null,
        resource_demand_json: resourceDemand,
      };
      if (editingTaskId) {
        return schedule4dApi.updateTask(activeScheduleId, editingTaskId, token, body);
      }
      return schedule4dApi.createTask(activeScheduleId, token, body);
    },
    onSuccess: (saved) => {
      setStatusError(null);
      setStatusInfo(
        editingTaskId
          ? `Updated activity ${saved.wbs_code} — ${saved.name}.`
          : `Added activity ${saved.wbs_code} — ${saved.name}.`,
      );
      resetTaskForm();
      refreshAll();
    },
    onError: handleError,
  });

  const deleteTaskMut = useMutation({
    mutationFn: (taskId: string) => schedule4dApi.deleteTask(activeScheduleId!, taskId, token),
    onSuccess: () => {
      setStatusError(null);
      setStatusInfo("Deleted activity and its linked dependencies/elements.");
      if (selectedTaskId) setSelectedTaskId(null);
      refreshAll();
    },
    onError: handleError,
  });

  const addDepMut = useMutation({
    mutationFn: () =>
      schedule4dApi.createDependency(activeScheduleId!, token, {
        predecessor_task_id: predId,
        successor_task_id: succId,
        dep_type: "FS",
        lag_days: Math.max(0, Number.parseInt(lagDaysStr || "0", 10) || 0),
      }),
    onSuccess: (dep) => {
      setStatusError(null);
      setStatusInfo(
        `Added FS dependency ${dep.predecessor_wbs_code ?? ""} → ${dep.successor_wbs_code ?? ""} (lag +${dep.lag_days}d).`,
      );
      refreshAll();
    },
    onError: handleError,
  });

  const deleteDepMut = useMutation({
    mutationFn: (depId: string) => schedule4dApi.deleteDependency(activeScheduleId!, depId, token),
    onSuccess: () => {
      setStatusError(null);
      setStatusInfo("Removed dependency.");
      refreshAll();
    },
    onError: handleError,
  });

  const cpmMut = useMutation({
    mutationFn: () => schedule4dApi.computeCpm(activeScheduleId!, token),
    onSuccess: (res) => {
      setStatusError(null);
      setStatusInfo(
        `CPM computed via ${res.solver_engine}: duration ${res.project_duration_days} day(s), ${res.critical_task_ids.length} critical item(s).`,
      );
      refreshAll();
    },
    onError: handleError,
  });

  const validateMut = useMutation({
    mutationFn: () => schedule4dApi.validateSchedule(activeScheduleId!, token),
    onSuccess: (rep) => {
      setStatusError(null);
      setStatusInfo(
        `Validation complete: ${rep.error_count} error(s), ${rep.warning_count} warning(s), ${rep.info_count} info note(s).`,
      );
      refreshAll();
    },
    onError: handleError,
  });

  const ortoolsMut = useMutation({
    mutationFn: () => {
      const cap = Number.parseInt(crewLimitStr.trim(), 10);
      if (Number.isNaN(cap) || cap <= 0) {
        throw new Error("Crew resource limit must be a positive integer.");
      }
      return schedule4dApi.optimizeResources(activeScheduleId!, token, { crew: cap });
    },
    onSuccess: (res) => {
      setStatusError(null);
      setOptResult(res);
      setStatusInfo(
        `OR-Tools CP-SAT status: ${res.status} (${res.unconstrained_duration_days}d unconstrained → ${res.optimized_duration_days ?? "N/A"}d leveled).`,
      );
      refreshAll();
    },
    onError: handleError,
  });

  const linkElementsMut = useMutation({
    mutationFn: () =>
      schedule4dApi.replaceTaskElements(activeScheduleId!, mappingTaskId, token, selectedElementIds),
    onSuccess: (updated) => {
      setStatusError(null);
      setStatusInfo(`Updated 4D IFC links for ${updated.wbs_code}: ${updated.element_ids.length} element(s) mapped.`);
      refreshAll();
    },
    onError: handleError,
  });

  async function handleExport(fmt: ScheduleExportFormat) {
    if (!activeScheduleId) return;
    try {
      const { blob, filename, sha256 } = await schedule4dApi.downloadExport(activeScheduleId, fmt, token);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setLastExportMeta({ filename, sha256 });
      setStatusError(null);
      setStatusInfo(`Exported ${filename}${sha256 ? ` (SHA-256: ${sha256.slice(0, 12)}…)` : ""}.`);
    } catch (err) {
      handleError(err);
    }
  }

  function resetTaskForm() {
    setEditingTaskId(null);
    setWbsCode("");
    setTaskName("");
    setTaskDesc("");
    setIsMilestone(false);
    setDurationStr("");
    setManualStart("");
    setManualFinish("");
    setCrewDemandStr("");
  }

  function startEditTask(t: ScheduleTask) {
    setEditingTaskId(t.id);
    setWbsCode(t.wbs_code);
    setTaskName(t.name);
    setTaskDesc(t.description ?? "");
    setIsMilestone(t.is_milestone);
    setDurationStr(t.duration_days === null ? "" : String(t.duration_days));
    setManualStart(t.manual_start_date ?? "");
    setManualFinish(t.manual_finish_date ?? "");
    setCrewDemandStr(t.resource_demand_json?.crew ? String(t.resource_demand_json.crew) : "");
    setActiveTab("activities");
  }

  function loadMappingTask(taskId: string) {
    setMappingTaskId(taskId);
    const t = tasks.find((row) => row.id === taskId);
    setSelectedElementIds(t ? [...t.element_ids] : []);
  }

  const filteredElements = useMemo(() => {
    const all = elementsQ.data ?? [];
    if (!elemCategoryFilter) return all;
    return all.filter((e) => e.category === elemCategoryFilter);
  }, [elementsQ.data, elemCategoryFilter]);

  const elementCategories = useMemo(
    () => Array.from(new Set((elementsQ.data ?? []).map((e) => e.category))).sort(),
    [elementsQ.data],
  );

  if (!revisionId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-6 text-xs text-slate-400">
        Select or create a project revision to manage construction schedules and 4D BIM links.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Mandatory Unapproved Programme Disclaimer */}
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/35 p-3.5 text-xs text-amber-100">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div className="space-y-1">
          <div className="font-semibold tracking-wide text-amber-300">
            UNAPPROVED DRAFT PROGRAMME — NOT AN APPROVED CONSTRUCTION BASELINE
          </div>
          <p className="text-amber-200/90">
            All schedules computed here (NetworkX CPM, OR-Tools CP-SAT, Pandas exports) are planning drafts only and
            must be reviewed and approved outside this prototype before contractual or site execution.
          </p>
        </div>
      </div>

      {/* Demo Data Banner (only when active schedule uses sample sequence) */}
      {detail?.schedule.is_demo_data && (
        <div className="flex items-start gap-2.5 rounded-xl border border-sky-500/40 bg-sky-950/40 p-3 text-xs text-sky-100">
          <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />
          <div>
            <strong className="text-sky-300">DEMONSTRATION DATA:</strong>{" "}
            {detail.demo_label ?? "Sample commercial-building construction sequence. Not verified project inputs."}
          </div>
        </div>
      )}

      {/* Schedule Selector & Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Calendar className="h-4 w-4 text-cyan-400" />
            <label htmlFor="schedule-select" className="text-slate-400">
              Schedule:
            </label>
            <select
              id="schedule-select"
              value={activeScheduleId ?? ""}
              onChange={(e) => {
                setSelectedScheduleId(e.target.value || null);
                setSelectedTaskId(null);
                setOptResult(null);
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              {(schedulesQ.data?.length ?? 0) === 0 && <option value="">No schedules yet</option>}
              {schedulesQ.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} {s.is_demo_data ? "[DEMO]" : ""} ({s.start_date})
                </option>
              ))}
            </select>
          </div>
          {activeScheduleId && (
            <button
              type="button"
              onClick={() => cpmMut.mutate()}
              disabled={cpmMut.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${cpmMut.isPending ? "animate-spin" : ""}`} />
              Compute CPM
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => demoMut.mutate()}
            disabled={demoMut.isPending}
            className="flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-950/60 px-3 py-1.5 font-medium text-sky-200 hover:bg-sky-900/60 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            Load Demo Commercial Sequence
          </button>
          <button
            type="button"
            onClick={() => setShowCreateForm((v) => !v)}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-slate-200 hover:bg-slate-700"
          >
            <Plus className="h-3.5 w-3.5" />
            New Schedule
          </button>
        </div>
      </div>

      {showCreateForm && (
        <div className="grid gap-3 rounded-xl border border-slate-700 bg-slate-900/80 p-4 text-xs md:grid-cols-4">
          <input
            type="text"
            placeholder="Schedule name"
            value={newSchedName}
            onChange={(e) => setNewSchedName(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          />
          <input
            type="date"
            value={newSchedStart}
            onChange={(e) => setNewSchedStart(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          />
          <select
            value={newSchedCal}
            onChange={(e) => setNewSchedCal(e.target.value as CalendarType)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          >
            <option value="WORKING_DAYS_MON_FRI">Working Days (Mon–Fri)</option>
            <option value="CALENDAR_DAYS">Calendar Days (7-day)</option>
          </select>
          <button
            type="button"
            disabled={!newSchedName.trim() || createSchedMut.isPending}
            onClick={() => createSchedMut.mutate()}
            className="rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            Create Draft Schedule
          </button>
        </div>
      )}

      {statusError && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{statusError}</span>
        </div>
      )}
      {statusInfo && (
        <div className="flex items-start gap-2 rounded-xl border border-emerald-500/40 bg-emerald-950/35 px-3.5 py-2.5 text-xs text-emerald-200">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
          <span>{statusInfo}</span>
        </div>
      )}

      {!detail && (
        <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-10 text-center text-xs text-slate-400">
          No schedule exists yet for this revision. Click{" "}
          <strong className="text-sky-300">Load Demo Commercial Sequence</strong> for an explicitly labeled
          demonstration programme, or create a blank draft schedule.
        </div>
      )}

      {detail && validation && (
        <>
          {/* KPI Summary Strip (Pandas Analytics) */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Activities</div>
              <div className="mt-1 text-lg font-semibold text-slate-100">{validation.summary.total_activities}</div>
              <div className="text-[10px] text-slate-500">{validation.summary.task_count} tasks</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Milestones</div>
              <div className="mt-1 text-lg font-semibold text-amber-300">{validation.summary.milestone_count}</div>
              <div className="text-[10px] text-slate-500">0-day gates</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Project Duration</div>
              <div className="mt-1 text-lg font-semibold text-cyan-300">
                {validation.summary.project_duration_days !== null
                  ? `${validation.summary.project_duration_days}d`
                  : "—"}
              </div>
              <div className="text-[10px] text-slate-500">{detail.schedule.calendar_type}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Critical Path</div>
              <div className="mt-1 text-lg font-semibold text-rose-300">{validation.summary.critical_count}</div>
              <div className="text-[10px] text-slate-500">{validation.summary.dependency_count} FS links</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Validation</div>
              <div
                className={`mt-1 text-lg font-semibold ${
                  validation.error_count > 0 ? "text-rose-400" : validation.warning_count > 0 ? "text-amber-300" : "text-emerald-300"
                }`}
              >
                {validation.error_count}E / {validation.warning_count}W
              </div>
              <div className="text-[10px] text-slate-500">
                {validation.summary.missing_duration_count} missing dur
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Unlinked</div>
              <div className="mt-1 text-lg font-semibold text-slate-200">
                {validation.summary.logic_unlinked_count}L / {validation.summary.bim_unlinked_count}B
              </div>
              <div className="text-[10px] text-slate-500">Logic / IFC 4D</div>
            </div>
          </div>

          {/* Workspace Tabs */}
          <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2 text-xs">
            {(
              [
                ["gantt", "Gantt Chart & 4D"],
                ["activities", "Activities & Logic"],
                ["validation", "Validation & OR-Tools"],
                ["mapping", "4D IFC Mapping"],
                ["export", "Export & Primavera"],
              ] as [TabId, string][]
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`rounded-lg px-3 py-1.5 font-medium transition-colors ${
                  activeTab === id
                    ? "bg-cyan-600 text-white"
                    : "border border-slate-800 bg-slate-900/60 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* TAB 1: GANTT CHART & 4D TIMELINE */}
          {activeTab === "gantt" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-slate-300">4D Timeline Date:</span>
                  <button
                    type="button"
                    onClick={() => setTargetDate((d) => shiftIsoDate(d || detail.schedule.start_date, -5))}
                    className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-slate-200 hover:bg-slate-700"
                  >
                    −5d
                  </button>
                  <input
                    type="date"
                    aria-label="4D target date"
                    value={targetDate}
                    onChange={(e) => setTargetDate(e.target.value)}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => setTargetDate((d) => shiftIsoDate(d || detail.schedule.start_date, 5))}
                    className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-slate-200 hover:bg-slate-700"
                  >
                    +5d
                  </button>
                </div>
                <div className="flex items-center gap-3 text-[11px]">
                  <span className="text-emerald-300">Completed: {timelineCounts.completed}</span>
                  <span className="text-cyan-300">In Progress: {timelineCounts.inProgress}</span>
                  <span className="text-slate-400">Not Started: {timelineCounts.notStarted}</span>
                </div>
              </div>

              <GanttChart
                tasks={tasks}
                dependencies={deps}
                scheduleStartDate={detail.schedule.start_date}
                targetDate={targetDate}
                selectedTaskId={selectedTaskId}
                onSelectTask={(tid) => setSelectedTaskId(tid)}
              />

              {selectedTask && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-cyan-300">{selectedTask.wbs_code}</span>
                        <span className="font-semibold text-slate-100">{selectedTask.name}</span>
                        {selectedTask.is_milestone && (
                          <span className="inline-flex items-center gap-1 rounded bg-amber-950/70 px-1.5 py-0.5 text-[10px] text-amber-300">
                            <Flag className="h-3 w-3" /> Milestone
                          </span>
                        )}
                        {selectedTask.is_critical && (
                          <span className="rounded bg-rose-950/70 px-1.5 py-0.5 text-[10px] text-rose-300">
                            Critical
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-slate-400">{selectedTask.description || "No description provided."}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => startEditTask(selectedTask)}
                      className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                    >
                      Edit Activity
                    </button>
                  </div>
                  <div className="mt-3 grid gap-2 text-[11px] text-slate-300 md:grid-cols-4">
                    <div>
                      <span className="text-slate-500">Duration:</span>{" "}
                      {selectedTask.duration_days === null ? "MISSING" : `${selectedTask.duration_days}d`}
                    </div>
                    <div>
                      <span className="text-slate-500">Dates:</span>{" "}
                      {selectedTask.planned_start_date ?? selectedTask.manual_start_date ?? "—"} →{" "}
                      {selectedTask.planned_finish_date ?? selectedTask.manual_finish_date ?? "—"}
                    </div>
                    <div>
                      <span className="text-slate-500">Float (TF / FF):</span>{" "}
                      {selectedTask.total_float_days ?? "—"} / {selectedTask.free_float_days ?? "—"}
                    </div>
                    <div>
                      <span className="text-slate-500">Linked IFC Elements:</span> {selectedTask.element_ids.length}
                    </div>
                  </div>
                  <div className="mt-2 grid gap-2 text-[11px] text-slate-400 md:grid-cols-2">
                    <div>Predecessors: {selectedTask.predecessors.join(", ") || "None"}</div>
                    <div>Successors: {selectedTask.successors.join(", ") || "None"}</div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: ACTIVITIES & LOGIC */}
          {activeTab === "activities" && (
            <div className="space-y-4">
              {/* Add / Edit Activity Form */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <h3 className="mb-3 font-semibold text-slate-200">
                  {editingTaskId ? "Edit Construction Activity" : "Add Construction Activity / Milestone"}
                </h3>
                <div className="grid gap-2.5 md:grid-cols-4">
                  <input
                    type="text"
                    placeholder="WBS Code (e.g. 2.1)"
                    value={wbsCode}
                    onChange={(e) => setWbsCode(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="Activity name"
                    value={taskName}
                    onChange={(e) => setTaskName(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100 md:col-span-2"
                  />
                  <input
                    type="number"
                    min={0}
                    placeholder="Duration days (blank = missing)"
                    value={durationStr}
                    onChange={(e) => setDurationStr(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="Activity description"
                    value={taskDesc}
                    onChange={(e) => setTaskDesc(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100 md:col-span-2"
                  />
                  <input
                    type="date"
                    aria-label="Manual start date"
                    title="Optional manual start date"
                    value={manualStart}
                    onChange={(e) => setManualStart(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <input
                    type="date"
                    aria-label="Manual finish date"
                    title="Optional manual finish date"
                    value={manualFinish}
                    onChange={(e) => setManualFinish(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <input
                    type="number"
                    min={0}
                    placeholder="Crew demand (for OR-Tools)"
                    value={crewDemandStr}
                    onChange={(e) => setCrewDemandStr(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <label className="flex items-center gap-2 text-slate-300">
                    <input
                      type="checkbox"
                      checked={isMilestone}
                      onChange={(e) => {
                        setIsMilestone(e.target.checked);
                        if (e.target.checked) setDurationStr("0");
                      }}
                      className="accent-amber-400"
                    />
                    Milestone (0d)
                  </label>
                  <div className="flex items-center gap-2 md:col-span-2">
                    <button
                      type="button"
                      disabled={!wbsCode.trim() || !taskName.trim() || saveTaskMut.isPending}
                      onClick={() => saveTaskMut.mutate()}
                      className="rounded-lg bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
                    >
                      {editingTaskId ? "Save Changes" : "Add Activity"}
                    </button>
                    {editingTaskId && (
                      <button
                        type="button"
                        onClick={resetTaskForm}
                        className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-slate-300 hover:bg-slate-700"
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                </div>
              </div>

              {/* Dependency Creator */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <h3 className="mb-3 flex items-center gap-1.5 font-semibold text-slate-200">
                  <Link2 className="h-4 w-4 text-cyan-400" /> Add Finish-to-Start (FS) Dependency
                </h3>
                <div className="grid gap-2.5 md:grid-cols-4">
                  <select
                    aria-label="Predecessor activity"
                    value={predId}
                    onChange={(e) => setPredId(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  >
                    <option value="">Select predecessor…</option>
                    {tasks.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.wbs_code} — {t.name}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Successor activity"
                    value={succId}
                    onChange={(e) => setSuccId(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  >
                    <option value="">Select successor…</option>
                    {tasks.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.wbs_code} — {t.name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="number"
                    min={0}
                    placeholder="Lag days (>= 0)"
                    value={lagDaysStr}
                    onChange={(e) => setLagDaysStr(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                  />
                  <button
                    type="button"
                    disabled={!predId || !succId || addDepMut.isPending}
                    onClick={() => addDepMut.mutate()}
                    className="rounded-lg bg-slate-700 px-3 py-1.5 font-medium text-white hover:bg-slate-600 disabled:opacity-50"
                  >
                    Add FS Dependency
                  </button>
                </div>
              </div>

              {/* Activities Table */}
              <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                <table className="w-full text-left text-[11px] text-slate-300">
                  <thead className="border-b border-slate-800 bg-slate-900/90 text-slate-400">
                    <tr>
                      <th className="px-3 py-2">WBS</th>
                      <th className="px-3 py-2">Activity / Description</th>
                      <th className="px-3 py-2">Type</th>
                      <th className="px-3 py-2">Dur</th>
                      <th className="px-3 py-2">Planned Start / Finish</th>
                      <th className="px-3 py-2">Predecessors</th>
                      <th className="px-3 py-2">Successors</th>
                      <th className="px-3 py-2">TF</th>
                      <th className="px-3 py-2">IFC</th>
                      <th className="px-3 py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((t) => (
                      <tr key={t.id} className="border-b border-slate-800/70 hover:bg-slate-900/40">
                        <td className="px-3 py-2 font-mono text-cyan-300">{t.wbs_code}</td>
                        <td className="px-3 py-2">
                          <div className="font-medium text-slate-100">{t.name}</div>
                          {t.description && <div className="text-[10px] text-slate-500">{t.description}</div>}
                        </td>
                        <td className="px-3 py-2">
                          {t.is_milestone ? (
                            <span className="rounded bg-amber-950/70 px-1.5 py-0.5 text-[10px] text-amber-300">
                              Milestone
                            </span>
                          ) : (
                            "Task"
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono">
                          {t.duration_days === null ? (
                            <span className="text-amber-400">MISSING</span>
                          ) : (
                            `${t.duration_days}d`
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono text-[10px]">
                          {t.planned_start_date ?? t.manual_start_date ?? "—"} →{" "}
                          {t.planned_finish_date ?? t.manual_finish_date ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-[10px] text-slate-400">
                          {t.predecessors.join(", ") || "—"}
                        </td>
                        <td className="px-3 py-2 text-[10px] text-slate-400">
                          {t.successors.join(", ") || "—"}
                        </td>
                        <td className="px-3 py-2 font-mono">
                          {t.total_float_days === null ? (
                            "—"
                          ) : (
                            <span className={t.is_critical ? "text-rose-400" : "text-slate-300"}>
                              {t.total_float_days}d
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono">{t.element_ids.length}</td>
                        <td className="px-3 py-2 text-right">
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => startEditTask(t)}
                              className="rounded border border-slate-700 px-2 py-0.5 text-[10px] hover:bg-slate-800"
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              aria-label={`Delete activity ${t.wbs_code}`}
                              onClick={() => deleteTaskMut.mutate(t.id)}
                              className="rounded border border-rose-800/60 p-1 text-rose-400 hover:bg-rose-950/60"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Dependencies Table */}
              {deps.length > 0 && (
                <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                  <table className="w-full text-left text-[11px] text-slate-300">
                    <thead className="border-b border-slate-800 bg-slate-900/90 text-slate-400">
                      <tr>
                        <th className="px-3 py-2">Predecessor</th>
                        <th className="px-3 py-2">Successor</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2">Lag</th>
                        <th className="px-3 py-2 text-right">Remove</th>
                      </tr>
                    </thead>
                    <tbody>
                      {deps.map((d) => (
                        <tr key={d.id} className="border-b border-slate-800/70">
                          <td className="px-3 py-1.5 font-mono">{d.predecessor_wbs_code ?? d.predecessor_task_id}</td>
                          <td className="px-3 py-1.5 font-mono">{d.successor_wbs_code ?? d.successor_task_id}</td>
                          <td className="px-3 py-1.5">{d.dep_type}</td>
                          <td className="px-3 py-1.5">+{d.lag_days}d</td>
                          <td className="px-3 py-1.5 text-right">
                            <button
                              type="button"
                              aria-label="Delete dependency"
                              onClick={() => deleteDepMut.mutate(d.id)}
                              className="rounded border border-rose-800/60 p-1 text-rose-400 hover:bg-rose-950/60"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* TAB 3: VALIDATION & OR-TOOLS */}
          {activeTab === "validation" && (
            <div className="space-y-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="font-semibold text-slate-100">Schedule Validation Report (NetworkX + Pandas)</h3>
                    <p className="text-slate-400">
                      Checks missing durations, circular dependencies, invalid dates, milestone rules, and unlinked
                      activities. Engines: NetworkX {validation.summary.networkx_version}, Pandas{" "}
                      {validation.summary.pandas_version}.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => validateMut.mutate()}
                    disabled={validateMut.isPending}
                    className="rounded-lg bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
                  >
                    Re-run Validation
                  </button>
                </div>

                <div className="mt-4 space-y-2">
                  {validation.issues.length === 0 ? (
                    <div className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-950/30 p-3 text-emerald-200">
                      <CheckCircle2 className="h-4 w-4" /> Zero validation issues detected.
                    </div>
                  ) : (
                    validation.issues.map((issue, idx) => (
                      <div
                        key={`${issue.code}-${issue.task_id ?? idx}`}
                        className={`flex items-start justify-between gap-3 rounded-lg border px-3 py-2 ${
                          issue.severity === "ERROR"
                            ? "border-rose-500/40 bg-rose-950/35 text-rose-200"
                            : issue.severity === "WARNING"
                              ? "border-amber-500/40 bg-amber-950/30 text-amber-200"
                              : "border-slate-700 bg-slate-950/60 text-slate-300"
                        }`}
                      >
                        <div>
                          <span className="mr-2 font-mono text-[10px] font-semibold">[{issue.severity}]</span>
                          <span className="mr-2 font-mono text-[10px] opacity-80">{issue.code}</span>
                          <span>{issue.message}</span>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>

              {/* OR-Tools CP-SAT Resource Leveling */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="flex items-center gap-1.5 font-semibold text-slate-100">
                      <Cpu className="h-4 w-4 text-emerald-400" /> OR-Tools CP-SAT Resource-Constrained Scheduler
                    </h3>
                    <p className="text-slate-400">
                      Enforces cumulative crew capacity across parallel activities without mutating the draft CPM baseline.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <label htmlFor="crew-limit" className="text-slate-400">
                      Max Crew:
                    </label>
                    <input
                      id="crew-limit"
                      type="number"
                      min={1}
                      value={crewLimitStr}
                      onChange={(e) => setCrewLimitStr(e.target.value)}
                      className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                    />
                    <button
                      type="button"
                      disabled={ortoolsMut.isPending}
                      onClick={() => ortoolsMut.mutate()}
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      Run OR-Tools CP-SAT
                    </button>
                  </div>
                </div>

                {optResult && (
                  <div className="mt-4 space-y-3">
                    <div className="flex flex-wrap gap-4 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-[11px]">
                      <span>
                        Solver: <strong className="font-mono text-slate-200">{optResult.solver_engine}</strong>
                      </span>
                      <span>
                        Status: <strong className="text-emerald-300">{optResult.status}</strong>
                      </span>
                      <span>
                        Unconstrained CPM: <strong>{optResult.unconstrained_duration_days}d</strong>
                      </span>
                      <span>
                        Resource-Leveled: <strong>{optResult.optimized_duration_days ?? "N/A"}d</strong>
                      </span>
                    </div>
                    {optResult.notes.map((note) => (
                      <div key={note} className="text-[11px] text-slate-300">
                        • {note}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 4: 4D IFC ELEMENT MAPPING */}
          {activeTab === "mapping" && (
            <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
              <div>
                <h3 className="flex items-center gap-1.5 font-semibold text-slate-100">
                  <Layers className="h-4 w-4 text-cyan-400" /> IFC Element-to-Activity 4D Mapping
                </h3>
                <p className="text-slate-400">
                  Maps real persisted IFC elements from this revision onto construction activities. Never fabricates IFC
                  GlobalIds when no model has been uploaded or generated.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <select
                  aria-label="Activity to map IFC elements"
                  value={mappingTaskId}
                  onChange={(e) => loadMappingTask(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="">Select activity…</option>
                  {tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.wbs_code} — {t.name} ({t.element_ids.length} linked)
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter IFC element category"
                  value={elemCategoryFilter}
                  onChange={(e) => setElemCategoryFilter(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="">All IFC categories</option>
                  {elementCategories.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!mappingTaskId || linkElementsMut.isPending}
                  onClick={() => linkElementsMut.mutate()}
                  className="rounded-lg bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
                >
                  Save 4D Element Links ({selectedElementIds.length})
                </button>
              </div>

              {(elementsQ.data?.length ?? 0) === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/50 p-6 text-center text-slate-400">
                  No IFC elements found in this revision. Generate or upload an IFC4 building model in the{" "}
                  <strong className="text-slate-200">BIM Generation &amp; 3D Viewer</strong> module to enable 4D
                  element-to-activity linking.
                </div>
              ) : (
                <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/60">
                  <table className="w-full text-left text-[11px] text-slate-300">
                    <thead className="sticky top-0 border-b border-slate-800 bg-slate-900">
                      <tr>
                        <th className="px-3 py-2">Link</th>
                        <th className="px-3 py-2">Category / Class</th>
                        <th className="px-3 py-2">Name</th>
                        <th className="px-3 py-2">Storey</th>
                        <th className="px-3 py-2">IFC GlobalId</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredElements.map((el) => {
                        const checked = selectedElementIds.includes(el.element_id);
                        return (
                          <tr key={el.element_id} className="border-b border-slate-800/60">
                            <td className="px-3 py-1.5">
                              <input
                                type="checkbox"
                                checked={checked}
                                disabled={!mappingTaskId}
                                onChange={(e) => {
                                  if (e.target.checked) {
                                    setSelectedElementIds((prev) => [...prev, el.element_id]);
                                  } else {
                                    setSelectedElementIds((prev) => prev.filter((id) => id !== el.element_id));
                                  }
                                }}
                                className="accent-cyan-500"
                              />
                            </td>
                            <td className="px-3 py-1.5">
                              {el.category} <span className="text-slate-500">({el.ifc_class})</span>
                            </td>
                            <td className="px-3 py-1.5">{el.name ?? "—"}</td>
                            <td className="px-3 py-1.5">{el.storey_name ?? "—"}</td>
                            <td className="px-3 py-1.5 font-mono text-[10px] text-slate-400">
                              {el.ifc_global_id ?? "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* TAB 5: EXPORT & PRIMAVERA COMPATIBILITY */}
          {activeTab === "export" && (
            <div className="space-y-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <h3 className="flex items-center gap-1.5 font-semibold text-slate-100">
                  <Download className="h-4 w-4 text-cyan-400" /> Exportable Schedule Formats
                </h3>
                <p className="mt-1 text-slate-400">
                  Every export embeds SHA-256 checksums, demonstration-data flags, and an{" "}
                  <code className="text-amber-300">UNAPPROVED_DRAFT</code> disclaimer banner.
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {(
                    [
                      ["xlsx", "Export Excel (.xlsx)"],
                      ["csv", "Export CSV (.csv)"],
                      ["json", "Export JSON (.json)"],
                      ["p6_csv", "Export P6-Mapping CSV (.csv)"],
                      ["p6_xml_draft", "Export P6 XML Draft (Untested)"],
                    ] as [ScheduleExportFormat, string][]
                  ).map(([fmt, label]) => (
                    <button
                      key={fmt}
                      type="button"
                      onClick={() => handleExport(fmt)}
                      className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 font-medium text-slate-200 hover:bg-slate-700"
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {lastExportMeta && (
                  <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 font-mono text-[10px] text-slate-300">
                    Last downloaded: {lastExportMeta.filename}
                    {lastExportMeta.sha256 && ` · SHA-256: ${lastExportMeta.sha256}`}
                  </div>
                )}
              </div>

              {primaveraQ.data && (
                <div className="rounded-xl border border-amber-500/35 bg-slate-900/60 p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold text-amber-200">Primavera P6 Data Exchange Investigation</h3>
                    <span className="rounded border border-amber-500/40 bg-amber-950/60 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
                      DIRECT INTEGRATION: {primaveraQ.data.direct_integration_supported ? "YES" : "NO / UNTESTED"}
                    </span>
                  </div>
                  <p className="mt-2 text-slate-300">{primaveraQ.data.summary}</p>
                  <div className="mt-3 space-y-2">
                    {primaveraQ.data.formats_investigated.map((f) => (
                      <div key={f.format_name} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-slate-100">
                            {f.format_name} <span className="font-mono text-slate-400">({f.extension})</span>
                          </span>
                          <span className="font-mono text-[10px] text-amber-300">{f.support_status}</span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-400">{f.notes}</p>
                      </div>
                    ))}
                  </div>
                  <ul className="mt-3 list-disc space-y-1 pl-5 text-[11px] text-slate-400">
                    {primaveraQ.data.recommended_exchange_workflow.map((step) => (
                      <li key={step}>{step}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
