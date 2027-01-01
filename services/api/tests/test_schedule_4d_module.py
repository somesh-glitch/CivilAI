"""Unit & export tests for the schedule_4d module (NetworkX CPM, OR-Tools, Pandas, validation, exports)."""

from __future__ import annotations

import io
import json
from datetime import date

import pytest
from openpyxl import load_workbook

from app.core.errors import CivilAIError
from app.modules.schedule_4d.exports import export_schedule
from app.modules.schedule_4d.router import router
from app.modules.schedule_4d.schemas import (
    CpmResultResponse,
    DependencyCreateRequest,
    ScheduleCreateRequest,
    TaskCreateRequest,
    TimelineStateResponse,
)
from app.modules.schedule_4d.service import (
    build_schedule_dataframe,
    compute_cpm,
    compute_timeline_state,
    demo_commercial_building_template,
    get_primavera_compatibility_report,
    optimize_schedule_cp_sat,
    validate_schedule,
)


def test_reference_cpm_network_exact_values() -> None:
    """Textbook 5-activity DAG verifying ES, EF, LS, LF, total float, free float, and critical path."""
    tasks = [
        {"id": "A", "wbs_code": "A", "name": "Excavation", "duration_days": 4},
        {"id": "B", "wbs_code": "B", "name": "Footings", "duration_days": 6},
        {"id": "C", "wbs_code": "C", "name": "Site Drainage", "duration_days": 2},
        {"id": "D", "wbs_code": "D", "name": "Columns", "duration_days": 5},
        {"id": "E", "wbs_code": "E", "name": "Utility Trench", "duration_days": 3},
    ]
    dependencies = [
        {"predecessor_task_id": "A", "successor_task_id": "B", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "A", "successor_task_id": "C", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "B", "successor_task_id": "D", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "C", "successor_task_id": "D", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "C", "successor_task_id": "E", "dep_type": "FS", "lag_days": 0},
    ]

    result = compute_cpm(
        tasks,
        dependencies,
        start_date=date(2026, 1, 5),
        calendar_type="WORKING_DAYS_MON_FRI",
    )
    assert result["project_duration_days"] == 15
    assert result["critical_task_ids"] == ["A", "B", "D"]
    assert result["critical_path_wbs_codes"] == ["A", "B", "D"]
    assert result["solver_engine"].startswith("networkx==")

    by_id = {row["task_id"]: row for row in result["tasks"]}
    expected = {
        "A": (0, 4, 0, 4, 0, 0, True, date(2026, 1, 5), date(2026, 1, 8)),
        "B": (4, 10, 4, 10, 0, 0, True, date(2026, 1, 9), date(2026, 1, 16)),
        "C": (4, 6, 8, 10, 4, 0, False, date(2026, 1, 9), date(2026, 1, 12)),
        "D": (10, 15, 10, 15, 0, 0, True, date(2026, 1, 19), date(2026, 1, 23)),
        "E": (6, 9, 12, 15, 6, 6, False, date(2026, 1, 13), date(2026, 1, 15)),
    }
    for tid, (es, ef, ls, lf, tf, ff, crit, p_start, p_finish) in expected.items():
        row = by_id[tid]
        assert row["early_start_day"] == es
        assert row["early_finish_day"] == ef
        assert row["late_start_day"] == ls
        assert row["late_finish_day"] == lf
        assert row["total_float_days"] == tf
        assert row["free_float_days"] == ff
        assert row["is_critical"] is crit
        assert row["planned_start_date"] == p_start
        assert row["planned_finish_date"] == p_finish


def test_cpm_with_fs_lag_days_and_calendar_days() -> None:
    tasks = [
        {"id": "T1", "wbs_code": "1.1", "name": "Pour Slab", "duration_days": 3},
        {"id": "T2", "wbs_code": "1.2", "name": "Strip Formwork", "duration_days": 2},
    ]
    deps = [
        {"predecessor_task_id": "T1", "successor_task_id": "T2", "dep_type": "FS", "lag_days": 7},
    ]
    result = compute_cpm(tasks, deps, start_date=date(2026, 1, 1), calendar_type="CALENDAR_DAYS")
    assert result["project_duration_days"] == 12
    by_id = {row["task_id"]: row for row in result["tasks"]}
    assert by_id["T1"]["early_start_day"] == 0
    assert by_id["T1"]["early_finish_day"] == 3
    assert by_id["T2"]["early_start_day"] == 10
    assert by_id["T2"]["early_finish_day"] == 12
    assert by_id["T2"]["planned_start_date"] == date(2026, 1, 11)
    assert by_id["T2"]["planned_finish_date"] == date(2026, 1, 12)


