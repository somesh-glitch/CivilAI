import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, BookOpen, Calculator, Loader2, Search, ShieldAlert } from "lucide-react";
import { api } from "../../lib/api";
import { useAppStore } from "../../lib/store";
import { ExtendedIsTools } from "./ExtendedIsTools";
import {
  standardsApi,
  type CalculationStepTrace,
  type IsCalcEnvelope,
  type StandardEntry,
} from "./api";

type TabId = "registry" | "beam" | "beamDetailed" | "column" | "combos" | "wind" | "seismic" | "bearing" | "more";

function statusPill(status: StandardEntry["status"]) {
  if (status === "ACTIVE") return "border-sky-500/40 bg-sky-950/60 text-sky-200";
  if (status === "CONCURRENT_TRANSITION") return "border-amber-500/50 bg-amber-950/60 text-amber-200";
  return "border-rose-500/50 bg-rose-950/60 text-rose-200";
}

function verificationPill(v: StandardEntry["verification_status"]) {
  if (v === "VERIFIED_EDITION_AND_CLAUSE") {
    return {
      cls: "border-cyan-500/40 bg-cyan-950/50 text-cyan-200",
      label: "CLAUSE VERIFIED (PRELIMINARY)",
    };
  }
  return {
    cls: "border-amber-500/50 bg-amber-950/60 text-amber-200",
    label: "EDITION VERIFIED — CHECK BIS PDF",
  };
}

function stepStatusBadge(st: CalculationStepTrace["status"]) {
  if (st === "PASS") return "bg-sky-900/60 text-sky-200 border border-sky-500/40";
  if (st === "FAIL") return "bg-rose-900/70 text-rose-200 border border-rose-500/50";
  if (st === "REVIEW_REQUIRED") return "bg-amber-900/70 text-amber-200 border border-amber-500/50";
  return "bg-slate-800 text-slate-300 border border-slate-700";
}

