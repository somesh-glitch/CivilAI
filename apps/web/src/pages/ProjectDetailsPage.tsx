import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  Building2,
  GitBranch,
  History,
  Loader2,
  Plus,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useAppStore } from "../lib/store";

export function ProjectDetailsPage({ projectId }: { projectId: string }) {
  const { token, user, navigate, notify } = useAppStore();
  const queryClient = useQueryClient();

  const [revLabel, setRevLabel] = useState("");
  const [bldgName, setBldgName] = useState("");
  const [bldgStoreys, setBldgStoreys] = useState("");
  const [bldgArea, setBldgArea] = useState("");
  const [bldgHeight, setBldgHeight] = useState("");
  const [editMode, setEditMode] = useState(false);
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editCode, setEditCode] = useState("");

  const projectQ = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.getProject(token!, projectId),
    enabled: Boolean(token),
  });
  const summaryQ = useQuery({
    queryKey: ["project-summary", projectId],
    queryFn: () => api.getProjectSummary(token!, projectId),
    enabled: Boolean(token),
  });
  const revisionsQ = useQuery({
    queryKey: ["project-revisions", projectId],
    queryFn: () => api.listRevisions(token!, projectId),
    enabled: Boolean(token),
  });
  const buildingsQ = useQuery({
    queryKey: ["project-buildings", projectId],
    queryFn: () => api.listBuildings(token!, projectId),
    enabled: Boolean(token),
  });
  const auditQ = useQuery({
    queryKey: ["project-audit", projectId],
    queryFn: () => api.listAuditEvents(token!, projectId),
    enabled: Boolean(token) && user?.global_role !== "VIEWER" && user?.global_role !== "ESTIMATOR",
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["project", projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-summary", projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-revisions", projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-buildings", projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-audit", projectId] });
  };

  const createRevMut = useMutation({
    mutationFn: () =>
      api.createRevision(token!, projectId, {
        parent_revision_id: projectQ.data?.active_revision_id ?? null,
        label: revLabel.trim(),
      }),
    onSuccess: (rev) => {
      setRevLabel("");
      invalidateAll();
      notify("success", "Revision created", `Rev ${rev.rev_number} recorded in PostgreSQL.`);
    },
    onError: (err) => notify("error", "Revision error", err instanceof ApiError ? err.message : "Failed."),
  });

  const createBldgMut = useMutation({
    mutationFn: () =>
      api.createBuilding(token!, projectId, {
        name: bldgName.trim(),
        building_type: projectQ.data?.building_type ?? "COMMERCIAL_BUILDING",
        revision_id: projectQ.data?.active_revision_id ?? null,
        storey_count: bldgStoreys.trim() ? Number(bldgStoreys.trim()) : null,
        gross_floor_area_m2: bldgArea.trim() ? Number(bldgArea.trim()) : null,
        height_m: bldgHeight.trim() ? Number(bldgHeight.trim()) : null,
      }),
    onSuccess: (b) => {
      setBldgName("");
      setBldgStoreys("");
      setBldgArea("");
      setBldgHeight("");
      invalidateAll();
      notify("success", "Building added", `${b.name} saved to PostgreSQL.`);
    },
    onError: (err) => notify("error", "Building error", err instanceof ApiError ? err.message : "Failed."),
  });

  const updateProjMut = useMutation({
    mutationFn: () =>
      api.updateProject(token!, projectId, {
        name: editName.trim(),
        description: editDesc.trim() || null,
        design_code_ref: editCode.trim() || null,
      }),
    onSuccess: () => {
      setEditMode(false);
      invalidateAll();
      notify("success", "Project updated", "Changes saved and logged to audit trail.");
    },
    onError: (err) => notify("error", "Update failed", err instanceof ApiError ? err.message : "Failed."),
  });

  const archiveMut = useMutation({
    mutationFn: () => api.archiveProject(token!, projectId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      notify("info", "Project archived", "Project soft-archived (audit history preserved).");
      navigate({ view: "dashboard" });
    },
    onError: (err) => notify("error", "Archive failed", err instanceof ApiError ? err.message : "Failed."),
  });

  if (projectQ.isLoading) {
    return (
      <div className="flex items-center gap-2 py-12 text-sm text-slate-400">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading project details…
      </div>
    );
  }

  if (projectQ.isError || !projectQ.data) {
    return (
      <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-6 text-sm text-rose-200">
        <div className="flex items-center gap-2 font-medium">
          <AlertTriangle className="h-4 w-4" /> Failed to load project
        </div>
        <p className="mt-1 text-xs">{projectQ.error instanceof Error ? projectQ.error.message : "Not found."}</p>
        <button
          type="button"
          onClick={() => navigate({ view: "dashboard" })}
          className="mt-4 rounded border border-rose-400/50 px-3 py-1.5 text-xs hover:bg-rose-900/50"
        >
          Back to Dashboard
        </button>
      </div>
    );
  }

  const proj = projectQ.data;
  const s = summaryQ.data;
  const canEdit = user?.global_role === "OWNER" || user?.global_role === "COORDINATOR";
  const canMutate = canEdit || user?.global_role === "ENGINEER";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <button
            type="button"
            onClick={() => navigate({ view: "dashboard" })}
            className="mb-2 inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Dashboard
          </button>
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="rounded border border-cyan-500/40 bg-cyan-950/40 px-2 py-0.5 font-mono text-xs text-cyan-300">
              {proj.project_code}
            </span>
            {proj.is_synthetic_demo && (
              <span className="rounded border border-amber-500/50 bg-amber-950/60 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                SYNTHETIC DEMO DATA
              </span>
            )}
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-100">{proj.name}</h1>
          <p className="mt-1 text-sm text-slate-400">{proj.description || "No project description provided."}</p>
        </div>

        <div className="flex flex-wrap gap-2">
          {canEdit && (
            <button
              type="button"
              onClick={() => {
                setEditName(proj.name);
                setEditDesc(proj.description ?? "");
                setEditCode(proj.design_code_ref ?? "");
                setEditMode(!editMode);
              }}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
            >
              {editMode ? "Cancel Edit" : "Edit Metadata"}
            </button>
          )}
          {user?.global_role === "OWNER" && (
            <button
              type="button"
              onClick={() => archiveMut.mutate()}
              disabled={archiveMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-1.5 text-xs text-rose-200 hover:bg-rose-900/50"
            >
              <Archive className="h-3.5 w-3.5" /> Archive Project
            </button>
          )}
        </div>
      </div>

      {editMode && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            updateProjMut.mutate();
          }}
          className="grid gap-3 rounded-xl border border-slate-700 bg-slate-900 p-4 sm:grid-cols-3"
        >
          <input
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
            required
            placeholder="Project Name"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <input
            value={editCode}
            onChange={(e) => setEditCode(e.target.value)}
            placeholder="Design Code Ref"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <input
            value={editDesc}
            onChange={(e) => setEditDesc(e.target.value)}
            placeholder="Description"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <div className="sm:col-span-3 flex justify-end">
            <button
              type="submit"
              disabled={updateProjMut.isPending}
              className="rounded-lg bg-cyan-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-cyan-500"
            >
              Save Changes
            </button>
          </div>
        </form>
      )}

      {/* Real Persisted Entity Counts */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
        <h2 className="mb-3 text-sm font-semibold text-slate-200">Persisted Database Entities (Live Counts)</h2>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5">
          {[
            ["Revisions", s?.revisions ?? 0],
            ["Buildings", s?.buildings ?? 0],
            ["Building Elements", s?.building_elements ?? 0],
            ["Calculations", s?.engineering_calculations ?? 0],
            ["Quantity Items", s?.quantity_items ?? 0],
            ["Cost Items", s?.cost_items ?? 0],
            ["Schedule Activities", s?.schedule_activities ?? 0],
            ["Documents", s?.project_documents ?? 0],
            ["Validation Records", s?.validation_records ?? 0],
            ["Issues", s?.issues ?? 0],
          ].map(([label, value]) => (
            <div key={String(label)} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <div className="text-[11px] text-slate-400">{label}</div>
              <div className="mt-1 text-lg font-semibold text-slate-100">{summaryQ.isLoading ? "…" : value}</div>
            </div>
          ))}
        </div>
      </section>

      {/* Buildings & Revisions */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Building2 className="h-4 w-4 text-cyan-400" /> Buildings
          </h2>
          {canMutate && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createBldgMut.mutate();
              }}
              className="mb-4 grid gap-2 sm:grid-cols-2"
            >
              <input
                value={bldgName}
                onChange={(e) => setBldgName(e.target.value)}
                required
                placeholder="Building name (e.g., Block A)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 sm:col-span-2"
              />
              <input
                type="number"
                min={1}
                value={bldgStoreys}
                onChange={(e) => setBldgStoreys(e.target.value)}
                placeholder="Storeys (optional)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                type="number"
                step="0.01"
                min={0.1}
                value={bldgArea}
                onChange={(e) => setBldgArea(e.target.value)}
                placeholder="Gross Area m² (optional)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                type="number"
                step="0.01"
                min={0.1}
                value={bldgHeight}
                onChange={(e) => setBldgHeight(e.target.value)}
                placeholder="Height m (optional)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <button
                type="submit"
                disabled={createBldgMut.isPending}
                className="inline-flex items-center justify-center gap-1 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-cyan-500"
              >
                <Plus className="h-3.5 w-3.5" /> Add Building
              </button>
            </form>
          )}
          <div className="space-y-2">
            {buildingsQ.data && buildingsQ.data.length === 0 && (
              <p className="text-xs text-slate-500">No buildings registered yet.</p>
            )}
            {buildingsQ.data?.map((b) => (
              <div key={b.id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                <div className="font-medium text-slate-100">{b.name}</div>
                <div className="mt-1 text-slate-400">
                  Storeys: {b.storey_count ?? "unset"} · Area: {b.gross_floor_area_m2 ?? "unset"} m² · Height:{" "}
                  {b.height_m ?? "unset"} m
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
            <GitBranch className="h-4 w-4 text-cyan-400" /> Model Revisions
          </h2>
          {canMutate && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createRevMut.mutate();
              }}
              className="mb-4 flex gap-2"
            >
              <input
                value={revLabel}
                onChange={(e) => setRevLabel(e.target.value)}
                required
                placeholder="New revision label (e.g., Rev 2 — Core update)"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <button
                type="submit"
                disabled={createRevMut.isPending}
                className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-cyan-500"
              >
                <Plus className="h-3.5 w-3.5" /> New Rev
              </button>
            </form>
          )}
          <div className="space-y-2">
            {revisionsQ.data?.map((r) => (
              <div key={r.id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-slate-100">
                    Rev {r.rev_number}: {r.label}
                  </span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{r.status}</span>
                </div>
                <div className="mt-1 font-mono text-[10px] text-slate-500">{r.id}</div>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Audit Log */}
      {auditQ.data && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
            <History className="h-4 w-4 text-cyan-400" /> Append-Only Audit Trail
          </h2>
          <div className="max-h-64 overflow-y-auto space-y-1.5 text-xs">
            {auditQ.data.map((ev) => (
              <div
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
              >
                <div>
                  <span className="font-mono font-medium text-cyan-300">{ev.action}</span>{" "}
                  <span className="text-slate-400">({ev.actor_role})</span>
                </div>
                <div className="text-[10px] text-slate-500">{new Date(ev.created_at).toLocaleString()}</div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