def test_cpm_rejects_missing_duration() -> None:
    tasks = [
        {"id": "T1", "wbs_code": "1.1", "name": "Missing Dur", "duration_days": None},
    ]
    with pytest.raises(CivilAIError) as exc_info:
        compute_cpm(tasks, [], start_date=date(2026, 1, 5))
    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "MISSING_DURATION"


def test_cycle_detection_returns_exact_cycle_path() -> None:
    tasks = [
        {"id": "A", "wbs_code": "A", "name": "Task A", "duration_days": 2},
        {"id": "B", "wbs_code": "B", "name": "Task B", "duration_days": 3},
        {"id": "C", "wbs_code": "C", "name": "Task C", "duration_days": 4},
    ]
    deps = [
        {"predecessor_task_id": "A", "successor_task_id": "B", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "B", "successor_task_id": "C", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "C", "successor_task_id": "A", "dep_type": "FS", "lag_days": 0},
    ]

    with pytest.raises(CivilAIError) as exc_info:
        compute_cpm(tasks, deps, start_date=date(2026, 1, 5))

    err = exc_info.value
    assert err.status_code == 400
    assert err.error_code == "DEPENDENCY_CYCLE"
    assert err.details["cycle_path"] == ["A", "B", "C", "A"]
    assert "A -> B -> C -> A" in err.message


def test_unsupported_dep_type_rejected_with_400() -> None:
    tasks = [
        {"id": "A", "wbs_code": "A", "name": "Task A", "duration_days": 2},
        {"id": "B", "wbs_code": "B", "name": "Task B", "duration_days": 3},
    ]
    deps = [
        {"predecessor_task_id": "A", "successor_task_id": "B", "dep_type": "SS", "lag_days": 0},
    ]

    with pytest.raises(CivilAIError) as exc_info:
        compute_cpm(tasks, deps, start_date=date(2026, 1, 5))

    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "UNSUPPORTED_DEPENDENCY_TYPE"


def test_schedule_validation_detects_all_required_defects() -> None:
    tasks = [
        {
            "id": "A",
            "wbs_code": "1.1",
            "name": "Missing Dur Task",
            "duration_days": None,
            "is_milestone": False,
            "manual_start_date": date(2027, 1, 10),
            "manual_finish_date": date(2027, 1, 5),  # finish < start!
            "element_ids": [],
        },
        {
            "id": "B",
            "wbs_code": "1.2",
            "name": "Cycle Node B",
            "duration_days": 3,
            "is_milestone": False,
            "element_ids": ["el-1"],
        },
        {
            "id": "C",
            "wbs_code": "1.3",
            "name": "Cycle Node C",
            "duration_days": 4,
            "is_milestone": False,
            "element_ids": [],
        },
        {
            "id": "D",
            "wbs_code": "1.4",
            "name": "Isolated Activity",
            "duration_days": 2,
            "is_milestone": False,
            "element_ids": [],
        },
        {
            "id": "M1",
            "wbs_code": "1.5",
            "name": "Bad Milestone",
            "duration_days": 2,
            "is_milestone": True,
            "manual_start_date": date(2027, 1, 2),
            "manual_finish_date": date(2027, 1, 4),
        },
    ]
    deps = [
        {"predecessor_task_id": "B", "successor_task_id": "C", "dep_type": "FS", "lag_days": 0},
        {"predecessor_task_id": "C", "successor_task_id": "B", "dep_type": "FS", "lag_days": 0},
    ]
    report = validate_schedule(tasks, deps, project_start_date=date(2027, 1, 4))
    codes = {issue["code"] for issue in report["issues"]}
    assert report["is_valid"] is False
    assert report["cycle_detected"] is True
    assert report["cycle_display"] == "1.2 -> 1.3 -> 1.2"
    assert "MISSING_DURATION" in codes
    assert "INVALID_DATES" in codes
    assert "DEPENDENCY_CYCLE" in codes
    assert "UNLINKED_ACTIVITY" in codes
    assert "UNLINKED_IFC_ELEMENT" in codes
    assert "MILESTONE_NONZERO_DURATION" in codes
    assert "MILESTONE_DATE_MISMATCH" in codes
    assert report["summary"]["missing_duration_count"] == 1
    assert report["summary"]["logic_unlinked_count"] >= 1


