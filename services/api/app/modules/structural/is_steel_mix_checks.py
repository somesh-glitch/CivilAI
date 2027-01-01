"""IS 800:2007/2026 steel member checks, IS 10262:2019 concrete mix design, and IS 875-3 Cl. 10 gust screening.

Safety policy:
- Zero silent defaults for material grades, steel buckling classes, exposure conditions, or aggregate densities.
- Every output returns `ValidationStatus.ENGINEER_REVIEW_REQUIRED` and `is_safety_critical=True`.
"""

from __future__ import annotations

import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.ids import new_uuid7
from app.modules.structural.is_checks import CalculationStepTrace
from app.shared.enums import DataOrigin, ModuleName, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)

METHOD_VER = "1.0.0"

_IS800_ALPHA: dict[str, float] = {"a": 0.21, "b": 0.34, "c": 0.49, "d": 0.76}
_IS10262_WATER_TABLE_4_KG_M3: dict[int, float] = {10: 208.0, 20: 186.0, 40: 165.0}


def _env(
    *,
    project_id: UUID,
    revision_id: UUID,
    method_name: str,
    standard_ref: str,
    inputs: dict[str, InputValue],
    outputs: dict[str, OutputValue],
    assumptions: list[str],
    limitations: list[str],
    warnings: list[WarningItem],
    linked_element_ids: list[UUID],
    executed_by: UUID | None,
) -> CalculationEnvelope:
    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name=method_name,
        method_version=METHOD_VER,
        standard_ref=standard_ref,
        software_engine="CivilAI-IS-BIS-Deterministic/1.0.0",
        inputs=inputs,
        outputs=outputs,
        assumptions=assumptions,
        limitations=limitations,
        warnings=warnings,
        inputs_hash=compute_inputs_hash(
            revision_id=revision_id,
            method_name=method_name,
            method_version=METHOD_VER,
            inputs=inputs,
        ),
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        linked_element_ids=linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 1. IS 800:2007 (Am. 1 & 2) / IS 800:2026 Concurrent Transition — Steel Member
# ---------------------------------------------------------------------------


