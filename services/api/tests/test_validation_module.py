"""Unit tests for the validation module: approval gate rules, schemas, service, and router."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.errors import CivilAIError, register_exception_handlers
from app.core.ids import new_uuid7
from app.modules.projects.models import AuditEvent, ProjectMember, User
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.modules.validation.router import router
from app.modules.validation.schemas import ApprovalDecisionRequest
from app.modules.validation.service import (
    enforce_decision_rules,
    persist_calc_run,
)
from app.shared.enums import DataOrigin, ModuleName, UserRole, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)

SAMPLE_HASH = "a" * 64
OTHER_HASH = "b" * 64


def _make_envelope(*, linked_element_ids=None) -> CalculationEnvelope:
    pid = new_uuid7()
    rid = new_uuid7()
    cid = new_uuid7()
    uid = new_uuid7()
    inputs = {
        "span": InputValue(
            value=6.0,
            unit="m",
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
        "uniform_load": InputValue(
            value=15.0,
            unit="kN/m",
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=True,
        ),
    }
    inputs_hash = compute_inputs_hash(
        revision_id=rid,
        method_name="simply_supported_beam_euler_bernoulli_2d",
        method_version="1.0.0",
        inputs=inputs,
    )
    return CalculationEnvelope(
        calc_run_id=cid,
        project_id=pid,
        revision_id=rid,
        module=ModuleName.STRUCTURAL,
        method_name="simply_supported_beam_euler_bernoulli_2d",
        method_version="1.0.0",
        standard_ref=None,
        software_engine="scipy==1.x;pint==0.x",
        inputs=inputs,
        outputs={"max_moment": OutputValue(value=67.5, unit="kN*m", formula_note="w*L^2/8")},
        assumptions=["Linear-elastic prismatic 1D beam"],
        limitations=["Does not perform code capacity design"],
        warnings=[WarningItem(code="REVIEW_REQUIRED", message="Engineer review required.")],
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stale_reason=None,
        linked_element_ids=linked_element_ids or [],
        executed_by=uid,
        executed_at=datetime.now(UTC),
    )


def _make_user(role: UserRole, license_ref: str | None = None) -> User:
    return User(
        id=new_uuid7(),
        email=f"{role.value.lower()}@example.com",
        full_name=f"Test {role.value}",
        password_hash="hashed",
        global_role=role,
        license_ref=license_ref,
        is_active=True,
    )


def _make_calc_run(
    *,
    project_id=None,
    status: ValidationStatus = ValidationStatus.ENGINEER_REVIEW_REQUIRED,
    is_safety_critical: bool = True,
    inputs_hash: str = SAMPLE_HASH,
) -> CalcRun:
    return CalcRun(
        id=new_uuid7(),
        project_id=project_id or new_uuid7(),
        revision_id=new_uuid7(),
        module=ModuleName.STRUCTURAL,
        method_name="simply_supported_beam_euler_bernoulli_2d",
        method_version="1.0.0",
        standard_ref=None,
        software_engine="unit-test",
        inputs_json={"span": {"value": 6.0, "unit": "m", "source": "USER_MANUAL_INPUT"}},
        outputs_json={"max_moment": {"value": 67.5, "unit": "kN*m"}},
        assumptions_json=["Test assumption"],
        limitations_json=["Test limitation"],
        warnings_json=[],
        inputs_hash=inputs_hash,
        is_safety_critical=is_safety_critical,
        is_synthetic_demo=False,
        validation_status=status,
        stale_reason=None,
        executed_by=new_uuid7(),
        executed_at=datetime.now(UTC),
    )


@pytest.mark.parametrize(
    "role",
    [UserRole.OWNER, UserRole.COORDINATOR, UserRole.ESTIMATOR, UserRole.VIEWER],
)
def test_non_engineer_roles_rejected_403_on_safety_critical_approval(role: UserRole) -> None:
    with pytest.raises(CivilAIError) as exc_info:
        enforce_decision_rules(
            is_safety_critical=True,
            current_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
            stored_inputs_hash=SAMPLE_HASH,
            reviewer_role=role,
            reviewed_inputs_hash=SAMPLE_HASH,
            rationale="Looks fine to me.",
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.error_code == "FORBIDDEN_ROLE"


def test_engineer_allowed_with_matching_inputs_hash() -> None:
    enforce_decision_rules(
        is_safety_critical=True,
        current_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stored_inputs_hash=SAMPLE_HASH,
        reviewer_role=UserRole.ENGINEER,
        reviewed_inputs_hash=SAMPLE_HASH,
        rationale="Independent hand check confirms equilibrium and deflection limits.",
    )


def test_engineer_allowed_with_uppercase_matching_inputs_hash() -> None:
    enforce_decision_rules(
        is_safety_critical=True,
        current_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stored_inputs_hash=SAMPLE_HASH.lower(),
        reviewer_role=UserRole.ENGINEER,
        reviewed_inputs_hash=SAMPLE_HASH.upper(),
        rationale="Hash case differs but digest matches.",
    )


def test_mismatched_inputs_hash_rejected_409() -> None:
    with pytest.raises(CivilAIError) as exc_info:
        enforce_decision_rules(
            is_safety_critical=True,
            current_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
            stored_inputs_hash=SAMPLE_HASH,
            reviewer_role=UserRole.ENGINEER,
            reviewed_inputs_hash=OTHER_HASH,
            rationale="Reviewed previous calculation inputs.",
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.error_code == "INPUTS_HASH_MISMATCH"


@pytest.mark.parametrize(
    "blocked_status",
    [
        ValidationStatus.STALE_SUPERSEDED,
        ValidationStatus.VERIFICATION_FAILED,
        ValidationStatus.NOT_RUN,
        ValidationStatus.REJECTED_BY_ENGINEER,
    ],
)
def test_invalid_status_rejected_409(blocked_status: ValidationStatus) -> None:
    with pytest.raises(CivilAIError) as exc_info:
        enforce_decision_rules(
            is_safety_critical=True,
            current_status=blocked_status,
            stored_inputs_hash=SAMPLE_HASH,
            reviewer_role=UserRole.ENGINEER,
            reviewed_inputs_hash=SAMPLE_HASH,
            rationale="Attempting decision on non-decidable state.",
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.error_code == "INVALID_STATE_FOR_APPROVAL"


@pytest.mark.parametrize("blank_rationale", ["", "   ", "\t\n  "])
def test_blank_rationale_rejected_400(blank_rationale: str) -> None:
    with pytest.raises(CivilAIError) as exc_info:
        enforce_decision_rules(
            is_safety_critical=True,
            current_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
            stored_inputs_hash=SAMPLE_HASH,
            reviewer_role=UserRole.ENGINEER,
            reviewed_inputs_hash=SAMPLE_HASH,
            rationale=blank_rationale,
        )
    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "RATIONALE_REQUIRED"


def test_non_safety_critical_allows_non_engineer_with_valid_inputs() -> None:
    enforce_decision_rules(
        is_safety_critical=False,
        current_status=ValidationStatus.DRAFT_COMPUTED,
        stored_inputs_hash=SAMPLE_HASH,
        reviewer_role=UserRole.COORDINATOR,
        reviewed_inputs_hash=SAMPLE_HASH,
        rationale="Reviewed non-safety-critical summary output.",
    )


def test_approval_decision_request_schema_validation() -> None:
    valid = ApprovalDecisionRequest(
        decision="APPROVED_BY_ENGINEER",
        reviewed_inputs_hash=SAMPLE_HASH,
        rationale="Verified against hand calculation.",
    )
    assert valid.decision == "APPROVED_BY_ENGINEER"

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest(
            decision="DRAFT_COMPUTED",  # type: ignore[arg-type]
            reviewed_inputs_hash=SAMPLE_HASH,
            rationale="Invalid decision value.",
        )

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest(
            decision="APPROVED_BY_ENGINEER",
            reviewed_inputs_hash="short-hash",
            rationale="Invalid hash length.",
        )

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest(
            decision="APPROVED_BY_ENGINEER",
            reviewed_inputs_hash="z" * 64,
            rationale="Non-hex characters in hash.",
        )

    with pytest.raises(ValidationError):
        ApprovalDecisionRequest(
            decision="REJECTED_BY_ENGINEER",
            reviewed_inputs_hash=SAMPLE_HASH,
            rationale="No",
        )


def test_persist_calc_run_adds_run_and_deduplicated_elements() -> None:
    el1 = new_uuid7()
    el2 = new_uuid7()
    envelope = _make_envelope(linked_element_ids=[el1, el2, el1])
    db = MagicMock()

    calc_run = persist_calc_run(db, envelope)

    assert isinstance(calc_run, CalcRun)
    assert calc_run.id == envelope.calc_run_id
    assert calc_run.project_id == envelope.project_id
    assert calc_run.revision_id == envelope.revision_id
    assert calc_run.inputs_hash == envelope.inputs_hash
    assert calc_run.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert calc_run.inputs_json["span"]["value"] == 6.0
    assert calc_run.outputs_json["max_moment"]["value"] == 67.5
    assert calc_run.warnings_json[0]["code"] == "REVIEW_REQUIRED"

    added = [call.args[0] for call in db.add.call_args_list]
    assert isinstance(added[0], CalcRun)
    element_links = [obj for obj in added if isinstance(obj, CalcRunElement)]
    assert [link.element_id for link in element_links] == [el1, el2]
    assert db.flush.call_count == 2
    assert db.commit.call_count == 0


def test_router_exposes_expected_routes() -> None:
    routes = {
        (method, route.path)
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert ("GET", "/api/v1/projects/{project_id}/calc-runs/{calc_run_id}") in routes
    assert ("GET", "/api/v1/projects/{project_id}/review-queue") in routes
    assert ("POST", "/api/v1/projects/{project_id}/calc-runs/{calc_run_id}/decisions") in routes


def _build_test_client(user: User, member_role: UserRole, calc_run: CalcRun) -> tuple[TestClient, MagicMock]:
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(router)

    db = MagicMock()
    member = ProjectMember(project_id=calc_run.project_id, user_id=user.id, role=member_role)

    def _get_side_effect(model, ident):
        if model is ProjectMember and ident == (calc_run.project_id, user.id):
            return member
        if model is CalcRun and ident == calc_run.id:
            return calc_run
        return None

    def _refresh_side_effect(obj):
        if isinstance(obj, ApprovalRecord) and obj.decided_at is None:
            obj.decided_at = datetime.now(UTC)

    db.get.side_effect = _get_side_effect
    db.refresh.side_effect = _refresh_side_effect

    test_app.dependency_overrides[get_current_user] = lambda: user
    test_app.dependency_overrides[get_db] = lambda: db
    return TestClient(test_app), db


def test_decision_endpoint_engineer_approved_updates_status_and_logs_audit() -> None:
    engineer = _make_user(UserRole.ENGINEER, license_ref="PE-12345")
    calc_run = _make_calc_run()
    client, db = _build_test_client(engineer, UserRole.ENGINEER, calc_run)

    res = client.post(
        f"/api/v1/projects/{calc_run.project_id}/calc-runs/{calc_run.id}/decisions",
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": SAMPLE_HASH,
            "rationale": "Verified beam equilibrium and assumptions.",
        },
    )

    assert res.status_code == 201
    body = res.json()
    assert body["decision"] == "APPROVED_BY_ENGINEER"
    assert body["reviewer_role"] == "ENGINEER"
    assert body["license_ref_snapshot"] == "PE-12345"
    assert body["reviewed_inputs_hash"] == SAMPLE_HASH
    assert calc_run.validation_status == ValidationStatus.APPROVED_BY_ENGINEER

    added = [call.args[0] for call in db.add.call_args_list]
    assert any(isinstance(obj, ApprovalRecord) for obj in added)
    audit_events = [obj for obj in added if isinstance(obj, AuditEvent)]
    assert len(audit_events) == 1
    assert audit_events[0].action == "CALC_RUN_APPROVED_BY_ENGINEER"
    assert audit_events[0].module == ModuleName.VALIDATION
    assert db.commit.call_count == 1


@pytest.mark.parametrize(
    "role",
    [UserRole.OWNER, UserRole.COORDINATOR, UserRole.ESTIMATOR, UserRole.VIEWER],
)
def test_decision_endpoint_rejects_non_engineer_on_safety_critical(role: UserRole) -> None:
    user = _make_user(role)
    calc_run = _make_calc_run()
    client, db = _build_test_client(user, role, calc_run)

    res = client.post(
        f"/api/v1/projects/{calc_run.project_id}/calc-runs/{calc_run.id}/decisions",
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": SAMPLE_HASH,
            "rationale": "Attempting unauthorized approval.",
        },
    )

    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN_ROLE"
    assert db.commit.call_count == 0


def test_decision_endpoint_rejects_whitespace_rationale_with_400() -> None:
    engineer = _make_user(UserRole.ENGINEER, license_ref="PE-12345")
    calc_run = _make_calc_run()
    client, db = _build_test_client(engineer, UserRole.ENGINEER, calc_run)

    res = client.post(
        f"/api/v1/projects/{calc_run.project_id}/calc-runs/{calc_run.id}/decisions",
        json={
            "decision": "REJECTED_BY_ENGINEER",
            "reviewed_inputs_hash": SAMPLE_HASH,
            "rationale": "     ",
        },
    )

    assert res.status_code == 400
    assert res.json()["error_code"] == "RATIONALE_REQUIRED"
    assert db.commit.call_count == 0
