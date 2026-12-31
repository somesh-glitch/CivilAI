import { CheckCircle2, Clock, FlaskConical, Slash } from "lucide-react";
import type { ModuleReadiness } from "../lib/types";

const CONFIG: Record<
  ModuleReadiness,
  { label: string; classes: string; Icon: typeof CheckCircle2 }
> = {
  WORKING: {
    label: "Working",
    classes: "border-emerald-500/50 bg-emerald-950/70 text-emerald-200",
    Icon: CheckCircle2,
  },
  PROTOTYPE: {
    label: "Prototype",
    classes: "border-sky-500/50 bg-sky-950/70 text-sky-200",
    Icon: FlaskConical,
  },
  UNAVAILABLE: {
    label: "Unavailable",
    classes: "border-rose-500/50 bg-rose-950/70 text-rose-200",
    Icon: Slash,
  },
  PLANNED: {
    label: "Planned",
    classes: "border-slate-600 bg-slate-800/80 text-slate-300",
    Icon: Clock,
  },
};

export function ReadinessBadge({ readiness }: { readiness: ModuleReadiness }) {
  const { label, classes, Icon } = CONFIG[readiness];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-wide ${classes}`}
    >
      <Icon className="h-3 w-3" />
      {label}
    </span>
  );
}