def test_ortools_cp_sat_resource_leveling() -> None:
    tasks = [
        {"id": "T1", "wbs_code": "1.1", "name": "Task 1", "duration_days": 5, "resource_demand_json": {"crew": 4}},
        {"id": "T2", "wbs_code": "1.2", "name": "Task 2", "duration_days": 4, "resource_demand_json": {"crew": 4}},
    ]
    # Unconstrained: parallel -> duration 5
    res_unconstrained = optimize_schedule_cp_sat(
        tasks, [], start_date=date(2027, 1, 4), resource_limits={"crew": 8}
    )
    assert res_unconstrained["status"] == "OPTIMAL"
    assert res_unconstrained["unconstrained_duration_days"] == 5
    assert res_unconstrained["optimized_duration_days"] == 5

    # Constrained to crew=4: must serialize -> duration 9
    res_leveled = optimize_schedule_cp_sat(
        tasks, [], start_date=date(2027, 1, 4), resource_limits={"crew": 4}
    )
    assert res_leveled["status"] == "OPTIMAL"
    assert res_leveled["unconstrained_duration_days"] == 5
    assert res_leveled["optimized_duration_days"] == 9
    assert res_leveled["solver_engine"].startswith("ortools==")


def test_demo_commercial_sequence_valid_and_exports_all_formats() -> None:
    templates, dep_tuples = demo_commercial_building_template()
    tasks = [{"id": t["wbs_code"], **t} for t in templates]
    deps = [
        {"predecessor_task_id": p, "successor_task_id": s, "dep_type": "FS", "lag_days": lag}
        for p, s, lag in dep_tuples
    ]
    cpm = compute_cpm(tasks, deps, start_date=date(2027, 1, 4), calendar_type="WORKING_DAYS_MON_FRI")
    assert cpm["project_duration_days"] > 60
    assert "1.0" in cpm["critical_path_wbs_codes"]
    assert "4.0" in cpm["critical_path_wbs_codes"]

    cpm_by_id = {r["task_id"]: r for r in cpm["tasks"]}
    enriched_tasks = [{**t, **cpm_by_id[t["id"]]} for t in tasks]
    validation = validate_schedule(enriched_tasks, deps, project_start_date=date(2027, 1, 4))
    assert validation["is_valid"] is True
    assert validation["error_count"] == 0
    assert validation["summary"]["milestone_count"] == 4

    df = build_schedule_dataframe(enriched_tasks, deps)
    assert len(df) == 20
    assert "predecessors" in df.columns
    assert "successors" in df.columns

    schedule_meta = {
        "id": "0194f2a0-0000-7000-8000-000000000001",
        "project_id": "0194f2a0-0000-7000-8000-000000000002",
        "revision_id": "0194f2a0-0000-7000-8000-000000000003",
        "name": "Demo Commercial Sequence",
        "description": "Demo",
        "start_date": date(2027, 1, 4),
        "calendar_type": "WORKING_DAYS_MON_FRI",
        "is_demo_data": True,
        "approval_status": "UNAPPROVED_DRAFT",
        "solver_engine": cpm["solver_engine"],
    }

    for fmt in ("csv", "json", "xlsx", "p6_csv", "p6_xml_draft"):
        data, media_type, filename, sha256 = export_schedule(
            fmt=fmt,
            schedule=schedule_meta,
            tasks=enriched_tasks,
            dependencies=[{**d, "predecessor_wbs_code": d["predecessor_task_id"], "successor_wbs_code": d["successor_task_id"]} for d in deps],
            validation=validation,
        )
        assert len(data) > 100
        assert len(sha256) == 64
        assert filename
        assert media_type
        if fmt == "json":
            parsed = json.loads(data.decode("utf-8"))
            assert parsed["metadata"]["approval_status"] == "UNAPPROVED_DRAFT"
            assert parsed["metadata"]["is_demo_data"] is True
            assert parsed["metadata"]["primavera_compatibility"]["direct_integration_supported"] is False
        elif fmt == "xlsx":
            wb = load_workbook(io.BytesIO(data))
            assert "Overview & Disclaimer" in wb.sheetnames
            assert "Activities & CPM" in wb.sheetnames
        elif fmt == "p6_xml_draft":
            text = data.decode("utf-8")
            assert "UNTESTED IN ORACLE PRIMAVERA P6" in text
            assert "UNAPPROVED DRAFT" in text


