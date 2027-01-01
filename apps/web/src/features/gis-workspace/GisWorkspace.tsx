import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Database,
  FileUp,
  Info,
  Loader2,
  Map as MapIcon,
  RefreshCw,
  Ruler,
  ShieldAlert,
  Upload,
  XCircle,
} from "lucide-react";
import { ValidationStatusBadge } from "../../components/ValidationStatusBadge";
import { gisApi, GisApiError } from "./api";
import { FeatureDossier } from "./FeatureDossier";
import { SiteMapCanvas } from "./SiteMapCanvas";
import type {
  CoordinateTransformResponse,
  CrsInspectResponse,
  GisCalculationEnvelope,
  GisCapabilitiesResponse,
  GisFeature,
  GisFeatureCollectionResponse,
  GisWorkspaceProps,
  ParcelImportResponse,
} from "./types";

type ActiveTab = "map" | "import" | "setback" | "transform" | "capabilities";

const DEMO_SAMPLE_PARCEL_UTM43N = {
  type: "Polygon",
  coordinates: [
    [
      [500000.0, 1400000.0],
      [500100.0, 1400000.0],
      [500100.0, 1400050.0],
      [500000.0, 1400050.0],
      [500000.0, 1400000.0],
    ],
  ],
};

const DEMO_SAMPLE_FOOTPRINT_UTM43N = {
  type: "Polygon",
  coordinates: [
    [
      [500010.0, 1400010.0],
      [500090.0, 1400010.0],
      [500090.0, 1400040.0],
      [500010.0, 1400040.0],
      [500010.0, 1400010.0],
    ],
  ],
};

function parseEpsgField(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  if (!Number.isInteger(n) || n <= 0) return Number.NaN;
  return n;
}

