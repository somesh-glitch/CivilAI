"""Hand-verified validation tests for extended IS 456, IS 875-3, and IS 6403 engines."""

from __future__ import annotations

import math
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.structural.is_extended_checks import (
    FootingShape,
    Is456BeamDetailedRequest,
    Is875WindLoadRequest,
    Is6403BearingCapacityRequest,
    ShearFailureMode,
    compute_is456_beam_detailed_check,
    compute_is875_wind_load,
    compute_is6403_bearing_capacity,
)
from app.shared.enums import ValidationStatus


def test_is456_doubly_reinforced_beam_and_stirrups_hand_verified() -> None:
    """b=300, D=500, d=450, d'=50, M25, Fe500, Mu=260 kNm, Vu=220 kN, 8mm 2-leg Fe415 stirrups."""
    req = Is456BeamDetailedRequest(
        member_label="B-DBL-1",
        b_mm=300,
        overall_depth_mm=500,
        effective_cover_tension_mm=50,
        effective_cover_compression_mm=50,
        fck_mpa=25,
        fy_mpa=500,
        factored_moment_knm=260.0,
        factored_shear_kn=220.0,
        stirrup_dia_mm=8,
        stirrup_legs=2,
        stirrup_fy_mpa=415,
    )
    env = compute_is456_beam_detailed_check(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert env.outputs["is_doubly_reinforced"].value is True

    # Hand-check SP 16 Table F linear interpolation at d'/d = 50/450 = 0.111111
    expected_fsc = 412.0 + ((50.0 / 450.0 - 0.10) / 0.05) * (395.0 - 412.0)
    assert env.outputs["fsc_mpa"].value == pytest.approx(expected_fsc, abs=0.05)

    # Check equilibrium of doubly reinforced section: Mu_lim + Asc*(fsc - 0.446*fck)*(d - d') == Mu
    mu_lim = float(env.outputs["mu_lim_knm"].value)
    asc = float(env.outputs["asc_required_mm2"].value)
    mu_recomp = mu_lim + (asc * (expected_fsc - 0.446 * 25.0) * 400.0) / 1e6
    assert mu_recomp == pytest.approx(260.0, abs=0.5)

    # Check stirrup spacing <= min(0.75*450, 300) = 300 mm and rounded down to nearest 5 mm
    sv = float(env.outputs["stirrup_spacing_mm"].value)
    assert sv % 5.0 == 0.0
    assert 75.0 <= sv <= 300.0
    assert sv == pytest.approx(125.0, abs=5.0)


def test_is456_beam_detailed_shear_overflow_and_fe550_warning() -> None:
    req = Is456BeamDetailedRequest(
        member_label="B-OVER",
        b_mm=230,
        overall_depth_mm=400,
        effective_cover_tension_mm=40,
        effective_cover_compression_mm=40,
        fck_mpa=20,
        fy_mpa=550,
        factored_moment_knm=220.0,
        factored_shear_kn=300.0,  # tau_v = 3.62 MPa > M20 tau_c,max (2.8 MPa)
        stirrup_dia_mm=8,
        stirrup_legs=2,
        stirrup_fy_mpa=415,
    )
    env = compute_is456_beam_detailed_check(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.outputs["overall_check_status"].value == "FAIL"
    assert env.outputs["stirrup_spacing_mm"].value is None
    codes = {w.code for w in env.warnings}
    assert "SHEAR_EXCEEDS_TAU_C_MAX" in codes
    assert "FSC_SOURCE_REQUIRES_VERIFICATION" in codes


def test_is875_part3_wind_load_hand_verified() -> None:
    """Vb=44 m/s, z=25 m, Cat 3 (k2=1.035), k1=k3=k4=1, Kd=0.9, Ka=0.8, Kc=0.9, Cp=1.2, A=20 m²."""
    req = Is875WindLoadRequest(
        structure_label="East Elevation Panel",
        basic_wind_speed_vb_ms=44.0,
        height_z_m=25.0,
        terrain_category=3,
        k1_probability_factor=1.0,
        k3_topography_factor=1.0,
        k4_cyclonic_factor=1.0,
        kd_directionality_factor=0.9,
        ka_area_averaging_factor=0.8,
        kc_combination_factor=0.9,
        net_pressure_coeff_cp=1.2,
        exposed_area_m2=20.0,
    )
    env = compute_is875_wind_load(project_id=uuid4(), revision_id=uuid4(), payload=req)
    assert env.outputs["k2_factor"].value == pytest.approx(1.035, abs=1e-4)
    expected_vz = 44.0 * 1.035
    expected_pz = 0.6 * expected_vz ** 2
    expected_pd = 0.9 * 0.8 * 0.9 * expected_pz
    expected_f = 1.2 * 20.0 * (expected_pd / 1000.0)
    assert env.outputs["design_wind_speed_vz_ms"].value == pytest.approx(expected_vz, abs=0.01)
    assert env.outputs["wind_pressure_pz_pa"].value == pytest.approx(expected_pz, abs=0.1)
    assert env.outputs["design_pressure_pd_pa"].value == pytest.approx(expected_pd, abs=0.1)
    assert env.outputs["wind_force_kn"].value == pytest.approx(expected_f, abs=0.05)

    # Height > 50 m clamps Table 2 and emits warning
    req_tall = req.model_copy(update={"height_z_m": 65.0})
    env_tall = compute_is875_wind_load(project_id=uuid4(), revision_id=uuid4(), payload=req_tall)
    assert any(w.code == "HEIGHT_ABOVE_50M_TABLE_CLAMPED" for w in env_tall.warnings)


def test_is6403_bearing_capacity_cohesive_local_and_water_table() -> None:
    """Cohesive clay phi=0, c=50 kPa, gamma=18, Df=1.5, Square B=2.0, Dw=5.0, FOS=2.5 -> q_ns = 153.69 kPa."""
    req_clay = Is6403BearingCapacityRequest(
        footing_label="F1-Clay",
        footing_shape=FootingShape.SQUARE,
        shear_failure_mode=ShearFailureMode.GENERAL,
        width_b_m=2.0,
        depth_df_m=1.5,
        cohesion_c_kpa=50.0,
        friction_angle_phi_deg=0.0,
        bulk_unit_weight_gamma_kn_m3=18.0,
        water_table_depth_dw_m=5.0,
        load_inclination_alpha_deg=0.0,
        factor_of_safety=2.5,
    )
    env = compute_is6403_bearing_capacity(project_id=uuid4(), revision_id=uuid4(), payload=req_clay)
    expected_qnu = 50.0 * 5.14 * 1.3 * (1.0 + 0.2 * (1.5 / 2.0))
    assert env.outputs["n_c"].value == pytest.approx(5.14, abs=1e-3)
    assert env.outputs["w_prime"].value == 1.0
    assert env.outputs["q_net_ultimate_kpa"].value == pytest.approx(expected_qnu, abs=0.05)
    assert env.outputs["q_net_safe_kpa"].value == pytest.approx(expected_qnu / 2.5, abs=0.05)
    assert any(w.code == "SETTLEMENT_CHECK_NOT_INCLUDED" for w in env.warnings)

    # Local shear on sand MUST produce lower capacity than general shear
    req_sand_gen = Is6403BearingCapacityRequest(
        footing_label="F2-Sand",
        footing_shape=FootingShape.RECTANGULAR,
        shear_failure_mode=ShearFailureMode.GENERAL,
        width_b_m=2.0,
        length_l_m=3.0,
        depth_df_m=1.2,
        cohesion_c_kpa=0.0,
        friction_angle_phi_deg=36.0,
        bulk_unit_weight_gamma_kn_m3=19.0,
        water_table_depth_dw_m=10.0,
        load_inclination_alpha_deg=0.0,
        factor_of_safety=3.0,
    )
    req_sand_loc = req_sand_gen.model_copy(update={"shear_failure_mode": ShearFailureMode.LOCAL})
    q_gen = float(compute_is6403_bearing_capacity(project_id=uuid4(), revision_id=uuid4(), payload=req_sand_gen).outputs["q_net_safe_kpa"].value)
    q_loc = float(compute_is6403_bearing_capacity(project_id=uuid4(), revision_id=uuid4(), payload=req_sand_loc).outputs["q_net_safe_kpa"].value)
    assert math.isfinite(q_gen) and math.isfinite(q_loc)
    assert q_loc < q_gen

    # Water table above footing base WITHOUT submerged unit weight MUST fail validation
    with pytest.raises(ValidationError):
        Is6403BearingCapacityRequest(
            footing_label="F-BAD-WT",
            footing_shape=FootingShape.SQUARE,
            shear_failure_mode=ShearFailureMode.GENERAL,
            width_b_m=2.0,
            depth_df_m=1.5,
            cohesion_c_kpa=20.0,
            friction_angle_phi_deg=25.0,
            bulk_unit_weight_gamma_kn_m3=18.0,
            water_table_depth_dw_m=0.5,  # < Df without gamma_sub
            load_inclination_alpha_deg=0.0,
            factor_of_safety=2.5,
        )

    # With gamma_sub supplied: W'=0.5, q = 18*0.5 + 9*1.0 = 18.0 kPa
    req_wt = Is6403BearingCapacityRequest(
        footing_label="F-WT-OK",
        footing_shape=FootingShape.SQUARE,
        shear_failure_mode=ShearFailureMode.GENERAL,
        width_b_m=2.0,
        depth_df_m=1.5,
        cohesion_c_kpa=20.0,
        friction_angle_phi_deg=25.0,
        bulk_unit_weight_gamma_kn_m3=18.0,
        submerged_unit_weight_gamma_sub_kn_m3=9.0,
        water_table_depth_dw_m=0.5,
        load_inclination_alpha_deg=0.0,
        factor_of_safety=2.5,
    )
    env_wt = compute_is6403_bearing_capacity(project_id=uuid4(), revision_id=uuid4(), payload=req_wt)
    assert env_wt.outputs["w_prime"].value == 0.5
    assert env_wt.outputs["overburden_q_kpa"].value == pytest.approx(18.0, abs=0.01)
