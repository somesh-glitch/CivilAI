"""Deterministic NetworkX CPM scheduling engine and 4D timeline state service."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

import networkx as nx

from app.core.errors import CivilAIError

SUPPORTED_DEP_TYPES: frozenset[str] = frozenset({"FS"})
SUPPORTED_CALENDAR_TYPES: frozenset[str] = frozenset({"WORKING_DAYS_MON_FRI", "CALENDAR_DAYS"})
METHOD_NAME = "cpm_forward_backward_pass_fs"
METHOD_VERSION = "1.0.0"


def solver_engine_id() -> str:
    return f"networkx=={nx.__version__}"


def _task_key(task: dict[str, Any]) -> str:
    raw = task.get("id", task.get("task_id"))
    if raw is None or str(raw).strip() == "":
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_TASK",
            message="Each task must define a non-empty 'id' or 'task_id'.",
        )
    return str(raw)


def _task_label(task: dict[str, Any], task_id: str) -> str:
    wbs = task.get("wbs_code")
    if isinstance(wbs, str) and wbs.strip():
        return wbs.strip()
    return task_id


def validate_dep_type(dep_type: str) -> str:
    normalized = dep_type.strip().upper()
    if normalized not in SUPPORTED_DEP_TYPES:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_DEPENDENCY_TYPE",
            message=(
                f"Dependency type '{dep_type}' is not supported. "
                f"Supported types: {sorted(SUPPORTED_DEP_TYPES)}."
            ),
            details={"dep_type": dep_type, "supported_dep_types": sorted(SUPPORTED_DEP_TYPES)},
        )
    return normalized


def validate_calendar_type(calendar_type: str) -> str:
    normalized = calendar_type.strip().upper()
    if normalized not in SUPPORTED_CALENDAR_TYPES:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CALENDAR_TYPE",
            message=(
                f"Calendar type '{calendar_type}' is not supported. "
                f"Supported types: {sorted(SUPPORTED_CALENDAR_TYPES)}."
            ),
            details={
                "calendar_type": calendar_type,
                "supported_calendar_types": sorted(SUPPORTED_CALENDAR_TYPES),
            },
        )
    return normalized


def _align_to_working_day(d: date) -> date:
    current = d
    while current.weekday() >= 5:
        current += timedelta(days=1)
    return current


def _date_for_day_offset(start_date: date, offset_days: int, calendar_type: str) -> date:
    if offset_days < 0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_DAY_OFFSET",
            message="Day offset cannot be negative.",
            details={"offset_days": offset_days},
        )
    if calendar_type == "CALENDAR_DAYS":
        return start_date + timedelta(days=offset_days)

    current = _align_to_working_day(start_date)
    remaining = offset_days
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def _rotate_cycle(nodes: list[str]) -> list[str]:
    if not nodes:
        return nodes
    min_idx = min(range(len(nodes)), key=lambda i: nodes[i])
    return nodes[min_idx:] + nodes[:min_idx]


def build_dependency_graph(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
) -> tuple[nx.DiGraph, dict[str, dict[str, Any]]]:
    """Build a validated NetworkX DiGraph for FS dependencies with non-negative lag."""
    graph: nx.DiGraph = nx.DiGraph()
    task_map: dict[str, dict[str, Any]] = {}

    for task in tasks:
        tid = _task_key(task)
        if tid in task_map:
            raise CivilAIError(
                status_code=400,
                error_code="DUPLICATE_TASK_ID",
                message=f"Duplicate task identifier '{tid}'.",
                details={"task_id": tid},
            )
        duration = task.get("duration_days", 0)
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_DURATION",
                message=f"Task '{_task_label(task, tid)}' must have integer duration_days >= 0.",
                details={"task_id": tid, "duration_days": duration},
            )
        task_map[tid] = task
        graph.add_node(
            tid,
            duration_days=duration,
            label=_task_label(task, tid),
        )

    for dep in dependencies:
        pred_raw = dep.get("predecessor_task_id")
        succ_raw = dep.get("successor_task_id")
        if pred_raw is None or succ_raw is None:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_DEPENDENCY",
                message="Each dependency must specify 'predecessor_task_id' and 'successor_task_id'.",
            )
        pred_id = str(pred_raw)
        succ_id = str(succ_raw)

        if pred_id not in task_map or succ_id not in task_map:
            missing = [tid for tid in (pred_id, succ_id) if tid not in task_map]
            raise CivilAIError(
                status_code=404,
                error_code="DEPENDENCY_TASK_NOT_FOUND",
                message=f"Dependency references unknown task ID(s): {', '.join(missing)}.",
                details={"missing_task_ids": missing},
            )

        dep_type = validate_dep_type(str(dep.get("dep_type", "FS")))
        lag_days = dep.get("lag_days", 0)
        if not isinstance(lag_days, int) or isinstance(lag_days, bool) or lag_days < 0:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_LAG",
                message="Dependency lag_days must be an integer >= 0.",
                details={
                    "predecessor_task_id": pred_id,
                    "successor_task_id": succ_id,
                    "lag_days": lag_days,
                },
            )

        if graph.has_edge(pred_id, succ_id):
            # Preserve the binding (largest) lag if duplicate FS edges exist.
            existing_lag = int(graph[pred_id][succ_id]["lag_days"])
            graph[pred_id][succ_id]["lag_days"] = max(existing_lag, lag_days)
        else:
            graph.add_edge(pred_id, succ_id, dep_type=dep_type, lag_days=lag_days)

    return graph, task_map


def assert_acyclic(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
) -> tuple[nx.DiGraph, dict[str, dict[str, Any]]]:
    """Build dependency graph and raise DEPENDENCY_CYCLE with exact cycle path if cyclic."""
    graph, task_map = build_dependency_graph(tasks, dependencies)
    try:
        cycle_edges = nx.find_cycle(graph, orientation="original")
    except nx.NetworkXNoCycle:
        return graph, task_map

    raw_cycle_ids = [edge[0] for edge in cycle_edges]
    rotated_ids = _rotate_cycle(raw_cycle_ids)
    # Pair IDs with display labels before appending the closing node.
    label_by_id = {tid: _task_label(task_map[tid], tid) for tid in rotated_ids}
    min_label_idx = min(range(len(rotated_ids)), key=lambda i: label_by_id[rotated_ids[i]])
    ordered_ids = rotated_ids[min_label_idx:] + rotated_ids[:min_label_idx]
    cycle_task_ids = ordered_ids + [ordered_ids[0]]
    cycle_path = [label_by_id[tid] for tid in ordered_ids] + [label_by_id[ordered_ids[0]]]
    cycle_display = " -> ".join(cycle_path)

    raise CivilAIError(
        status_code=400,
        error_code="DEPENDENCY_CYCLE",
        message=f"Dependency cycle detected: {cycle_display}",
        details={
            "cycle_path": cycle_path,
            "cycle_task_ids": cycle_task_ids,
            "cycle_display": cycle_display,
        },
    )


def compute_cpm(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    start_date: date,
    calendar_type: str = "WORKING_DAYS_MON_FRI",
) -> dict[str, Any]:
    """Run deterministic forward & backward CPM pass using NetworkX.

    Supports Finish-to-Start (FS) dependencies with lag_days >= 0.
    Planned dates use inclusive calendar endpoints for duration_days > 0
    (a 5-day task starting on day 0 occupies days 0..4); 0-day milestones
    have planned_finish_date == planned_start_date.
    """
    cal_type = validate_calendar_type(calendar_type)
    graph, task_map = assert_acyclic(tasks, dependencies)

    if len(graph.nodes) == 0:
        return {
            "start_date": start_date,
            "calendar_type": cal_type,
            "solver_engine": solver_engine_id(),
            "project_duration_days": 0,
            "critical_task_ids": [],
            "critical_path_wbs_codes": [],
            "tasks": [],
        }

    topo_order = list(
        nx.lexicographical_topological_sort(
            graph,
            key=lambda tid: (_task_label(task_map[tid], tid), tid),
        )
    )

    early_start: dict[str, int] = {}
    early_finish: dict[str, int] = {}
    for tid in topo_order:
        duration = int(graph.nodes[tid]["duration_days"])
        preds = list(graph.predecessors(tid))
        if preds:
            es = max(
                early_finish[pred] + int(graph[pred][tid]["lag_days"])
                for pred in preds
            )
        else:
            es = 0
        early_start[tid] = es
        early_finish[tid] = es + duration

    project_duration_days = max(early_finish.values())

    late_start: dict[str, int] = {}
    late_finish: dict[str, int] = {}
    for tid in reversed(topo_order):
        duration = int(graph.nodes[tid]["duration_days"])
        succs = list(graph.successors(tid))
        if succs:
            lf = min(
                late_start[succ] - int(graph[tid][succ]["lag_days"])
                for succ in succs
            )
        else:
            lf = project_duration_days
        late_finish[tid] = lf
        late_start[tid] = lf - duration

    task_results: list[dict[str, Any]] = []
    for tid in topo_order:
        task = task_map[tid]
        duration = int(graph.nodes[tid]["duration_days"])
        es = early_start[tid]
        ef = early_finish[tid]
        ls = late_start[tid]
        lf = late_finish[tid]
        total_float = ls - es

        succs = list(graph.successors(tid))
        if succs:
            free_float = min(
                early_start[succ] - ef - int(graph[tid][succ]["lag_days"])
                for succ in succs
            )
        else:
            free_float = project_duration_days - ef

        planned_start = _date_for_day_offset(start_date, es, cal_type)
        finish_offset = es if duration == 0 else ef - 1
        planned_finish = _date_for_day_offset(start_date, finish_offset, cal_type)

        task_results.append(
            {
                "task_id": tid,
                "wbs_code": str(task.get("wbs_code", tid)),
                "name": str(task.get("name", tid)),
                "duration_days": duration,
                "early_start_day": es,
                "early_finish_day": ef,
                "late_start_day": ls,
                "late_finish_day": lf,
                "total_float_days": total_float,
                "free_float_days": free_float,
                "is_critical": total_float == 0,
                "planned_start_date": planned_start,
                "planned_finish_date": planned_finish,
            }
        )

    task_results.sort(key=lambda r: (r["early_start_day"], r["wbs_code"], r["task_id"]))
    critical_results = [r for r in task_results if r["is_critical"]]

    return {
        "start_date": start_date,
        "calendar_type": cal_type,
        "solver_engine": solver_engine_id(),
        "project_duration_days": project_duration_days,
        "critical_task_ids": [r["task_id"] for r in critical_results],
        "critical_path_wbs_codes": [r["wbs_code"] for r in critical_results],
        "tasks": task_results,
    }


def _coerce_date(value: Any, field_name: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_DATE",
                message=f"Invalid ISO date for '{field_name}': {value!r}.",
                details={"field": field_name, "value": value},
            ) from exc
    raise CivilAIError(
        status_code=400,
        error_code="CPM_NOT_COMPUTED",
        message=f"Task is missing '{field_name}'. Run CPM calculation before querying timeline state.",
        details={"missing_field": field_name},
    )


def _iter_element_ids(task: dict[str, Any]) -> Iterable[str]:
    if "element_ids" in task and task["element_ids"] is not None:
        for eid in task["element_ids"]:
            if eid is not None:
                yield str(eid)
    elif task.get("element_id") is not None:
        yield str(task["element_id"])


def _task_state_on_date(start_dt: date, finish_dt: date, target_date: date) -> str:
    if target_date < start_dt:
        return "NOT_STARTED"
    if start_dt == finish_dt:
        return "COMPLETED"
    if target_date > finish_dt:
        return "COMPLETED"
    return "IN_PROGRESS"


def compute_timeline_state(tasks: list[dict[str, Any]], target_date: date) -> dict[str, str]:
    """Return 4D construction status per linked element_id on target_date.

    Returns one of: NOT_STARTED | IN_PROGRESS | COMPLETED.
    When an element is linked to multiple tasks:
    - all NOT_STARTED -> NOT_STARTED
    - all COMPLETED -> COMPLETED
    - any IN_PROGRESS or mixed completed/not-started -> IN_PROGRESS
    """
    states_by_element: dict[str, set[str]] = {}

    for task in tasks:
        element_ids = list(_iter_element_ids(task))
        if not element_ids:
            continue
        start_dt = _coerce_date(task.get("planned_start_date"), "planned_start_date")
        finish_dt = _coerce_date(task.get("planned_finish_date"), "planned_finish_date")
        if finish_dt < start_dt:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_TASK_DATES",
                message="Task planned_finish_date cannot precede planned_start_date.",
                details={
                    "planned_start_date": start_dt.isoformat(),
                    "planned_finish_date": finish_dt.isoformat(),
                },
            )
        state = _task_state_on_date(start_dt, finish_dt, target_date)
        for eid in element_ids:
            states_by_element.setdefault(eid, set()).add(state)

    resolved: dict[str, str] = {}
    for eid in sorted(states_by_element):
        task_states = states_by_element[eid]
        if task_states == {"NOT_STARTED"}:
            resolved[eid] = "NOT_STARTED"
        elif task_states == {"COMPLETED"}:
            resolved[eid] = "COMPLETED"
        else:
            resolved[eid] = "IN_PROGRESS"
    return resolved
