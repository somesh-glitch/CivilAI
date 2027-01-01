"""IS 1498:1970 soil classification, IS 8009 elastic settlement, IS 2911 static pile capacity, and IS 1200-2:2025 deduction rules."""

from __future__ import annotations

import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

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


def _env(
    *,
    project_id: UUID,
    revision_id: UUID,
    module: ModuleName,
    method_name: str,
    standard_ref: str,
    inputs: dict[str, InputValue],
    outputs: dict[str, OutputValue],
    assumptions: list[str],
    limitations: list[str],
    warnings: list[WarningItem],
    is_safety_critical: bool,
    linked_element_ids: list[UUID],
    executed_by: UUID | None,
) -> CalculationEnvelope:
    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=module,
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
        is_safety_critical=is_safety_critical,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED if is_safety_critical else ValidationStatus.DRAFT_COMPUTED,
        linked_element_ids=linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 1. IS 1498:1970 — Soil Classification (Indian Standard Soil Classification)
# ---------------------------------------------------------------------------


class Is1498SoilClassRequest(BaseModel):
    sample_label: str = Field(min_length=1, max_length=120)
    passing_75um_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    gravel_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    sand_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    liquid_limit_ll_pct: float | None = Field(default=None, ge=0, le=250, allow_inf_nan=False)
    plastic_limit_pl_pct: float | None = Field(default=None, ge=0, le=150, allow_inf_nan=False)
    cu: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    cc: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False

    @model_validator(mode="after")
    def validate_sums(self) -> Is1498SoilClassRequest:
        total = self.gravel_pct + self.sand_pct + self.passing_75um_pct
        if abs(total - 100.0) > 2.0:
            raise ValueError(f"gravel_pct + sand_pct + passing_75um_pct must sum to ~100% (got {total:.1f}%).")
        return self


