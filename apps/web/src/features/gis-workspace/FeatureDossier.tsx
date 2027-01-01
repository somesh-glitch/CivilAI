import { AlertTriangle, CheckCircle2, Layers, MapPin, XCircle } from "lucide-react";
import type { GisFeature } from "./types";

interface FeatureDossierProps {
  feature: GisFeature | null;
}

export function FeatureDossier({ feature }: FeatureDossierProps) {
  if (!feature) {
    return (
      <aside className="flex h-full min-h-[260px] flex-col items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center">
        <MapPin className="h-8 w-8 text-slate-600" />
        <h3 className="text-sm font-semibold text-slate-200">No Site Feature Selected</h3>
        <p className="max-w-xs text-xs text-slate-400">
          Click a parcel boundary or building footprint on the map (or in the feature list) to inspect its CRS,
          metric properties, data origin, and validation metadata.
        </p>
      </aside>
    );
  }

  const p = feature.properties;
  const isParcel = p.feature_type === "parcel";
  const isDemo = Boolean(p.is_synthetic_demo) || p.data_origin === "SYNTHETIC_DEMO";
  const rules = (p.setback_rules ?? null) as Record<string, unknown> | null;
  const origProps =
    rules?.original_properties && typeof rules.original_properties === "object"
      ? (rules.original_properties as Record<string, unknown>)
      : null;

  return (
    <aside className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
      <div className="space-y-2 border-b border-slate-800 pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-200">
            <Layers className="h-3 w-3 text-sky-400" />
            {isParcel ? "Site Parcel" : "Building Footprint"}
          </span>
          {isDemo ? (
            <span className="inline-flex items-center gap-1 rounded border border-amber-500/50 bg-amber-950/60 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-200">
              <AlertTriangle className="h-3 w-3 text-amber-400" />
              SYNTHETIC DEMO
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-950/50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-200">
              <CheckCircle2 className="h-3 w-3 text-emerald-400" />
              ACTUAL IMPORTED DATA
            </span>
          )}
        </div>
        <h3 className="text-sm font-semibold text-slate-100">{p.name}</h3>
        <p className="font-mono text-[10px] text-slate-500 break-all">ID: {feature.id ?? "—"}</p>
      </div>

      <dl className="grid grid-cols-2 gap-x-3 gap-y-2.5">
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500">Data Origin</dt>
          <dd className="font-mono text-[11px] text-slate-200">{p.data_origin}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500">Geometry Type</dt>
          <dd className="font-mono text-[11px] text-slate-200">{feature.geometry.type}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500">Source EPSG</dt>
          <dd className="font-mono text-[11px] text-sky-300">EPSG:{p.source_epsg}</dd>
        </div>
        {isParcel && (
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500">Projected Metric EPSG</dt>
            <dd className="font-mono text-[11px] text-emerald-300">
              {p.projected_epsg ? `EPSG:${p.projected_epsg}` : "—"}
            </dd>
          </div>
        )}
      </dl>

      {isParcel && (
        <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
          <div>
            <div className="text-[10px] uppercase tracking-wider text-slate-500">Area</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
              {p.area_m2 != null ? `${p.area_m2.toLocaleString(undefined, { maximumFractionDigits: 2 })} m²` : "—"}
            </div>
            {p.area_m2 != null && (
              <div className="text-[10px] text-slate-400">
                {(p.area_m2 / 10000).toFixed(4)} ha
              </div>
            )}
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-wider text-slate-500">Perimeter</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
              {p.perimeter_m != null
                ? `${p.perimeter_m.toLocaleString(undefined, { maximumFractionDigits: 2 })} m`
                : "—"}
            </div>
          </div>
        </div>
      )}

      {!isParcel && (
        <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Within Parcel</span>
            {p.is_within_parcel ? (
              <span className="inline-flex items-center gap-1 font-medium text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" /> YES
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 font-medium text-rose-300">
                <XCircle className="h-3.5 w-3.5" /> NO
              </span>
            )}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Meets Uniform Setback</span>
            {p.is_within_setbacks ? (
              <span className="inline-flex items-center gap-1 font-medium text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" /> YES
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 font-medium text-amber-300">
                <AlertTriangle className="h-3.5 w-3.5" /> NO
              </span>
            )}
          </div>
          <div className="flex items-center justify-between border-t border-slate-800 pt-2">
            <span className="text-slate-400">Min Clearance</span>
            <span className="font-mono font-semibold text-slate-100">
              {p.min_clearance_m != null ? `${p.min_clearance_m.toFixed(3)} m` : "—"}
            </span>
          </div>
        </div>
      )}

      {rules && (
        <div className="space-y-1.5 border-t border-slate-800 pt-3">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Provenance & CRS</h4>
          <p className="text-[11px] text-slate-300">
            Driver: <span className="font-mono">{String(rules.driver ?? "—")}</span>
          </p>
          {Boolean(rules.crs_detection_note) && (
            <p className="text-[11px] text-slate-300">{String(rules.crs_detection_note)}</p>
          )}
          {Boolean(rules.projected_crs_name) && (
            <p className="text-[11px] text-slate-400">
              Projected: <span className="text-slate-300">{String(rules.projected_crs_name)}</span>
            </p>
          )}
          {Boolean(rules.artifact_sha256) && (
            <p className="font-mono text-[10px] text-slate-500 break-all">
              SHA-256: {String(rules.artifact_sha256)}
            </p>
          )}
        </div>
      )}

      {origProps && Object.keys(origProps).length > 0 && (
        <div className="space-y-1.5 border-t border-slate-800 pt-3">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Imported Attributes</h4>
          <div className="max-h-36 overflow-auto rounded border border-slate-800 bg-slate-950/60 p-2 font-mono text-[10px] text-slate-300">
            {Object.entries(origProps).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-2 border-b border-slate-900 py-0.5 last:border-b-0">
                <span className="text-slate-500">{k}</span>
                <span className="truncate text-slate-200">{String(v)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-2.5 text-[10px] text-slate-400">
        Terrain, flood, and geotechnical suitability analyses are{" "}
        <strong className="text-slate-300">NOT performed</strong> for this feature.
      </div>
    </aside>
  );
}
