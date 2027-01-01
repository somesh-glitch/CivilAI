"""Independent hand-verified validation tests for IS 456:2000, IS 875, and IS 1893:2016 engines."""

from __future__ import annotations

import math
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.structural.is_checks import (
    BeamSupportCondition,
    ImportanceClass,
    Is456BeamCheckRequest,
    Is456ColumnCheckRequest,
    Is875LoadCombinationsRequest,
    Is1893BaseShearRequest,
    PeriodFormulaMode,
    SeismicStructuralSystem,
    SeismicZone,
    SoilType,
    compute_is456_beam_lsm_check,
    compute_is456_short_column_check,
    compute_is875_load_combinations,
    compute_is1893_base_shear,
)
from app.modules.structural.service import (
    generate_calculation_report_html,
    generate_calculation_report_markdown,
)
from app.modules.validation.schemas import CalcRunResponse
from app.shared.enums import ValidationStatus
from app.shared.units import UnitValidationError


def test_is456_beam_lsm_hand_verified_example() -> None:
    """b=300, D=500, cover=50 (d=450), span=6 m SS, M25, Fe 500, Mu=150 kNm, Vu=120 kN."""
    req = Is456BeamCheckRequest(
        member_label="B1",
        b_mm=300,
        overall_depth_mm=500,
        effective_cover_mm=50,
        span_m=6.0,
        support_condition=BeamSupportCondition.SIMPLY_SUPPORTED,
        fck_mpa=25,
        fy_mpa=500,
        factored_moment_knm=150.0,
        factored_shear_kn=120.0,
        provided_ast_mm2=1000.0,
    )
    env = compute_is456_beam_lsm_check(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert "IS 456:2000" in (env.standard_ref or "")

    assert env.outputs["ec_mpa"].value == pytest.approx(25000.0, rel=1e-4)
    assert env.outputs["fcr_mpa"].value == pytest.approx(3.5, rel=1e-4)

    expected_xu_ratio = 700.0 / (1100.0 + 0.87 * 500.0)
    expected_xu = expected_xu_ratio * 450.0
    expected_mu_lim = (0.36 * 25.0 * 300.0 * expected_xu * (450.0 - 0.42 * expected_xu)) / 1e6
    assert env.outputs["mu_lim_knm"].value == pytest.approx(expected_mu_lim, abs=0.01)

    # Verify equilibrium for Ast_req: 0.87*fy*Ast*(d - 0.42*xu) == Mu
    ast_req = float(env.outputs["ast_required_mm2"].value)
    xu_actual = (0.87 * 500.0 * ast_req) / (0.36 * 25.0 * 300.0)
    mu_recomputed_knm = (0.87 * 500.0 * ast_req * (450.0 - 0.42 * xu_actual)) / 1e6
    assert mu_recomputed_knm == pytest.approx(150.0, abs=0.5)

    # Shear: tau_v = 120000 / (300*450) = 0.8889 MPa > tau_c (pt=0.741% ~ 0.567) <= 3.1 MPa
    assert env.outputs["tau_v_mpa"].value == pytest.approx(120000.0 / 135000.0, abs=1e-3)
    assert env.outputs["tau_c_max_mpa"].value == 3.1
    assert any(w.code == "SHEAR_REINFORCEMENT_REQUIRED" for w in env.warnings)

    # Deflection: L/d = 6000/450 = 13.33 <= 20
    assert env.outputs["actual_l_over_d"].value == pytest.approx(13.33, abs=0.01)

    # Check report rendering includes step-by-step calculation trace
    resp = CalcRunResponse(
        calc_run_id=env.calc_run_id,
        project_id=env.project_id,
        revision_id=env.revision_id,
        module=env.module,
        method_name=env.method_name,
        method_version=env.method_version,
        standard_ref=env.standard_ref,
        software_engine=env.software_engine,
        inputs={k: v.model_dump(mode="json") for k, v in env.inputs.items()},
        outputs={k: v.model_dump(mode="json") for k, v in env.outputs.items()},
        assumptions=env.assumptions,
        limitations=env.limitations,
        warnings=[w.model_dump(mode="json") for w in env.warnings],
        inputs_hash=env.inputs_hash,
        is_safety_critical=env.is_safety_critical,
        is_synthetic_demo=env.is_synthetic_demo,
        validation_status=env.validation_status,
        executed_at=env.executed_at,
        approvals=[],
    )
    md = generate_calculation_report_markdown(resp)
    html = generate_calculation_report_html(resp)
    assert "Step-by-Step Code Calculation Trace" in md
    assert "Annex G" in html


def test_is456_beam_doubly_reinforced_and_shear_overflow_and_invalid_inputs() -> None:
    req = Is456BeamCheckRequest(
        member_label="B-OVER",
        b_mm=230,
        overall_depth_mm=400,
        effective_cover_mm=40,
        span_m=12.0,
        support_condition=BeamSupportCondition.SIMPLY_SUPPORTED,
        fck_mpa=20,
        fy_mpa=415,
        factored_moment_knm=260.0,
        factored_shear_kn=300.0,
    )
    env = compute_is456_beam_lsm_check(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.outputs["overall_check_status"].value == "FAIL"
    assert env.outputs["ast_required_mm2"].value is None
    codes = {w.code for w in env.warnings}
    assert "DOUBLY_REINFORCED_OR_RESIZE_REQUIRED" in codes
    assert "SHEAR_EXCEEDS_TAU_C_MAX" in codes
    assert "SPAN_DEPTH_EXCEEDS_BASIC_LIMIT" in codes
    # Span > 10 m scaling: 20 * (10 / 12) = 16.67
    assert env.outputs["basic_allowable_l_over_d"].value == pytest.approx(16.67, abs=0.01)

    with pytest.raises(ValidationError):
        Is456BeamCheckRequest(
            member_label="BAD",
            b_mm=300,
            overall_depth_mm=400,
            effective_cover_mm=450,  # >= overall depth
            span_m=5.0,
            support_condition=BeamSupportCondition.SIMPLY_SUPPORTED,
            fck_mpa=25,
            fy_mpa=500,
            factored_moment_knm=100,
            factored_shear_kn=50,
        )
    with pytest.raises(ValidationError):
        Is456BeamCheckRequest(
            member_label="BAD-GRADE",
            b_mm=300,
            overall_depth_mm=400,
            effective_cover_mm=40,
            span_m=5.0,
            support_condition=BeamSupportCondition.SIMPLY_SUPPORTED,
            fck_mpa=15,  # < M20 RCC min
            fy_mpa=500,
            factored_moment_knm=100,
            factored_shear_kn=50,
        )


def test_is456_short_column_verified_and_boundary_checks() -> None:
    # 450x450 mm, lu=3000 mm, k=0.8 (leff=2400 -> slend=5.33), M25, Fe500, Asc=2400 (1.185%)
    # Pu_cap = (0.4*25*(202500-2400) + 0.67*500*2400)/1000 = (2001000 + 804000)/1000 = 2805.0 kN
    req = Is456ColumnCheckRequest(
        member_label="C1",
        b_mm=450,
        d_mm=450,
        unsupported_length_mm=3000,
        effective_length_factor_k=0.8,
        fck_mpa=25,
        fy_mpa=500,
        factored_axial_load_kn=2200,
        provided_asc_mm2=2400,
        bars_lapped_in_zone=True,
    )
    env = compute_is456_short_column_check(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.outputs["pu_capacity_kn"].value == pytest.approx(2805.0, abs=0.01)
    assert env.outputs["is_short_column"].value is True
    assert env.outputs["overall_check_status"].value == "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"

    # Boundary: e_min = 20 mm > 0.05*300 = 15 mm MUST flag eccentricity failure
    req_ecc = Is456ColumnCheckRequest(
        member_label="C-SLIM",
        b_mm=300,
        d_mm=400,
        unsupported_length_mm=3000,
        effective_length_factor_k=1.0,
        fck_mpa=25,
        fy_mpa=500,
        factored_axial_load_kn=1000,
        provided_asc_mm2=1600,
    )
    env_ecc = compute_is456_short_column_check(project_id=uuid4(), revision_id=uuid4(), payload=req_ecc)
    assert any(w.code == "MINIMUM_ECCENTRICITY_EXCEEDS_005D" for w in env_ecc.warnings)
    assert env_ecc.outputs["overall_check_status"].value == "FAIL"

    # Slender column (leff/D = 15 > 12) and > 4% steel lapped
    req_sl = Is456ColumnCheckRequest(
        member_label="C-SLENDER",
        b_mm=300,
        d_mm=300,
        unsupported_length_mm=4500,
        effective_length_factor_k=1.0,
        fck_mpa=25,
        fy_mpa=500,
        factored_axial_load_kn=500,
        provided_asc_mm2=4200,  # 4.67% > 4.0% lap limit
        bars_lapped_in_zone=True,
    )
    env_sl = compute_is456_short_column_check(project_id=uuid4(), revision_id=uuid4(), payload=req_sl)
    codes = {w.code for w in env_sl.warnings}
    assert "SLENDER_COLUMN_CL39_3_NOT_APPLICABLE" in codes
    assert "COLUMN_STEEL_LIMIT_VIOLATED" in codes


def test_is875_load_combinations_and_unit_validation() -> None:
    req = Is875LoadCombinationsRequest(
        load_label="Beam B1 UDL",
        dead_load_value=10.0,
        live_load_value=4.0,
        wind_load_value=None,
        seismic_load_value=5.0,
        unit="kN/m",
        include_serviceability=True,
    )
    env = compute_is875_load_combinations(project_id=uuid4(), revision_id=uuid4(), payload=req)
    combos = {c["id"]: c["combined_value"] for c in env.outputs["combinations"].value}
    assert combos["ULS_DL_LL"] == pytest.approx(21.0)
    assert combos["ULS_DL_LL_EL_POS"] == pytest.approx(22.8)
    assert combos["ULS_09DL_EL_NEG"] == pytest.approx(1.5)
    assert "ULS_DL_WL_POS" not in combos  # omitted WL must be skipped, not defaulted to 0
    assert any(w.code == "WIND_LOAD_NOT_SUPPLIED" for w in env.warnings)

    bad_req = Is875LoadCombinationsRequest(
        load_label="Bad unit",
        dead_load_value=10.0,
        live_load_value=4.0,
        unit="foobar_unit",
    )
    with pytest.raises(UnitValidationError):
        compute_is875_load_combinations(project_id=uuid4(), revision_id=uuid4(), payload=bad_req)


def test_is1893_2016_base_shear_hand_verified() -> None:
    req = Is1893BaseShearRequest(
        building_label="Demo Commercial Frame",
        seismic_zone=SeismicZone.III,
        soil_type=SoilType.TYPE_II_MEDIUM,
        importance_class=ImportanceClass.ORDINARY,
        structural_system=SeismicStructuralSystem.RC_SMRF,
        building_height_m=15.0,
        period_mode=PeriodFormulaMode.RC_MRF_BARE,
        seismic_weight_kn=10000.0,
    )
    env = compute_is1893_base_shear(project_id=uuid4(), revision_id=uuid4(), payload=req)
    expected_ta = 0.075 * (15.0 ** 0.75)
    expected_sag = 1.36 / expected_ta
    expected_ah = (0.16 / 2.0) * (1.0 / 5.0) * expected_sag
    expected_vb = expected_ah * 10000.0

    assert env.outputs["fundamental_period_ta_s"].value == pytest.approx(expected_ta, abs=1e-3)
    assert env.outputs["sa_over_g"].value == pytest.approx(expected_sag, abs=1e-3)
    assert env.outputs["base_shear_vb_kn"].value == pytest.approx(expected_vb, abs=0.2)
    codes = {w.code for w in env.warnings}
    assert "IS1893_2025_WITHDRAWN_NOTICE" in codes
    assert "IS13920_DETAILING_MANDATORY" in codes

    # OMRF in Zone III must flag non-compliance
    req_omrf = req.model_copy(update={"structural_system": SeismicStructuralSystem.RC_OMRF})
    env_omrf = compute_is1893_base_shear(project_id=uuid4(), revision_id=uuid4(), payload=req_omrf)
    assert any(w.code == "OMRF_NOT_PERMITTED_ABOVE_ZONE_II" for w in env_omrf.warnings)
    assert env_omrf.outputs["overall_check_status"].value == "FAIL_SYSTEM_NOT_PERMITTED_IN_ZONE"
    assert math.isfinite(float(env_omrf.outputs["base_shear_vb_kn"].value))
