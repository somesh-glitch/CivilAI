"""Deterministic NetworkX CPM engine, OR-Tools CP-SAT scheduler, Pandas analytics, and validation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

import networkx as nx
import pandas as pd
from ortools.sat.python import cp_model

from app.core.errors import CivilAIError

SUPPORTED_DEP_TYPES: frozenset[str] = frozenset({"FS"})
SUPPORTED_CALENDAR_TYPES: frozenset[str] = frozenset({"WORKING_DAYS_MON_FRI", "CALENDAR_DAYS"})
METHOD_NAME = "cpm_forward_backward_pass_fs"
METHOD_VERSION = "1.1.0"
ORTOOLS_METHOD_NAME = "ortools_cp_sat_resource_constrained_fs"
ORTOOLS_METHOD_VERSION = "1.0.0"


def solver_engine_id() -> str:
    return f"networkx=={nx.__version__};pandas=={pd.__version__}"


def ortools_engine_id() -> str:
    import ortools

    return f"ortools=={ortools.__version__};networkx=={nx.__version__}"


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


def date_for_day_offset(start_date: date, offset_days: int, calendar_type: str) -> date:
    """Convert an integer day offset from schedule start_date into a calendar date."""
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


def _extract_cycle_details(graph: nx.DiGraph, task_map: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    try:
        cycle_edges = nx.find_cycle(graph, orientation="original")
    except nx.NetworkXNoCycle:
        return None

    raw_cycle_ids = [edge[0] for edge in cycle_edges]
    rotated_ids = _rotate_cycle(raw_cycle_ids)
    label_by_id = {tid: _task_label(task_map[tid], tid) for tid in rotated_ids}
    min_label_idx = min(range(len(rotated_ids)), key=lambda i: label_by_id[rotated_ids[i]])
    ordered_ids = rotated_ids[min_label_idx:] + rotated_ids[:min_label_idx]
    cycle_task_ids = ordered_ids + [ordered_ids[0]]
    cycle_path = [label_by_id[tid] for tid in ordered_ids] + [label_by_id[ordered_ids[0]]]
    cycle_display = " -> ".join(cycle_path)
    return {
        "cycle_path": cycle_path,
        "cycle_task_ids": cycle_task_ids,
        "cycle_display": cycle_display,
    }


def _resolve_duration(task: dict[str, Any], tid: str, *, allow_missing_as_none: bool = False) -> int | None:
    is_milestone = bool(task.get("is_milestone", False))
    duration = task.get("duration_days")
    if duration is None:
        if is_milestone:
            return 0
        if allow_missing_as_none:
            return None
        raise CivilAIError(
            status_code=400,
            error_code="MISSING_DURATION",
            message=(
                f"Activity '{_task_label(task, tid)}' is missing duration_days. "
                "Specify an integer duration >= 0 (or mark as a milestone)."
            ),
            details={"task_id": tid, "wbs_code": _task_label(task, tid)},
        )
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_DURATION",
            message=f"Task '{_task_label(task, tid)}' must have integer duration_days >= 0.",
            details={"task_id": tid, "duration_days": duration},
        )
    if is_milestone and duration != 0 and not allow_missing_as_none:
        raise CivilAIError(
            status_code=400,
            error_code="MILESTONE_NONZERO_DURATION",
            message=f"Milestone '{_task_label(task, tid)}' must have duration_days == 0.",
            details={"task_id": tid, "duration_days": duration},
        )
    return duration


def build_dependency_graph(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    *,
    allow_missing_duration: bool = False,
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
        duration = _resolve_duration(task, tid, allow_missing_as_none=allow_missing_duration)
        task_map[tid] = task
        graph.add_node(
            tid,
            duration_days=duration,
            is_milestone=bool(task.get("is_milestone", False)),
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
            existing_lag = int(graph[pred_id][succ_id]["lag_days"])
            graph[pred_id][succ_id]["lag_days"] = max(existing_lag, lag_days)
        else:
            graph.add_edge(pred_id, succ_id, dep_type=dep_type, lag_days=lag_days)

    return graph, task_map


def assert_acyclic(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    *,
    allow_missing_duration: bool = True,
) -> tuple[nx.DiGraph, dict[str, dict[str, Any]]]:
    """Build dependency graph and raise DEPENDENCY_CYCLE with exact cycle path if cyclic."""
    graph, task_map = build_dependency_graph(
        tasks,
        dependencies,
        allow_missing_duration=allow_missing_duration,
    )
    cycle = _extract_cycle_details(graph, task_map)
    if cycle is not None:
        raise CivilAIError(
            status_code=400,
            error_code="DEPENDENCY_CYCLE",
            message=f"Dependency cycle detected: {cycle['cycle_display']}",
            details=cycle,
        )
    return graph, task_map


def compute_cpm(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    start_date: date,
    calendar_type: str = "WORKING_DAYS_MON_FRI",
) -> dict[str, Any]:
    """Run deterministic forward & backward CPM pass using NetworkX.

    Supports Finish-to-Start (FS) dependencies with integer lag_days >= 0.
    Raises MISSING_DURATION if any non-milestone task has duration_days == None.
    Planned dates use inclusive calendar endpoints for duration_days > 0;
    0-day milestones have planned_finish_date == planned_start_date.
    """
    cal_type = validate_calendar_type(calendar_type)
    graph, task_map = assert_acyclic(tasks, dependencies, allow_missing_duration=False)

    if len(graph.nodes) == 0:
        return {
            "start_date": start_date,
            "calendar_type": cal_type,
            "solver_engine": f"networkx=={nx.__version__}",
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
            es = max(early_finish[pred] + int(graph[pred][tid]["lag_days"]) for pred in preds)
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
            lf = min(late_start[succ] - int(graph[tid][succ]["lag_days"]) for succ in succs)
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
                early_start[succ] - ef - int(graph[tid][succ]["lag_days"]) for succ in succs
            )
        else:
            free_float = project_duration_days - ef

        planned_start = date_for_day_offset(start_date, es, cal_type)
        finish_offset = es if duration == 0 else ef - 1
        planned_finish = date_for_day_offset(start_date, finish_offset, cal_type)

        task_results.append(
            {
                "task_id": tid,
                "wbs_code": str(task.get("wbs_code", tid)),
                "name": str(task.get("name", tid)),
                "is_milestone": bool(task.get("is_milestone", False)),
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
        "solver_engine": f"networkx=={nx.__version__}",
        "project_duration_days": project_duration_days,
        "critical_task_ids": [r["task_id"] for r in critical_results],
        "critical_path_wbs_codes": [r["wbs_code"] for r in critical_results],
        "tasks": task_results,
    }


def optimize_schedule_cp_sat(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    start_date: date,
    resource_limits: dict[str, int],
    calendar_type: str = "WORKING_DAYS_MON_FRI",
    max_time_seconds: float = 10.0,
) -> dict[str, Any]:
    """Solve resource-constrained FS project scheduling (RCPSP) using OR-Tools CP-SAT."""
    cal_type = validate_calendar_type(calendar_type)
    cpm = compute_cpm(tasks, dependencies, start_date=start_date, calendar_type=cal_type)
    graph, task_map = assert_acyclic(tasks, dependencies, allow_missing_duration=False)

    if not tasks:
        return {
            "solver_engine": ortools_engine_id(),
            "status": "OPTIMAL",
            "unconstrained_duration_days": 0,
            "optimized_duration_days": 0,
            "resource_limits": dict(resource_limits),
            "tasks": [],
            "notes": ["Schedule has no activities to optimize."],
        }

    notes: list[str] = []
    normalized_limits: dict[str, int] = {}
    for res_name, cap in resource_limits.items():
        if not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_RESOURCE_LIMIT",
                message=f"Resource limit for '{res_name}' must be an integer > 0.",
                details={"resource": res_name, "limit": cap},
            )
        normalized_limits[res_name] = cap

    # Horizon is safe upper bound: sum of durations + sum of lags.
    horizon = sum(int(graph.nodes[tid]["duration_days"]) for tid in graph.nodes)
    horizon += sum(int(data["lag_days"]) for _, _, data in graph.edges(data=True))
    horizon = max(horizon, 1)

    model = cp_model.CpModel()
    start_vars: dict[str, cp_model.IntVar] = {}
    end_vars: dict[str, cp_model.IntVar] = {}
    intervals_by_res: dict[str, list[cp_model.IntervalVar]] = defaultdict(list)
    demands_by_res: dict[str, list[int]] = defaultdict(list)
    task_demands_map: dict[str, dict[str, int]] = {}

    for tid in graph.nodes:
        duration = int(graph.nodes[tid]["duration_days"])
        s = model.NewIntVar(0, horizon, f"start_{tid}")
        e = model.NewIntVar(0, horizon, f"end_{tid}")
        iv = model.NewIntervalVar(s, duration, e, f"iv_{tid}")
        start_vars[tid] = s
        end_vars[tid] = e

        raw_demands = task_map[tid].get("resource_demand_json") or {}
        clean_demands: dict[str, int] = {}
        if isinstance(raw_demands, dict):
            for res_name, qty in raw_demands.items():
                if isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty > 0:
                    int_qty = int(round(qty))
                    clean_demands[res_name] = int_qty
                    if res_name in normalized_limits and duration > 0:
                        intervals_by_res[res_name].append(iv)
                        demands_by_res[res_name].append(int_qty)
        task_demands_map[tid] = clean_demands

    for pred, succ, edge_data in graph.edges(data=True):
        lag = int(edge_data["lag_days"])
        model.Add(start_vars[succ] >= end_vars[pred] + lag)

    for res_name, cap in normalized_limits.items():
        if intervals_by_res[res_name]:
            model.AddCumulative(intervals_by_res[res_name], demands_by_res[res_name], cap)
        else:
            notes.append(
                f"No activities specify positive demand for resource '{res_name}'; limit {cap} was not binding."
            )

    makespan = model.NewIntVar(0, horizon, "makespan")
    model.AddMaxEquality(makespan, list(end_vars.values()))
    model.Minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(max_time_seconds)
    solver.parameters.num_search_workers = 1  # deterministic solving
    status_code = solver.Solve(model)
    status_name = solver.StatusName(status_code)

    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        notes.append(
            "No feasible resource-leveled schedule found within the supplied resource limits and time limit."
        )
        return {
            "solver_engine": ortools_engine_id(),
            "status": status_name,
            "unconstrained_duration_days": cpm["project_duration_days"],
            "optimized_duration_days": None,
            "resource_limits": normalized_limits,
            "tasks": [],
            "notes": notes,
        }

    optimized_tasks: list[dict[str, Any]] = []
    for tid in graph.nodes:
        task = task_map[tid]
        duration = int(graph.nodes[tid]["duration_days"])
        s_day = int(solver.Value(start_vars[tid]))
        f_day = int(solver.Value(end_vars[tid]))
        p_start = date_for_day_offset(start_date, s_day, cal_type)
        p_finish = date_for_day_offset(start_date, s_day if duration == 0 else f_day - 1, cal_type)
        optimized_tasks.append(
            {
                "task_id": tid,
                "wbs_code": str(task.get("wbs_code", tid)),
                "name": str(task.get("name", tid)),
                "is_milestone": bool(task.get("is_milestone", False)),
                "duration_days": duration,
                "start_day": s_day,
                "finish_day": f_day,
                "planned_start_date": p_start,
                "planned_finish_date": p_finish,
                "resource_demand": task_demands_map[tid],
            }
        )
    optimized_tasks.sort(key=lambda r: (r["start_day"], r["wbs_code"], r["task_id"]))

    opt_makespan = int(solver.Value(makespan))
    delta = opt_makespan - cpm["project_duration_days"]
    if delta > 0:
        notes.append(
            f"Resource leveling extended project duration by +{delta} day(s) "
            f"(from {cpm['project_duration_days']}d unconstrained to {opt_makespan}d leveled)."
        )
    elif normalized_limits:
        notes.append("Resource limits were satisfied with no extension to the unconstrained CPM duration.")
    else:
        notes.append("No resource limits supplied; OR-Tools returned the unconstrained minimum-makespan solution.")

    return {
        "solver_engine": ortools_engine_id(),
        "status": status_name,
        "unconstrained_duration_days": cpm["project_duration_days"],
        "optimized_duration_days": opt_makespan,
        "resource_limits": normalized_limits,
        "tasks": optimized_tasks,
        "notes": notes,
    }


def _parse_optional_date(value: Any) -> tuple[date | None, bool]:
    if value is None or value == "":
        return None, True
    if isinstance(value, date):
        return value, True
    if isinstance(value, str):
        try:
            return date.fromisoformat(value), True
        except ValueError:
            return None, False
    return None, False


def build_relationship_maps(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Build formatted predecessor and successor lists per task ID."""
    label_by_id = {_task_key(t): _task_label(t, _task_key(t)) for t in tasks}
    preds: dict[str, list[str]] = defaultdict(list)
    succs: dict[str, list[str]] = defaultdict(list)
    for dep in dependencies:
        pid = str(dep.get("predecessor_task_id", ""))
        sid = str(dep.get("successor_task_id", ""))
        dtype = str(dep.get("dep_type", "FS")).upper()
        lag = int(dep.get("lag_days", 0) or 0)
        suffix = f" ({dtype}+{lag}d)" if lag > 0 else f" ({dtype})"
        if pid in label_by_id and sid in label_by_id:
            preds[sid].append(f"{label_by_id[pid]}{suffix}")
            succs[pid].append(f"{label_by_id[sid]}{suffix}")
    return (
        {k: sorted(v) for k, v in preds.items()},
        {k: sorted(v) for k, v in succs.items()},
    )


