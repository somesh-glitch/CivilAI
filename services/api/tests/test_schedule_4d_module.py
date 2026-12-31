"""Unit tests for the schedule_4d module (NetworkX CPM, cycle detection, 4D timeline, router)."""

from __future__ import annotations

from datetime import date

import pytest

from app.core.errors import CivilAIError
from app.modules.schedule_4d.router import router
from app.modules.schedule_4d.schemas import (
    CpmResultResponse,
    DependencyCreateRequest,
    ScheduleCreateRequest,
    TaskCreateRequest,
    TimelineStateResponse,
)
from app.modules.schedule_4d.service import compute_cpm, compute_timeline_state


def test_reference_cpm_network_exact_values() -> None:
    """Textbook 5-activity DAG verifying ES, EF, LS, LF, total float, free float, and critical path.

    Network (FS, lag=0):
      A (4d) -> B (6d) -> D (5d)   [critical path: 0..4..10..15]
      A (4d) -> C (2d) -> D (5d)   [C: ES=4, EF=6, LS=8, LF=10, TF=4, FF=0]
                C (2d) -> E (3d)   [E: ES=6, EF=9, LS=12, LF=15, TF=6, FF=6]
    """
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
        start_date=date(2026, 1, 5),  # Monday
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
    assert by_id["T1"]["free_float_days"] == 0
    assert by_id["T2"]["early_start_day"] == 10
    assert by_id["T2"]["early_finish_day"] == 12
    assert by_id["T2"]["planned_start_date"] == date(2026, 1, 11)
    assert by_id["T2"]["planned_finish_date"] == date(2026, 1, 12)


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
        ("POST", "/api/v1/projects/{project_id}/revisions/{revision_id}/schedules"),
        ("POST", "/api/v1/schedules/{schedule_id}/tasks"),
        ("POST", "/api/v1/schedules/{schedule_id}/dependencies"),
        ("POST", "/api/v1/schedules/{schedule_id}/compute-cpm"),
        ("GET", "/api/v1/schedules/{schedule_id}/timeline-state"),
    }
    assert expected_routes.issubset(route_signatures)
