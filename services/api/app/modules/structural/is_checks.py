"""Deterministic Indian Standard (IS/BIS) preliminary calculation checks.

Implemented verified checks (every number derived deterministically from explicit user inputs
and CivilAI's central `app.modules.standards.registry`):
1. IS 456:2000 (Am. 1-6) — Singly reinforced rectangular RC beam preliminary check:
   - Cl. 6.2.2 (f_cr), Cl. 6.2.3.1 (E_c), Cl. 36.4.2 (gamma_m)
   - Cl. 38.1 & Annex G (x_u,max/d, M_u,lim, A_st,req)
   - Cl. 26.5.1.1 (A_st,min, A_st,max)
   - Cl. 40, Table 19 & Table 20 (tau_v, tau_c, tau_c,max)
   - Cl. 23.2.1 (basic L/d deflection check)
2. IS 456:2000 (Am. 1-6) — Short axially loaded RC column preliminary check:
   - Cl. 25.1.2 (slenderness check <= 12)
   - Cl. 25.4 (minimum eccentricity e_min <= 0.05*D)
   - Cl. 26.5.3.1 (0.8% <= p_sc <= 6.0%, lap note at 4.0%)
   - Cl. 39.3 (axial capacity P_u = 0.4*f_ck*A_c + 0.67*f_y*A_sc)
3. IS 456:2000 Cl. 36.4.1 Table 18 / IS 875 — Limit state load combination generator.
4. IS 1893 (Part 1):2016 — Equivalent static seismic base shear check
   (explicitly notes IS 1893 Part 1:2025 was withdrawn by BIS).

Safety policy:
- Zero silent default loads, material grades, soil types, or member dimensions.
- Every run outputs `ValidationStatus.ENGINEER_REVIEW_REQUIRED` and `is_safety_critical=True`.
- Never certifies construction readiness; full step-by-step trace is exposed for engineer audit.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.ids import new_uuid7
from app.modules.standards.registry import (
    IS456_LOAD_COMBINATIONS_TABLE_18,
    IS1893_IMPORTANCE_FACTORS_TABLE_8,
    IS1893_RESPONSE_REDUCTION_TABLE_9,
    IS1893_ZONE_FACTORS_TABLE_3,
    compute_is456_tau_c,
    compute_is456_tau_c_max,
)
from app.shared.enums import DataOrigin, ModuleName, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)
from app.shared.units import convert_quantity

IS_METHOD_VERSION = "1.0.0"

SUPPORTED_STEEL_GRADES_MPA = (250.0, 415.0, 500.0, 550.0)


class BeamSupportCondition(StrEnum):
    CANTILEVER = "CANTILEVER"
    SIMPLY_SUPPORTED = "SIMPLY_SUPPORTED"
    CONTINUOUS = "CONTINUOUS"


class SeismicZone(StrEnum):
    II = "II"
    III = "III"
    IV = "IV"
    V = "V"


class SoilType(StrEnum):
    TYPE_I_ROCK_HARD = "I"
    TYPE_II_MEDIUM = "II"
    TYPE_III_SOFT = "III"


class ImportanceClass(StrEnum):
    ORDINARY = "ORDINARY"
    IMPORTANT = "IMPORTANT"
    CRITICAL_LIFELINE = "CRITICAL_LIFELINE"


class SeismicStructuralSystem(StrEnum):
    RC_OMRF = "RC_OMRF"
    RC_SMRF = "RC_SMRF"
    RC_ORDINARY_SHEAR_WALL = "RC_ORDINARY_SHEAR_WALL"
    RC_DUCTILE_SHEAR_WALL = "RC_DUCTILE_SHEAR_WALL"
    STEEL_SMF = "STEEL_SMF"


class PeriodFormulaMode(StrEnum):
    RC_MRF_BARE = "RC_MRF_BARE"
    STEEL_MRF = "STEEL_MRF"
    INFILLED_OTHER = "INFILLED_OTHER"
    USER_SPECIFIED = "USER_SPECIFIED"


class CalculationStepTrace(BaseModel):
    step: int
    clause: str
    title: str
    formula: str
    substituted_values: str
    result: float | str | None = None
    unit: str | None = None
    permissible_limit: str | None = None
    status: Literal["PASS", "FAIL", "REVIEW_REQUIRED", "INFO"]


# ---------------------------------------------------------------------------
# Request schemas (no silent defaults for engineering inputs!)
# ---------------------------------------------------------------------------


class Is456BeamCheckRequest(BaseModel):
    """Explicit user-supplied inputs for preliminary IS 456:2000 RC beam LSM check."""

    member_label: str = Field(min_length=1, max_length=120)
    b_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    overall_depth_mm: float = Field(gt=0, le=6000, allow_inf_nan=False)
    effective_cover_mm: float = Field(gt=0, le=500, allow_inf_nan=False)
    span_m: float = Field(gt=0, le=50, allow_inf_nan=False)
    support_condition: BeamSupportCondition
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[250, 415, 500, 550]
    factored_moment_knm: float = Field(ge=0, allow_inf_nan=False)
    factored_shear_kn: float = Field(ge=0, allow_inf_nan=False)
    provided_ast_mm2: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_effective_depth(self) -> Is456BeamCheckRequest:
        if self.effective_cover_mm >= self.overall_depth_mm:
            raise ValueError("effective_cover_mm must be strictly less than overall_depth_mm.")
        return self


class Is456ColumnCheckRequest(BaseModel):
    """Explicit user-supplied inputs for preliminary IS 456:2000 short axial column check."""

    member_label: str = Field(min_length=1, max_length=120)
    b_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    d_mm: float = Field(gt=0, le=5000, allow_inf_nan=False)
    unsupported_length_mm: float = Field(gt=0, le=30000, allow_inf_nan=False)
    effective_length_factor_k: float = Field(gt=0.3, le=3.0, allow_inf_nan=False)
    fck_mpa: float = Field(ge=20, le=80, allow_inf_nan=False)
    fy_mpa: Literal[250, 415, 500, 550]
    factored_axial_load_kn: float = Field(ge=0, allow_inf_nan=False)
    provided_asc_mm2: float = Field(gt=0, allow_inf_nan=False)
    bars_lapped_in_zone: bool = True
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_steel_area(self) -> Is456ColumnCheckRequest:
        ag = self.b_mm * self.d_mm
        if self.provided_asc_mm2 >= ag:
            raise ValueError("provided_asc_mm2 must be strictly less than gross concrete area b_mm * d_mm.")
        return self


class Is875LoadCombinationsRequest(BaseModel):
    """Unfactored user-supplied loads for IS 456 Table 18 / IS 875 limit state combinations."""

    load_label: str = Field(min_length=1, max_length=120)
    dead_load_value: float = Field(ge=0, allow_inf_nan=False)
    live_load_value: float = Field(ge=0, allow_inf_nan=False)
    wind_load_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    seismic_load_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=32)
    include_serviceability: bool = True
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @field_validator("unit")
    @classmethod
    def validate_unit_str(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("unit must not be empty.")
        return cleaned


class Is1893BaseShearRequest(BaseModel):
    """Explicit inputs for IS 1893 (Part 1):2016 equivalent static base shear check."""

    building_label: str = Field(min_length=1, max_length=120)
    seismic_zone: SeismicZone
    soil_type: SoilType
    importance_class: ImportanceClass
    structural_system: SeismicStructuralSystem
    building_height_m: float = Field(gt=0, le=300, allow_inf_nan=False)
    period_mode: PeriodFormulaMode
    base_dimension_d_m: float | None = Field(default=None, gt=0, le=500, allow_inf_nan=False)
    user_period_s: float | None = Field(default=None, gt=0, le=10, allow_inf_nan=False)
    seismic_weight_kn: float = Field(gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_period_inputs(self) -> Is1893BaseShearRequest:
        if self.period_mode == PeriodFormulaMode.INFILLED_OTHER and self.base_dimension_d_m is None:
            raise ValueError("base_dimension_d_m is required when period_mode is INFILLED_OTHER (0.09*h/sqrt(d)).")
        if self.period_mode == PeriodFormulaMode.USER_SPECIFIED and self.user_period_s is None:
            raise ValueError("user_period_s is required when period_mode is USER_SPECIFIED.")
        return self


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _build_env(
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
        method_version=IS_METHOD_VERSION,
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
            method_version=IS_METHOD_VERSION,
            inputs=inputs,
        ),
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        linked_element_ids=linked_element_ids,
        executed_by=executed_by,
    )


def _sa_over_g_is1893_2016(period_s: float, soil_type: SoilType) -> tuple[float, str]:
    """IS 1893 (Part 1):2016 Cl. 6.4.2 / Fig. 2 equivalent static spectrum (5% damping)."""
    t = period_s
    if t <= 0.10:
        return 1.0 + 15.0 * t, "1 + 15*T (0 <= T <= 0.10 s)"
    if soil_type == SoilType.TYPE_I_ROCK_HARD:
        if t <= 0.40:
            return 2.50, "2.50 (0.10 < T <= 0.40 s, Soil I)"
        if t <= 4.00:
            return 1.00 / t, "1.00 / T (0.40 < T <= 4.00 s, Soil I)"
        return 0.25, "0.25 (T > 4.00 s, verify site-specific spectrum)"
    if soil_type == SoilType.TYPE_II_MEDIUM:
        if t <= 0.55:
            return 2.50, "2.50 (0.10 < T <= 0.55 s, Soil II)"
        if t <= 4.00:
            return 1.36 / t, "1.36 / T (0.55 < T <= 4.00 s, Soil II)"
        return 0.34, "0.34 (T > 4.00 s, verify site-specific spectrum)"
    # Soil Type III (Soft)
    if t <= 0.67:
        return 2.50, "2.50 (0.10 < T <= 0.67 s, Soil III)"
    if t <= 4.00:
        return 1.67 / t, "1.67 / T (0.67 < T <= 4.00 s, Soil III)"
    return 0.4175, "0.4175 (T > 4.00 s, verify site-specific spectrum)"


# ---------------------------------------------------------------------------
# 1. IS 456:2000 RC Beam Preliminary Check (LSM)
# ---------------------------------------------------------------------------


def compute_is456_beam_lsm_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456BeamCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Run transparent IS 456:2000 (Am. 1–6) singly reinforced rectangular beam LSM check."""
    b = payload.b_mm
    overall_d = payload.overall_depth_mm
    d = overall_d - payload.effective_cover_mm
    fck = payload.fck_mpa
    fy = float(payload.fy_mpa)
    mu_knm = payload.factored_moment_knm
    vu_kn = payload.factored_shear_kn
    mu_nmm = mu_knm * 1e6
    vu_n = vu_kn * 1e3

    warnings: list[WarningItem] = []
    steps: list[CalculationStepTrace] = []
    step_no = 1

    # Step 1: Material properties (Cl. 6.2.2, 6.2.3.1, 36.4.2)
    ec_mpa = 5000.0 * math.sqrt(fck)
    fcr_mpa = 0.7 * math.sqrt(fck)
    steps.append(
        CalculationStepTrace(
            step=step_no,
            clause="IS 456:2000 Cl. 6.2.3.1 / Cl. 6.2.2 / Cl. 36.4.2",
            title="Concrete elastic modulus, flexural tensile strength & partial safety factors",
            formula="E_c = 5000*sqrt(f_ck); f_cr = 0.7*sqrt(f_ck); gamma_m,c = 1.5, gamma_m,s = 1.15",
            substituted_values=f"E_c = 5000*sqrt({fck:.1f}); f_cr = 0.7*sqrt({fck:.1f})",
            result=round(ec_mpa, 2),
            unit="MPa (N/mm²)",
            permissible_limit="γ_m concrete=1.50, steel=1.15",
            status="INFO",
        )
    )
    step_no += 1

    # Step 2: Limiting neutral axis depth & moment capacity (Cl. 38.1, Annex G)
    xu_max_ratio = 700.0 / (1100.0 + 0.87 * fy)
    xu_max_mm = xu_max_ratio * d
    mu_lim_nmm = 0.36 * fck * b * xu_max_mm * (d - 0.42 * xu_max_mm)
    mu_lim_knm = mu_lim_nmm / 1e6
    flexure_singly_ok = mu_knm <= mu_lim_knm + 1e-9

    steps.append(
        CalculationStepTrace(
            step=step_no,
            clause="IS 456:2000 Cl. 38.1 & Annex G",
            title="Limiting neutral axis & singly reinforced moment capacity (M_u,lim)",
            formula="x_u,max/d = 700/(1100+0.87*f_y); M_u,lim = 0.36*f_ck*b*x_u,max*(d - 0.42*x_u,max)",
            substituted_values=(
                f"x_u,max/d = 700/(1100+0.87*{fy:.0f}) = {xu_max_ratio:.4f}; "
                f"x_u,max = {xu_max_mm:.2f} mm; "
                f"M_u,lim = 0.36*{fck:.1f}*{b:.1f}*{xu_max_mm:.2f}*({d:.1f}-0.42*{xu_max_mm:.2f})/1e6"
            ),
            result=round(mu_lim_knm, 3),
            unit="kN·m",
            permissible_limit=f"M_u = {mu_knm:.3f} kN·m <= M_u,lim",
            status="PASS" if flexure_singly_ok else "FAIL",
        )
    )
    step_no += 1

    # Step 3: Required tension steel Ast_req
    ast_req_mm2: float | None = None
    discriminant = 1.0 - (4.6 * mu_nmm) / (fck * b * d * d)
    if flexure_singly_ok and discriminant >= 0.0:
        if mu_nmm == 0.0:
            ast_req_mm2 = 0.0
        else:
            ast_req_mm2 = (0.5 * fck / fy) * (1.0 - math.sqrt(discriminant)) * b * d
        steps.append(
            CalculationStepTrace(
                step=step_no,
                clause="IS 456:2000 Annex G.1.1(b)",
                title="Required singly reinforced tension steel (A_st,req)",
                formula="A_st,req = (0.5*f_ck/f_y) * (1 - sqrt(1 - 4.6*M_u/(f_ck*b*d²))) * b * d",
                substituted_values=(
                    f"(0.5*{fck:.1f}/{fy:.0f})*(1-sqrt(1-4.6*{mu_nmm:.0f}/({fck:.1f}*{b:.1f}*{d:.1f}²)))*{b:.1f}*{d:.1f}"
                ),
                result=round(ast_req_mm2, 2),
                unit="mm²",
                permissible_limit="Singly reinforced under-reinforced section",
                status="PASS",
            )
        )
    else:
        warnings.append(
            WarningItem(
                code="DOUBLY_REINFORCED_OR_RESIZE_REQUIRED",
                message=(
                    f"Factored moment M_u = {mu_knm:.2f} kN·m exceeds singly reinforced capacity "
                    f"M_u,lim = {mu_lim_knm:.2f} kN·m. Increase section depth/width or design as doubly reinforced."
                ),
            )
        )
        steps.append(
            CalculationStepTrace(
                step=step_no,
                clause="IS 456:2000 Annex G.1.2",
                title="Required tension steel — singly reinforced limit exceeded",
                formula="M_u > M_u,lim => doubly reinforced design or larger cross-section required",
                substituted_values=f"M_u={mu_knm:.3f} kN·m > M_u,lim={mu_lim_knm:.3f} kN·m",
                result="REQUIRES_DOUBLY_REINFORCED_OR_RESIZE",
                unit=None,
                permissible_limit=f"<= {mu_lim_knm:.3f} kN·m",
                status="FAIL",
            )
        )
    step_no += 1

    # Step 4: Minimum & maximum tension reinforcement (Cl. 26.5.1.1)
    ast_min_mm2 = (0.85 * b * d) / fy
    ast_max_mm2 = 0.04 * b * overall_d
    effective_ast = payload.provided_ast_mm2 if payload.provided_ast_mm2 is not None else (
        max(ast_req_mm2, ast_min_mm2) if ast_req_mm2 is not None else None
    )
    steel_limits_status: Literal["PASS", "FAIL", "REVIEW_REQUIRED"] = "REVIEW_REQUIRED"
    if effective_ast is not None:
        if payload.provided_ast_mm2 is not None:
            if ast_req_mm2 is not None and payload.provided_ast_mm2 < ast_req_mm2:
                steel_limits_status = "FAIL"
                warnings.append(
                    WarningItem(
                        code="PROVIDED_AST_BELOW_REQUIRED",
                        message=f"Provided A_st ({payload.provided_ast_mm2:.1f} mm²) < required A_st ({ast_req_mm2:.1f} mm²).",
                    )
                )
            elif payload.provided_ast_mm2 < ast_min_mm2 or payload.provided_ast_mm2 > ast_max_mm2:
                steel_limits_status = "FAIL"
                warnings.append(
                    WarningItem(
                        code="AST_LIMIT_VIOLATED",
                        message=(
                            f"Provided A_st ({payload.provided_ast_mm2:.1f} mm²) outside IS 456 Cl. 26.5.1.1 "
                            f"bounds [{ast_min_mm2:.1f}, {ast_max_mm2:.1f}] mm²."
                        ),
                    )
                )
            else:
                steel_limits_status = "PASS"
        elif ast_req_mm2 is not None:
            steel_limits_status = "PASS" if effective_ast <= ast_max_mm2 else "FAIL"

    steps.append(
        CalculationStepTrace(
            step=step_no,
            clause="IS 456:2000 Cl. 26.5.1.1",
            title="Minimum and maximum longitudinal tension reinforcement",
            formula="A_st,min = 0.85*b*d/f_y ; A_st,max = 0.04*b*D",
            substituted_values=(
                f"A_st,min = 0.85*{b:.1f}*{d:.1f}/{fy:.0f} = {ast_min_mm2:.2f} mm²; "
                f"A_st,max = 0.04*{b:.1f}*{overall_d:.1f} = {ast_max_mm2:.2f} mm²"
            ),
            result=round(effective_ast, 2) if effective_ast is not None else None,
            unit="mm²",
            permissible_limit=f"[{ast_min_mm2:.2f}, {ast_max_mm2:.2f}] mm²",
            status=steel_limits_status,
        )
    )
    step_no += 1

    # Step 5: Shear check (Cl. 40.1, Table 19, Table 20)
    tau_v_mpa = vu_n / (b * d)
    tau_c_max_mpa, grade_band_max = compute_is456_tau_c_max(fck)
    tau_c_mpa: float | None = None
    pt_percent: float | None = None
    if effective_ast is not None and effective_ast > 0:
        pt_percent = (100.0 * effective_ast) / (b * d)
        tau_c_mpa, grade_band_tc, pt_clamped = compute_is456_tau_c(fck, pt_percent)
        if pt_clamped:
            warnings.append(
                WarningItem(
                    code="PT_ABOVE_TABLE_19_MAX",
                    message=f"p_t = {pt_percent:.2f}% exceeds 3.00%; Table 19 value clamped to 3.00% band ({grade_band_tc}).",
                )
            )

    if tau_v_mpa > tau_c_max_mpa:
        shear_status: Literal["PASS", "FAIL", "REVIEW_REQUIRED"] = "FAIL"
        shear_note = "FAIL — tau_v > tau_c,max; enlarge beam section."
        warnings.append(WarningItem(code="SHEAR_EXCEEDS_TAU_C_MAX", message=shear_note))
    elif tau_c_mpa is None:
        shear_status = "REVIEW_REQUIRED"
        shear_note = "tau_v <= tau_c,max; supply provided A_st to evaluate Table 19 tau_c."
    elif tau_v_mpa <= tau_c_mpa:
        shear_status = "PASS"
        shear_note = "Nominal minimum shear stirrups per IS 456 Cl. 26.5.1.6 still required."
    else:
        shear_status = "REVIEW_REQUIRED"
        shear_note = (
            f"tau_c ({tau_c_mpa:.3f}) < tau_v ({tau_v_mpa:.3f}) <= tau_c,max ({tau_c_max_mpa:.2f}): "
            "Shear reinforcement design per IS 456 Cl. 40.4 is REQUIRED (not automated)."
        )
        warnings.append(WarningItem(code="SHEAR_REINFORCEMENT_REQUIRED", message=shear_note))

    steps.append(
        CalculationStepTrace(
            step=step_no,
            clause="IS 456:2000 Cl. 40.1, Table 19 & Table 20",
            title="Nominal shear stress check (tau_v vs tau_c & tau_c,max)",
            formula="tau_v = V_u / (b * d) <= tau_c,max (Table 20); compare vs tau_c (Table 19)",
            substituted_values=(
                f"tau_v = {vu_n:.0f}/({b:.1f}*{d:.1f}) = {tau_v_mpa:.4f} MPa; "
                f"tau_c,max ({grade_band_max}) = {tau_c_max_mpa:.2f} MPa"
                + (f"; p_t = {pt_percent:.3f}% => tau_c = {tau_c_mpa:.3f} MPa" if tau_c_mpa is not None and pt_percent is not None else "")
            ),
            result=round(tau_v_mpa, 4),
            unit="MPa (N/mm²)",
            permissible_limit=f"<= {tau_c_max_mpa:.2f} MPa (Table 20)",
            status=shear_status,
        )
    )
    step_no += 1

    # Step 6: Preliminary basic span/effective-depth ratio (Cl. 23.2.1)
    basic_ld_map = {
        BeamSupportCondition.CANTILEVER: 7.0,
        BeamSupportCondition.SIMPLY_SUPPORTED: 20.0,
        BeamSupportCondition.CONTINUOUS: 26.0,
    }
    base_ld = basic_ld_map[payload.support_condition]
    allowable_ld = (
        base_ld * (10.0 / payload.span_m)
        if payload.span_m > 10.0 and payload.support_condition != BeamSupportCondition.CANTILEVER
        else base_ld
    )
    actual_ld = (payload.span_m * 1000.0) / d
    ld_ok = actual_ld <= allowable_ld
    if not ld_ok:
        warnings.append(
            WarningItem(
                code="SPAN_DEPTH_EXCEEDS_BASIC_LIMIT",
                message=(
                    f"Actual L/d ({actual_ld:.2f}) exceeds basic IS 456 Cl. 23.2.1 limit ({allowable_ld:.2f}). "
                    "Increase depth or verify with full modification factors (Fig. 4 & 5) and deflection analysis."
                ),
            )
        )
    steps.append(
        CalculationStepTrace(
            step=step_no,
            clause="IS 456:2000 Cl. 23.2.1",
            title="Preliminary deflection control — basic span/effective-depth ratio (L/d)",
            formula="actual L/d = (span_m * 1000) / d <= basic limit (scaled by 10/span if span > 10 m)",
            substituted_values=f"L/d = ({payload.span_m:.3f}*1000)/{d:.1f} = {actual_ld:.2f} vs basic {allowable_ld:.2f}",
            result=round(actual_ld, 2),
            unit="ratio",
            permissible_limit=f"<= {allowable_ld:.2f} (before Fig. 4/5 modifiers)",
            status="PASS" if ld_ok else "REVIEW_REQUIRED",
        )
    )

    overall_status = (
        "FAIL"
        if (not flexure_singly_ok or shear_status == "FAIL" or steel_limits_status == "FAIL")
        else ("ENGINEER_REVIEW_REQUIRED" if (shear_status != "PASS" or not ld_ok or payload.provided_ast_mm2 is None) else "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED")
    )

    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message=(
                "Preliminary IS 456:2000 check only. Shear stirrup spacing, anchorage/development length, "
                "crack width, torsion, flanged-beam action, and IS 13920 ductile detailing are NOT checked."
            ),
        )
    )

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("b_mm", b, "mm"),
            ("overall_depth_mm", overall_d, "mm"),
            ("effective_cover_mm", payload.effective_cover_mm, "mm"),
            ("effective_depth_mm", d, "mm"),
            ("span_m", payload.span_m, "m"),
            ("support_condition", payload.support_condition.value, None),
            ("fck_mpa", fck, "MPa"),
            ("fy_mpa", fy, "MPa"),
            ("factored_moment_knm", mu_knm, "kN·m"),
            ("factored_shear_kn", vu_kn, "kN"),
            ("provided_ast_mm2", payload.provided_ast_mm2, "mm²"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value=overall_status),
        "ec_mpa": OutputValue(value=round(ec_mpa, 2), unit="MPa", formula_note="IS 456:2000 Cl. 6.2.3.1"),
        "fcr_mpa": OutputValue(value=round(fcr_mpa, 3), unit="MPa", formula_note="IS 456:2000 Cl. 6.2.2"),
        "xu_max_over_d": OutputValue(value=round(xu_max_ratio, 4), unit="ratio", formula_note="IS 456:2000 Cl. 38.1"),
        "mu_lim_knm": OutputValue(value=round(mu_lim_knm, 3), unit="kN·m", formula_note="IS 456:2000 Annex G"),
        "ast_required_mm2": OutputValue(
            value=round(ast_req_mm2, 2) if ast_req_mm2 is not None else None,
            unit="mm²",
            formula_note="IS 456:2000 Annex G.1.1(b)",
        ),
        "ast_min_mm2": OutputValue(value=round(ast_min_mm2, 2), unit="mm²", formula_note="IS 456:2000 Cl. 26.5.1.1"),
        "ast_max_mm2": OutputValue(value=round(ast_max_mm2, 2), unit="mm²", formula_note="IS 456:2000 Cl. 26.5.1.1"),
        "tau_v_mpa": OutputValue(value=round(tau_v_mpa, 4), unit="MPa", formula_note="IS 456:2000 Cl. 40.1"),
        "tau_c_mpa": OutputValue(
            value=round(tau_c_mpa, 3) if tau_c_mpa is not None else None,
            unit="MPa",
            formula_note="IS 456:2000 Table 19",
        ),
        "tau_c_max_mpa": OutputValue(value=tau_c_max_mpa, unit="MPa", formula_note="IS 456:2000 Table 20"),
        "shear_status_note": OutputValue(value=shear_note),
        "actual_l_over_d": OutputValue(value=round(actual_ld, 2), unit="ratio", formula_note="IS 456:2000 Cl. 23.2.1"),
        "basic_allowable_l_over_d": OutputValue(value=round(allowable_ld, 2), unit="ratio"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_rc_beam_lsm_check",
        standard_ref="IS 456:2000 (Am. 1-6) Cl. 6.2.2, 6.2.3.1, 23.2.1, 26.5.1.1, 36.4.2, 38.1, Annex G, Cl. 40 (Tables 19 & 20)",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Rectangular uniform-depth reinforced concrete beam under limit state of collapse.",
            "Plane sections remain plane; maximum compressive strain in concrete = 0.0035 (Cl. 38.1).",
            "Partial safety factors: gamma_m concrete = 1.50, steel = 1.15 (Cl. 36.4.2).",
            "Applied M_u and V_u are already factored design demands supplied by the user.",
        ],
        limitations=[
            "Preliminary singly reinforced rectangular check only — doubly reinforced design, flanged (T/L) sections, torsion, stirrup spacing (Cl. 40.4), development length, crack width, and IS 13920:2016 ductile detailing are NOT checked.",
            "Basic L/d ratio does not apply steel modification factors (Fig. 4 & 5); verify deflection explicitly.",
            "Safety-critical output requires review and approval by a licensed structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 2. IS 456:2000 Short Axially Loaded RC Column Check (Cl. 39.3 & 25.4)
# ---------------------------------------------------------------------------


def compute_is456_short_column_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is456ColumnCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Run transparent IS 456:2000 Cl. 39.3 / 25.4 / 26.5.3.1 short axial column check."""
    b = payload.b_mm
    depth_d = payload.d_mm
    lu = payload.unsupported_length_mm
    k = payload.effective_length_factor_k
    leff = k * lu
    fck = payload.fck_mpa
    fy = float(payload.fy_mpa)
    pu_kn = payload.factored_axial_load_kn
    asc = payload.provided_asc_mm2
    ag = b * depth_d
    ac = ag - asc

    warnings: list[WarningItem] = []
    steps: list[CalculationStepTrace] = []

    # Step 1: Slenderness check (Cl. 25.1.2)
    slend_d = leff / depth_d
    slend_b = leff / b
    is_short = max(slend_d, slend_b) <= 12.0
    if not is_short:
        warnings.append(
            WarningItem(
                code="SLENDER_COLUMN_CL39_3_NOT_APPLICABLE",
                message=(
                    f"Effective slenderness max(l_eff/D={slend_d:.2f}, l_eff/b={slend_b:.2f}) > 12. "
                    "Column is slender; IS 456 Cl. 39.3 short column formula is NOT valid."
                ),
            )
        )
    steps.append(
        CalculationStepTrace(
            step=1,
            clause="IS 456:2000 Cl. 25.1.2",
            title="Slenderness ratio check (short vs slender column)",
            formula="l_eff = k * l_u ; short if l_eff/D <= 12 and l_eff/b <= 12",
            substituted_values=f"l_eff = {k:.2f}*{lu:.0f} = {leff:.0f} mm; l_eff/D={slend_d:.2f}, l_eff/b={slend_b:.2f}",
            result=round(max(slend_d, slend_b), 2),
            unit="ratio",
            permissible_limit="<= 12.0 for short column",
            status="PASS" if is_short else "FAIL",
        )
    )

    # Step 2: Minimum eccentricity check (Cl. 25.4)
    emin_d = max(lu / 500.0 + depth_d / 30.0, 20.0)
    emin_b = max(lu / 500.0 + b / 30.0, 20.0)
    emin_ok = (emin_d <= 0.05 * depth_d) and (emin_b <= 0.05 * b)
    if not emin_ok:
        warnings.append(
            WarningItem(
                code="MINIMUM_ECCENTRICITY_EXCEEDS_005D",
                message=(
                    f"e_min ({emin_d:.1f} mm vs 0.05D={0.05*depth_d:.1f} mm; {emin_b:.1f} mm vs 0.05b={0.05*b:.1f} mm) "
                    "exceeds 0.05 lateral dimension. Design with P-M interaction curves (not Cl. 39.3)."
                ),
            )
        )
    steps.append(
        CalculationStepTrace(
            step=2,
            clause="IS 456:2000 Cl. 25.4 & Cl. 39.3",
            title="Minimum eccentricity check (e_min <= 0.05 lateral dimension)",
            formula="e_min = max(l_u/500 + dim/30, 20 mm) <= 0.05 * dim",
            substituted_values=(
                f"e_min,D={emin_d:.2f} mm (limit {0.05*depth_d:.2f}); e_min,b={emin_b:.2f} mm (limit {0.05*b:.2f})"
            ),
            result=round(max(emin_d, emin_b), 2),
            unit="mm",
            permissible_limit=f"<= {min(0.05*depth_d, 0.05*b):.2f} mm (governing axis)",
            status="PASS" if emin_ok else "FAIL",
        )
    )

    # Step 3: Longitudinal steel percentage (Cl. 26.5.3.1)
    psc_pct = (100.0 * asc) / ag
    max_pct = 4.0 if payload.bars_lapped_in_zone else 6.0
    steel_ok = 0.8 <= psc_pct <= max_pct
    if not steel_ok:
        warnings.append(
            WarningItem(
                code="COLUMN_STEEL_LIMIT_VIOLATED",
                message=f"Longitudinal steel p_sc = {psc_pct:.2f}% outside [0.8%, {max_pct:.1f}%] (Cl. 26.5.3.1).",
            )
        )
    steps.append(
        CalculationStepTrace(
            step=3,
            clause="IS 456:2000 Cl. 26.5.3.1",
            title="Longitudinal steel reinforcement percentage (p_sc)",
            formula="p_sc = 100 * A_sc / (b * D)",
            substituted_values=f"100 * {asc:.1f} / ({b:.1f} * {depth_d:.1f}) = {psc_pct:.3f}%",
            result=round(psc_pct, 3),
            unit="%",
            permissible_limit=f"0.8% <= p_sc <= {max_pct:.1f}% ({'lapped' if payload.bars_lapped_in_zone else 'unlapped'})",
            status="PASS" if steel_ok else "FAIL",
        )
    )

    # Step 4: Axial capacity (Cl. 39.3)
    pu_cap_n = 0.4 * fck * ac + 0.67 * fy * asc
    pu_cap_kn = pu_cap_n / 1000.0
    axial_applicable = is_short and emin_ok
    axial_pass = axial_applicable and (pu_kn <= pu_cap_kn)
    if axial_applicable and not axial_pass:
        warnings.append(
            WarningItem(
                code="AXIAL_CAPACITY_EXCEEDED",
                message=f"Factored axial demand P_u ({pu_kn:.2f} kN) exceeds capacity ({pu_cap_kn:.2f} kN).",
            )
        )
    steps.append(
        CalculationStepTrace(
            step=4,
            clause="IS 456:2000 Cl. 39.3",
            title="Short axial load capacity (P_u,cap)",
            formula="P_u,cap = (0.4 * f_ck * A_c + 0.67 * f_y * A_sc) / 1000",
            substituted_values=f"(0.4*{fck:.1f}*{ac:.1f} + 0.67*{fy:.0f}*{asc:.1f})/1000 = {pu_cap_kn:.2f} kN",
            result=round(pu_cap_kn, 2),
            unit="kN",
            permissible_limit=f"P_u,demand = {pu_kn:.2f} kN <= P_u,cap",
            status="PASS" if axial_pass else "FAIL",
        )
    )

    overall_status = (
        "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"
        if (is_short and emin_ok and steel_ok and axial_pass)
        else "FAIL"
    )
    warnings.append(
        WarningItem(
            code="MANDATORY_ENGINEER_REVIEW",
            message=(
                "Cl. 39.3 applies ONLY to short axially loaded columns with e_min <= 0.05*D. "
                "Combined bending moments (P-M/biaxial), tie spacing, and IS 13920 ductile detailing are NOT checked."
            ),
        )
    )

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("member_label", payload.member_label, None),
            ("b_mm", b, "mm"),
            ("d_mm", depth_d, "mm"),
            ("unsupported_length_mm", lu, "mm"),
            ("effective_length_factor_k", k, "ratio"),
            ("fck_mpa", fck, "MPa"),
            ("fy_mpa", fy, "MPa"),
            ("factored_axial_load_kn", pu_kn, "kN"),
            ("provided_asc_mm2", asc, "mm²"),
            ("bars_lapped_in_zone", payload.bars_lapped_in_zone, None),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value=overall_status),
        "gross_area_mm2": OutputValue(value=round(ag, 2), unit="mm²"),
        "net_concrete_area_mm2": OutputValue(value=round(ac, 2), unit="mm²"),
        "is_short_column": OutputValue(value=is_short),
        "e_min_d_mm": OutputValue(value=round(emin_d, 2), unit="mm", formula_note="IS 456:2000 Cl. 25.4"),
        "e_min_b_mm": OutputValue(value=round(emin_b, 2), unit="mm", formula_note="IS 456:2000 Cl. 25.4"),
        "steel_percentage": OutputValue(value=round(psc_pct, 3), unit="%", formula_note="IS 456:2000 Cl. 26.5.3.1"),
        "pu_capacity_kn": OutputValue(value=round(pu_cap_kn, 2), unit="kN", formula_note="IS 456:2000 Cl. 39.3"),
        "utilization_ratio": OutputValue(
            value=round(pu_kn / pu_cap_kn, 4) if pu_cap_kn > 0 else None,
            unit="ratio",
        ),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_short_column_axial_check",
        standard_ref="IS 456:2000 (Am. 1-6) Cl. 25.1.2, Cl. 25.4, Cl. 26.5.3.1, Cl. 39.3",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Short rectangular reinforced concrete column subjected to axial compression without applied bending moments.",
            "User-supplied effective length factor k reflects actual end restraint conditions per IS 456 Annex E.",
        ],
        limitations=[
            "Does NOT evaluate uniaxial/biaxial bending (SP 16 interaction curves), slender column additional moments, transverse ties, or IS 13920:2016 seismic detailing.",
            "Safety-critical output requires review and approval by a licensed structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 3. IS 456 Table 18 / IS 875 Limit State Load Combinations Generator
# ---------------------------------------------------------------------------


def compute_is875_load_combinations(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is875LoadCombinationsRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Apply IS 456:2000 Cl. 36.4.1 / Table 18 partial safety factors to user-supplied unfactored loads."""
    # Validate unit via Pint by performing identity conversion check
    unit_clean = payload.unit
    _ = convert_quantity(1.0, unit_clean, unit_clean)

    dl = payload.dead_load_value
    ll = payload.live_load_value
    wl = payload.wind_load_value
    el = payload.seismic_load_value

    results: list[dict[str, object]] = []
    warnings: list[WarningItem] = []

    if wl is None:
        warnings.append(
            WarningItem(code="WIND_LOAD_NOT_SUPPLIED", message="Wind load (WL) omitted; WL combinations skipped (not assumed 0).")
        )
    if el is None:
        warnings.append(
            WarningItem(code="SEISMIC_LOAD_NOT_SUPPLIED", message="Seismic load (EL) omitted; EL combinations skipped (not assumed 0).")
        )

    for combo in IS456_LOAD_COMBINATIONS_TABLE_18:
        if combo["limit_state"] == "LIMIT_STATE_OF_SERVICEABILITY" and not payload.include_serviceability:
            continue
        f_dl = float(combo["dl_factor"])
        f_ll = float(combo["ll_factor"])
        f_wl = float(combo["wl_factor"])
        f_el = float(combo["el_factor"])
        if f_wl != 0.0 and wl is None:
            continue
        if f_el != 0.0 and el is None:
            continue
        val = f_dl * dl + f_ll * ll + f_wl * (wl or 0.0) + f_el * (el or 0.0)
        results.append(
            {
                "id": combo["id"],
                "limit_state": combo["limit_state"],
                "label": combo["label"],
                "clause": combo["clause"],
                "factors": {"DL": f_dl, "LL": f_ll, "WL": f_wl, "EL": f_el},
                "combined_value": round(val, 4),
                "unit": unit_clean,
                "note": combo["note"],
            }
        )

    uls_vals = [float(r["combined_value"]) for r in results if r["limit_state"] == "LIMIT_STATE_OF_COLLAPSE"]
    max_uls = max(uls_vals) if uls_vals else None
    min_uls = min(uls_vals) if uls_vals else None

    inputs = {
        "load_label": InputValue(value=payload.load_label, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "dead_load": InputValue(value=dl, unit=unit_clean, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "live_load": InputValue(value=ll, unit=unit_clean, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "wind_load": InputValue(value=wl, unit=unit_clean if wl is not None else None, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "seismic_load": InputValue(value=el, unit=unit_clean if el is not None else None, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
    }
    outputs = {
        "combinations": OutputValue(value=results, unit=unit_clean, formula_note="IS 456:2000 Cl. 36.4.1 / Table 18"),
        "combination_count": OutputValue(value=len(results)),
        "governing_uls_max": OutputValue(value=round(max_uls, 4) if max_uls is not None else None, unit=unit_clean),
        "governing_uls_min": OutputValue(value=round(min_uls, 4) if min_uls is not None else None, unit=unit_clean),
    }

    return _build_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is456_is875_load_combinations",
        standard_ref="IS 456:2000 (Am. 1-6) Cl. 36.4.1 Table 18 / IS 875 series",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "All supplied unfactored loads are expressed in the same physical unit and sign convention.",
            "Wind (WL) and Earthquake (EL) are not assumed to act simultaneously.",
        ],
        limitations=[
            "Scalar algebraic combinations only; directional 3D vector/pattern loading requires structural analysis software.",
            "Verify live-load reduction and special seismic combinations (e.g. IS 1893 vertical component) separately.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 4. IS 1893 (Part 1):2016 Equivalent Static Base Shear Check
# ---------------------------------------------------------------------------


def compute_is1893_base_shear(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is1893BaseShearRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Compute equivalent static seismic base shear V_B per IS 1893 (Part 1):2016."""
    z = IS1893_ZONE_FACTORS_TABLE_3[payload.seismic_zone.value]
    i_factor = IS1893_IMPORTANCE_FACTORS_TABLE_8[payload.importance_class.value]
    r_factor = IS1893_RESPONSE_REDUCTION_TABLE_9[payload.structural_system.value]
    h = payload.building_height_m
    w = payload.seismic_weight_kn

    warnings: list[WarningItem] = [
        WarningItem(
            code="IS1893_2025_WITHDRAWN_NOTICE",
            message=(
                "IS 1893 (Part 1):2025 (7th Revision) was WITHDRAWN by BIS via gazette notification. "
                "This calculation uses active IS 1893 (Part 1):2016."
            ),
        )
    ]

    system_zone_ok = True
    if payload.structural_system == SeismicStructuralSystem.RC_OMRF and payload.seismic_zone != SeismicZone.II:
        system_zone_ok = False
        warnings.append(
            WarningItem(
                code="OMRF_NOT_PERMITTED_ABOVE_ZONE_II",
                message=(
                    f"IS 1893 (Part 1):2016 restricts RC Ordinary Moment Resisting Frames (OMRF, R=3.0) "
                    f"to Zone II. Selected zone is Zone {payload.seismic_zone.value}."
                ),
            )
        )
    if payload.structural_system == SeismicStructuralSystem.RC_SMRF:
        warnings.append(
            WarningItem(
                code="IS13920_DETAILING_MANDATORY",
                message="RC SMRF (R=5.0) requires ductile design and detailing per IS 13920:2016 (Am. 1 & 2).",
            )
        )

    # Approximate fundamental natural period Ta (Cl. 7.6.2)
    if payload.period_mode == PeriodFormulaMode.RC_MRF_BARE:
        ta_s = 0.075 * (h ** 0.75)
        ta_formula = "0.075 * h^0.75 (Cl. 7.6.2(a))"
        ta_sub = f"0.075 * {h:.2f}^0.75 = {ta_s:.4f} s"
    elif payload.period_mode == PeriodFormulaMode.STEEL_MRF:
        ta_s = 0.080 * (h ** 0.75)
        ta_formula = "0.080 * h^0.75 (Cl. 7.6.2(b))"
        ta_sub = f"0.080 * {h:.2f}^0.75 = {ta_s:.4f} s"
    elif payload.period_mode == PeriodFormulaMode.INFILLED_OTHER:
        d_m = float(payload.base_dimension_d_m)
        ta_s = (0.09 * h) / math.sqrt(d_m)
        ta_formula = "0.09 * h / sqrt(d) (Cl. 7.6.2(c))"
        ta_sub = f"0.09 * {h:.2f} / sqrt({d_m:.2f}) = {ta_s:.4f} s"
    else:
        ta_s = float(payload.user_period_s)
        ta_formula = "User-specified fundamental period"
        ta_sub = f"T_a = {ta_s:.4f} s"

    sa_g, sa_branch = _sa_over_g_is1893_2016(ta_s, payload.soil_type)
    ah = (z / 2.0) * (i_factor / r_factor) * sa_g
    vb_kn = ah * w

    steps = [
        CalculationStepTrace(
            step=1,
            clause="IS 1893 (Part 1):2016 Table 3, Table 8, Table 9",
            title="Seismic zone factor (Z), importance factor (I), and response reduction factor (R)",
            formula="Table lookups for selected Zone, Importance Class, and Structural System",
            substituted_values=f"Z={z:.2f} (Zone {payload.seismic_zone.value}), I={i_factor:.1f}, R={r_factor:.1f}",
            result=f"Z={z:.2f}, I={i_factor:.1f}, R={r_factor:.1f}",
            status="PASS" if system_zone_ok else "FAIL",
        ),
        CalculationStepTrace(
            step=2,
            clause="IS 1893 (Part 1):2016 Cl. 7.6.2",
            title="Approximate fundamental natural period (T_a)",
            formula=ta_formula,
            substituted_values=ta_sub,
            result=round(ta_s, 4),
            unit="s",
            status="INFO",
        ),
        CalculationStepTrace(
            step=3,
            clause="IS 1893 (Part 1):2016 Cl. 6.4.2 / Fig. 2",
            title="Average response acceleration coefficient (S_a/g) — 5% damping",
            formula=sa_branch,
            substituted_values=f"T={ta_s:.4f} s, Soil Type {payload.soil_type.value} => S_a/g = {sa_g:.4f}",
            result=round(sa_g, 4),
            unit="g-ratio",
            status="INFO",
        ),
        CalculationStepTrace(
            step=4,
            clause="IS 1893 (Part 1):2016 Cl. 6.4.2",
            title="Design horizontal seismic coefficient (A_h)",
            formula="A_h = (Z / 2) * (I / R) * (S_a / g)",
            substituted_values=f"({z:.2f}/2) * ({i_factor:.1f}/{r_factor:.1f}) * {sa_g:.4f} = {ah:.5f}",
            result=round(ah, 5),
            unit="ratio",
            status="INFO",
        ),
        CalculationStepTrace(
            step=5,
            clause="IS 1893 (Part 1):2016 Cl. 7.6.1",
            title="Design seismic base shear (V_B)",
            formula="V_B = A_h * W",
            substituted_values=f"{ah:.5f} * {w:.2f} kN = {vb_kn:.2f} kN",
            result=round(vb_kn, 2),
            unit="kN",
            status="PASS" if system_zone_ok else "FAIL",
        ),
    ]

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("building_label", payload.building_label, None),
            ("seismic_zone", payload.seismic_zone.value, None),
            ("soil_type", payload.soil_type.value, None),
            ("importance_class", payload.importance_class.value, None),
            ("structural_system", payload.structural_system.value, None),
            ("building_height_m", h, "m"),
            ("period_mode", payload.period_mode.value, None),
            ("base_dimension_d_m", payload.base_dimension_d_m, "m"),
            ("user_period_s", payload.user_period_s, "s"),
            ("seismic_weight_kn", w, "kN"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(
            value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if system_zone_ok else "FAIL_SYSTEM_NOT_PERMITTED_IN_ZONE"
        ),
        "zone_factor_z": OutputValue(value=z, formula_note="IS 1893 (Part 1):2016 Table 3"),
        "importance_factor_i": OutputValue(value=i_factor, formula_note="IS 1893 (Part 1):2016 Table 8"),
        "response_reduction_r": OutputValue(value=r_factor, formula_note="IS 1893 (Part 1):2016 Table 9"),
        "fundamental_period_ta_s": OutputValue(value=round(ta_s, 4), unit="s", formula_note="IS 1893 (Part 1):2016 Cl. 7.6.2"),
        "sa_over_g": OutputValue(value=round(sa_g, 4), formula_note="IS 1893 (Part 1):2016 Cl. 6.4.2 / Fig. 2"),
        "ah_coefficient": OutputValue(value=round(ah, 5), formula_note="IS 1893 (Part 1):2016 Cl. 6.4.2"),
        "base_shear_vb_kn": OutputValue(value=round(vb_kn, 2), unit="kN", formula_note="IS 1893 (Part 1):2016 Cl. 7.6.1"),
        "base_shear_percent_w": OutputValue(value=round(ah * 100.0, 3), unit="%"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }

    return _build_env(
        project_id=project_id,
        revision_id=revision_id,
        method_name="is1893_2016_equivalent_static_base_shear",
        standard_ref="IS 1893 (Part 1):2016 Cl. 6.4.2, Tables 3/8/9, Cl. 7.6.1, Cl. 7.6.2",
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Regular building eligible for the Equivalent Static Method under IS 1893 (Part 1):2016 with 5% damping.",
            "Seismic weight W supplied by user already includes full DL plus code-prescribed fraction of LL (Table 10).",
        ],
        limitations=[
            "Does NOT perform dynamic response spectrum / time-history analysis, lateral storey distribution (Q_i), torsion, soft-storey irregularity, vertical seismic forces, or drift checks.",
            "IS 1893 (Part 1):2025 was withdrawn by BIS; confirm latest BIS gazette notifications before issuing construction drawings.",
            "Safety-critical output requires review and approval by a licensed structural engineer.",
        ],
        warnings=warnings,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )
