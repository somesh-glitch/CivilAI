export type ValidationStatus =
  | "NOT_RUN"
  | "DRAFT_COMPUTED"
  | "VERIFICATION_FAILED"
  | "ENGINEER_REVIEW_REQUIRED"
  | "APPROVED_BY_ENGINEER"
  | "REJECTED_BY_ENGINEER"
  | "STALE_SUPERSEDED";

const STYLES: Record<ValidationStatus, string> = {
  NOT_RUN: "border-slate-600 bg-slate-800 text-slate-200",
  DRAFT_COMPUTED: "border-sky-500/50 bg-sky-950/60 text-sky-200",
  VERIFICATION_FAILED: "border-red-500/60 bg-red-950/70 text-red-200",
  ENGINEER_REVIEW_REQUIRED: "border-amber-500/60 bg-amber-950/70 text-amber-200",
  APPROVED_BY_ENGINEER: "border-emerald-500/60 bg-emerald-950/70 text-emerald-200",
  REJECTED_BY_ENGINEER: "border-rose-500/60 bg-rose-950/70 text-rose-200",
  STALE_SUPERSEDED: "border-orange-500/60 bg-orange-950/70 text-orange-200",
};

const LABELS: Record<ValidationStatus, string> = {
  NOT_RUN: "Not Run",
  DRAFT_COMPUTED: "Draft Computed",
  VERIFICATION_FAILED: "Verification Failed",
  ENGINEER_REVIEW_REQUIRED: "Engineer Review Required",
  APPROVED_BY_ENGINEER: "Approved by Engineer",
  REJECTED_BY_ENGINEER: "Rejected by Engineer",
  STALE_SUPERSEDED: "Stale — Re-run Needed",
};

export function ValidationStatusBadge({ status }: { status: ValidationStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-wide ${STYLES[status]}`}
    >
      {LABELS[status]}
    </span>
  );
}