class Is800SteelCheckRequest(BaseModel):
    member_label: str = Field(min_length=1, max_length=120)
    gross_area_ag_mm2: float = Field(gt=0, allow_inf_nan=False)
    net_area_anc_mm2: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    fy_mpa: float = Field(gt=0, le=700, allow_inf_nan=False)
    fu_mpa: float = Field(gt=0, le=900, allow_inf_nan=False)
    effective_length_kl_mm: float = Field(gt=0, allow_inf_nan=False)
    radius_of_gyration_r_mm: float = Field(gt=0, allow_inf_nan=False)
    buckling_class: Literal["a", "b", "c", "d"]
    plastic_modulus_zp_mm3: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    web_shear_area_av_mm2: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    demand_tension_kn: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    demand_compression_kn: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    demand_moment_knm: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    demand_shear_kn: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is800_steel_member_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is800SteelCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    gamma_m0 = 1.10
    gamma_m1 = 1.25
    e_steel = 200000.0
    fy = payload.fy_mpa
    fu = payload.fu_mpa
    ag = payload.gross_area_ag_mm2

    # Tension (Cl. 6.2 & 6.3)
    tdg_kn = (ag * fy / gamma_m0) / 1000.0
    tdn_kn = (0.9 * payload.net_area_anc_mm2 * fu / gamma_m1) / 1000.0 if payload.net_area_anc_mm2 else None
    t_cap_kn = min(tdg_kn, tdn_kn) if tdn_kn is not None else tdg_kn
    tension_ok = payload.demand_tension_kn <= t_cap_kn

    # Axial compression buckling — Perry-Robertson (Cl. 7.1.2.1)
    kl_r = payload.effective_length_kl_mm / payload.radius_of_gyration_r_mm
    fcc = (math.pi ** 2 * e_steel) / (kl_r ** 2)
    lam = math.sqrt(fy / fcc)
    alpha = _IS800_ALPHA[payload.buckling_class]
    phi = 0.5 * (1.0 + alpha * (lam - 0.2) + lam ** 2)
    fcd = min(fy / gamma_m0, (fy / gamma_m0) / (phi + math.sqrt(max(0.0, phi ** 2 - lam ** 2))))
    pd_kn = (ag * fcd) / 1000.0
    comp_ok = payload.demand_compression_kn <= pd_kn

    # Optional bending & shear (Cl. 8.2.1.2 & 8.4)
    md_knm = (payload.plastic_modulus_zp_mm3 * fy / gamma_m0) / 1e6 if payload.plastic_modulus_zp_mm3 else None
    vd_kn = (payload.web_shear_area_av_mm2 * fy / (math.sqrt(3.0) * gamma_m0)) / 1000.0 if payload.web_shear_area_av_mm2 else None
    bend_ok = True if md_knm is None else (payload.demand_moment_knm <= md_knm)
    shear_ok = True if vd_kn is None else (payload.demand_shear_kn <= vd_kn)
    all_ok = tension_ok and comp_ok and bend_ok and shear_ok

    warnings = [
        WarningItem(
            code="IS800_CONCURRENT_TRANSITION_NOTICE",
            message=(
                "IS 800:2026 (4th Rev) is in concurrent transition with IS 800:2007 (Am. 2, Feb 2024). "
                "Verify which edition governs your project contract and official BIS clauses."
            ),
        ),
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Does not evaluate lateral-torsional buckling (Cl. 8.2.2), local plate buckling classification, connections, or combined P-M interaction (Cl. 9.3).",
        ),
    ]
    if kl_r > 180.0:
        warnings.append(WarningItem(code="SLENDERNESS_EXCEEDS_180", message=f"KL/r = {kl_r:.1f} > 180 (typical max for primary compression member, Table 3)."))

    steps = [
        CalculationStepTrace(
            step=1, clause="IS 800 Cl. 6.2 / 6.3", title="Design tension capacity (T_dg, T_dn)",
            formula="T_dg = A_g*f_y/1.10 ; T_dn = 0.9*A_nc*f_u/1.25",
            substituted_values=f"T_dg={tdg_kn:.2f} kN" + (f", T_dn={tdn_kn:.2f} kN" if tdn_kn else ""),
            result=round(t_cap_kn, 2), unit="kN", permissible_limit=f"T_demand={payload.demand_tension_kn:.2f} kN",
            status="PASS" if tension_ok else "FAIL",
        ),
        CalculationStepTrace(
            step=2, clause="IS 800 Cl. 7.1.2.1 / Table 7", title="Axial compression buckling (Perry-Robertson)",
            formula="P_d = A_g * f_cd (alpha=0.21/0.34/0.49/0.76 for a/b/c/d)",
            substituted_values=f"KL/r={kl_r:.2f}, lam={lam:.3f}, alpha={alpha}, f_cd={fcd:.2f} MPa => P_d={pd_kn:.2f} kN",
            result=round(pd_kn, 2), unit="kN", permissible_limit=f"P_demand={payload.demand_compression_kn:.2f} kN",
            status="PASS" if comp_ok else "FAIL",
        ),
    ]
    if md_knm is not None:
        steps.append(
            CalculationStepTrace(
                step=3, clause="IS 800 Cl. 8.2.1.2", title="Plastic flexural capacity (low shear, laterally restrained)",
                formula="M_d = Z_p * f_y / 1.10", substituted_values=f"M_d={md_knm:.2f} kN·m",
                result=round(md_knm, 2), unit="kN·m", permissible_limit=f"M_demand={payload.demand_moment_knm:.2f} kN·m",
                status="PASS" if bend_ok else "FAIL",
            )
        )
    if vd_kn is not None:
        steps.append(
            CalculationStepTrace(
                step=4, clause="IS 800 Cl. 8.4", title="Design web shear capacity (V_d)",
                formula="V_d = A_v * f_y / (sqrt(3) * 1.10)", substituted_values=f"V_d={vd_kn:.2f} kN",
                result=round(vd_kn, 2), unit="kN", permissible_limit=f"V_demand={payload.demand_shear_kn:.2f} kN",
                status="PASS" if shear_ok else "FAIL",
            )
        )

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("gross_area_ag_mm2", ag, "mm²"),
            ("net_area_anc_mm2", payload.net_area_anc_mm2, "mm²"),
            ("fy_mpa", fy, "MPa"),
            ("fu_mpa", fu, "MPa"),
            ("effective_length_kl_mm", payload.effective_length_kl_mm, "mm"),
            ("radius_of_gyration_r_mm", payload.radius_of_gyration_r_mm, "mm"),
            ("buckling_class", payload.buckling_class, None),
            ("plastic_modulus_zp_mm3", payload.plastic_modulus_zp_mm3, "mm³"),
            ("web_shear_area_av_mm2", payload.web_shear_area_av_mm2, "mm²"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if all_ok else "FAIL"),
        "tdg_kn": OutputValue(value=round(tdg_kn, 2), unit="kN"),
        "tdn_kn": OutputValue(value=round(tdn_kn, 2) if tdn_kn is not None else None, unit="kN"),
        "kl_over_r": OutputValue(value=round(kl_r, 2)),
        "fcd_mpa": OutputValue(value=round(fcd, 2), unit="MPa"),
        "pd_kn": OutputValue(value=round(pd_kn, 2), unit="kN"),
        "md_knm": OutputValue(value=round(md_knm, 2) if md_knm is not None else None, unit="kN·m"),
        "vd_kn": OutputValue(value=round(vd_kn, 2) if vd_kn is not None else None, unit="kN"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is800_steel_member_limit_state_check",
        standard_ref="IS 800:2007 (Am. 1 & 2) / IS 800:2026 (concurrent transition) Cl. 6.2/6.3, 7.1.2.1, 8.2.1.2, 8.4",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Plastic/compact laterally restrained section with E = 200 GPa, gamma_m0 = 1.10, gamma_m1 = 1.25."],
        limitations=["Does not check lateral-torsional buckling, web buckling, bolted/welded connections, or combined P-M interaction."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 2. IS 10262:2019 — Concrete Mix Proportioning (Absolute Volume Method)
# ---------------------------------------------------------------------------


class Is10262MixDesignRequest(BaseModel):
    mix_label: str = Field(min_length=1, max_length=120)
    fck_mpa: float = Field(ge=10, le=80, allow_inf_nan=False)
    assumed_std_dev_s_mpa: float = Field(gt=0, le=12, allow_inf_nan=False)
    nominal_max_agg_mm: Literal[10, 20, 40]
    target_slump_mm: float = Field(ge=25, le=200, allow_inf_nan=False)
    admixture_water_reduction_pct: float = Field(ge=0, le=35, allow_inf_nan=False)
    wc_ratio: float = Field(gt=0.25, le=0.70, allow_inf_nan=False)
    max_wc_ratio_durability: float = Field(gt=0.25, le=0.70, allow_inf_nan=False)
    min_cement_kg_m3: float = Field(ge=200, le=500, allow_inf_nan=False)
    max_cement_kg_m3: float = Field(ge=350, le=600, allow_inf_nan=False)
    ca_volume_fraction: float = Field(gt=0.40, le=0.75, allow_inf_nan=False)
    sg_cement: float = Field(gt=2.5, le=3.5, allow_inf_nan=False)
    sg_ca: float = Field(gt=2.2, le=3.2, allow_inf_nan=False)
    sg_fa: float = Field(gt=2.2, le=3.0, allow_inf_nan=False)
    sg_water: float = Field(default=1.0, gt=0.95, le=1.05, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is10262_mix_design(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is10262MixDesignRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    fck = payload.fck_mpa
    if fck <= 15.0:
        x_val = 5.0
    elif fck <= 25.0:
        x_val = 5.5
    elif fck <= 60.0:
        x_val = 6.5
    else:
        x_val = 8.0

    f_ck_target = max(fck + 1.65 * payload.assumed_std_dev_s_mpa, fck + x_val)

    # Water content from IS 10262:2019 Table 4 (for 25-50 mm slump) + 3% per 25 mm above 50 mm
    base_water = _IS10262_WATER_TABLE_4_KG_M3[payload.nominal_max_agg_mm]
    slump_increase_pct = max(0.0, ((payload.target_slump_mm - 50.0) / 25.0) * 3.0)
    water_after_slump = base_water * (1.0 + slump_increase_pct / 100.0)
    water_kg = water_after_slump * (1.0 - payload.admixture_water_reduction_pct / 100.0)

    adopted_wc = min(payload.wc_ratio, payload.max_wc_ratio_durability)
    cement_raw = water_kg / adopted_wc
    cement_kg = max(cement_raw, payload.min_cement_kg_m3)
    cement_ok = cement_kg <= payload.max_cement_kg_m3

    # Absolute volume method per 1 m³ (excluding entrapped air per IS 10262:2019 Table 3 guidance note)
    vol_cement = cement_kg / (payload.sg_cement * 1000.0)
    vol_water = water_kg / (payload.sg_water * 1000.0)
    vol_total_agg = 1.0 - (vol_cement + vol_water)
    if vol_total_agg <= 0:
        raise ValueError("Invalid mix volumes: cement + water exceed 1.0 m³.")

    vol_ca = vol_total_agg * payload.ca_volume_fraction
    vol_fa = vol_total_agg * (1.0 - payload.ca_volume_fraction)
    ca_kg = vol_ca * payload.sg_ca * 1000.0
    fa_kg = vol_fa * payload.sg_fa * 1000.0

    warnings: list[WarningItem] = [
        WarningItem(
            code="TRIAL_MIX_TESTING_MANDATORY",
            message="IS 10262:2019 calculations produce a STARTING TRIAL MIX ONLY. Lab trial batches and 28-day cube strength tests (IS 516) are mandatory before site use.",
        )
    ]
    if not cement_ok:
        warnings.append(
            WarningItem(
                code="CEMENT_EXCEEDS_MAX_LIMIT",
                message=f"Cement content ({cement_kg:.1f} kg/m³) exceeds user-supplied max limit ({payload.max_cement_kg_m3:.1f} kg/m³).",
            )
        )

    steps = [
        CalculationStepTrace(
            step=1, clause="IS 10262:2019 Cl. 4.2 & Table 1", title="Target mean compressive strength (f'_ck)",
            formula="max(f_ck + 1.65*S, f_ck + X)",
            substituted_values=f"max({fck}+1.65*{payload.assumed_std_dev_s_mpa}, {fck}+{x_val}) = {f_ck_target:.2f} MPa",
            result=round(f_ck_target, 2), unit="MPa", status="INFO",
        ),
        CalculationStepTrace(
            step=2, clause="IS 10262:2019 Table 4 & Cl. 5.3", title="Adjusted water & cement content",
            formula="W = W_base*(1+slump_inc)*(1-red%); C = max(W/wc, C_min)",
            substituted_values=f"W_base={base_water}, W={water_kg:.1f} kg/m³, wc={adopted_wc:.3f}, C={cement_kg:.1f} kg/m³",
            result=round(cement_kg, 1), unit="kg/m³",
            permissible_limit=f"[{payload.min_cement_kg_m3:.0f}, {payload.max_cement_kg_m3:.0f}] kg/m³",
            status="PASS" if cement_ok else "FAIL",
        ),
        CalculationStepTrace(
            step=3, clause="IS 10262:2019 Cl. 5.5", title="Absolute volume aggregate quantities (SSD)",
            formula="V_agg = 1 - V_c - V_w ; CA = V_agg*f_ca*SG_ca*1000 ; FA = V_agg*(1-f_ca)*SG_fa*1000",
            substituted_values=f"V_agg={vol_total_agg:.4f} m³ => FA={fa_kg:.1f} kg/m³, CA={ca_kg:.1f} kg/m³",
            result=f"1 : {fa_kg/cement_kg:.2f} : {ca_kg/cement_kg:.2f}",
            status="INFO",
        ),
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("mix_label", payload.mix_label, None),
            ("fck_mpa", fck, "MPa"),
            ("assumed_std_dev_s_mpa", payload.assumed_std_dev_s_mpa, "MPa"),
            ("nominal_max_agg_mm", payload.nominal_max_agg_mm, "mm"),
            ("target_slump_mm", payload.target_slump_mm, "mm"),
            ("wc_ratio_adopted", adopted_wc, "ratio"),
            ("sg_cement", payload.sg_cement, None),
            ("sg_ca", payload.sg_ca, None),
            ("sg_fa", payload.sg_fa, None),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="TRIAL_MIX_READY_LAB_TEST_REQUIRED" if cement_ok else "FAIL"),
        "target_mean_strength_mpa": OutputValue(value=round(f_ck_target, 2), unit="MPa"),
        "water_kg_m3": OutputValue(value=round(water_kg, 1), unit="kg/m³"),
        "cement_kg_m3": OutputValue(value=round(cement_kg, 1), unit="kg/m³"),
        "fine_aggregate_kg_m3": OutputValue(value=round(fa_kg, 1), unit="kg/m³"),
        "coarse_aggregate_kg_m3": OutputValue(value=round(ca_kg, 1), unit="kg/m³"),
        "mix_ratio_by_mass": OutputValue(value=f"1 : {fa_kg/cement_kg:.2f} : {ca_kg/cement_kg:.2f}"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is10262_2019_concrete_mix_proportioning",
        standard_ref="IS 10262:2019 Cl. 4.2 (Table 1), Cl. 5.3 (Table 4), Cl. 5.5",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Aggregates in Saturated Surface Dry (SSD) condition; entrapped air & admixture volume omitted in preliminary batching."],
        limitations=["Does not substitute laboratory trial batches, moisture corrections, or IS 516 28-day strength testing."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 3. IS 875 (Part 3):2015 Cl. 10 — Dynamic Gust Factor Screening & Formula
# ---------------------------------------------------------------------------


class Is875GustCheckRequest(BaseModel):
    structure_label: str = Field(min_length=1, max_length=120)
    height_h_m: float = Field(gt=0, allow_inf_nan=False)
    least_lateral_dim_d_m: float = Field(gt=0, allow_inf_nan=False)
    fundamental_freq_hz: float = Field(gt=0, allow_inf_nan=False)
    roughness_factor_r: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    peak_factor_gv: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    peak_factor_gr: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    background_factor_bs: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    size_reduction_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    gust_energy_e: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    damping_beta: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    phi_factor: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is875_gust_factor(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is875GustCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    aspect = payload.height_h_m / payload.least_lateral_dim_d_m
    dynamic_required = (aspect > 5.0) or (payload.fundamental_freq_hz < 1.0)
    all_params = [
        payload.roughness_factor_r, payload.peak_factor_gv, payload.peak_factor_gr,
        payload.background_factor_bs, payload.size_reduction_s, payload.gust_energy_e,
        payload.damping_beta, payload.phi_factor,
    ]
    g_val: float | None = None
    if all(p is not None for p in all_params):
        r = float(payload.roughness_factor_r)
        gv = float(payload.peak_factor_gv)
        gr = float(payload.peak_factor_gr)
        bs = float(payload.background_factor_bs)
        s_fac = float(payload.size_reduction_s)
        e_fac = float(payload.gust_energy_e)
        beta = float(payload.damping_beta)
        phi = float(payload.phi_factor)
        g_val = 1.0 + r * math.sqrt((gv ** 2) * bs * ((1.0 + phi) ** 2) + (gr ** 2) * s_fac * e_fac / beta)

    warnings = [
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Verify spectral parameters (r, B_s, S, E, g_v, g_R, beta) directly against official IS 875 (Part 3):2015 Cl. 10.2.1.",
        )
    ]
    if dynamic_required:
        warnings.append(WarningItem(code="DYNAMIC_GUST_ANALYSIS_REQUIRED", message=f"h/d={aspect:.2f} (>5) or f={payload.fundamental_freq_hz:.2f} Hz (<1.0 Hz): dynamic gust analysis is required."))

    inputs = {
        "structure_label": InputValue(value=payload.structure_label, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "height_h_m": InputValue(value=payload.height_h_m, unit="m", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "least_lateral_dim_d_m": InputValue(value=payload.least_lateral_dim_d_m, unit="m", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "fundamental_freq_hz": InputValue(value=payload.fundamental_freq_hz, unit="Hz", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
    }
    outputs = {
        "overall_check_status": OutputValue(value="DYNAMIC_ANALYSIS_REQUIRED_REVIEW" if dynamic_required else "STATIC_CHECK_MAY_SUFFICE_REVIEW"),
        "aspect_ratio_h_over_d": OutputValue(value=round(aspect, 2)),
        "dynamic_analysis_required": OutputValue(value=dynamic_required),
        "gust_factor_g": OutputValue(value=round(g_val, 3) if g_val is not None else None),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is875_part3_2015_gust_factor_check",
        standard_ref="IS 875 (Part 3):2015 Cl. 10.1 & Cl. 10.2.1",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Along-wind gust factor evaluated strictly from user-supplied spectral coefficients."],
        limitations=["Across-wind vortex shedding and aeroelastic instability are not evaluated."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )
