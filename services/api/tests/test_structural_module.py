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