def build_schedule_dataframe(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
) -> pd.DataFrame:
    """Build a canonical Pandas DataFrame summarizing activities, relationships, CPM, and BIM links."""
    preds_map, succs_map = build_relationship_maps(tasks, dependencies)
    rows: list[dict[str, Any]] = []
    for task in tasks:
        tid = _task_key(task)
        elem_ids = [str(e) for e in (task.get("element_ids") or [])]
        global_ids = [
            str(e.get("ifc_global_id"))
            for e in (task.get("linked_elements") or [])
            if isinstance(e, dict) and e.get("ifc_global_id")
        ]
        rows.append(
            {
                "task_id": tid,
                "wbs_code": str(task.get("wbs_code", tid)),
                "name": str(task.get("name", tid)),
                "description": str(task.get("description") or ""),
                "activity_type": "MILESTONE" if task.get("is_milestone") else "TASK",
                "is_milestone": bool(task.get("is_milestone", False)),
                "duration_days": task.get("duration_days"),
                "predecessors": "; ".join(preds_map.get(tid, [])),
                "successors": "; ".join(succs_map.get(tid, [])),
                "early_start_day": task.get("early_start_day"),
                "early_finish_day": task.get("early_finish_day"),
                "late_start_day": task.get("late_start_day"),
                "late_finish_day": task.get("late_finish_day"),
                "total_float_days": task.get("total_float_days"),
                "free_float_days": task.get("free_float_days"),
                "is_critical": bool(task.get("is_critical")) if task.get("is_critical") is not None else None,
                "planned_start_date": task.get("planned_start_date"),
                "planned_finish_date": task.get("planned_finish_date"),
                "manual_start_date": task.get("manual_start_date"),
                "manual_finish_date": task.get("manual_finish_date"),
                "linked_element_count": len(elem_ids),
                "linked_ifc_global_ids": "; ".join(global_ids),
                "data_origin": str(task.get("data_origin") or "USER_MANUAL_INPUT"),
            }
        )

    columns = [
        "task_id",
        "wbs_code",
        "name",
        "description",
        "activity_type",
        "is_milestone",
        "duration_days",
        "predecessors",
        "successors",
        "early_start_day",
        "early_finish_day",
        "late_start_day",
        "late_finish_day",
        "total_float_days",
        "free_float_days",
        "is_critical",
        "planned_start_date",
        "planned_finish_date",
        "manual_start_date",
        "manual_finish_date",
        "linked_element_count",
        "linked_ifc_global_ids",
        "data_origin",
    ]
    df = pd.DataFrame(rows, columns=columns)
    if not df.empty:
        df = df.sort_values(by=["wbs_code", "name"], kind="mergesort").reset_index(drop=True)
    return df


