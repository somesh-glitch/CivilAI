"""Stage 1 core tests: health, correlation IDs, UUIDv7, Pint units, envelope, RBAC, honest 501."""

from fastapi.testclient import TestClient

from app.core.ids import new_uuid7
from app.core.security import (
    can_approve_safety_critical,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.main import app
from app.shared.enums import DataOrigin, ModuleName, UserRole, ValidationStatus
from app.shared.envelope import CalculationEnvelope, InputValue, OutputValue, compute_inputs_hash
from app.shared.units import UnitValidationError, check_unit_compatible, convert_quantity

client = TestClient(app)


def test_health_endpoint_returns_correlation_id_and_honest_deps() -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert "X-Correlation-ID" in res.headers
    body = res.json()
    assert body["service"] == "civilai-api"
    assert body["dependencies"]["opensees_worker"]["status"] == "NOT_CONFIGURED"
    assert body["dependencies"]["photogrammetry_worker"]["status"] == "NOT_CONFIGURED"
    assert body["dependencies"]["llm_provider"]["status"] == "NOT_CONFIGURED"


def test_uuid7_version_and_uniqueness() -> None:
    u1 = new_uuid7()
    u2 = new_uuid7()
    assert u1 != u2
    assert u1.version == 7
    assert u2.version == 7


def test_pint_unit_conversion_and_rejection() -> None:
    assert abs(convert_quantity(6.0, "m", "mm") - 6000.0) < 1e-9
    assert abs(convert_quantity(15.0, "kN/m", "N/m") - 15000.0) < 1e-6
    assert check_unit_compatible("kPa", "N/m**2") is True
    assert check_unit_compatible("m", "kN") is False

    try:
        convert_quantity(10.0, "m", "kN")
        raise AssertionError("Expected UnitValidationError for incompatible units")
    except UnitValidationError:
        pass


def test_calculation_envelope_hash_deterministic() -> None:
    pid = new_uuid7()
    rid = new_uuid7()
    cid = new_uuid7()
    inputs = {
        "span": InputValue(value=6.0, unit="m", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=True),
        "uniform_load": InputValue(value=15.0, unit="kN/m", source=DataOrigin.USER_MANUAL_INPUT, verified_by_user=True),
    }
    h1 = compute_inputs_hash(revision_id=rid, method_name="beam_2d", method_version="1.0.0", inputs=inputs)
    h2 = compute_inputs_hash(revision_id=rid, method_name="beam_2d", method_version="1.0.0", inputs=inputs)
    assert h1 == h2
    assert len(h1) == 64

    env = CalculationEnvelope(
        calc_run_id=cid,
        project_id=pid,
        revision_id=rid,
        module=ModuleName.STRUCTURAL,
        method_name="beam_2d",
        method_version="1.0.0",
        software_engine="test-contract",
        inputs=inputs,
        outputs={"max_moment": OutputValue(value=67.5, unit="kN*m", formula_note="w*L^2/8")},
        assumptions=["Schema contract test only"],
        limitations=["Not a real project calculation"],
        inputs_hash=h1,
        is_safety_critical=True,
        is_synthetic_demo=True,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
    )
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED


def test_security_password_jwt_and_rbac_gate() -> None:
    pw_hash = hash_password("StrongTestPass!123")
    assert verify_password("StrongTestPass!123", pw_hash) is True
    assert verify_password("WrongPassword", pw_hash) is False

    token = create_access_token(subject="user-1", role=UserRole.ENGINEER)
    claims = decode_access_token(token)
    assert claims["sub"] == "user-1"
    assert claims["role"] == "ENGINEER"

    assert can_approve_safety_critical(UserRole.ENGINEER) is True
    assert can_approve_safety_critical(UserRole.OWNER) is False
    assert can_approve_safety_critical(UserRole.COORDINATOR) is False
    assert can_approve_safety_critical(UserRole.ESTIMATOR) is False
    assert can_approve_safety_critical(UserRole.VIEWER) is False


def test_planned_integrations_return_honest_501() -> None:
    r1 = client.post("/api/v1/projects/p1/revisions/r1/structural/opensees/analyze")
    assert r1.status_code == 501
    assert r1.json()["error_code"] == "INTEGRATION_NOT_CONFIGURED"

    r2 = client.post("/api/v1/projects/p1/revisions/r1/photogrammetry/datasets/d1/reconstruct")
    assert r2.status_code == 501
    assert r2.json()["error_code"] == "INTEGRATION_NOT_CONFIGURED"
