"""IS 456:2000 (torsion, flanged T-beam, slender/biaxial column), IS 13920:2016, and IS 1893:2016 checks.

All calculations are strictly deterministic from explicit user inputs and persist
`CalculationEnvelope` with `ValidationStatus.ENGINEER_REVIEW_REQUIRED` and `is_safety_critical=True`.
"""

from __future__ import annotations

import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.ids import new_uuid7
from app.modules.standards.registry import compute_is456_tau_c_max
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
# 1. IS 456:2000 Cl. 41 — Torsion + Bending + Shear
# ---------------------------------------------------------------------------


class Is456TorsionCheckRequest(BaseModel):
    member_label: str = Field(min_length=1, max_length=120)
    b_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    overall_depth_mm: float = Field(gt=0, le=6000, allow_inf_nan=False)
    effective_cover_mm: float = Field(gt=0, le=500, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    factored_moment_knm: float = Field(ge=0, allow_inf_nan=False)
    factored_shear_kn: float = Field(ge=0, allow_inf_nan=False)
    factored_torsion_knm: float = Field(ge=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_cover(self) -> Is456TorsionCheckRequest:
        if self.effective_cover_mm >= self.overall_depth_mm:
            raise ValueError("effective_cover_mm must be less than overall_depth_mm.")
        return self


def compute_is456_torsion_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456TorsionCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    b = payload.b_mm
    overall_d = payload.overall_depth_mm
    d = overall_d - payload.effective_cover_mm
    b_m = b / 1000.0
    ve_kn = payload.factored_shear_kn + 1.6 * (payload.factored_torsion_knm / b_m)
    tau_ve = (ve_kn * 1000.0) / (b * d)
    tau_c_max, band = compute_is456_tau_c_max(payload.fck_mpa)
    mt_knm = payload.factored_torsion_knm * (1.0 + overall_d / b) / 1.7
    me1_knm = payload.factored_moment_knm + mt_knm
    compression_steel_req = mt_knm > payload.factored_moment_knm
    me2_knm = max(0.0, mt_knm - payload.factored_moment_knm)

    shear_ok = tau_ve <= tau_c_max
    warnings: list[WarningItem] = []
    if not shear_ok:
        warnings.append(
            WarningItem(
                code="EQUIVALENT_SHEAR_EXCEEDS_TAU_C_MAX",
                message=f"tau_ve ({tau_ve:.3f} MPa) > tau_c,max ({tau_c_max:.2f} MPa, {band}). Enlarge section.",
            )
        )
    if compression_steel_req:
        warnings.append(
            WarningItem(
                code="TORSION_COMPRESSION_STEEL_REQUIRED",
                message=f"M_t ({mt_knm:.2f} kN·m) > M_u ({payload.factored_moment_knm:.2f} kN·m). Design top face for M_e2 = {me2_knm:.2f} kN·m (Cl. 41.4.2).",
            )
        )
    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Closed transverse stirrups and side-face reinforcement (Cl. 41.4.3 / Cl. 26.5.1.3) must be detailed by a licensed engineer.",
        )
    )

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 456:2000 Cl. 41.3.1",
            title="Equivalent shear force (V_e) & nominal stress (tau_ve)",
            formula="V_e = V_u + 1.6*(T_u/b) ; tau_ve = V_e/(b*d) <= tau_c,max",
            substituted_values=f"V_e={payload.factored_shear_kn:.2f} + 1.6*({payload.factored_torsion_knm:.2f}/{b_m:.3f})={ve_kn:.2f} kN; tau_ve={tau_ve:.4f} MPa",
            result=round(tau_ve, 4),
            unit="MPa",
            permissible_limit=f"<= {tau_c_max:.2f} MPa ({band})",
            status="PASS" if shear_ok else "FAIL",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 456:2000 Cl. 41.4.2",
            title="Equivalent bending moment (M_t, M_e1, M_e2)",
            formula="M_t = T_u*(1 + D/b)/1.7 ; M_e1 = M_u + M_t ; M_e2 = max(0, M_t - M_u)",
            substituted_values=f"M_t={mt_knm:.3f} kN·m, M_e1={me1_knm:.3f} kN·m, M_e2={me2_knm:.3f} kN·m",
            result=round(me1_knm, 3),
            unit="kN·m",
            status="REVIEW_REQUIRED" if compression_steel_req else "INFO",
        ),
    ]

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("b_mm", b, "mm"),
            ("overall_depth_mm", overall_d, "mm"),
            ("effective_depth_mm", d, "mm"),
            ("fck_mpa", payload.fck_mpa, "MPa"),
            ("factored_moment_knm", payload.factored_moment_knm, "kN·m"),
            ("factored_shear_kn", payload.factored_shear_kn, "kN"),
            ("factored_torsion_knm", payload.factored_torsion_knm, "kN·m"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if shear_ok else "FAIL"),
        "ve_kn": OutputValue(value=round(ve_kn, 2), unit="kN"),
        "tau_ve_mpa": OutputValue(value=round(tau_ve, 4), unit="MPa"),
        "tau_c_max_mpa": OutputValue(value=tau_c_max, unit="MPa"),
        "mt_knm": OutputValue(value=round(mt_knm, 3), unit="kN·m"),
        "me1_knm": OutputValue(value=round(me1_knm, 3), unit="kN·m"),
        "me2_knm": OutputValue(value=round(me2_knm, 3), unit="kN·m"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_torsion_equivalent_check",
        standard_ref="IS 456:2000 (Am. 1-6) Cl. 41.3, Cl. 41.4, Table 20",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Rectangular reinforced concrete section subjected to combined bending, shear, and equilibrium torsion."],
        limitations=["Does not automatically detail closed torsional stirrup spacing (Cl. 41.4.3) or longitudinal side-face steel."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 2. IS 456:2000 Annex G.2 — Flanged (T-Beam) Flexural Capacity
# ---------------------------------------------------------------------------


class Is456TBeamRequest(BaseModel):
    member_label: str = Field(min_length=1, max_length=120)
    bf_mm: float = Field(gt=0, le=10000, allow_inf_nan=False)
    bw_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    df_mm: float = Field(gt=0, le=2000, allow_inf_nan=False)
    effective_depth_d_mm: float = Field(gt=0, le=6000, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[250, 415, 500, 550]
    factored_moment_knm: float = Field(ge=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_flange(self) -> Is456TBeamRequest:
        if self.bf_mm < self.bw_mm:
            raise ValueError("Flange width bf_mm must be >= web width bw_mm.")
        if self.df_mm >= self.effective_depth_d_mm:
            raise ValueError("Flange thickness df_mm must be < effective depth d.")
        return self


def compute_is456_flanged_beam_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456TBeamRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    bf, bw, df, d = payload.bf_mm, payload.bw_mm, payload.df_mm, payload.effective_depth_d_mm
    fck, fy = payload.fck_mpa, float(payload.fy_mpa)
    xu_max = (700.0 / (1100.0 + 0.87 * fy)) * d

    if xu_max <= df:
        case_name = "Neutral axis within flange (x_u,max <= D_f)"
        yf = xu_max
        mu_lim_nmm = 0.36 * fck * bf * xu_max * (d - 0.42 * xu_max)
    else:
        ratio = df / d
        if ratio <= 0.2:
            case_name = "Neutral axis in web, D_f/d <= 0.2 (Annex G.2.2)"
            yf = df
        else:
            case_name = "Neutral axis in web, D_f/d > 0.2 (Annex G.2.2.1)"
            yf = min(0.15 * xu_max + 0.65 * df, df)
        mu_web = 0.36 * fck * bw * xu_max * (d - 0.42 * xu_max)
        mu_flange = 0.446 * fck * (bf - bw) * yf * (d - 0.5 * yf)
        mu_lim_nmm = mu_web + mu_flange

    mu_lim_knm = mu_lim_nmm / 1e6
    singly_ok = payload.factored_moment_knm <= mu_lim_knm + 1e-9
    warnings: list[WarningItem] = []
    if not singly_ok:
        warnings.append(
            WarningItem(
                code="FLANGED_CAPACITY_EXCEEDED",
                message=f"M_u ({payload.factored_moment_knm:.2f} kN·m) > M_u,lim ({mu_lim_knm:.2f} kN·m). Increase section or design as doubly reinforced.",
            )
        )
    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Verify effective flange width b_f per IS 456 Cl. 23.1.2 and flange-web shear reinforcement.",
        )
    )

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 456:2000 Annex G.2.2",
            title=case_name,
            formula="y_f = D_f (if D_f/d<=0.2) else min(0.15*x_u,max + 0.65*D_f, D_f)",
            substituted_values=f"x_u,max={xu_max:.2f} mm, D_f/d={df/d:.3f}, y_f={yf:.2f} mm",
            result=round(yf, 2),
            unit="mm",
            status="INFO",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 456:2000 Annex G.2.2",
            title="Flanged limiting moment capacity (M_u,lim)",
            formula="M_u,lim = 0.36*f_ck*b_w*x_u,max*(d-0.42*x_u,max) + 0.446*f_ck*(b_f-b_w)*y_f*(d-0.5*y_f)",
            substituted_values=f"M_u,lim={mu_lim_knm:.3f} kN·m vs M_u={payload.factored_moment_knm:.3f} kN·m",
            result=round(mu_lim_knm, 3),
            unit="kN·m",
            permissible_limit=f"M_u <= {mu_lim_knm:.3f} kN·m",
            status="PASS" if singly_ok else "FAIL",
        ),
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("bf_mm", bf, "mm"),
            ("bw_mm", bw, "mm"),
            ("df_mm", df, "mm"),
            ("effective_depth_d_mm", d, "mm"),
            ("fck_mpa", fck, "MPa"),
            ("fy_mpa", fy, "MPa"),
            ("factored_moment_knm", payload.factored_moment_knm, "kN·m"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if singly_ok else "FAIL"),
        "xu_max_mm": OutputValue(value=round(xu_max, 2), unit="mm"),
        "yf_mm": OutputValue(value=round(yf, 2), unit="mm"),
        "mu_lim_knm": OutputValue(value=round(mu_lim_knm, 3), unit="kN·m"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_flanged_t_beam_capacity",
        standard_ref="IS 456:2000 (Am. 1-6) Annex G.2.1 / G.2.2",
        inputs=inputs,
        outputs=outputs,
        assumptions=["User-supplied effective flange width b_f verified per IS 456 Cl. 23.1.2."],
        limitations=["Computes limiting moment capacity M_u,lim only; negative hogging support moment acts as rectangular web."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 3. IS 456:2000 Cl. 39.6 & 39.7 — Slender Additional Moments & Biaxial Column
# ---------------------------------------------------------------------------


class Is456BiaxialColumnRequest(BaseModel):
    member_label: str = Field(min_length=1, max_length=120)
    b_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    d_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    lex_mm: float = Field(gt=0, le=30000, allow_inf_nan=False)
    ley_mm: float = Field(gt=0, le=30000, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[250, 415, 500, 550]
    provided_asc_mm2: float = Field(gt=0, allow_inf_nan=False)
    factored_pu_kn: float = Field(gt=0, allow_inf_nan=False)
    applied_mux_knm: float = Field(ge=0, allow_inf_nan=False)
    applied_muy_knm: float = Field(ge=0, allow_inf_nan=False)
    uniaxial_mux1_knm: float = Field(gt=0, allow_inf_nan=False)
    uniaxial_muy1_knm: float = Field(gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_area(self) -> Is456BiaxialColumnRequest:
        if self.provided_asc_mm2 >= self.b_mm * self.d_mm:
            raise ValueError("provided_asc_mm2 must be < b_mm * d_mm.")
        return self


def compute_is456_biaxial_slender_column_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456BiaxialColumnRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    b, d_col = payload.b_mm, payload.d_mm
    ag = b * d_col
    ac = ag - payload.provided_asc_mm2
    puz_kn = (0.45 * payload.fck_mpa * ac + 0.75 * float(payload.fy_mpa) * payload.provided_asc_mm2) / 1000.0
    pu_ratio = payload.factored_pu_kn / puz_kn

    # alpha_n per IS 456 Cl. 39.6: 1.0 at <=0.2, 2.0 at >=0.8, linear in between
    if pu_ratio <= 0.2:
        alpha_n = 1.0
    elif pu_ratio >= 0.8:
        alpha_n = 2.0
    else:
        alpha_n = 1.0 + (pu_ratio - 0.2) / 0.6

    # Slender additional moments per Cl. 39.7.1 (only if l_e/dim > 12)
    slend_x = payload.lex_mm / d_col
    slend_y = payload.ley_mm / b
    max_knm = (payload.factored_pu_kn / 2000.0) * (slend_x ** 2) * (d_col / 1000.0) if slend_x > 12.0 else 0.0
    may_knm = (payload.factored_pu_kn / 2000.0) * (slend_y ** 2) * (b / 1000.0) if slend_y > 12.0 else 0.0

    mux_total = payload.applied_mux_knm + max_knm
    muy_total = payload.applied_muy_knm + may_knm
    interaction = (mux_total / payload.uniaxial_mux1_knm) ** alpha_n + (muy_total / payload.uniaxial_muy1_knm) ** alpha_n
    ok = (pu_ratio < 1.0) and (interaction <= 1.0)

    warnings: list[WarningItem] = [
        WarningItem(
            code="UNIAXIAL_CAPACITIES_USER_SUPPLIED",
            message="Uniaxial capacities M_ux1 and M_uy1 must be taken from verified SP 16 P-M interaction charts at the same P_u.",
        ),
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Reduction factor k for slender columns (Cl. 39.7.1.1) and moment amplification for sway frames are not auto-applied.",
        ),
    ]
    if pu_ratio >= 1.0:
        warnings.append(WarningItem(code="PU_EXCEEDS_PUZ", message=f"P_u ({payload.factored_pu_kn:.1f} kN) >= P_uz ({puz_kn:.1f} kN)."))

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 456:2000 Cl. 39.6",
            title="P_uz capacity & exponent alpha_n",
            formula="P_uz = 0.45*f_ck*A_c + 0.75*f_y*A_sc ; alpha_n in [1.0, 2.0]",
            substituted_values=f"P_uz={puz_kn:.2f} kN, P_u/P_uz={pu_ratio:.3f} => alpha_n={alpha_n:.3f}",
            result=round(alpha_n, 3),
            status="FAIL" if pu_ratio >= 1.0 else "INFO",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 456:2000 Cl. 39.7.1",
            title="Slender column additional moments (M_ax, M_ay)",
            formula="M_a = (P_u/2000)*(l_e/dim)²*dim (applied if l_e/dim > 12)",
            substituted_values=f"l_ex/D={slend_x:.2f} => M_ax={max_knm:.2f} kN·m; l_ey/b={slend_y:.2f} => M_ay={may_knm:.2f} kN·m",
            result=f"{max_knm:.2f} / {may_knm:.2f}",
            unit="kN·m",
            status="INFO",
        ),
        CalculationStepTrace(
            step=3,
            clause="IS 456:2000 Cl. 39.6",
            title="Bresler biaxial bending interaction check",
            formula="(M_ux/M_ux1)^alpha_n + (M_uy/M_uy1)^alpha_n <= 1.0",
            substituted_values=f"({mux_total:.2f}/{payload.uniaxial_mux1_knm:.2f})^{alpha_n:.3f} + ({muy_total:.2f}/{payload.uniaxial_muy1_knm:.2f})^{alpha_n:.3f} = {interaction:.4f}",
            result=round(interaction, 4),
            permissible_limit="<= 1.000",
            status="PASS" if ok else "FAIL",
        ),
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("b_mm", b, "mm"),
            ("d_mm", d_col, "mm"),
            ("lex_mm", payload.lex_mm, "mm"),
            ("ley_mm", payload.ley_mm, "mm"),
            ("fck_mpa", payload.fck_mpa, "MPa"),
            ("fy_mpa", float(payload.fy_mpa), "MPa"),
            ("provided_asc_mm2", payload.provided_asc_mm2, "mm²"),
            ("factored_pu_kn", payload.factored_pu_kn, "kN"),
            ("applied_mux_knm", payload.applied_mux_knm, "kN·m"),
            ("applied_muy_knm", payload.applied_muy_knm, "kN·m"),
            ("uniaxial_mux1_knm", payload.uniaxial_mux1_knm, "kN·m"),
            ("uniaxial_muy1_knm", payload.uniaxial_muy1_knm, "kN·m"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if ok else "FAIL"),
        "puz_kn": OutputValue(value=round(puz_kn, 2), unit="kN"),
        "pu_over_puz": OutputValue(value=round(pu_ratio, 4)),
        "alpha_n": OutputValue(value=round(alpha_n, 4)),
        "max_additional_knm": OutputValue(value=round(max_knm, 2), unit="kN·m"),
        "may_additional_knm": OutputValue(value=round(may_knm, 2), unit="kN·m"),
        "interaction_ratio": OutputValue(value=round(interaction, 4)),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_biaxial_slender_column_check",
        standard_ref="IS 456:2000 (Am. 1-6) Cl. 39.6 & Cl. 39.7.1",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Uniaxial capacities M_ux1, M_uy1 come from verified SP 16 interaction curves at the given P_u."],
        limitations=["Slender reduction factor k (Cl. 39.7.1.1) and sway frame second-order effects require separate verification."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 4. IS 13920:2016 (Am. 1 & 2) — Ductile Detailing Checks (Beam & Column Joint)
# ---------------------------------------------------------------------------


class Is13920DuctileCheckRequest(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    beam_b_mm: float = Field(gt=0, allow_inf_nan=False)
    beam_d_mm: float = Field(gt=0, allow_inf_nan=False)
    beam_effective_d_mm: float = Field(gt=0, allow_inf_nan=False)
    beam_clear_span_mm: float = Field(gt=0, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[415, 500, 550]
    beam_tension_ast_mm2: float = Field(gt=0, allow_inf_nan=False)
    beam_min_long_bar_dia_mm: float = Field(gt=0, allow_inf_nan=False)
    provided_hinge_hoop_spacing_mm: float = Field(gt=0, allow_inf_nan=False)
    column_min_dim_mm: float = Field(gt=0, allow_inf_nan=False)
    sum_column_mc_knm: float = Field(gt=0, allow_inf_nan=False)
    sum_beam_mb_knm: float = Field(gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is13920_ductile_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is13920DuctileCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    rho_min = (0.24 * math.sqrt(payload.fck_mpa)) / float(payload.fy_mpa)
    rho_max = 0.025
    rho_actual = payload.beam_tension_ast_mm2 / (payload.beam_b_mm * payload.beam_effective_d_mm)
    b_over_d = payload.beam_b_mm / payload.beam_d_mm
    l_over_d = payload.beam_clear_span_mm / payload.beam_d_mm
    max_hinge_spacing = min(payload.beam_effective_d_mm / 4.0, 8.0 * payload.beam_min_long_bar_dia_mm, 100.0)
    scwb_ratio = payload.sum_column_mc_knm / payload.sum_beam_mb_knm

    checks = [
        ("IS 13920:2016 Cl. 6.1", "Beam geometry (b>=200, b/D>=0.3, L/D>=4)",
         f"b={payload.beam_b_mm:.0f} mm, b/D={b_over_d:.3f}, L/D={l_over_d:.2f}",
         payload.beam_b_mm >= 200.0 and b_over_d >= 0.3 and l_over_d >= 4.0, "b>=200, b/D>=0.3, L/D>=4"),
        ("IS 13920:2016 Cl. 6.2.1 & 6.2.2", "Beam longitudinal steel ratio (rho)",
         f"rho={rho_actual:.5f} vs [{rho_min:.5f}, {rho_max:.3f}]",
         rho_min <= rho_actual <= rho_max, f"[{rho_min:.5f}, 0.025]"),
        ("IS 13920:2016 Cl. 6.3.5", "Plastic hinge stirrup spacing (2d zone)",
         f"s_provided={payload.provided_hinge_hoop_spacing_mm:.0f} mm vs min(d/4, 8*db, 100)={max_hinge_spacing:.1f} mm",
         payload.provided_hinge_hoop_spacing_mm <= max_hinge_spacing, f"<= {max_hinge_spacing:.1f} mm"),
        ("IS 13920:2016 Cl. 7.1.2", "Column minimum dimension",
         f"min_dim={payload.column_min_dim_mm:.0f} mm",
         payload.column_min_dim_mm >= 300.0, ">= 300 mm"),
        ("IS 13920:2016 Cl. 7.2.1", "Strong-Column Weak-Beam (sum M_c >= 1.4 sum M_b)",
         f"{payload.sum_column_mc_knm:.2f} / {payload.sum_beam_mb_knm:.2f} = {scwb_ratio:.3f}",
         scwb_ratio >= 1.4, ">= 1.40"),
    ]
    all_ok = all(c[3] for c in checks)
    steps = [
        CalculationStepTrace(
            step=i + 1, clause=cl, title=title, formula=title,
            substituted_values=sub, result="PASS" if ok else "FAIL",
            permissible_limit=lim, status="PASS" if ok else "FAIL",
        )
        for i, (cl, title, sub, ok, lim) in enumerate(checks)
    ]
    warnings = [
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message="Preliminary IS 13920:2016 screening only. Special confining hoop area A_sh (Cl. 7.4.7), joint shear (Cl. 9), and anchorage/lap details require full manual verification.",
        )
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("label", payload.label, None),
            ("beam_b_mm", payload.beam_b_mm, "mm"),
            ("beam_d_mm", payload.beam_d_mm, "mm"),
            ("beam_effective_d_mm", payload.beam_effective_d_mm, "mm"),
            ("beam_clear_span_mm", payload.beam_clear_span_mm, "mm"),
            ("fck_mpa", payload.fck_mpa, "MPa"),
            ("fy_mpa", float(payload.fy_mpa), "MPa"),
            ("beam_tension_ast_mm2", payload.beam_tension_ast_mm2, "mm²"),
            ("beam_min_long_bar_dia_mm", payload.beam_min_long_bar_dia_mm, "mm"),
            ("provided_hinge_hoop_spacing_mm", payload.provided_hinge_hoop_spacing_mm, "mm"),
            ("column_min_dim_mm", payload.column_min_dim_mm, "mm"),
            ("sum_column_mc_knm", payload.sum_column_mc_knm, "kN·m"),
            ("sum_beam_mb_knm", payload.sum_beam_mb_knm, "kN·m"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if all_ok else "FAIL"),
        "rho_min": OutputValue(value=round(rho_min, 5)),
        "rho_actual": OutputValue(value=round(rho_actual, 5)),
        "max_hinge_hoop_spacing_mm": OutputValue(value=round(max_hinge_spacing, 1), unit="mm"),
        "scwb_ratio": OutputValue(value=round(scwb_ratio, 3)),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is13920_2016_ductile_detailing_check",
        standard_ref="IS 13920:2016 (Am. 1 & 2) Cl. 6.1, 6.2.1/2, 6.3.5, 7.1.2, 7.2.1",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Special Moment Resisting Frame (SMRF) beam-column joint geometry and flexural capacities provided by user."],
        limitations=["Does NOT compute joint shear reinforcement (Cl. 9), confining hoop bar area A_sh (Cl. 7.4.7), or shear wall boundary elements (Cl. 10)."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 5. IS 1893 (Part 1):2016 Cl. 7.6.3 Vertical Force Distribution & Cl. 7.11.1 Drift
# ---------------------------------------------------------------------------


class StoreySeismicInput(BaseModel):
    storey_label: str = Field(min_length=1, max_length=60)
    seismic_weight_kn: float = Field(gt=0, allow_inf_nan=False)
    height_from_base_m: float = Field(gt=0, allow_inf_nan=False)
    storey_height_m: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    elastic_drift_mm: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Is1893DistributionRequest(BaseModel):
    building_label: str = Field(min_length=1, max_length=120)
    base_shear_vb_kn: float = Field(gt=0, allow_inf_nan=False)
    storeys: list[StoreySeismicInput] = Field(min_length=1, max_length=100)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is1893_distribution_and_drift(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is1893DistributionRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    denom = sum(s.seismic_weight_kn * (s.height_from_base_m ** 2) for s in payload.storeys)
    sorted_storeys = sorted(payload.storeys, key=lambda x: x.height_from_base_m, reverse=True)
    cum_shear = 0.0
    rows: list[dict[str, object]] = []
    drift_failed = False

    for s in sorted_storeys:
        qi = payload.base_shear_vb_kn * (s.seismic_weight_kn * s.height_from_base_m ** 2) / denom
        cum_shear += qi
        allow_drift_mm = None
        drift_status = "NOT_EVALUATED"
        if s.storey_height_m is not None and s.elastic_drift_mm is not None:
            allow_drift_mm = 0.004 * s.storey_height_m * 1000.0
            if s.elastic_drift_mm <= allow_drift_mm:
                drift_status = "PASS"
            else:
                drift_status = "FAIL"
                drift_failed = True
        rows.append(
            {
                "storey_label": s.storey_label,
                "height_m": s.height_from_base_m,
                "weight_kn": s.seismic_weight_kn,
                "lateral_force_qi_kn": round(qi, 2),
                "cumulative_shear_kn": round(cum_shear, 2),
                "elastic_drift_mm": s.elastic_drift_mm,
                "allowable_drift_mm": round(allow_drift_mm, 2) if allow_drift_mm is not None else None,
                "drift_status": drift_status,
            }
        )

    warnings = [
        WarningItem(
            code="IS1893_2025_WITHDRAWN_NOTICE",
            message="Using active IS 1893 (Part 1):2016 (2025 7th revision was withdrawn by BIS).",
        )
    ]
    if drift_failed:
        warnings.append(WarningItem(code="STOREY_DRIFT_EXCEEDS_0004H", message="One or more storeys exceed IS 1893 Cl. 7.11.1 drift limit (0.004 * h_s)."))

    inputs = {
        "building_label": InputValue(value=payload.building_label, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "base_shear_vb_kn": InputValue(value=payload.base_shear_vb_kn, unit="kN", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "storeys": InputValue(value=[s.model_dump() for s in payload.storeys], source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
    }
    outputs = {
        "overall_check_status": OutputValue(value="FAIL" if drift_failed else "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"),
        "storey_distribution": OutputValue(value=rows),
        "sum_qi_kn": OutputValue(value=round(sum(float(r["lateral_force_qi_kn"]) for r in rows), 2), unit="kN"),
        "sum_wi_hi2": OutputValue(value=round(denom, 2), unit="kN·m²"),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is1893_2016_vertical_distribution_and_drift",
        standard_ref="IS 1893 (Part 1):2016 Cl. 7.6.3 & Cl. 7.11.1",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Regular building vertical distribution of equivalent static base shear V_B with drift limit 0.004*h_s."],
        limitations=["Does not include dynamic modal scaling or P-Delta drift amplification."],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )
