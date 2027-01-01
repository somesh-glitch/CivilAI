"""Benchmark, unit-validation, honesty, and router tests for the structural module."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.errors import register_exception_handlers
from app.core.ids import new_uuid7
from app.modules.projects.models import ProjectMember, ProjectRevision, User
from app.modules.structural.router import router as structural_router
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    SupportType,
    TributaryLoadRequest,
)
from app.modules.structural.service import (
    check_determinate_beam_2d,
    compile_tributary_gravity_loads,
)
from app.shared.enums import ModuleName, UserRole, ValidationStatus
from app.shared.units import UnitValidationError


def _rel_err(actual: float, expected: float) -> float:
    return abs(actual - expected) / abs(expected)


def _make_test_app() -> FastAPI:
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(structural_router)
    return test_app


def _make_fake_db_and_user(
    *, project_id: uuid.UUID, revision_id: uuid.UUID, role: UserRole
) -> tuple[MagicMock, User]:
    user = User(
        id=new_uuid7(),
        email="eng@civilai.local",
        full_name="Test Engineer",
        password_hash="unused",
        global_role=role,
        is_active=True,
    )
    member = ProjectMember(project_id=project_id, user_id=user.id, role=role)
    rev = ProjectRevision(id=revision_id, project_id=project_id, rev_number=1, label="Rev 1")

    db = MagicMock()

    def _get_side_effect(model: object, key: object) -> object | None:
        if model is ProjectMember and key == (project_id, user.id):
            return member
        if model is ProjectRevision and key == revision_id:
            return rev
        return None

    db.get.side_effect = _get_side_effect
    return db, user


# ---------------------------------------------------------------------------
# Textbook benchmark tests (tolerance <= 0.1%, i.e. 1e-3 relative error)
# ---------------------------------------------------------------------------


def test_simply_supported_beam_benchmark_with_deflection() -> None:
    """L=6 m, w=15 kN/m, E=30 GPa, I=8e-4 m^4.

    Textbook Euler-Bernoulli:
    - R_L = R_R = V_max = w*L/2 = 45.0 kN
    - M_max = w*L^2/8 = 67.5 kN*m
    - delta_max = 5*w*L^4/(384*E*I) = 5*15000*6^4/(384*30e9*8e-4) = 0.010546875 m = 10.546875 mm
    """
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=6.0,
        span_unit="m",
        uniform_load_value=15.0,
        uniform_load_unit="kN/m",
        elastic_modulus_value=30.0,
        elastic_modulus_unit="GPa",
        inertia_value=8.0e-4,
        inertia_unit="m**4",
        verified_by_user=True,
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)

    assert env.module == ModuleName.STRUCTURAL
    assert env.is_safety_critical is True
    assert env.is_synthetic_demo is False
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert env.standard_ref is None
    assert len(env.inputs_hash) == 64

    assert _rel_err(env.outputs["reaction_left"].value, 45.0) <= 1e-3
    assert _rel_err(env.outputs["reaction_right"].value, 45.0) <= 1e-3
    assert _rel_err(env.outputs["max_shear"].value, 45.0) <= 1e-3
    assert _rel_err(env.outputs["max_moment"].value, 67.5) <= 1e-3
    assert _rel_err(env.outputs["max_deflection"].value, 10.546875) <= 1e-3
    assert env.outputs["max_deflection"].unit == "mm"
    assert env.outputs["equilibrium_residual"].value < 1e-6

    assert any(
        "Does NOT perform code capacity design, cracking, shear stirrup, or deflection limit checks"
        in lim
        for lim in env.limitations
    )
    assert any(w.code == "REVIEW_REQUIRED" for w in env.warnings)
    assert not any(w.code == "DEFLECTION_OMITTED" for w in env.warnings)


def test_simply_supported_beam_without_ei_omits_deflection_with_warning() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=6.0,
        span_unit="m",
        uniform_load_value=15.0,
        uniform_load_unit="kN/m",
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)

    assert "max_deflection" not in env.outputs
    assert any(w.code == "DEFLECTION_OMITTED" for w in env.warnings)
    assert _rel_err(env.outputs["max_moment"].value, 67.5) <= 1e-3
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED


def test_simply_supported_beam_partial_stiffness_omits_deflection() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=5.0,
        span_unit="m",
        uniform_load_value=10.0,
        uniform_load_unit="kN/m",
        elastic_modulus_value=200.0,
        elastic_modulus_unit="GPa",
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)

    assert "max_deflection" not in env.outputs
    assert any(w.code == "DEFLECTION_OMITTED" and "inertia" in w.message for w in env.warnings)


def test_cantilever_beam_benchmark_with_and_without_deflection() -> None:
    """L=4 m, w=12 kN/m, E=25 GPa, I=5e-4 m^4.

    Textbook Euler-Bernoulli:
    - R_fixed = V_max = w*L = 48.0 kN
    - M_max = w*L^2/2 = 96.0 kN*m
    - delta_max = w*L^4/(8*E*I) = 12000*4^4/(8*25e9*5e-4) = 0.03072 m = 30.72 mm
    """
    pid, rid = new_uuid7(), new_uuid7()
    req_with_ei = Beam2DCheckRequest(
        support_type=SupportType.CANTILEVER,
        span_value=4.0,
        span_unit="m",
        uniform_load_value=12.0,
        uniform_load_unit="kN/m",
        elastic_modulus_value=25.0,
        elastic_modulus_unit="GPa",
        inertia_value=5.0e-4,
        inertia_unit="m**4",
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req_with_ei)

    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert _rel_err(env.outputs["reaction_fixed"].value, 48.0) <= 1e-3
    assert _rel_err(env.outputs["max_shear"].value, 48.0) <= 1e-3
    assert _rel_err(env.outputs["max_moment"].value, 96.0) <= 1e-3
    assert _rel_err(env.outputs["max_deflection"].value, 30.72) <= 1e-3
    assert env.outputs["equilibrium_residual"].value < 1e-6

    req_no_ei = Beam2DCheckRequest(
        support_type=SupportType.CANTILEVER,
        span_value=4.0,
        span_unit="m",
        uniform_load_value=12.0,
        uniform_load_unit="kN/m",
    )
    env_no_ei = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req_no_ei)
    assert "max_deflection" not in env_no_ei.outputs
    assert any(w.code == "DEFLECTION_OMITTED" for w in env_no_ei.warnings)


def test_imperial_to_si_conversion_beam_benchmark() -> None:
    """L=20 ft (6.096 m), w=1.0 kip/ft (14.593902937 kN/m).

    Expected:
    - R_L = R_R = V_max = 10 kip = 44.48221615 kN
    - M_max = w*L^2/8 = 50 kip*ft = 67.7908974 kN*m
    """
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=20.0,
        span_unit="ft",
        uniform_load_value=1.0,
        uniform_load_unit="kip/ft",
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)

    assert _rel_err(env.outputs["reaction_left"].value, 44.48221615) <= 1e-3
    assert _rel_err(env.outputs["reaction_right"].value, 44.48221615) <= 1e-3
    assert _rel_err(env.outputs["max_shear"].value, 44.48221615) <= 1e-3
    assert _rel_err(env.outputs["max_moment"].value, 67.7908974) <= 1e-3
    assert env.outputs["reaction_left"].unit == "kN"
    assert env.outputs["max_moment"].unit == "kN*m"
    assert any(w.code == "UNIT_CONVERSION_APPLIED" for w in env.warnings)


def test_zero_uniform_load_is_valid_and_in_equilibrium() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=6.0,
        span_unit="m",
        uniform_load_value=0.0,
        uniform_load_unit="kN/m",
    )
    env = check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)
    assert env.outputs["reaction_left"].value == 0.0
    assert env.outputs["max_moment"].value == 0.0
    assert env.outputs["equilibrium_residual"].value == 0.0


# ---------------------------------------------------------------------------
# Unit mismatch & schema validation tests
# ---------------------------------------------------------------------------


def test_mismatched_load_unit_rejected_in_service() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.SIMPLY_SUPPORTED,
        span_value=6.0,
        span_unit="m",
        uniform_load_value=15.0,
        uniform_load_unit="m",  # wrong dimensionality: length instead of force/length
    )
    with pytest.raises(UnitValidationError):
        check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)


def test_mismatched_stiffness_unit_rejected_even_if_inertia_omitted() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = Beam2DCheckRequest(
        support_type=SupportType.CANTILEVER,
        span_value=4.0,
        span_unit="m",
        uniform_load_value=10.0,
        uniform_load_unit="kN/m",
        elastic_modulus_value=30.0,
        elastic_modulus_unit="kN",  # wrong dimensionality: force instead of stress
    )
    with pytest.raises(UnitValidationError):
        check_determinate_beam_2d(project_id=pid, revision_id=rid, payload=req)


def test_schema_rejects_half_specified_optional_pair_and_missing_loads() -> None:
    with pytest.raises(ValidationError):
        Beam2DCheckRequest(
            support_type=SupportType.SIMPLY_SUPPORTED,
            span_value=6.0,
            span_unit="m",
            uniform_load_value=10.0,
            uniform_load_unit="kN/m",
            elastic_modulus_value=30.0,  # missing unit
        )
    with pytest.raises(ValidationError):
        TributaryLoadRequest(  # type: ignore[call-arg]
            tributary_width_value=4.0,
            tributary_width_unit="m",
            dead_load_value=5.0,
            dead_load_unit="kPa",
            # live_load missing -> must NOT default
        )


# ---------------------------------------------------------------------------
# Tributary gravity load tests
# ---------------------------------------------------------------------------


def test_tributary_gravity_loads_with_sdl_and_unfactored_warning() -> None:
    """DL=4.5 kPa, SDL=1.5 kPa, LL=3.0 kPa, width=5.0 m -> total = 9.0 * 5.0 = 45.0 kN/m."""
    pid, rid = new_uuid7(), new_uuid7()
    req = TributaryLoadRequest(
        tributary_width_value=5.0,
        tributary_width_unit="m",
        dead_load_value=4.5,
        dead_load_unit="kPa",
        superimposed_dead_load_value=1.5,
        superimposed_dead_load_unit="kPa",
        live_load_value=3.0,
        live_load_unit="kPa",
        verified_by_user=True,
    )
    env = compile_tributary_gravity_loads(project_id=pid, revision_id=rid, payload=req)

    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert env.outputs["dead_line_load"].value == pytest.approx(22.5)
    assert env.outputs["superimposed_dead_line_load"].value == pytest.approx(7.5)
    assert env.outputs["live_line_load"].value == pytest.approx(15.0)
    assert env.outputs["total_area_load"].value == pytest.approx(9.0)
    assert env.outputs["unfactored_line_load"].value == pytest.approx(45.0)
    assert env.outputs["unfactored_line_load"].unit == "kN/m"

    assert any(
        w.code == "UNFACTORED_SERVICE_LOAD"
        and "unfactored service load" in w.message.lower()
        and "load combination factors require engineer confirmation" in w.message.lower()
        for w in env.warnings
    )
    assert any(w.code == "REVIEW_REQUIRED" for w in env.warnings)


def test_tributary_gravity_loads_without_sdl_warns_omitted() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = TributaryLoadRequest(
        tributary_width_value=4.0,
        tributary_width_unit="m",
        dead_load_value=3.0,
        dead_load_unit="kPa",
        live_load_value=2.0,
        live_load_unit="kPa",
    )
    env = compile_tributary_gravity_loads(project_id=pid, revision_id=rid, payload=req)

    assert "superimposed_dead_line_load" not in env.outputs
    assert env.outputs["unfactored_line_load"].value == pytest.approx(20.0)
    assert any(w.code == "SDL_OMITTED" for w in env.warnings)
    assert any(w.code == "UNFACTORED_SERVICE_LOAD" for w in env.warnings)


def test_tributary_loads_rejects_mismatched_unit() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    req = TributaryLoadRequest(
        tributary_width_value=4.0,
        tributary_width_unit="m",
        dead_load_value=3.0,
        dead_load_unit="kN/m",  # wrong: line load instead of area pressure
        live_load_value=2.0,
        live_load_unit="kPa",
    )
    with pytest.raises(UnitValidationError):
        compile_tributary_gravity_loads(project_id=pid, revision_id=rid, payload=req)


# ---------------------------------------------------------------------------
# Router contract, HTTP 400/501, and auth tests
# ---------------------------------------------------------------------------


def test_structural_router_routes_and_no_opensees_duplication() -> None:
    route_paths = {(r.path, frozenset(r.methods)) for r in structural_router.routes}
    prefix = "/api/v1/projects/{project_id}/revisions/{revision_id}/structural"
    assert (f"{prefix}/checks/beam-2d", frozenset({"POST"})) in route_paths
    assert (f"{prefix}/checks/tributary-loads", frozenset({"POST"})) in route_paths
    assert (f"{prefix}/code-design", frozenset({"POST"})) in route_paths
    assert not any("opensees" in path for path, _ in route_paths)


def test_code_design_returns_honest_501() -> None:
    client = TestClient(_make_test_app())
    pid, rid = new_uuid7(), new_uuid7()
    res = client.post(f"/api/v1/projects/{pid}/revisions/{rid}/structural/code-design")
    assert res.status_code == 501
    assert res.json()["error_code"] == "INTEGRATION_NOT_CONFIGURED"


def test_router_beam_2d_and_tributary_loads_http_flow_and_400_unit_error() -> None:
    pid, rid = new_uuid7(), new_uuid7()
    app = _make_test_app()
    fake_db, fake_user = _make_fake_db_and_user(
        project_id=pid, revision_id=rid, role=UserRole.ENGINEER
    )
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_current_user] = lambda: fake_user
    client = TestClient(app)

    # Valid beam check
    r_ok = client.post(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/checks/beam-2d",
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "kN/m",
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["is_safety_critical"] is True
    assert body["validation_status"] == "ENGINEER_REVIEW_REQUIRED"
    assert _rel_err(body["outputs"]["max_moment"]["value"], 67.5) <= 1e-3
    assert "max_deflection" not in body["outputs"]
    assert fake_db.commit.call_count == 1

    # Invalid unit -> HTTP 400
    r_bad_unit = client.post(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/checks/beam-2d",
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "m",
        },
    )
    assert r_bad_unit.status_code == 400
    assert r_bad_unit.json()["error_code"] == "UNIT_VALIDATION_ERROR"

    # Valid tributary load check
    r_trib = client.post(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/checks/tributary-loads",
        json={
            "tributary_width_value": 5.0,
            "tributary_width_unit": "m",
            "dead_load_value": 4.0,
            "dead_load_unit": "kPa",
            "live_load_value": 3.0,
            "live_load_unit": "kPa",
        },
    )
    assert r_trib.status_code == 200, r_trib.text
    t_body = r_trib.json()
    assert t_body["outputs"]["unfactored_line_load"]["value"] == pytest.approx(35.0)
    assert any(w["code"] == "UNFACTORED_SERVICE_LOAD" for w in t_body["warnings"])


# ---------------------------------------------------------------------------
# NumPy/SciPy 2D Direct Stiffness Method (DSM) Benchmark Tests
# ---------------------------------------------------------------------------


def test_dsm_simply_supported_beam_matches_closed_form_and_classifies() -> None:
    from app.modules.structural.schemas import (
        LoadDirection,
        LoadType,
        MaterialInput,
        MemberInput,
        MemberUniformLoadInput,
        NodeInput,
        ResultClassification,
        SectionInput,
        StructuralModelRequest,
    )
    from app.modules.structural.service import classify_result_label, run_frame_2d_analysis

    pid, rid = new_uuid7(), new_uuid7()
    model = StructuralModelRequest(
        model_name="Benchmark SS Beam",
        is_synthetic_demo=False,
        verified_by_user=True,
        materials=[
            MaterialInput(
                id="M1",
                name="Concrete 30 GPa",
                elastic_modulus_value=30.0,
                elastic_modulus_unit="GPa",
            )
        ],
        sections=[
            SectionInput(
                id="S1",
                name="Rect",
                area_value=0.15,
                area_unit="m**2",
                inertia_value=8.0e-4,
                inertia_unit="m**4",
            )
        ],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True),
            NodeInput(id="N2", x_value=6.0, y_value=0.0, coord_unit="m", restraint_uy=True),
        ],
        members=[
            MemberInput(id="B1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")
        ],
        member_loads=[
            MemberUniformLoadInput(
                id="L1", member_id="B1", w_value=-15.0, load_unit="kN/m", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD
            )
        ],
    )
    env = run_frame_2d_analysis(project_id=pid, revision_id=rid, payload=model)
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert "numpy==" in env.software_engine
    assert "scipy==" in env.software_engine
    assert env.outputs["result_classification"].value == "INDEPENDENTLY_CHECKED"

    sr = env.outputs["support_reactions"].value
    mr = env.outputs["member_results"].value["B1"]
    ic = env.outputs["independent_check"].value
    assert _rel_err(sr["N1"]["ry_kn"], 45.0) <= 1e-6
    assert _rel_err(sr["N2"]["ry_kn"], 45.0) <= 1e-6
    assert _rel_err(mr["max_positive_moment_kn_m"], 67.5) <= 1e-6
    assert _rel_err(mr["midspan_deflection_mm"], -10.546875) <= 1e-6
    assert ic["passed"] is True
    assert ic["max_relative_error_pct"] < 1e-6

    # Engineer approved label takes precedence
    assert (
        classify_result_label(
            is_synthetic_demo=False,
            validation_status=ValidationStatus.APPROVED_BY_ENGINEER,
            outputs={k: v.model_dump() for k, v in env.outputs.items()},
        )
        == ResultClassification.ENGINEER_APPROVED
    )


def test_dsm_cantilever_udl_plus_tip_load_benchmark() -> None:
    """L=4 m, w=10 kN/m down, P=25 kN down at tip, E=25 GPa, I=5e-4 m^4.

    Exact textbook:
    - R_fixed = 10*4 + 25 = 65 kN
    - M_fixed = 10*16/2 + 25*4 = 180 kN*m
    - delta_tip = -(wL^4/(8EI) + PL^3/(3EI)) = -(0.0256 + 0.042666667) m = -68.266667 mm
    """
    from app.modules.structural.schemas import (
        LoadDirection,
        LoadType,
        MaterialInput,
        MemberInput,
        MemberUniformLoadInput,
        NodalLoadInput,
        NodeInput,
        SectionInput,
        StructuralModelRequest,
    )
    from app.modules.structural.service import run_frame_2d_analysis

    model = StructuralModelRequest(
        model_name="Cantilever UDL + Tip Point Load",
        materials=[MaterialInput(id="M1", name="E25", elastic_modulus_value=25.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="S", area_value=0.2, area_unit="m**2", inertia_value=5.0e-4, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=4.0, y_value=0.0, coord_unit="m"),
        ],
        members=[MemberInput(id="C1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
        nodal_loads=[
            NodalLoadInput(id="P1", node_id="N2", fx_value=0.0, fy_value=-25.0, mz_value=0.0, force_unit="kN", moment_unit="kN*m", load_type=LoadType.LIVE)
        ],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="C1", w_value=-10.0, load_unit="kN/m", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD)
        ],
    )
    env = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=model)
    assert env.outputs["result_classification"].value == "CALCULATED"
    sr = env.outputs["support_reactions"].value["N1"]
    disp = env.outputs["node_displacements"].value["N2"]
    assert _rel_err(sr["ry_kn"], 65.0) <= 1e-6
    assert _rel_err(sr["rmz_kn_m"], 180.0) <= 1e-6
    assert _rel_err(disp["uy_mm"], -68.266666667) <= 1e-5


def test_dsm_fixed_fixed_and_propped_cantilever_benchmarks() -> None:
    """Fixed-fixed: M_end=-wL^2/12, M_mid=wL^2/24, delta=wL^4/(384EI).
    Propped cantilever: R_fixed=5wL/8, R_roller=3wL/8, M_fixed=wL^2/8.
    """
    from app.modules.structural.schemas import (
        LoadDirection,
        LoadType,
        MaterialInput,
        MemberInput,
        MemberUniformLoadInput,
        NodeInput,
        SectionInput,
        StructuralModelRequest,
    )
    from app.modules.structural.service import run_frame_2d_analysis

    # Fixed-fixed: L=6m, w=12 kN/m, E=30 GPa, I=1e-3 m^4
    ff = StructuralModelRequest(
        model_name="Fixed-Fixed Beam",
        materials=[MaterialInput(id="M1", name="M", elastic_modulus_value=30.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="S", area_value=0.2, area_unit="m**2", inertia_value=1.0e-3, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=6.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
        ],
        members=[MemberInput(id="B1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="B1", w_value=-12.0, load_unit="kN/m", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD)
        ],
    )
    env_ff = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=ff)
    assert env_ff.outputs["independent_check"].value["passed"] is True
    assert _rel_err(env_ff.outputs["support_reactions"].value["N1"]["rmz_kn_m"], 36.0) <= 1e-6
    mr_ff = env_ff.outputs["member_results"].value["B1"]
    assert _rel_err(mr_ff["max_positive_moment_kn_m"], 18.0) <= 1e-6
    assert _rel_err(mr_ff["min_negative_moment_kn_m"], -36.0) <= 1e-6
    expected_delta_mm = -(12000.0 * 6.0**4 / (384.0 * 30e9 * 1e-3)) * 1000.0
    assert _rel_err(mr_ff["midspan_deflection_mm"], expected_delta_mm) <= 1e-6

    # Propped cantilever: L=8m, w=16 kN/m -> R_fixed=80 kN, R_roller=48 kN, M_fixed=128 kN*m
    prop = StructuralModelRequest(
        model_name="Propped Cantilever",
        materials=[MaterialInput(id="M1", name="M", elastic_modulus_value=30.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="S", area_value=0.2, area_unit="m**2", inertia_value=1.0e-3, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=8.0, y_value=0.0, coord_unit="m", restraint_uy=True),
        ],
        members=[MemberInput(id="B1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="B1", w_value=-16.0, load_unit="kN/m", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD)
        ],
    )
    env_prop = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=prop)
    assert env_prop.outputs["independent_check"].value["passed"] is True
    assert _rel_err(env_prop.outputs["support_reactions"].value["N1"]["ry_kn"], 80.0) <= 1e-6
    assert _rel_err(env_prop.outputs["support_reactions"].value["N2"]["ry_kn"], 48.0) <= 1e-6
    assert _rel_err(env_prop.outputs["support_reactions"].value["N1"]["rmz_kn_m"], 128.0) <= 1e-6


def test_dsm_symmetric_portal_frame_kleinlogel_and_demo_models() -> None:
    """Verify both demonstration presets and Kleinlogel inextensible-limit portal frame check."""
    from app.modules.structural.frame_solver import build_demonstration_models
    from app.modules.structural.schemas import (
        LoadDirection,
        LoadType,
        MaterialInput,
        MemberInput,
        MemberUniformLoadInput,
        NodeInput,
        SectionInput,
        StructuralModelRequest,
    )
    from app.modules.structural.service import run_frame_2d_analysis

    demos = build_demonstration_models()
    assert len(demos) == 2
    for demo in demos:
        assert demo.model.is_synthetic_demo is True
        env = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=demo.model)
        assert env.is_synthetic_demo is True
        assert env.outputs["result_classification"].value == "DEMONSTRATION"
        assert env.outputs["equilibrium"].value["passed"] is True
        sr = env.outputs["support_reactions"].value
        if demo.id == "demo-portal-frame-2d":
            total_ry = sum(r["ry_kn"] for r in sr.values())
            total_rx = sum(r["rx_kn"] for r in sr.values())
            assert _rel_err(total_ry, 108.0) <= 1e-6
            assert _rel_err(total_rx, -20.0) <= 1e-6

    # Symmetric fixed-base portal frame (high EA to match textbook inextensible formula):
    # L = 6m, h = 4m, w = 20 kN/m, Ic = Ib = 1e-3 m^4, k = (Ib/L)/(Ic/h) = 4/6 = 2/3
    # Textbook horizontal thrust H = w*L^2 / (4*h*(k+2)) = 720 / (16 * 8/3) = 16.875 kN
    span, h, w = 6.0, 4.0, 20.0
    k_ratio = (1.0 / span) / (1.0 / h)
    h_ref = w * span * span / (4.0 * h * (k_ratio + 2.0))
    pf = StructuralModelRequest(
        model_name="Kleinlogel Portal Frame Benchmark",
        materials=[MaterialInput(id="M1", name="E30", elastic_modulus_value=30.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="Inextensible", area_value=10.0, area_unit="m**2", inertia_value=1.0e-3, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=0.0, y_value=h, coord_unit="m"),
            NodeInput(id="N3", x_value=span, y_value=h, coord_unit="m"),
            NodeInput(id="N4", x_value=span, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
        ],
        members=[
            MemberInput(id="C1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1"),
            MemberInput(id="B1", start_node_id="N2", end_node_id="N3", material_id="M1", section_id="S1"),
            MemberInput(id="C2", start_node_id="N4", end_node_id="N3", material_id="M1", section_id="S1"),
        ],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="B1", w_value=-w, load_unit="kN/m", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD)
        ],
    )
    env_pf = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=pf)
    sr_pf = env_pf.outputs["support_reactions"].value
    assert _rel_err(sr_pf["N1"]["rx_kn"], h_ref) <= 1e-3
    assert _rel_err(sr_pf["N4"]["rx_kn"], -h_ref) <= 1e-3
    assert _rel_err(sr_pf["N1"]["ry_kn"], 60.0) <= 1e-5
    assert _rel_err(sr_pf["N4"]["ry_kn"], 60.0) <= 1e-5


def test_dsm_inclined_member_rotation_invariance_and_imperial_units() -> None:
    import math

    from app.modules.structural.schemas import (
        LoadDirection,
        LoadType,
        MaterialInput,
        MemberInput,
        MemberUniformLoadInput,
        NodeInput,
        SectionInput,
        StructuralModelRequest,
    )
    from app.modules.structural.service import run_frame_2d_analysis

    # 30-degree inclined cantilever of length L = 5 m with LOCAL_PERP load w = -10 kN/m
    length = 5.0
    th = math.radians(30.0)
    inclined = StructuralModelRequest(
        model_name="Inclined 30deg Cantilever",
        materials=[MaterialInput(id="M1", name="E", elastic_modulus_value=200.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="S", area_value=0.01, area_unit="m**2", inertia_value=2.0e-4, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=length * math.cos(th), y_value=length * math.sin(th), coord_unit="m"),
        ],
        members=[MemberInput(id="M1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="M1", w_value=-10.0, load_unit="kN/m", direction=LoadDirection.LOCAL_PERP, load_type=LoadType.OTHER)
        ],
    )
    env = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=inclined)
    mr = env.outputs["member_results"].value["M1"]
    tip = env.outputs["node_displacements"].value["N2"]
    assert _rel_err(mr["end_forces_local"]["start_shear_kn"], 50.0) <= 1e-6
    assert _rel_err(mr["end_forces_local"]["start_moment_kn_m"], 125.0) <= 1e-6
    delta_expected_mm = (10000.0 * length**4 / (8.0 * 200e9 * 2e-4)) * 1000.0
    assert _rel_err(math.hypot(tip["ux_mm"], tip["uy_mm"]), delta_expected_mm) <= 1e-5

    # Imperial units SS beam: L=20 ft, w=1 kip/ft, E=4000 ksi, A=200 in^2, I=20000 in^4
    imp = StructuralModelRequest(
        model_name="Imperial SS Beam",
        materials=[MaterialInput(id="M1", name="E", elastic_modulus_value=4000.0, elastic_modulus_unit="ksi")],
        sections=[SectionInput(id="S1", name="S", area_value=200.0, area_unit="in**2", inertia_value=20000.0, inertia_unit="in**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="ft", restraint_ux=True, restraint_uy=True),
            NodeInput(id="N2", x_value=20.0, y_value=0.0, coord_unit="ft", restraint_uy=True),
        ],
        members=[MemberInput(id="B1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
        member_loads=[
            MemberUniformLoadInput(id="W1", member_id="B1", w_value=-1.0, load_unit="kip/ft", direction=LoadDirection.GLOBAL_Y, load_type=LoadType.DEAD)
        ],
    )
    env_imp = run_frame_2d_analysis(project_id=new_uuid7(), revision_id=new_uuid7(), payload=imp)
    assert env_imp.outputs["independent_check"].value["passed"] is True
    assert _rel_err(env_imp.outputs["support_reactions"].value["N1"]["ry_kn"], 44.48221615) <= 1e-4


def test_stage2_validation_catches_mechanism_units_and_missing_refs() -> None:
    from app.modules.structural.frame_solver import validate_structural_model
    from app.modules.structural.schemas import (
        MaterialInput,
        MemberInput,
        NodeInput,
        SectionInput,
        StructuralModelRequest,
    )

    # Empty model
    empty_rep, norm = validate_structural_model(StructuralModelRequest(model_name="Empty"))
    assert empty_rep.is_valid is False
    assert norm is None
    codes = {e.code for e in empty_rep.errors}
    assert {"MISSING_MATERIALS", "MISSING_SECTIONS", "INSUFFICIENT_NODES", "MISSING_MEMBERS"}.issubset(codes)

    # Unstable mechanism (horizontal motion unrestrained — two vertical rollers only)
    mech = StructuralModelRequest(
        model_name="Unstable Rollers",
        materials=[MaterialInput(id="M1", name="E", elastic_modulus_value=30.0, elastic_modulus_unit="GPa")],
        sections=[SectionInput(id="S1", name="S", area_value=0.1, area_unit="m**2", inertia_value=1e-3, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_uy=True),
            NodeInput(id="N2", x_value=6.0, y_value=0.0, coord_unit="m", restraint_uy=True),
        ],
        members=[MemberInput(id="B1", start_node_id="N1", end_node_id="N2", material_id="M1", section_id="S1")],
    )
    mech_rep, _ = validate_structural_model(mech)
    assert mech_rep.is_valid is False
    assert any(e.code in {"INSUFFICIENT_RESTRAINTS", "UNSTABLE_OR_ILL_CONDITIONED"} for e in mech_rep.errors)

    # Invalid Pint units & dangling ref
    bad = StructuralModelRequest(
        model_name="Bad Units",
        materials=[MaterialInput(id="M1", name="E", elastic_modulus_value=30.0, elastic_modulus_unit="m")],
        sections=[SectionInput(id="S1", name="S", area_value=0.1, area_unit="kN", inertia_value=1e-3, inertia_unit="m**4")],
        nodes=[
            NodeInput(id="N1", x_value=0.0, y_value=0.0, coord_unit="m", restraint_ux=True, restraint_uy=True, restraint_rz=True),
            NodeInput(id="N2", x_value=0.0, y_value=0.0, coord_unit="m"),
        ],
        members=[MemberInput(id="B1", start_node_id="N1", end_node_id="MISSING", material_id="M1", section_id="S1")],
    )
    bad_rep, _ = validate_structural_model(bad)
    assert bad_rep.is_valid is False
    bad_codes = {e.code for e in bad_rep.errors}
    assert {"INVALID_MATERIAL_UNIT", "INVALID_SECTION_AREA_UNIT", "COINCIDENT_NODES", "DANGLING_MEMBER_REFERENCE"}.issubset(bad_codes)


def test_engine_capabilities_reports_honest_openseespy_and_routes() -> None:
    from app.modules.structural.service import get_engine_capabilities

    caps = get_engine_capabilities()
    assert caps.openseespy["available"] is False
    assert caps.code_design["available"] is False
    assert any(e["id"] == "dsm_2d_euler_bernoulli" and e["status"] == "AVAILABLE" for e in caps.active_engines)

    route_paths = {(r.path, frozenset(r.methods)) for r in structural_router.routes}
    prefix = "/api/v1/projects/{project_id}/revisions/{revision_id}/structural"
    assert (f"{prefix}/engines", frozenset({"GET"})) in route_paths
    assert (f"{prefix}/demonstrations", frozenset({"GET"})) in route_paths
    assert (f"{prefix}/model/validate", frozenset({"POST"})) in route_paths
    assert (f"{prefix}/model/analyze", frozenset({"POST"})) in route_paths
    assert (f"{prefix}/runs", frozenset({"GET"})) in route_paths
    assert (f"{prefix}/runs/{{calc_run_id}}/report", frozenset({"GET"})) in route_paths


def test_router_dsm_validate_analyze_and_report_html_markdown_json() -> None:
    from app.modules.structural.frame_solver import build_demonstration_models
    from app.modules.validation.models import CalcRun

    pid, rid = new_uuid7(), new_uuid7()
    app = _make_test_app()
    fake_db, fake_user = _make_fake_db_and_user(
        project_id=pid, revision_id=rid, role=UserRole.ENGINEER
    )
    stored_runs: dict[uuid.UUID, CalcRun] = {}

    def _add_side_effect(obj: object) -> None:
        if isinstance(obj, CalcRun):
            stored_runs[obj.id] = obj

    orig_get = fake_db.get.side_effect

    def _get_side_effect(model: object, key: object) -> object | None:
        if model is CalcRun:
            return stored_runs.get(key)  # type: ignore[arg-type]
        return orig_get(model, key)

    fake_db.add.side_effect = _add_side_effect
    fake_db.get.side_effect = _get_side_effect
    fake_db.scalars.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_current_user] = lambda: fake_user
    client = TestClient(app)

    # Capabilities & demo listing
    assert client.get(f"/api/v1/projects/{pid}/revisions/{rid}/structural/engines").status_code == 200
    r_demos = client.get(f"/api/v1/projects/{pid}/revisions/{rid}/structural/demonstrations")
    assert r_demos.status_code == 200
    demo_model = r_demos.json()[0]["model"]
    # Inject HTML-like model name to verify escaping in HTML report
    demo_model["model_name"] = "Demo <script>alert(1)</script> Beam"

    # Stage 2 validate
    r_val = client.post(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/model/validate", json=demo_model
    )
    assert r_val.status_code == 200, r_val.text
    assert r_val.json()["ready_for_analysis"] is True

    # Stage 3 analyze
    r_run = client.post(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/model/analyze", json=demo_model
    )
    assert r_run.status_code == 200, r_run.text
    run_id = r_run.json()["calc_run_id"]
    assert r_run.json()["is_synthetic_demo"] is True
    assert r_run.json()["outputs"]["result_classification"]["value"] == "DEMONSTRATION"

    # Stage 4 report in HTML, Markdown, and JSON
    r_html = client.get(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/runs/{run_id}/report?format=html"
    )
    assert r_html.status_code == 200
    assert "DEMONSTRATION" in r_html.text
    assert "not certified construction designs" in r_html.text.lower()
    assert "<script>alert(1)</script>" not in r_html.text

    r_md = client.get(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/runs/{run_id}/report?format=markdown"
    )
    assert r_md.status_code == 200
    assert "CivilAI Structural Calculation Report" in r_md.text

    r_json = client.get(
        f"/api/v1/projects/{pid}/revisions/{rid}/structural/runs/{run_id}/report?format=json"
    )
    assert r_json.status_code == 200
    assert r_json.json()["result_classification"] == "DEMONSTRATION"

    # Verify demo builder returns clean fresh objects
    assert len(build_demonstration_models()) == 2