export function GisWorkspace({
  projectId,
  revisionId,
  token,
  onDataUpdated,
}: GisWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<ActiveTab>("map");
  const [fc, setFc] = useState<GisFeatureCollectionResponse | null>(null);
  const [capabilities, setCapabilities] = useState<GisCapabilitiesResponse | null>(null);
  const [selectedFeatureId, setSelectedFeatureId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Import state (file upload + GeoJSON paste)
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [importMode, setImportMode] = useState<"file" | "geojson">("file");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [inspectResult, setInspectResult] = useState<CrsInspectResponse | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [parcelName, setParcelName] = useState("");
  const [importSourceEpsg, setImportSourceEpsg] = useState("");
  const [importProjectedEpsg, setImportProjectedEpsg] = useState("");
  const [importMinSetback, setImportMinSetback] = useState("");
  const [allowCrsOverride, setAllowCrsOverride] = useState(false);
  const [importIsDemo, setImportIsDemo] = useState(false);
  const [geoJsonText, setGeoJsonText] = useState("");
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [importSuccess, setImportSuccess] = useState<ParcelImportResponse | null>(null);

  // Setback check state
  const [checkParcelId, setCheckParcelId] = useState("");
  const [checkFootprintText, setCheckFootprintText] = useState("");
  const [checkFootprintName, setCheckFootprintName] = useState("Proposed Building Footprint");
  const [checkSourceEpsg, setCheckSourceEpsg] = useState("");
  const [checkProjectedEpsg, setCheckProjectedEpsg] = useState("");
  const [checkMinSetback, setCheckMinSetback] = useState("");
  const [checkPersist, setCheckPersist] = useState(true);
  const [checkSubmitting, setCheckSubmitting] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [checkResult, setCheckResult] = useState<GisCalculationEnvelope | null>(null);

  // CRS Transform state
  const [txSourceEpsg, setTxSourceEpsg] = useState("");
  const [txTargetEpsg, setTxTargetEpsg] = useState("");
  const [txInputText, setTxInputText] = useState("");
  const [txSubmitting, setTxSubmitting] = useState(false);
  const [txError, setTxError] = useState<string | null>(null);
  const [txResult, setTxResult] = useState<CoordinateTransformResponse | null>(null);

  // Honest 501 probe state
  const [hazardProbeMsg, setHazardProbeMsg] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    if (!projectId || !revisionId || !token) {
      setFc(null);
      setCapabilities(null);
      setSelectedFeatureId(null);
      return;
    }
    setLoading(true);
    setLoadError(null);
    try {
      const [featuresRes, capsRes] = await Promise.all([
        gisApi.getFeatures(projectId, revisionId, token),
        gisApi.getCapabilities(projectId, revisionId, token),
      ]);
      setFc(featuresRes);
      setCapabilities(capsRes);
      setSelectedFeatureId((prev) =>
        prev && featuresRes.features.some((f) => f.id === prev) ? prev : null,
      );
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Failed to load GIS workspace.");
    } finally {
      setLoading(false);
    }
  }, [projectId, revisionId, token]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const features = useMemo<GisFeature[]>(() => fc?.features ?? [], [fc]);
  const parcels = useMemo(
    () => features.filter((f) => f.properties.feature_type === "parcel"),
    [features],
  );
  const footprints = useMemo(
    () => features.filter((f) => f.properties.feature_type === "footprint"),
    [features],
  );
  const selectedFeature = useMemo(
    () => features.find((f) => f.id === selectedFeatureId) ?? null,
    [features, selectedFeatureId],
  );
  const hasDemoData = Boolean(fc?.metadata?.has_synthetic_demo_data);
  const actualParcelCount = Number(fc?.metadata?.actual_parcel_count ?? 0);
  const demoParcelCount = Number(fc?.metadata?.demo_parcel_count ?? 0);

  async function handleFileSelected(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] ?? null;
    setSelectedFile(file);
    setInspectResult(null);
    setImportError(null);
    setImportSuccess(null);
    if (!file || !revisionId) return;

    setInspecting(true);
    try {
      const inspected = await gisApi.inspectFileCrs(projectId, revisionId, file, token);
      setInspectResult(inspected);
      // Do NOT silently overwrite user CRS; only clear override checkbox on new file.
      setAllowCrsOverride(false);
    } catch (err) {
      setImportError(
        err instanceof GisApiError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : "Failed to inspect file CRS.",
      );
    } finally {
      setInspecting(false);
    }
  }

  async function handleImportSubmit(e: FormEvent) {
    e.preventDefault();
    if (!revisionId) return;
    setImportError(null);
    setImportSuccess(null);

    const projEpsg = parseEpsgField(importProjectedEpsg);
    if (projEpsg === null || Number.isNaN(projEpsg)) {
      setImportError(
        "PROJECTED_CRS_REQUIRED: Enter an explicit projected metric EPSG code (e.g., 32643 for UTM Zone 43N). CivilAI never assumes a CRS.",
      );
      return;
    }

    const srcEpsg = parseEpsgField(importSourceEpsg);
    if (Number.isNaN(srcEpsg)) {
      setImportError("INVALID_CRS: source_epsg must be a positive integer EPSG code.");
      return;
    }

    const setbackNum = importMinSetback.trim() ? Number(importMinSetback) : null;
    if (setbackNum !== null && (Number.isNaN(setbackNum) || setbackNum < 0)) {
      setImportError("INVALID_SETBACK: Minimum setback must be a non-negative number in metres.");
      return;
    }

    setImporting(true);
    try {
      let res: ParcelImportResponse;
      if (importMode === "file") {
        if (!selectedFile) {
          setImportError("Select a spatial file (.geojson, .json, .gpkg, .zip, .kml, or .fgb) first.");
          return;
        }
        res = await gisApi.uploadParcelFile(
          projectId,
          revisionId,
          {
            file: selectedFile,
            projectedEpsg: projEpsg,
            sourceEpsg: srcEpsg,
            parcelName,
            minSetbackM: setbackNum,
            allowCrsOverride,
            isSyntheticDemo: importIsDemo,
          },
          token,
        );
      } else {
        if (!parcelName.trim()) {
          setImportError("Enter a parcel name for the GeoJSON import.");
          return;
        }
        let parsed: Record<string, unknown>;
        try {
          parsed = JSON.parse(geoJsonText) as Record<string, unknown>;
        } catch {
          setImportError("INVALID_GEOJSON: Pasted text is not valid JSON.");
          return;
        }
        res = await gisApi.importParcelGeoJson(
          projectId,
          revisionId,
          {
            name: parcelName.trim(),
            geojson: parsed,
            source_epsg: srcEpsg,
            projected_epsg: projEpsg,
            min_setback_m: setbackNum,
            allow_crs_override: allowCrsOverride,
            is_synthetic_demo: importIsDemo,
            verified_by_user: !importIsDemo,
          },
          token,
        );
      }
      setImportSuccess(res);
      if (res.parcels[0]) {
        setSelectedFeatureId(res.parcels[0].parcel_id);
        setCheckParcelId(res.parcels[0].parcel_id);
      }
      await loadWorkspace();
      onDataUpdated?.();
      setActiveTab("map");
    } catch (err) {
      setImportError(
        err instanceof GisApiError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : "Failed to import site boundary.",
      );
    } finally {
      setImporting(false);
    }
  }

  async function handleLoadDemoSample() {
    if (!revisionId) return;
    setImportError(null);
    setImportSuccess(null);
    setImporting(true);
    try {
      const res = await gisApi.importParcelGeoJson(
        projectId,
        revisionId,
        {
          name: "Demo Parcel (100 m × 50 m)",
          geojson: DEMO_SAMPLE_PARCEL_UTM43N,
          source_epsg: 32643,
          projected_epsg: 32643,
          min_setback_m: 6.0,
          is_synthetic_demo: true,
          verified_by_user: false,
        },
        token,
      );
      setImportSuccess(res);
      if (res.parcels[0]) {
        setSelectedFeatureId(res.parcels[0].parcel_id);
        setCheckParcelId(res.parcels[0].parcel_id);
        setCheckFootprintText(JSON.stringify(DEMO_SAMPLE_FOOTPRINT_UTM43N, null, 2));
        setCheckSourceEpsg("32643");
        setCheckProjectedEpsg("32643");
        setCheckMinSetback("6");
      }
      await loadWorkspace();
      onDataUpdated?.();
      setActiveTab("map");
    } catch (err) {
      setImportError(
        err instanceof GisApiError ? `${err.code}: ${err.message}` : "Failed to load demonstration sample.",
      );
    } finally {
      setImporting(false);
    }
  }

  async function handleSetbackCheckSubmit(e: FormEvent) {
    e.preventDefault();
    if (!revisionId) return;
    setCheckError(null);
    setCheckResult(null);

    if (!checkParcelId) {
      setCheckError("Import and select a site parcel before running a setback check.");
      return;
    }
    const srcEpsg = parseEpsgField(checkSourceEpsg);
    const projEpsg = parseEpsgField(checkProjectedEpsg);
    if (srcEpsg === null || Number.isNaN(srcEpsg) || projEpsg === null || Number.isNaN(projEpsg)) {
      setCheckError("Both source_epsg and projected_epsg must be explicit positive EPSG integers.");
      return;
    }
    const minSetback = checkMinSetback.trim() ? Number(checkMinSetback) : Number.NaN;
    if (Number.isNaN(minSetback) || minSetback < 0) {
      setCheckError("Enter an explicit non-negative minimum setback distance in metres.");
      return;
    }
    let fpJson: Record<string, unknown>;
    try {
      fpJson = JSON.parse(checkFootprintText) as Record<string, unknown>;
    } catch {
      setCheckError("Footprint GeoJSON is not valid JSON.");
      return;
    }

    const chosenParcel = parcels.find((p) => p.id === checkParcelId);
    setCheckSubmitting(true);
    try {
      const env = await gisApi.checkFootprintSetbacks(
        projectId,
        revisionId,
        {
          parcel_id: checkParcelId,
          footprint_geojson: fpJson,
          source_epsg: srcEpsg,
          projected_epsg: projEpsg,
          min_setback_m: minSetback,
          footprint_name: checkFootprintName.trim() || "Checked Footprint",
          persist_footprint: checkPersist,
          verified_by_user: false,
          is_synthetic_demo: Boolean(chosenParcel?.properties.is_synthetic_demo),
        },
        token,
      );
      setCheckResult(env);
      await loadWorkspace();
      onDataUpdated?.();
    } catch (err) {
      setCheckError(
        err instanceof GisApiError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : "Setback check failed.",
      );
    } finally {
      setCheckSubmitting(false);
    }
  }

  async function handleTransformSubmit(e: FormEvent) {
    e.preventDefault();
    if (!revisionId) return;
    setTxError(null);
    setTxResult(null);

    const srcEpsg = parseEpsgField(txSourceEpsg);
    const dstEpsg = parseEpsgField(txTargetEpsg);
    if (srcEpsg === null || Number.isNaN(srcEpsg) || dstEpsg === null || Number.isNaN(dstEpsg)) {
      setTxError("Enter explicit positive integer EPSG codes for both source and target CRS.");
      return;
    }
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(txInputText) as Record<string, unknown>;
    } catch {
      setTxError("Input GeoJSON is not valid JSON.");
      return;
    }

    setTxSubmitting(true);
    try {
      const res = await gisApi.transformCoordinates(
        projectId,
        revisionId,
        { geojson: parsed, source_epsg: srcEpsg, target_epsg: dstEpsg },
        token,
      );
      setTxResult(res);
    } catch (err) {
      setTxError(
        err instanceof GisApiError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : "Coordinate transformation failed.",
      );
    } finally {
      setTxSubmitting(false);
    }
  }

  async function handleProbeHazards() {
    if (!revisionId) return;
    try {
      await gisApi.probeExternalHazards(projectId, revisionId, token);
    } catch (err) {
      if (err instanceof GisApiError) {
        setHazardProbeMsg(`HTTP ${err.status} (${err.code}): ${err.message}`);
      } else {
        setHazardProbeMsg(err instanceof Error ? err.message : "Probe failed.");
      }
    }
  }

  if (!revisionId) {
    return (
      <div className="flex min-h-[280px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center">
        <MapIcon className="h-9 w-9 text-slate-600" />
        <h2 className="text-sm font-semibold text-slate-200">No Revision Selected</h2>
        <p className="max-w-sm text-xs text-slate-400">
          Select a project revision to import site boundaries, inspect coordinate reference systems, validate polygons,
          and view spatial data on the map.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Persistent Honest Analysis Boundary Notice */}
      <div
        role="note"
        className="flex items-start gap-2.5 rounded-xl border border-sky-500/30 bg-sky-950/30 p-3 text-xs text-sky-100"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />
        <span>
          <strong>Scope & Honest Limitations:</strong> Real vector import (GeoJSON, GPKG, zipped Shapefile, KML, FGB),
          PyProj CRS identification/transformation, Shapely geometry validation, PostGIS storage, and uniform 2D
          setback checks are active. <strong>Terrain analysis, flood analysis, and geotechnical suitability have NOT been performed</strong>{" "}
          (required DEM, flood/hydrology, and borehole/soil datasets are unavailable).
        </span>
      </div>

      {/* Prominent Synthetic Demo Banner whenever demonstration features exist */}
      {hasDemoData && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-amber-500/50 bg-amber-950/40 p-3.5 text-xs text-amber-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <span>
            <strong>DEMONSTRATION DATA PRESENT ({demoParcelCount} demo parcel{demoParcelCount === 1 ? "" : "s"}):</strong>{" "}
            Amber dashed polygons are <code>SYNTHETIC_DEMO</code> sample geometry — NOT an actual surveyed site boundary.
            Actual imported parcels are shown in solid emerald ({actualParcelCount}).
          </span>
        </div>
      )}

      {loadError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200"
        >
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => void loadWorkspace()}
            className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2.5 py-1 hover:bg-rose-900/60"
          >
            <RefreshCw className="h-3 w-3" /> Retry
          </button>
        </div>
      )}

      {/* Navigation Bar & KPI Summary */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          {(
            [
              { id: "map", label: `Site Map (${features.length})`, icon: MapIcon },
              { id: "import", label: "Import Boundary", icon: FileUp },
              { id: "setback", label: "Setback Check", icon: Ruler },
              { id: "transform", label: "CRS Transform", icon: ArrowRightLeft },
              { id: "capabilities", label: "Capabilities & Limits", icon: Database },
            ] as const
          ).map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                activeTab === id
                  ? "border-emerald-500/60 bg-emerald-950/60 text-emerald-200"
                  : "border-slate-700/80 bg-slate-800/50 text-slate-300 hover:bg-slate-800"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
          <span>
            Actual: <strong className="font-mono text-emerald-300">{actualParcelCount}</strong>
          </span>
          <span>
            Demo: <strong className="font-mono text-amber-300">{demoParcelCount}</strong>
          </span>
          <span>
            Footprints: <strong className="font-mono text-sky-300">{footprints.length}</strong>
          </span>
          <button
            type="button"
            onClick={() => void loadWorkspace()}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-60"
          >
            {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
            Refresh
          </button>
        </div>
      </div>

      {/* TAB 1: Interactive Map View */}
      {activeTab === "map" && (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="min-w-0 lg:col-span-2">
              <SiteMapCanvas
                features={features}
                selectedFeatureId={selectedFeatureId}
                onSelectFeature={setSelectedFeatureId}
              />
            </div>
            <div className="min-w-0">
              <FeatureDossier feature={selectedFeature} />
            </div>
          </div>

          {/* Spatial Feature Table */}
          <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Stored PostGIS Features ({features.length})
              </h3>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab("import")}
                  className="rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-2.5 py-1 text-xs text-emerald-200 hover:bg-emerald-900/60"
                >
                  + Import Site Boundary
                </button>
                <button
                  type="button"
                  onClick={() => void handleLoadDemoSample()}
                  disabled={importing}
                  className="rounded-lg border border-amber-500/40 bg-amber-950/40 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-900/50 disabled:opacity-60"
                >
                  Load Demo Sample (SYNTHETIC_DEMO)
                </button>
              </div>
            </div>
            <div className="max-h-56 overflow-auto rounded-lg border border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-950 text-[10px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-3 py-2">Name</th>
                    <th className="px-3 py-2">Type</th>
                    <th className="px-3 py-2">Origin</th>
                    <th className="px-3 py-2">Source CRS</th>
                    <th className="px-3 py-2">Metric CRS</th>
                    <th className="px-3 py-2">Metric Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {features.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                        No spatial features persisted in PostGIS for this revision yet.
                      </td>
                    </tr>
                  ) : (
                    features.map((f) => {
                      const p = f.properties;
                      const isDemo = Boolean(p.is_synthetic_demo) || p.data_origin === "SYNTHETIC_DEMO";
                      const selected = f.id === selectedFeatureId;
                      return (
                        <tr
                          key={f.id ?? p.name}
                          onClick={() => setSelectedFeatureId(f.id)}
                          className={`cursor-pointer transition ${
                            selected ? "bg-emerald-950/40" : "hover:bg-slate-800/60"
                          }`}
                        >
                          <td className="px-3 py-2 font-medium text-slate-200">{p.name}</td>
                          <td className="px-3 py-2 font-mono text-[11px] uppercase text-slate-300">
                            {p.feature_type}
                          </td>
                          <td className="px-3 py-2">
                            {isDemo ? (
                              <span className="rounded border border-amber-500/50 bg-amber-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                                SYNTHETIC_DEMO
                              </span>
                            ) : (
                              <span className="rounded border border-emerald-500/40 bg-emerald-950/50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-200">
                                {p.data_origin}
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono text-[11px] text-sky-300">EPSG:{p.source_epsg}</td>
                          <td className="px-3 py-2 font-mono text-[11px] text-emerald-300">
                            {p.projected_epsg ? `EPSG:${p.projected_epsg}` : "—"}
                          </td>
                          <td className="px-3 py-2 font-mono text-[11px] text-slate-300">
                            {p.feature_type === "parcel" && p.area_m2 != null
                              ? `${p.area_m2.toLocaleString(undefined, { maximumFractionDigits: 2 })} m²`
                              : p.min_clearance_m != null
                                ? `Clearance: ${p.min_clearance_m.toFixed(2)} m`
                                : "—"}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {/* TAB 2: Site Boundary & GeoJSON Import */}
      {activeTab === "import" && (
        <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">Import Site Boundary</h2>
              <p className="mt-1 text-xs text-slate-400">
                Upload GeoJSON (<code>.geojson/.json</code>), GeoPackage (<code>.gpkg</code>), zipped Shapefile (
                <code>.zip</code>), KML (<code>.kml</code>), or FlatGeobuf (<code>.fgb</code>) — or paste GeoJSON
                directly. <strong>CivilAI never silently assumes a CRS.</strong>
              </p>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setImportMode("file")}
                className={`rounded-lg border px-3 py-1.5 text-xs ${
                  importMode === "file"
                    ? "border-emerald-500/60 bg-emerald-950/60 text-emerald-200"
                    : "border-slate-700 bg-slate-800 text-slate-300"
                }`}
              >
                Upload File
              </button>
              <button
                type="button"
                onClick={() => setImportMode("geojson")}
                className={`rounded-lg border px-3 py-1.5 text-xs ${
                  importMode === "geojson"
                    ? "border-emerald-500/60 bg-emerald-950/60 text-emerald-200"
                    : "border-slate-700 bg-slate-800 text-slate-300"
                }`}
              >
                Paste GeoJSON
              </button>
            </div>
          </div>

          <form onSubmit={(e) => void handleImportSubmit(e)} className="space-y-4">
            {importMode === "file" ? (
              <div className="space-y-3">
                <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 bg-slate-950/60 p-6 text-center transition hover:border-emerald-500/60">
                  {inspecting ? (
                    <Loader2 className="h-7 w-7 animate-spin text-emerald-400" />
                  ) : (
                    <Upload className="h-7 w-7 text-slate-400" />
                  )}
                  <span className="text-xs font-medium text-slate-200">
                    {selectedFile ? selectedFile.name : "Select spatial file (.geojson, .json, .gpkg, .zip, .kml, .fgb)"}
                  </span>
                  <span className="text-[11px] text-slate-500">
                    Automatically inspects embedded CRS, bounds & geometry validity before import.
                  </span>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".geojson,.json,.gpkg,.zip,.kml,.fgb"
                    onChange={(e) => void handleFileSelected(e)}
                    className="hidden"
                  />
                </label>

                {inspectResult && (
                  <div className="space-y-2 rounded-xl border border-slate-700 bg-slate-950/80 p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-200">
                        CRS & Geometry Inspection — {inspectResult.detected_driver}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          inspectResult.crs_source === "EMBEDDED"
                            ? "border border-emerald-500/40 bg-emerald-950/50 text-emerald-200"
                            : "border border-amber-500/50 bg-amber-950/60 text-amber-200"
                        }`}
                      >
                        CRS: {inspectResult.crs_source}
                      </span>
                    </div>
                    <div className="grid gap-2 text-[11px] text-slate-300 md:grid-cols-3">
                      <div>
                        Features: <strong className="font-mono">{inspectResult.feature_count}</strong> (
                        {inspectResult.validation.valid_count} valid, {inspectResult.validation.invalid_count} invalid)
                      </div>
                      <div>Types: {inspectResult.geometry_types.join(", ") || "—"}</div>
                      <div>
                        Embedded CRS:{" "}
                        {inspectResult.detected_crs ? (
                          <button
                            type="button"
                            onClick={() => {
                              if (inspectResult.detected_crs?.epsg) {
                                setImportSourceEpsg(String(inspectResult.detected_crs.epsg));
                              }
                            }}
                            className="font-mono text-sky-300 underline hover:text-sky-200"
                          >
                            {inspectResult.detected_crs.epsg
                              ? `EPSG:${inspectResult.detected_crs.epsg}`
                              : inspectResult.detected_crs.name}
                          </button>
                        ) : (
                          <span className="text-amber-300">Missing (must enter explicitly)</span>
                        )}
                      </div>
                    </div>
                    {inspectResult.bbox && (
                      <p className="font-mono text-[10px] text-slate-400">
                        BBox: [{inspectResult.bbox.map((v) => v.toFixed(4)).join(", ")}]
                      </p>
                    )}
                    {inspectResult.utm_suggestion && (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-500/30 bg-sky-950/30 px-3 py-2 text-[11px] text-sky-200">
                        <span>
                          Suggested metric CRS (advisory only):{" "}
                          <strong>
                            EPSG:{inspectResult.utm_suggestion.suggested_epsg} ({inspectResult.utm_suggestion.zone_name})
                          </strong>
                        </span>
                        <button
                          type="button"
                          onClick={() => setImportProjectedEpsg(String(inspectResult.utm_suggestion!.suggested_epsg))}
                          className="rounded border border-sky-400/50 bg-sky-900/50 px-2 py-0.5 text-[10px] font-medium hover:bg-sky-800/60"
                        >
                          Confirm EPSG:{inspectResult.utm_suggestion.suggested_epsg}
                        </button>
                      </div>
                    )}
                    {inspectResult.validation.issues.length > 0 && (
                      <ul className="space-y-1 rounded-lg border border-rose-500/40 bg-rose-950/40 p-2.5 text-[11px] text-rose-200">
                        {inspectResult.validation.issues.map((issue) => (
                          <li key={issue}>• {issue}</li>
                        ))}
                      </ul>
                    )}
                    {inspectResult.warnings.map((w) => (
                      <p key={w} className="text-[11px] text-amber-200">
                        ⚠ {w}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-1">
                <label className="block text-xs font-medium text-slate-300">
                  GeoJSON Geometry / Feature / FeatureCollection
                </label>
                <textarea
                  rows={8}
                  value={geoJsonText}
                  onChange={(e) => setGeoJsonText(e.target.value)}
                  placeholder='{"type":"Polygon","coordinates":[[[77.594,12.971],[77.595,12.971],[77.595,12.972],[77.594,12.972],[77.594,12.971]]]}'
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-400 focus:outline-none"
                />
              </div>
            )}

            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
              <div>
                <label className="mb-1 block text-xs text-slate-300">Parcel Name</label>
                <input
                  type="text"
                  value={parcelName}
                  onChange={(e) => setParcelName(e.target.value)}
                  placeholder="e.g. Plot 14 North Block"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">
                  Source EPSG <span className="text-amber-300">(explicit)</span>
                </label>
                <input
                  type="number"
                  value={importSourceEpsg}
                  onChange={(e) => setImportSourceEpsg(e.target.value)}
                  placeholder="e.g. 4326 or 32643"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">
                  Projected Metric EPSG <span className="text-rose-300">*</span>
                </label>
                <input
                  type="number"
                  required
                  value={importProjectedEpsg}
                  onChange={(e) => setImportProjectedEpsg(e.target.value)}
                  placeholder="e.g. 32643"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">Ref. Setback (m, optional)</label>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={importMinSetback}
                  onChange={(e) => setImportMinSetback(e.target.value)}
                  placeholder="User-supplied only"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-6 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2.5 text-xs">
              <label className="flex items-center gap-2 text-slate-200">
                <input
                  type="checkbox"
                  checked={importIsDemo}
                  onChange={(e) => setImportIsDemo(e.target.checked)}
                />
                <span>
                  Mark as <strong>SYNTHETIC_DEMO</strong> (demonstration data — NOT an actual site survey)
                </span>
              </label>
              <label className="flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={allowCrsOverride}
                  onChange={(e) => setAllowCrsOverride(e.target.checked)}
                />
                <span>Allow Source EPSG to override embedded CRS</span>
              </label>
            </div>

            {importError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200"
              >
                <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{importError}</span>
              </div>
            )}

            {importSuccess && (
              <div className="flex items-start gap-2 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3.5 py-2.5 text-xs text-emerald-200">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  Imported {importSuccess.parcels.length} parcel(s) via {importSuccess.driver} as{" "}
                  <strong>{importSuccess.data_origin}</strong>.
                </span>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={importing}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-60"
              >
                {importing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileUp className="h-3.5 w-3.5" />}
                Validate & Import to PostGIS
              </button>
              <button
                type="button"
                onClick={() => void handleLoadDemoSample()}
                disabled={importing}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-950/40 px-3 py-2 text-xs text-amber-200 hover:bg-amber-900/50 disabled:opacity-60"
              >
                Load Known Demo Site (100 m × 50 m, SYNTHETIC_DEMO)
              </button>
            </div>
          </form>
        </section>
      )}

      {/* TAB 3: Footprint Containment & Setback Check */}
      {activeTab === "setback" && (
        <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">2D Building Footprint & Uniform Setback Check</h2>
            <p className="mt-1 text-xs text-slate-400">
              Runs deterministic Shapely/PyProj containment and clearance checks inside an explicit projected metric
              CRS. Safety-critical output always carries <code>ENGINEER_REVIEW_REQUIRED</code>.
            </p>
          </div>

          <form onSubmit={(e) => void handleSetbackCheckSubmit(e)} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
              <div>
                <label className="mb-1 block text-xs text-slate-300">Target Parcel</label>
                <select
                  value={checkParcelId}
                  onChange={(e) => setCheckParcelId(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                >
                  <option value="">Select persisted parcel…</option>
                  {parcels.map((p) => (
                    <option key={p.id ?? p.properties.name} value={p.id ?? ""}>
                      {p.properties.name} {p.properties.is_synthetic_demo ? "[DEMO]" : "[ACTUAL]"}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">Footprint Source EPSG *</label>
                <input
                  type="number"
                  required
                  value={checkSourceEpsg}
                  onChange={(e) => setCheckSourceEpsg(e.target.value)}
                  placeholder="e.g. 4326 or 32643"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">Projected Metric EPSG *</label>
                <input
                  type="number"
                  required
                  value={checkProjectedEpsg}
                  onChange={(e) => setCheckProjectedEpsg(e.target.value)}
                  placeholder="e.g. 32643"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">Uniform Min Setback (m) *</label>
                <input
                  type="number"
                  required
                  step="any"
                  min="0"
                  value={checkMinSetback}
                  onChange={(e) => setCheckMinSetback(e.target.value)}
                  placeholder="e.g. 6.0"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-slate-300">Footprint Name</label>
                <input
                  type="text"
                  value={checkFootprintName}
                  onChange={(e) => setCheckFootprintName(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <label className="mt-5 flex items-center gap-2 text-xs text-slate-200">
                <input
                  type="checkbox"
                  checked={checkPersist}
                  onChange={(e) => setCheckPersist(e.target.checked)}
                />
                Persist checked footprint to PostGIS map
              </label>
            </div>

            <div>
              <label className="mb-1 block text-xs text-slate-300">Building Footprint GeoJSON Polygon *</label>
              <textarea
                rows={6}
                required
                value={checkFootprintText}
                onChange={(e) => setCheckFootprintText(e.target.value)}
                placeholder='{"type":"Polygon","coordinates":[[...]]}'
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100"
              />
            </div>

            {checkError && (
              <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
                {checkError}
              </div>
            )}

            <button
              type="submit"
              disabled={checkSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-60"
            >
              {checkSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Ruler className="h-3.5 w-3.5" />}
              Run Setback Check
            </button>
          </form>

          {checkResult && (
            <div className="space-y-3 rounded-xl border border-slate-700 bg-slate-950/80 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <ValidationStatusBadge status={checkResult.validation_status as "ENGINEER_REVIEW_REQUIRED"} />
                  {checkResult.is_synthetic_demo && (
                    <span className="rounded border border-amber-500/50 bg-amber-950/60 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                      SYNTHETIC DEMO
                    </span>
                  )}
                </div>
                <span className="font-mono text-[10px] text-slate-400">
                  Run: {checkResult.calc_run_id} · Hash: {checkResult.inputs_hash.slice(0, 12)}…
                </span>
              </div>
              <div className="grid gap-2 md:grid-cols-3 lg:grid-cols-5">
                {[
                  ["Parcel Area", checkResult.outputs.area_m2],
                  ["Footprint Area", checkResult.outputs.footprint_area_m2],
                  ["Min Clearance", checkResult.outputs.min_clearance_m],
                  ["Within Parcel", checkResult.outputs.is_within_parcel],
                  ["Within Setbacks", checkResult.outputs.is_within_setbacks],
                ].map(([label, out]) => {
                  const o = out as { value: unknown; unit: string | null };
                  return (
                    <div key={String(label)} className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
                      <div className="text-[10px] uppercase text-slate-500">{String(label)}</div>
                      <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
                        {typeof o.value === "number" ? o.value.toFixed(2) : String(o.value)}
                        {o.unit ? ` ${o.unit}` : ""}
                      </div>
                    </div>
                  );
                })}
              </div>
              {checkResult.warnings.length > 0 && (
                <ul className="space-y-1 text-[11px] text-amber-200">
                  {checkResult.warnings.map((w) => (
                    <li key={`${w.code}-${w.message}`}>
                      <strong>{w.code}:</strong> {w.message}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      {/* TAB 4: Coordinate Reference System Transformation */}
      {activeTab === "transform" && (
        <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/50 p-5">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">PyProj Coordinate Transformation</h2>
            <p className="mt-1 text-xs text-slate-400">
              Transform any GeoJSON geometry between two explicit EPSG codes using <code>always_xy=True</code> axis
              order. Area and perimeter are returned only when the target CRS is projected and metric.
            </p>
          </div>
          <form onSubmit={(e) => void handleTransformSubmit(e)} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-slate-300">Source EPSG *</label>
                <input
                  type="number"
                  required
                  value={txSourceEpsg}
                  onChange={(e) => setTxSourceEpsg(e.target.value)}
                  placeholder="e.g. 32643"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-300">Target EPSG *</label>
                <input
                  type="number"
                  required
                  value={txTargetEpsg}
                  onChange={(e) => setTxTargetEpsg(e.target.value)}
                  placeholder="e.g. 4326"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-300">Input GeoJSON *</label>
              <textarea
                rows={6}
                required
                value={txInputText}
                onChange={(e) => setTxInputText(e.target.value)}
                placeholder='{"type":"Point","coordinates":[500000,1400000]}'
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100"
              />
            </div>
            {txError && (
              <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
                {txError}
              </div>
            )}
            <button
              type="submit"
              disabled={txSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-60"
            >
              {txSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowRightLeft className="h-3.5 w-3.5" />}
              Transform Coordinates
            </button>
          </form>

          {txResult && (
            <div className="space-y-3 rounded-xl border border-slate-700 bg-slate-950/80 p-4 text-xs">
              <div className="grid gap-2 md:grid-cols-2">
                <div>
                  <span className="text-slate-500">From:</span>{" "}
                  <strong className="text-sky-300">
                    EPSG:{txResult.source_crs.epsg} ({txResult.source_crs.name})
                  </strong>
                </div>
                <div>
                  <span className="text-slate-500">To:</span>{" "}
                  <strong className="text-emerald-300">
                    EPSG:{txResult.target_crs.epsg} ({txResult.target_crs.name})
                  </strong>
                </div>
              </div>
              <p className="text-[11px] text-slate-300">{txResult.metric_note}</p>
              {txResult.area_m2 != null && (
                <p className="font-mono text-slate-200">
                  Area: {txResult.area_m2.toLocaleString()} m² · Perimeter: {txResult.perimeter_m?.toLocaleString()} m
                </p>
              )}
              <pre className="max-h-60 overflow-auto rounded-lg border border-slate-800 bg-slate-900 p-3 font-mono text-[11px] text-slate-200">
                {JSON.stringify(txResult.transformed_geojson, null, 2)}
              </pre>
            </div>
          )}
        </section>
      )}

      {/* TAB 5: Live GIS Capabilities & Honest Limitations */}
      {activeTab === "capabilities" && (
        <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/50 p-5 text-xs">
          <h2 className="text-sm font-semibold text-slate-100">GIS Stack & Honest Analysis Status</h2>
          {capabilities ? (
            <>
              <div className="grid gap-3 md:grid-cols-3 lg:grid-cols-6">
                {[
                  ["GeoPandas", capabilities.geopandas_version],
                  ["Shapely", capabilities.shapely_version],
                  ["PyProj", capabilities.pyproj_version],
                  ["pyogrio", capabilities.pyogrio_version],
                  ["GDAL", capabilities.gdal_version],
                  [
                    "Rasterio",
                    capabilities.rasterio_available ? (capabilities.rasterio_version ?? "installed") : "NOT INSTALLED",
                  ],
                ].map(([name, ver]) => (
                  <div key={name} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[10px] uppercase tracking-wider text-slate-500">{name}</div>
                    <div
                      className={`mt-1 font-mono text-xs font-semibold ${
                        ver === "NOT INSTALLED" ? "text-amber-300" : "text-emerald-300"
                      }`}
                    >
                      {ver}
                    </div>
                  </div>
                ))}
              </div>
              <p className="text-[11px] text-slate-400">{capabilities.rasterio_note}</p>

              <div className="space-y-2">
                {capabilities.analyses.map((a) => (
                  <div
                    key={a.id}
                    className={`flex flex-wrap items-start justify-between gap-2 rounded-lg border p-3 ${
                      a.status === "AVAILABLE"
                        ? "border-emerald-500/30 bg-emerald-950/20"
                        : "border-slate-700 bg-slate-950/60"
                    }`}
                  >
                    <div>
                      <div className="font-semibold text-slate-100">{a.name}</div>
                      <p className="mt-0.5 text-[11px] text-slate-400">{a.reason}</p>
                    </div>
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        a.status === "AVAILABLE"
                          ? "border border-emerald-500/40 bg-emerald-950/60 text-emerald-200"
                          : "border border-amber-500/40 bg-amber-950/50 text-amber-200"
                      }`}
                    >
                      {a.status}
                    </span>
                  </div>
                ))}
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 font-medium text-slate-200">
                    <ShieldAlert className="h-4 w-4 text-amber-400" />
                    Verify Honest HTTP 501 Guard (Terrain / Flood / Geotechnical / External Hazards)
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleProbeHazards()}
                    className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1 text-xs text-slate-200 hover:bg-slate-700"
                  >
                    Probe /external-hazards
                  </button>
                </div>
                {hazardProbeMsg && (
                  <p className="mt-2 font-mono text-[11px] text-sky-200">{hazardProbeMsg}</p>
                )}
              </div>
            </>
          ) : (
            <p className="text-slate-400">Loading GIS runtime capabilities…</p>
          )}
        </section>
      )}
    </div>
  );
}
