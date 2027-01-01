import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Download,
  FileCheck2,
  FileText,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { ValidationStatusBadge } from "../../components/ValidationStatusBadge";
import { structuralApi, StructuralApiError } from "./api";
import { ResultClassificationBadge } from "./ResultClassificationBadge";
import { StructuralCanvas } from "./StructuralCanvas";
import type { CanvasMode } from "./StructuralCanvas";
import type {
  DemonstrationModelResponse,
  EngineCapabilitiesResponse,
  IndependentCheckResult,
  LoadDirection,
  LoadType,
  MemberResult,
  ModelValidationResponse,
  NodeDisplacement,
  ResultClassification,
  RevisionStructuralElement,
  StructuralModelRequest,
  StructuralRunEnvelope,
  StructuralRunSummary,
  StructuralWorkspaceProps,
  SupportReaction,
} from "./types";

type WorkflowStage = "model" | "validate" | "engine" | "results" | "approval";

const STRUCTURAL_CATEGORIES = new Set([
  "IfcBeam",
  "IfcColumn",
  "IfcSlab",
  "IfcFooting",
  "IfcWall",
  "IfcWallStandardCase",
  "IfcMember",
  "IfcPile",
  "BEAM",
  "COLUMN",
  "SLAB",
  "FOUNDATION",
  "WALL",
]);

function createEmptyModel(): StructuralModelRequest {
  return {
    model_name: "",
    description: "",
    design_code_note: "",
    is_synthetic_demo: false,
    demo_label: null,
    verified_by_user: false,
    materials: [],
    sections: [],
    nodes: [],
    members: [],
    nodal_loads: [],
    member_loads: [],
  };
}

function classifyEnvelope(env: StructuralRunEnvelope): ResultClassification {
  if (env.validation_status === "APPROVED_BY_ENGINEER") return "ENGINEER_APPROVED";
  if (env.is_synthetic_demo) return "DEMONSTRATION";
  const ic = env.outputs.independent_check?.value as IndependentCheckResult | undefined;
  if (ic?.passed === true) return "INDEPENDENTLY_CHECKED";
  return "CALCULATED";
}

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function fmt(val: unknown, digits = 3): string {
  if (typeof val === "number" && Number.isFinite(val)) {
    if (Math.abs(val) >= 1e5 || (val !== 0 && Math.abs(val) < 1e-3)) {
      return val.toExponential(3);
    }
    return val.toFixed(digits);
  }
  return String(val ?? "—");
}

function reconstructModelFromEnvelope(env: StructuralRunEnvelope): StructuralModelRequest | null {
  const nodes = env.inputs.nodes?.value;
  const members = env.inputs.members?.value;
  if (!Array.isArray(nodes) || !Array.isArray(members)) return null;
  return {
    model_name: String(env.inputs.model_name?.value ?? "Stored Structural Run"),
    description: (env.inputs.description?.value as string | null) ?? null,
    design_code_note: (env.inputs.design_code_note?.value as string | null) ?? null,
    is_synthetic_demo: env.is_synthetic_demo,
    verified_by_user: Boolean(env.inputs.nodes?.verified_by_user),
    materials: Array.isArray(env.inputs.materials?.value)
      ? (env.inputs.materials.value as StructuralModelRequest["materials"])
      : [],
    sections: Array.isArray(env.inputs.sections?.value)
      ? (env.inputs.sections.value as StructuralModelRequest["sections"])
      : [],
    nodes: nodes as StructuralModelRequest["nodes"],
    members: members as StructuralModelRequest["members"],
    nodal_loads: Array.isArray(env.inputs.nodal_loads?.value)
      ? (env.inputs.nodal_loads.value as StructuralModelRequest["nodal_loads"])
      : [],
    member_loads: Array.isArray(env.inputs.member_loads?.value)
      ? (env.inputs.member_loads.value as StructuralModelRequest["member_loads"])
      : [],
  };
}

