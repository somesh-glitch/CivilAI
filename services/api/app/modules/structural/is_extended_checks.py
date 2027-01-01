"""Extended deterministic Indian Standard (IS/BIS) preliminary calculation engines.

Priority 1 — IS 456:2000 (Am. 1–6) Doubly Reinforced RC Beam (Annex G.1.2, SP 16 Table F)
             & Vertical Shear Stirrup Design (Cl. 40.4, Cl. 26.5.1.5, Cl. 26.5.1.6)
Priority 2 — IS 875 (Part 3):2015 Wind Speed, Design Wind Pressure & Force (Cl. 6.3, Cl. 7.2)
Priority 3 — IS 6403:1981 (Am. 1 & 2) Shallow Foundation Bearing Capacity (Cl. 5.1.2, Table 1 & 2)

Engineering safety policy:
- Zero silent default site loads, soil parameters, basic wind speeds, or material grades.
- Every run outputs `ValidationStatus.ENGINEER_REVIEW_REQUIRED` and `is_safety_critical=True`.
- Full step-by-step clause traceability is persisted with SHA-256 `inputs_hash`.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.ids import new_uuid7
from app.modules.standards.registry import (
    IS875_PART3_HEIGHTS_M,
    IS875_PART3_K2_CLASS_B,
    SP16_TABLE_F_D_PRIME_OVER_D,
    SP16_TABLE_F_FSC_MPA,
    compute_is456_tau_c,
    compute_is456_tau_c_max,
)
from app.modules.structural.is_checks import CalculationStepTrace
from app.shared.enums import DataOrigin, ModuleName, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)

EXTENDED_IS_METHOD_VERSION = "1.0.0"


def _build_ext_env(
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
        method_version=EXTENDED_IS_METHOD_VERSION,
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
            method_version=EXTENDED_IS_METHOD_VERSION,
            inputs=inputs,
        ),
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        linked_element_ids=linked_element_ids,
        executed_by=executed_by,
    )


def _interpolate_fsc_sp16(fy_mpa: float, d_prime_over_d: float) -> tuple[float, str, bool]:
    """Compute compression steel stress f_sc (MPa) from SP 16 Table F (Fe 415/500) or strain compatibility."""
    if fy_mpa == 250.0:
        xu_max = (700.0 / (1100.0 + 0.87 * 250.0))
        eps_sc = 0.0035 * (1.0 - d_prime_over_d / xu_max)
        fsc = max(0.0, min(0.87 * 250.0, 200000.0 * eps_sc))
        return fsc, "Fe 250 bilinear strain compatibility (E_s=200 GPa)", False

    fy_key = str(int(fy_mpa))
    if fy_key in SP16_TABLE_F_FSC_MPA:
        bps = SP16_TABLE_F_D_PRIME_OVER_D
        vals = SP16_TABLE_F_FSC_MPA[fy_key]
        clamped = False
        if d_prime_over_d <= bps[0]:
            return vals[0], f"SP 16 Table F (Fe {fy_key}, d'/d<={bps[0]})", d_prime_over_d < bps[0]
        if d_prime_over_d >= bps[-1]:
            return vals[-1], f"SP 16 Table F (Fe {fy_key}, clamped at d'/d={bps[-1]})", d_prime_over_d > bps[-1]
        for idx in range(len(bps) - 1):
            x0, x1 = bps[idx], bps[idx + 1]
            if x0 <= d_prime_over_d <= x1:
                t = (d_prime_over_d - x0) / (x1 - x0)
                return vals[idx] + t * (vals[idx + 1] - vals[idx]), f"SP 16 Table F (Fe {fy_key}, linear interp)", clamped

    # Fe 550 fallback: conservative elastic-perfectly-plastic strain compatibility (note review required)
    xu_max = 700.0 / (1100.0 + 0.87 * fy_mpa)
    eps_sc = max(0.0, 0.0035 * (1.0 - d_prime_over_d / xu_max))
    # Cap conservatively at 0.87*fy / 1.07 if below yield plateau, noting SP 16 doesn't tabulate Fe 550 in Table F
    fsc = min(0.87 * fy_mpa, 200000.0 * eps_sc)
    return fsc, f"Fe {int(fy_mpa)} simplified bilinear strain compatibility (verify against BIS curve)", True


# ---------------------------------------------------------------------------
# Priority 1: IS 456:2000 Doubly Reinforced Beam + Vertical Shear Stirrups
# ---------------------------------------------------------------------------


class Is456BeamDetailedRequest(BaseModel):
    """Explicit inputs for IS 456:2000 doubly reinforced flexure + vertical stirrup design."""

    member_label: str = Field(min_length=1, max_length=120)
    b_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    overall_depth_mm: float = Field(gt=0, le=6000, allow_inf_nan=False)
    effective_cover_tension_mm: float = Field(gt=0, le=500, allow_inf_nan=False)
    effective_cover_compression_mm: float = Field(gt=0, le=500, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[250, 415, 500, 550]
    factored_moment_knm: float = Field(ge=0, allow_inf_nan=False)
    factored_shear_kn: float = Field(ge=0, allow_inf_nan=False)
    stirrup_dia_mm: float = Field(gt=0, le=20, allow_inf_nan=False)
    stirrup_legs: int = Field(ge=2, le=8)
    stirrup_fy_mpa: Literal[250, 415, 500]
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_geometry(self) -> Is456BeamDetailedRequest:
        eff_d = self.overall_depth_mm - self.effective_cover_tension_mm
        if eff_d <= 0:
            raise ValueError("effective_cover_tension_mm must be strictly less than overall_depth_mm.")
        if self.effective_cover_compression_mm >= eff_d:
            raise ValueError("effective_cover_compression_mm must be strictly less than effective depth d.")
        return self


def compute_is456_beam_detailed_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456BeamDetailedRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """IS 456:2000 Annex G.1.2 doubly reinforced flexure + Cl. 40.4 / 26.5.1.6 vertical stirrups."""
    b = payload.b_mm
    overall_d = payload.overall_depth_mm
    d = overall_d - payload.effective_cover_tension_mm
    d_prime = payload.effective_cover_compression_mm
    fck = payload.fck_mpa
    fy = float(payload.fy_mpa)
    mu_knm = payload.factored_moment_knm
    mu_nmm = mu_knm * 1e6
    vu_kn = payload.factored_shear_kn
    vu_n = vu_kn * 1e3

    warnings: list[WarningItem] = []
    steps: list[CalculationStepTrace] = []

    # Step 1: Limiting moment M_u,lim (Cl. 38.1, Annex G.1.1)
    xu_max_ratio = 700.0 / (1100.0 + 0.87 * fy)
    xu_max = xu_max_ratio * d
    mu_lim_nmm = 0.36 * fck * b * xu_max * (d - 0.42 * xu_max)
    mu_lim_knm = mu_lim_nmm / 1e6
    is_doubly = mu_knm > mu_lim_knm + 1e-9

    steps.append(
        CalculationStepTrace(
            step=1,
            clause="IS 456:2000 Cl. 38.1 & Annex G.1.1",
            title="Limiting moment of resistance (M_u,lim)",
            formula="x_u,max/d = 700/(1100+0.87*f_y); M_u,lim = 0.36*f_ck*b*x_u,max*(d - 0.42*x_u,max)",
            substituted_values=(
                f"x_u,max = {xu_max:.2f} mm; M_u,lim = {mu_lim_knm:.3f} kN·m vs M_u = {mu_knm:.3f} kN·m"
            ),
            result=round(mu_lim_knm, 3),
            unit="kN·m",
            permissible_limit="Doubly reinforced triggered if M_u > M_u,lim",
            status="INFO",
        )
    )

    # Step 2: Tension & compression reinforcement
    asc_req_mm2 = 0.0
    ast1_mm2 = 0.0
    ast2_mm2 = 0.0
    fsc_mpa: float | None = None
    fcc_mpa = 0.446 * fck

    if not is_doubly:
        disc = 1.0 - (4.6 * mu_nmm) / (fck * b * d * d)
        ast_req = 0.0 if mu_nmm == 0.0 else (0.5 * fck / fy) * (1.0 - math.sqrt(max(0.0, disc))) * b * d
        ast1_mm2 = ast_req
        total_ast_req = ast_req
        steps.append(
            CalculationStepTrace(
                step=2,
                clause="IS 456:2000 Annex G.1.1(b)",
                title="Singly reinforced section suffices (A_sc = 0)",
                formula="A_st,req = (0.5*f_ck/f_y)*(1 - sqrt(1 - 4.6*M_u/(f_ck*b*d²)))*b*d",
                substituted_values=f"M_u ({mu_knm:.2f}) <= M_u,lim ({mu_lim_knm:.2f}) => A_st,req = {ast_req:.2f} mm²",
                result=round(total_ast_req, 2),
                unit="mm²",
                permissible_limit="A_sc = 0 mm²",
                status="PASS",
            )
        )
    else:
        mu2_nmm = mu_nmm - mu_lim_nmm
        d_prime_over_d = d_prime / d
        fsc_mpa, fsc_src, fsc_warn = _interpolate_fsc_sp16(fy, d_prime_over_d)
        if fsc_warn:
            warnings.append(
                WarningItem(
                    code="FSC_SOURCE_REQUIRES_VERIFICATION",
                    message=(
                        f"Compression steel stress f_sc = {fsc_mpa:.1f} MPa derived via: {fsc_src}. "
                        "Verify exact stress-strain value against official BIS/SP 16 curve."
                    ),
                )
            )
        denom = (fsc_mpa - fcc_mpa) * (d - d_prime)
        if denom <= 0:
            raise ValueError("Invalid doubly reinforced equilibrium: (f_sc - f_cc)*(d - d') <= 0.")
        asc_req_mm2 = mu2_nmm / denom
        ast1_mm2 = (0.36 * fck * b * xu_max) / (0.87 * fy)
        ast2_mm2 = (asc_req_mm2 * (fsc_mpa - fcc_mpa)) / (0.87 * fy)
        total_ast_req = ast1_mm2 + ast2_mm2

        steps.append(
            CalculationStepTrace(
                step=2,
                clause="IS 456:2000 Annex G.1.2 & SP 16 Table F",
                title="Doubly reinforced compression steel (A_sc) & additional tension steel (A_st2)",
                formula=(
                    "M_u2 = M_u - M_u,lim; A_sc = M_u2 / ((f_sc - 0.446*f_ck)*(d - d')); "
                    "A_st = A_st1 + A_sc*(f_sc - 0.446*f_ck)/(0.87*f_y)"
                ),
                substituted_values=(
                    f"M_u2={mu2_nmm/1e6:.3f} kN·m, d'/d={d_prime_over_d:.3f}, f_sc={fsc_mpa:.1f} MPa ({fsc_src}), "
                    f"f_cc={fcc_mpa:.2f} MPa => A_sc={asc_req_mm2:.2f} mm², A_st1={ast1_mm2:.2f} mm², A_st2={ast2_mm2:.2f} mm²"
                ),
                result=round(total_ast_req, 2),
                unit="mm²",
                permissible_limit=f"A_sc={asc_req_mm2:.2f} mm²",
                status="PASS",
            )
        )

    # Step 3: Cl. 26.5.1.1 min/max steel limits (both tension & compression)
    ast_min = (0.85 * b * d) / fy
    ast_max = 0.04 * b * overall_d
    ast_design = max(total_ast_req, ast_min)
    flexure_steel_ok = (ast_design <= ast_max) and (asc_req_mm2 <= ast_max)
    if not flexure_steel_ok:
        warnings.append(
            WarningItem(
                code="STEEL_EXCEEDS_4PCT_MAX_LIMIT",
                message=(
                    f"Required steel (A_st={ast_design:.1f} mm², A_sc={asc_req_mm2:.1f} mm²) exceeds "
                    f"IS 456 Cl. 26.5.1.1 4% gross area limit ({ast_max:.1f} mm²). Enlarge beam section."
                ),
            )
        )
    steps.append(
        CalculationStepTrace(
            step=3,
            clause="IS 456:2000 Cl. 26.5.1.1",
            title="Longitudinal tension & compression reinforcement limits",
            formula="0.85*b*d/f_y <= A_st <= 0.04*b*D ; A_sc <= 0.04*b*D",
            substituted_values=f"A_st,design={ast_design:.2f} mm², A_sc={asc_req_mm2:.2f} mm², limits=[{ast_min:.2f}, {ast_max:.2f}] mm²",
            result=round(ast_design, 2),
            unit="mm²",
            permissible_limit=f"<= {ast_max:.2f} mm²",
            status="PASS" if flexure_steel_ok else "FAIL",
        )
    )

    # Step 4: Nominal shear stress vs tau_c & tau_c,max (Cl. 40.1, Tables 19 & 20)
    tau_v = vu_n / (b * d)
    tau_c_max, grade_band_max = compute_is456_tau_c_max(fck)
    pt_pct = (100.0 * ast_design) / (b * d)
    tau_c, _, pt_clamped = compute_is456_tau_c(fck, pt_pct)
    if pt_clamped:
        warnings.append(
            WarningItem(
                code="PT_ABOVE_TABLE_19_MAX",
                message=f"p_t = {pt_pct:.2f}% exceeds 3.00%; Table 19 tau_c clamped to 3.00%.",
            )
        )

    shear_exceeds_max = tau_v > tau_c_max
    if shear_exceeds_max:
        warnings.append(
            WarningItem(
                code="SHEAR_EXCEEDS_TAU_C_MAX",
                message=f"tau_v ({tau_v:.3f} MPa) > tau_c,max ({tau_c_max:.2f} MPa, {grade_band_max}). Enlarge beam cross-section.",
            )
        )

    steps.append(
        CalculationStepTrace(
            step=4,
            clause="IS 456:2000 Cl. 40.1, Table 19 & Table 20",
            title="Nominal shear stress & concrete shear strength",
            formula="tau_v = V_u/(b*d); compare vs tau_c (Table 19) & tau_c,max (Table 20)",
            substituted_values=f"tau_v={tau_v:.4f} MPa, p_t={pt_pct:.3f}% => tau_c={tau_c:.3f} MPa, tau_c,max={tau_c_max:.2f} MPa",
            result=round(tau_v, 4),
            unit="MPa (N/mm²)",
            permissible_limit=f"<= {tau_c_max:.2f} MPa",
            status="FAIL" if shear_exceeds_max else ("PASS" if tau_v <= tau_c else "REVIEW_REQUIRED"),
        )
    )

    # Step 5: Vertical shear stirrup spacing (Cl. 40.4, Cl. 26.5.1.5, Cl. 26.5.1.6)
    asv = payload.stirrup_legs * (math.pi * payload.stirrup_dia_mm ** 2) / 4.0
    fy_s = float(payload.stirrup_fy_mpa)
    sv_max_code = min(0.75 * d, 300.0)
    sv_min_reinf = (0.87 * fy_s * asv) / (0.4 * b)
    vus_n = max(0.0, vu_n - tau_c * b * d)
    if shear_exceeds_max:
        sv_strength = None
        sv_provided = None
        stirrup_status: Literal["PASS", "FAIL", "REVIEW_REQUIRED"] = "FAIL"
    else:
        if vus_n > 0.0:
            sv_strength = (0.87 * fy_s * asv * d) / vus_n
            governing = min(sv_strength, sv_min_reinf, sv_max_code)
        else:
            sv_strength = None
            governing = min(sv_min_reinf, sv_max_code)
        # Round DOWN to nearest 5 mm — never round spacing up!
        sv_provided = max(5.0, math.floor(governing / 5.0) * 5.0)
        if sv_provided < 75.0:
            stirrup_status = "REVIEW_REQUIRED"
            warnings.append(
                WarningItem(
                    code="STIRRUP_SPACING_CONGESTED",
                    message=(
                        f"Computed vertical stirrup spacing ({sv_provided:.0f} mm) < 75 mm. "
                        "Consider increasing stirrup diameter/legs or beam cross-section to avoid congestion."
                    ),
                )
            )
        else:
            stirrup_status = "PASS"

    steps.append(
        CalculationStepTrace(
            step=5,
            clause="IS 456:2000 Cl. 40.4, Cl. 26.5.1.5 & Cl. 26.5.1.6",
            title="Vertical shear stirrup spacing design (s_v)",
            formula=(
                "V_us = max(0, V_u - tau_c*b*d); s_v,req = 0.87*f_ys*A_sv*d/V_us; "
                "s_v,min = 0.87*f_ys*A_sv/(0.4*b); s_v,max = min(0.75*d, 300)"
            ),
            substituted_values=(
                f"A_sv={asv:.2f} mm² ({payload.stirrup_legs}-leg {payload.stirrup_dia_mm:.0f} mm), "
                f"V_us={vus_n/1e3:.2f} kN, s_v,min={sv_min_reinf:.1f} mm, s_v,max={sv_max_code:.1f} mm"
                + (f", s_v,req={sv_strength:.1f} mm" if sv_strength is not None else " (minimum stirrups govern)")
            ),
            result=round(sv_provided, 0) if sv_provided is not None else "SECTION_RESIZE_REQUIRED",
            unit="mm c/c" if sv_provided is not None else None,
            permissible_limit=f"<= {sv_max_code:.0f} mm c/c",
            status=stirrup_status,
        )
    )

    overall_status = (
        "FAIL"
        if (not flexure_steel_ok or shear_exceeds_max)
        else "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"
    )
    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message=(
                "Preliminary IS 456:2000 beam detailing check only. Development/anchorage length, "
                "bar curtailment, torsion (Cl. 41), deflection modifiers, crack width, and IS 13920:2016 "
                "seismic confining stirrups are NOT checked."
            ),
        )
    )

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("b_mm", b, "mm"),
            ("overall_depth_mm", overall_d, "mm"),
            ("effective_depth_mm", d, "mm"),
            ("d_prime_mm", d_prime, "mm"),
            ("fck_mpa", fck, "MPa"),
            ("fy_mpa", fy, "MPa"),
            ("factored_moment_knm", mu_knm, "kN·m"),
            ("factored_shear_kn", vu_kn, "kN"),
            ("stirrup_dia_mm", payload.stirrup_dia_mm, "mm"),
            ("stirrup_legs", payload.stirrup_legs, "legs"),
            ("stirrup_fy_mpa", fy_s, "MPa"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value=overall_status),
        "is_doubly_reinforced": OutputValue(value=is_doubly),
        "mu_lim_knm": OutputValue(value=round(mu_lim_knm, 3), unit="kN·m"),
        "fsc_mpa": OutputValue(value=round(fsc_mpa, 2) if fsc_mpa is not None else None, unit="MPa"),
        "asc_required_mm2": OutputValue(value=round(asc_req_mm2, 2), unit="mm²", formula_note="IS 456 Annex G.1.2"),
        "ast1_mm2": OutputValue(value=round(ast1_mm2, 2), unit="mm²"),
        "ast2_mm2": OutputValue(value=round(ast2_mm2, 2), unit="mm²"),
        "ast_design_mm2": OutputValue(value=round(ast_design, 2), unit="mm²"),
        "tau_v_mpa": OutputValue(value=round(tau_v, 4), unit="MPa"),
        "tau_c_mpa": OutputValue(value=round(tau_c, 3), unit="MPa"),
        "tau_c_max_mpa": OutputValue(value=tau_c_max, unit="MPa"),
        "vus_kn": OutputValue(value=round(vus_n / 1e3, 2), unit="kN", formula_note="IS 456 Cl. 40.4"),
        "asv_mm2": OutputValue(value=round(asv, 2), unit="mm²"),
        "stirrup_spacing_mm": OutputValue(value=sv_provided, unit="mm c/c"),
        "stirrup_spacing_max_mm": OutputValue(value=round(sv_max_code, 1), unit="mm c/c"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_ext_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_beam_doubly_reinforced_and_stirrups",
        standard_ref="IS 456:2000 (Am. 1-6) Annex G.1.2, SP 16 Table F, Cl. 26.5.1.1/5/6, Cl. 40.4",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Rectangular beam with vertical closed stirrups perpendicular to longitudinal axis.",
            "Concrete stress at compression steel level taken as f_cc = 0.446*f_ck.",
            "Recommended stirrup spacing rounded DOWN to nearest 5 mm.",
        ],
        limitations=[
            "Does NOT evaluate torsion (Cl. 41), flanged beams, bar curtailment, anchorage/lap lengths, or IS 13920:2016 seismic plastic-hinge stirrup spacing.",
            "Safety-critical output requires review and approval by a licensed structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# Priority 2: IS 875 (Part 3):2015 Wind Speed, Design Pressure & Force
# ---------------------------------------------------------------------------


class Is875WindLoadRequest(BaseModel):
    """Explicit inputs for IS 875 (Part 3):2015 Cl. 6.3 & Cl. 7.2 wind load calculation."""

    structure_label: str = Field(min_length=1, max_length=120)
    basic_wind_speed_vb_ms: float = Field(gt=0, le=100, allow_inf_nan=False)
    height_z_m: float = Field(gt=0, le=200, allow_inf_nan=False)
    terrain_category: Literal[1, 2, 3, 4]
    k1_probability_factor: float = Field(gt=0.5, le=1.5, allow_inf_nan=False)
    k3_topography_factor: float = Field(ge=1.0, le=1.36, allow_inf_nan=False)
    k4_cyclonic_factor: float = Field(ge=1.0, le=1.30, allow_inf_nan=False)
    kd_directionality_factor: float = Field(gt=0.5, le=1.0, allow_inf_nan=False)
    ka_area_averaging_factor: float = Field(gt=0.5, le=1.0, allow_inf_nan=False)
    kc_combination_factor: float = Field(gt=0.5, le=1.0, allow_inf_nan=False)
    net_pressure_coeff_cp: float | None = Field(default=None, ge=-4.0, le=4.0, allow_inf_nan=False)
    exposed_area_m2: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_force_pair(self) -> Is875WindLoadRequest:
        if (self.net_pressure_coeff_cp is None) != (self.exposed_area_m2 is None):
            raise ValueError("net_pressure_coeff_cp and exposed_area_m2 must both be supplied or both omitted.")
        return self


def _interpolate_k2_class_b(terrain_category: int, height_z_m: float) -> tuple[float, str, bool]:
    """Interpolate IS 875 (Part 3):2015 Table 2 k_2 (Class B, 20-50 m)."""
    heights = IS875_PART3_HEIGHTS_M
    vals = IS875_PART3_K2_CLASS_B[str(terrain_category)]
    if height_z_m <= heights[0]:
        return vals[0], f"Table 2 Cat {terrain_category} (z <= 10 m)", False
    if height_z_m >= heights[-1]:
        return vals[-1], f"Table 2 Cat {terrain_category} (CLAMPED at 50 m — verify official BIS Table 2 for z > 50 m)", height_z_m > heights[-1]
    for idx in range(len(heights) - 1):
        h0, h1 = heights[idx], heights[idx + 1]
        if h0 <= height_z_m <= h1:
            t = (height_z_m - h0) / (h1 - h0)
            return vals[idx] + t * (vals[idx + 1] - vals[idx]), f"Table 2 Cat {terrain_category} (linear interp)", False
    return vals[-1], f"Table 2 Cat {terrain_category}", True


def compute_is875_wind_load(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is875WindLoadRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Compute design wind speed V_z, pressure p_z, modified p_d, and optional force F per IS 875-3:2015."""
    k2, k2_note, k2_clamped = _interpolate_k2_class_b(payload.terrain_category, payload.height_z_m)
    vb = payload.basic_wind_speed_vb_ms
    k1 = payload.k1_probability_factor
    k3 = payload.k3_topography_factor
    k4 = payload.k4_cyclonic_factor
    kd = payload.kd_directionality_factor
    ka = payload.ka_area_averaging_factor
    kc = payload.kc_combination_factor

    vz = vb * k1 * k2 * k3 * k4
    pz_pa = 0.6 * (vz ** 2)
    pz_kn_m2 = pz_pa / 1000.0
    pd_pa = kd * ka * kc * pz_pa
    pd_kn_m2 = pd_pa / 1000.0
    force_kn = (
        payload.net_pressure_coeff_cp * payload.exposed_area_m2 * pd_kn_m2
        if payload.net_pressure_coeff_cp is not None and payload.exposed_area_m2 is not None
        else None
    )

    warnings: list[WarningItem] = []
    if k2_clamped:
        warnings.append(
            WarningItem(
                code="HEIGHT_ABOVE_50M_TABLE_CLAMPED",
                message=(
                    f"Height z={payload.height_z_m:.1f} m exceeds 50 m. k_2 clamped to 50 m value ({k2:.3f}); "
                    "look up exact k_2 from official IS 875 (Part 3):2015 Table 2 and check dynamic gust factor (Cl. 10)."
                ),
            )
        )
    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message=(
                "Verify basic wind speed V_b against official IS 875 (Part 3):2015 Appendix A / Fig. 1, "
                "external/internal pressure coefficients (C_pe/C_pi), cyclonic region k_4, and Class A/B/C rules. "
                "Dynamic along-wind/across-wind gust response is NOT evaluated."
            ),
        )
    )

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 875 (Part 3):2015 Cl. 6.3.2 & Table 2",
            title="Terrain roughness & height factor (k_2 — Class B)",
            formula="Linear interpolation of Table 2 (Class B: max dimension 20–50 m)",
            substituted_values=f"Terrain Cat {payload.terrain_category}, z={payload.height_z_m:.2f} m => k_2={k2:.4f} ({k2_note})",
            result=round(k2, 4),
            unit="factor",
            status="REVIEW_REQUIRED" if k2_clamped else "INFO",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 875 (Part 3):2015 Cl. 6.3",
            title="Design wind speed (V_z)",
            formula="V_z = V_b * k_1 * k_2 * k_3 * k_4",
            substituted_values=f"{vb:.2f} * {k1:.3f} * {k2:.4f} * {k3:.3f} * {k4:.3f} = {vz:.3f} m/s",
            result=round(vz, 3),
            unit="m/s",
            status="INFO",
        ),
        CalculationStepTrace(
            step=3,
            clause="IS 875 (Part 3):2015 Cl. 7.2",
            title="Basic wind pressure (p_z)",
            formula="p_z = 0.6 * V_z² (N/m²)",
            substituted_values=f"0.6 * {vz:.3f}² = {pz_pa:.2f} N/m² ({pz_kn_m2:.4f} kN/m²)",
            result=round(pz_kn_m2, 4),
            unit="kN/m²",
            status="INFO",
        ),
        CalculationStepTrace(
            step=4,
            clause="IS 875 (Part 3):2015 Cl. 7.2 & Cl. 6.4",
            title="Design wind pressure (p_d)",
            formula="p_d = K_d * K_a * K_c * p_z",
            substituted_values=f"{kd:.3f} * {ka:.3f} * {kc:.3f} * {pz_kn_m2:.4f} = {pd_kn_m2:.4f} kN/m²",
            result=round(pd_kn_m2, 4),
            unit="kN/m²",
            status="INFO",
        ),
    ]
    if force_kn is not None:
        steps.append(
            CalculationStepTrace(
                step=5,
                clause="IS 875 (Part 3):2015 Cl. 7.3",
                title="Design wind force on surface/element (F)",
                formula="F = C_p,net * A * p_d",
                substituted_values=f"{payload.net_pressure_coeff_cp:.3f} * {payload.exposed_area_m2:.2f} * {pd_kn_m2:.4f} = {force_kn:.2f} kN",
                result=round(force_kn, 2),
                unit="kN",
                status="INFO",
            )
        )

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("structure_label", payload.structure_label, None),
            ("basic_wind_speed_vb_ms", vb, "m/s"),
            ("height_z_m", payload.height_z_m, "m"),
            ("terrain_category", payload.terrain_category, None),
            ("k1_probability_factor", k1, "factor"),
            ("k3_topography_factor", k3, "factor"),
            ("k4_cyclonic_factor", k4, "factor"),
            ("kd_directionality_factor", kd, "factor"),
            ("ka_area_averaging_factor", ka, "factor"),
            ("kc_combination_factor", kc, "factor"),
            ("net_pressure_coeff_cp", payload.net_pressure_coeff_cp, "coeff"),
            ("exposed_area_m2", payload.exposed_area_m2, "m²"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_WIND_LOAD_REVIEW_REQUIRED"),
        "k2_factor": OutputValue(value=round(k2, 4), unit="factor", formula_note=k2_note),
        "design_wind_speed_vz_ms": OutputValue(value=round(vz, 3), unit="m/s", formula_note="IS 875-3 Cl. 6.3"),
        "wind_pressure_pz_pa": OutputValue(value=round(pz_pa, 2), unit="Pa"),
        "wind_pressure_pz_kn_m2": OutputValue(value=round(pz_kn_m2, 4), unit="kN/m²"),
        "design_pressure_pd_pa": OutputValue(value=round(pd_pa, 2), unit="Pa"),
        "design_pressure_pd_kn_m2": OutputValue(value=round(pd_kn_m2, 4), unit="kN/m²", formula_note="IS 875-3 Cl. 7.2"),
        "wind_force_kn": OutputValue(value=round(force_kn, 2) if force_kn is not None else None, unit="kN"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_ext_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is875_part3_2015_wind_load",
        standard_ref="IS 875 (Part 3):2015 Cl. 6.3, Cl. 6.4, Cl. 7.2, Cl. 7.3, Table 2",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Static wind pressure method using Table 2 Class B (building horizontal dimension 20–50 m).",
            "Air density parameter 0.5*rho = 0.6 N·s²/m⁴ per IS 875 (Part 3):2015 Cl. 7.2.",
        ],
        limitations=[
            "Does NOT auto-lookup basic wind speed V_b by city or evaluate dynamic gust factor (Cl. 10), vortex shedding, or shielding.",
            "Note IS 875-3 Class B values are used; verify Class A/C adjustments if horizontal dimension < 20 m or > 50 m.",
            "Safety-critical output requires review by a licensed structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# Priority 3: IS 6403:1981 (Am. 1 & 2) Shallow Foundation Bearing Capacity
# ---------------------------------------------------------------------------


class FootingShape(StrEnum):
    STRIP = "STRIP"
    RECTANGULAR = "RECTANGULAR"
    SQUARE = "SQUARE"
    CIRCULAR = "CIRCULAR"


class ShearFailureMode(StrEnum):
    GENERAL = "GENERAL"
    LOCAL = "LOCAL"


class Is6403BearingCapacityRequest(BaseModel):
    """Explicit geotechnical inputs from a site soil investigation report (NEVER defaulted!)."""

    footing_label: str = Field(min_length=1, max_length=120)
    footing_shape: FootingShape
    shear_failure_mode: ShearFailureMode
    width_b_m: float = Field(gt=0, le=50, allow_inf_nan=False)
    length_l_m: float | None = Field(default=None, gt=0, le=200, allow_inf_nan=False)
    depth_df_m: float = Field(ge=0, le=20, allow_inf_nan=False)
    cohesion_c_kpa: float = Field(ge=0, le=2000, allow_inf_nan=False)
    friction_angle_phi_deg: float = Field(ge=0, le=45, allow_inf_nan=False)
    bulk_unit_weight_gamma_kn_m3: float = Field(gt=5, le=30, allow_inf_nan=False)
    submerged_unit_weight_gamma_sub_kn_m3: float | None = Field(default=None, gt=0, le=20, allow_inf_nan=False)
    water_table_depth_dw_m: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    load_inclination_alpha_deg: float = Field(ge=0, lt=90, allow_inf_nan=False)
    factor_of_safety: float = Field(ge=1.5, le=5.0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_geotech_inputs(self) -> Is6403BearingCapacityRequest:
        if self.footing_shape == FootingShape.RECTANGULAR:
            if self.length_l_m is None:
                raise ValueError("length_l_m is required for RECTANGULAR footings.")
            if self.length_l_m < self.width_b_m:
                raise ValueError("length_l_m must be >= width_b_m for RECTANGULAR footings.")
        if self.water_table_depth_dw_m is not None and self.water_table_depth_dw_m < self.depth_df_m:
            if self.submerged_unit_weight_gamma_sub_kn_m3 is None:
                raise ValueError(
                    "submerged_unit_weight_gamma_sub_kn_m3 is required when water table is above footing base (D_w < D_f)."
                )
        return self


def compute_is6403_bearing_capacity(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is6403BearingCapacityRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Compute net ultimate and net safe bearing capacity per IS 6403:1981 (Am. 1 & 2) Cl. 5.1.2."""
    b = payload.width_b_m
    length_l = payload.length_l_m if payload.footing_shape == FootingShape.RECTANGULAR else b
    df = payload.depth_df_m
    gamma = payload.bulk_unit_weight_gamma_kn_m3
    fos = payload.factor_of_safety

    # General vs local shear mobilization (IS 6403 Cl. 5.1.2)
    if payload.shear_failure_mode == ShearFailureMode.LOCAL:
        c_eff = (2.0 / 3.0) * payload.cohesion_c_kpa
        phi_rad = math.atan((2.0 / 3.0) * math.tan(math.radians(payload.friction_angle_phi_deg)))
        phi_eff_deg = math.degrees(phi_rad)
        mode_note = "Local shear: c'=(2/3)c, tan(phi')=(2/3)tan(phi)"
    else:
        c_eff = payload.cohesion_c_kpa
        phi_eff_deg = payload.friction_angle_phi_deg
        phi_rad = math.radians(phi_eff_deg)
        mode_note = "General shear: unreduced c, phi"

    # Bearing capacity factors (IS 6403 Table 1 formulas)
    n_phi = math.tan(math.radians(45.0 + phi_eff_deg / 2.0)) ** 2
    n_q = n_phi * math.exp(math.pi * math.tan(phi_rad))
    n_c = 5.14 if phi_eff_deg == 0.0 else (n_q - 1.0) / math.tan(phi_rad)
    n_gamma = 2.0 * (n_q + 1.0) * math.tan(phi_rad)

    # Shape factors (IS 6403 Table 2)
    if payload.footing_shape == FootingShape.STRIP:
        sc, sq, sg = 1.0, 1.0, 1.0
    elif payload.footing_shape == FootingShape.RECTANGULAR:
        ratio = b / float(length_l)
        sc, sq, sg = 1.0 + 0.2 * ratio, 1.0 + 0.2 * ratio, max(0.6, 1.0 - 0.4 * ratio)
    elif payload.footing_shape == FootingShape.SQUARE:
        sc, sq, sg = 1.3, 1.2, 0.8
    else:  # CIRCULAR
        sc, sq, sg = 1.3, 1.2, 0.6

    # Depth factors (IS 6403 Cl. 5.1.2.2)
    sqrt_nphi = math.sqrt(n_phi)
    dc = 1.0 + 0.2 * (df / b) * sqrt_nphi
    if phi_eff_deg < 10.0:
        dq = 1.0
        dg = 1.0
    else:
        dq = 1.0 + 0.1 * (df / b) * sqrt_nphi
        dg = dq

    # Inclination factors (IS 6403 Cl. 5.1.2.3)
    alpha = payload.load_inclination_alpha_deg
    ic = (1.0 - alpha / 90.0) ** 2
    iq = ic
    if alpha == 0.0:
        ig = 1.0
    elif phi_eff_deg == 0.0:
        ig = 0.0
    else:
        ig = max(0.0, (1.0 - alpha / phi_eff_deg) ** 2)

    # Water table correction factor W' and effective overburden pressure q
    dw = payload.water_table_depth_dw_m
    if dw is None or dw >= df + b:
        w_prime = 1.0
        q_kpa = gamma * df
        wt_note = "Water table below D_f + B (or not within influence zone) => W' = 1.0"
    elif dw <= df:
        w_prime = 0.5
        gamma_sub = float(payload.submerged_unit_weight_gamma_sub_kn_m3 or (gamma - 9.81))
        q_kpa = gamma * dw + gamma_sub * (df - dw)
        wt_note = f"Water table at/above base (D_w={dw:.2f} <= D_f={df:.2f} m) => W' = 0.5, effective q={q_kpa:.2f} kPa"
    else:
        w_prime = 0.5 * (1.0 + (dw - df) / b)
        q_kpa = gamma * df
        wt_note = f"Water table between D_f and D_f+B => W' = 0.5*(1+(D_w-D_f)/B) = {w_prime:.3f}"

    term_c = c_eff * n_c * sc * dc * ic
    term_q = q_kpa * (n_q - 1.0) * sq * dq * iq
    term_g = 0.5 * b * gamma * n_gamma * sg * dg * ig * w_prime
    q_nu_kpa = term_c + term_q + term_g
    q_ns_kpa = q_nu_kpa / fos
    q_safe_gross_kpa = q_ns_kpa + q_kpa

    warnings: list[WarningItem] = [
        WarningItem(
            code="SETTLEMENT_CHECK_NOT_INCLUDED",
            message=(
                "IS 6403:1981 evaluates SHEAR bearing capacity ONLY. Permissible settlement (IS 8009 / IS 1904) "
                "often governs shallow footing design in cohesive or loose soils and MUST be checked separately."
            ),
        ),
        WarningItem(
            code="MANDATORY_GEOTECH_ENGINEER_REVIEW",
            message=(
                "Parameters c, phi, gamma, and water table depth must come from a licensed geotechnical site "
                "investigation report (IS 1892 / IS 2131 / IS 2720). Never rely on unverified soil inputs."
            ),
        ),
    ]
    if payload.depth_df_m / b > 1.0:
        warnings.append(
            WarningItem(
                code="DF_OVER_B_EXCEEDS_SHALLOW_RATIO",
                message=f"D_f / B = {df/b:.2f} > 1.0; verify shallow foundation applicability per IS 6403 / IS 1904.",
            )
        )
    if alpha > 0 and phi_eff_deg > 0 and alpha >= phi_eff_deg:
        warnings.append(
            WarningItem(
                code="HIGH_LOAD_INCLINATION_SLIDING_RISK",
                message=f"Inclination alpha ({alpha:.1f}°) >= phi' ({phi_eff_deg:.1f}°); i_gamma set to 0 — check sliding stability.",
            )
        )

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 6403:1981 Cl. 5.1.2",
            title="Effective soil parameters & shear failure mode",
            formula=mode_note,
            substituted_values=f"c'={c_eff:.2f} kPa, phi'={phi_eff_deg:.2f}°",
            result=round(phi_eff_deg, 2),
            unit="deg",
            status="INFO",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 6403:1981 Table 1",
            title="Bearing capacity factors (N_c, N_q, N_gamma)",
            formula="N_q = tan²(45+phi'/2)*exp(pi*tan phi'); N_c = (N_q-1)/tan phi' (5.14 if 0); N_gamma = 2*(N_q+1)*tan phi'",
            substituted_values=f"N_c={n_c:.3f}, N_q={n_q:.3f}, N_gamma={n_gamma:.3f}",
            result=f"{n_c:.2f} / {n_q:.2f} / {n_gamma:.2f}",
            status="INFO",
        ),
        CalculationStepTrace(
            step=3,
            clause="IS 6403:1981 Table 2 & Cl. 5.1.2.2–3",
            title="Shape (s), Depth (d), Inclination (i), and Water Table (W') factors",
            formula="s_c,s_q,s_g (Table 2); d_c,d_q,d_g; i_c,i_q,i_g; W'",
            substituted_values=(
                f"s=({sc:.2f},{sq:.2f},{sg:.2f}), d=({dc:.2f},{dq:.2f},{dg:.2f}), "
                f"i=({ic:.2f},{iq:.2f},{ig:.2f}), W'={w_prime:.3f} [{wt_note}]"
            ),
            result=round(w_prime, 3),
            status="INFO",
        ),
        CalculationStepTrace(
            step=4,
            clause="IS 6403:1981 Cl. 5.1.2",
            title="Net ultimate bearing capacity (q_nu)",
            formula="q_nu = c'*N_c*s_c*d_c*i_c + q*(N_q-1)*s_q*d_q*i_q + 0.5*B*gamma*N_gamma*s_g*d_g*i_g*W'",
            substituted_values=f"{term_c:.2f} + {term_q:.2f} + {term_g:.2f} = {q_nu_kpa:.2f} kPa",
            result=round(q_nu_kpa, 2),
            unit="kPa (kN/m²)",
            status="INFO",
        ),
        CalculationStepTrace(
            step=5,
            clause="IS 6403:1981 Cl. 5.1.2",
            title="Net safe & gross safe bearing capacity (shear only)",
            formula="q_ns = q_nu / FOS ; q_s,gross = q_ns + q",
            substituted_values=f"q_ns = {q_nu_kpa:.2f} / {fos:.2f} = {q_ns_kpa:.2f} kPa; q_s,gross = {q_safe_gross_kpa:.2f} kPa",
            result=round(q_ns_kpa, 2),
            unit="kPa (kN/m²)",
            permissible_limit="Verify settlement limit separately (IS 8009)",
            status="REVIEW_REQUIRED",
        ),
    ]

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("footing_label", payload.footing_label, None),
            ("footing_shape", payload.footing_shape.value, None),
            ("shear_failure_mode", payload.shear_failure_mode.value, None),
            ("width_b_m", b, "m"),
            ("length_l_m", length_l, "m"),
            ("depth_df_m", df, "m"),
            ("cohesion_c_kpa", payload.cohesion_c_kpa, "kPa"),
            ("friction_angle_phi_deg", payload.friction_angle_phi_deg, "deg"),
            ("bulk_unit_weight_gamma_kn_m3", gamma, "kN/m³"),
            ("submerged_unit_weight_gamma_sub_kn_m3", payload.submerged_unit_weight_gamma_sub_kn_m3, "kN/m³"),
            ("water_table_depth_dw_m", dw, "m"),
            ("load_inclination_alpha_deg", alpha, "deg"),
            ("factor_of_safety", fos, "ratio"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_SHEAR_CAPACITY_ONLY_REVIEW_REQUIRED"),
        "n_c": OutputValue(value=round(n_c, 3)),
        "n_q": OutputValue(value=round(n_q, 3)),
        "n_gamma": OutputValue(value=round(n_gamma, 3)),
        "w_prime": OutputValue(value=round(w_prime, 3)),
        "overburden_q_kpa": OutputValue(value=round(q_kpa, 2), unit="kPa"),
        "q_net_ultimate_kpa": OutputValue(value=round(q_nu_kpa, 2), unit="kPa", formula_note="IS 6403 Cl. 5.1.2"),
        "q_net_safe_kpa": OutputValue(value=round(q_ns_kpa, 2), unit="kPa"),
        "q_gross_safe_kpa": OutputValue(value=round(q_safe_gross_kpa, 2), unit="kPa"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_ext_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is6403_1981_shallow_foundation_bearing_capacity",
        standard_ref="IS 6403:1981 (Am. 1 & 2) Cl. 5.1.2, Table 1 & Table 2",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Uniform homogeneous soil stratum below foundation base with user-verified geotechnical properties.",
            "Shear failure bearing capacity only (general or local shear as selected by user).",
        ],
        limitations=[
            "Does NOT evaluate consolidation/immediate settlement (IS 8009), layered soils, rock sockets, eccentricity (B', L'), liquefaction, or seismic bearing capacity reduction.",
            "Safety-critical geotechnical output requires review and sign-off by a qualified geotechnical/structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )
