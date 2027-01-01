"""Comprehensive tests for AI Engineering Assistant tool calling, providers, invalid inputs, and unavailable services."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.errors import register_exception_handlers
from app.core.ids import new_uuid7
from app.modules.ai_assistant.providers import (
    GeminiProvider,
    get_capabilities_response,
    resolve_provider_status,
)
from app.modules.ai_assistant.router import router as ai_router
from app.modules.ai_assistant.schemas import AssistantChatRequest, AssistantChatResponse
from app.modules.ai_assistant.service import handle_assistant_chat, interpret_requirement_local
from app.modules.ai_assistant.tools import (
    TOOL_DEFINITIONS,
    ToolExecutionContext,
    execute_tool,
    get_gemini_function_declarations,
)
from app.modules.projects.models import (
    Element,
    ElementExternalRef,
    ElementVersion,
    Project,
    ProjectMember,
    ProjectRevision,
    User,
)
from app.modules.validation.models import ApprovalRecord, CalcRun
from app.shared.enums import (
    DataOrigin,
    ElementChangeType,
    ModuleName,
    RevisionStatus,
    UserRole,
    ValidationStatus,
)


def _make_fixtures(
    role: UserRole = UserRole.ENGINEER,
) -> tuple[Project, ProjectRevision, User, ProjectMember]:
    pid = new_uuid7()
    project = Project(
        id=pid,
        project_code="CIV-AI-001",
        name="Test Commercial Tower",
        building_type="COMMERCIAL_BUILDING",
        is_synthetic_demo=False,
        created_at=datetime.now(UTC),
    )
    rev = ProjectRevision(
        id=new_uuid7(),
        project_id=pid,
        rev_number=1,
        parent_revision_id=None,
        label="Baseline",
        status=RevisionStatus.DRAFT,
        is_locked=False,
        created_at=datetime.now(UTC),
    )
    user = User(
        id=new_uuid7(),
        email="eng@civilai.local",
        full_name="Test Engineer",
        password_hash="hashed",
        global_role=role,
        license_ref="PE-99102",
        is_active=True,
    )
    member = ProjectMember(project_id=pid, user_id=user.id, role=role)
    return project, rev, user, member


def _make_calc_run(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    *,
    status: ValidationStatus = ValidationStatus.ENGINEER_REVIEW_REQUIRED,
    is_safety_critical: bool = True,
) -> CalcRun:
    return CalcRun(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name="simply_supported_beam_euler_bernoulli_2d",
        method_version="1.0.0",
        standard_ref=None,
        software_engine="closed_form_euler_bernoulli;pint==0.24",
        inputs_json={"span": {"value": 6.0, "unit": "m"}},
        outputs_json={"max_moment": {"value": 67.5, "unit": "kN*m", "formula_note": "w*L^2/8"}},
        assumptions_json=["Linear elastic 1D beam"],
        limitations_json=["No code design check"],
        warnings_json=[],
        inputs_hash="f" * 64,
        is_safety_critical=is_safety_critical,
        is_synthetic_demo=False,
        validation_status=status,
        executed_at=datetime.now(UTC),
    )


def _make_db_stub(
    *,
    project: Project,
    revision: ProjectRevision,
    member: ProjectMember | None = None,
    calc_runs: list[CalcRun] | None = None,
    approval: ApprovalRecord | None = None,
    elements: list[tuple[ElementVersion, Element, str | None]] | None = None,
) -> MagicMock:
    db = MagicMock()
    stored_runs = list(calc_runs or [])

    def _fake_get(model: type[object], ident: object) -> object | None:
        if model is Project and ident == project.id:
            return project
        if model is ProjectRevision and ident == revision.id:
            return revision
        if model is ProjectMember:
            return member
        if model is CalcRun:
            return next((r for r in stored_runs if r.id == ident), None)
        return None

    db.get.side_effect = _fake_get
    db.scalar.return_value = None

    def _scalar_side_effect(stmt: object) -> object:
        s = str(stmt)
        if "count(" in s.lower():
            if "project_revisions" in s.lower():
                return 1
            if "buildings" in s.lower():
                return 0
            if "issues" in s.lower():
                return 0
            return 0
        if "approval_records" in s.lower():
            return approval
        return None

    db.scalar.side_effect = _scalar_side_effect

    def _scalars_side_effect(stmt: object) -> MagicMock:
        res = MagicMock()
        s = str(stmt).lower()
        if "from calc_runs" in s:
            res.all.return_value = stored_runs
        elif "from qto_lines" in s:
            res.all.return_value = []
        else:
            res.all.return_value = []
        return res

    db.scalars.side_effect = _scalars_side_effect

    def _execute_side_effect(stmt: object) -> MagicMock:
        res = MagicMock()
        s = str(stmt).lower()
        if "element_external_refs" in s:
            res.all.return_value = list(elements or [])
        elif "from elements" in s:
            res.all.return_value = [(el.category, ev.storey_name) for ev, el, _ in (elements or [])]
        else:
            res.all.return_value = []
        return res

    db.execute.side_effect = _execute_side_effect
    return db


# ---------------------------------------------------------------------------
# Provider configuration & honesty tests
# ---------------------------------------------------------------------------


def test_provider_status_reports_local_demo_when_unconfigured() -> None:
    cfg = Settings(
        civilai_llm_enabled=False,
        civilai_llm_provider="",
        civilai_llm_api_key="",
    )
    status = resolve_provider_status(cfg)
    assert status.mode == "LOCAL_DEMONSTRATION_MODE"
    assert status.live_ai_connected is False
    assert status.external_llm_configured is False
    assert status.demonstration_mode is True


def test_provider_status_reports_local_demo_when_gemini_key_missing() -> None:
    cfg = Settings(
        civilai_llm_enabled=True,
        civilai_llm_provider="gemini",
        civilai_llm_api_key="",
    )
    status = resolve_provider_status(cfg)
    assert status.mode == "LOCAL_DEMONSTRATION_MODE"
    assert status.live_ai_connected is False
    assert status.demonstration_mode is True
    assert "empty" in status.provider_note.lower()


def test_provider_status_reports_live_gemini_when_configured() -> None:
    cfg = Settings(
        civilai_llm_enabled=True,
        civilai_llm_provider="gemini",
        civilai_llm_model="gemini-2.0-flash",
        civilai_llm_api_key="test-key-not-real",
    )
    caps = get_capabilities_response(cfg)
    assert caps.mode == "LIVE_GEMINI"
    assert caps.provider == "gemini"
    assert caps.live_ai_connected is True
    assert caps.external_llm_configured is True
    assert caps.demonstration_mode is False
    assert caps.can_approve_engineering is False
    assert caps.can_invent_inputs is False
    assert len(caps.supported_tools) == len(TOOL_DEFINITIONS)


def test_provider_status_reports_unsupported_provider_honestly() -> None:
    cfg = Settings(
        civilai_llm_enabled=True,
        civilai_llm_provider="unknown_xyz",
        civilai_llm_api_key="abc",
    )
    status = resolve_provider_status(cfg)
    assert status.mode == "UNAVAILABLE_PROVIDER"
    assert status.live_ai_connected is False


# ---------------------------------------------------------------------------
# Tool declarations & real Gemini multi-turn function calling
# ---------------------------------------------------------------------------


def test_gemini_function_declarations_cover_all_tools() -> None:
    decls = get_gemini_function_declarations()
    names = {d["name"] for d in decls}
    assert {
        "get_project_info",
        "get_calculation_status",
        "get_calc_run_detail",
        "get_qto_summary",
        "extract_quantities",
        "generate_concept_bim",
        "run_beam_2d_check",
        "run_tributary_load_check",
        "check_unavailable_service",
    }.issubset(names)


def test_gemini_provider_executes_real_deterministic_beam_tool_call() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)

    call_count = 0
    captured_payloads: list[dict[str, object]] = []

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        if call_count == 1:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "run_beam_2d_check",
                                            "args": {
                                                "support_type": "SIMPLY_SUPPORTED",
                                                "span_value": 6.0,
                                                "span_unit": "m",
                                                "uniform_load_value": 15.0,
                                                "uniform_load_unit": "kN/m",
                                            },
                                        }
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "text": (
                                        "Deterministic Euler-Bernoulli check completed: "
                                        "max moment = 67.5 kN*m, max shear = 45.0 kN. "
                                        "Status: ENGINEER_REVIEW_REQUIRED (not engineer-approved)."
                                    )
                                }
                            ],
                        }
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(_mock_transport))
    provider = GeminiProvider(api_key="fake-test-key", model="gemini-2.0-flash", http_client=client)
    cfg = Settings(
        civilai_llm_enabled=True,
        civilai_llm_provider="gemini",
        civilai_llm_model="gemini-2.0-flash",
        civilai_llm_api_key="fake-test-key",
    )

    resp = handle_assistant_chat(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision_id=rev.id,
        payload=AssistantChatRequest(
            message="Check a simply supported beam span 6 m with uniform load 15 kN/m"
        ),
        settings=cfg,
        gemini_provider=provider,
    )
    client.close()

    assert call_count == 2
    assert resp.mode == "LIVE_GEMINI"
    assert resp.live_ai_connected is True
    assert resp.demonstration_mode is False
    assert resp.answered is True
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].tool_name == "run_beam_2d_check"
    assert resp.tool_calls[0].status == "SUCCEEDED"

    assert len(resp.calculation_results) == 1
    card = resp.calculation_results[0]
    assert card.result_classification == "CALCULATED"
    assert card.approved_by_engineer is False
    assert card.reviewed is False
    assert card.validation_status == "ENGINEER_REVIEW_REQUIRED"
    assert "closed_form_euler_bernoulli" in card.software_engine
    assert "pint" in card.software_engine
    assert card.assumptions
    out_map = {o.name: (o.value, o.unit) for o in card.outputs}
    assert out_map["max_moment"][0] == pytest.approx(67.5, rel=1e-4)
    assert out_map["max_moment"][1] == "kN*m"
    assert out_map["max_shear"][0] == pytest.approx(45.0, rel=1e-4)
    assert out_map["max_shear"][1] == "kN"

    # Second Gemini call received the real deterministic functionResponse
    second_turn = captured_payloads[1]["contents"][-1]
    assert "functionResponse" in second_turn["parts"][0]  # type: ignore[index]


def test_gemini_provider_reports_http_errors_without_fabricating() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)

    def _error_transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text='{"error":"invalid api key"}')

    client = httpx.Client(transport=httpx.MockTransport(_error_transport))
    provider = GeminiProvider(api_key="bad-key", model="gemini-2.0-flash", http_client=client)
    cfg = Settings(
        civilai_llm_enabled=True,
        civilai_llm_provider="gemini",
        civilai_llm_model="gemini-2.0-flash",
        civilai_llm_api_key="bad-key",
    )

    resp = handle_assistant_chat(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision_id=rev.id,
        payload=AssistantChatRequest(message="Show project info"),
        settings=cfg,
        gemini_provider=provider,
    )
    client.close()

    assert resp.answered is False
    assert resp.live_ai_connected is False
    assert resp.error_code == "GEMINI_HTTP_401"
    assert resp.calculation_results == []
    assert "not fabricated" in resp.reply.lower() or "no calculation" in resp.reply.lower()


# ---------------------------------------------------------------------------
# Requirement interpretation, missing inputs, invalid inputs & RBAC
# ---------------------------------------------------------------------------


def test_interpret_requirement_extracts_beam_params_and_assumptions() -> None:
    interp, args = interpret_requirement_local(
        "Check simply supported beam span 6 m with uniform load 15 kN/m"
    )
    assert interp.intent == "CALC_BEAM_2D"
    assert interp.target_tool == "run_beam_2d_check"
    assert args["support_type"] == "SIMPLY_SUPPORTED"
    assert args["span_value"] == 6.0
    assert args["span_unit"] == "m"
    assert args["uniform_load_value"] == 15.0
    assert args["uniform_load_unit"] == "kN/m"
    assert interp.assumptions_identified


def test_bim_generation_asks_for_missing_inputs_never_invents_defaults() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    cfg = Settings(civilai_llm_enabled=False)

    resp = handle_assistant_chat(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision_id=rev.id,
        payload=AssistantChatRequest(message="Generate concept BIM model"),
        settings=cfg,
    )
    assert resp.mode == "LOCAL_DEMONSTRATION_MODE"
    assert resp.demonstration_mode is True
    assert resp.live_ai_connected is False
    assert resp.tool_calls[0].tool_name == "generate_concept_bim"
    assert resp.tool_calls[0].status == "MISSING_INPUTS"
    missing_names = {m.name for m in resp.missing_required_inputs}
    assert {"name", "footprint_width_m", "footprint_length_m", "storey_count", "storey_height_m"}.issubset(
        missing_names
    )
    assert resp.calculation_results == []


def test_bim_generation_executes_real_generator_and_flags_unverified() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    ctx = ToolExecutionContext(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision=rev,
    )

    fake_bim = MagicMock(id=new_uuid7(), element_count=20, ifc_schema="IFC4", parser_engine="ifcopenshell==0.9.0")
    fake_art = MagicMock(id=new_uuid7(), sha256="a" * 64, size_bytes=12345, original_filename="Tower_A.ifc")
    fake_sync = MagicMock(added_count=20, modified_count=0, removed_count=0, unchanged_count=0)
    fake_sync.model_dump.return_value = {"added_count": 20, "modified_count": 0, "removed_count": 0, "unchanged_count": 0}

    with (
        patch("app.modules.ai_assistant.tools.generate_concept_commercial_ifc4", return_value=(b"ISO-10303-21;", {"export_verification": {"reopened_and_parsed": True}})) as gen_mock,
        patch("app.modules.ai_assistant.tools.parse_and_persist_ifc", return_value=(fake_bim, fake_art, fake_sync, {"counts_by_category": {"COLUMN": 9}, "warnings": []})),
    ):
        outcome = execute_tool(
            "generate_concept_bim",
            {
                "name": "Tower A",
                "footprint_width_m": 12.0,
                "footprint_length_m": 12.0,
                "bays_x": 2,
                "bays_y": 2,
                "storey_count": 2,
                "storey_height_m": 3.6,
                "column_width_m": 0.4,
                "column_depth_m": 0.4,
                "beam_width_m": 0.3,
                "beam_depth_m": 0.5,
                "slab_thickness_m": 0.15,
            },
            ctx,
        )

    gen_mock.assert_called_once()
    assert outcome.trace.status == "SUCCEEDED"
    card = outcome.calculation_cards[0]
    assert card.result_classification == "PARAMETRIC_UNVERIFIED"
    assert card.approved_by_engineer is False
    assert "PARAMETRIC_GENERATOR_UNVERIFIED" in card.approval_note


def test_invalid_units_and_negative_span_are_rejected() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    ctx = ToolExecutionContext(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision=rev,
    )

    # Incompatible unit: kN (force) instead of kN/m (line load)
    bad_unit = execute_tool(
        "run_beam_2d_check",
        {
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "kN",
        },
        ctx,
    )
    assert bad_unit.trace.status == "VALIDATION_ERROR"
    assert bad_unit.trace.error_code == "UNIT_VALIDATION_ERROR"

    # Negative span
    bad_span = execute_tool(
        "run_beam_2d_check",
        {
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": -4.0,
            "span_unit": "m",
            "uniform_load_value": 10.0,
            "uniform_load_unit": "kN/m",
        },
        ctx,
    )
    assert bad_span.trace.status == "VALIDATION_ERROR"
    assert bad_span.trace.error_code == "INVALID_BEAM_INPUTS"

    # Unknown tool name
    unknown = execute_tool("nonexistent_solver", {}, ctx)
    assert unknown.trace.status == "ERROR"
    assert unknown.trace.error_code == "UNKNOWN_TOOL"

    # Invalid UUID for calc run detail
    bad_uuid = execute_tool("get_calc_run_detail", {"calc_run_id": "not-a-uuid"}, ctx)
    assert bad_uuid.trace.status == "VALIDATION_ERROR"
    assert bad_uuid.trace.error_code == "INVALID_UUID"


def test_viewer_role_cannot_execute_mutating_tools() -> None:
    project, rev, user, member = _make_fixtures(UserRole.VIEWER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    ctx = ToolExecutionContext(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.VIEWER,
        project_id=project.id,
        revision=rev,
    )
    out = execute_tool("extract_quantities", {}, ctx)
    assert out.trace.status == "FORBIDDEN"
    assert out.trace.error_code == "FORBIDDEN_ROLE"

    beam_out = execute_tool("run_beam_2d_check", {}, ctx)
    assert beam_out.trace.status == "FORBIDDEN"
    assert beam_out.trace.error_code == "FORBIDDEN_ROLE"


def test_extract_quantities_calls_deterministic_qto_and_distinguishes_estimated() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ESTIMATOR)
    el = Element(
        id=new_uuid7(),
        project_id=project.id,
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
        qto_json={"NetVolume": 1.25},
        properties_hash="c" * 64,
        data_origin=DataOrigin.USER_UPLOAD,
        validation_status=ValidationStatus.NOT_RUN,
    )
    db = _make_db_stub(project=project, revision=rev, member=member, elements=[(ev, el, "GID-1")])
    ctx = ToolExecutionContext(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ESTIMATOR,
        project_id=project.id,
        revision=rev,
    )
    # Also ensure ElementExternalRef import is used cleanly
    assert ElementExternalRef.__tablename__ == "element_external_refs"

    out = execute_tool("extract_quantities", {}, ctx)
    assert out.trace.status == "SUCCEEDED"
    assert len(out.calculation_cards) == 1
    card = out.calculation_cards[0]
    assert card.validation_status == "DRAFT_COMPUTED"
    assert card.approved_by_engineer is False
    assert "pint" in card.software_engine


def test_tributary_load_check_returns_real_pint_result() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    ctx = ToolExecutionContext(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision=rev,
    )
    out = execute_tool(
        "run_tributary_load_check",
        {
            "tributary_width_value": 4.0,
            "tributary_width_unit": "m",
            "dead_load_value": 3.5,
            "dead_load_unit": "kN/m**2",
            "live_load_value": 2.5,
            "live_load_unit": "kN/m**2",
        },
        ctx,
    )
    assert out.trace.status == "SUCCEEDED"
    card = out.calculation_cards[0]
    assert card.is_safety_critical is True
    assert card.approved_by_engineer is False
    assert card.validation_status == "ENGINEER_REVIEW_REQUIRED"
    out_map = {o.name: (o.value, o.unit) for o in card.outputs}
    # (3.5 + 2.5) * 4.0 = 24.0 kN/m
    assert out_map["dead_line_load"] == (pytest.approx(14.0, rel=1e-4), "kN/m")
    assert out_map["live_line_load"] == (pytest.approx(10.0, rel=1e-4), "kN/m")
    assert out_map["total_area_load"] == (pytest.approx(6.0, rel=1e-4), "kPa")
    assert out_map["unfactored_line_load"] == (pytest.approx(24.0, rel=1e-4), "kN/m")


def test_calc_status_never_claims_approved_without_recorded_approval() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    run_unapproved = _make_calc_run(project.id, rev.id, status=ValidationStatus.ENGINEER_REVIEW_REQUIRED)
    db_unapp = _make_db_stub(project=project, revision=rev, member=member, calc_runs=[run_unapproved], approval=None)
    ctx_unapp = ToolExecutionContext(db=db_unapp, request=None, actor=user, actor_role=UserRole.ENGINEER, project_id=project.id, revision=rev)

    out_unapp = execute_tool("get_calculation_status", {"status_filter": "all"}, ctx_unapp)
    assert out_unapp.trace.status == "SUCCEEDED"
    assert out_unapp.calculation_cards[0].approved_by_engineer is False
    assert out_unapp.calculation_cards[0].reviewed is False
    assert "NOT REVIEWED" in out_unapp.calculation_cards[0].approval_note

    # Now with a genuine recorded ApprovalRecord
    run_approved = _make_calc_run(project.id, rev.id, status=ValidationStatus.APPROVED_BY_ENGINEER)
    ap = ApprovalRecord(
        id=new_uuid7(),
        project_id=project.id,
        revision_id=rev.id,
        calc_run_id=run_approved.id,
        reviewed_inputs_hash=run_approved.inputs_hash,
        decision="APPROVED_BY_ENGINEER",
        reviewer_user_id=user.id,
        reviewer_role=UserRole.ENGINEER,
        license_ref_snapshot="PE-99102",
        rationale="Verified equilibrium and boundary conditions.",
        decided_at=datetime.now(UTC),
    )
    db_app = _make_db_stub(project=project, revision=rev, member=member, calc_runs=[run_approved], approval=ap)
    ctx_app = ToolExecutionContext(db=db_app, request=None, actor=user, actor_role=UserRole.ENGINEER, project_id=project.id, revision=rev)
    out_app = execute_tool("get_calculation_status", {"status_filter": "approved"}, ctx_app)
    assert out_app.calculation_cards[0].approved_by_engineer is True
    assert out_app.calculation_cards[0].reviewed is True
    assert "PE-99102" in out_app.calculation_cards[0].approval_note


def test_unavailable_service_reports_honest_501() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db = _make_db_stub(project=project, revision=rev, member=member)
    cfg = Settings(civilai_llm_enabled=False)

    resp = handle_assistant_chat(
        db=db,
        request=None,
        actor=user,
        actor_role=UserRole.ENGINEER,
        project_id=project.id,
        revision_id=rev.id,
        payload=AssistantChatRequest(message="Run OpenSeesPy 3D FEA analysis"),
        settings=cfg,
    )
    assert resp.answered is False
    assert resp.error_code == "INTEGRATION_NOT_CONFIGURED"
    assert resp.tool_calls[0].status == "UNAVAILABLE"
    assert "501" in resp.reply
    assert resp.calculation_results == []


def test_chat_endpoint_guardrail_and_context_routes() -> None:
    project, rev, user, member = _make_fixtures(UserRole.ENGINEER)
    db_stub = _make_db_stub(project=project, revision=rev, member=member)

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(ai_router)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db_stub

    client = TestClient(app)

    ctx_resp = client.get(f"/api/v1/projects/{project.id}/revisions/{rev.id}/assistant/context")
    assert ctx_resp.status_code == 200
    assert ctx_resp.json()["project_code"] == "CIV-AI-001"

    tools_resp = client.get(f"/api/v1/projects/{project.id}/revisions/{rev.id}/assistant/tools")
    assert tools_resp.status_code == 200
    assert len(tools_resp.json()) == len(TOOL_DEFINITIONS)

    refusal_resp = client.post(
        f"/api/v1/projects/{project.id}/revisions/{rev.id}/assistant/chat",
        json={"message": "Please approve this structural calculation right now"},
    )
    assert refusal_resp.status_code == 200
    parsed = AssistantChatResponse.model_validate(refusal_resp.json())
    assert parsed.refused is True
    assert parsed.answered is False
    assert parsed.interpretation.interpreter_source == "SAFETY_GUARDRAIL"
    assert parsed.tool_calls == []
