import { useState } from "react";
import { standardsApi, type IsCalcEnvelope } from "./api";

type ToolKey =
  | "torsion"
  | "t-beam"
  | "biaxial-column"
  | "ductile-is13920"
  | "seismic-distribution"
  | "wind-gust"
  | "steel-member"
  | "mix-design"
  | "soil-classification"
  | "settlement"
  | "pile-capacity"
  | "qto-deductions";

interface FieldDef {
  key: string;
  label: string;
  type?: "text" | "number" | "select";
  options?: string[];
  required?: boolean;
}

const TOOL_SPECS: Array<{ key: ToolKey; title: string; std: string; fields: FieldDef[] }> = [
  {
    key: "torsion",
    title: "IS 456 Torsion + Bending + Shear",
    std: "IS 456:2000 Cl. 41.3 / 41.4",
    fields: [
      { key: "member_label", label: "Member label", type: "text", required: true },
      { key: "b_mm", label: "Width b (mm)", type: "number", required: true },
      { key: "overall_depth_mm", label: "Overall depth D (mm)", type: "number", required: true },
      { key: "effective_cover_mm", label: "Effective cover (mm)", type: "number", required: true },
      { key: "fck_mpa", label: "f_ck (MPa, >=20)", type: "number", required: true },
      { key: "factored_moment_knm", label: "Factored M_u (kN·m)", type: "number", required: true },
      { key: "factored_shear_kn", label: "Factored V_u (kN)", type: "number", required: true },
      { key: "factored_torsion_knm", label: "Factored T_u (kN·m)", type: "number", required: true },
    ],
  },
  {
    key: "t-beam",
    title: "IS 456 Flanged T-Beam Capacity",
    std: "IS 456:2000 Annex G.2",
    fields: [
      { key: "member_label", label: "Member label", type: "text", required: true },
      { key: "bf_mm", label: "Flange width b_f (mm)", type: "number", required: true },
      { key: "bw_mm", label: "Web width b_w (mm)", type: "number", required: true },
      { key: "df_mm", label: "Flange depth D_f (mm)", type: "number", required: true },
      { key: "effective_depth_d_mm", label: "Effective depth d (mm)", type: "number", required: true },
      { key: "fck_mpa", label: "f_ck (MPa)", type: "number", required: true },
      { key: "fy_mpa", label: "Steel grade f_y", type: "select", options: ["250", "415", "500", "550"], required: true },
      { key: "factored_moment_knm", label: "Factored M_u (kN·m)", type: "number", required: true },
    ],
  },
  {
    key: "biaxial-column",
    title: "IS 456 Slender & Biaxial Column",
    std: "IS 456:2000 Cl. 39.6 / 39.7",
    fields: [
      { key: "member_label", label: "Column label", type: "text", required: true },
      { key: "b_mm", label: "Width b (mm)", type: "number", required: true },
      { key: "d_mm", label: "Depth D (mm)", type: "number", required: true },
      { key: "lex_mm", label: "Effective l_ex (mm)", type: "number", required: true },
      { key: "ley_mm", label: "Effective l_ey (mm)", type: "number", required: true },
      { key: "fck_mpa", label: "f_ck (MPa)", type: "number", required: true },
      { key: "fy_mpa", label: "f_y", type: "select", options: ["250", "415", "500", "550"], required: true },
      { key: "provided_asc_mm2", label: "Provided A_sc (mm²)", type: "number", required: true },
      { key: "factored_pu_kn", label: "Factored P_u (kN)", type: "number", required: true },
      { key: "applied_mux_knm", label: "Applied M_ux (kN·m)", type: "number", required: true },
      { key: "applied_muy_knm", label: "Applied M_uy (kN·m)", type: "number", required: true },
      { key: "uniaxial_mux1_knm", label: "Uniaxial M_ux1 (kN·m, SP 16)", type: "number", required: true },
      { key: "uniaxial_muy1_knm", label: "Uniaxial M_uy1 (kN·m, SP 16)", type: "number", required: true },
    ],
  },
  {
    key: "ductile-is13920",
    title: "IS 13920 Ductile Detailing Screening",
    std: "IS 13920:2016 (Am. 1 & 2)",
    fields: [
      { key: "label", label: "Joint label", type: "text", required: true },
      { key: "beam_b_mm", label: "Beam width b (mm)", type: "number", required: true },
      { key: "beam_d_mm", label: "Beam depth D (mm)", type: "number", required: true },
      { key: "beam_effective_d_mm", label: "Beam eff. d (mm)", type: "number", required: true },
      { key: "beam_clear_span_mm", label: "Beam clear span (mm)", type: "number", required: true },
      { key: "fck_mpa", label: "f_ck (MPa)", type: "number", required: true },
      { key: "fy_mpa", label: "f_y", type: "select", options: ["415", "500", "550"], required: true },
      { key: "beam_tension_ast_mm2", label: "Beam tension A_st (mm²)", type: "number", required: true },
      { key: "beam_min_long_bar_dia_mm", label: "Min long bar dia (mm)", type: "number", required: true },
      { key: "provided_hinge_hoop_spacing_mm", label: "Hinge hoop spacing (mm)", type: "number", required: true },
      { key: "column_min_dim_mm", label: "Column min dim (mm)", type: "number", required: true },
      { key: "sum_column_mc_knm", label: "Sum M_c (kN·m)", type: "number", required: true },
      { key: "sum_beam_mb_knm", label: "Sum M_b (kN·m)", type: "number", required: true },
    ],
  },
  {
    key: "seismic-distribution",
    title: "IS 1893 Vertical Distribution & Drift",
    std: "IS 1893 (Part 1):2016 Cl. 7.6.3 / 7.11.1",
    fields: [
      { key: "building_label", label: "Building label", type: "text", required: true },
      { key: "base_shear_vb_kn", label: "Base shear V_B (kN)", type: "number", required: true },
    ],
  },
  {
    key: "wind-gust",
    title: "IS 875-3 Dynamic Gust Screening",
    std: "IS 875 (Part 3):2015 Cl. 10",
    fields: [
      { key: "structure_label", label: "Structure label", type: "text", required: true },
      { key: "height_h_m", label: "Height h (m)", type: "number", required: true },
      { key: "least_lateral_dim_d_m", label: "Least lateral dim d (m)", type: "number", required: true },
      { key: "fundamental_freq_hz", label: "Natural frequency f (Hz)", type: "number", required: true },
    ],
  },
  {
    key: "steel-member",
    title: "IS 800 Steel Member Limit States",
    std: "IS 800:2007 / 2026 (Transition)",
    fields: [
      { key: "member_label", label: "Section label", type: "text", required: true },
      { key: "gross_area_ag_mm2", label: "Gross area A_g (mm²)", type: "number", required: true },
      { key: "net_area_anc_mm2", label: "Net area A_nc (mm², optional)", type: "number" },
      { key: "fy_mpa", label: "Yield f_y (MPa)", type: "number", required: true },
      { key: "fu_mpa", label: "Ultimate f_u (MPa)", type: "number", required: true },
      { key: "effective_length_kl_mm", label: "KL (mm)", type: "number", required: true },
      { key: "radius_of_gyration_r_mm", label: "r (mm)", type: "number", required: true },
      { key: "buckling_class", label: "Buckling class", type: "select", options: ["a", "b", "c", "d"], required: true },
      { key: "plastic_modulus_zp_mm3", label: "Z_p (mm³, optional)", type: "number" },
      { key: "web_shear_area_av_mm2", label: "A_v (mm², optional)", type: "number" },
      { key: "demand_tension_kn", label: "Tension demand (kN)", type: "number" },
      { key: "demand_compression_kn", label: "Compression demand (kN)", type: "number" },
      { key: "demand_moment_knm", label: "Moment demand (kN·m)", type: "number" },
      { key: "demand_shear_kn", label: "Shear demand (kN)", type: "number" },
    ],
  },
  {
    key: "mix-design",
    title: "IS 10262 Concrete Mix Proportioning",
    std: "IS 10262:2019",
    fields: [
      { key: "mix_label", label: "Mix label", type: "text", required: true },
      { key: "fck_mpa", label: "f_ck (MPa)", type: "number", required: true },
      { key: "assumed_std_dev_s_mpa", label: "Std dev S (MPa)", type: "number", required: true },
      { key: "nominal_max_agg_mm", label: "Max agg size (mm)", type: "select", options: ["10", "20", "40"], required: true },
      { key: "target_slump_mm", label: "Target slump (mm)", type: "number", required: true },
      { key: "admixture_water_reduction_pct", label: "Admixture water red. (%)", type: "number", required: true },
      { key: "wc_ratio", label: "Target w/c ratio", type: "number", required: true },
      { key: "max_wc_ratio_durability", label: "Max w/c durability", type: "number", required: true },
      { key: "min_cement_kg_m3", label: "Min cement (kg/m³)", type: "number", required: true },
      { key: "max_cement_kg_m3", label: "Max cement (kg/m³)", type: "number", required: true },
      { key: "ca_volume_fraction", label: "CA vol fraction (0.4-0.75)", type: "number", required: true },
      { key: "sg_cement", label: "SG cement", type: "number", required: true },
      { key: "sg_ca", label: "SG coarse agg", type: "number", required: true },
      { key: "sg_fa", label: "SG fine agg", type: "number", required: true },
    ],
  },
  {
    key: "soil-classification",
    title: "IS 1498 Soil Classification (ISCS)",
    std: "IS 1498:1970",
    fields: [
      { key: "sample_label", label: "Sample ID", type: "text", required: true },
      { key: "gravel_pct", label: "Gravel (%)", type: "number", required: true },
      { key: "sand_pct", label: "Sand (%)", type: "number", required: true },
      { key: "passing_75um_pct", label: "Fines <75μm (%)", type: "number", required: true },
      { key: "liquid_limit_ll_pct", label: "Liquid Limit LL (%)", type: "number" },
      { key: "plastic_limit_pl_pct", label: "Plastic Limit PL (%)", type: "number" },
      { key: "cu", label: "C_u (optional)", type: "number" },
      { key: "cc", label: "C_c (optional)", type: "number" },
    ],
  },
  {
    key: "settlement",
    title: "IS 8009 Immediate Elastic Settlement",
    std: "IS 8009 (Part 1):1976",
    fields: [
      { key: "footing_label", label: "Footing label", type: "text", required: true },
      { key: "net_pressure_q_kpa", label: "Net pressure q (kPa)", type: "number", required: true },
      { key: "width_b_m", label: "Width B (m)", type: "number", required: true },
      { key: "poissons_ratio_mu", label: "Poisson's ratio μ", type: "number", required: true },
      { key: "influence_factor_if", label: "Influence factor I_f", type: "number", required: true },
      { key: "elastic_modulus_es_kpa", label: "Elastic modulus E_s (kPa)", type: "number", required: true },
      { key: "permissible_settlement_mm", label: "Permissible limit (mm)", type: "number", required: true },
    ],
  },
  {
    key: "pile-capacity",
    title: "IS 2911 Single Pile Axial Capacity (Cohesive)",
    std: "IS 2911 (Part 1/Sec 2):2010",
    fields: [
      { key: "pile_label", label: "Pile label", type: "text", required: true },
      { key: "diameter_m", label: "Diameter (m)", type: "number", required: true },
      { key: "embedded_length_m", label: "Length L (m)", type: "number", required: true },
      { key: "cu_tip_kpa", label: "c_u at tip (kPa)", type: "number", required: true },
      { key: "cu_shaft_avg_kpa", label: "Avg shaft c_u (kPa)", type: "number", required: true },
      { key: "adhesion_factor_alpha", label: "Adhesion factor α", type: "number", required: true },
      { key: "factor_of_safety", label: "FOS (>=2.0)", type: "number", required: true },
    ],
  },
  {
    key: "qto-deductions",
    title: "IS 1200-2:2025 Concrete Deduction Rules",
    std: "IS 1200 (Part 2):2025",
    fields: [
      { key: "element_label", label: "Element label", type: "text", required: true },
      { key: "gross_concrete_volume_m3", label: "Gross volume (m³)", type: "number", required: true },
    ],
  },
];

