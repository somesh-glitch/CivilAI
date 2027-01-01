import { useMemo, useState } from "react";
import type { FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Hammer, Loader2 } from "lucide-react";
import type { ConceptBuildingInput } from "./types";

export interface ConceptGeneratorFormProps {
  onSubmit: (payload: ConceptBuildingInput) => Promise<void> | void;
  isSubmitting?: boolean;
  serverError?: string | null;
}

interface FormValues {
  name: string;
  footprint_length_m: string;
  footprint_width_m: string;
  storey_count: string;
  storey_height_m: string;
  grid_spacing_x_m: string;
  grid_spacing_y_m: string;
  column_width_m: string;
  column_depth_m: string;
  beam_width_m: string;
  beam_depth_m: string;
  slab_thickness_m: string;
  concrete_grade_label: string;
}

const INITIAL_EMPTY_VALUES: FormValues = {
  name: "",
  footprint_length_m: "",
  footprint_width_m: "",
  storey_count: "",
  storey_height_m: "",
  grid_spacing_x_m: "",
  grid_spacing_y_m: "",
  column_width_m: "",
  column_depth_m: "",
  beam_width_m: "",
  beam_depth_m: "",
  slab_thickness_m: "",
  concrete_grade_label: "",
};

const GRID_TOL = 1e-6;
const MAX_BAYS = 50;

const REQUIRED_POSITIVE_NUMBERS: Array<{ key: keyof FormValues; label: string; unit?: string; integer?: boolean }> = [
  { key: "footprint_width_m", label: "Building width X", unit: "m" },
  { key: "footprint_length_m", label: "Building length Y", unit: "m" },
  { key: "storey_count", label: "Number of floors", unit: "floors", integer: true },
  { key: "storey_height_m", label: "Floor-to-floor height", unit: "m" },
  { key: "grid_spacing_x_m", label: "Grid spacing X", unit: "m" },
  { key: "grid_spacing_y_m", label: "Grid spacing Y", unit: "m" },
  { key: "column_width_m", label: "Column width", unit: "m" },
  { key: "column_depth_m", label: "Column depth", unit: "m" },
  { key: "beam_width_m", label: "Beam width", unit: "m" },
  { key: "beam_depth_m", label: "Beam depth", unit: "m" },
  { key: "slab_thickness_m", label: "Slab thickness", unit: "m" },
];

function checkGridAxis(totalRaw: string, spacingRaw: string): { valid: boolean; bays?: number; message?: string } {
  const total = Number(totalRaw);
  const spacing = Number(spacingRaw);
  if (!totalRaw.trim() || !spacingRaw.trim() || !Number.isFinite(total) || !Number.isFinite(spacing) || total <= 0 || spacing <= 0) {
    return { valid: false };
  }
  if (spacing > total + GRID_TOL) {
    return { valid: false, message: `Spacing (${spacing} m) exceeds total dimension (${total} m).` };
  }
  const ratio = total / spacing;
  const bays = Math.round(ratio);
  if (bays < 1 || Math.abs(ratio - bays) > GRID_TOL) {
    const remainder = total - Math.floor(total / spacing) * spacing;
    return {
      valid: false,
      message: `${total} m / ${spacing} m = ${ratio.toFixed(3)} (remainder ${remainder.toFixed(3)} m). Must be an exact whole multiple.`,
    };
  }
  if (bays > MAX_BAYS) {
    return { valid: false, message: `Produces ${bays} bays (maximum ${MAX_BAYS}).` };
  }
  return { valid: true, bays };
}

