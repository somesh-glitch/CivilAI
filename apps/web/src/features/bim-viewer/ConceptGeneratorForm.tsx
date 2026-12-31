import { useState } from "react";
import type { FormEvent } from "react";
import { AlertTriangle, Hammer, Loader2 } from "lucide-react";
import type { ConceptBuildingInput } from "./types";

export interface ConceptGeneratorFormProps {
  onSubmit: (payload: ConceptBuildingInput) => Promise<void> | void;
  isSubmitting?: boolean;
  serverError?: string | null;
}

interface FormValues {
  name: string;
  footprint_width_m: string;
  footprint_length_m: string;
  bays_x: string;
  bays_y: string;
  storey_count: string;
  storey_height_m: string;
  column_width_m: string;
  column_depth_m: string;
  beam_width_m: string;
  beam_depth_m: string;
  slab_thickness_m: string;
  concrete_grade_label: string;
}

const INITIAL_EMPTY_VALUES: FormValues = {
  name: "",
  footprint_width_m: "",
  footprint_length_m: "",
  bays_x: "",
  bays_y: "",
  storey_count: "",
  storey_height_m: "",
  column_width_m: "",
  column_depth_m: "",
  beam_width_m: "",
  beam_depth_m: "",
  slab_thickness_m: "",
  concrete_grade_label: "",
};

const REQUIRED_POSITIVE_NUMBERS: Array<{ key: keyof FormValues; label: string; integer?: boolean }> = [
  { key: "footprint_width_m", label: "Footprint width (m)" },
  { key: "footprint_length_m", label: "Footprint length (m)" },
  { key: "bays_x", label: "Bays along X", integer: true },
  { key: "bays_y", label: "Bays along Y", integer: true },
  { key: "storey_count", label: "Storey count", integer: true },
  { key: "storey_height_m", label: "Storey height (m)" },
  { key: "column_width_m", label: "Column width (m)" },
  { key: "column_depth_m", label: "Column depth (m)" },
  { key: "beam_width_m", label: "Beam width (m)" },
  { key: "beam_depth_m", label: "Beam depth (m)" },
  { key: "slab_thickness_m", label: "Slab thickness (m)" },
];

export function ConceptGeneratorForm({
  onSubmit,
  isSubmitting = false,
  serverError = null,
}: ConceptGeneratorFormProps) {
  const [values, setValues] = useState<FormValues>(INITIAL_EMPTY_VALUES);
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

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

    if (!values.name.trim()) {
      errors.name = "Building name is required.";
    }

    const parsedNumbers: Partial<Record<keyof FormValues, number>> = {};
    for (const field of REQUIRED_POSITIVE_NUMBERS) {
      const raw = values[field.key].trim();
      if (!raw) {
        errors[field.key] = `${field.label} is required.`;
        continue;
      }
      const num = Number(raw);
      if (!Number.isFinite(num) || num <= 0) {
        errors[field.key] = `${field.label} must be greater than 0.`;
        continue;
      }
      if (field.integer && !Number.isInteger(num)) {
        errors[field.key] = `${field.label} must be a whole integer.`;
        continue;
      }
      parsedNumbers[field.key] = num;
    }

    if (Object.keys(errors).length > 0) {
      setValidationErrors(errors);
      return;
    }

    setValidationErrors({});
    const payload: ConceptBuildingInput = {
      name: values.name.trim(),
      footprint_width_m: parsedNumbers.footprint_width_m!,
      footprint_length_m: parsedNumbers.footprint_length_m!,
      bays_x: parsedNumbers.bays_x!,
      bays_y: parsedNumbers.bays_y!,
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
            Generates conceptual RC commercial building geometry in IFC4 strictly from your explicit inputs below. No
            hidden structural defaults, member sizing, or code design checks are applied.
          </p>
        </div>
      </div>

      {Object.keys(validationErrors).length > 0 && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200"
        >
          Please supply all required explicit dimensions before generating the IFC4 model.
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
            Footprint Width X (m) *
          </label>
          <input
            id="concept-width"
            type="number"
            step="any"
            min="0"
            value={values.footprint_width_m}
            onChange={(e) => updateField("footprint_width_m", e.target.value)}
            placeholder="Enter meters"
            className={inputCls(Boolean(validationErrors.footprint_width_m))}
          />
          {validationErrors.footprint_width_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.footprint_width_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-length" className="mb-1 block text-xs font-medium text-slate-300">
            Footprint Length Y (m) *
          </label>
          <input
            id="concept-length"
            type="number"
            step="any"
            min="0"
            value={values.footprint_length_m}
            onChange={(e) => updateField("footprint_length_m", e.target.value)}
            placeholder="Enter meters"
            className={inputCls(Boolean(validationErrors.footprint_length_m))}
          />
          {validationErrors.footprint_length_m && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.footprint_length_m}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-bays-x" className="mb-1 block text-xs font-medium text-slate-300">
            Bays along X *
          </label>
          <input
            id="concept-bays-x"
            type="number"
            step="1"
            min="1"
            value={values.bays_x}
            onChange={(e) => updateField("bays_x", e.target.value)}
            placeholder="Whole number"
            className={inputCls(Boolean(validationErrors.bays_x))}
          />
          {validationErrors.bays_x && <p className="mt-1 text-[11px] text-rose-300">{validationErrors.bays_x}</p>}
        </div>

        <div>
          <label htmlFor="concept-bays-y" className="mb-1 block text-xs font-medium text-slate-300">
            Bays along Y *
          </label>
          <input
            id="concept-bays-y"
            type="number"
            step="1"
            min="1"
            value={values.bays_y}
            onChange={(e) => updateField("bays_y", e.target.value)}
            placeholder="Whole number"
            className={inputCls(Boolean(validationErrors.bays_y))}
          />
          {validationErrors.bays_y && <p className="mt-1 text-[11px] text-rose-300">{validationErrors.bays_y}</p>}
        </div>

        <div>
          <label htmlFor="concept-storeys" className="mb-1 block text-xs font-medium text-slate-300">
            Storey Count *
          </label>
          <input
            id="concept-storeys"
            type="number"
            step="1"
            min="1"
            value={values.storey_count}
            onChange={(e) => updateField("storey_count", e.target.value)}
            placeholder="Whole number"
            className={inputCls(Boolean(validationErrors.storey_count))}
          />
          {validationErrors.storey_count && (
            <p className="mt-1 text-[11px] text-rose-300">{validationErrors.storey_count}</p>
          )}
        </div>

        <div>
          <label htmlFor="concept-storey-height" className="mb-1 block text-xs font-medium text-slate-300">
            Storey Height (m) *
          </label>
          <input
            id="concept-storey-height"
            type="number"
            step="any"
            min="0"
            value={values.storey_height_m}
            onChange={(e) => updateField("storey_height_m", e.target.value)}
            placeholder="Enter meters"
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
            placeholder="Enter meters"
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
            placeholder="Enter meters"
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
            placeholder="Enter meters"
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
            placeholder="Enter meters"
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
            placeholder="Enter meters"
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
            placeholder="Label only (optional)"
            className={inputCls(false)}
          />
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 border-t border-slate-800 pt-4">
        <p className="text-[11px] text-slate-500">All fields marked * must be explicitly entered by the user.</p>
        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Hammer className="h-3.5 w-3.5" />}
          {isSubmitting ? "Generating IFC4…" : "Generate Conceptual IFC4"}
        </button>
      </div>
    </form>
  );
}