function ResultTraceView({ env }: { env: IsCalcEnvelope }) {
  const steps = Array.isArray(env.outputs.calculation_steps?.value)
    ? (env.outputs.calculation_steps.value as CalculationStepTrace[])
    : [];
  const combos = Array.isArray(env.outputs.combinations?.value)
    ? (env.outputs.combinations.value as Array<Record<string, unknown>>)
    : [];
  const overall = String(env.outputs.overall_check_status?.value ?? env.validation_status);

  return (
    <div className="space-y-4 rounded-xl border border-slate-700 bg-slate-900/70 p-4 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded border border-amber-500/50 bg-amber-950/70 px-2 py-0.5 font-semibold text-amber-200">
              {env.validation_status}
            </span>
            <span className="rounded border border-slate-600 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-200">
              {overall}
            </span>
          </div>
          <div className="mt-1.5 font-medium text-slate-100">{env.method_name}</div>
          <div className="text-[11px] text-cyan-300">{env.standard_ref}</div>
        </div>
        <div className="font-mono text-[10px] text-slate-400">
          SHA-256: {env.inputs_hash.slice(0, 16)}…
        </div>
      </div>

      {env.warnings.length > 0 && (
        <div className="space-y-1 rounded-lg border border-amber-500/40 bg-amber-950/40 p-3 text-amber-100">
          {env.warnings.map((w, idx) => (
            <div key={idx} className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
              <span>
                <strong>{w.code}:</strong> {w.message}
              </span>
            </div>
          ))}
        </div>
      )}

      {steps.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-slate-700 bg-slate-800/80 text-slate-300">
                <th className="p-2">#</th>
                <th className="p-2">Clause</th>
                <th className="p-2">Formula & Substituted Values</th>
                <th className="p-2">Result</th>
                <th className="p-2">Limit</th>
                <th className="p-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((s) => (
                <tr key={s.step} className="border-b border-slate-800 align-top">
                  <td className="p-2 text-slate-400">{s.step}</td>
                  <td className="p-2">
                    <div className="font-medium text-cyan-300">{s.clause}</div>
                    <div className="text-slate-400">{s.title}</div>
                  </td>
                  <td className="p-2 font-mono text-[10px]">
                    <div className="text-slate-200">{s.formula}</div>
                    <div className="mt-0.5 text-slate-400">{s.substituted_values}</div>
                  </td>
                  <td className="p-2 font-mono text-slate-100">
                    {s.result ?? "—"} {s.unit ?? ""}
                  </td>
                  <td className="p-2 text-slate-300">{s.permissible_limit ?? "—"}</td>
                  <td className="p-2">
                    <span className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold ${stepStatusBadge(s.status)}`}>
                      {s.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {combos.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-slate-700 bg-slate-800/80 text-slate-300">
                <th className="p-2">Combination</th>
                <th className="p-2">Limit State</th>
                <th className="p-2">Clause</th>
                <th className="p-2 text-right">Combined Value</th>
                <th className="p-2">Note</th>
              </tr>
            </thead>
            <tbody>
              {combos.map((c) => (
                <tr key={String(c.id)} className="border-b border-slate-800">
                  <td className="p-2 font-mono font-medium text-slate-100">{String(c.label)}</td>
                  <td className="p-2 text-slate-300">{String(c.limit_state)}</td>
                  <td className="p-2 text-cyan-300">{String(c.clause)}</td>
                  <td className="p-2 text-right font-mono text-slate-100">
                    {String(c.combined_value)} {String(c.unit)}
                  </td>
                  <td className="p-2 text-slate-400">{String(c.note)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="grid gap-3 pt-1 text-[11px] sm:grid-cols-2">
        <div className="rounded border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="mb-1 font-semibold text-slate-300">Assumptions</div>
          <ul className="list-disc space-y-0.5 pl-4 text-slate-400">
            {env.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
        <div className="rounded border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="mb-1 font-semibold text-slate-300">Limitations</div>
          <ul className="list-disc space-y-0.5 pl-4 text-slate-400">
            {env.limitations.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

export function StandardsRegistryPanel() {
  const { token, activeProjectId, setActiveProjectId } = useAppStore();
  const [tab, setTab] = useState<TabId>("registry");
  const [search, setSearch] = useState("");
  const [moduleFilter, setModuleFilter] = useState("");
  const [selectedRevisionId, setSelectedRevisionId] = useState<string>("");
  const [calcError, setCalcError] = useState<string | null>(null);
  const [calcRunning, setCalcRunning] = useState(false);
  const [calcResult, setCalcResult] = useState<IsCalcEnvelope | null>(null);

  // Explicit empty form states — zero invented engineering defaults!
  const [beam, setBeam] = useState({
    member_label: "",
    b_mm: "",
    overall_depth_mm: "",
    effective_cover_mm: "",
    span_m: "",
    support_condition: "SIMPLY_SUPPORTED",
    fck_mpa: "",
    fy_mpa: "500",
    factored_moment_knm: "",
    factored_shear_kn: "",
    provided_ast_mm2: "",
  });
  const [col, setCol] = useState({
    member_label: "",
    b_mm: "",
    d_mm: "",
    unsupported_length_mm: "",
    effective_length_factor_k: "",
    fck_mpa: "",
    fy_mpa: "500",
    factored_axial_load_kn: "",
    provided_asc_mm2: "",
    bars_lapped_in_zone: true,
  });
  const [combos, setCombos] = useState({
    load_label: "",
    dead_load_value: "",
    live_load_value: "",
    wind_load_value: "",
    seismic_load_value: "",
    unit: "kN/m",
    include_serviceability: true,
  });
  const [seismic, setSeismic] = useState({
    building_label: "",
    seismic_zone: "III",
    soil_type: "II",
    importance_class: "ORDINARY",
    structural_system: "RC_SMRF",
    building_height_m: "",
    period_mode: "RC_MRF_BARE",
    base_dimension_d_m: "",
    user_period_s: "",
    seismic_weight_kn: "",
  });
  const [beamDet, setBeamDet] = useState({
    member_label: "",
    b_mm: "",
    overall_depth_mm: "",
    effective_cover_tension_mm: "",
    effective_cover_compression_mm: "",
    fck_mpa: "",
    fy_mpa: "500",
    factored_moment_knm: "",
    factored_shear_kn: "",
    stirrup_dia_mm: "",
    stirrup_legs: "2",
    stirrup_fy_mpa: "415",
  });
  const [wind, setWind] = useState({
    structure_label: "",
    basic_wind_speed_vb_ms: "",
    height_z_m: "",
    terrain_category: "2",
    k1_probability_factor: "",
    k3_topography_factor: "",
    k4_cyclonic_factor: "",
    kd_directionality_factor: "",
    ka_area_averaging_factor: "",
    kc_combination_factor: "",
    net_pressure_coeff_cp: "",
    exposed_area_m2: "",
  });
  const [bearing, setBearing] = useState({
    footing_label: "",
    footing_shape: "SQUARE",
    shear_failure_mode: "GENERAL",
    width_b_m: "",
    length_l_m: "",
    depth_df_m: "",
    cohesion_c_kpa: "",
    friction_angle_phi_deg: "",
    bulk_unit_weight_gamma_kn_m3: "",
    submerged_unit_weight_gamma_sub_kn_m3: "",
    water_table_depth_dw_m: "",
    load_inclination_alpha_deg: "",
    factor_of_safety: "",
  });

  const standardsQ = useQuery({
    queryKey: ["bis-standards"],
    queryFn: () => standardsApi.listStandards(),
  });
  const projectsQ = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.listProjects(token!),
    enabled: Boolean(token),
  });
  const resolvedProjectId = activeProjectId ?? projectsQ.data?.[0]?.id ?? "";
  const revisionsQ = useQuery({
    queryKey: ["project-revisions", resolvedProjectId],
    queryFn: () => api.listRevisions(token!, resolvedProjectId),
    enabled: Boolean(token && resolvedProjectId),
  });
  const resolvedRevisionId =
    revisionsQ.data?.some((r) => r.id === selectedRevisionId)
      ? selectedRevisionId
      : (revisionsQ.data?.[revisionsQ.data.length - 1]?.id ?? "");

  const filtered = (standardsQ.data?.standards ?? []).filter((s) => {
    if (moduleFilter && !s.applicable_modules.includes(moduleFilter)) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return `${s.code_number} ${s.title} ${s.category} ${s.applicability_conditions} ${s.superseded_or_transition_note ?? ""}`
      .toLowerCase()
      .includes(q);
  });

  async function submitCheck(
    endpoint:
      | "beam-lsm"
      | "beam-detailed"
      | "short-column"
      | "load-combinations"
      | "wind-load"
      | "seismic-base-shear"
      | "bearing-capacity",
    payload: Record<string, unknown>,
  ) {
    setCalcError(null);
    setCalcResult(null);
    if (!token || !resolvedProjectId || !resolvedRevisionId) {
      setCalcError("Select a project and revision first so the calculation run is persisted with traceability.");
      return;
    }
    setCalcRunning(true);
    try {
      const res = await standardsApi.runIsCheck(token, resolvedProjectId, resolvedRevisionId, endpoint, payload);
      setCalcResult(res);
    } catch (err) {
      setCalcError(err instanceof Error ? err.message : "Calculation failed.");
    } finally {
      setCalcRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-1.5 inline-flex items-center gap-2 rounded border border-cyan-500/40 bg-cyan-950/40 px-2 py-0.5 text-[11px] font-medium text-cyan-200">
            <BookOpen className="h-3.5 w-3.5" /> Indian Standards (IS/BIS) Compliance Workspace
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-100">
            BIS Standards Registry & Preliminary IS Checks
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-400">
            Central registry tracking active, transitional, superseded, and withdrawn Indian Standards plus
            deterministic preliminary calculators with step-by-step clause traceability.
          </p>
        </div>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-100">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div>
          <strong>Engineering Honesty & Copyright Notice:</strong>{" "}
          {standardsQ.data?.copyright_notice ??
            "Preliminary checks require qualified civil/structural engineer review and never certify construction safety."}
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-3 text-xs">
        {(
          [
            ["registry", "BIS Registry"],
            ["beam", "IS 456 Beam LSM"],
            ["beamDetailed", "IS 456 Doubly + Stirrups"],
            ["column", "IS 456 Short Column"],
            ["combos", "IS 875 / Table 18"],
            ["wind", "IS 875-3 Wind"],
            ["seismic", "IS 1893:2016 Seismic"],
            ["bearing", "IS 6403 Bearing"],
            ["more", "More IS Checks (12)"],
          ] as Array<[TabId, string]>
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => {
              setTab(id);
              setCalcResult(null);
              setCalcError(null);
            }}
            className={`rounded-lg px-3 py-1.5 font-medium transition ${
              tab === id
                ? "bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40"
                : "bg-slate-900 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "registry" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative min-w-[240px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search IS code, title, clause, or status (e.g. IS 456, 1893, NBCS)…"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-xs text-slate-100"
              />
            </div>
            <select
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            >
              <option value="">All modules</option>
              <option value="structural">structural</option>
              <option value="qto_cost">qto_cost</option>
              <option value="gis">gis</option>
              <option value="bim">bim</option>
              <option value="reporting">reporting</option>
              <option value="ai_assistant">ai_assistant</option>
            </select>
          </div>

          {standardsQ.isLoading && (
            <div className="flex items-center gap-2 py-8 text-xs text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading BIS registry…
            </div>
          )}

          <div className="grid gap-3">
            {filtered.map((s) => {
              const vp = verificationPill(s.verification_status);
              return (
                <div key={s.id} className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-semibold text-slate-100">{s.code_number}</span>
                        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${statusPill(s.status)}`}>
                          {s.status}
                        </span>
                        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${vp.cls}`}>
                          {vp.label}
                        </span>
                      </div>
                      <div className="mt-1 text-slate-200">{s.title}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
                        {s.revision_label} · Engine: <code>{s.engine_implementation_status}</code> · Verified: {s.verified_date}
                      </div>
                    </div>
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                      {s.category}
                    </span>
                  </div>

                  {s.superseded_or_transition_note && (
                    <div className="mt-2 rounded border border-amber-500/40 bg-amber-950/40 px-2.5 py-1.5 text-[11px] text-amber-100">
                      <strong>Status Notice:</strong> {s.superseded_or_transition_note}
                    </div>
                  )}

                  {s.amendments.length > 0 && (
                    <div className="mt-2 text-[11px] text-slate-400">
                      <strong className="text-slate-300">Amendments:</strong> {s.amendments.join(" · ")}
                    </div>
                  )}

                  {s.clauses.length > 0 && (
                    <div className="mt-3 space-y-1 border-t border-slate-800 pt-2">
                      {s.clauses.map((c) => (
                        <div key={c.clause_ref} className="flex flex-wrap items-baseline justify-between gap-2 text-[11px]">
                          <div>
                            <span className="font-mono font-medium text-cyan-300">{c.clause_ref}</span>{" "}
                            <span className="text-slate-200">— {c.title}:</span>{" "}
                            <span className="text-slate-400">{c.formula_summary ?? c.applicability}</span>
                          </div>
                          <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                            {c.implemented_in_engine ? "Implemented" : "Reference only"}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {tab !== "registry" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-xs">
            <Calculator className="h-4 w-4 text-cyan-400" />
            <label className="text-slate-400">Project:</label>
            <select
              value={resolvedProjectId}
              onChange={(e) => {
                setActiveProjectId(e.target.value || null);
                setSelectedRevisionId("");
              }}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-100"
            >
              {(projectsQ.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.project_code} — {p.name}
                </option>
              ))}
            </select>
            <label className="text-slate-400">Revision:</label>
            <select
              value={resolvedRevisionId}
              onChange={(e) => setSelectedRevisionId(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-100"
            >
              {(revisionsQ.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  Rev {r.rev_number} — {r.label}
                </option>
              ))}
            </select>
            <span className="text-[11px] text-amber-200">All inputs are explicit — zero hidden defaults.</span>
          </div>

          {tab === "more" && (
            <ExtendedIsTools
              token={token}
              projectId={resolvedProjectId}
              revisionId={resolvedRevisionId}
              onResult={(env) => {
                setCalcError(null);
                setCalcResult(env);
              }}
              onError={(msg) => {
                setCalcResult(null);
                setCalcError(msg || null);
              }}
            />
          )}

          {tab === "beamDetailed" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("beam-detailed", {
                  member_label: beamDet.member_label,
                  b_mm: Number(beamDet.b_mm),
                  overall_depth_mm: Number(beamDet.overall_depth_mm),
                  effective_cover_tension_mm: Number(beamDet.effective_cover_tension_mm),
                  effective_cover_compression_mm: Number(beamDet.effective_cover_compression_mm),
                  fck_mpa: Number(beamDet.fck_mpa),
                  fy_mpa: Number(beamDet.fy_mpa),
                  factored_moment_knm: Number(beamDet.factored_moment_knm),
                  factored_shear_kn: Number(beamDet.factored_shear_kn),
                  stirrup_dia_mm: Number(beamDet.stirrup_dia_mm),
                  stirrup_legs: Number(beamDet.stirrup_legs),
                  stirrup_fy_mpa: Number(beamDet.stirrup_fy_mpa),
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Member label (e.g. B1)" value={beamDet.member_label} onChange={(e) => setBeamDet({ ...beamDet, member_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Width b (mm)" value={beamDet.b_mm} onChange={(e) => setBeamDet({ ...beamDet, b_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Overall depth D (mm)" value={beamDet.overall_depth_mm} onChange={(e) => setBeamDet({ ...beamDet, overall_depth_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Tension cover (mm)" value={beamDet.effective_cover_tension_mm} onChange={(e) => setBeamDet({ ...beamDet, effective_cover_tension_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Compression cover d' (mm)" value={beamDet.effective_cover_compression_mm} onChange={(e) => setBeamDet({ ...beamDet, effective_cover_compression_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Concrete f_ck (MPa, >=20)" value={beamDet.fck_mpa} onChange={(e) => setBeamDet({ ...beamDet, fck_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={beamDet.fy_mpa} onChange={(e) => setBeamDet({ ...beamDet, fy_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="250">Main steel Fe 250</option>
                <option value="415">Main steel Fe 415</option>
                <option value="500">Main steel Fe 500</option>
                <option value="550">Main steel Fe 550</option>
              </select>
              <input required type="number" step="any" placeholder="Factored M_u (kN·m)" value={beamDet.factored_moment_knm} onChange={(e) => setBeamDet({ ...beamDet, factored_moment_knm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Factored V_u (kN)" value={beamDet.factored_shear_kn} onChange={(e) => setBeamDet({ ...beamDet, factored_shear_kn: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Stirrup bar dia (mm)" value={beamDet.stirrup_dia_mm} onChange={(e) => setBeamDet({ ...beamDet, stirrup_dia_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" min="2" max="8" placeholder="Stirrup legs (2–8)" value={beamDet.stirrup_legs} onChange={(e) => setBeamDet({ ...beamDet, stirrup_legs: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={beamDet.stirrup_fy_mpa} onChange={(e) => setBeamDet({ ...beamDet, stirrup_fy_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="250">Stirrup Fe 250</option>
                <option value="415">Stirrup Fe 415</option>
                <option value="500">Stirrup Fe 500</option>
              </select>
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-3">
                {calcRunning ? "Calculating…" : "Run Doubly Reinforced + Stirrup Design"}
              </button>
            </form>
          )}

          {tab === "wind" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("wind-load", {
                  structure_label: wind.structure_label,
                  basic_wind_speed_vb_ms: Number(wind.basic_wind_speed_vb_ms),
                  height_z_m: Number(wind.height_z_m),
                  terrain_category: Number(wind.terrain_category),
                  k1_probability_factor: Number(wind.k1_probability_factor),
                  k3_topography_factor: Number(wind.k3_topography_factor),
                  k4_cyclonic_factor: Number(wind.k4_cyclonic_factor),
                  kd_directionality_factor: Number(wind.kd_directionality_factor),
                  ka_area_averaging_factor: Number(wind.ka_area_averaging_factor),
                  kc_combination_factor: Number(wind.kc_combination_factor),
                  net_pressure_coeff_cp: wind.net_pressure_coeff_cp.trim() ? Number(wind.net_pressure_coeff_cp) : null,
                  exposed_area_m2: wind.exposed_area_m2.trim() ? Number(wind.exposed_area_m2) : null,
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Structure label" value={wind.structure_label} onChange={(e) => setWind({ ...wind, structure_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Basic wind speed V_b (m/s)" value={wind.basic_wind_speed_vb_ms} onChange={(e) => setWind({ ...wind, basic_wind_speed_vb_ms: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Height z (m)" value={wind.height_z_m} onChange={(e) => setWind({ ...wind, height_z_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={wind.terrain_category} onChange={(e) => setWind({ ...wind, terrain_category: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="1">Terrain Cat 1 (Open sea/flat)</option>
                <option value="2">Terrain Cat 2 (Open scattered)</option>
                <option value="3">Terrain Cat 3 (Suburban/wooded)</option>
                <option value="4">Terrain Cat 4 (City centre)</option>
              </select>
              <input required type="number" step="any" placeholder="k_1 risk factor (Table 1)" value={wind.k1_probability_factor} onChange={(e) => setWind({ ...wind, k1_probability_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="k_3 topography factor (>=1.0)" value={wind.k3_topography_factor} onChange={(e) => setWind({ ...wind, k3_topography_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="k_4 cyclonic factor (1.0–1.3)" value={wind.k4_cyclonic_factor} onChange={(e) => setWind({ ...wind, k4_cyclonic_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="K_d directionality (e.g. 0.9)" value={wind.kd_directionality_factor} onChange={(e) => setWind({ ...wind, kd_directionality_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="K_a area averaging (e.g. 0.8–1.0)" value={wind.ka_area_averaging_factor} onChange={(e) => setWind({ ...wind, ka_area_averaging_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="K_c combination (e.g. 0.9)" value={wind.kc_combination_factor} onChange={(e) => setWind({ ...wind, kc_combination_factor: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Net coeff C_p (optional)" value={wind.net_pressure_coeff_cp} onChange={(e) => setWind({ ...wind, net_pressure_coeff_cp: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Exposed area A m² (optional)" value={wind.exposed_area_m2} onChange={(e) => setWind({ ...wind, exposed_area_m2: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-3">
                {calcRunning ? "Calculating…" : "Compute IS 875 (Part 3):2015 Wind Load"}
              </button>
            </form>
          )}

          {tab === "bearing" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("bearing-capacity", {
                  footing_label: bearing.footing_label,
                  footing_shape: bearing.footing_shape,
                  shear_failure_mode: bearing.shear_failure_mode,
                  width_b_m: Number(bearing.width_b_m),
                  length_l_m: bearing.length_l_m.trim() ? Number(bearing.length_l_m) : null,
                  depth_df_m: Number(bearing.depth_df_m),
                  cohesion_c_kpa: Number(bearing.cohesion_c_kpa),
                  friction_angle_phi_deg: Number(bearing.friction_angle_phi_deg),
                  bulk_unit_weight_gamma_kn_m3: Number(bearing.bulk_unit_weight_gamma_kn_m3),
                  submerged_unit_weight_gamma_sub_kn_m3: bearing.submerged_unit_weight_gamma_sub_kn_m3.trim()
                    ? Number(bearing.submerged_unit_weight_gamma_sub_kn_m3)
                    : null,
                  water_table_depth_dw_m: bearing.water_table_depth_dw_m.trim()
                    ? Number(bearing.water_table_depth_dw_m)
                    : null,
                  load_inclination_alpha_deg: Number(bearing.load_inclination_alpha_deg),
                  factor_of_safety: Number(bearing.factor_of_safety),
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Footing label (e.g. F1)" value={bearing.footing_label} onChange={(e) => setBearing({ ...bearing, footing_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={bearing.footing_shape} onChange={(e) => setBearing({ ...bearing, footing_shape: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="SQUARE">Square Footing</option>
                <option value="RECTANGULAR">Rectangular Footing</option>
                <option value="STRIP">Strip Footing</option>
                <option value="CIRCULAR">Circular Footing</option>
              </select>
              <select value={bearing.shear_failure_mode} onChange={(e) => setBearing({ ...bearing, shear_failure_mode: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="GENERAL">General Shear Failure</option>
                <option value="LOCAL">Local Shear Failure (2/3 c, tan φ)</option>
              </select>
              <input required type="number" step="any" placeholder="Width B (m)" value={bearing.width_b_m} onChange={(e) => setBearing({ ...bearing, width_b_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              {bearing.footing_shape === "RECTANGULAR" && (
                <input required type="number" step="any" placeholder="Length L (m, >= B)" value={bearing.length_l_m} onChange={(e) => setBearing({ ...bearing, length_l_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              )}
              <input required type="number" step="any" placeholder="Foundation depth D_f (m)" value={bearing.depth_df_m} onChange={(e) => setBearing({ ...bearing, depth_df_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Cohesion c (kPa, soil report)" value={bearing.cohesion_c_kpa} onChange={(e) => setBearing({ ...bearing, cohesion_c_kpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Friction angle φ (deg)" value={bearing.friction_angle_phi_deg} onChange={(e) => setBearing({ ...bearing, friction_angle_phi_deg: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Bulk unit wt γ (kN/m³)" value={bearing.bulk_unit_weight_gamma_kn_m3} onChange={(e) => setBearing({ ...bearing, bulk_unit_weight_gamma_kn_m3: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Water table D_w m (optional)" value={bearing.water_table_depth_dw_m} onChange={(e) => setBearing({ ...bearing, water_table_depth_dw_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Submerged γ' kN/m³ (if D_w < D_f)" value={bearing.submerged_unit_weight_gamma_sub_kn_m3} onChange={(e) => setBearing({ ...bearing, submerged_unit_weight_gamma_sub_kn_m3: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Load inclination α (deg)" value={bearing.load_inclination_alpha_deg} onChange={(e) => setBearing({ ...bearing, load_inclination_alpha_deg: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Factor of safety (e.g. 2.5 or 3.0)" value={bearing.factor_of_safety} onChange={(e) => setBearing({ ...bearing, factor_of_safety: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-2">
                {calcRunning ? "Calculating…" : "Compute IS 6403:1981 Bearing Capacity"}
              </button>
            </form>
          )}

          {tab === "beam" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("beam-lsm", {
                  member_label: beam.member_label,
                  b_mm: Number(beam.b_mm),
                  overall_depth_mm: Number(beam.overall_depth_mm),
                  effective_cover_mm: Number(beam.effective_cover_mm),
                  span_m: Number(beam.span_m),
                  support_condition: beam.support_condition,
                  fck_mpa: Number(beam.fck_mpa),
                  fy_mpa: Number(beam.fy_mpa),
                  factored_moment_knm: Number(beam.factored_moment_knm),
                  factored_shear_kn: Number(beam.factored_shear_kn),
                  provided_ast_mm2: beam.provided_ast_mm2.trim() ? Number(beam.provided_ast_mm2) : null,
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Member label (e.g. B1)" value={beam.member_label} onChange={(e) => setBeam({ ...beam, member_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Width b (mm)" value={beam.b_mm} onChange={(e) => setBeam({ ...beam, b_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Overall depth D (mm)" value={beam.overall_depth_mm} onChange={(e) => setBeam({ ...beam, overall_depth_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Effective cover (mm)" value={beam.effective_cover_mm} onChange={(e) => setBeam({ ...beam, effective_cover_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Span L (m)" value={beam.span_m} onChange={(e) => setBeam({ ...beam, span_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={beam.support_condition} onChange={(e) => setBeam({ ...beam, support_condition: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="SIMPLY_SUPPORTED">Simply Supported (L/d=20)</option>
                <option value="CONTINUOUS">Continuous (L/d=26)</option>
                <option value="CANTILEVER">Cantilever (L/d=7)</option>
              </select>
              <input required type="number" step="any" placeholder="Concrete f_ck (MPa, >=20)" value={beam.fck_mpa} onChange={(e) => setBeam({ ...beam, fck_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={beam.fy_mpa} onChange={(e) => setBeam({ ...beam, fy_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="250">Fe 250 (250 MPa)</option>
                <option value="415">Fe 415 (415 MPa)</option>
                <option value="500">Fe 500 (500 MPa)</option>
                <option value="550">Fe 550 (550 MPa)</option>
              </select>
              <input required type="number" step="any" placeholder="Factored M_u (kN·m)" value={beam.factored_moment_knm} onChange={(e) => setBeam({ ...beam, factored_moment_knm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Factored V_u (kN)" value={beam.factored_shear_kn} onChange={(e) => setBeam({ ...beam, factored_shear_kn: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Provided A_st (mm², optional)" value={beam.provided_ast_mm2} onChange={(e) => setBeam({ ...beam, provided_ast_mm2: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50">
                {calcRunning ? "Calculating…" : "Run IS 456 Beam Check"}
              </button>
            </form>
          )}

          {tab === "column" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("short-column", {
                  member_label: col.member_label,
                  b_mm: Number(col.b_mm),
                  d_mm: Number(col.d_mm),
                  unsupported_length_mm: Number(col.unsupported_length_mm),
                  effective_length_factor_k: Number(col.effective_length_factor_k),
                  fck_mpa: Number(col.fck_mpa),
                  fy_mpa: Number(col.fy_mpa),
                  factored_axial_load_kn: Number(col.factored_axial_load_kn),
                  provided_asc_mm2: Number(col.provided_asc_mm2),
                  bars_lapped_in_zone: col.bars_lapped_in_zone,
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Column label (e.g. C1)" value={col.member_label} onChange={(e) => setCol({ ...col, member_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Width b (mm)" value={col.b_mm} onChange={(e) => setCol({ ...col, b_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Depth D (mm)" value={col.d_mm} onChange={(e) => setCol({ ...col, d_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Unsupported length l_u (mm)" value={col.unsupported_length_mm} onChange={(e) => setCol({ ...col, unsupported_length_mm: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Effective length factor k" value={col.effective_length_factor_k} onChange={(e) => setCol({ ...col, effective_length_factor_k: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Concrete f_ck (MPa, >=20)" value={col.fck_mpa} onChange={(e) => setCol({ ...col, fck_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={col.fy_mpa} onChange={(e) => setCol({ ...col, fy_mpa: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="250">Fe 250</option>
                <option value="415">Fe 415</option>
                <option value="500">Fe 500</option>
                <option value="550">Fe 550</option>
              </select>
              <input required type="number" step="any" placeholder="Factored P_u (kN)" value={col.factored_axial_load_kn} onChange={(e) => setCol({ ...col, factored_axial_load_kn: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Provided A_sc (mm²)" value={col.provided_asc_mm2} onChange={(e) => setCol({ ...col, provided_asc_mm2: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <label className="flex items-center gap-2 text-slate-300">
                <input type="checkbox" checked={col.bars_lapped_in_zone} onChange={(e) => setCol({ ...col, bars_lapped_in_zone: e.target.checked })} />
                Bars lapped in zone (4% limit)
              </label>
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-2">
                {calcRunning ? "Calculating…" : "Run IS 456 Short Column Check"}
              </button>
            </form>
          )}

          {tab === "combos" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("load-combinations", {
                  load_label: combos.load_label,
                  dead_load_value: Number(combos.dead_load_value),
                  live_load_value: Number(combos.live_load_value),
                  wind_load_value: combos.wind_load_value.trim() ? Number(combos.wind_load_value) : null,
                  seismic_load_value: combos.seismic_load_value.trim() ? Number(combos.seismic_load_value) : null,
                  unit: combos.unit,
                  include_serviceability: combos.include_serviceability,
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Load case label" value={combos.load_label} onChange={(e) => setCombos({ ...combos, load_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Unfactored DL" value={combos.dead_load_value} onChange={(e) => setCombos({ ...combos, dead_load_value: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required type="number" step="any" placeholder="Unfactored LL" value={combos.live_load_value} onChange={(e) => setCombos({ ...combos, live_load_value: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Unfactored WL (optional)" value={combos.wind_load_value} onChange={(e) => setCombos({ ...combos, wind_load_value: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input type="number" step="any" placeholder="Unfactored EL (optional)" value={combos.seismic_load_value} onChange={(e) => setCombos({ ...combos, seismic_load_value: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <input required placeholder="Unit (e.g. kN/m, kN)" value={combos.unit} onChange={(e) => setCombos({ ...combos, unit: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <label className="flex items-center gap-2 text-slate-300">
                <input type="checkbox" checked={combos.include_serviceability} onChange={(e) => setCombos({ ...combos, include_serviceability: e.target.checked })} />
                Include SLS combinations
              </label>
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-2">
                {calcRunning ? "Calculating…" : "Generate Table 18 Load Combinations"}
              </button>
            </form>
          )}

          {tab === "seismic" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submitCheck("seismic-base-shear", {
                  building_label: seismic.building_label,
                  seismic_zone: seismic.seismic_zone,
                  soil_type: seismic.soil_type,
                  importance_class: seismic.importance_class,
                  structural_system: seismic.structural_system,
                  building_height_m: Number(seismic.building_height_m),
                  period_mode: seismic.period_mode,
                  base_dimension_d_m: seismic.base_dimension_d_m.trim() ? Number(seismic.base_dimension_d_m) : null,
                  user_period_s: seismic.user_period_s.trim() ? Number(seismic.user_period_s) : null,
                  seismic_weight_kn: Number(seismic.seismic_weight_kn),
                });
              }}
              className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs sm:grid-cols-3"
            >
              <input required placeholder="Building label" value={seismic.building_label} onChange={(e) => setSeismic({ ...seismic, building_label: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={seismic.seismic_zone} onChange={(e) => setSeismic({ ...seismic, seismic_zone: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="II">Zone II (Z=0.10)</option>
                <option value="III">Zone III (Z=0.16)</option>
                <option value="IV">Zone IV (Z=0.24)</option>
                <option value="V">Zone V (Z=0.36)</option>
              </select>
              <select value={seismic.soil_type} onChange={(e) => setSeismic({ ...seismic, soil_type: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="I">Soil Type I (Rock/Hard)</option>
                <option value="II">Soil Type II (Medium)</option>
                <option value="III">Soil Type III (Soft)</option>
              </select>
              <select value={seismic.importance_class} onChange={(e) => setSeismic({ ...seismic, importance_class: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="ORDINARY">Ordinary (I=1.0)</option>
                <option value="IMPORTANT">Important (I=1.2)</option>
                <option value="CRITICAL_LIFELINE">Critical/Lifeline (I=1.5)</option>
              </select>
              <select value={seismic.structural_system} onChange={(e) => setSeismic({ ...seismic, structural_system: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="RC_SMRF">RC SMRF (R=5.0, IS 13920)</option>
                <option value="RC_OMRF">RC OMRF (R=3.0, Zone II only)</option>
                <option value="RC_ORDINARY_SHEAR_WALL">RC Ordinary Shear Wall (R=4.0)</option>
                <option value="RC_DUCTILE_SHEAR_WALL">RC Ductile Shear Wall (R=5.0)</option>
                <option value="STEEL_SMF">Steel SMF (R=5.0)</option>
              </select>
              <input required type="number" step="any" placeholder="Building height h (m)" value={seismic.building_height_m} onChange={(e) => setSeismic({ ...seismic, building_height_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <select value={seismic.period_mode} onChange={(e) => setSeismic({ ...seismic, period_mode: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5">
                <option value="RC_MRF_BARE">RC MRF Bare (0.075·h^0.75)</option>
                <option value="STEEL_MRF">Steel MRF (0.080·h^0.75)</option>
                <option value="INFILLED_OTHER">Infilled/Other (0.09·h/√d)</option>
                <option value="USER_SPECIFIED">User Specified T_a</option>
              </select>
              {seismic.period_mode === "INFILLED_OTHER" && (
                <input required type="number" step="any" placeholder="Base dimension d (m)" value={seismic.base_dimension_d_m} onChange={(e) => setSeismic({ ...seismic, base_dimension_d_m: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              )}
              {seismic.period_mode === "USER_SPECIFIED" && (
                <input required type="number" step="any" placeholder="Period T_a (s)" value={seismic.user_period_s} onChange={(e) => setSeismic({ ...seismic, user_period_s: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              )}
              <input required type="number" step="any" placeholder="Seismic weight W (kN)" value={seismic.seismic_weight_kn} onChange={(e) => setSeismic({ ...seismic, seismic_weight_kn: e.target.value })} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5" />
              <button type="submit" disabled={calcRunning} className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50">
                {calcRunning ? "Calculating…" : "Compute IS 1893 Base Shear"}
              </button>
            </form>
          )}

          {calcError && (
            <div className="rounded-lg border border-rose-500/50 bg-rose-950/50 p-3 text-xs text-rose-200">
              {calcError}
            </div>
          )}
          {calcResult && <ResultTraceView env={calcResult} />}
        </div>
      )}
    </div>
  );
}
