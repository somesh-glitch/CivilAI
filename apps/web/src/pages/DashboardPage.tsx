import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, Building2, FolderPlus, Loader2 } from "lucide-react";
import { api } from "../lib/api";
import { useAppStore } from "../lib/store";
import type { ModuleStatusInfo } from "../lib/types";
import { ReadinessBadge } from "../components/ReadinessBadge";

interface DashboardPageProps {
  modules: ModuleStatusInfo[];
}

export function DashboardPage({ modules }: DashboardPageProps) {
  const { token, navigate } = useAppStore();

  const {
    data: projects,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.listProjects(token!),
    enabled: Boolean(token),
  });

  const countBy = (r: ModuleStatusInfo["readiness"]) => modules.filter((m) => m.readiness === r).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-100">Project Dashboard</h1>
          <p className="mt-1 text-sm text-slate-400">
            Real PostgreSQL-backed project registry and honest platform module readiness.
          </p>
        </div>
        <button
          type="button"
          onClick={() => navigate({ view: "create-project" })}
          className="inline-flex items-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-cyan-500"
        >
          <FolderPlus className="h-4 w-4" />
          New Project
        </button>
      </div>

      {/* Live Status Counters */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
          <div className="text-xs text-slate-400">Persisted Projects</div>
          <div className="mt-1 text-2xl font-semibold text-slate-100">
            {isLoading ? "…" : (projects?.length ?? 0)}
          </div>
        </div>
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-4">
          <div className="text-xs text-emerald-300">Working Modules</div>
          <div className="mt-1 text-2xl font-semibold text-emerald-200">{countBy("WORKING")}</div>
        </div>
        <div className="rounded-xl border border-sky-500/30 bg-sky-950/20 p-4">
          <div className="text-xs text-sky-300">Prototype Modules</div>
          <div className="mt-1 text-2xl font-semibold text-sky-200">{countBy("PROTOTYPE")}</div>
        </div>
        <div className="rounded-xl border border-rose-500/30 bg-rose-950/20 p-4">
          <div className="text-xs text-rose-300">Unavailable</div>
          <div className="mt-1 text-2xl font-semibold text-rose-200">{countBy("UNAVAILABLE")}</div>
        </div>
        <div className="rounded-xl border border-slate-700 bg-slate-900/60 p-4">
          <div className="text-xs text-slate-400">Planned</div>
          <div className="mt-1 text-2xl font-semibold text-slate-200">{countBy("PLANNED")}</div>
        </div>
      </div>

      {/* Projects Section */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
        <h2 className="mb-4 text-base font-semibold text-slate-100">Your Projects</h2>

        {isLoading && (
          <div className="flex items-center gap-2 py-8 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading projects from PostgreSQL…
          </div>
        )}

        {isError && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-500/40 bg-rose-950/40 p-4 text-sm text-rose-200">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              {error instanceof Error ? error.message : "Failed to load projects."}
            </span>
            <button
              type="button"
              onClick={() => refetch()}
              className="rounded border border-rose-400/50 px-3 py-1 text-xs hover:bg-rose-900/50"
            >
              Retry
            </button>
          </div>
        )}

        {!isLoading && !isError && projects && projects.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/50 p-8 text-center">
            <Building2 className="mx-auto h-8 w-8 text-slate-500" />
            <h3 className="mt-3 text-sm font-medium text-slate-200">No projects yet</h3>
            <p className="mt-1 text-xs text-slate-400">
              Create your first commercial building project to store buildings, revisions, and audit events in PostgreSQL.
            </p>
            <button
              type="button"
              onClick={() => navigate({ view: "create-project" })}
              className="mt-4 inline-flex items-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-medium text-white hover:bg-cyan-500"
            >
              <FolderPlus className="h-4 w-4" /> Create Project
            </button>
          </div>
        )}

        {!isLoading && !isError && projects && projects.length > 0 && (
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {projects.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => navigate({ view: "project-detail", projectId: p.id })}
                className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/70 p-4 text-left transition hover:border-cyan-500/50"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs text-cyan-300">{p.project_code}</span>
                    {p.is_synthetic_demo && (
                      <span className="rounded border border-amber-500/50 bg-amber-950/60 px-1.5 py-0.5 text-[10px] font-medium text-amber-200">
                        DEMO
                      </span>
                    )}
                  </div>
                  <h3 className="mt-1 text-sm font-semibold text-slate-100">{p.name}</h3>
                  <p className="mt-1 line-clamp-2 text-xs text-slate-400">
                    {p.description || "No description provided."}
                  </p>
                </div>
                <div className="flex items-center justify-between border-t border-slate-800 pt-2.5 text-[11px] text-slate-400">
                  <span>Rev {p.active_rev_number ?? 1} · {p.default_currency ?? "Currency unset"}</span>
                  <span className="inline-flex items-center gap-1 text-cyan-300">
                    Open <ArrowRight className="h-3 w-3" />
                  </span>
                </div>
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Honest Module Readiness Matrix */}
      <section className="space-y-3">
        <div>
          <h2 className="text-base font-semibold text-slate-100">Module Readiness Status</h2>
          <p className="text-xs text-slate-400">
            Explicit distinction between working database-backed functionality, prototypes, unavailable integrations, and planned modules.
          </p>
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {modules.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() =>
                m.id === "projects"
                  ? navigate({ view: "dashboard" })
                  : navigate({ view: "module", moduleId: m.id })
              }
              className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-left transition hover:border-slate-600"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-100">{m.name}</h3>
                  <ReadinessBadge readiness={m.readiness} />
                </div>
                <p className="mt-2 text-xs text-slate-400">{m.summary}</p>
              </div>
              <div className="text-[11px] text-slate-500">{m.stage}</div>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
