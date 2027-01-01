import { useMemo } from "react";
import type {
  MemberResult,
  NodeDisplacement,
  StructuralModelRequest,
} from "./types";

export type CanvasMode = "model" | "deformed" | "shear" | "moment";

interface StructuralCanvasProps {
  model: StructuralModelRequest;
  mode: CanvasMode;
  onModeChange?: (mode: CanvasMode) => void;
  showModeTabs?: boolean;
  memberResults?: Record<string, MemberResult> | null;
  nodeDisplacements?: Record<string, NodeDisplacement> | null;
  selectedNodeId?: string | null;
  selectedMemberId?: string | null;
  onSelectNode?: (id: string) => void;
  onSelectMember?: (id: string) => void;
  isDemo?: boolean;
}

const WIDTH = 720;
const HEIGHT = 340;
const PAD = 64;

function toMeters(value: number, unit: string): number {
  const u = unit.trim().toLowerCase();
  if (u === "m" || u === "meter" || u === "meters") return value;
  if (u === "mm") return value / 1000;
  if (u === "cm") return value / 100;
  if (u === "ft" || u === "foot" || u === "feet") return value * 0.3048;
  if (u === "in" || u === "inch" || u === "inches") return value * 0.0254;
  return value;
}

export function StructuralCanvas({
  model,
  mode,
  onModeChange,
  showModeTabs = true,
  memberResults,
  nodeDisplacements,
  selectedNodeId,
  selectedMemberId,
  onSelectNode,
  onSelectMember,
  isDemo = false,
}: StructuralCanvasProps) {
  const nodeCoords = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    for (const n of model.nodes) {
      map.set(n.id, {
        x: toMeters(n.x_value, n.coord_unit),
        y: toMeters(n.y_value, n.coord_unit),
      });
    }
    return map;
  }, [model.nodes]);

  const layout = useMemo(() => {
    if (model.nodes.length === 0) return null;
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const n of model.nodes) {
      const p = nodeCoords.get(n.id)!;
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y);
    }
    const spanX = Math.max(maxX - minX, 1);
    const spanY = Math.max(maxY - minY, 1);
    const isFlatHorizontal = maxY - minY < 1e-6;
    const drawW = WIDTH - PAD * 2;
    const drawH = HEIGHT - PAD * 2;
    const scale = isFlatHorizontal ? drawW / spanX : Math.min(drawW / spanX, drawH / spanY);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;

    const toSvg = (x: number, y: number) => ({
      sx: WIDTH / 2 + (x - cx) * scale,
      sy: HEIGHT / 2 - (y - cy) * scale,
    });
    return { scale, toSvg, spanX, spanY, isFlatHorizontal };
  }, [model.nodes, nodeCoords]);

  const scaleFactors = useMemo(() => {
    let maxDispM = 0;
    let maxShear = 0;
    let maxMoment = 0;
    if (memberResults) {
      for (const mr of Object.values(memberResults)) {
        maxShear = Math.max(maxShear, mr.max_abs_shear_kn);
        maxMoment = Math.max(maxMoment, mr.max_abs_moment_kn_m);
        for (const s of mr.diagrams) {
          const d = Math.hypot(s.global_ux_mm, s.global_uy_mm) / 1000;
          maxDispM = Math.max(maxDispM, d);
        }
      }
    }
    const dispVisualScalePx = maxDispM > 1e-12 ? 48 / maxDispM : 0;
    const shearVisualScalePx = maxShear > 1e-12 ? 44 / maxShear : 0;
    const momentVisualScalePx = maxMoment > 1e-12 ? 52 / maxMoment : 0;
    const dispMult =
      layout && maxDispM > 1e-12 ? dispVisualScalePx / (maxDispM * layout.scale) : 0;
    return {
      maxDispMm: maxDispM * 1000,
      maxShear,
      maxMoment,
      dispVisualScalePx,
      shearVisualScalePx,
      momentVisualScalePx,
      dispMult: Math.round(dispMult),
    };
  }, [memberResults, layout]);

  const hasResults = Boolean(memberResults && Object.keys(memberResults).length > 0);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs text-slate-300">
          <span className="font-semibold">2D Structural View</span>
          {isDemo && (
            <span className="rounded border border-fuchsia-500/50 bg-fuchsia-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-fuchsia-200">
              DEMONSTRATION
            </span>
          )}
          {mode === "deformed" && scaleFactors.maxDispMm > 0 && (
            <span className="text-[11px] text-cyan-300">
              Max disp: {scaleFactors.maxDispMm.toFixed(3)} mm (visually magnified ~
              {scaleFactors.dispMult > 0 ? scaleFactors.dispMult : 1}×)
            </span>
          )}
          {mode === "shear" && scaleFactors.maxShear > 0 && (
            <span className="text-[11px] text-amber-300">
              Max |V|: {scaleFactors.maxShear.toFixed(2)} kN
            </span>
          )}
          {mode === "moment" && scaleFactors.maxMoment > 0 && (
            <span className="text-[11px] text-emerald-300">
              Max |M|: {scaleFactors.maxMoment.toFixed(2)} kN·m (sagging plotted on tension side)
            </span>
          )}
        </div>
        {showModeTabs && onModeChange && (
          <div className="flex flex-wrap gap-1">
            {(
              [
                { id: "model", label: "Model" },
                { id: "deformed", label: "Deformed", requiresResults: true },
                { id: "shear", label: "Shear (SFD)", requiresResults: true },
                { id: "moment", label: "Moment (BMD)", requiresResults: true },
              ] as Array<{ id: CanvasMode; label: string; requiresResults?: boolean }>
            ).map((btn) => {
              const disabled = Boolean(btn.requiresResults && !hasResults);
              return (
                <button
                  key={btn.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => onModeChange(btn.id)}
                  className={`rounded-md border px-2 py-1 text-[11px] font-medium transition ${
                    mode === btn.id
                      ? "border-cyan-500/70 bg-cyan-950/70 text-cyan-200"
                      : disabled
                        ? "cursor-not-allowed border-slate-800 bg-slate-900/40 text-slate-600"
                        : "border-slate-700 bg-slate-900 text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  {btn.label}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {!layout ? (
        <div className="flex h-[280px] items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-500">
          No structural nodes entered yet. Add nodes and members below, or opt-in to load a scoped Demonstration model.
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          className="h-[320px] w-full rounded-lg border border-slate-800/80 bg-slate-950"
          role="img"
          aria-label="2D structural frame model and analysis diagram"
        >
          {/* Subtle grid */}
          <defs>
            <pattern id="struct-grid" width="32" height="32" patternUnits="userSpaceOnUse">
              <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#1e293b" strokeWidth="0.6" />
            </pattern>
            <marker
              id="load-arrow"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="5"
              markerHeight="5"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b" />
            </marker>
            <marker
              id="nodal-arrow"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#f43f5e" />
            </marker>
          </defs>
          <rect width={WIDTH} height={HEIGHT} fill="url(#struct-grid)" />

          {/* Force diagrams (SFD / BMD) */}
          {(mode === "shear" || mode === "moment") &&
            memberResults &&
            model.members.map((m) => {
              const mr = memberResults[m.id];
              const p1 = nodeCoords.get(m.start_node_id);
              const p2 = nodeCoords.get(m.end_node_id);
              if (!mr || !p1 || !p2) return null;
              const s1 = layout.toSvg(p1.x, p1.y);
              const s2 = layout.toSvg(p2.x, p2.y);
              const dx = s2.sx - s1.sx;
              const dy = s2.sy - s1.sy;
              const lenPx = Math.hypot(dx, dy) || 1;
              // Screen perpendicular pointing "up/left" relative to member i->j
              const nx = dy / lenPx;
              const ny = -dx / lenPx;
              const vScale =
                mode === "shear"
                  ? scaleFactors.shearVisualScalePx
                  : scaleFactors.momentVisualScalePx;
              const pts = mr.diagrams.map((pt) => {
                const bx = s1.sx + dx * pt.xi;
                const by = s1.sy + dy * pt.xi;
                const val = mode === "shear" ? pt.shear_kn : -pt.moment_kn_m;
                return { x: bx + nx * val * vScale, y: by + ny * val * vScale };
              });
              const poly = [
                `${s1.sx.toFixed(1)},${s1.sy.toFixed(1)}`,
                ...pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`),
                `${s2.sx.toFixed(1)},${s2.sy.toFixed(1)}`,
              ].join(" ");
              const fill = mode === "shear" ? "rgba(245,158,11,0.22)" : "rgba(16,185,129,0.22)";
              const stroke = mode === "shear" ? "#f59e0b" : "#10b981";
              return (
                <g key={`diag-${m.id}`}>
                  <polygon points={poly} fill={fill} stroke={stroke} strokeWidth="1.5" />
                </g>
              );
            })}

          {/* Deformed shape overlay */}
          {mode === "deformed" &&
            memberResults &&
            model.members.map((m) => {
              const mr = memberResults[m.id];
              const p1 = nodeCoords.get(m.start_node_id);
              const p2 = nodeCoords.get(m.end_node_id);
              if (!mr || !p1 || !p2) return null;
              const maxDispMm = scaleFactors.maxDispMm || 1;
              const dScalePx = scaleFactors.dispVisualScalePx / maxDispMm;
              const dPath = mr.diagrams
                .map((pt, idx) => {
                  const base = layout.toSvg(
                    p1.x + (p2.x - p1.x) * pt.xi,
                    p1.y + (p2.y - p1.y) * pt.xi,
                  );
                  const px = base.sx + pt.global_ux_mm * dScalePx;
                  const py = base.sy - pt.global_uy_mm * dScalePx;
                  return `${idx === 0 ? "M" : "L"} ${px.toFixed(1)} ${py.toFixed(1)}`;
                })
                .join(" ");
              return (
                <path
                  key={`def-${m.id}`}
                  d={dPath}
                  fill="none"
                  stroke="#22d3ee"
                  strokeWidth="2.5"
                />
              );
            })}

          {/* Members */}
          {model.members.map((m) => {
            const p1 = nodeCoords.get(m.start_node_id);
            const p2 = nodeCoords.get(m.end_node_id);
            if (!p1 || !p2) return null;
            const s1 = layout.toSvg(p1.x, p1.y);
            const s2 = layout.toSvg(p2.x, p2.y);
            const isSelected = selectedMemberId === m.id;
            const mx = (s1.sx + s2.sx) / 2;
            const my = (s1.sy + s2.sy) / 2;
            return (
              <g
                key={m.id}
                onClick={() => onSelectMember?.(m.id)}
                className={onSelectMember ? "cursor-pointer" : ""}
              >
                <line
                  x1={s1.sx}
                  y1={s1.sy}
                  x2={s2.sx}
                  y2={s2.sy}
                  stroke={isSelected ? "#22d3ee" : mode === "deformed" ? "#475569" : "#94a3b8"}
                  strokeWidth={isSelected ? 5 : mode === "deformed" ? 1.5 : 3.2}
                  strokeDasharray={mode === "deformed" ? "5 4" : undefined}
                  strokeLinecap="round"
                />
                <rect
                  x={mx - 18}
                  y={my - 10}
                  width={36}
                  height={16}
                  rx={4}
                  fill="#0f172a"
                  stroke={isSelected ? "#22d3ee" : "#334155"}
                  strokeWidth="1"
                />
                <text
                  x={mx}
                  y={my + 2}
                  textAnchor="middle"
                  fontSize="10"
                  fill={isSelected ? "#67e8f9" : "#cbd5e1"}
                  fontFamily="ui-monospace, monospace"
                >
                  {m.id}
                </text>
              </g>
            );
          })}

          {/* Member uniform distributed loads (model mode) */}
          {mode === "model" &&
            model.member_loads.map((ml) => {
              const m = model.members.find((x) => x.id === ml.member_id);
              if (!m) return null;
              const p1 = nodeCoords.get(m.start_node_id);
              const p2 = nodeCoords.get(m.end_node_id);
              if (!p1 || !p2 || ml.w_value === 0) return null;
              const s1 = layout.toSvg(p1.x, p1.y);
              const s2 = layout.toSvg(p2.x, p2.y);
              const sign = ml.w_value < 0 ? 1 : -1;
              const arrowLen = 24;
              const dx = s2.sx - s1.sx;
              const dy = s2.sy - s1.sy;
              const lenPx = Math.hypot(dx, dy) || 1;
              const isLocal = ml.direction === "LOCAL_PERP";
              const ux = isLocal ? (-dy / lenPx) * sign : 0;
              const uy = isLocal ? (dx / lenPx) * sign : sign;
              const count = 5;
              return (
                <g key={`ml-${ml.id}`}>
                  {Array.from({ length: count }).map((_, i) => {
                    const t = i / (count - 1);
                    const bx = s1.sx + dx * t;
                    const by = s1.sy + dy * t;
                    const sx = bx - ux * arrowLen;
                    const sy = by - uy * arrowLen;
                    return (
                      <line
                        key={i}
                        x1={sx}
                        y1={sy}
                        x2={bx - ux * 3}
                        y2={by - uy * 3}
                        stroke="#f59e0b"
                        strokeWidth="1.4"
                        markerEnd="url(#load-arrow)"
                      />
                    );
                  })}
                  <line
                    x1={s1.sx - ux * arrowLen}
                    y1={s1.sy - uy * arrowLen}
                    x2={s2.sx - ux * arrowLen}
                    y2={s2.sy - uy * arrowLen}
                    stroke="#f59e0b"
                    strokeWidth="1.2"
                  />
                  <text
                    x={(s1.sx + s2.sx) / 2 - ux * (arrowLen + 10)}
                    y={(s1.sy + s2.sy) / 2 - uy * (arrowLen + 10)}
                    textAnchor="middle"
                    fontSize="10"
                    fill="#fbbf24"
                  >
                    {ml.w_value} {ml.load_unit}
                  </text>
                </g>
              );
            })}

          {/* Nodal point loads (model mode) */}
          {mode === "model" &&
            model.nodal_loads.map((nl) => {
              const p = nodeCoords.get(nl.node_id);
              if (!p) return null;
              const s = layout.toSvg(p.x, p.y);
              const mag = Math.hypot(nl.fx_value, nl.fy_value);
              if (mag <= 1e-12 && Math.abs(nl.mz_value) <= 1e-12) return null;
              const ux = mag > 0 ? nl.fx_value / mag : 0;
              const uy = mag > 0 ? -nl.fy_value / mag : 0;
              return (
                <g key={`nl-${nl.id}`}>
                  {mag > 0 && (
                    <>
                      <line
                        x1={s.sx - ux * 42}
                        y1={s.sy - uy * 42}
                        x2={s.sx - ux * 8}
                        y2={s.sy - uy * 8}
                        stroke="#f43f5e"
                        strokeWidth="2.2"
                        markerEnd="url(#nodal-arrow)"
                      />
                      <text
                        x={s.sx - ux * 48}
                        y={s.sy - uy * 48 + 3}
                        textAnchor="middle"
                        fontSize="10"
                        fill="#fda4af"
                      >
                        {nl.fx_value !== 0 ? `Fx=${nl.fx_value}` : ""}{" "}
                        {nl.fy_value !== 0 ? `Fy=${nl.fy_value}` : ""} {nl.force_unit}
                      </text>
                    </>
                  )}
                </g>
              );
            })}

          {/* Nodes & Support Symbols */}
          {model.nodes.map((n) => {
            const p = nodeCoords.get(n.id)!;
            const s = layout.toSvg(p.x, p.y);
            const isSelected = selectedNodeId === n.id;
            const isFixed = n.restraint_ux && n.restraint_uy && n.restraint_rz;
            const isPin = n.restraint_ux && n.restraint_uy && !n.restraint_rz;
            const isRoller = !n.restraint_ux && n.restraint_uy && !n.restraint_rz;
            const disp = nodeDisplacements?.[n.id];

            return (
              <g
                key={n.id}
                onClick={() => onSelectNode?.(n.id)}
                className={onSelectNode ? "cursor-pointer" : ""}
              >
                {isFixed && (
                  <g>
                    <line
                      x1={s.sx - 12}
                      y1={s.sy + 4}
                      x2={s.sx + 12}
                      y2={s.sy + 4}
                      stroke="#38bdf8"
                      strokeWidth="3"
                    />
                    <line
                      x1={s.sx - 10}
                      y1={s.sy + 11}
                      x2={s.sx - 4}
                      y2={s.sy + 4}
                      stroke="#38bdf8"
                      strokeWidth="1.2"
                    />
                    <line
                      x1={s.sx - 2}
                      y1={s.sy + 11}
                      x2={s.sx + 4}
                      y2={s.sy + 4}
                      stroke="#38bdf8"
                      strokeWidth="1.2"
                    />
                    <line
                      x1={s.sx + 6}
                      y1={s.sy + 11}
                      x2={s.sx + 12}
                      y2={s.sy + 4}
                      stroke="#38bdf8"
                      strokeWidth="1.2"
                    />
                  </g>
                )}
                {isPin && (
                  <polygon
                    points={`${s.sx},${s.sy + 3} ${s.sx - 9},${s.sy + 15} ${s.sx + 9},${s.sy + 15}`}
                    fill="#0f172a"
                    stroke="#38bdf8"
                    strokeWidth="1.8"
                  />
                )}
                {isRoller && (
                  <g>
                    <polygon
                      points={`${s.sx},${s.sy + 3} ${s.sx - 8},${s.sy + 12} ${s.sx + 8},${s.sy + 12}`}
                      fill="#0f172a"
                      stroke="#38bdf8"
                      strokeWidth="1.6"
                    />
                    <circle cx={s.sx - 4} cy={s.sy + 15} r="2.2" fill="#38bdf8" />
                    <circle cx={s.sx + 4} cy={s.sy + 15} r="2.2" fill="#38bdf8" />
                  </g>
                )}
                <circle
                  cx={s.sx}
                  cy={s.sy}
                  r={isSelected ? 7 : 5}
                  fill={isSelected ? "#22d3ee" : "#e2e8f0"}
                  stroke="#0f172a"
                  strokeWidth="2"
                />
                <text
                  x={s.sx + 9}
                  y={s.sy - 8}
                  fontSize="11"
                  fontWeight="600"
                  fill={isSelected ? "#67e8f9" : "#f8fafc"}
                  fontFamily="ui-monospace, monospace"
                >
                  {n.id}
                </text>
                {mode === "deformed" && disp && (
                  <text
                    x={s.sx + 9}
                    y={s.sy + 26}
                    fontSize="9"
                    fill="#67e8f9"
                  >
                    ({disp.ux_mm.toFixed(2)}, {disp.uy_mm.toFixed(2)}) mm
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
