import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Calculator,
  Database,
  Download,
  FileSpreadsheet,
  Layers,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { qtoCostApi, QtoCostApiError } from "./api";
import type {
  CostCatalog,
  CostCatalogItemInput,
  CostEstimate,
  QtoCostWorkspaceProps,
  QtoExtractResponse,
} from "./types";

type TabId = "qto" | "rates" | "estimate";

const EMPTY_ITEM: CostCatalogItemInput = {
  cost_code: "",
  description: "",
  category: "COLUMN",
  metric_name: "volume",
  unit: "m^3",
  unit_rate: "",
  rate_source: "",
  effective_date: "",
};

export function QtoCostWorkspace({
  projectId,
  revisionId,
  token,
  onDataUpdated,
}: QtoCostWorkspaceProps) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabId>("qto");
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusInfo, setStatusInfo] = useState<string | null>(null);

  // QTO filters & last extraction report
  const [lastExtract, setLastExtract] = useState<QtoExtractResponse | null>(null);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<string | undefined>(undefined);
  const [filterCategory, setFilterCategory] = useState<string>("");
  const [filterMetric, setFilterMetric] = useState<string>("");
  const [filterSource, setFilterSource] = useState<string>("");

  // Rate database form state (strictly empty rates — never pre-filled with fake market prices)
  const [catalogName, setCatalogName] = useState("");
  const [catalogCurrency, setCatalogCurrency] = useState("USD");
  const [catalogSource, setCatalogSource] = useState("");
  const [catalogDate, setCatalogDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [baseCatalogIdForVersion, setBaseCatalogIdForVersion] = useState<string | null>(null);
  const [rateItems, setRateItems] = useState<CostCatalogItemInput[]>([{ ...EMPTY_ITEM }]);

  // Estimate state
  const [selectedCatalogId, setSelectedCatalogId] = useState<string>("");
  const [activeEstimate, setActiveEstimate] = useState<CostEstimate | null>(null);

  const canQuery = Boolean(token && projectId && revisionId);

  const snapshotsQ = useQuery({
    queryKey: ["qto-snapshots", projectId, revisionId],
    queryFn: () => qtoCostApi.listSnapshots(projectId, revisionId!, token),
    enabled: canQuery,
  });

  const activeSnapId =
    selectedSnapshotId && snapshotsQ.data?.some((s) => s.snapshot_id === selectedSnapshotId)
      ? selectedSnapshotId
      : snapshotsQ.data?.[0]?.snapshot_id;

  const summaryQ = useQuery({
    queryKey: ["qto-summary", projectId, revisionId, activeSnapId],
    queryFn: () => qtoCostApi.getSummary(projectId, revisionId!, token, activeSnapId),
    enabled: Boolean(canQuery && activeSnapId),
  });

  const linesQ = useQuery({
    queryKey: ["qto-lines", projectId, revisionId, activeSnapId, filterCategory, filterMetric, filterSource],
    queryFn: () =>
      qtoCostApi.listQtoLines(projectId, revisionId!, token, {
        snapshotId: activeSnapId,
        category: filterCategory || undefined,
        metricName: filterMetric || undefined,
        source: filterSource || undefined,
      }),
    enabled: Boolean(canQuery && activeSnapId),
  });

  const catalogsQ = useQuery({
    queryKey: ["cost-catalogs", projectId],
    queryFn: () => qtoCostApi.listCatalogs(projectId, token),
    enabled: Boolean(token && projectId),
  });

  const estimatesQ = useQuery({
    queryKey: ["cost-estimates", projectId, revisionId],
    queryFn: () => qtoCostApi.listEstimates(projectId, revisionId!, token),
    enabled: canQuery,
  });

  const extractMut = useMutation({
    mutationFn: () => qtoCostApi.extractQto(projectId, revisionId!, token),
    onSuccess: (res) => {
      setStatusError(null);
      setLastExtract(res);
      setSelectedSnapshotId(res.snapshot_id);
      setStatusInfo(
        `Extracted ${res.line_count} quantity line(s) across ${res.summary.element_count} unique element(s) using ${res.extraction_engine}.`,
      );
      queryClient.invalidateQueries({ queryKey: ["qto-snapshots", projectId, revisionId] });
      queryClient.invalidateQueries({ queryKey: ["qto-summary", projectId, revisionId] });
      queryClient.invalidateQueries({ queryKey: ["qto-lines", projectId, revisionId] });
      onDataUpdated?.();
    },
    onError: (err) => {
      setStatusInfo(null);
      setStatusError(err instanceof QtoCostApiError ? `${err.code}: ${err.message}` : String(err));
    },
  });

  const saveCatalogMut = useMutation({
    mutationFn: async () => {
      const cleanedItems: CostCatalogItemInput[] = rateItems.map((it) => ({
        cost_code: it.cost_code.trim(),
        description: it.description.trim(),
        category: it.category.trim(),
        metric_name: it.metric_name.trim(),
        unit: it.unit.trim(),
        unit_rate: it.unit_rate.trim(),
        rate_source: it.rate_source?.trim() || undefined,
        effective_date: it.effective_date?.trim() || undefined,
      }));
      if (baseCatalogIdForVersion) {
        return qtoCostApi.createCatalogVersion(
          projectId,
          baseCatalogIdForVersion,
          {
            currency: catalogCurrency.trim().toUpperCase(),
            source_reference: catalogSource.trim(),
            effective_date: catalogDate,
            items: cleanedItems,
          },
          token,
        );
      }
      return qtoCostApi.createCatalog(
        projectId,
        {
          name: catalogName.trim(),
          currency: catalogCurrency.trim().toUpperCase(),
          source_reference: catalogSource.trim(),
          effective_date: catalogDate,
          items: cleanedItems,
        },
        token,
      );
    },
    onSuccess: (created: CostCatalog) => {
      setStatusError(null);
      setStatusInfo(
        `Saved rate catalog '${created.name}' v${created.version_number} (${created.currency}, ${created.items.length} item(s)).`,
      );
      setSelectedCatalogId(created.id);
      setBaseCatalogIdForVersion(null);
      queryClient.invalidateQueries({ queryKey: ["cost-catalogs", projectId] });
      onDataUpdated?.();
    },
    onError: (err) => {
      setStatusInfo(null);
      setStatusError(err instanceof QtoCostApiError ? `${err.code}: ${err.message}` : String(err));
    },
  });

  const runEstimateMut = useMutation({
    mutationFn: () =>
      qtoCostApi.createEstimate(
        projectId,
        revisionId!,
        {
          catalog_id: selectedCatalogId || catalogsQ.data?.[0]?.id || "",
          qto_snapshot_id: activeSnapId,
        },
        token,
      ),
    onSuccess: (est) => {
      setStatusError(null);
      setActiveEstimate(est);
      setStatusInfo(
        `Computed indicative internal estimate: ${est.currency} ${est.total_priced_amount} priced (${est.unpriced_line_count} unpriced/excluded).`,
      );
      queryClient.invalidateQueries({ queryKey: ["cost-estimates", projectId, revisionId] });
      onDataUpdated?.();
    },
    onError: (err) => {
      setStatusInfo(null);
      setStatusError(err instanceof QtoCostApiError ? `${err.code}: ${err.message}` : String(err));
    },
  });

  async function handleDownload(format: "json" | "csv" | "xlsx" | "pdf") {
    if (!activeEstimate) return;
    try {
      setStatusError(null);
      const { blob, filename, sha256 } = await qtoCostApi.downloadReport(
        projectId,
        activeEstimate.estimate_id,
        format,
        token,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setStatusInfo(`Exported ${filename}${sha256 ? ` (SHA-256: ${sha256.slice(0, 12)}...)` : ""}`);
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : String(err));
    }
  }

  function startNewVersionFrom(cat: CostCatalog) {
    setBaseCatalogIdForVersion(cat.id);
    setCatalogName(cat.name);
    setCatalogCurrency(cat.currency);
    setCatalogSource(cat.source_reference);
    setCatalogDate(new Date().toISOString().slice(0, 10));
    setRateItems(
      cat.items.length > 0
        ? cat.items.map((it) => ({
            cost_code: it.cost_code,
            description: it.description,
            category: it.category ?? "",
            metric_name: it.metric_name ?? "",
            unit: it.unit,
            unit_rate: String(it.unit_rate),
            rate_source: it.rate_source ?? "",
            effective_date: it.effective_date ?? "",
          }))
        : [{ ...EMPTY_ITEM }],
    );
  }

  const availableCategories = useMemo(() => {
    const keys = Object.keys(summaryQ.data?.element_counts_by_category ?? {});
    return keys.sort();
  }, [summaryQ.data]);

  const activeCatalogId = selectedCatalogId || catalogsQ.data?.[0]?.id || "";

  if (!revisionId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-6 text-sm text-slate-400">
        Select a project revision to extract IFC quantities, manage versioned unit rates, and run indicative cost estimates.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Persistent Honesty Banner */}
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-200">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          <strong>Indicative Internal Estimate Only — NOT a Contractor Quotation or Certified BOQ.</strong>{" "}
          Quantities are extracted deterministically from IFC geometry/properties via IfcOpenShell (deduplicated by GlobalId).
          Unit rates are strictly user-supplied; missing rates are always flagged as{" "}
          <span className="font-mono font-semibold">UNPRICED</span> and never defaulted to zero.
        </div>
      </div>

      {/* Status alerts */}
      {statusError && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{statusError}</span>
        </div>
      )}
      {statusInfo && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3.5 py-2.5 text-xs text-emerald-200">
          {statusInfo}
        </div>
      )}

      {/* Workspace Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {(
          [
            { id: "qto", label: "Quantity Take-off (IfcOpenShell)", icon: Layers },
            { id: "rates", label: "Versioned Rate Database", icon: Database },
            { id: "estimate", label: "Cost Estimate & BOQ Report", icon: Calculator },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "bg-cyan-600 text-white"
                  : "border border-slate-800 bg-slate-900/60 text-slate-300 hover:bg-slate-800"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* TAB 1: QUANTITY TAKE-OFF */}
      {activeTab === "qto" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <button
                type="button"
                disabled={extractMut.isPending}
                onClick={() => extractMut.mutate()}
                className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-2 font-medium text-white hover:bg-cyan-500 disabled:opacity-60"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${extractMut.isPending ? "animate-spin" : ""}`} />
                {extractMut.isPending ? "Extracting IFC Quantities..." : "Run QTO Extraction"}
              </button>
              {snapshotsQ.data && snapshotsQ.data.length > 0 && (
                <select
                  aria-label="QTO Snapshot"
                  value={activeSnapId ?? ""}
                  onChange={(e) => setSelectedSnapshotId(e.target.value || undefined)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  {snapshotsQ.data.map((s) => (
                    <option key={s.snapshot_id} value={s.snapshot_id}>
                      Snapshot {s.snapshot_id.slice(0, 8)} — {s.element_count} elements / {s.line_count} lines
                    </option>
                  ))}
                </select>
              )}
            </div>
            {summaryQ.data?.extraction_engine && (
              <span className="font-mono text-[11px] text-slate-400">
                Engine: {summaryQ.data.extraction_engine}
              </span>
            )}
          </div>

          {summaryQ.data && activeSnapId && (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Unique Elements</div>
                  <div className="mt-1 text-2xl font-semibold text-slate-100">
                    {summaryQ.data.element_count}
                  </div>
                  <div className="mt-1 text-[11px] text-emerald-400">
                    Duplicates prevented: {summaryQ.data.duplicate_elements_prevented}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Concrete Volume (Material-Verified)</div>
                  <div className="mt-1 text-2xl font-semibold text-slate-100">
                    {summaryQ.data.concrete_volume_summary.verified_concrete_volume_m3 ?? "0.0000"} m³
                  </div>
                  <div className="mt-1 text-[11px] text-amber-300">
                    {summaryQ.data.concrete_volume_summary.structural_elements_missing_material_label ?? 0}{" "}
                    member(s) missing material label
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Total Floor Area</div>
                  <div className="mt-1 text-2xl font-semibold text-slate-100">
                    {summaryQ.data.totals_by_metric.floor_area?.value ?? "0.0000"} m²
                  </div>
                  <div className="mt-1 text-[11px] text-slate-400">
                    {Object.keys(summaryQ.data.floor_area_by_storey).length} storey(s)
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Source Breakdown</div>
                  <div className="mt-1 space-y-0.5 text-xs text-slate-200">
                    {Object.entries(summaryQ.data.sources_breakdown).map(([src, cnt]) => (
                      <div key={src} className="flex justify-between font-mono">
                        <span>{src}</span>
                        <span>{cnt}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {Object.keys(summaryQ.data.floor_area_by_storey).length > 0 && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
                  <h3 className="mb-2 text-xs font-semibold text-slate-200">Floor Area by Storey</h3>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(summaryQ.data.floor_area_by_storey).map(([storey, m]) => (
                      <span
                        key={storey}
                        className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-1.5 text-xs text-slate-200"
                      >
                        <strong>{storey}:</strong> {m.value} {m.unit}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {/* Filters */}
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  aria-label="Filter Category"
                  value={filterCategory}
                  onChange={(e) => setFilterCategory(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="">All Categories</option>
                  {availableCategories.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter Quantity Type"
                  value={filterMetric}
                  onChange={(e) => setFilterMetric(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="">All Quantity Types</option>
                  {[
                    "count",
                    "concrete_volume",
                    "volume",
                    "floor_area",
                    "area",
                    "length",
                    "width",
                    "depth",
                    "thickness",
                    "cross_section_area",
                  ].map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter Source"
                  value={filterSource}
                  onChange={(e) => setFilterSource(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                >
                  <option value="">All Sources</option>
                  <option value="IFC_QTO_PSET">IFC_QTO_PSET</option>
                  <option value="GEOMETRY_DERIVED">GEOMETRY_DERIVED</option>
                  <option value="MANUAL_OVERRIDE">MANUAL_OVERRIDE</option>
                </select>
              </div>

              {/* Quantity Lines Table */}
              <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 bg-slate-900/90 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-3 py-2">Category</th>
                      <th className="px-3 py-2">Storey</th>
                      <th className="px-3 py-2">Element / IFC GlobalId</th>
                      <th className="px-3 py-2">Quantity Type</th>
                      <th className="px-3 py-2 text-right">Value & Unit</th>
                      <th className="px-3 py-2">Source</th>
                      <th className="px-3 py-2">Calculation Method</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {(linesQ.data ?? []).map((line) => (
                      <tr key={line.id} className="hover:bg-slate-900/50">
                        <td className="px-3 py-2 font-medium text-slate-200">{line.category}</td>
                        <td className="px-3 py-2 text-slate-300">{line.storey_name ?? "—"}</td>
                        <td className="px-3 py-2">
                          <div className="text-slate-200">{line.element_name ?? line.ifc_class ?? "—"}</div>
                          <div className="font-mono text-[10px] text-slate-500">
                            {line.ifc_global_id ?? line.element_id}
                          </div>
                        </td>
                        <td className="px-3 py-2 font-mono text-cyan-300">{line.metric_name}</td>
                        <td className="px-3 py-2 text-right font-mono text-slate-100">
                          {line.quantity} {line.unit}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                              line.source === "IFC_QTO_PSET"
                                ? "bg-emerald-950 text-emerald-300"
                                : "bg-sky-950 text-sky-300"
                            }`}
                          >
                            {line.source}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono text-[10px] text-slate-400">
                          {line.calculation_method}
                        </td>
                      </tr>
                    ))}
                    {!linesQ.isLoading && (linesQ.data?.length ?? 0) === 0 && (
                      <tr>
                        <td colSpan={7} className="px-3 py-6 text-center text-slate-500">
                          No quantities match the current filters.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              {lastExtract && lastExtract.flagged_missing.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-4">
                  <h3 className="mb-2 text-xs font-semibold text-amber-300">
                    Flagged / Unverified Items ({lastExtract.flagged_missing.length})
                  </h3>
                  <ul className="max-h-40 space-y-1 overflow-y-auto font-mono text-[11px] text-amber-200/90">
                    {lastExtract.flagged_missing.slice(0, 30).map((f, idx) => (
                      <li key={`${f.element_id}-${f.metric_name}-${idx}`}>
                        [{f.category}] {f.metric_name}: {f.reason}{" "}
                        {f.ifc_global_id ? `(${f.ifc_global_id})` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 2: VERSIONED RATE DATABASE */}
      {activeTab === "rates" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">
                {baseCatalogIdForVersion
                  ? `Create New Version of "${catalogName}"`
                  : "Create Rate Database Catalog (v1)"}
              </h2>
              {baseCatalogIdForVersion && (
                <button
                  type="button"
                  onClick={() => setBaseCatalogIdForVersion(null)}
                  className="text-xs text-slate-400 hover:text-slate-200"
                >
                  Cancel versioning
                </button>
              )}
            </div>
            <p className="text-[11px] text-slate-400">
              Enter explicit user-verified rates only. CivilAI never supplies or guesses local market rates.
            </p>
            <div className="grid gap-2.5 sm:grid-cols-2 text-xs">
              <input
                type="text"
                placeholder="Catalog name (e.g. Owner Rate Schedule)"
                value={catalogName}
                disabled={Boolean(baseCatalogIdForVersion)}
                onChange={(e) => setCatalogName(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100 disabled:opacity-60"
              />
              <input
                type="text"
                placeholder="Currency (ISO 3-letter, e.g. USD)"
                maxLength={3}
                value={catalogCurrency}
                onChange={(e) => setCatalogCurrency(e.target.value.toUpperCase())}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
              <input
                type="text"
                placeholder="Rate source reference (REQUIRED)"
                value={catalogSource}
                onChange={(e) => setCatalogSource(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
              <input
                type="date"
                value={catalogDate}
                onChange={(e) => setCatalogDate(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </div>

            <div className="space-y-2">
              {rateItems.map((item, idx) => (
                <div
                  key={idx}
                  className="grid gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs sm:grid-cols-3"
                >
                  <input
                    type="text"
                    placeholder="Cost Code"
                    value={item.cost_code}
                    onChange={(e) => {
                      const next = [...rateItems];
                      next[idx] = { ...item, cost_code: e.target.value };
                      setRateItems(next);
                    }}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="Description"
                    value={item.description}
                    onChange={(e) => {
                      const next = [...rateItems];
                      next[idx] = { ...item, description: e.target.value };
                      setRateItems(next);
                    }}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100 sm:col-span-2"
                  />
                  <input
                    type="text"
                    placeholder="Category (COLUMN/BEAM/SLAB)"
                    value={item.category}
                    onChange={(e) => {
                      const next = [...rateItems];
                      next[idx] = { ...item, category: e.target.value };
                      setRateItems(next);
                    }}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="Metric (volume/floor_area/count)"
                    value={item.metric_name}
                    onChange={(e) => {
                      const next = [...rateItems];
                      next[idx] = { ...item, metric_name: e.target.value };
                      setRateItems(next);
                    }}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                  />
                  <div className="flex min-w-0 items-center gap-1.5 sm:col-span-3">
                    <input
                      type="text"
                      placeholder="Unit (m^3)"
                      value={item.unit}
                      onChange={(e) => {
                        const next = [...rateItems];
                        next[idx] = { ...item, unit: e.target.value };
                        setRateItems(next);
                      }}
                      className="w-28 shrink-0 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                    />
                    <input
                      type="number"
                      min="0"
                      step="0.0001"
                      placeholder="Unit Rate"
                      value={item.unit_rate}
                      onChange={(e) => {
                        const next = [...rateItems];
                        next[idx] = { ...item, unit_rate: e.target.value };
                        setRateItems(next);
                      }}
                      className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                    />
                    {rateItems.length > 1 && (
                      <button
                        type="button"
                        aria-label="Remove rate row"
                        onClick={() => setRateItems(rateItems.filter((_, i) => i !== idx))}
                        className="shrink-0 rounded border border-slate-700 p-1.5 text-rose-400 hover:bg-rose-950/50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setRateItems([...rateItems, { ...EMPTY_ITEM }])}
                className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
              >
                <Plus className="h-3.5 w-3.5" /> Add Rate Line
              </button>
              <button
                type="button"
                disabled={saveCatalogMut.isPending || !catalogName.trim() || !catalogSource.trim()}
                onClick={() => saveCatalogMut.mutate()}
                className="rounded-lg bg-cyan-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {saveCatalogMut.isPending
                  ? "Saving..."
                  : baseCatalogIdForVersion
                    ? "Save New Version"
                    : "Save Rate Catalog"}
              </button>
            </div>
          </section>

          <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <h2 className="text-sm font-semibold text-slate-100">Saved Catalog Versions</h2>
            {(catalogsQ.data ?? []).length === 0 ? (
              <p className="text-xs text-slate-500">No user-supplied rate catalogs yet.</p>
            ) : (
              <div className="space-y-3">
                {(catalogsQ.data ?? []).map((cat) => (
                  <div key={cat.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold text-slate-100">{cat.name}</span>{" "}
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                          v{cat.version_number}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => startNewVersionFrom(cat)}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-cyan-300 hover:bg-slate-800"
                      >
                        New Version
                      </button>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-400">
                      {cat.currency} • Source: {cat.source_reference} • Eff: {cat.effective_date}
                    </div>
                    <div className="mt-2 space-y-1 font-mono text-[11px] text-slate-300">
                      {cat.items.map((ci) => (
                        <div key={ci.id} className="flex justify-between gap-2">
                          <span>
                            {ci.cost_code} ({ci.category}/{ci.metric_name})
                          </span>
                          <span>
                            {cat.currency} {ci.unit_rate} / {ci.unit}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB 3: COST ESTIMATE & BOQ REPORT */}
      {activeTab === "estimate" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-slate-400">Rate Catalog Version:</label>
              <select
                aria-label="Rate Catalog Version"
                value={activeCatalogId}
                onChange={(e) => setSelectedCatalogId(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                {(catalogsQ.data ?? []).length === 0 && <option value="">No rate catalogs</option>}
                {(catalogsQ.data ?? []).map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name} v{cat.version_number} ({cat.currency}, {cat.items.length} rates)
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={runEstimateMut.isPending || !activeCatalogId || !activeSnapId}
                onClick={() => runEstimateMut.mutate()}
                className="rounded-lg bg-cyan-600 px-3.5 py-1.5 font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {runEstimateMut.isPending ? "Calculating..." : "Calculate Indicative Estimate"}
              </button>
            </div>
            {estimatesQ.data && estimatesQ.data.length > 0 && (
              <button
                type="button"
                onClick={async () => {
                  const first = estimatesQ.data![0];
                  const loaded = await qtoCostApi.getEstimate(projectId, first.estimate_id, token);
                  setActiveEstimate(loaded);
                }}
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-slate-200 hover:bg-slate-700"
              >
                Load Latest Estimate
              </button>
            )}
          </div>

          {activeEstimate && (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">
                    Priced Subtotal (Excl. Missing/Mismatched)
                  </div>
                  <div className="mt-1 text-2xl font-semibold text-slate-100">
                    {activeEstimate.currency} {activeEstimate.total_priced_amount}
                  </div>
                  <div className="mt-1 text-[10px] text-amber-300">
                    INDICATIVE INTERNAL ESTIMATE
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Priced Lines</div>
                  <div className="mt-1 text-2xl font-semibold text-emerald-300">
                    {activeEstimate.priced_line_count}
                  </div>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-4">
                  <div className="text-[11px] text-amber-300">Missing Rates (Excluded)</div>
                  <div className="mt-1 text-2xl font-semibold text-amber-200">
                    {activeEstimate.unpriced_line_count}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] text-slate-400">Unit Mismatches</div>
                  <div className="mt-1 text-2xl font-semibold text-rose-300">
                    {activeEstimate.unit_mismatch_count}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-slate-300">Export BOQ Report:</span>
                {(["pdf", "xlsx", "csv", "json"] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => handleDownload(fmt)}
                    className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
                  >
                    {fmt === "xlsx" ? (
                      <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-400" />
                    ) : (
                      <Download className="h-3.5 w-3.5 text-cyan-400" />
                    )}
                    {fmt.toUpperCase()}
                  </button>
                ))}
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 bg-slate-900/90 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2">Element / Category</th>
                      <th className="px-3 py-2">Metric & Source</th>
                      <th className="px-3 py-2 text-right">Quantity</th>
                      <th className="px-3 py-2 text-right">Rate</th>
                      <th className="px-3 py-2 text-right">Line Total</th>
                      <th className="px-3 py-2">Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {activeEstimate.lines.slice(0, 200).map((line, idx) => (
                      <tr key={line.id ?? idx}>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                              line.pricing_status === "PRICED"
                                ? "bg-emerald-950 text-emerald-300"
                                : line.pricing_status === "UNIT_MISMATCH"
                                  ? "bg-rose-950 text-rose-300"
                                  : "bg-amber-950 text-amber-300"
                            }`}
                          >
                            {line.pricing_status}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          <div className="font-medium text-slate-200">{line.category}</div>
                          <div className="font-mono text-[10px] text-slate-500">
                            {line.ifc_global_id ?? line.element_id}
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          <div className="font-mono text-cyan-300">{line.metric_name}</div>
                          <div className="text-[10px] text-slate-400">{line.qto_source}</div>
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-200">
                          {line.converted_quantity ?? line.quantity} {line.catalog_unit ?? line.qto_unit}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-300">
                          {line.unit_rate != null ? `${line.unit_rate}` : "MISSING"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-100">
                          {line.line_total != null
                            ? `${activeEstimate.currency} ${line.line_total}`
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-[11px] text-slate-400">{line.note ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
