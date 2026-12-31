import { AlertTriangle, Check, Copy, Layers } from "lucide-react";
import { useState } from "react";
import { ValidationStatusBadge } from "../../components/ValidationStatusBadge";
import type { BimElement } from "./types";

export interface ElementDossierProps {
  element: BimElement | null;
}

function formatValue(val: unknown): string {
  if (val === null || val === undefined) return "—";
  if (typeof val === "object") return JSON.stringify(val);
  return String(val);
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard may be unavailable in non-HTTPS or headless test contexts.
    }
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      aria-label={`Copy ${label}`}
      className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-slate-200"
    >
      {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
    </button>
  );
}

function PropertyBlock({ title, data }: { title: string; data: Record<string, unknown> }) {
  const entries = Object.entries(data);
  return (
    <section className="space-y-2 border-t border-slate-800 pt-3">
      <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{title}</h4>
      {entries.length === 0 ? (
        <p className="text-xs text-slate-500">None recorded.</p>
      ) : (
        <dl className="space-y-1.5 text-xs">
          {entries.map(([key, value]) => (
            <div
              key={key}
              className="rounded-lg border border-slate-800/80 bg-slate-950/60 px-2.5 py-1.5"
            >
              <dt className="font-mono text-[10px] text-slate-400">{key}</dt>
              {value && typeof value === "object" && !Array.isArray(value) ? (
                <dd className="mt-1 space-y-1 pl-2">
                  {Object.entries(value as Record<string, unknown>).map(([subKey, subVal]) => (
                    <div key={subKey} className="flex items-start justify-between gap-2 text-[11px]">
                      <span className="text-slate-400">{subKey}</span>
                      <span className="break-all text-right font-mono text-slate-200">{formatValue(subVal)}</span>
                    </div>
                  ))}
                </dd>
              ) : (
                <dd className="mt-0.5 break-all font-mono text-[11px] text-slate-200">{formatValue(value)}</dd>
              )}
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

export function ElementDossier({ element }: ElementDossierProps) {
  if (!element) {
    return (
      <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center">
        <Layers className="h-7 w-7 text-slate-600" />
        <p className="text-sm font-medium text-slate-300">No element selected</p>
        <p className="max-w-xs text-xs text-slate-500">
          Click a member in the 3D viewer or select a row in the Elements Table to inspect its dossier.
        </p>
      </div>
    );
  }

  const isUnverified = element.data_origin === "PARAMETRIC_GENERATOR_UNVERIFIED";

  return (
    <aside
      aria-label="Element Dossier"
      className="flex h-full flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4"
    >
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="rounded bg-sky-950/70 px-2 py-0.5 font-mono text-[11px] font-medium text-sky-300">
            {element.category}
          </span>
          <ValidationStatusBadge status={element.validation_status} />
        </div>
        <h3 className="text-sm font-semibold text-slate-100">{element.name || element.ifc_class}</h3>
        <p className="font-mono text-[11px] text-slate-400">{element.ifc_class}</p>
      </div>

      {isUnverified && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-950/30 px-2.5 py-2 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span>Origin: PARAMETRIC_GENERATOR_UNVERIFIED (conceptual geometry only).</span>
        </div>
      )}

      <dl className="space-y-2 border-t border-slate-800 pt-3 text-xs">
        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Element ID</dt>
          <dd className="flex items-center gap-1 font-mono text-[11px] text-slate-200">
            <span className="max-w-[170px] truncate" title={element.element_id}>
              {element.element_id}
            </span>
            <CopyButton value={element.element_id} label="element_id" />
          </dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">IFC GlobalId</dt>
          <dd className="flex items-center gap-1 font-mono text-[11px] text-slate-200">
            <span className="max-w-[170px] truncate" title={element.ifc_global_id}>
              {element.ifc_global_id}
            </span>
            <CopyButton value={element.ifc_global_id} label="ifc_global_id" />
          </dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Category</dt>
          <dd className="text-slate-200">{element.category}</dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Storey</dt>
          <dd className="text-slate-200">{element.storey_name ?? "—"}</dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Material</dt>
          <dd className="text-slate-200">{element.material_name ?? "—"}</dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Change Type</dt>
          <dd className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-200">
            {element.change_type}
          </dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="text-slate-400">Data Origin</dt>
          <dd className="font-mono text-[11px] text-slate-200">{element.data_origin}</dd>
        </div>

        {(element.bbox_min_json || element.bbox_max_json) && (
          <div className="flex items-start justify-between gap-2">
            <dt className="text-slate-400">BBox (min / max)</dt>
            <dd className="text-right font-mono text-[10px] text-slate-300">
              <div>{element.bbox_min_json ? `[${element.bbox_min_json.map((n) => n.toFixed(2)).join(", ")}]` : "—"}</div>
              <div>{element.bbox_max_json ? `[${element.bbox_max_json.map((n) => n.toFixed(2)).join(", ")}]` : "—"}</div>
            </dd>
          </div>
        )}
      </dl>

      <div className="max-h-[360px] space-y-3 overflow-y-auto pr-1">
        <PropertyBlock title="Properties" data={element.properties_json} />
        <PropertyBlock title="Base Quantities" data={element.qto_json} />
      </div>
    </aside>
  );
}
