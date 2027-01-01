import { AlertTriangle, CheckCircle2, Cpu, ShieldAlert, Wrench } from "lucide-react";
import type { CalculationResultCard, ResultProvenanceLabel } from "./types";

const CLASSIFICATION_STYLES: Record<ResultProvenanceLabel, string> = {
  CALCULATED: "border-cyan-500/40 bg-cyan-950/50 text-cyan-200",
  ESTIMATED: "border-amber-500/40 bg-amber-950/50 text-amber-200",
  PARAMETRIC_UNVERIFIED: "border-amber-500/40 bg-amber-950/50 text-amber-200",
  INDEPENDENTLY_CHECKED: "border-sky-500/40 bg-sky-950/50 text-sky-200",
  ENGINEER_APPROVED: "border-emerald-500/40 bg-emerald-950/50 text-emerald-200",
  SYNTHETIC_DEMO: "border-fuchsia-500/40 bg-fuchsia-950/50 text-fuchsia-200",
  NOT_APPLICABLE: "border-slate-700 bg-slate-800/70 text-slate-300",
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/\.?0+$/, "");
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

interface ResultCardProps {
  card: CalculationResultCard;
}

export function ResultCard({ card }: ResultCardProps) {
  const badgeClass = CLASSIFICATION_STYLES[card.result_classification] ?? CLASSIFICATION_STYLES.CALCULATED;

  return (
    <div className="rounded-xl border border-slate-700/80 bg-slate-950/80 p-3.5 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 font-semibold text-slate-100">
              <Wrench className="h-3.5 w-3.5 text-cyan-400" />
              {card.module}:{card.method_name}
            </span>
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide ${badgeClass}`}
            >
              {card.result_classification}
            </span>
            {card.is_safety_critical && (
              <span className="rounded-full border border-rose-500/40 bg-rose-950/50 px-2 py-0.5 text-[10px] font-semibold text-rose-200">
                SAFETY-CRITICAL
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1">
              <Cpu className="h-3 w-3 text-slate-500" />
              Engine: <code className="text-slate-200">{card.software_engine}</code>
            </span>
            {card.method_version && <span>v{card.method_version}</span>}
          </div>
        </div>

        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${
            card.approved_by_engineer
              ? "border-emerald-500/40 bg-emerald-950/60 text-emerald-200"
              : "border-amber-500/40 bg-amber-950/60 text-amber-200"
          }`}
        >
          {card.approved_by_engineer ? (
            <CheckCircle2 className="h-3 w-3" />
          ) : (
            <ShieldAlert className="h-3 w-3" />
          )}
          {card.approved_by_engineer ? "APPROVED BY ENGINEER" : card.validation_status}
        </span>
      </div>

      <div
        className={`mt-2.5 rounded-lg border px-2.5 py-1.5 text-[11px] ${
          card.approved_by_engineer
            ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
            : "border-amber-500/30 bg-amber-950/30 text-amber-200"
        }`}
      >
        {card.approval_note}
      </div>

      {card.inputs.length > 0 && (
        <div className="mt-3">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Inputs (with units)
          </div>
          <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
            {card.inputs.map((inp) => (
              <div
                key={`in-${inp.name}`}
                className="flex items-baseline justify-between gap-2 rounded-md border border-slate-800 bg-slate-900/70 px-2 py-1"
              >
                <span className="truncate text-slate-400">{inp.name}</span>
                <span className="font-mono text-slate-100">
                  {formatValue(inp.value)}
                  {inp.unit ? <span className="ml-1 text-cyan-300">{inp.unit}</span> : null}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {card.outputs.length > 0 && (
        <div className="mt-3">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Results (with units & provenance)
          </div>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {card.outputs.map((out, idx) => (
              <div
                key={`out-${out.name}-${out.unit ?? idx}`}
                className="rounded-md border border-slate-800 bg-slate-900/90 px-2.5 py-1.5"
              >
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-slate-300">{out.name}</span>
                  <span className="font-mono font-semibold text-slate-50">
                    {formatValue(out.value)}
                    {out.unit ? <span className="ml-1 text-cyan-300">{out.unit}</span> : null}
                  </span>
                </div>
                <div className="mt-0.5 flex items-center justify-between gap-2 text-[10px] text-slate-500">
                  <span className="truncate">{out.formula_note ?? ""}</span>
                  <span>{out.provenance}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {card.assumptions.length > 0 && (
        <div className="mt-3">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Assumptions
          </div>
          <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-slate-300">
            {card.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}

      {card.limitations.length > 0 && (
        <div className="mt-2.5">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Limitations
          </div>
          <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-slate-400">
            {card.limitations.map((lim) => (
              <li key={lim}>{lim}</li>
            ))}
          </ul>
        </div>
      )}

      {card.warnings.length > 0 && (
        <div className="mt-2.5 space-y-1">
          {card.warnings.map((w) => (
            <div
              key={w}
              className="flex items-start gap-1.5 rounded-md border border-amber-500/30 bg-amber-950/30 px-2 py-1 text-[11px] text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {card.inputs_hash && (
        <div className="mt-2 text-[10px] text-slate-500">
          Inputs SHA-256: <code className="text-slate-400">{card.inputs_hash.slice(0, 16)}…</code>
        </div>
      )}
    </div>
  );
}