export function StructuralWorkspace({
  projectId,
  revisionId,
  token,
  userRole,
  onDataUpdated,
}: StructuralWorkspaceProps) {
  const [stage, setStage] = useState<WorkflowStage>("model");
  const [model, setModel] = useState<StructuralModelRequest>(createEmptyModel);
  const [canvasMode, setCanvasMode] = useState<CanvasMode>("model");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedMemberId, setSelectedMemberId] = useState<string | null>(null);

  // Loaded metadata from backend
  const [engines, setEngines] = useState<EngineCapabilitiesResponse | null>(null);
  const [demos, setDemos] = useState<DemonstrationModelResponse[]>([]);
  const [bimElements, setBimElements] = useState<RevisionStructuralElement[]>([]);
  const [runs, setRuns] = useState<StructuralRunSummary[]>([]);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [loadingMeta, setLoadingMeta] = useState(false);

  // Stage 2: Validation
  const [validating, setValidating] = useState(false);
  const [validation, setValidation] = useState<ModelValidationResponse | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  // Stage 3: Analysis execution & 501 probes
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [probeNotice, setProbeNotice] = useState<string | null>(null);

  // Stage 4: Active run results & report
  const [activeRun, setActiveRun] = useState<StructuralRunEnvelope | null>(null);
  const [loadingRun, setLoadingRun] = useState(false);
  const [reportBusy, setReportBusy] = useState(false);
  const [reportPreviewHtml, setReportPreviewHtml] = useState<string | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);

  // Stage 5: Review & approval
  const [approvalDecision, setApprovalDecision] = useState<"APPROVED_BY_ENGINEER" | "REJECTED_BY_ENGINEER">(
    "APPROVED_BY_ENGINEER",
  );
  const [approvalRationale, setApprovalRationale] = useState("");
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalError, setApprovalError] = useState<string | null>(null);
  const [approvalSuccess, setApprovalSuccess] = useState<string | null>(null);

  const mutateModel = useCallback((updater: (prev: StructuralModelRequest) => StructuralModelRequest) => {
    setModel((prev) => updater(prev));
    setValidation(null);
    setValidationError(null);
    setAnalysisError(null);
  }, []);

  const refreshMetadata = useCallback(async () => {
    if (!revisionId) return;
    setLoadingMeta(true);
    setMetaError(null);
    try {
      const [engData, demoData, runData, elemData] = await Promise.all([
        structuralApi.getEngines(projectId, revisionId, token),
        structuralApi.getDemonstrations(projectId, revisionId, token),
        structuralApi.listRuns(projectId, revisionId, token),
        structuralApi.listRevisionElements(projectId, revisionId, token).catch(() => []),
      ]);
      setEngines(engData);
      setDemos(demoData);
      setRuns(runData);
      setBimElements(
        elemData.filter(
          (el) =>
            STRUCTURAL_CATEGORIES.has(el.ifc_class) ||
            STRUCTURAL_CATEGORIES.has(el.category.toUpperCase()),
        ),
      );
    } catch (err) {
      setMetaError(
        err instanceof StructuralApiError ? err.message : "Failed to load structural workspace metadata.",
      );
    } finally {
      setLoadingMeta(false);
    }
  }, [projectId, revisionId, token]);

  useEffect(() => {
    refreshMetadata();
  }, [refreshMetadata]);

  async function handleSelectRun(calcRunId: string) {
    setLoadingRun(true);
    setReportPreviewHtml(null);
    setReportError(null);
    setApprovalError(null);
    setApprovalSuccess(null);
    try {
      const run = await structuralApi.getCalcRun(projectId, calcRunId, token);
      setActiveRun(run);
      setCanvasMode("moment");
    } catch (err) {
      setAnalysisError(err instanceof Error ? err.message : "Failed to load calculation run.");
    } finally {
      setLoadingRun(false);
    }
  }

  function handleLoadDemo(demo: DemonstrationModelResponse) {
    setModel(structuredClone(demo.model));
    setValidation(null);
    setValidationError(null);
    setAnalysisError(null);
    setSelectedNodeId(null);
    setSelectedMemberId(null);
    setCanvasMode("model");
  }

  function handleResetEmpty() {
    setModel(createEmptyModel());
    setValidation(null);
    setValidationError(null);
    setAnalysisError(null);
    setSelectedNodeId(null);
    setSelectedMemberId(null);
    setCanvasMode("model");
  }

  async function handleValidate() {
    if (!revisionId) return;
    setValidating(true);
    setValidationError(null);
    try {
      const payload: StructuralModelRequest = {
        ...model,
        model_name: model.model_name.trim() || "Untitled Structural Model",
      };
      const rep = await structuralApi.validateModel(projectId, revisionId, payload, token);
      setValidation(rep);
    } catch (err) {
      setValidationError(
        err instanceof StructuralApiError
          ? `${err.code}: ${err.message}`
          : "Validation request failed.",
      );
    } finally {
      setValidating(false);
    }
  }

  async function handleRunAnalysis() {
    if (!revisionId) return;
    setAnalyzing(true);
    setAnalysisError(null);
    try {
      const env = await structuralApi.analyzeModel(projectId, revisionId, model, token);
      setActiveRun(env);
      setCanvasMode("moment");
      setStage("results");
      setReportPreviewHtml(null);
      await refreshMetadata();
      onDataUpdated?.();
    } catch (err) {
      if (err instanceof StructuralApiError) {
        setAnalysisError(`HTTP ${err.status} (${err.code}): ${err.message}`);
      } else {
        setAnalysisError("Structural analysis execution failed.");
      }
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleProbeStub(target: "opensees" | "code-design") {
    if (!revisionId) return;
    setProbeNotice(null);
    try {
      if (target === "opensees") {
        await structuralApi.probeOpenSees(projectId, revisionId, token);
      } else {
        await structuralApi.probeCodeDesign(projectId, revisionId, token);
      }
    } catch (err) {
      if (err instanceof StructuralApiError) {
        setProbeNotice(
          `Verified honest guard — HTTP ${err.status} (${err.code}): ${err.message}`,
        );
      }
    }
  }

  async function handleReport(format: "html" | "markdown" | "json", action: "preview" | "download") {
    if (!revisionId || !activeRun) return;
    setReportBusy(true);
    setReportError(null);
    try {
      const text = await structuralApi.fetchReportText(
        projectId,
        revisionId,
        activeRun.calc_run_id,
        format,
        token,
      );
      if (action === "preview" && format === "html") {
        setReportPreviewHtml(text);
        return;
      }
      const ext = format === "markdown" ? "md" : format;
      const mime =
        format === "html"
          ? "text/html"
          : format === "markdown"
            ? "text/markdown"
            : "application/json";
      downloadBlob(text, `structural-report-${activeRun.calc_run_id}.${ext}`, mime);
    } catch (err) {
      setReportError(err instanceof Error ? err.message : "Failed to generate report.");
    } finally {
      setReportBusy(false);
    }
  }

  async function handleSubmitApproval() {
    if (!activeRun) return;
    setApprovalBusy(true);
    setApprovalError(null);
    setApprovalSuccess(null);
    try {
      const record = await structuralApi.submitDecision(
        projectId,
        activeRun.calc_run_id,
        {
          decision: approvalDecision,
          reviewed_inputs_hash: activeRun.inputs_hash,
          rationale: approvalRationale.trim(),
        },
        token,
      );
      const updated = await structuralApi.getCalcRun(projectId, activeRun.calc_run_id, token);
      setActiveRun(updated);
      setApprovalRationale("");
      setApprovalSuccess(
        `Recorded ${record.decision} bound to inputs_hash ${record.reviewed_inputs_hash.slice(0, 12)}…`,
      );
      await refreshMetadata();
      onDataUpdated?.();
    } catch (err) {
      setApprovalError(
        err instanceof StructuralApiError
          ? `HTTP ${err.status} (${err.code}): ${err.message}`
          : "Failed to record approval decision.",
      );
    } finally {
      setApprovalBusy(false);
    }
  }

  // Active run parsed results
  const activeRunModel = useMemo(
    () => (activeRun ? reconstructModelFromEnvelope(activeRun) : null),
    [activeRun],
  );
  const memberResults = activeRun?.outputs.member_results?.value as
    | Record<string, MemberResult>
    | undefined;
  const nodeDisplacements = activeRun?.outputs.node_displacements?.value as
    | Record<string, NodeDisplacement>
    | undefined;
  const supportReactions = activeRun?.outputs.support_reactions?.value as
    | Record<string, SupportReaction>
    | undefined;
  const independentCheck = activeRun?.outputs.independent_check?.value as
    | IndependentCheckResult
    | undefined;
  const equilibrium = activeRun?.outputs.equilibrium?.value as
    | {
        sum_fx_residual_kn: number;
        sum_fy_residual_kn: number;
        sum_m_origin_residual_kn_m: number;
        passed: boolean;
      }
    | undefined;

  if (!revisionId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-8 text-center text-sm text-slate-400">
        Select or create a project revision to open the CivilAI Structural Engineering workspace.
      </div>
    );
  }

  const stages: Array<{ id: WorkflowStage; num: string; label: string; badge?: string }> = [
    { id: "model", num: "1", label: "Model Preparation" },
    {
      id: "validate",
      num: "2",
      label: "Input Validation",
      badge: validation ? (validation.is_valid ? "OK" : "ERR") : undefined,
    },
    { id: "engine", num: "3", label: "Analysis Engine" },
    {
      id: "results",
      num: "4",
      label: "Results & Report",
      badge: runs.length > 0 ? String(runs.length) : undefined,
    },
    { id: "approval", num: "5", label: "Review & Approval" },
  ];

  const isEngineerRole = userRole === "ENGINEER";

  return (
    <div className="space-y-4">
      {/* Persistent Engineering Honesty Banner */}
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-100">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div className="space-y-0.5">
          <p className="font-semibold">
            Analysis Only — No Design Code Compliance Claimed
          </p>
          <p className="text-amber-200/90">
            CivilAI does not invent loads, material properties, boundary conditions, or design-code
            requirements, and never claims a member passes structural design. A qualified licensed
            engineer must review the methodology and results before any real-world design use.
          </p>
        </div>
      </div>

      {/* Classification Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/50 px-4 py-2.5 text-[11px] text-slate-400">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-slate-300">Result Labels:</span>
          <ResultClassificationBadge classification="DEMONSTRATION" />
          <ResultClassificationBadge classification="CALCULATED" />
          <ResultClassificationBadge classification="INDEPENDENTLY_CHECKED" />
          <ResultClassificationBadge classification="ENGINEER_APPROVED" />
        </div>
        <button
          type="button"
          onClick={refreshMetadata}
          disabled={loadingMeta}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
        >
          <RefreshCw className={`h-3 w-3 ${loadingMeta ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {metaError && (
        <div className="rounded-lg border border-red-500/40 bg-red-950/40 px-3 py-2 text-xs text-red-200">
          {metaError}
        </div>
      )}

      {/* 5-Stage Separation Stepper */}
      <nav
        aria-label="Structural engineering workflow stages"
        className="grid grid-cols-2 gap-2 sm:grid-cols-5"
      >
        {stages.map((s) => {
          const active = stage === s.id;
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => setStage(s.id)}
              className={`flex items-center justify-between rounded-xl border px-3 py-2.5 text-left text-xs transition ${
                active
                  ? "border-cyan-500/70 bg-cyan-950/50 text-cyan-100"
                  : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-700 hover:bg-slate-900"
              }`}
            >
              <span className="flex items-center gap-2">
                <span
                  className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-bold ${
                    active ? "bg-cyan-500 text-slate-950" : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {s.num}
                </span>
                <span className="font-medium leading-tight">{s.label}</span>
              </span>
              {s.badge && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                    s.badge === "OK"
                      ? "bg-emerald-900/70 text-emerald-200"
                      : s.badge === "ERR"
                        ? "bg-red-900/70 text-red-200"
                        : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {s.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* ================================================================= */}
      {/* STAGE 1: STRUCTURAL MODEL PREPARATION                             */}
      {/* ================================================================= */}
      {stage === "model" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                1. Structural Model Preparation
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Enter explicit materials, sections, nodes, members, boundary conditions, and
                unfactored loads with units. No engineering inputs are auto-invented.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {demos.map((demo) => (
                <button
                  key={demo.id}
                  type="button"
                  onClick={() => handleLoadDemo(demo)}
                  className="rounded-lg border border-fuchsia-500/50 bg-fuchsia-950/40 px-2.5 py-1.5 text-[11px] font-medium text-fuchsia-200 hover:bg-fuchsia-900/50"
                >
                  Load Demo: {demo.id === "demo-simply-supported-beam" ? "SS Beam" : "Portal Frame"}
                </button>
              ))}
              <button
                type="button"
                onClick={handleResetEmpty}
                className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-700"
              >
                Clear Model
              </button>
            </div>
          </div>

          {model.is_synthetic_demo && (
            <div className="flex items-center gap-2 rounded-lg border border-fuchsia-500/40 bg-fuchsia-950/40 px-3 py-2 text-xs text-fuchsia-200">
              <ResultClassificationBadge classification="DEMONSTRATION" />
              <span>
                Scoped synthetic demonstration model loaded ({model.demo_label}). Do not use for
                real-world design or construction.
              </span>
            </div>
          )}

          {/* Model Metadata */}
          <div className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-400">
                Model Name *
              </label>
              <input
                type="text"
                value={model.model_name}
                placeholder="e.g., Grid B Frame — Level 1"
                onChange={(e) => mutateModel((p) => ({ ...p, model_name: e.target.value }))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-400">
                Reference Design Code Note (optional, informational only)
              </label>
              <input
                type="text"
                value={model.design_code_note ?? ""}
                placeholder="None selected — engineer to specify"
                onChange={(e) => mutateModel((p) => ({ ...p, design_code_note: e.target.value }))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <label className="flex items-center gap-2 self-end rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={model.verified_by_user}
                onChange={(e) =>
                  mutateModel((p) => ({ ...p, verified_by_user: e.target.checked }))
                }
              />
              I confirm entered inputs are user-supplied (not guessed)
            </label>
          </div>

          {/* Interactive 2D Model Canvas */}
          <StructuralCanvas
            model={model}
            mode="model"
            showModeTabs={false}
            selectedNodeId={selectedNodeId}
            selectedMemberId={selectedMemberId}
            onSelectNode={setSelectedNodeId}
            onSelectMember={setSelectedMemberId}
            isDemo={model.is_synthetic_demo}
          />

          {/* BIM Structural Elements from active revision */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-200">
              <Layers className="h-3.5 w-3.5 text-cyan-400" />
              Structural Elements from Active BIM Revision ({bimElements.length})
            </h3>
            {bimElements.length === 0 ? (
              <p className="text-xs text-slate-500">
                No structural IFC elements found in this revision. Generate or upload an IFC model
                in the BIM workspace to link physical elements to analytical members.
              </p>
            ) : (
              <div className="max-h-40 overflow-y-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-[11px]">
                  <thead className="sticky top-0 bg-slate-900 text-slate-400">
                    <tr>
                      <th className="px-2.5 py-1.5">Name</th>
                      <th className="px-2.5 py-1.5">IFC Class</th>
                      <th className="px-2.5 py-1.5">Storey</th>
                      <th className="px-2.5 py-1.5">Material</th>
                      <th className="px-2.5 py-1.5">GlobalId</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80 text-slate-300">
                    {bimElements.slice(0, 50).map((el) => (
                      <tr key={el.element_id}>
                        <td className="px-2.5 py-1.5">{el.name ?? "Unnamed"}</td>
                        <td className="px-2.5 py-1.5 font-mono text-cyan-300">{el.ifc_class}</td>
                        <td className="px-2.5 py-1.5">{el.storey_name ?? "—"}</td>
                        <td className="px-2.5 py-1.5">{el.material_name ?? "—"}</td>
                        <td className="px-2.5 py-1.5 font-mono text-slate-500">
                          {el.ifc_global_id ?? el.element_id.slice(0, 8)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Materials & Sections */}
          <div className="grid gap-4 lg:grid-cols-2">
            {/* Materials */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-200">
                  Material Properties ({model.materials.length})
                </h3>
                <button
                  type="button"
                  onClick={() =>
                    mutateModel((p) => ({
                      ...p,
                      materials: [
                        ...p.materials,
                        {
                          id: `MAT-${p.materials.length + 1}`,
                          name: "",
                          elastic_modulus_value: Number.NaN,
                          elastic_modulus_unit: "GPa",
                          source_note: "",
                        },
                      ],
                    }))
                  }
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  <Plus className="h-3 w-3" /> Add Material
                </button>
              </div>
              {model.materials.length === 0 ? (
                <p className="text-xs text-slate-500">No materials entered yet.</p>
              ) : (
                <div className="space-y-2">
                  {model.materials.map((mat, idx) => (
                    <div
                      key={idx}
                      className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-2 text-[11px]"
                    >
                      <input
                        className="col-span-3 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                        value={mat.id}
                        placeholder="ID"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            materials: p.materials.map((m, i) =>
                              i === idx ? { ...m, id: e.target.value } : m,
                            ),
                          }))
                        }
                      />
                      <input
                        className="col-span-3 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                        value={mat.name}
                        placeholder="Name"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            materials: p.materials.map((m, i) =>
                              i === idx ? { ...m, name: e.target.value } : m,
                            ),
                          }))
                        }
                      />
                      <input
                        type="number"
                        step="any"
                        className="col-span-3 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                        value={Number.isFinite(mat.elastic_modulus_value) ? mat.elastic_modulus_value : ""}
                        placeholder="E value"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            materials: p.materials.map((m, i) =>
                              i === idx
                                ? { ...m, elastic_modulus_value: Number(e.target.value) }
                                : m,
                            ),
                          }))
                        }
                      />
                      <input
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                        value={mat.elastic_modulus_unit}
                        placeholder="GPa"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            materials: p.materials.map((m, i) =>
                              i === idx ? { ...m, elastic_modulus_unit: e.target.value } : m,
                            ),
                          }))
                        }
                      />
                      <button
                        type="button"
                        aria-label={`Remove material ${mat.id}`}
                        onClick={() =>
                          mutateModel((p) => ({
                            ...p,
                            materials: p.materials.filter((_, i) => i !== idx),
                          }))
                        }
                        className="col-span-1 flex justify-center text-slate-500 hover:text-red-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Sections */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-200">
                  Section Properties ({model.sections.length})
                </h3>
                <button
                  type="button"
                  onClick={() =>
                    mutateModel((p) => ({
                      ...p,
                      sections: [
                        ...p.sections,
                        {
                          id: `SEC-${p.sections.length + 1}`,
                          name: "",
                          area_value: Number.NaN,
                          area_unit: "m**2",
                          inertia_value: Number.NaN,
                          inertia_unit: "m**4",
                        },
                      ],
                    }))
                  }
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  <Plus className="h-3 w-3" /> Add Section
                </button>
              </div>
              {model.sections.length === 0 ? (
                <p className="text-xs text-slate-500">No sections entered yet.</p>
              ) : (
                <div className="space-y-2">
                  {model.sections.map((sec, idx) => (
                    <div
                      key={idx}
                      className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-2 text-[11px]"
                    >
                      <div className="grid grid-cols-12 gap-1.5">
                        <input
                          className="col-span-4 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={sec.id}
                          placeholder="ID"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, id: e.target.value } : s,
                              ),
                            }))
                          }
                        />
                        <input
                          className="col-span-7 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={sec.name}
                          placeholder="Section name"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, name: e.target.value } : s,
                              ),
                            }))
                          }
                        />
                        <button
                          type="button"
                          aria-label={`Remove section ${sec.id}`}
                          onClick={() =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.filter((_, i) => i !== idx),
                            }))
                          }
                          className="col-span-1 flex items-center justify-center text-slate-500 hover:text-red-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="grid grid-cols-4 gap-1.5">
                        <input
                          type="number"
                          step="any"
                          className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={Number.isFinite(sec.area_value) ? sec.area_value : ""}
                          placeholder="A value"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, area_value: Number(e.target.value) } : s,
                              ),
                            }))
                          }
                        />
                        <input
                          className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={sec.area_unit}
                          placeholder="m**2"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, area_unit: e.target.value } : s,
                              ),
                            }))
                          }
                        />
                        <input
                          type="number"
                          step="any"
                          className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={Number.isFinite(sec.inertia_value) ? sec.inertia_value : ""}
                          placeholder="I value"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, inertia_value: Number(e.target.value) } : s,
                              ),
                            }))
                          }
                        />
                        <input
                          className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
                          value={sec.inertia_unit}
                          placeholder="m**4"
                          onChange={(e) =>
                            mutateModel((p) => ({
                              ...p,
                              sections: p.sections.map((s, i) =>
                                i === idx ? { ...s, inertia_unit: e.target.value } : s,
                              ),
                            }))
                          }
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Nodes & Boundary Conditions */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold text-slate-200">
                Nodes & Boundary Conditions ({model.nodes.length})
              </h3>
              <button
                type="button"
                onClick={() =>
                  mutateModel((p) => ({
                    ...p,
                    nodes: [
                      ...p.nodes,
                      {
                        id: `N${p.nodes.length + 1}`,
                        x_value: Number.NaN,
                        y_value: Number.NaN,
                        coord_unit: "m",
                        restraint_ux: false,
                        restraint_uy: false,
                        restraint_rz: false,
                      },
                    ],
                  }))
                }
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
              >
                <Plus className="h-3 w-3" /> Add Node
              </button>
            </div>
            {model.nodes.length === 0 ? (
              <p className="text-xs text-slate-500">No nodes entered yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="py-1 pr-2">Node ID</th>
                      <th className="py-1 pr-2">X</th>
                      <th className="py-1 pr-2">Y</th>
                      <th className="py-1 pr-2">Unit</th>
                      <th className="py-1 pr-2">Fix Ux</th>
                      <th className="py-1 pr-2">Fix Uy</th>
                      <th className="py-1 pr-2">Fix Rz</th>
                      <th className="py-1">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {model.nodes.map((node, idx) => (
                      <tr key={idx}>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={node.id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, id: e.target.value } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            type="number"
                            step="any"
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={Number.isFinite(node.x_value) ? node.x_value : ""}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, x_value: Number(e.target.value) } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            type="number"
                            step="any"
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={Number.isFinite(node.y_value) ? node.y_value : ""}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, y_value: Number(e.target.value) } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-16 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={node.coord_unit}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, coord_unit: e.target.value } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            type="checkbox"
                            checked={node.restraint_ux}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, restraint_ux: e.target.checked } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            type="checkbox"
                            checked={node.restraint_uy}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, restraint_uy: e.target.checked } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            type="checkbox"
                            checked={node.restraint_rz}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.map((n, i) =>
                                  i === idx ? { ...n, restraint_rz: e.target.checked } : n,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            aria-label={`Remove node ${node.id}`}
                            onClick={() =>
                              mutateModel((p) => ({
                                ...p,
                                nodes: p.nodes.filter((_, i) => i !== idx),
                              }))
                            }
                            className="text-slate-500 hover:text-red-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Members */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold text-slate-200">
                Frame Members ({model.members.length})
              </h3>
              <button
                type="button"
                onClick={() =>
                  mutateModel((p) => ({
                    ...p,
                    members: [
                      ...p.members,
                      {
                        id: `M${p.members.length + 1}`,
                        start_node_id: p.nodes[0]?.id ?? "",
                        end_node_id: p.nodes[1]?.id ?? "",
                        material_id: p.materials[0]?.id ?? "",
                        section_id: p.sections[0]?.id ?? "",
                      },
                    ],
                  }))
                }
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
              >
                <Plus className="h-3 w-3" /> Add Member
              </button>
            </div>
            {model.members.length === 0 ? (
              <p className="text-xs text-slate-500">No members entered yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="py-1 pr-2">Member ID</th>
                      <th className="py-1 pr-2">Start Node</th>
                      <th className="py-1 pr-2">End Node</th>
                      <th className="py-1 pr-2">Material</th>
                      <th className="py-1 pr-2">Section</th>
                      <th className="py-1 pr-2">Linked BIM Element</th>
                      <th className="py-1">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {model.members.map((mem, idx) => (
                      <tr key={idx}>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx ? { ...m, id: e.target.value } : m,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.start_node_id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx ? { ...m, start_node_id: e.target.value } : m,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.end_node_id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx ? { ...m, end_node_id: e.target.value } : m,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-28 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.material_id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx ? { ...m, material_id: e.target.value } : m,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <input
                            className="w-28 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.section_id}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx ? { ...m, section_id: e.target.value } : m,
                                ),
                              }))
                            }
                          />
                        </td>
                        <td className="py-1.5 pr-2">
                          <select
                            className="w-36 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                            value={mem.linked_element_id ?? ""}
                            onChange={(e) =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.map((m, i) =>
                                  i === idx
                                    ? { ...m, linked_element_id: e.target.value || null }
                                    : m,
                                ),
                              }))
                            }
                          >
                            <option value="">None</option>
                            {bimElements.map((el) => (
                              <option key={el.element_id} value={el.element_id}>
                                {el.name ?? el.ifc_class}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            aria-label={`Remove member ${mem.id}`}
                            onClick={() =>
                              mutateModel((p) => ({
                                ...p,
                                members: p.members.filter((_, i) => i !== idx),
                              }))
                            }
                            className="text-slate-500 hover:text-red-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Loads */}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-200">
                  Member Uniform Loads ({model.member_loads.length})
                </h3>
                <button
                  type="button"
                  onClick={() =>
                    mutateModel((p) => ({
                      ...p,
                      member_loads: [
                        ...p.member_loads,
                        {
                          id: `ML${p.member_loads.length + 1}`,
                          member_id: p.members[0]?.id ?? "",
                          w_value: Number.NaN,
                          load_unit: "kN/m",
                          direction: "GLOBAL_Y",
                          load_type: "OTHER",
                        },
                      ],
                    }))
                  }
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  <Plus className="h-3 w-3" /> Add UDL
                </button>
              </div>
              {model.member_loads.length === 0 ? (
                <p className="text-xs text-slate-500">No distributed loads entered.</p>
              ) : (
                <div className="space-y-2">
                  {model.member_loads.map((ml, idx) => (
                    <div
                      key={idx}
                      className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-2 text-[11px]"
                    >
                      <input
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={ml.member_id}
                        placeholder="Mem"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.map((l, i) =>
                              i === idx ? { ...l, member_id: e.target.value } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        type="number"
                        step="any"
                        className="col-span-3 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={Number.isFinite(ml.w_value) ? ml.w_value : ""}
                        placeholder="w (down -)"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.map((l, i) =>
                              i === idx ? { ...l, w_value: Number(e.target.value) } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={ml.load_unit}
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.map((l, i) =>
                              i === idx ? { ...l, load_unit: e.target.value } : l,
                            ),
                          }))
                        }
                      />
                      <select
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1 py-1 text-slate-100"
                        value={ml.direction}
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.map((l, i) =>
                              i === idx ? { ...l, direction: e.target.value as LoadDirection } : l,
                            ),
                          }))
                        }
                      >
                        <option value="GLOBAL_Y">GLOBAL_Y</option>
                        <option value="LOCAL_PERP">LOCAL_PERP</option>
                      </select>
                      <select
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1 py-1 text-slate-100"
                        value={ml.load_type}
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.map((l, i) =>
                              i === idx ? { ...l, load_type: e.target.value as LoadType } : l,
                            ),
                          }))
                        }
                      >
                        {["DEAD", "SDL", "LIVE", "WIND", "SEISMIC", "OTHER"].map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        aria-label={`Remove member load ${ml.id}`}
                        onClick={() =>
                          mutateModel((p) => ({
                            ...p,
                            member_loads: p.member_loads.filter((_, i) => i !== idx),
                          }))
                        }
                        className="col-span-1 flex justify-center text-slate-500 hover:text-red-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-200">
                  Nodal Point Loads ({model.nodal_loads.length})
                </h3>
                <button
                  type="button"
                  onClick={() =>
                    mutateModel((p) => ({
                      ...p,
                      nodal_loads: [
                        ...p.nodal_loads,
                        {
                          id: `NL${p.nodal_loads.length + 1}`,
                          node_id: p.nodes[0]?.id ?? "",
                          fx_value: 0,
                          fy_value: 0,
                          mz_value: 0,
                          force_unit: "kN",
                          moment_unit: "kN*m",
                          load_type: "OTHER",
                        },
                      ],
                    }))
                  }
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  <Plus className="h-3 w-3" /> Add Nodal Load
                </button>
              </div>
              {model.nodal_loads.length === 0 ? (
                <p className="text-xs text-slate-500">No nodal point loads entered.</p>
              ) : (
                <div className="space-y-2">
                  {model.nodal_loads.map((nl, idx) => (
                    <div
                      key={idx}
                      className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-2 text-[11px]"
                    >
                      <input
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={nl.node_id}
                        placeholder="Node"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.map((l, i) =>
                              i === idx ? { ...l, node_id: e.target.value } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        type="number"
                        step="any"
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={nl.fx_value}
                        placeholder="Fx"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.map((l, i) =>
                              i === idx ? { ...l, fx_value: Number(e.target.value) } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        type="number"
                        step="any"
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={nl.fy_value}
                        placeholder="Fy"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.map((l, i) =>
                              i === idx ? { ...l, fy_value: Number(e.target.value) } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        type="number"
                        step="any"
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={nl.mz_value}
                        placeholder="Mz"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.map((l, i) =>
                              i === idx ? { ...l, mz_value: Number(e.target.value) } : l,
                            ),
                          }))
                        }
                      />
                      <input
                        className="col-span-2 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-slate-100"
                        value={nl.force_unit}
                        placeholder="kN"
                        onChange={(e) =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.map((l, i) =>
                              i === idx ? { ...l, force_unit: e.target.value } : l,
                            ),
                          }))
                        }
                      />
                      <button
                        type="button"
                        aria-label={`Remove nodal load ${nl.id}`}
                        onClick={() =>
                          mutateModel((p) => ({
                            ...p,
                            nodal_loads: p.nodal_loads.filter((_, i) => i !== idx),
                          }))
                        }
                        className="col-span-2 flex justify-center text-slate-500 hover:text-red-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => setStage("validate")}
              className="rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500"
            >
              Proceed to Stage 2: Input Validation →
            </button>
          </div>
        </section>
      )}

      {/* ================================================================= */}
      {/* STAGE 2: INPUT VALIDATION                                         */}
      {/* ================================================================= */}
      {stage === "validate" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                2. Input Validation (Units, Completeness & Static Stability)
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Checks Pint physical dimensionality, cross-references, member lengths, DOF
                restraints, and Jacobi-scaled stiffness matrix conditioning.
              </p>
            </div>
            <button
              type="button"
              onClick={handleValidate}
              disabled={validating}
              className="inline-flex items-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-60"
            >
              {validating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <FileCheck2 className="h-3.5 w-3.5" />
              )}
              Validate Model Inputs
            </button>
          </div>

          {validationError && (
            <div className="rounded-lg border border-red-500/40 bg-red-950/40 px-3 py-2 text-xs text-red-200">
              {validationError}
            </div>
          )}

          {!validation ? (
            <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-xs text-slate-400">
              Run validation to inspect completeness, Pint unit compatibility, DOFs, and static stability.
            </div>
          ) : (
            <div className="space-y-4">
              <div
                className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-4 text-xs ${
                  validation.is_valid
                    ? "border-emerald-500/50 bg-emerald-950/30 text-emerald-200"
                    : "border-red-500/50 bg-red-950/30 text-red-200"
                }`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  {validation.is_valid ? (
                    <CheckCircle2 className="h-4 w-4" />
                  ) : (
                    <XCircle className="h-4 w-4" />
                  )}
                  {validation.is_valid
                    ? "Validation PASSED — Ready for Stage 3 Analysis Engine"
                    : `Validation FAILED — ${validation.errors.length} error(s) must be resolved`}
                </div>
                <div className="flex flex-wrap gap-3 text-[11px] opacity-90">
                  <span>Nodes: {validation.node_count}</span>
                  <span>Members: {validation.member_count}</span>
                  <span>Total DOFs: {validation.dof_count}</span>
                  <span>Free: {validation.free_dof_count}</span>
                  <span>Restrained: {validation.restrained_dof_count}</span>
                  {validation.stiffness_condition_number !== null && (
                    <span>Cond(K): {validation.stiffness_condition_number.toExponential(2)}</span>
                  )}
                </div>
              </div>

              {validation.errors.length > 0 && (
                <div className="rounded-xl border border-red-500/30 bg-slate-900/60 p-4">
                  <h3 className="mb-2 text-xs font-semibold text-red-300">Blocking Errors</h3>
                  <ul className="space-y-1.5 text-xs text-red-200">
                    {validation.errors.map((err, i) => (
                      <li key={i} className="rounded border border-red-500/20 bg-red-950/30 px-2.5 py-1.5">
                        <span className="font-mono font-semibold">{err.code}</span> ({err.field}):{" "}
                        {err.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {validation.warnings.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-slate-900/60 p-4">
                  <h3 className="mb-2 text-xs font-semibold text-amber-300">Warnings</h3>
                  <ul className="space-y-1.5 text-xs text-amber-200">
                    {validation.warnings.map((w, i) => (
                      <li key={i} className="rounded border border-amber-500/20 bg-amber-950/30 px-2.5 py-1.5">
                        <span className="font-mono font-semibold">{w.code}</span>: {w.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {validation.checks_passed.length > 0 && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <h3 className="mb-2 text-xs font-semibold text-emerald-300">Checks Passed</h3>
                  <ul className="space-y-1 text-xs text-slate-300">
                    {validation.checks_passed.map((msg, i) => (
                      <li key={i} className="flex items-center gap-2">
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        {msg}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {validation.ready_for_analysis && (
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setStage("engine")}
                    className="rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500"
                  >
                    Proceed to Stage 3: Analysis Engine →
                  </button>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* ================================================================= */}
      {/* STAGE 3: ANALYSIS ENGINE INTEGRATION                              */}
      {/* ================================================================= */}
      {stage === "engine" && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                3. Analysis Engine Integration
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Inspect live solver availability, runtime versions, and OpenSeesPy compatibility
                before executing the validated 2D Euler-Bernoulli DSM solver.
              </p>
            </div>
            <button
              type="button"
              onClick={handleRunAnalysis}
              disabled={analyzing || !validation?.ready_for_analysis}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {analyzing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              Run NumPy / SciPy 2D DSM Analysis
            </button>
          </div>

          {!validation?.ready_for_analysis && (
            <div className="flex items-center justify-between rounded-lg border border-amber-500/30 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
              <span>Complete Stage 2 Input Validation with zero errors before running analysis.</span>
              <button
                type="button"
                onClick={() => setStage("validate")}
                className="rounded border border-amber-500/50 px-2 py-1 text-[11px] hover:bg-amber-900/40"
              >
                Go to Validation
              </button>
            </div>
          )}

          {analysisError && (
            <div className="rounded-lg border border-red-500/40 bg-red-950/40 px-3 py-2 text-xs text-red-200">
              {analysisError}
            </div>
          )}

          {/* Active Engines */}
          <div className="grid gap-4 md:grid-cols-2">
            {engines?.active_engines.map((eng) => (
              <div
                key={eng.id}
                className="rounded-xl border border-emerald-500/30 bg-slate-900/60 p-4 text-xs"
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-semibold text-emerald-300">
                    <Cpu className="h-4 w-4" /> {eng.name}
                  </span>
                  <span className="rounded-full border border-emerald-500/50 bg-emerald-950/70 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
                    {eng.status}
                  </span>
                </div>
                <p className="mb-2 font-mono text-[10px] text-slate-400">{eng.software_engine}</p>
                <ul className="space-y-1 text-[11px] text-slate-300">
                  {eng.capabilities.map((c) => (
                    <li key={c}>• {c}</li>
                  ))}
                </ul>
                <p className="mt-2 border-t border-slate-800 pt-2 text-[11px] text-amber-200/80">
                  Limits: {eng.limitations.join(" | ")}
                </p>
              </div>
            ))}
          </div>

          {/* OpenSeesPy & Code Design Honest Status */}
          {engines && (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-semibold text-slate-200">OpenSeesPy FEA Integration</span>
                  <span className="rounded-full border border-rose-500/50 bg-rose-950/60 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                    {engines.openseespy.status}
                  </span>
                </div>
                <p className="text-[11px] text-slate-400">{engines.openseespy.reason}</p>
                <p className="mt-2 text-[11px] text-cyan-300/90">
                  {engines.openseespy.recommended_integration}
                </p>
                <button
                  type="button"
                  onClick={() => handleProbeStub("opensees")}
                  className="mt-3 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  Verify Honest 501 Guard (/opensees/analyze)
                </button>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-semibold text-slate-200">Design Code Capacity Checks</span>
                  <span className="rounded-full border border-rose-500/50 bg-rose-950/60 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                    {engines.code_design.status}
                  </span>
                </div>
                <p className="text-[11px] text-slate-400">{engines.code_design.reason}</p>
                <button
                  type="button"
                  onClick={() => handleProbeStub("code-design")}
                  className="mt-3 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  Verify Honest 501 Guard (/code-design)
                </button>
              </div>
            </div>
          )}

          {probeNotice && (
            <div className="flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-950/40 px-3 py-2 text-xs text-sky-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              {probeNotice}
            </div>
          )}
        </section>
      )}

      {/* ================================================================= */}
      {/* STAGE 4: CALCULATION RESULTS & REPORT                             */}
      {/* ================================================================= */}
      {stage === "results" && (
        <section className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <h2 className="mb-2 text-sm font-semibold text-slate-100">
              4. Stored Calculation Runs & Results
            </h2>
            {runs.length === 0 ? (
              <p className="text-xs text-slate-500">
                No structural calculation runs stored for this revision yet. Complete Stages 1–3 to run analysis.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="py-1.5 pr-3">Model / Method</th>
                      <th className="py-1.5 pr-3">Classification</th>
                      <th className="py-1.5 pr-3">Status</th>
                      <th className="py-1.5 pr-3">Engine</th>
                      <th className="py-1.5 pr-3">Executed</th>
                      <th className="py-1.5">Inspect</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80 text-slate-200">
                    {runs.map((r) => (
                      <tr
                        key={r.calc_run_id}
                        className={
                          activeRun?.calc_run_id === r.calc_run_id ? "bg-cyan-950/30" : ""
                        }
                      >
                        <td className="py-2 pr-3">
                          <div className="font-medium">{r.model_name ?? r.method_name}</div>
                          <div className="font-mono text-[10px] text-slate-500">
                            {r.method_name} v{r.method_version}
                          </div>
                        </td>
                        <td className="py-2 pr-3">
                          <ResultClassificationBadge classification={r.result_classification} />
                        </td>
                        <td className="py-2 pr-3">
                          <ValidationStatusBadge status={r.validation_status} />
                        </td>
                        <td className="py-2 pr-3 font-mono text-[10px] text-slate-400">
                          {r.software_engine}
                        </td>
                        <td className="py-2 pr-3 text-slate-400">
                          {new Date(r.executed_at).toLocaleString()}
                        </td>
                        <td className="py-2">
                          <button
                            type="button"
                            onClick={() => handleSelectRun(r.calc_run_id)}
                            className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] hover:bg-slate-700"
                          >
                            Open
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {loadingRun && (
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading calculation run…
            </div>
          )}

          {activeRun && (
            <div className="space-y-4">
              {/* Active run summary & classification header */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <ResultClassificationBadge classification={classifyEnvelope(activeRun)} />
                      <ValidationStatusBadge status={activeRun.validation_status} />
                      {activeRun.is_synthetic_demo && (
                        <span className="rounded border border-fuchsia-500/50 bg-fuchsia-950/60 px-2 py-0.5 text-[10px] font-bold text-fuchsia-200">
                          SYNTHETIC DEMO
                        </span>
                      )}
                    </div>
                    <p className="text-sm font-semibold text-slate-100">
                      {String(activeRun.inputs.model_name?.value ?? activeRun.method_name)}
                    </p>
                    <p className="font-mono text-[10px] text-slate-400">
                      Engine: {activeRun.software_engine} | Hash: {activeRun.inputs_hash}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={reportBusy}
                      onClick={() => handleReport("html", "preview")}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/50 bg-cyan-950/50 px-3 py-1.5 text-[11px] font-medium text-cyan-200 hover:bg-cyan-900/60"
                    >
                      <FileText className="h-3.5 w-3.5" /> Preview HTML Report
                    </button>
                    <button
                      type="button"
                      disabled={reportBusy}
                      onClick={() => handleReport("markdown", "download")}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-[11px] text-slate-200 hover:bg-slate-700"
                    >
                      <Download className="h-3.5 w-3.5" /> Markdown
                    </button>
                    <button
                      type="button"
                      disabled={reportBusy}
                      onClick={() => handleReport("json", "download")}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-[11px] text-slate-200 hover:bg-slate-700"
                    >
                      <Download className="h-3.5 w-3.5" /> JSON
                    </button>
                  </div>
                </div>
                {reportError && (
                  <p className="mt-2 text-xs text-red-300">{reportError}</p>
                )}
              </div>

              {/* Interactive Results Canvas */}
              {activeRunModel && memberResults && (
                <StructuralCanvas
                  model={activeRunModel}
                  mode={canvasMode}
                  onModeChange={setCanvasMode}
                  memberResults={memberResults}
                  nodeDisplacements={nodeDisplacements}
                  selectedNodeId={selectedNodeId}
                  selectedMemberId={selectedMemberId}
                  onSelectNode={setSelectedNodeId}
                  onSelectMember={setSelectedMemberId}
                  isDemo={activeRun.is_synthetic_demo}
                />
              )}

              {/* Equilibrium Verification */}
              {equilibrium && (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-4 text-xs text-emerald-200">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">
                      Global Static Equilibrium Check: {equilibrium.passed ? "PASSED" : "FAILED"}
                    </span>
                    <span className="font-mono text-[11px]">
                      ΣFx = {fmt(equilibrium.sum_fx_residual_kn, 6)} kN | ΣFy ={" "}
                      {fmt(equilibrium.sum_fy_residual_kn, 6)} kN | ΣM₀ ={" "}
                      {fmt(equilibrium.sum_m_origin_residual_kn_m, 6)} kN·m
                    </span>
                  </div>
                </div>
              )}

              {/* Independent Analytical Cross-Check */}
              {independentCheck && (
                <div className="rounded-xl border border-teal-500/40 bg-slate-900/60 p-4 text-xs">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-teal-300">
                      Independent Closed-Form Cross-Check: {independentCheck.case_name}
                    </span>
                    <span className="rounded border border-teal-500/50 bg-teal-950/60 px-2 py-0.5 text-[10px] font-bold text-teal-200">
                      {independentCheck.passed ? "PASSED" : "FAILED"} (max err:{" "}
                      {independentCheck.max_relative_error_pct.toExponential(2)}%)
                    </span>
                  </div>
                  <p className="mb-2 text-[11px] text-slate-400">
                    {independentCheck.reference_source}
                  </p>
                  <table className="w-full text-left text-[11px]">
                    <thead className="text-slate-400">
                      <tr>
                        <th className="py-1">Metric</th>
                        <th className="py-1 text-right">Closed-Form Ref</th>
                        <th className="py-1 text-right">NumPy/SciPy DSM</th>
                        <th className="py-1 text-right">Rel. Error (%)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/80 font-mono text-slate-200">
                      {independentCheck.comparisons.map((c) => (
                        <tr key={c.metric}>
                          <td className="py-1 font-sans">{c.metric}</td>
                          <td className="py-1 text-right">{fmt(c.reference_value, 4)}</td>
                          <td className="py-1 text-right">{fmt(c.dsm_value, 4)}</td>
                          <td className="py-1 text-right">{c.relative_error_pct.toExponential(2)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Support Reactions & Nodal Displacements */}
              {(supportReactions || nodeDisplacements) && (
                <div className="grid gap-4 lg:grid-cols-2">
                  {supportReactions && (
                    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                      <h3 className="mb-2 font-semibold text-slate-200">Support Reactions</h3>
                      <table className="w-full text-left text-[11px]">
                        <thead className="text-slate-400">
                          <tr>
                            <th className="py-1">Node</th>
                            <th className="py-1 text-right">Rx (kN)</th>
                            <th className="py-1 text-right">Ry (kN)</th>
                            <th className="py-1 text-right">Rmz (kN·m)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/80 font-mono text-slate-200">
                          {Object.entries(supportReactions).map(([nid, r]) => (
                            <tr key={nid}>
                              <td className="py-1">{nid}</td>
                              <td className="py-1 text-right">{fmt(r.rx_kn)}</td>
                              <td className="py-1 text-right">{fmt(r.ry_kn)}</td>
                              <td className="py-1 text-right">{fmt(r.rmz_kn_m)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {nodeDisplacements && (
                    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                      <h3 className="mb-2 font-semibold text-slate-200">Nodal Displacements</h3>
                      <table className="w-full text-left text-[11px]">
                        <thead className="text-slate-400">
                          <tr>
                            <th className="py-1">Node</th>
                            <th className="py-1 text-right">ux (mm)</th>
                            <th className="py-1 text-right">uy (mm)</th>
                            <th className="py-1 text-right">rz (mrad)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/80 font-mono text-slate-200">
                          {Object.entries(nodeDisplacements).map(([nid, d]) => (
                            <tr key={nid}>
                              <td className="py-1">{nid}</td>
                              <td className="py-1 text-right">{fmt(d.ux_mm)}</td>
                              <td className="py-1 text-right">{fmt(d.uy_mm)}</td>
                              <td className="py-1 text-right">{fmt(d.rz_mrad)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}

              {/* Member Results */}
              {memberResults && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                  <h3 className="mb-2 font-semibold text-slate-200">Member Summary Forces</h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-[11px]">
                      <thead className="text-slate-400">
                        <tr>
                          <th className="py-1 pr-2">Member</th>
                          <th className="py-1 pr-2 text-right">L (m)</th>
                          <th className="py-1 pr-2 text-right">Max |N| (kN)</th>
                          <th className="py-1 pr-2 text-right">Max |V| (kN)</th>
                          <th className="py-1 pr-2 text-right">Max +M (kN·m)</th>
                          <th className="py-1 pr-2 text-right">Min -M (kN·m)</th>
                          <th className="py-1 text-right">Mid Defl (mm)</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/80 font-mono text-slate-200">
                        {Object.entries(memberResults).map(([mid, m]) => (
                          <tr key={mid}>
                            <td className="py-1 pr-2">{mid}</td>
                            <td className="py-1 pr-2 text-right">{fmt(m.length_m)}</td>
                            <td className="py-1 pr-2 text-right">{fmt(m.max_abs_axial_kn)}</td>
                            <td className="py-1 pr-2 text-right">{fmt(m.max_abs_shear_kn)}</td>
                            <td className="py-1 pr-2 text-right">{fmt(m.max_positive_moment_kn_m)}</td>
                            <td className="py-1 pr-2 text-right">{fmt(m.min_negative_moment_kn_m)}</td>
                            <td className="py-1 text-right">{fmt(m.midspan_deflection_mm)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Assumptions, Limitations, Warnings */}
              <div className="grid gap-4 md:grid-cols-3">
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-[11px]">
                  <h4 className="mb-1.5 font-semibold text-slate-200">Assumptions</h4>
                  <ul className="space-y-1 text-slate-400">
                    {activeRun.assumptions.map((a, i) => (
                      <li key={i}>• {a}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-[11px]">
                  <h4 className="mb-1.5 font-semibold text-slate-200">Limitations</h4>
                  <ul className="space-y-1 text-slate-400">
                    {activeRun.limitations.map((l, i) => (
                      <li key={i}>• {l}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-3 text-[11px]">
                  <h4 className="mb-1.5 font-semibold text-amber-200">Warnings</h4>
                  <ul className="space-y-1 text-amber-100/90">
                    {activeRun.warnings.map((w, i) => (
                      <li key={i}>
                        <strong className="font-mono">{w.code}:</strong> {w.message}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              {/* Inline Sandboxed HTML Report Preview */}
              {reportPreviewHtml && (
                <div className="rounded-xl border border-slate-700 bg-slate-900 p-3">
                  <div className="mb-2 flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-200">Calculation Report Preview</span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          downloadBlob(
                            reportPreviewHtml,
                            `structural-report-${activeRun.calc_run_id}.html`,
                            "text/html",
                          )
                        }
                        className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                      >
                        Download HTML
                      </button>
                      <button
                        type="button"
                        onClick={() => setReportPreviewHtml(null)}
                        className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
                      >
                        Close
                      </button>
                    </div>
                  </div>
                  <iframe
                    title="Structural calculation report preview"
                    sandbox=""
                    srcDoc={reportPreviewHtml}
                    className="h-[440px] w-full rounded-lg border border-slate-700 bg-white"
                  />
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* ================================================================= */}
      {/* STAGE 5: ENGINEERING REVIEW & APPROVAL                            */}
      {/* ================================================================= */}
      {stage === "approval" && (
        <section className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              5. Engineering Review & Approval Gate
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Safety-critical structural calculations can only be approved or rejected by an account
              holding the <code className="text-slate-200">ENGINEER</code> role, cryptographically
              bound to the exact SHA-256 <code className="text-slate-200">inputs_hash</code>.
            </p>
          </div>

          {!activeRun ? (
            <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-xs text-slate-400">
              Select a stored calculation run in Stage 4 before submitting an engineering review decision.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <ResultClassificationBadge classification={classifyEnvelope(activeRun)} />
                  <ValidationStatusBadge status={activeRun.validation_status} />
                </div>
                <p className="mt-2 font-semibold text-slate-100">
                  {String(activeRun.inputs.model_name?.value ?? activeRun.method_name)}
                </p>
                <p className="mt-1 font-mono text-[11px] text-slate-400">
                  Calc Run ID: {activeRun.calc_run_id}
                </p>
                <p className="font-mono text-[11px] text-slate-400">
                  SHA-256 inputs_hash: {activeRun.inputs_hash}
                </p>
              </div>

              {!isEngineerRole && (
                <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
                  Your active role is <strong>{userRole ?? "UNKNOWN"}</strong>. Only a licensed{" "}
                  <strong>ENGINEER</strong> role may approve or reject safety-critical structural
                  calculation runs (enforced server-side with HTTP 403).
                </div>
              )}

              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <h3 className="mb-3 font-semibold text-slate-200">Submit Review Decision</h3>
                <div className="space-y-3">
                  <div className="flex gap-4">
                    <label className="flex items-center gap-2 text-slate-200">
                      <input
                        type="radio"
                        name="decision"
                        checked={approvalDecision === "APPROVED_BY_ENGINEER"}
                        onChange={() => setApprovalDecision("APPROVED_BY_ENGINEER")}
                      />
                      Approve Calculation Run
                    </label>
                    <label className="flex items-center gap-2 text-slate-200">
                      <input
                        type="radio"
                        name="decision"
                        checked={approvalDecision === "REJECTED_BY_ENGINEER"}
                        onChange={() => setApprovalDecision("REJECTED_BY_ENGINEER")}
                      />
                      Reject Calculation Run
                    </label>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">
                      Engineering Review Rationale (required, minimum 5 characters)
                    </label>
                    <textarea
                      rows={3}
                      value={approvalRationale}
                      onChange={(e) => setApprovalRationale(e.target.value)}
                      placeholder="Document independent checks, boundary condition review, load verification, and any required follow-up..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={
                      approvalBusy || !isEngineerRole || approvalRationale.trim().length < 5
                    }
                    onClick={handleSubmitApproval}
                    className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {approvalBusy ? "Recording…" : "Record Append-Only Decision"}
                  </button>
                  {approvalError && <p className="text-xs text-red-300">{approvalError}</p>}
                  {approvalSuccess && <p className="text-xs text-emerald-300">{approvalSuccess}</p>}
                </div>
              </div>

              {/* Approval history */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
                <h3 className="mb-2 font-semibold text-slate-200">Append-Only Approval History</h3>
                {!activeRun.approvals || activeRun.approvals.length === 0 ? (
                  <p className="text-slate-500">No decisions recorded yet.</p>
                ) : (
                  <ul className="space-y-2">
                    {activeRun.approvals.map((ap) => (
                      <li
                        key={ap.id}
                        className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px]"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-slate-100">{ap.decision}</span>
                          <span className="text-slate-400">
                            {new Date(ap.decided_at).toLocaleString()}
                          </span>
                        </div>
                        <p className="text-slate-400">
                          Reviewer: {ap.reviewer_role} | License:{" "}
                          {ap.license_ref_snapshot ?? "Not recorded"} | Hash:{" "}
                          <span className="font-mono">{ap.reviewed_inputs_hash.slice(0, 16)}…</span>
                        </p>
                        <p className="mt-1 text-slate-200">{ap.rationale}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
