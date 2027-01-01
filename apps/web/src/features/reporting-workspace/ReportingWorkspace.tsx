import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  ShieldAlert,
} from "lucide-react";
import { reportingApi, ReportingApiError } from "./api";
import type { ReportFormat, ReportSnapshot, ReportType } from "./types";

interface ReportingWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  userRole?: string | null;
  onDataUpdated?: () => void;
}

const FORMAT_LABELS: Record<ReportFormat, string> = {
  pdf: "PDF (ReportLab)",
  xlsx: "Excel (XLSX)",
  csv: "CSV",
  json: "JSON",
  html: "Printable HTML",
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function ReportingWorkspace({
  projectId,
  revisionId,
  token,
  userRole,
  onDataUpdated,
}: ReportingWorkspaceProps) {
  const queryClient = useQueryClient();
  const [selectedType, setSelectedType] = useState<ReportType>("PROJECT_OVERVIEW");
  const [selectedFormat, setSelectedFormat] = useState<ReportFormat>("pdf");
  const [notes, setNotes] = useState("");
  const [filterByRevision, setFilterByRevision] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const isViewer = userRole === "VIEWER";

  const catalogQ = useQuery({
    queryKey: ["reporting-catalog", projectId],
    queryFn: () => reportingApi.getCatalog(projectId, token),
    enabled: Boolean(projectId && token),
  });

  const reportsQ = useQuery({
    queryKey: ["reporting-list", projectId, filterByRevision ? revisionId : "all"],
    queryFn: () =>
      reportingApi.listReports(projectId, token, filterByRevision ? revisionId : null),
    enabled: Boolean(projectId && token),
  });

  const generateMut = useMutation({
    mutationFn: async (autoDownload: boolean) => {
      if (!revisionId) {
        throw new Error("Select a project revision before generating a report.");
      }
      const created = await reportingApi.generateReport(
        projectId,
        revisionId,
        {
          report_type: selectedType,
          format: selectedFormat,
          notes: notes.trim() || null,
        },
        token,
      );
      if (autoDownload) {
        const dl = await reportingApi.downloadReport(projectId, created.id, created.filename, token);
        triggerBlobDownload(dl.blob, dl.filename);
      }
      return { created, autoDownload };
    },
    onSuccess: ({ created, autoDownload }) => {
      setNotes("");
      queryClient.invalidateQueries({ queryKey: ["reporting-list", projectId] });
      onDataUpdated?.();
      setFeedback({
        kind: "ok",
        text: `${created.title} (${created.format.toUpperCase()}) generated${
          autoDownload ? " and downloaded" : ""
        }. SHA-256: ${created.sha256.slice(0, 16)}…`,
      });
    },
    onError: (err) => {
      const msg =
        err instanceof ReportingApiError || err instanceof Error
          ? err.message
          : "Failed to generate report.";
      setFeedback({ kind: "err", text: msg });
    },
  });

  async function handleDownload(rep: ReportSnapshot) {
    setDownloadingId(rep.id);
    setFeedback(null);
    try {
      const dl = await reportingApi.downloadReport(projectId, rep.id, rep.filename, token);
      triggerBlobDownload(dl.blob, dl.filename);
      setFeedback({
        kind: "ok",
        text: `Downloaded ${dl.filename} (${formatBytes(rep.size_bytes)}).`,
      });
    } catch (err) {
      const msg =
        err instanceof ReportingApiError || err instanceof Error
          ? err.message
          : "Download failed.";
      setFeedback({ kind: "err", text: msg });
    } finally {
      setDownloadingId(null);
    }
  }

  const catalog = catalogQ.data ?? [];
  const selectedItem = catalog.find((c) => c.report_type === selectedType);
  const reports = reportsQ.data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-950/30 p-4 text-xs text-amber-200">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>Reporting Honesty Policy:</strong> Every exported report includes project metadata,
          UTC report date, model revision, data sources, units, calculation methods, validation
          status, missing information, and review status. Demonstration data is permanently
          watermarked on every PDF page, and no calculation is reported as approved unless a
          verified authorized <code>ENGINEER</code> approval record exists.
        </span>
      </div>

      {feedback && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
            feedback.kind === "ok"
              ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-200"
              : "border-rose-500/40 bg-rose-950/40 text-rose-200"
          }`}
        >
          {feedback.kind === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Report Catalog & Generator */}
      <section className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">
              1. Select Report Type ({catalog.length || 10})
            </h2>
            {catalogQ.isLoading && (
              <span className="flex items-center gap-1 text-xs text-slate-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading catalog…
              </span>
            )}
          </div>

          <div className="grid gap-2.5 sm:grid-cols-2">
            {catalog.map((item) => {
              const active = item.report_type === selectedType;
              return (
                <button
                  key={item.report_type}
                  type="button"
                  onClick={() => setSelectedType(item.report_type)}
                  className={`rounded-xl border p-3.5 text-left transition ${
                    active
                      ? "border-cyan-500 bg-cyan-950/30 ring-1 ring-cyan-500/40"
                      : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-100">
                      {item.number}. {item.title}
                    </span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">
                      {item.primary_module}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">
                    {item.description}
                  </p>
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
          <h2 className="text-sm font-semibold text-slate-100">2. Export Settings</h2>

          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
            <div className="text-slate-400">Selected report</div>
            <div className="mt-0.5 font-medium text-slate-100">
              {selectedItem?.title ?? selectedType}
            </div>
            {selectedItem && (
              <div className="mt-1 text-[11px] text-slate-500">
                PDF orientation: {selectedItem.landscape_pdf ? "Landscape A4" : "Portrait A4"}
              </div>
            )}
          </div>

          <label className="block space-y-1.5 text-xs">
            <span className="text-slate-300">Export Format</span>
            <select
              aria-label="Export format"
              value={selectedFormat}
              onChange={(e) => setSelectedFormat(e.target.value as ReportFormat)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100"
            >
              {(selectedItem?.supported_formats ?? ["pdf", "xlsx", "csv", "json", "html"]).map(
                (fmt) => (
                  <option key={fmt} value={fmt}>
                    {FORMAT_LABELS[fmt as ReportFormat] ?? fmt.toUpperCase()}
                  </option>
                ),
              )}
            </select>
          </label>

          <label className="block space-y-1.5 text-xs">
            <span className="text-slate-300">Optional Cover Notes</span>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              rows={3}
              maxLength={1000}
              placeholder="Optional context included on the report cover..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100 placeholder:text-slate-500"
            />
          </label>

          <div className="flex flex-col gap-2">
            <button
              type="button"
              disabled={!revisionId || isViewer || generateMut.isPending}
              onClick={() => generateMut.mutate(true)}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-600 px-3 py-2 text-xs font-medium text-white hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {generateMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              Generate &amp; Download Report
            </button>
            <button
              type="button"
              disabled={!revisionId || isViewer || generateMut.isPending}
              onClick={() => generateMut.mutate(false)}
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <FileText className="h-3.5 w-3.5" />
              Save Snapshot Only
            </button>
          </div>

          {isViewer && (
            <p className="text-[11px] text-amber-300">
              VIEWER accounts can download existing report snapshots but cannot generate new ones.
            </p>
          )}
        </div>
      </section>

      {/* Generated Report Snapshots Table */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Generated Report Snapshots ({reports.length})
            </h2>
            <p className="text-xs text-slate-400">
              Immutable stored artifacts with SHA-256 checksums and explicit demo/approval flags.
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={filterByRevision}
              onChange={(e) => setFilterByRevision(e.target.checked)}
              className="rounded border-slate-600 bg-slate-950"
            />
            Selected revision only
          </label>
        </div>

        {reportsQ.isLoading ? (
          <div className="flex items-center gap-2 py-6 text-xs text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading generated reports…
          </div>
        ) : reports.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/40 p-6 text-center text-xs text-slate-400">
            No report snapshots generated yet. Select a report type above to generate your first export.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Report</th>
                  <th className="py-2 pr-3">Rev</th>
                  <th className="py-2 pr-3">Format</th>
                  <th className="py-2 pr-3">Flags</th>
                  <th className="py-2 pr-3">Size / SHA-256</th>
                  <th className="py-2 pr-3">Generated</th>
                  <th className="py-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {reports.map((rep) => (
                  <tr key={rep.id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-2 font-medium text-slate-100">
                        {rep.format === "xlsx" || rep.format === "csv" ? (
                          <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <FileText className="h-3.5 w-3.5 text-cyan-400" />
                        )}
                        {rep.title}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">{rep.filename}</div>
                    </td>
                    <td className="py-2.5 pr-3 text-slate-300">
                      {rep.rev_number !== null ? `Rev ${rep.rev_number}` : "—"}
                    </td>
                    <td className="py-2.5 pr-3">
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-medium uppercase text-slate-200">
                        {rep.format}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3">
                      <div className="flex flex-wrap gap-1">
                        {rep.is_synthetic_demo && (
                          <span className="rounded border border-amber-500/40 bg-amber-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                            DEMO DATA
                          </span>
                        )}
                        {rep.contains_unapproved_safety_critical && (
                          <span className="rounded border border-rose-500/40 bg-rose-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-rose-200">
                            UNAPPROVED SC
                          </span>
                        )}
                        {!rep.is_synthetic_demo && !rep.contains_unapproved_safety_critical && (
                          <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-400">
                            Standard
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-[11px] text-slate-400">
                      <div>{formatBytes(rep.size_bytes)}</div>
                      <div className="font-mono text-slate-500">{rep.sha256.slice(0, 12)}…</div>
                    </td>
                    <td className="py-2.5 pr-3 text-[11px] text-slate-400">
                      {new Date(rep.generated_at).toLocaleString()}
                    </td>
                    <td className="py-2.5 text-right">
                      <button
                        type="button"
                        disabled={downloadingId === rep.id}
                        onClick={() => handleDownload(rep)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-[11px] font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
                      >
                        {downloadingId === rep.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Download className="h-3 w-3" />
                        )}
                        Download
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