def test_primavera_compatibility_is_honest() -> None:
    report = get_primavera_compatibility_report()
    assert report["direct_integration_supported"] is False
    assert report["tested_with_primavera_software"] is False
    assert all(f["tested_with_primavera_software"] is False for f in report["formats_investigated"])


def test_timeline_state_classification() -> None:
    tasks = [
        {
            "id": "T1",
            "planned_start_date": date(2026, 1, 5),
            "planned_finish_date": date(2026, 1, 8),
            "element_ids": ["el-done"],
        },
        {
            "id": "T2",
            "planned_start_date": date(2026, 1, 9),
            "planned_finish_date": date(2026, 1, 16),
            "element_ids": ["el-active"],
        },
        {
            "id": "T3",
            "planned_start_date": date(2026, 1, 19),
            "planned_finish_date": date(2026, 1, 23),
            "element_ids": ["el-future"],
        },
        {
            "id": "T4",
            "planned_start_date": date(2026, 1, 5),
            "planned_finish_date": date(2026, 1, 8),
            "element_ids": ["el-multi"],
        },
        {
            "id": "T5",
            "planned_start_date": date(2026, 1, 19),
            "planned_finish_date": date(2026, 1, 23),
            "element_ids": ["el-multi"],
        },
    ]

    states = compute_timeline_state(tasks, target_date=date(2026, 1, 12))
    assert states == {
        "el-active": "IN_PROGRESS",
        "el-done": "COMPLETED",
        "el-future": "NOT_STARTED",
        "el-multi": "IN_PROGRESS",
    }


def test_schemas_and_router_routes_contract() -> None:
    assert ScheduleCreateRequest.model_fields["calendar_type"].default == "WORKING_DAYS_MON_FRI"
    assert TaskCreateRequest.model_fields["duration_days"] is not None
    assert DependencyCreateRequest.model_fields["dep_type"].default == "FS"
    assert CpmResultResponse.model_fields["project_duration_days"] is not None
    assert TimelineStateResponse.model_fields["element_states"] is not None

    route_signatures = {
        (method, route.path)
        for route in router.routes
        for method in (getattr(route, "methods", set()) or set())
    }
    expected_routes = {
        ("GET", "/api/v1/schedules/primavera-compatibility"),
        ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/schedules"),
        ("POST", "/api/v1/projects/{project_id}/revisions/{revision_id}/schedules"),
        ("POST", "/api/v1/projects/{project_id}/revisions/{revision_id}/schedules/demo-commercial"),
        ("GET", "/api/v1/schedules/{schedule_id}"),
        ("DELETE", "/api/v1/schedules/{schedule_id}"),
        ("POST", "/api/v1/schedules/{schedule_id}/tasks"),
        ("PATCH", "/api/v1/schedules/{schedule_id}/tasks/{task_id}"),
        ("DELETE", "/api/v1/schedules/{schedule_id}/tasks/{task_id}"),
        ("PUT", "/api/v1/schedules/{schedule_id}/tasks/{task_id}/elements"),
        ("POST", "/api/v1/schedules/{schedule_id}/dependencies"),
        ("DELETE", "/api/v1/schedules/{schedule_id}/dependencies/{dependency_id}"),
        ("POST", "/api/v1/schedules/{schedule_id}/validate"),
        ("POST", "/api/v1/schedules/{schedule_id}/compute-cpm"),
        ("POST", "/api/v1/schedules/{schedule_id}/optimize-resources"),
        ("GET", "/api/v1/schedules/{schedule_id}/export"),
        ("GET", "/api/v1/schedules/{schedule_id}/timeline-state"),
    }
    assert expected_routes.issubset(route_signatures)