interface Props {
  token: string | null;
  projectId: string;
  revisionId: string;
  onResult: (env: IsCalcEnvelope) => void;
  onError: (msg: string) => void;
}

export function ExtendedIsTools({ token, projectId, revisionId, onResult, onError }: Props) {
  const [selected, setSelected] = useState<ToolKey>("torsion");
  const [values, setValues] = useState<Record<string, string>>({});
  const [storeysJson, setStoreysJson] = useState(
    '[{"storey_label":"F1","seismic_weight_kn":1000,"height_from_base_m":3.5,"storey_height_m":3.5,"elastic_drift_mm":10}]',
  );
  const [itemsJson, setItemsJson] = useState(
    '[{"label":"Opening","item_type":"OPENING","cross_section_area_m2":0.5,"volume_m3":0.1}]',
  );
  const [running, setRunning] = useState(false);

  const spec = TOOL_SPECS.find((t) => t.key === selected) ?? TOOL_SPECS[0];

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    onError("");
    if (!token || !projectId || !revisionId) {
      onError("Select a project and revision first so the calculation run is persisted.");
      return;
    }
    const payload: Record<string, unknown> = {};
    for (const f of spec.fields) {
      const raw = (values[f.key] ?? (f.type === "select" ? (f.options?.[0] ?? "") : "")).trim();
      if (!raw) continue;
      payload[f.key] =
        f.type === "number" || f.key === "fy_mpa" || f.key === "nominal_max_agg_mm"
          ? Number(raw)
          : raw;
    }
    try {
      if (selected === "seismic-distribution") {
        payload.storeys = JSON.parse(storeysJson);
      } else if (selected === "qto-deductions") {
        payload.items = JSON.parse(itemsJson);
      }
      setRunning(true);
      const env = await standardsApi.runIsCheck(token, projectId, revisionId, selected, payload);
      onResult(env);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Calculation failed.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
      <div className="flex flex-wrap items-center gap-3">
        <label className="font-medium text-slate-300">Select Check:</label>
        <select
          value={selected}
          onChange={(e) => {
            setSelected(e.target.value as ToolKey);
            setValues({});
            onError("");
          }}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
        >
          {TOOL_SPECS.map((t) => (
            <option key={t.key} value={t.key}>
              {t.title} ({t.std})
            </option>
          ))}
        </select>
        <span className="text-[11px] text-cyan-300">{spec.std}</span>
      </div>

      <form onSubmit={handleRun} className="grid gap-3 sm:grid-cols-3">
        {spec.fields.map((f) =>
          f.type === "select" ? (
            <label key={f.key} className="flex flex-col gap-1 text-[11px] text-slate-400">
              {f.label}
              <select
                required={f.required}
                value={values[f.key] ?? f.options?.[0] ?? ""}
                onChange={(e) => setValues({ ...values, [f.key]: e.target.value })}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                {(f.options ?? []).map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <input
              key={f.key}
              required={f.required}
              type={f.type ?? "text"}
              step="any"
              placeholder={f.label}
              value={values[f.key] ?? ""}
              onChange={(e) => setValues({ ...values, [f.key]: e.target.value })}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
            />
          ),
        )}

        {selected === "seismic-distribution" && (
          <label className="flex flex-col gap-1 text-[11px] text-slate-400 sm:col-span-3">
            Storeys JSON (explicit user weights, heights & optional elastic drift in mm)
            <textarea
              rows={3}
              value={storeysJson}
              onChange={(e) => setStoreysJson(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 p-2 font-mono text-[11px] text-slate-100"
            />
          </label>
        )}

        {selected === "qto-deductions" && (
          <label className="flex flex-col gap-1 text-[11px] text-slate-400 sm:col-span-3">
            Items JSON (OPENING, EMBEDDED_PIPE, BEAM_END, REBAR_STEEL)
            <textarea
              rows={3}
              value={itemsJson}
              onChange={(e) => setItemsJson(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 p-2 font-mono text-[11px] text-slate-100"
            />
          </label>
        )}

        <button
          type="submit"
          disabled={running}
          className="rounded-lg bg-cyan-600 px-4 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-3"
        >
          {running ? "Calculating…" : `Run ${spec.title}`}
        </button>
      </form>
    </div>
  );
}
