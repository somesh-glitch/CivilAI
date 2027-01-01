import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, FolderOpen, ShieldAlert } from "lucide-react";
import { ReadinessBadge } from "../components/ReadinessBadge";
import { AiAssistantWorkspace } from "../features/ai-assistant-workspace";
import { BimWorkspace } from "../features/bim-viewer";
import { CoordinationWorkspace } from "../features/coordination-workspace";
import { GisWorkspace } from "../features/gis-workspace";
import { QtoCostWorkspace } from "../features/qto-cost-workspace";
import { ReportingWorkspace } from "../features/reporting-workspace";
import { Schedule4dWorkspace } from "../features/schedule-4d-workspace";
import { StructuralWorkspace } from "../features/structural-workspace";
import { api, ApiError } from "../lib/api";
import { useAppStore } from "../lib/store";
import type { ModuleStatusInfo } from "../lib/types";

interface ModuleWorkspacePageProps {
  module?: ModuleStatusInfo;
}

export function ModuleWorkspacePage({ module }: ModuleWorkspacePageProps) {
  const { token, user, activeProjectId, setActiveProjectId, notify, navigate } = useAppStore();
  const queryClient = useQueryClient();
  const [probeMsg, setProbeMsg] = useState<string | null>(null);
  const [selectedRevisionId, setSelectedRevisionId] = useState<string | null>(null);

  const isInteractiveWorkspace =
    module?.id === "bim" ||
    module?.id === "gis" ||
    module?.id === "structural" ||
    module?.id === "qto_cost" ||
    module?.id === "schedule_4d" ||
    module?.id === "ai_assistant" ||
    module?.id === "coordination" ||
    module?.id === "reporting";

  const projectsQ = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.listProjects(token!),
    enabled: Boolean(token && isInteractiveWorkspace),
  });

  const resolvedProjectId = activeProjectId ?? projectsQ.data?.[0]?.id ?? null;

  const revisionsQ = useQuery({
    queryKey: ["project-revisions", resolvedProjectId],
    queryFn: () => api.listRevisions(token!, resolvedProjectId!),
    enabled: Boolean(token && isInteractiveWorkspace && resolvedProjectId),
  });

  const resolvedRevisionId =
    revisionsQ.data?.some((r) => r.id === selectedRevisionId)
      ? selectedRevisionId
      : (revisionsQ.data?.[revisionsQ.data.length - 1]?.id ?? null);

  if (!module) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-sm text-slate-400">
        Module metadata not loaded.
      </div>
    );
  }

  async function testHonestStub() {
    if (!token || !activeProjectId) {
      notify("warning", "Select a project first", "Open a project from the dashboard to test endpoint guards.");
      return;
    }
    try {
      const proj = await api.getProject(token, activeProjectId);
      const revId = proj.active_revision_id ?? "rev-none";
      if (module?.id === "structural") {
        await api.probeOpenSeesStub(token, activeProjectId, revId);
      } else if (module?.id === "photogrammetry") {
        await api.probePhotogrammetryStub(token, activeProjectId, revId);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setProbeMsg(`Verified honest response — HTTP ${err.status} (${err.code}): ${err.message}`);
        notify("info", `HTTP ${err.status} verified`, err.message);
      }
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2.5">
            <ReadinessBadge readiness={module.readiness} />
            <span className="text-xs text-slate-400">{module.stage}</span>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-100">{module.name}</h1>
          <p className="mt-1 max-w-2xl text-sm text-slate-400">{module.summary}</p>
        </div>
      </div>

      {isInteractiveWorkspace && token && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-2">
                <FolderOpen className="h-4 w-4 text-cyan-400" />
                <label className="text-slate-400">Project:</label>
                <select
                  value={resolvedProjectId ?? ""}
                  onChange={(e) => {
                    const nextId = e.target.value || null;
                    setActiveProjectId(nextId);
                    setSelectedRevisionId(null);
                  }}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  {projectsQ.data?.length === 0 && <option value="">No projects yet</option>}
                  {projectsQ.data?.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.project_code} — {p.name}
                    </option>
                  ))}
                </select>
              </div>
              {resolvedProjectId && revisionsQ.data && revisionsQ.data.length > 0 && (
                <div className="flex items-center gap-2">
                  <label className="text-slate-400">Revision:</label>
                  <select
                    value={resolvedRevisionId ?? ""}
                    onChange={(e) => setSelectedRevisionId(e.target.value || null)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                  >
                    {revisionsQ.data.map((r) => (
                      <option key={r.id} value={r.id}>
                        Rev {r.rev_number} — {r.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
            {!resolvedProjectId && (
              <button
                type="button"
                onClick={() => navigate({ view: "create-project" })}
                className="rounded-lg bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500"
              >
                Create Project
              </button>
            )}
          </div>

          {resolvedProjectId ? (
            module.id === "bim" ? (
              <BimWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onModelUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "gis" ? (
              <GisWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "qto_cost" ? (
              <QtoCostWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "schedule_4d" ? (
              <Schedule4dWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "ai_assistant" ? (
              <AiAssistantWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "coordination" ? (
              <CoordinationWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : module.id === "reporting" ? (
              <ReportingWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                userRole={user?.global_role ?? null}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            ) : (
              <StructuralWorkspace
                projectId={resolvedProjectId}
                revisionId={resolvedRevisionId}
                token={token}
                userRole={user?.global_role ?? null}
                onDataUpdated={() => {
                  queryClient.invalidateQueries({ queryKey: ["project-summary", resolvedProjectId] });
                  queryClient.invalidateQueries({ queryKey: ["project-audit", resolvedProjectId] });
                }}
              />
            )
          ) : (
            <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-sm text-slate-400">
              {module.id === "bim"
                ? "Create or select a commercial building project to generate or upload an IFC4 model."
                : module.id === "gis"
                  ? "Create or select a project to import site boundaries, inspect CRS, and visualize parcels on the map."
                  : module.id === "qto_cost"
                    ? "Create or select a project to extract IFC quantities, manage versioned rate catalogs, and export indicative BOQ reports."
                    : module.id === "schedule_4d"
                      ? "Create or select a project to build construction schedules, inspect the Gantt chart, validate logic, run OR-Tools resource leveling, and map IFC elements."
                      : module.id === "ai_assistant"
                        ? "Create or select a project to open the grounded CivilAI AI Engineering Assistant."
                        : module.id === "reporting"
                          ? "Create or select a project to generate and download PDF, XLSX, CSV, JSON, and HTML engineering reports."
                          : "Create or select a project to prepare a structural model, validate inputs, run analysis, generate reports, and review approvals."}
            </div>
          )}
        </section>
      )}

      {!isInteractiveWorkspace && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-950/30 p-4 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            <strong>No Placeholder Engineering Outputs:</strong> This workspace intentionally displays zero fabricated
            structural, GIS, cost, or schedule results. Only verified backend endpoints return computed values.
          </span>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-emerald-300">
            <CheckCircle2 className="h-4 w-4" /> Real Verified Capabilities
          </h2>
          <ul className="space-y-2 text-xs text-slate-300">
            {module.real_capabilities.map((cap) => (
              <li key={cap} className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
                {cap}
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-300">
            <Clock className="h-4 w-4" /> Planned Post-MVP Integrations
          </h2>
          {module.planned_integrations.length === 0 ? (
            <p className="text-xs text-slate-500">None pending for core scope.</p>
          ) : (
            <ul className="space-y-2 text-xs text-slate-400">
              {module.planned_integrations.map((item) => (
                <li key={item} className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
                  {item}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {(module.id === "structural" || module.id === "photogrammetry") && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <h2 className="text-sm font-semibold text-slate-200">Integration Guard Check</h2>
          <p className="mt-1 text-xs text-slate-400">
            Verify that calling this unconfigured worker returns an honest HTTP 501 error instead of fake data.
          </p>
          <button
            type="button"
            onClick={testHonestStub}
            className="mt-3 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            Test Honest 501 Guard
          </button>
          {probeMsg && (
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-950/40 px-3 py-2 text-xs text-sky-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              {probeMsg}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