def validate_schedule(
    tasks: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    project_start_date: date,
) -> dict[str, Any]:
    """Validate schedule integrity using NetworkX and Pandas.

    Detects:
    - Missing activity durations (and negative or non-zero milestone durations)
    - Circular dependencies (exact cycle path via NetworkX find_cycle)
    - Invalid dates (finish < start, malformed dates, milestone date mismatch, before start_date)
    - Unlinked activities (isolated / open-ended logic nodes and activities lacking IFC element links)
    """
    issues: list[dict[str, Any]] = []
    task_map: dict[str, dict[str, Any]] = {}
    graph: nx.DiGraph = nx.DiGraph()

    missing_duration_count = 0
    invalid_date_count = 0

    for task in tasks:
        tid = _task_key(task)
        wbs = _task_label(task, tid)
        is_milestone = bool(task.get("is_milestone", False))
        task_map[tid] = task
        graph.add_node(tid, label=wbs, is_milestone=is_milestone)

        # 1. Duration validation
        dur = task.get("duration_days")
        if dur is None:
            if not is_milestone:
                missing_duration_count += 1
                issues.append(
                    {
                        "code": "MISSING_DURATION",
                        "severity": "ERROR",
                        "message": f"Activity '{wbs}' ({task.get('name', tid)}) is missing a duration.",
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {},
                    }
                )
        elif not isinstance(dur, int) or isinstance(dur, bool) or dur < 0:
            missing_duration_count += 1
            issues.append(
                {
                    "code": "INVALID_DURATION",
                    "severity": "ERROR",
                    "message": f"Activity '{wbs}' has invalid duration_days={dur!r} (must be integer >= 0).",
                    "task_id": tid,
                    "wbs_code": wbs,
                    "details": {"duration_days": dur},
                }
            )
        elif is_milestone and dur != 0:
            issues.append(
                {
                    "code": "MILESTONE_NONZERO_DURATION",
                    "severity": "ERROR",
                    "message": f"Milestone '{wbs}' must have duration_days == 0 (found {dur}).",
                    "task_id": tid,
                    "wbs_code": wbs,
                    "details": {"duration_days": dur},
                }
            )

        # 2. Date validation (manual & planned)
        m_start, m_start_ok = _parse_optional_date(task.get("manual_start_date"))
        m_finish, m_finish_ok = _parse_optional_date(task.get("manual_finish_date"))
        if not m_start_ok or not m_finish_ok:
            invalid_date_count += 1
            issues.append(
                {
                    "code": "INVALID_DATE_FORMAT",
                    "severity": "ERROR",
                    "message": f"Activity '{wbs}' contains a malformed manual start/finish date.",
                    "task_id": tid,
                    "wbs_code": wbs,
                    "details": {},
                }
            )
        else:
            if m_start is not None and m_finish is not None and m_finish < m_start:
                invalid_date_count += 1
                issues.append(
                    {
                        "code": "INVALID_DATES",
                        "severity": "ERROR",
                        "message": (
                            f"Activity '{wbs}' finish date ({m_finish.isoformat()}) precedes "
                            f"start date ({m_start.isoformat()})."
                        ),
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {
                            "manual_start_date": m_start.isoformat(),
                            "manual_finish_date": m_finish.isoformat(),
                        },
                    }
                )
            if is_milestone and m_start is not None and m_finish is not None and m_start != m_finish:
                invalid_date_count += 1
                issues.append(
                    {
                        "code": "MILESTONE_DATE_MISMATCH",
                        "severity": "WARNING",
                        "message": (
                            f"Milestone '{wbs}' has different start ({m_start.isoformat()}) "
                            f"and finish ({m_finish.isoformat()}) dates."
                        ),
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {},
                    }
                )
            if m_start is not None and m_start < project_start_date:
                issues.append(
                    {
                        "code": "START_BEFORE_PROJECT_START",
                        "severity": "WARNING",
                        "message": (
                            f"Activity '{wbs}' manual start ({m_start.isoformat()}) is before "
                            f"schedule start date ({project_start_date.isoformat()})."
                        ),
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {},
                    }
                )

        p_start, p_start_ok = _parse_optional_date(task.get("planned_start_date"))
        p_finish, p_finish_ok = _parse_optional_date(task.get("planned_finish_date"))
        if (not p_start_ok or not p_finish_ok) or (
            p_start is not None and p_finish is not None and p_finish < p_start
        ):
            invalid_date_count += 1
            issues.append(
                {
                    "code": "INVALID_DATES",
                    "severity": "ERROR",
                    "message": f"Activity '{wbs}' has invalid computed planned start/finish dates.",
                    "task_id": tid,
                    "wbs_code": wbs,
                    "details": {},
                }
            )

    # 3. Dependencies & cycle detection
    for dep in dependencies:
        pred_id = str(dep.get("predecessor_task_id", ""))
        succ_id = str(dep.get("successor_task_id", ""))
        dep_type = str(dep.get("dep_type", "FS")).strip().upper()
        lag_days = dep.get("lag_days", 0)

        if pred_id not in task_map or succ_id not in task_map:
            issues.append(
                {
                    "code": "DEPENDENCY_TASK_NOT_FOUND",
                    "severity": "ERROR",
                    "message": f"Dependency references unknown activity ({pred_id} -> {succ_id}).",
                    "details": {"predecessor_task_id": pred_id, "successor_task_id": succ_id},
                }
            )
            continue
        if dep_type not in SUPPORTED_DEP_TYPES:
            issues.append(
                {
                    "code": "UNSUPPORTED_DEPENDENCY_TYPE",
                    "severity": "ERROR",
                    "message": f"Dependency type '{dep_type}' is not supported (only FS is supported).",
                    "details": {"dep_type": dep_type},
                }
            )
        if not isinstance(lag_days, int) or isinstance(lag_days, bool) or lag_days < 0:
            issues.append(
                {
                    "code": "INVALID_LAG",
                    "severity": "ERROR",
                    "message": f"Dependency lag_days={lag_days!r} is invalid (must be integer >= 0).",
                    "details": {"lag_days": lag_days},
                }
            )
        if pred_id == succ_id:
            wbs = _task_label(task_map[pred_id], pred_id)
            issues.append(
                {
                    "code": "SELF_DEPENDENCY",
                    "severity": "ERROR",
                    "message": f"Activity '{wbs}' depends on itself ({wbs} -> {wbs}).",
                    "task_id": pred_id,
                    "wbs_code": wbs,
                    "details": {},
                }
            )
        graph.add_edge(pred_id, succ_id, dep_type=dep_type, lag_days=lag_days)

    cycle = _extract_cycle_details(graph, task_map)
    cycle_detected = cycle is not None
    cycle_display = cycle["cycle_display"] if cycle else None
    if cycle is not None:
        issues.append(
            {
                "code": "DEPENDENCY_CYCLE",
                "severity": "ERROR",
                "message": f"Circular dependency detected: {cycle['cycle_display']}",
                "details": cycle,
            }
        )

    # 4. Unlinked activities (logic open-ends / isolated nodes + missing IFC 4D links)
    logic_unlinked_count = 0
    bim_unlinked_count = 0
    if len(graph.nodes) > 1:
        for tid in sorted(graph.nodes, key=lambda k: (_task_label(task_map[k], k), k)):
            in_deg = graph.in_degree(tid)
            out_deg = graph.out_degree(tid)
            wbs = _task_label(task_map[tid], tid)
            if in_deg == 0 and out_deg == 0:
                logic_unlinked_count += 1
                issues.append(
                    {
                        "code": "UNLINKED_ACTIVITY",
                        "severity": "WARNING",
                        "message": f"Activity '{wbs}' is isolated (no predecessors or successors).",
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {"reason": "ISOLATED"},
                    }
                )
            elif in_deg == 0 and not bool(task_map[tid].get("is_milestone", False)):
                # Only warn if there are multiple start activities without a predecessor
                if sum(1 for n in graph.nodes if graph.in_degree(n) == 0) > 1:
                    logic_unlinked_count += 1
                    issues.append(
                        {
                            "code": "OPEN_START",
                            "severity": "INFO",
                            "message": f"Activity '{wbs}' has no predecessor (open start).",
                            "task_id": tid,
                            "wbs_code": wbs,
                            "details": {"reason": "NO_PREDECESSOR"},
                        }
                    )
            elif out_deg == 0 and not bool(task_map[tid].get("is_milestone", False)):
                if sum(1 for n in graph.nodes if graph.out_degree(n) == 0) > 1:
                    logic_unlinked_count += 1
                    issues.append(
                        {
                            "code": "OPEN_END",
                            "severity": "INFO",
                            "message": f"Activity '{wbs}' has no successor (open finish).",
                            "task_id": tid,
                            "wbs_code": wbs,
                            "details": {"reason": "NO_SUCCESSOR"},
                        }
                    )

    for tid in sorted(graph.nodes, key=lambda k: (_task_label(task_map[k], k), k)):
        task = task_map[tid]
        wbs = _task_label(task, tid)
        if not bool(task.get("is_milestone", False)):
            elem_ids = task.get("element_ids") or []
            if len(elem_ids) == 0:
                bim_unlinked_count += 1
                issues.append(
                    {
                        "code": "UNLINKED_IFC_ELEMENT",
                        "severity": "INFO",
                        "message": f"Activity '{wbs}' has no linked IFC model elements (4D link optional).",
                        "task_id": tid,
                        "wbs_code": wbs,
                        "details": {"reason": "NO_IFC_ELEMENT_LINK"},
                    }
                )

    df = build_schedule_dataframe(tasks, dependencies)
    valid_durs = pd.to_numeric(df["duration_days"], errors="coerce").dropna() if not df.empty else pd.Series(dtype=float)
    total_task_days = int(valid_durs.sum()) if not valid_durs.empty else 0
    non_milestone_durs = (
        pd.to_numeric(df.loc[~df["is_milestone"], "duration_days"], errors="coerce").dropna()
        if not df.empty
        else pd.Series(dtype=float)
    )
    avg_dur = round(float(non_milestone_durs.mean()), 2) if not non_milestone_durs.empty else None
    ef_vals = pd.to_numeric(df["early_finish_day"], errors="coerce").dropna() if not df.empty else pd.Series(dtype=float)
    proj_dur = int(ef_vals.max()) if not ef_vals.empty else None

    error_count = sum(1 for i in issues if i["severity"] == "ERROR")
    warning_count = sum(1 for i in issues if i["severity"] == "WARNING")
    info_count = sum(1 for i in issues if i["severity"] == "INFO")

    return {
        "is_valid": error_count == 0,
        "has_warnings": warning_count > 0,
        "error_count": error_count,
        "warning_count": warning_count,
        "info_count": info_count,
        "cycle_detected": cycle_detected,
        "cycle_display": cycle_display,
        "issues": issues,
        "summary": {
            "total_activities": int(len(df)),
            "milestone_count": int(df["is_milestone"].sum()) if not df.empty else 0,
            "task_count": int((~df["is_milestone"]).sum()) if not df.empty else 0,
            "critical_count": int((df["is_critical"] == True).sum()) if not df.empty else 0,  # noqa: E712
            "missing_duration_count": missing_duration_count,
            "invalid_date_count": invalid_date_count,
            "logic_unlinked_count": logic_unlinked_count,
            "bim_unlinked_count": bim_unlinked_count,
            "dependency_count": len(dependencies),
            "total_task_days": total_task_days,
            "average_duration_days": avg_dur,
            "project_duration_days": proj_dur,
            "pandas_version": pd.__version__,
            "networkx_version": nx.__version__,
        },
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


def demo_commercial_building_template() -> tuple[list[dict[str, Any]], list[tuple[str, str, int]]]:
    """Return a clearly labeled DEMONSTRATION commercial-building construction sequence.

    NOT an approved construction programme or contract baseline.
    """
    activities: list[dict[str, Any]] = [
        {
            "wbs_code": "1.0",
            "name": "Site Mobilization Notice (Demo)",
            "description": "Demonstration milestone marking site handover and mobilization start.",
            "is_milestone": True,
            "duration_days": 0,
            "resource_demand_json": {},
            "match_categories": [],
        },
        {
            "wbs_code": "1.1",
            "name": "Site Clearing & Setting Out",
            "description": "Survey benchmarks, perimeter hoarding, and topsoil clearance (demo duration).",
            "is_milestone": False,
            "duration_days": 3,
            "resource_demand_json": {"crew": 2},
            "match_categories": ["SITE"],
        },
        {
            "wbs_code": "1.2",
            "name": "Bulk Excavation & Shoring",
            "description": "Foundation trench and basement pit excavation with temporary edge protection (demo).",
            "is_milestone": False,
            "duration_days": 8,
            "resource_demand_json": {"crew": 4},
            "match_categories": [],
        },
        {
            "wbs_code": "1.3",
            "name": "Sub-base & Lean Concrete Blinding",
            "description": "Compacted granular sub-base and blinding layer ready for rebar cages (demo).",
            "is_milestone": False,
            "duration_days": 3,
            "resource_demand_json": {"crew": 3},
            "match_categories": [],
        },
        {
            "wbs_code": "1.4",
            "name": "RC Footings & Ground Beams",
            "description": "Formwork, reinforcement placement, concrete pour, and initial cure for footings (demo).",
            "is_milestone": False,
            "duration_days": 10,
            "resource_demand_json": {"crew": 6},
            "match_categories": ["FOUNDATION", "FOOTING"],
        },
        {
            "wbs_code": "1.5",
            "name": "Substructure Waterproofing & Backfill",
            "description": "Membrane protection, perimeter drainage, and compacted backfill (demo).",
            "is_milestone": False,
            "duration_days": 5,
            "resource_demand_json": {"crew": 3},
            "match_categories": [],
        },
        {
            "wbs_code": "1.6",
            "name": "Substructure Complete (Demo)",
            "description": "Demonstration milestone upon completion of foundations and backfill.",
            "is_milestone": True,
            "duration_days": 0,
            "resource_demand_json": {},
            "match_categories": [],
        },
        {
            "wbs_code": "2.1",
            "name": "Ground Floor Slab-on-Grade",
            "description": "Vapor barrier, reinforcement mesh, concrete pour, and power-trowel finish (demo).",
            "is_milestone": False,
            "duration_days": 6,
            "resource_demand_json": {"crew": 5},
            "match_categories": ["SLAB_GROUND"],
        },
        {
            "wbs_code": "2.2",
            "name": "Level 0-1 RC Columns & Core",
            "description": "Vertical formwork, rebar, and concrete placement for lower-level columns (demo).",
            "is_milestone": False,
            "duration_days": 7,
            "resource_demand_json": {"crew": 5},
            "match_categories": ["COLUMN_LOWER"],
        },
        {
            "wbs_code": "2.3",
            "name": "Level 1 RC Beams & Suspended Slab",
            "description": "Falsework, decking, beam/slab reinforcement, and pour with FS curing lag (demo).",
            "is_milestone": False,
            "duration_days": 10,
            "resource_demand_json": {"crew": 6},
            "match_categories": ["BEAM_LOWER", "SLAB_UPPER"],
        },
        {
            "wbs_code": "2.4",
            "name": "Upper-Level RC Columns",
            "description": "Repeat vertical frame erection for upper commercial storeys (demo).",
            "is_milestone": False,
            "duration_days": 7,
            "resource_demand_json": {"crew": 5},
            "match_categories": ["COLUMN_UPPER"],
        },
        {
            "wbs_code": "2.5",
            "name": "Upper Beams & Roof Slab",
            "description": "Top-level beam framing, roof slab concrete pour, and parapet upstands (demo).",
            "is_milestone": False,
            "duration_days": 10,
            "resource_demand_json": {"crew": 6},
            "match_categories": ["BEAM_UPPER", "ROOF"],
        },
        {
            "wbs_code": "2.6",
            "name": "Structure Top-Out (Demo)",
            "description": "Demonstration milestone marking structural frame completion.",
            "is_milestone": True,
            "duration_days": 0,
            "resource_demand_json": {},
            "match_categories": [],
        },
        {
            "wbs_code": "3.1",
            "name": "Exterior Walls & Facade Framing",
            "description": "Perimeter infill masonry, sheathing, and curtain-wall mullion anchors (demo).",
            "is_milestone": False,
            "duration_days": 12,
            "resource_demand_json": {"crew": 4},
            "match_categories": ["WALL"],
        },
        {
            "wbs_code": "3.2",
            "name": "Glazing & Envelope Weather-Tightness",
            "description": "Window units, facade glazing panels, sealants, and roof membrane (demo).",
            "is_milestone": False,
            "duration_days": 8,
            "resource_demand_json": {"crew": 3},
            "match_categories": ["WINDOW", "CURTAINWALL", "DOOR"],
        },
        {
            "wbs_code": "3.3",
            "name": "MEP First-Fix Rough-In",
            "description": "Conduit, ductwork, risers, and plumbing rough-in (parallel float branch, demo).",
            "is_milestone": False,
            "duration_days": 14,
            "resource_demand_json": {"crew": 4},
            "match_categories": ["MEP"],
        },
        {
            "wbs_code": "3.4",
            "name": "Interior Partitions & Ceilings",
            "description": "Drywall stud framing, boarding, firestopping, and suspended ceiling grid (demo).",
            "is_milestone": False,
            "duration_days": 10,
            "resource_demand_json": {"crew": 4},
            "match_categories": [],
        },
        {
            "wbs_code": "3.5",
            "name": "Interior Finishes & MEP Second-Fix",
            "description": "Flooring, painting, lighting fixtures, HVAC diffusers, and sanitaryware (demo).",
            "is_milestone": False,
            "duration_days": 12,
            "resource_demand_json": {"crew": 5},
            "match_categories": [],
        },
        {
            "wbs_code": "3.6",
            "name": "Testing, Commissioning & Snagging",
            "description": "System balancing, fire/life-safety checks, and defect rectification (demo).",
            "is_milestone": False,
            "duration_days": 6,
            "resource_demand_json": {"crew": 3},
            "match_categories": [],
        },
        {
            "wbs_code": "4.0",
            "name": "Practical Completion (Demo)",
            "description": "Demonstration handover milestone — not a contractual completion date.",
            "is_milestone": True,
            "duration_days": 0,
            "resource_demand_json": {},
            "match_categories": [],
        },
    ]

    # (predecessor_wbs, successor_wbs, lag_days)
    dependencies: list[tuple[str, str, int]] = [
        ("1.0", "1.1", 0),
        ("1.1", "1.2", 0),
        ("1.2", "1.3", 0),
        ("1.3", "1.4", 0),
        ("1.4", "1.5", 2),  # 2-day concrete initial cure lag
        ("1.5", "1.6", 0),
        ("1.6", "2.1", 0),
        ("2.1", "2.2", 2),
        ("2.2", "2.3", 1),
        ("2.3", "2.4", 3),  # FS curing/formwork-stripping lag
        ("2.4", "2.5", 1),
        ("2.5", "2.6", 0),
        ("2.3", "3.1", 5),  # Facade starts after Level 1 slab cured
        ("3.1", "3.2", 0),
        ("2.3", "3.3", 4),  # Parallel MEP rough-in branch
        ("2.6", "3.4", 0),
        ("3.2", "3.4", 0),
        ("3.3", "3.5", 0),
        ("3.4", "3.5", 0),
        ("3.5", "3.6", 0),
        ("3.6", "4.0", 0),
    ]
    return activities, dependencies


def get_primavera_compatibility_report() -> dict[str, Any]:
    """Return honest Primavera P6 data exchange investigation status."""
    return {
        "direct_integration_supported": False,
        "tested_with_primavera_software": False,
        "summary": (
            "CivilAI does NOT currently integrate directly with Oracle Primavera P6 and has NOT "
            "tested exports inside licensed Primavera P6 software. Tabular CSV/XLSX exports and "
            "an unverified PMXML-inspired XML draft are provided strictly for offline review "
            "and manual import mapping experiments."
        ),
        "formats_investigated": [
            {
                "format_name": "Primavera P6 XER (Proprietary Relational Dump)",
                "extension": ".xer",
                "support_status": "NOT_IMPLEMENTED",
                "tested_with_primavera_software": False,
                "notes": (
                    "XER is a proprietary tab-delimited relational dump whose internal table IDs "
                    "and field rules vary across P6 releases. Intentionally not implemented to "
                    "avoid generating corrupt or misleading XER files without P6 verification."
                ),
            },
            {
                "format_name": "Primavera P6 XML / PMXML (Draft Schema)",
                "extension": ".xml",
                "support_status": "EXPORT_ONLY_UNTESTED_IN_P6",
                "tested_with_primavera_software": False,
                "notes": (
                    "Exports a minimal XML draft modeled on published P6 XML concepts "
                    "(Project, WBS, Activity, Relationship). Marked UNTESTED IN PRIMAVERA P6; "
                    "do not rely on it for contractual submissions without validating against "
                    "Oracle's official P6 XML XSD and importing in P6."
                ),
            },
            {
                "format_name": "Primavera-Friendly CSV / XLSX Staging Export",
                "extension": ".csv / .xlsx",
                "support_status": "LOCAL_TABULAR_EXPORT",
                "tested_with_primavera_software": False,
                "notes": (
                    "Generates clean Pandas/OpenPyXL tables with Activity ID (WBS), Activity Name, "
                    "Activity Type, Original Duration, Start, Finish, Total Float, Predecessors, "
                    "and Successors. Requires manual column mapping if imported into P6 via Excel/CSV."
                ),
            },
        ],
        "recommended_exchange_workflow": [
            "Export CSV or XLSX for human review, stakeholder workshops, and manual field mapping.",
            "If evaluating P6 XML import, validate the draft XML against your organization's licensed Primavera P6 XSD version in a sandbox project first.",
            "Verify calendar definitions, non-FS relationship types, resource assignments, and baseline approval manually inside P6 before issuing any programme.",
        ],
    }