def compute_is1498_soil_classification(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is1498SoilClassRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    fines = payload.passing_75um_pct
    ll = payload.liquid_limit_ll_pct
    pl = payload.plastic_limit_pl_pct
    pi = (ll - pl) if (ll is not None and pl is not None) else None
    a_line = (0.73 * (ll - 20.0)) if ll is not None else None

    if fines > 50.0:
        if ll is None or pi is None or a_line is None:
            raise ValueError("liquid_limit_ll_pct and plastic_limit_pl_pct are required for fine-grained soils (>50% fines).")
        comp = "L" if ll < 35.0 else ("I" if ll <= 50.0 else "H")
        group = "C" if pi > a_line else "M"
        soil_symbol = f"{group}{comp}"
        desc = f"Fine-grained {'Clay' if group == 'C' else 'Silt'} ({'Low' if comp == 'L' else 'Intermediate' if comp == 'I' else 'High'} compressibility)"
    else:
        coarse_base = "G" if payload.gravel_pct >= payload.sand_pct else "S"
        if fines < 5.0:
            if payload.cu is not None and payload.cc is not None:
                well = (payload.cu >= (4.0 if coarse_base == "G" else 6.0)) and (1.0 <= payload.cc <= 3.0)
                soil_symbol = f"{coarse_base}{'W' if well else 'P'}"
                desc = f"{'Well-graded' if well else 'Poorly-graded'} {'Gravel' if coarse_base == 'G' else 'Sand'}"
            else:
                soil_symbol = f"{coarse_base}U"
                desc = "Coarse-grained soil (<5% fines); supply C_u & C_c to distinguish W vs P."
        elif fines > 12.0:
            if pi is not None and a_line is not None:
                soil_symbol = f"{coarse_base}{'C' if pi > a_line else 'M'}"
                desc = f"{'Clayey' if pi > a_line else 'Silty'} {'Gravel' if coarse_base == 'G' else 'Sand'}"
            else:
                soil_symbol = f"{coarse_base}?"
                desc = "Supply LL & PL to distinguish C vs M fines."
        else:
            soil_symbol = f"{coarse_base}W/{coarse_base}P-M/C"
            desc = "Borderline coarse-grained soil (5–12% fines); dual symbol requires both gradation and Atterberg limits."

    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("sample_label", payload.sample_label, None),
            ("gravel_pct", payload.gravel_pct, "%"),
            ("sand_pct", payload.sand_pct, "%"),
            ("passing_75um_pct", fines, "%"),
            ("liquid_limit_ll_pct", ll, "%"),
            ("plastic_limit_pl_pct", pl, "%"),
            ("cu", payload.cu, None),
            ("cc", payload.cc, None),
        ]
    }
    outputs = {
        "soil_symbol": OutputValue(value=soil_symbol),
        "description": OutputValue(value=desc),
        "plasticity_index_pi": OutputValue(value=round(pi, 2) if pi is not None else None, unit="%"),
        "a_line_pi": OutputValue(value=round(a_line, 2) if a_line is not None else None, unit="%"),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name="is1498_1970_soil_classification",
        standard_ref="IS 1498:1970 (Reaffirmed through 2021) Casagrande A-line & ISCS",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Sieve & Atterberg test inputs obtained from IS 2720 laboratory tests."],
        limitations=["Organic soil classification (OL/OI/OH/Pt) requires oven-dry LL ratio testing not automated here."],
        warnings=[WarningItem(code="LAB_REPORT_REQUIRED", message="Verify sample classification against certified IS 2720 lab report.")],
        is_safety_critical=False,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 2. IS 8009 (Part 1):1976 — Immediate Elastic Settlement
# ---------------------------------------------------------------------------


class Is8009SettlementRequest(BaseModel):
    footing_label: str = Field(min_length=1, max_length=120)
    net_pressure_q_kpa: float = Field(gt=0, allow_inf_nan=False)
    width_b_m: float = Field(gt=0, allow_inf_nan=False)
    poissons_ratio_mu: float = Field(ge=0.0, lt=0.5, allow_inf_nan=False)
    influence_factor_if: float = Field(gt=0, le=5.0, allow_inf_nan=False)
    elastic_modulus_es_kpa: float = Field(gt=0, allow_inf_nan=False)
    permissible_settlement_mm: float = Field(gt=0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is8009_elastic_settlement(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is8009SettlementRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    si_m = (payload.net_pressure_q_kpa * payload.width_b_m * (1.0 - payload.poissons_ratio_mu ** 2) * payload.influence_factor_if) / payload.elastic_modulus_es_kpa
    si_mm = si_m * 1000.0
    ok = si_mm <= payload.permissible_settlement_mm
    warnings = [
        WarningItem(
            code="CONSOLIDATION_SETTLEMENT_NOT_INCLUDED",
            message="Computes immediate elastic settlement ONLY; long-term primary/secondary consolidation settlement in clay requires separate oedometer analysis.",
        )
    ]
    steps = [
        CalculationStepTrace(
            step=1, clause="IS 8009 (Part 1):1976", title="Immediate elastic settlement (S_i)",
            formula="S_i = q * B * (1 - mu²) * I_f / E_s",
            substituted_values=f"{payload.net_pressure_q_kpa:.1f}*{payload.width_b_m:.2f}*(1-{payload.poissons_ratio_mu:.2f}²)*{payload.influence_factor_if:.2f}/{payload.elastic_modulus_es_kpa:.0f}*1000",
            result=round(si_mm, 2), unit="mm", permissible_limit=f"<= {payload.permissible_settlement_mm:.1f} mm",
            status="PASS" if ok else "FAIL",
        )
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("footing_label", payload.footing_label, None),
            ("net_pressure_q_kpa", payload.net_pressure_q_kpa, "kPa"),
            ("width_b_m", payload.width_b_m, "m"),
            ("poissons_ratio_mu", payload.poissons_ratio_mu, None),
            ("influence_factor_if", payload.influence_factor_if, None),
            ("elastic_modulus_es_kpa", payload.elastic_modulus_es_kpa, "kPa"),
            ("permissible_settlement_mm", payload.permissible_settlement_mm, "mm"),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED" if ok else "FAIL"),
        "immediate_settlement_mm": OutputValue(value=round(si_mm, 2), unit="mm"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name="is8009_part1_elastic_settlement",
        standard_ref="IS 8009 (Part 1):1976 Elastic Settlement",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Homogeneous isotropic elastic soil half-space with user-supplied E_s, mu, and I_f."],
        limitations=["Does not include rigidity/depth corrections or long-term consolidation settlement."],
        warnings=warnings,
        is_safety_critical=True,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 3. IS 2911 (Part 1/Sec 2):2010 — Static Axial Capacity of Single Pile (Cohesive)
# ---------------------------------------------------------------------------


class Is2911PileCapacityRequest(BaseModel):
    pile_label: str = Field(min_length=1, max_length=120)
    diameter_m: float = Field(gt=0, le=3.0, allow_inf_nan=False)
    embedded_length_m: float = Field(gt=0, le=80.0, allow_inf_nan=False)
    cu_tip_kpa: float = Field(ge=0, allow_inf_nan=False)
    cu_shaft_avg_kpa: float = Field(ge=0, allow_inf_nan=False)
    adhesion_factor_alpha: float = Field(gt=0, le=1.0, allow_inf_nan=False)
    factor_of_safety: float = Field(ge=2.0, le=5.0, allow_inf_nan=False)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is2911_pile_capacity(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is2911PileCapacityRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    ap = math.pi * (payload.diameter_m ** 2) / 4.0
    as_shaft = math.pi * payload.diameter_m * payload.embedded_length_m
    nc = 9.0
    q_end_kn = nc * payload.cu_tip_kpa * ap
    q_skin_kn = payload.adhesion_factor_alpha * payload.cu_shaft_avg_kpa * as_shaft
    qu_kn = q_end_kn + q_skin_kn
    q_safe_kn = qu_kn / payload.factor_of_safety

    warnings = [
        WarningItem(
            code="PILE_LOAD_TEST_MANDATORY",
            message="Static estimates per IS 2911 (Part 1/Sec 2):2010 must be verified by initial & routine pile load tests per IS 2911 (Part 4):2013.",
        )
    ]
    steps = [
        CalculationStepTrace(
            step=1, clause="IS 2911 (Part 1/Sec 2):2010 Annex B", title="Ultimate static pile capacity (cohesive soil)",
            formula="Q_u = N_c*c_p*A_p + alpha*c_bar*A_s (N_c = 9.0)",
            substituted_values=f"Q_end={q_end_kn:.1f} kN + Q_skin={q_skin_kn:.1f} kN = {qu_kn:.1f} kN; Q_safe={q_safe_kn:.1f} kN",
            result=round(q_safe_kn, 1), unit="kN", status="REVIEW_REQUIRED",
        )
    ]
    inputs = {
        k: InputValue(value=v, unit=u, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user)
        for k, v, u in [
            ("pile_label", payload.pile_label, None),
            ("diameter_m", payload.diameter_m, "m"),
            ("embedded_length_m", payload.embedded_length_m, "m"),
            ("cu_tip_kpa", payload.cu_tip_kpa, "kPa"),
            ("cu_shaft_avg_kpa", payload.cu_shaft_avg_kpa, "kPa"),
            ("adhesion_factor_alpha", payload.adhesion_factor_alpha, None),
            ("factor_of_safety", payload.factor_of_safety, None),
        ]
    }
    outputs = {
        "overall_check_status": OutputValue(value="PRELIMINARY_PILE_CAPACITY_LOAD_TEST_REQUIRED"),
        "end_bearing_kn": OutputValue(value=round(q_end_kn, 2), unit="kN"),
        "skin_friction_kn": OutputValue(value=round(q_skin_kn, 2), unit="kN"),
        "ultimate_capacity_kn": OutputValue(value=round(qu_kn, 2), unit="kN"),
        "safe_capacity_kn": OutputValue(value=round(q_safe_kn, 2), unit="kN"),
        "calculation_steps": OutputValue(value=[s.model_dump() for s in steps]),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name="is2911_single_pile_cohesive_capacity",
        standard_ref="IS 2911 (Part 1/Sec 2):2010 Annex B (verify via Part 4:2013)",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Single bored cast-in-situ pile in saturated cohesive soil (phi = 0, N_c = 9.0)."],
        limitations=["Does not evaluate granular strata, group efficiency, negative skin friction, or lateral pile capacity."],
        warnings=warnings,
        is_safety_critical=True,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )


# ---------------------------------------------------------------------------
# 4. IS 1200 (Part 2):2025 — Concrete Deduction Rule Calculator
# ---------------------------------------------------------------------------


class ConcreteDeductionItem(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    item_type: Literal["OPENING", "EMBEDDED_PIPE", "BEAM_END", "REBAR_STEEL"]
    cross_section_area_m2: float = Field(gt=0, allow_inf_nan=False)
    volume_m3: float = Field(gt=0, allow_inf_nan=False)


class Is1200DeductionRequest(BaseModel):
    element_label: str = Field(min_length=1, max_length=120)
    gross_concrete_volume_m3: float = Field(gt=0, allow_inf_nan=False)
    items: list[ConcreteDeductionItem] = Field(default_factory=list)
    linked_element_ids: list[UUID] = Field(default_factory=list)
    verified_by_user: bool = False


def compute_is1200_deduction_check(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Is1200DeductionRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    deducted_total = 0.0
    evaluated: list[dict[str, object]] = []

    for item in payload.items:
        if item.item_type == "REBAR_STEEL":
            deduct, rule = False, "No deduction for embedded reinforcement steel."
        elif item.item_type == "OPENING":
            deduct = item.cross_section_area_m2 > 0.1
            rule = "Deducted (area > 0.1 m²)" if deduct else "Not deducted (area <= 0.1 m²)"
        elif item.item_type == "EMBEDDED_PIPE":
            deduct = item.cross_section_area_m2 > 0.01  # 100 cm²
            rule = "Deducted (area > 100 cm²)" if deduct else "Not deducted (area <= 100 cm²)"
        else:  # BEAM_END
            deduct = item.cross_section_area_m2 > 0.05  # 500 cm²
            rule = "Deducted (area > 500 cm²)" if deduct else "Not deducted (area <= 500 cm²)"
        if deduct:
            deducted_total += item.volume_m3
        evaluated.append(
            {
                "label": item.label,
                "item_type": item.item_type,
                "cross_section_area_m2": item.cross_section_area_m2,
                "volume_m3": item.volume_m3,
                "deducted": deduct,
                "rule": rule,
            }
        )

    net_vol = max(0.0, payload.gross_concrete_volume_m3 - deducted_total)
    net_rounded = round(net_vol, 2)

    inputs = {
        "element_label": InputValue(value=payload.element_label, source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "gross_concrete_volume_m3": InputValue(value=payload.gross_concrete_volume_m3, unit="m³", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
        "items": InputValue(value=[i.model_dump() for i in payload.items], source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=payload.verified_by_user),
    }
    outputs = {
        "gross_volume_m3": OutputValue(value=round(payload.gross_concrete_volume_m3, 4), unit="m³"),
        "deducted_volume_m3": OutputValue(value=round(deducted_total, 4), unit="m³"),
        "net_volume_m3": OutputValue(value=net_rounded, unit="m³"),
        "evaluated_items": OutputValue(value=evaluated),
    }
    return _env(
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.QTO_COST,
        method_name="is1200_part2_2025_deduction_rules",
        standard_ref="IS 1200 (Part 2):2025 Concrete Works Measurement & Deductions",
        inputs=inputs,
        outputs=outputs,
        assumptions=["Volume measured to nearest 0.01 m³ convention; thresholds checked from user-supplied item dimensions."],
        limitations=["Verify exact subclause numbering in official BIS IS 1200 (Part 2):2025 PDF prior to tender/billing sign-off."],
        warnings=[],
        is_safety_critical=False,
        linked_element_ids=payload.linked_element_ids,
        executed_by=executed_by,
    )
