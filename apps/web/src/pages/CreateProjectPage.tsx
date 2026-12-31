import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Info, Loader2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useAppStore } from "../lib/store";

export function CreateProjectPage() {
  const { token, user, navigate, notify } = useAppStore();
  const queryClient = useQueryClient();

  const [projectCode, setProjectCode] = useState("");
  const [name, setName] = useState("");
  const [buildingType, setBuildingType] = useState("COMMERCIAL_BUILDING");
  const [description, setDescription] = useState("");
  const [designCodeRef, setDesignCodeRef] = useState("");
  const [siteCrsEpsg, setSiteCrsEpsg] = useState("");
  const [currency, setCurrency] = useState("");
  const [isDemo, setIsDemo] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canCreate = user?.global_role === "OWNER" || user?.global_role === "COORDINATOR";

  const mutation = useMutation({
    mutationFn: () =>
      api.createProject(token!, {
        project_code: projectCode.trim().toUpperCase(),
        name: name.trim(),
        building_type: buildingType,
        description: description.trim() || null,
        design_code_ref: designCodeRef.trim() || null,
        site_crs_epsg: siteCrsEpsg.trim() ? Number(siteCrsEpsg.trim()) : null,
        default_currency: currency.trim() ? currency.trim().toUpperCase() : null,
        is_synthetic_demo: isDemo,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      notify("success", "Project created", `${created.project_code} persisted to PostgreSQL with Rev 1.`);
      navigate({ view: "project-detail", projectId: created.id });
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Could not create project.";
      setError(msg);
      notify("error", "Project creation failed", msg);
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (siteCrsEpsg.trim() && (!Number.isInteger(Number(siteCrsEpsg.trim())) || Number(siteCrsEpsg.trim()) <= 0)) {
      setError("CRS EPSG code must be a positive integer (e.g., 32643).");
      return;
    }
    if (currency.trim() && currency.trim().length !== 3) {
      setError("Currency must be a 3-letter ISO-4217 code (e.g., USD, INR, EUR).");
      return;
    }
    mutation.mutate();
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <button
          type="button"
          onClick={() => navigate({ view: "dashboard" })}
          className="mb-3 inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Dashboard
        </button>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-100">Create New Project</h1>
        <p className="mt-1 text-sm text-slate-400">
          Enter explicit project metadata. CivilAI never silently invents design codes, CRS, or currency defaults.
        </p>
      </div>

      {!canCreate && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-950/40 p-4 text-xs text-amber-200">
          Your current role (<strong>{user?.global_role}</strong>) cannot create projects. Only{" "}
          <strong>OWNER</strong> or <strong>COORDINATOR</strong> accounts are permitted.
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-500/50 bg-rose-950/60 px-4 py-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-5 rounded-xl border border-slate-800 bg-slate-900/60 p-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Project Code *</label>
            <input
              type="text"
              required
              pattern="[A-Z0-9][A-Z0-9\-_]+"
              value={projectCode}
              onChange={(e) => setProjectCode(e.target.value.toUpperCase())}
              placeholder="CIV-COM-0001"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-cyan-500"
            />
            <p className="mt-1 text-[10px] text-slate-500">Uppercase letters, digits, hyphens, or underscores.</p>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Building Type *</label>
            <select
              value={buildingType}
              onChange={(e) => setBuildingType(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
            >
              <option value="COMMERCIAL_BUILDING">Commercial Building</option>
              <option value="MIXED_USE">Mixed-Use Building</option>
              <option value="INDUSTRIAL">Industrial / Warehouse</option>
              <option value="INSTITUTIONAL">Institutional</option>
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">Project Name *</label>
          <input
            type="text"
            required
            minLength={2}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Downtown Commercial Office Building"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">Scope Description (optional)</label>
          <textarea
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Brief scope notes supplied by the project owner…"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Design Code Ref (optional)</label>
            <input
              type="text"
              value={designCodeRef}
              onChange={(e) => setDesignCodeRef(e.target.value)}
              placeholder="e.g., IS_456_2000 / ACI_318"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Projected CRS EPSG (optional)</label>
            <input
              type="number"
              value={siteCrsEpsg}
              onChange={(e) => setSiteCrsEpsg(e.target.value)}
              placeholder="e.g., 32643"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Currency ISO (optional)</label>
            <input
              type="text"
              maxLength={3}
              value={currency}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
              placeholder="USD / INR / EUR"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-500"
            />
          </div>
        </div>

        <label className="flex items-start gap-2.5 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={isDemo}
            onChange={(e) => setIsDemo(e.target.checked)}
            className="mt-0.5 rounded border-slate-600"
          />
          <span>
            Mark as <strong>synthetic demo project</strong> (adds persistent DEMO warning badges across dashboards and future exports).
          </span>
        </label>

        <div className="flex items-start gap-2 rounded-lg border border-sky-500/20 bg-sky-950/20 p-3 text-[11px] text-sky-200">
          <Info className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Creating this project persists both the project record and its initial <strong>Rev 1</strong> baseline in PostgreSQL with an audit log entry.</span>
        </div>

        <div className="flex justify-end gap-3 pt-2">
          <button
            type="button"
            onClick={() => navigate({ view: "dashboard" })}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 hover:bg-slate-800"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={!canCreate || mutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-cyan-600 px-5 py-2 text-sm font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            {mutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
            Create Project
          </button>
        </div>
      </form>
    </div>
  );
}
