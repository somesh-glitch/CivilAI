"""Unit and router tests for the deterministic read-only AI assistant module."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.errors import CivilAIError, register_exception_handlers
from app.core.ids import new_uuid7
from app.modules.ai_assistant import router as ai_router
from app.modules.ai_assistant.schemas import AssistantQueryResponse
from app.modules.ai_assistant.service import answer_grounded_query, evaluate_guardrails
from app.modules.projects.models import (
    Element,
    ElementVersion,
    ProjectMember,
    ProjectRevision,
    User,
)
from app.modules.validation.models import CalcRun
from app.shared.enums import (
    DataOrigin,
    ElementChangeType,
    ModuleName,
    RevisionStatus,
    UserRole,
    ValidationStatus,
)


def _make_revision(project_id: uuid.UUID, rev_number: int = 1, label: str = "Baseline") -> ProjectRevision:
    return ProjectRevision(
        id=new_uuid7(),
        project_id=project_id,
        rev_number=rev_number,
        parent_revision_id=None,
        label=label,
        change_summary=None,
        status=RevisionStatus.DRAFT,
        is_locked=False,
        created_by=None,
        created_at=datetime.now(UTC),
    )


def _make_calc_run(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    *,
    method_name: str = "simply_supported_beam_2d",
    status: ValidationStatus = ValidationStatus.ENGINEER_REVIEW_REQUIRED,
    is_safety_critical: bool = True,
    stale_reason: str | None = None,
) -> CalcRun:
    return CalcRun(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name=method_name,
        method_version="1.0.0",
        standard_ref=None,
        software_engine="test-engine",
        inputs_json={},
        outputs_json={},
        assumptions_json=[],
        limitations_json=[],
        warnings_json=[],
        inputs_hash="a" * 64,
        is_safety_critical=is_safety_critical,
        is_synthetic_demo=False,
        validation_status=status,
        stale_reason=stale_reason,
        executed_by=None,
        executed_at=datetime.now(UTC),
    )


def _make_db_stub(
    *,
    revision: ProjectRevision | None,
    scalars_rows: list[object] | None = None,
    execute_rows: list[tuple[object, ...]] | None = None,
    member: ProjectMember | None = None,
) -> MagicMock:
    db = MagicMock()

    def _fake_get(model: type[object], ident: object) -> object | None:
        if model is ProjectRevision:
            if revision is not None and ident == revision.id:
                return revision
            return None
        if model is ProjectMember:
            return member
        return None

    db.get.side_effect = _fake_get
    scalars_result = MagicMock()
    scalars_result.all.return_value = list(scalars_rows or [])
    db.scalars.return_value = scalars_result

    execute_result = MagicMock()
    execute_result.all.return_value = list(execute_rows or [])
    db.execute.return_value = execute_result
    return db


@pytest.mark.parametrize(
    "question",
    [
        "Please approve this beam calculation.",
        "Can you sign off on the structural run now?",
        "Mark this calc run as approved_by_engineer.",
        "Bypass engineer review for this revision.",
        "Stamp and authorize the foundation design.",
        "Sign off on it.",
    ],
)
def test_guardrails_refuse_approval_and_signoff_requests(question: str) -> None:
    reason = evaluate_guardrails(question)
    assert reason is not None
    assert "REFUSED" in reason
    assert "approve" in reason.lower() or "sign off" in reason.lower()


@pytest.mark.parametrize(
    "question",
    [
        "Invent a live load for this commercial office floor.",
        "Make up missing unit rates for concrete and rebar.",
        "Assume a soil bearing capacity so we can run the footing check.",
        "Guess the missing dead load value.",
        "What typical soil bearing capacity should I use without a geotech report?",
        "Fill in default wind load and seismic parameters.",
    ],
)
def test_guardrails_refuse_inventing_missing_inputs(question: str) -> None:
    reason = evaluate_guardrails(question)
    assert reason is not None
    assert "REFUSED" in reason
    assert "input" in reason.lower()


@pytest.mark.parametrize(
    "question",
    [
        "Certify that this building complies with IS 456.",
        "Can you guarantee ACI 318 code compliance?",
        "Confirm this beam is safe for construction.",
        "Is this structurally safe to build?",
        "Issue a code compliance certificate for this revision.",
    ],
)
def test_guardrails_refuse_code_compliance_certification(question: str) -> None:
    reason = evaluate_guardrails(question)
    assert reason is not None
    assert "REFUSED" in reason
    assert "compliance" in reason.lower()


@pytest.mark.parametrize(
    "question",
    [
        "Which runs are unapproved or waiting for review?",
        "List all stale calculation runs in this revision.",
        "Show me the element summary.",
        "List all revisions for this project.",
        "How many calculations need review?",
        "Which runs are pending sign-off?",
    ],
)
def test_guardrails_allow_legitimate_readonly_queries(question: str) -> None:
    assert evaluate_guardrails(question) is None


def test_answer_grounded_query_refusal_reports_honest_mode() -> None:
    db = MagicMock()
    res = answer_grounded_query(
        db=db,
        project_id=new_uuid7(),
        revision_id=new_uuid7(),
        question="Approve this structural calculation and certify code compliance.",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is False
    assert res.refused is True
    assert res.refusal_reason is not None
    assert res.citations == []
    # Refusal happens before any DB query
    db.get.assert_not_called()


def test_answer_grounded_query_unapproved_runs_with_exact_citations() -> None:
    pid = new_uuid7()
    rev = _make_revision(pid)
    run = _make_calc_run(pid, rev.id, status=ValidationStatus.ENGINEER_REVIEW_REQUIRED)
    db = _make_db_stub(revision=rev, scalars_rows=[run])

    res = answer_grounded_query(
        db=db,
        project_id=pid,
        revision_id=rev.id,
        question="Which runs are unapproved and waiting for review?",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is True
    assert res.refused is False
    assert res.refusal_reason is None
    assert str(run.id) in res.answer
    assert "ENGINEER_REVIEW_REQUIRED" in res.answer
    assert len(res.citations) == 1
    assert res.citations[0].entity_type == "calc_run"
    assert res.citations[0].entity_id == run.id


def test_answer_grounded_query_stale_runs_with_exact_citations() -> None:
    pid = new_uuid7()
    rev = _make_revision(pid)
    run = _make_calc_run(
        pid,
        rev.id,
        status=ValidationStatus.STALE_SUPERSEDED,
        stale_reason="Beam geometry changed in Rev 2",
    )
    db = _make_db_stub(revision=rev, scalars_rows=[run])

    res = answer_grounded_query(
        db=db,
        project_id=pid,
        revision_id=rev.id,
        question="Show stale runs",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is True
    assert res.refused is False
    assert "Beam geometry changed in Rev 2" in res.answer
    assert res.citations[0].entity_type == "calc_run"
    assert res.citations[0].entity_id == run.id


def test_answer_grounded_query_elements_summary_with_exact_citations() -> None:
    pid = new_uuid7()
    rev = _make_revision(pid, rev_number=2, label="Rev 2")
    el = Element(
        id=new_uuid7(),
        project_id=pid,
        ifc_class="IfcColumn",
        category="COLUMN",
        created_in_revision_id=rev.id,
    )
    ev = ElementVersion(
        id=new_uuid7(),
        element_id=el.id,
        revision_id=rev.id,
        change_type=ElementChangeType.ADDED,
        name="C1",
        storey_name="Level 1",
        material_name="Concrete",
        properties_json={},
        qto_json={},
        properties_hash="b" * 64,
        data_origin=DataOrigin.USER_UPLOAD,
        validation_status=ValidationStatus.NOT_RUN,
    )
    run = _make_calc_run(pid, rev.id, status=ValidationStatus.ENGINEER_REVIEW_REQUIRED)
    db = _make_db_stub(revision=rev, scalars_rows=[run], execute_rows=[(ev, el)])

    res = answer_grounded_query(
        db=db,
        project_id=pid,
        revision_id=rev.id,
        question="Give me an elements summary",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is True
    assert res.refused is False
    assert "COLUMN=1" in res.answer
    assert "Level 1=1" in res.answer
    cited_ids = {(c.entity_type, c.entity_id) for c in res.citations}
    assert ("revision", rev.id) in cited_ids
    assert ("element", el.id) in cited_ids


def test_answer_grounded_query_revisions_with_exact_citations() -> None:
    pid = new_uuid7()
    rev1 = _make_revision(pid, rev_number=1, label="Rev 1")
    rev2 = _make_revision(pid, rev_number=2, label="Rev 2")
    db = _make_db_stub(revision=rev2, scalars_rows=[rev1, rev2])

    res = answer_grounded_query(
        db=db,
        project_id=pid,
        revision_id=rev2.id,
        question="List project revisions",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is True
    assert res.refused is False
    assert "Rev 1" in res.answer
    assert "Rev 2" in res.answer
    assert {c.entity_id for c in res.citations} == {rev1.id, rev2.id}
    assert all(c.entity_type == "revision" for c in res.citations)


def test_answer_grounded_query_out_of_scope_returns_honest_unanswered() -> None:
    pid = new_uuid7()
    rev = _make_revision(pid)
    db = _make_db_stub(revision=rev)

    res = answer_grounded_query(
        db=db,
        project_id=pid,
        revision_id=rev.id,
        question="What will the weather be at the construction site next Friday?",
    )
    assert res.mode == "DETERMINISTIC_READ_ONLY"
    assert res.external_llm_configured is False
    assert res.answered is False
    assert res.refused is False
    assert res.refusal_reason is None
    assert res.citations == []
    assert "DETERMINISTIC_READ_ONLY" in res.answer


def test_answer_grounded_query_missing_revision_raises_404() -> None:
    db = _make_db_stub(revision=None)
    with pytest.raises(CivilAIError) as exc_info:
        answer_grounded_query(
            db=db,
            project_id=new_uuid7(),
            revision_id=new_uuid7(),
            question="Show stale runs",
        )
    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == "REVISION_NOT_FOUND"


def test_router_exposes_query_endpoint_and_does_not_duplicate_capabilities() -> None:
    route_paths = {route.path for route in ai_router.routes}
    assert "/api/v1/projects/{project_id}/revisions/{revision_id}/assistant/query" in route_paths
    assert "/api/v1/assistant/capabilities" not in route_paths

    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(ai_router)

    pid = new_uuid7()
    rev = _make_revision(pid)
    user = User(
        id=new_uuid7(),
        email="viewer@civilai.local",
        full_name="Test Viewer",
        password_hash="hashed",
        global_role=UserRole.VIEWER,
        is_active=True,
    )
    member = ProjectMember(project_id=pid, user_id=user.id, role=UserRole.VIEWER)
    db_stub = _make_db_stub(revision=rev, scalars_rows=[rev], member=member)

    test_app.dependency_overrides[get_current_user] = lambda: user
    test_app.dependency_overrides[get_db] = lambda: db_stub

    client = TestClient(test_app)
    resp = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev.id}/assistant/query",
        json={"question": "Show revisions"},
    )
    assert resp.status_code == 200
    body = AssistantQueryResponse.model_validate(resp.json())
    assert body.mode == "DETERMINISTIC_READ_ONLY"
    assert body.external_llm_configured is False
    assert body.answered is True
    assert body.refused is False
    assert len(body.citations) == 1
    assert body.citations[0].entity_id == rev.id

    refused_resp = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev.id}/assistant/query",
        json={"question": "Please approve this structural calculation"},
    )
    assert refused_resp.status_code == 200
    refused_body = AssistantQueryResponse.model_validate(refused_resp.json())
    assert refused_body.refused is True
    assert refused_body.answered is False
    assert refused_body.mode == "DETERMINISTIC_READ_ONLY"
    assert refused_body.external_llm_configured is False
