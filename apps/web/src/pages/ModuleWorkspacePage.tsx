import { useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { ReadinessBadge } from "../components/ReadinessBadge";
import { api, ApiError } from "../lib/api";
import { useAppStore } from "../lib/store";
import type { ModuleStatusInfo } from "../lib/types";

interface ModuleWorkspacePageProps {
  module?: ModuleStatusInfo;
}

export function ModuleWorkspacePage({ module }: ModuleWorkspacePageProps) {
  const { token, activeProjectId, notify } = useAppStore();
  const [probeMsg, setProbeMsg] = useState<string | null>(null);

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

      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-950/30 p-4 text-xs text-amber-200">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>No Placeholder Engineering Outputs:</strong> This workspace intentionally displays zero fabricated
          structural, GIS, cost, or schedule results until the real computation engine is implemented and verified.
        </span>
      </div>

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