export function ConceptGeneratorForm({
  onSubmit,
  isSubmitting = false,
  serverError = null,
}: ConceptGeneratorFormProps) {
  const [values, setValues] = useState<FormValues>(INITIAL_EMPTY_VALUES);
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});
  const [missingSummary, setMissingSummary] = useState<string[]>([]);

  const gridXPreview = useMemo(
    () => checkGridAxis(values.footprint_width_m, values.grid_spacing_x_m),
    [values.footprint_width_m, values.grid_spacing_x_m],
  );
  const gridYPreview = useMemo(
    () => checkGridAxis(values.footprint_length_m, values.grid_spacing_y_m),
    [values.footprint_length_m, values.grid_spacing_y_m],
  );

  function updateField(key: keyof FormValues, value: string) {
    setValues((prev) => ({ ...prev, [key]: value }));
    setValidationErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const errors: Record<string, string> = {};
    const missing: string[] = [];

    if (!values.name.trim()) {
      errors.name = "Building name is required.";
      missing.push("Building name");
    }

    const parsedNumbers: Partial<Record<keyof FormValues, number>> = {};
    for (const field of REQUIRED_POSITIVE_NUMBERS) {
      const raw = values[field.key].trim();
      const labelWithUnit = field.unit ? `${field.label} (${field.unit})` : field.label;
      if (!raw) {
        errors[field.key] = `${labelWithUnit} is required.`;
        missing.push(field.label);
        continue;
      }
      const num = Number(raw);
      if (!Number.isFinite(num) || num <= 0) {
        errors[field.key] = `${labelWithUnit} must be greater than 0.`;
        continue;
      }
      if (field.integer && !Number.isInteger(num)) {
        errors[field.key] = `${labelWithUnit} must be a whole integer.`;
        continue;
      }
      parsedNumbers[field.key] = num;
    }

    // Grid spacing consistency checks
    if (parsedNumbers.footprint_width_m && parsedNumbers.grid_spacing_x_m) {
      const checkX = checkGridAxis(values.footprint_width_m, values.grid_spacing_x_m);
      if (!checkX.valid && checkX.message) {
        errors.grid_spacing_x_m = checkX.message;
      }
    }
    if (parsedNumbers.footprint_length_m && parsedNumbers.grid_spacing_y_m) {
      const checkY = checkGridAxis(values.footprint_length_m, values.grid_spacing_y_m);
      if (!checkY.valid && checkY.message) {
        errors.grid_spacing_y_m = checkY.message;
      }
    }

    // Member dimension sanity checks against grid spacing and storey height
    if (parsedNumbers.column_width_m && parsedNumbers.grid_spacing_x_m && parsedNumbers.column_width_m >= parsedNumbers.grid_spacing_x_m) {
      errors.column_width_m = `Column width (${parsedNumbers.column_width_m} m) must be less than grid spacing X (${parsedNumbers.grid_spacing_x_m} m).`;
    }
    if (parsedNumbers.column_depth_m && parsedNumbers.grid_spacing_y_m && parsedNumbers.column_depth_m >= parsedNumbers.grid_spacing_y_m) {
      errors.column_depth_m = `Column depth (${parsedNumbers.column_depth_m} m) must be less than grid spacing Y (${parsedNumbers.grid_spacing_y_m} m).`;
    }
    if (
      parsedNumbers.beam_width_m &&
      parsedNumbers.grid_spacing_x_m &&
      parsedNumbers.grid_spacing_y_m &&
      parsedNumbers.beam_width_m >= Math.min(parsedNumbers.grid_spacing_x_m, parsedNumbers.grid_spacing_y_m)
    ) {
      errors.beam_width_m = `Beam width (${parsedNumbers.beam_width_m} m) must be less than the smallest grid spacing.`;
    }
    if (
      parsedNumbers.storey_height_m &&
      parsedNumbers.slab_thickness_m &&
      parsedNumbers.beam_depth_m &&
      parsedNumbers.slab_thickness_m + parsedNumbers.beam_depth_m >= parsedNumbers.storey_height_m
    ) {
      errors.beam_depth_m = `Slab thickness + beam depth (${(parsedNumbers.slab_thickness_m + parsedNumbers.beam_depth_m).toFixed(3)} m) must be less than floor-to-floor height (${parsedNumbers.storey_height_m} m).`;
    }

    if (Object.keys(errors).length > 0) {
      setValidationErrors(errors);
      setMissingSummary(missing);
      return;
    }

    setValidationErrors({});
    setMissingSummary([]);
    const payload: ConceptBuildingInput = {
      name: values.name.trim(),
      footprint_width_m: parsedNumbers.footprint_width_m!,
      footprint_length_m: parsedNumbers.footprint_length_m!,
      grid_spacing_x_m: parsedNumbers.grid_spacing_x_m!,
      grid_spacing_y_m: parsedNumbers.grid_spacing_y_m!,
      bays_x: gridXPreview.bays,
      bays_y: gridYPreview.bays,
      storey_count: parsedNumbers.storey_count!,
      storey_height_m: parsedNumbers.storey_height_m!,
      column_width_m: parsedNumbers.column_width_m!,
      column_depth_m: parsedNumbers.column_depth_m!,
      beam_width_m: parsedNumbers.beam_width_m!,
      beam_depth_m: parsedNumbers.beam_depth_m!,
      slab_thickness_m: parsedNumbers.slab_thickness_m!,
      concrete_grade_label: values.concrete_grade_label.trim() || null,
    };

    await onSubmit(payload);
  }

  const inputCls = (hasError: boolean) =>
    `w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:ring-1 ${
      hasError
        ? "border-rose-500/70 focus:border-rose-400 focus:ring-rose-500/40"
        : "border-slate-700 focus:border-sky-400 focus:ring-sky-500/40"
    }`;

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5">
      <div
        role="note"
        className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-200"
      >
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div className="space-y-0.5">
          <p className="font-semibold tracking-wide">PARAMETRIC_GENERATOR_UNVERIFIED</p>
          <p className="text-amber-100/80">
            Parametric BIM prototype generating genuine IFC4 geometry (storeys, structural grid, columns, beams,
            slabs) strictly from your explicit inputs in metres (m). This is NOT an approved structural design —
            generated member sizes are NOT claimed to be safe or code-compliant.
          </p>
        </div>
      </div>

      {Object.keys(validationErrors).length > 0 && (
        <div
          role="alert"
          className="space-y-1 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200"
        >
          <p className="font-medium">Please resolve the validation errors before generating the IFC4 model.</p>
          {missingSummary.length > 0 && (
            <p className="text-rose-200/85">Missing required inputs: {missingSummary.join(", ")}.</p>
          )}
        </div>
      )}

      {serverError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/50 bg-rose-950/50 px-3.5 py-2.5 text-xs text-rose-200"
        >
          {serverError}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label htmlFor="concept-name" className="mb-1 block text-xs font-medium text-slate-300">
            Building Name *
          </label>
          <input
            id="concept-name"
            type="text"
            value={values.name}
            onChange={(e) => updateField("name", e.target.value)}
            placeholder="e.g., North Office Block"
            className={inputCls(Boolean(validationErrors.name))}
          />
          {validationErrors.name && <p className="mt-1 text-[11px] text-rose-300">{validationErrors.name}</p>}
        </div>

        <div>
          <label htmlFor="concept-width" className="mb-1 block text-xs font-medium text-slate-300">
            Building Width X (m) *
          </label>
          <input
            id="concept-width"
            type="number"
            step="any"
            min="0"
            value={values.footprint_width_m}
            onChange={(e) => updateField("footprint_width_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.footprint_width_m))}
          />
          {validationErrors.footprint_width_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.footprint_width_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-length" className="mb-1 block text-xs font-medium text-slate-300">
            Building Length Y (m) *
          </label>
          <input
            id="concept-length"
            type="number"
            step="any"
            min="0"
            value={values.footprint_length_m}
            onChange={(e) => updateField("footprint_length_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.footprint_length_m))}
          />
          {validationErrors.footprint_length_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.footprint_length_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-grid-x" className="mb-1 block text-xs font-medium text-slate-300">
            Grid Spacing X (m) *
          </label>
          <input
            id="concept-grid-x"
            type="number"
            step="any"
            min="0"
            value={values.grid_spacing_x_m}
            onChange={(e) => updateField("grid_spacing_x_m", e.target.value)}
            placeholder="Must divide Width X evenly (m)"
            className={inputCls(Boolean(validationErrors.grid_spacing_x_m))}
          />
          {gridXPreview.valid && gridXPreview.bays && !validationErrors.grid_spacing_x_m && (
            <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-emerald-300">
              <CheckCircle2 className="h-3 w-3" /> {gridXPreview.bays} bays ({gridXPreview.bays + 1} grid lines along X)
            </p>
          )}
          {!gridXPreview.valid && gridXPreview.message && !validationErrors.grid_spacing_x_m && (
            <p className="mt-1 text-[11px] text-amber-300">{gridXPreview.message}</p>
          )}
          {validationErrors.grid_spacing_x_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.grid_spacing_x_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-grid-y" className="mb-1 block text-xs font-medium text-slate-300">
            Grid Spacing Y (m) *
          </label>
          <input
            id="concept-grid-y"
            type="number"
            step="any"
            min="0"
            value={values.grid_spacing_y_m}
            onChange={(e) => updateField("grid_spacing_y_m", e.target.value)}
            placeholder="Must divide Length Y evenly (m)"
            className={inputCls(Boolean(validationErrors.grid_spacing_y_m))}
          />
          {gridYPreview.valid && gridYPreview.bays && !validationErrors.grid_spacing_y_m && (
            <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-emerald-300">
              <CheckCircle2 className="h-3 w-3" /> {gridYPreview.bays} bays ({gridYPreview.bays + 1} grid lines along Y)
            </p>
          )}
          {!gridYPreview.valid && gridYPreview.message && !validationErrors.grid_spacing_y_m && (
            <p className="mt-1 text-[11px] text-amber-300">{gridYPreview.message}</p>
          )}
          {validationErrors.grid_spacing_y_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.grid_spacing_y_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-storeys" className="mb-1 block text-xs font-medium text-slate-300">
            Number of Floors *
          </label>
          <input
            id="concept-storeys"
            type="number"
            step="1"
            min="1"
            value={values.storey_count}
            onChange={(e) => updateField("storey_count", e.target.value)}
            placeholder="Whole number of floors"
            className={inputCls(Boolean(validationErrors.storey_count))}
          />
          {validationErrors.storey_count && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.storey_count}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-storey-height" className="mb-1 block text-xs font-medium text-slate-300">
            Floor-to-Floor Height (m) *
          </label>
          <input
            id="concept-storey-height"
            type="number"
            step="any"
            min="0"
            value={values.storey_height_m}
            onChange={(e) => updateField("storey_height_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.storey_height_m))}
          />
          {validationErrors.storey_height_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.storey_height_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-col-w" className="mb-1 block text-xs font-medium text-slate-300">
            Column Width (m) *
          </label>
          <input
            id="concept-col-w"
            type="number"
            step="any"
            min="0"
            value={values.column_width_m}
            onChange={(e) => updateField("column_width_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.column_width_m))}
          />
          {validationErrors.column_width_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.column_width_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-col-d" className="mb-1 block text-xs font-medium text-slate-300">
            Column Depth (m) *
          </label>
          <input
            id="concept-col-d"
            type="number"
            step="any"
            min="0"
            value={values.column_depth_m}
            onChange={(e) => updateField("column_depth_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.column_depth_m))}
          />
          {validationErrors.column_depth_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.column_depth_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-beam-w" className="mb-1 block text-xs font-medium text-slate-300">
            Beam Width (m) *
          </label>
          <input
            id="concept-beam-w"
            type="number"
            step="any"
            min="0"
            value={values.beam_width_m}
            onChange={(e) => updateField("beam_width_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.beam_width_m))}
          />
          {validationErrors.beam_width_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.beam_width_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-beam-d" className="mb-1 block text-xs font-medium text-slate-300">
            Beam Depth (m) *
          </label>
          <input
            id="concept-beam-d"
            type="number"
            step="any"
            min="0"
            value={values.beam_depth_m}
            onChange={(e) => updateField("beam_depth_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.beam_depth_m))}
          />
          {validationErrors.beam_depth_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.beam_depth_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-slab-t" className="mb-1 block text-xs font-medium text-slate-300">
            Slab Thickness (m) *
          </label>
          <input
            id="concept-slab-t"
            type="number"
            step="any"
            min="0"
            value={values.slab_thickness_m}
            onChange={(e) => updateField("slab_thickness_m", e.target.value)}
            placeholder="Enter metres (m)"
            className={inputCls(Boolean(validationErrors.slab_thickness_m))}
          />
          {validationErrors.slab_thickness_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.slab_thickness_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-concrete" className="mb-1 block text-xs font-medium text-slate-300">
            Concrete Grade Label (Optional)
          </label>
          <input
            id="concept-concrete"
            type="text"
            value={values.concrete_grade_label}
            onChange={(e) => updateField("concrete_grade_label", e.target.value)}
            placeholder="Label only, never defaulted"
            className={inputCls(false)}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
        <p className="text-[11px] text-slate-500">
          Units: SI metres (m). All fields marked * must be explicitly entered by the user.
        </p>
        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Hammer className="h-3.5 w-3.5" />}
          {isSubmitting ? "Generating & Verifying IFC4…" : "Generate Conceptual IFC4"}
        </button>
      </div>
    </form>
  );
}
