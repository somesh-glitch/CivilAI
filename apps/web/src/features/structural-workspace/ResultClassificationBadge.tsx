import type { ResultClassification } from "./types";

const STYLES: Record<ResultClassification, string> = {
  DEMONSTRATION: "border-fuchsia-500/60 bg-fuchsia-950/60 text-fuchsia-200",
  CALCULATED: "border-sky-500/60 bg-sky-950/60 text-sky-200",
  INDEPENDENTLY_CHECKED: "border-teal-500/60 bg-teal-950/60 text-teal-200",
  ENGINEER_APPROVED: "border-emerald-500/60 bg-emerald-950/60 text-emerald-200",
};

const LABELS: Record<ResultClassification, string> = {
  DEMONSTRATION: "Demonstration",
  CALCULATED: "Calculated",
  INDEPENDENTLY_CHECKED: "Independently checked",
  ENGINEER_APPROVED: "Engineer approved",
};

export function ResultClassificationBadge({
  classification,
}: {
  classification: ResultClassification;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold tracking-wide ${STYLES[classification]}`}
    >
      {LABELS[classification]}
    </span>
  );
}
