"""Hand-verified tests for the complete remaining IS/BIS engines suite (12 checks)."""

from __future__ import annotations

import math
from uuid import uuid4

import pytest

from app.modules.structural.is_geo_qto_checks import (
    ConcreteDeductionItem,
    Is1200DeductionRequest,
    Is1498SoilClassRequest,
    Is2911PileCapacityRequest,
    Is8009SettlementRequest,
    compute_is1200_deduction_check,
    compute_is1498_soil_classification,
    compute_is2911_pile_capacity,
    compute_is8009_elastic_settlement,
)
from app.modules.structural.is_rc_seismic_checks import (
    Is456BiaxialColumnRequest,
    Is456TBeamRequest,
    Is456TorsionCheckRequest,
    Is1893DistributionRequest,
    Is13920DuctileCheckRequest,
    StoreySeismicInput,
    compute_is456_biaxial_slender_column_check,
    compute_is456_flanged_beam_check,
    compute_is456_torsion_check,
    compute_is1893_distribution_and_drift,
    compute_is13920_ductile_check,
)
from app.modules.structural.is_steel_mix_checks import (
    Is800SteelCheckRequest,
    Is875GustCheckRequest,
    Is10262MixDesignRequest,
    compute_is800_steel_member_check,
    compute_is875_gust_factor,
    compute_is10262_mix_design,
)


def test_is456_torsion_and_t_beam() -> None:
    t_env = compute_is456_torsion_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is456TorsionCheckRequest(
            member_label="TB1", b_mm=300, overall_depth_mm=500, effective_cover_mm=50,
            fck_mpa=25, factored_moment_knm=60, factored_shear_kn=100, factored_torsion_knm=20,
        ),
    )
    # Ve = 100 + 1.6*(20/0.3) = 206.67 kN; Mt = 20*(1+500/300)/1.7 = 31.37 kNm
    assert t_env.outputs["ve_kn"].value == pytest.approx(100.0 + 1.6 * (20.0 / 0.3), abs=0.05)
    assert t_env.outputs["mt_knm"].value == pytest.approx(20.0 * (1.0 + 500.0 / 300.0) / 1.7, abs=0.05)
    assert t_env.outputs["me1_knm"].value == pytest.approx(60.0 + float(t_env.outputs["mt_knm"].value), abs=0.05)

    fl_env = compute_is456_flanged_beam_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is456TBeamRequest(
            member_label="T1", bf_mm=1000, bw_mm=300, df_mm=120, effective_depth_d_mm=500,
            fck_mpa=25, fy_mpa=500, factored_moment_knm=400,
        ),
    )
    assert float(fl_env.outputs["mu_lim_knm"].value) > 400.0
    assert fl_env.outputs["overall_check_status"].value == "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"


def test_is456_biaxial_slender_column() -> None:
    env = compute_is456_biaxial_slender_column_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is456BiaxialColumnRequest(
            member_label="C-CORNER", b_mm=400, d_mm=500, lex_mm=7000, ley_mm=3500,
            fck_mpa=25, fy_mpa=500, provided_asc_mm2=3200,
            factored_pu_kn=1800, applied_mux_knm=90, applied_muy_knm=60,
            uniaxial_mux1_knm=260, uniaxial_muy1_knm=210,
        ),
    )
    # lex/D = 14 > 12 -> Max = (1800/2000)*14^2*0.5 = 88.2 kNm; ley/b = 8.75 <= 12 -> May = 0
    assert env.outputs["max_additional_knm"].value == pytest.approx(88.2, abs=0.1)
    assert env.outputs["may_additional_knm"].value == 0.0
    assert 1.0 <= float(env.outputs["alpha_n"].value) <= 2.0


def test_is13920_and_is1893_distribution_and_drift() -> None:
    d_env = compute_is13920_ductile_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is13920DuctileCheckRequest(
            label="SMRF-J1", beam_b_mm=300, beam_d_mm=500, beam_effective_d_mm=450,
            beam_clear_span_mm=5000, fck_mpa=25, fy_mpa=500, beam_tension_ast_mm2=1200,
            beam_min_long_bar_dia_mm=16, provided_hinge_hoop_spacing_mm=100,
            column_min_dim_mm=400, sum_column_mc_knm=420, sum_beam_mb_knm=280,
        ),
    )
    assert d_env.outputs["scwb_ratio"].value == pytest.approx(1.5, abs=0.01)
    assert d_env.outputs["overall_check_status"].value == "PRELIMINARY_CHECKS_PASSED_REVIEW_REQUIRED"

    s_env = compute_is1893_distribution_and_drift(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is1893DistributionRequest(
            building_label="G+2",
            base_shear_vb_kn=500.0,
            storeys=[
                StoreySeismicInput(storey_label="F1", seismic_weight_kn=1000, height_from_base_m=3.5, storey_height_m=3.5, elastic_drift_mm=10.0),
                StoreySeismicInput(storey_label="F2", seismic_weight_kn=1000, height_from_base_m=7.0, storey_height_m=3.5, elastic_drift_mm=18.0),  # > 14 mm limit!
            ],
        ),
    )
    assert s_env.outputs["sum_qi_kn"].value == pytest.approx(500.0, abs=0.1)
    assert s_env.outputs["overall_check_status"].value == "FAIL"
    assert any(w.code == "STOREY_DRIFT_EXCEEDS_0004H" for w in s_env.warnings)


