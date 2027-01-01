import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent } from "react";
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  Download,
  FileUp,
  Hammer,
  Loader2,
  RefreshCw,
  Search,
  Table2,
  Upload,
} from "lucide-react";
import { ValidationStatusBadge } from "../../components/ValidationStatusBadge";
import { bimApi, BimApiError } from "./api";
import { ConceptGeneratorForm } from "./ConceptGeneratorForm";
import { ElementDossier } from "./ElementDossier";
import { IfcCanvas } from "./IfcCanvas";
import type {
  BimElement,
  BimModelMetadata,
  BimWorkspaceProps,
  ConceptBuildingInput,
  IfcExportVerification,
  IfcGridMetadata,
} from "./types";

type ActiveTab = "viewer" | "elements" | "upload" | "generate";

export function BimWorkspace({
  projectId,
  revisionId,
  token,
  onModelUpdated,
}: BimWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<ActiveTab>("viewer");
  const [model, setModel] = useState<BimModelMetadata | null>(null);
  const [ifcBuffer, setIfcBuffer] = useState<ArrayBuffer | null>(null);
  const [elements, setElements] = useState<BimElement[]>([]);
  const [selectedGlobalId, setSelectedGlobalId] = useState<string | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState<string | null>(null);
  const [exportVerification, setExportVerification] = useState<IfcExportVerification | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("ALL");
  const [storeyFilter, setStoreyFilter] = useState("ALL");
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadWorkspace = useCallback(async () => {
    if (!revisionId || !projectId || !token) {
      setModel(null);
      setIfcBuffer(null);
      setElements([]);
      setSelectedGlobalId(null);
      setError(null);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const modelData = await bimApi.getModel(projectId, revisionId, token);
      setModel(modelData);

      const [artifact, elementList] = await Promise.all([
        bimApi.getArtifact(projectId, revisionId, token).catch(() => null),
        bimApi.listElements(projectId, revisionId, token, 500),
      ]);
      setIfcBuffer(artifact);
      setElements(elementList);
      setSelectedGlobalId((prev) =>
        prev && elementList.some((el) => el.ifc_global_id === prev) ? prev : null,
      );
    } catch (err) {
      if (err instanceof BimApiError && err.status === 404) {
        // Fresh revision with no BIM model yet is an expected empty state.
        setModel(null);
        setIfcBuffer(null);
        setElements([]);
        setSelectedGlobalId(null);
        setError(null);
      } else {
        setError(err instanceof Error ? err.message : "Failed to load BIM workspace data.");
      }
    } finally {
      setLoading(false);
    }
  }, [projectId, revisionId, token]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const hasUnverifiedOrigin = useMemo(() => {
    if (model?.data_origin === "PARAMETRIC_GENERATOR_UNVERIFIED") return true;
    return elements.some((el) => el.data_origin === "PARAMETRIC_GENERATOR_UNVERIFIED");
  }, [model, elements]);

  const parsedGrids = useMemo<IfcGridMetadata[]>(() => {
    const raw = model?.spatial_tree_json?.grids;
    return Array.isArray(raw) ? (raw as IfcGridMetadata[]) : [];
  }, [model]);

  const categories = useMemo(
    () => Array.from(new Set(elements.map((el) => el.category))).sort(),
    [elements],
  );
  const storeys = useMemo(
    () =>
      Array.from(
        new Set(elements.map((el) => el.storey_name).filter((s): s is string => Boolean(s))),
      ).sort(),
    [elements],
  );

  const filteredElements = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return elements.filter((el) => {
      if (categoryFilter !== "ALL" && el.category !== categoryFilter) return false;
      if (storeyFilter !== "ALL" && (el.storey_name ?? "") !== storeyFilter) return false;
      if (!q) return true;
      return (
        el.ifc_global_id.toLowerCase().includes(q) ||
        el.element_id.toLowerCase().includes(q) ||
        el.ifc_class.toLowerCase().includes(q) ||
        el.category.toLowerCase().includes(q) ||
        (el.name ?? "").toLowerCase().includes(q)
      );
    });
  }, [elements, searchQuery, categoryFilter, storeyFilter]);

  const selectedElement = useMemo(
    () => elements.find((el) => el.ifc_global_id === selectedGlobalId) ?? null,
    [elements, selectedGlobalId],
  );

  async function handleFileSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file || !revisionId) return;

    if (!file.name.toLowerCase().endsWith(".ifc")) {
      setUploadError("Only .ifc files are supported.");
      return;
    }

    setUploading(true);
    setUploadError(null);
    setUploadSuccess(null);
    try {
      await bimApi.uploadIfc(projectId, revisionId, file, token);
      setUploadSuccess(`Uploaded and parsed ${file.name}.`);
      await loadWorkspace();
      onModelUpdated?.();
      setActiveTab("viewer");
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Failed to upload IFC file.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleGenerateConcept(payload: ConceptBuildingInput) {
    if (!revisionId) return;
    setGenerating(true);
    setGenerateError(null);
    setExportVerification(null);
    try {
      const result = await bimApi.generateConcept(projectId, revisionId, payload, token);
      if (result.export_verification) {
        setExportVerification(result.export_verification);
      }
      await loadWorkspace();
      onModelUpdated?.();
      setActiveTab("viewer");
    } catch (err) {
      setGenerateError(err instanceof Error ? err.message : "Failed to generate conceptual IFC4 model.");
    } finally {
      setGenerating(false);
    }
  }

  async function handleExportIfc() {
    if (!revisionId || !model) return;
    setExporting(true);
    setExportError(null);
    try {
      const buffer = ifcBuffer ?? (await bimApi.getArtifact(projectId, revisionId, token));
      if (!buffer || buffer.byteLength === 0) {
        throw new Error("Exported IFC artifact is empty.");
      }
      const blob = new Blob([buffer], { type: "application/x-step" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = model.original_filename || `civilai_${model.ifc_schema.toLowerCase()}.ifc`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Failed to export IFC artifact.");
    } finally {
      setExporting(false);
    }
  }

  if (!revisionId) {
    return (
      <div className="flex min-h-[300px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center">
        <Box className="h-9 w-9 text-slate-600" />
        <h2 className="text-sm font-semibold text-slate-200">No Revision Selected</h2>
        <p className="max-w-sm text-xs text-slate-400">
          Select a project revision to inspect its 3D BIM model, upload an IFC file, or generate a conceptual RC
          commercial building.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {hasUnverifiedOrigin && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <span>
            <strong>PARAMETRIC_GENERATOR_UNVERIFIED:</strong> This revision contains procedurally generated conceptual
            building geometry — NOT an approved structural design. Member sizes are NOT verified as safe or
            code-compliant.
          </span>
        </div>
      )}

      {exportVerification && exportVerification.reopened_and_parsed && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-950/30 px-3.5 py-2.5 text-xs text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
          <span>
            <strong>IFC4 Export Verified:</strong> Re-opened and parsed with IfcOpenShell ·{" "}
            {exportVerification.verified_element_count} unique elements · {exportVerification.verified_storeys} storeys ·
            Grid {exportVerification.verified_grid_u_axes}×{exportVerification.verified_grid_v_axes} ·{" "}
            {exportVerification.schema_validation_issues} schema validation issues.
          </span>
        </div>
      )}

      {exportError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200"
        >
          IFC Export Error: {exportError}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void loadWorkspace()}
            className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2.5 py-1 hover:bg-rose-900/60"
          >
            <RefreshCw className="h-3 w-3" /> Retry
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          {(
            [
              { id: "viewer", label: "3D Viewer", icon: Box },
              { id: "elements", label: `Elements (${elements.length})`, icon: Table2 },
              { id: "upload", label: "Upload IFC", icon: FileUp },
              { id: "generate", label: "Generate Concept", icon: Hammer },
            ] as const
          ).map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                activeTab === id
                  ? "border-sky-500/60 bg-sky-950/60 text-sky-200"
                  : "border-slate-700/80 bg-slate-800/50 text-slate-300 hover:bg-slate-800"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
          {model ? (
            <>
              <span>
                Schema: <strong className="font-mono text-slate-200">{model.ifc_schema}</strong>
              </span>
              <span>
                Units: <strong className="font-mono text-slate-200">{model.length_unit ?? "—"}</strong>
              </span>
              <span>
                Engine: <strong className="font-mono text-slate-200">{model.parser_engine}</strong>
              </span>
              {model.parse_warnings_json.length > 0 && (
                <span className="rounded bg-amber-950/60 px-2 py-0.5 text-amber-300">
                  {model.parse_warnings_json.length} warnings
                </span>
              )}
            </>
          ) : (
            <span>No model parsed yet</span>
          )}
          {model && (
            <button
              type="button"
              onClick={() => void handleExportIfc()}
              disabled={exporting}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-900/60 disabled:opacity-60"
            >
              {exporting ? <Loader2 className="h-3 w-3 animate-spin" /> : <Download className="h-3 w-3" />}
              Export IFC
            </button>
          )}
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

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="min-w-0 lg:col-span-2">
          {activeTab === "viewer" && (
            <div className="h-[520px]">
              {loading && !ifcBuffer ? (
                <div className="flex h-full flex-col items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-950">
                  <Loader2 className="h-6 w-6 animate-spin text-sky-400" />
                  <span className="text-xs text-slate-400">Loading BIM model artifact…</span>
                </div>
              ) : (
                <IfcCanvas
                  ifcBuffer={ifcBuffer}
                  selectedGlobalId={selectedGlobalId}
                  onSelectGlobalId={setSelectedGlobalId}
                  elements={elements}
                  grids={parsedGrids}
                />
              )}
            </div>
          )}

          {activeTab === "elements" && (
            <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative min-w-[200px] flex-1">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                  <input
                    type="search"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search GlobalId, ID, class, or name…"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-600 focus:border-sky-400 focus:outline-none"
                  />
                </div>
                <select
                  aria-label="Filter by category"
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-sky-400 focus:outline-none"
                >
                  <option value="ALL">All Categories</option>
                  {categories.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by storey"
                  value={storeyFilter}
                  onChange={(e) => setStoreyFilter(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-sky-400 focus:outline-none"
                >
                  <option value="ALL">All Storeys</option>
                  {storeys.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
              </div>

              <div className="max-h-[440px] overflow-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-950 text-[11px] uppercase tracking-wider text-slate-400">
                    <tr>
                      <th className="px-3 py-2">Category</th>
                      <th className="px-3 py-2">IFC Class</th>
                      <th className="px-3 py-2">Storey</th>
                      <th className="px-3 py-2">GlobalId</th>
                      <th className="px-3 py-2">Change</th>
                      <th className="px-3 py-2">Validation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {filteredElements.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-8 text-center text-slate-500">
                          {elements.length === 0
                            ? "No elements parsed yet. Upload an IFC or generate a concept model."
                            : "No elements match the current filter."}
                        </td>
                      </tr>
                    ) : (
                      filteredElements.map((el) => {
                        const selected = el.ifc_global_id === selectedGlobalId;
                        return (
                          <tr
                            key={el.element_id}
                            onClick={() => setSelectedGlobalId(el.ifc_global_id)}
                            className={`cursor-pointer transition ${
                              selected ? "bg-sky-950/60 text-sky-100" : "hover:bg-slate-800/60"
                            }`}
                          >
                            <td className="px-3 py-2 font-medium text-slate-200">{el.category}</td>
                            <td className="px-3 py-2 font-mono text-[11px] text-slate-300">{el.ifc_class}</td>
                            <td className="px-3 py-2 text-slate-300">{el.storey_name ?? "—"}</td>
                            <td className="px-3 py-2 font-mono text-[11px] text-slate-400">{el.ifc_global_id}</td>
                            <td className="px-3 py-2 font-mono text-[10px] text-slate-300">{el.change_type}</td>
                            <td className="px-3 py-2">
                              <ValidationStatusBadge status={el.validation_status} />
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {activeTab === "upload" && (
            <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/50 p-6">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">Upload IFC Model</h2>
                <p className="mt-1 text-xs text-slate-400">
                  Upload an IFC4 or IFC2x3 file. The server validates and parses elements with `IfcOpenShell` and
                  preserves `element_id` lineage across revisions by `GlobalId`.
                </p>
              </div>

              <label className="flex cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-slate-700 bg-slate-950/60 p-10 text-center transition hover:border-sky-500/60 hover:bg-slate-950">
                {uploading ? (
                  <Loader2 className="h-8 w-8 animate-spin text-sky-400" />
                ) : (
                  <Upload className="h-8 w-8 text-slate-400" />
                )}
                <div className="space-y-1">
                  <p className="text-sm font-medium text-slate-200">
                    {uploading ? "Uploading and parsing IFC…" : "Click to select an .ifc file"}
                  </p>
                  <p className="text-xs text-slate-500">Accepted format: .ifc (STEP physical file)</p>
                </div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".ifc"
                  disabled={uploading}
                  onChange={(e) => void handleFileSelected(e)}
                  className="hidden"
                />
              </label>

              {uploadError && (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200"
                >
                  {uploadError}
                </div>
              )}

              {uploadSuccess && (
                <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3.5 py-2.5 text-xs text-emerald-200">
                  {uploadSuccess}
                </div>
              )}
            </section>
          )}

          {activeTab === "generate" && (
            <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
              <div className="mb-4">
                <h2 className="text-sm font-semibold text-slate-100">Generate Conceptual RC Commercial Building</h2>
                <p className="mt-1 text-xs text-slate-400">
                  Creates an IFC4 frame (columns, beams, slabs) directly from explicit user-supplied parameters.
                </p>
              </div>
              <ConceptGeneratorForm
                onSubmit={handleGenerateConcept}
                isSubmitting={generating}
                serverError={generateError}
              />
            </section>
          )}
        </div>

        <div className="min-w-0">
          <ElementDossier element={selectedElement} />
        </div>
      </div>
    </div>
  );
}
