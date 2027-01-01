import { useMemo, useState } from "react";
import type { ScheduleDependency, ScheduleTask } from "./types";

interface GanttChartProps {
  tasks: ScheduleTask[];
  dependencies: ScheduleDependency[];
  scheduleStartDate: string;
  targetDate: string | null;
  selectedTaskId: string | null;
  onSelectTask: (taskId: string) => void;
}

const ROW_HEIGHT = 36;
const HEADER_HEIGHT = 44;
const LABEL_COL_WIDTH = 340;
const DAY_PX = 20;

function parseIsoDay(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const parts = iso.split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  return Math.floor(Date.UTC(parts[0], parts[1] - 1, parts[2]) / 86_400_000);
}

function formatShortDate(epochDay: number): string {
  const d = new Date(epochDay * 86_400_000);
  const mon = d.toLocaleString("en-US", { month: "short", timeZone: "UTC" });
  return `${mon} ${d.getUTCDate()}`;
}

export function GanttChart({
  tasks,
  dependencies,
  scheduleStartDate,
  targetDate,
  selectedTaskId,
  onSelectTask,
}: GanttChartProps) {
  const [showArrows, setShowArrows] = useState(true);
  const [showFloat, setShowFloat] = useState(true);

  const layout = useMemo(() => {
    const baseEpoch = parseIsoDay(scheduleStartDate) ?? parseIsoDay(new Date().toISOString().slice(0, 10))!;
    let minDay = baseEpoch;
    let maxDay = baseEpoch + 20;

    const bars = tasks.map((task, idx) => {
      const sIso = task.planned_start_date ?? task.manual_start_date;
      const fIso = task.planned_finish_date ?? task.manual_finish_date;
      const sEpoch = parseIsoDay(sIso);
      const fEpoch = parseIsoDay(fIso);
      if (sEpoch !== null) minDay = Math.min(minDay, sEpoch);
      if (fEpoch !== null) maxDay = Math.max(maxDay, fEpoch + 1);
      if (sEpoch !== null && fEpoch === null && task.duration_days !== null) {
        maxDay = Math.max(maxDay, sEpoch + Math.max(task.duration_days, 1));
      }
      const hasValidDates = sEpoch !== null && fEpoch !== null && fEpoch >= sEpoch;
      const invalidDates = sEpoch !== null && fEpoch !== null && fEpoch < sEpoch;
      return {
        task,
        rowIdx: idx,
        sEpoch,
        fEpoch,
        hasValidDates,
        invalidDates,
      };
    });

    minDay -= 1;
    maxDay += 4;
    const spanDays = Math.max(14, maxDay - minDay + 1);
    const chartWidth = spanDays * DAY_PX;
    const chartHeight = Math.max(ROW_HEIGHT * tasks.length, ROW_HEIGHT * 3);
    const barById = new Map(bars.map((b) => [b.task.id, b]));

    const ticks: { epoch: number; x: number; label: string }[] = [];
    for (let d = 0; d <= spanDays; d += 5) {
      ticks.push({ epoch: minDay + d, x: d * DAY_PX, label: formatShortDate(minDay + d) });
    }

    const scrubberEpoch = parseIsoDay(targetDate);
    const scrubberX =
      scrubberEpoch !== null && scrubberEpoch >= minDay && scrubberEpoch <= maxDay
        ? (scrubberEpoch - minDay + 0.5) * DAY_PX
        : null;

    return { minDay, spanDays, chartWidth, chartHeight, bars, barById, ticks, scrubberX };
  }, [tasks, scheduleStartDate, targetDate]);

  if (tasks.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-xs text-slate-400">
        No construction activities yet. Load the demonstration commercial-building sequence or add activities in the Activities tab.
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="gantt-chart">
      <div className="flex flex-wrap items-center justify-between gap-3 text-[11px] text-slate-300">
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm bg-rose-500/85" /> Critical Path (TF = 0)
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm bg-cyan-500/80" /> Non-Critical Activity
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rotate-45 bg-amber-400" /> Milestone (0d)
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-1 w-4 rounded bg-slate-400/70" /> Total Float
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm border border-dashed border-amber-500/70 bg-amber-950/50" /> Missing / Invalid
          </span>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={showArrows}
              onChange={(e) => setShowArrows(e.target.checked)}
              className="accent-cyan-500"
            />
            FS Links
          </label>
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={showFloat}
              onChange={(e) => setShowFloat(e.target.checked)}
              className="accent-cyan-500"
            />
            Float
          </label>
        </div>
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/80">
        <div className="flex min-w-max">
          {/* Left activity labels column */}
          <div
            className="shrink-0 border-r border-slate-800 bg-slate-900/90"
            style={{ width: LABEL_COL_WIDTH }}
          >
            <div
              className="flex items-center justify-between border-b border-slate-800 px-3 text-[11px] font-semibold text-slate-300"
              style={{ height: HEADER_HEIGHT }}
            >
              <span>WBS &amp; Activity</span>
              <span className="text-slate-400">Dur / Float</span>
            </div>
            {layout.bars.map(({ task, invalidDates }) => {
              const isSelected = task.id === selectedTaskId;
              return (
                <button
                  key={task.id}
                  type="button"
                  onClick={() => onSelectTask(task.id)}
                  className={`flex w-full items-center justify-between gap-2 border-b border-slate-800/70 px-3 text-left text-[11px] transition-colors ${
                    isSelected
                      ? "bg-cyan-950/50 text-cyan-100"
                      : "hover:bg-slate-800/50 text-slate-200"
                  }`}
                  style={{ height: ROW_HEIGHT }}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 font-mono text-[10px] text-slate-400">{task.wbs_code}</span>
                    {task.is_milestone && (
                      <span className="inline-block h-2 w-2 shrink-0 rotate-45 bg-amber-400" title="Milestone" />
                    )}
                    <span className="truncate">{task.name}</span>
                  </span>
                  <span className="shrink-0 font-mono text-[10px] text-slate-400">
                    {invalidDates ? (
                      <span className="text-rose-400">BAD DT</span>
                    ) : task.duration_days === null ? (
                      <span className="text-amber-400">MISSING</span>
                    ) : (
                      `${task.duration_days}d`
                    )}
                    {task.total_float_days !== null ? ` / TF:${task.total_float_days}` : ""}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Right SVG Gantt canvas */}
          <div className="relative" style={{ width: layout.chartWidth }}>
            {/* Time axis header */}
            <div
              className="relative border-b border-slate-800 bg-slate-900/70"
              style={{ height: HEADER_HEIGHT }}
            >
              {layout.ticks.map((tick) => (
                <div
                  key={tick.epoch}
                  className="absolute top-0 flex h-full flex-col justify-end border-l border-slate-800/80 pb-1.5 pl-1 text-[10px] text-slate-400"
                  style={{ left: tick.x }}
                >
                  {tick.label}
                </div>
              ))}
            </div>

            <svg
              width={layout.chartWidth}
              height={layout.chartHeight}
              className="block"
              role="img"
              aria-label="Construction Schedule Gantt Chart"
            >
              <defs>
                <marker
                  id="gantt-arrow"
                  viewBox="0 0 10 10"
                  refX="9"
                  refY="5"
                  markerWidth="5"
                  markerHeight="5"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
                </marker>
              </defs>

              {/* Row stripes & vertical grid lines */}
              {layout.bars.map(({ task, rowIdx }) => (
                <rect
                  key={`bg-${task.id}`}
                  x={0}
                  y={rowIdx * ROW_HEIGHT}
                  width={layout.chartWidth}
                  height={ROW_HEIGHT}
                  fill={
                    task.id === selectedTaskId
                      ? "rgba(8, 145, 178, 0.14)"
                      : rowIdx % 2 === 1
                        ? "rgba(30, 41, 59, 0.25)"
                        : "transparent"
                  }
                />
              ))}
              {layout.bars.map(({ task, rowIdx }) => (
                <line
                  key={`hr-${task.id}`}
                  x1={0}
                  y1={(rowIdx + 1) * ROW_HEIGHT}
                  x2={layout.chartWidth}
                  y2={(rowIdx + 1) * ROW_HEIGHT}
                  stroke="rgba(51, 65, 85, 0.45)"
                  strokeWidth={1}
                />
              ))}
              {layout.ticks.map((tick) => (
                <line
                  key={`vg-${tick.epoch}`}
                  x1={tick.x}
                  y1={0}
                  x2={tick.x}
                  y2={layout.chartHeight}
                  stroke="rgba(51, 65, 85, 0.35)"
                  strokeWidth={1}
                />
              ))}

              {/* FS dependency connectors */}
              {showArrows &&
                dependencies.map((dep) => {
                  const pBar = layout.barById.get(dep.predecessor_task_id);
                  const sBar = layout.barById.get(dep.successor_task_id);
                  if (!pBar?.hasValidDates || !sBar?.hasValidDates || pBar.fEpoch === null || sBar.sEpoch === null) {
                    return null;
                  }
                  const x1 = pBar.task.is_milestone
                    ? (pBar.fEpoch - layout.minDay) * DAY_PX + 7
                    : (pBar.fEpoch - layout.minDay + 1) * DAY_PX;
                  const y1 = pBar.rowIdx * ROW_HEIGHT + ROW_HEIGHT / 2;
                  const x2 = sBar.task.is_milestone
                    ? (sBar.sEpoch - layout.minDay) * DAY_PX - 7
                    : (sBar.sEpoch - layout.minDay) * DAY_PX;
                  const y2 = sBar.rowIdx * ROW_HEIGHT + ROW_HEIGHT / 2;
                  const elbowX = x1 + 8;
                  const d =
                    x2 >= x1 + 4
                      ? `M ${x1} ${y1} L ${elbowX} ${y1} L ${elbowX} ${y2} L ${x2} ${y2}`
                      : `M ${x1} ${y1} L ${elbowX} ${y1} L ${elbowX} ${(y1 + y2) / 2} L ${x2 - 8} ${(y1 + y2) / 2} L ${x2 - 8} ${y2} L ${x2} ${y2}`;
                  return (
                    <path
                      key={dep.id}
                      d={d}
                      fill="none"
                      stroke="rgba(148, 163, 184, 0.55)"
                      strokeWidth={1.1}
                      markerEnd="url(#gantt-arrow)"
                    />
                  );
                })}

              {/* Task bars & milestones */}
              {layout.bars.map(({ task, rowIdx, sEpoch, fEpoch, hasValidDates, invalidDates }) => {
                const centerY = rowIdx * ROW_HEIGHT + ROW_HEIGHT / 2;
                if (!hasValidDates || sEpoch === null || fEpoch === null) {
                  return (
                    <g key={`bar-${task.id}`} onClick={() => onSelectTask(task.id)} className="cursor-pointer">
                      <rect
                        x={6}
                        y={centerY - 9}
                        width={110}
                        height={18}
                        rx={4}
                        fill="rgba(120, 53, 15, 0.35)"
                        stroke={invalidDates ? "#f43f5e" : "#f59e0b"}
                        strokeDasharray="4 2"
                      />
                      <text x={14} y={centerY + 3.5} fill="#fde68a" fontSize={9.5}>
                        {invalidDates ? "Invalid dates" : task.duration_days === null ? "Missing duration" : "Run CPM"}
                      </text>
                    </g>
                  );
                }

                const xStart = (sEpoch - layout.minDay) * DAY_PX;
                if (task.is_milestone) {
                  const mx = xStart;
                  return (
                    <g key={`ms-${task.id}`} onClick={() => onSelectTask(task.id)} className="cursor-pointer">
                      <title>{`${task.wbs_code} ${task.name} (Milestone: ${task.planned_start_date ?? task.manual_start_date})`}</title>
                      <polygon
                        points={`${mx},${centerY - 7} ${mx + 7},${centerY} ${mx},${centerY + 7} ${mx - 7},${centerY}`}
                        fill={task.is_critical ? "#fb7185" : "#fbbf24"}
                        stroke="#0f172a"
                        strokeWidth={1.2}
                      />
                      <text x={mx + 11} y={centerY + 3.5} fill="#fcd34d" fontSize={10}>
                        {task.wbs_code}
                      </text>
                    </g>
                  );
                }

                const durationDays = Math.max(1, fEpoch - sEpoch + 1);
                const width = Math.max(DAY_PX * 0.85, durationDays * DAY_PX);
                const barFill = task.is_critical
                  ? "rgba(244, 63, 94, 0.85)"
                  : "rgba(6, 182, 212, 0.78)";
                const barStroke = task.id === selectedTaskId ? "#f8fafc" : "rgba(15, 23, 42, 0.7)";
                const floatWidth =
                  showFloat && task.total_float_days && task.total_float_days > 0
                    ? task.total_float_days * DAY_PX
                    : 0;

                return (
                  <g key={`bar-${task.id}`} onClick={() => onSelectTask(task.id)} className="cursor-pointer">
                    <title>
                      {`${task.wbs_code} ${task.name}\n${task.planned_start_date ?? task.manual_start_date} → ${task.planned_finish_date ?? task.manual_finish_date} (${task.duration_days}d)\nTF: ${task.total_float_days ?? "-"}d | FF: ${task.free_float_days ?? "-"}d | IFC links: ${task.element_ids.length}`}
                    </title>
                    {floatWidth > 0 && (
                      <line
                        x1={xStart + width}
                        y1={centerY}
                        x2={xStart + width + floatWidth}
                        y2={centerY}
                        stroke="rgba(148, 163, 184, 0.65)"
                        strokeWidth={2}
                        strokeDasharray="3 3"
                      />
                    )}
                    <rect
                      x={xStart}
                      y={centerY - 9}
                      width={width}
                      height={18}
                      rx={4}
                      fill={barFill}
                      stroke={barStroke}
                      strokeWidth={task.id === selectedTaskId ? 1.8 : 1}
                    />
                    {width >= 42 && (
                      <text
                        x={xStart + 6}
                        y={centerY + 3.5}
                        fill="#ffffff"
                        fontSize={10}
                        fontWeight={500}
                      >
                        {task.duration_days}d
                        {task.element_ids.length > 0 ? ` · ${task.element_ids.length}▲` : ""}
                      </text>
                    )}
                  </g>
                );
              })}

              {/* 4D Timeline scrubber line */}
              {layout.scrubberX !== null && (
                <g>
                  <line
                    x1={layout.scrubberX}
                    y1={0}
                    x2={layout.scrubberX}
                    y2={layout.chartHeight}
                    stroke="#34d399"
                    strokeWidth={2}
                  />
                  <circle cx={layout.scrubberX} cy={6} r={4} fill="#34d399" />
                </g>
              )}
            </svg>
          </div>
        </div>
      </div>
    </div>
  );
}