def test_is800_steel_is10262_mix_and_is875_gust() -> None:
    st_env = compute_is800_steel_member_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is800SteelCheckRequest(
            member_label="ISMB300", gross_area_ag_mm2=5870, net_area_anc_mm2=5000,
            fy_mpa=250, fu_mpa=410, effective_length_kl_mm=3000, radius_of_gyration_r_mm=28.4,
            buckling_class="b", plastic_modulus_zp_mm3=651700, web_shear_area_av_mm2=2310,
            demand_tension_kn=500, demand_compression_kn=400, demand_moment_knm=100, demand_shear_kn=100,
        ),
    )
    assert st_env.outputs["tdg_kn"].value == pytest.approx(5870 * 250 / 1.10 / 1000, abs=0.2)
    assert st_env.outputs["md_knm"].value == pytest.approx(651700 * 250 / 1.10 / 1e6, abs=0.2)
    assert any(w.code == "IS800_CONCURRENT_TRANSITION_NOTICE" for w in st_env.warnings)

    m_env = compute_is10262_mix_design(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is10262MixDesignRequest(
            mix_label="M30 Trial", fck_mpa=30, assumed_std_dev_s_mpa=5.0,
            nominal_max_agg_mm=20, target_slump_mm=100, admixture_water_reduction_pct=20,
            wc_ratio=0.45, max_wc_ratio_durability=0.45, min_cement_kg_m3=320, max_cement_kg_m3=450,
            ca_volume_fraction=0.62, sg_cement=3.15, sg_ca=2.74, sg_fa=2.65,
        ),
    )
    # Target strength = max(30+8.25, 30+6.5) = 38.25 MPa; Water = 186*1.06*0.8 = 157.73 kg/m³
    assert m_env.outputs["target_mean_strength_mpa"].value == pytest.approx(38.25, abs=0.01)
    assert m_env.outputs["water_kg_m3"].value == pytest.approx(186.0 * 1.06 * 0.8, abs=0.2)
    assert float(m_env.outputs["cement_kg_m3"].value) >= 320.0

    g_env = compute_is875_gust_factor(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is875GustCheckRequest(
            structure_label="Tower", height_h_m=60, least_lateral_dim_d_m=10, fundamental_freq_hz=0.7,
        ),
    )
    assert g_env.outputs["dynamic_analysis_required"].value is True


def test_is1498_is8009_is2911_and_is1200_deductions() -> None:
    soil = compute_is1498_soil_classification(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is1498SoilClassRequest(
            sample_label="BH1-2m", gravel_pct=5, sand_pct=25, passing_75um_pct=70,
            liquid_limit_ll_pct=42, plastic_limit_pl_pct=20,
        ),
    )
    # LL=42 -> I (intermediate); A-line = 0.73*22 = 16.06; PI=22 > 16.06 -> CI
    assert soil.outputs["soil_symbol"].value == "CI"

    sett = compute_is8009_elastic_settlement(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is8009SettlementRequest(
            footing_label="F1", net_pressure_q_kpa=150, width_b_m=2.0,
            poissons_ratio_mu=0.3, influence_factor_if=1.12, elastic_modulus_es_kpa=25000,
            permissible_settlement_mm=25.0,
        ),
    )
    expected_mm = (150 * 2.0 * (1 - 0.09) * 1.12 / 25000) * 1000
    assert sett.outputs["immediate_settlement_mm"].value == pytest.approx(expected_mm, abs=0.05)

    pile = compute_is2911_pile_capacity(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is2911PileCapacityRequest(
            pile_label="P1", diameter_m=0.6, embedded_length_m=15.0,
            cu_tip_kpa=80.0, cu_shaft_avg_kpa=50.0, adhesion_factor_alpha=0.5, factor_of_safety=2.5,
        ),
    )
    expected_qu = 9 * 80 * (math.pi * 0.36 / 4) + 0.5 * 50 * (math.pi * 0.6 * 15)
    assert pile.outputs["ultimate_capacity_kn"].value == pytest.approx(expected_qu, abs=0.5)
    assert pile.outputs["safe_capacity_kn"].value == pytest.approx(expected_qu / 2.5, abs=0.5)

    qto = compute_is1200_deduction_check(
        project_id=uuid4(),
        revision_id=uuid4(),
        payload=Is1200DeductionRequest(
            element_label="Slab S1",
            gross_concrete_volume_m3=10.0,
            items=[
                ConcreteDeductionItem(label="Small sleeve", item_type="OPENING", cross_section_area_m2=0.08, volume_m3=0.02),
                ConcreteDeductionItem(label="Stair cutout", item_type="OPENING", cross_section_area_m2=2.0, volume_m3=0.30),
                ConcreteDeductionItem(label="Rebar mesh", item_type="REBAR_STEEL", cross_section_area_m2=0.5, volume_m3=0.15),
                ConcreteDeductionItem(label="Pipe 150cm2", item_type="EMBEDDED_PIPE", cross_section_area_m2=0.015, volume_m3=0.05),
            ],
        ),
    )
    # Only Stair cutout (0.30) + Pipe > 100cm2 (0.05) = 0.35 deducted -> 9.65 m³
    assert qto.outputs["deducted_volume_m3"].value == pytest.approx(0.35, abs=1e-4)
    assert qto.outputs["net_volume_m3"].value == pytest.approx(9.65, abs=1e-4)
