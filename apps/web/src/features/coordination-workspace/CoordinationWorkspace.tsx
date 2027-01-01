import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  Bell,
  CheckCircle2,
  GitCompareArrows,
  History,
  Link2,
  Loader2,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { coordinationApi } from "./api";
import type { CoordinationWorkspaceProps } from "./types";

type Tab = "impact" | "notifications" | "history" | "issues";

function statusPill(status: string) {
  if (status === "REQUIRED" || status === "REVIEW_REQUIRED" || status === "STALE_SUPERSEDED" || status === "ORPHANED_BY_REVISION") {
    return "border-amber-500/50 bg-amber-950/60 text-amber-200";
  }
  if (status === "MODIFIED" || status === "IN_REVIEW") {
    return "border-sky-500/50 bg-sky-950/60 text-sky-200";
  }
  if (status === "REMOVED" || status === "CRITICAL") {
    return "border-rose-500/50 bg-rose-950/60 text-rose-200";
  }
  if (status === "ADDED" || status === "ACKNOWLEDGED" || status === "RESOLVED" || status === "NOT_REQUIRED") {
    return "border-emerald-500/50 bg-emerald-950/60 text-emerald-200";
  }
  return "border-slate-600 bg-slate-800 text-slate-200";
}

export function CoordinationWorkspace({
  projectId,
  revisionId,
  token,
  onDataUpdated,
}: CoordinationWorkspaceProps) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("impact");
  const [selectedElementId, setSelectedElementId] = useState<string | null>(null);

  const reportQ = useQuery({
    queryKey: ["coord-impact", projectId, revisionId],
    queryFn: () => coordinationApi.getImpactReport(token, projectId, revisionId!),
    enabled: Boolean(token && projectId && revisionId),
  });

  const notifQ = useQuery({
    queryKey: ["coord-notifications", projectId],
    queryFn: () => coordinationApi.listNotifications(token, projectId),
    enabled: Boolean(token && projectId),
  });

  const historyQ = useQuery({
    queryKey: ["coord-history", projectId],
    queryFn: () => coordinationApi.listChangeHistory(token, projectId),
    enabled: Boolean(token && projectId && tab === "history"),
  });

  const issuesQ = useQuery({
    queryKey: ["coord-issues", projectId],
    queryFn: () => coordinationApi.listIssues(token, projectId),
    enabled: Boolean(token && projectId && tab === "issues"),
  });

  const traceQ = useQuery({
    queryKey: ["coord-trace", projectId, selectedElementId],
    queryFn: () => coordinationApi.getElementTraceability(token, projectId, selectedElementId!),
    enabled: Boolean(token && projectId && selectedElementId),
  });

  const analyzeMut = useMutation({
    mutationFn: () => coordinationApi.analyzeImpact(token, projectId, revisionId!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["coord-impact", projectId, revisionId] });
      queryClient.invalidateQueries({ queryKey: ["coord-notifications", projectId] });
      queryClient.invalidateQueries({ queryKey: ["coord-history", projectId] });
      queryClient.invalidateQueries({ queryKey: ["coord-issues", projectId] });
      onDataUpdated?.();
    },
  });

  const ackMut = useMutation({
    mutationFn: (impactId: string) =>
      coordinationApi.acknowledgeImpact(token, projectId, impactId, "ACKNOWLEDGED"),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["coord-impact", projectId, revisionId] });
      queryClient.invalidateQueries({ queryKey: ["coord-notifications", projectId] });
      onDataUpdated?.();
    },
  });

  const unreadCount = (notifQ.data ?? []).filter((n) => !n.is_read).length;
  const report = reportQ.data;

  if (!revisionId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-sm text-slate-400">
        Select a revision to inspect cross-module change impacts and element traceability.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/40 p-3.5 text-xs text-amber-200">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>No Silent Recalculation or Approval:</strong> When BIM elements change across revisions,
          affected downstream quantities, costs, structural calculations, and schedule links are marked{" "}
          <strong>STALE_SUPERSEDED / REVIEW_REQUIRED / ORPHANED_4D_LINK</strong>. Historical outputs stay tied to
          their original model revision.
        </span>
      </div>

      {/* Tabs + Analyze Action */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5 rounded-xl border border-slate-800 bg-slate-900/60 p-1 text-xs">
          {(
            [
              ["impact", "Revision Impact", GitCompareArrows],
              ["notifications", `Notifications (${unreadCount})`, Bell],
              ["history", "Change History", History],
              ["issues", "Issues & RFIs", AlertTriangle],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                tab === id ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => analyzeMut.mutate()}
          disabled={analyzeMut.isPending}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
        >
          {analyzeMut.isPending ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          Analyze Change Impact
        </button>
      </div>

      {analyzeMut.isError && (
        <div className="rounded-lg border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
          {analyzeMut.error instanceof Error ? analyzeMut.error.message : "Impact analysis failed."}
        </div>
      )}

      {tab === "impact" && (
        <div className="space-y-4">
          {reportQ.isLoading && (
            <div className="flex items-center gap-2 py-8 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading revision impact report…
            </div>
          )}
          {reportQ.isError && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-4 text-xs text-rose-200">
              {reportQ.error instanceof Error ? reportQ.error.message : "Failed to load impact report."}
            </div>
          )}

          {report && (
            <>
              {/* Revision Pair + Overall Status */}
              <div className="grid gap-3 md:grid-cols-4">
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 md:col-span-2">
                  <div className="text-[11px] uppercase tracking-wider text-slate-400">Revision Comparison</div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-sm font-medium text-slate-100">
                    <span>
                      {report.previous_revision
                        ? `Rev ${report.previous_revision.rev_number} (${report.previous_revision.label})`
                        : "Baseline (no previous revision)"}
                    </span>
                    <ArrowRight className="h-4 w-4 text-cyan-400" />
                    <span>
                      Rev {report.new_revision.rev_number} ({report.new_revision.label})
                    </span>
                  </div>
                  <div className="mt-2 text-xs text-slate-400">
                    Added: {report.added_count} · Modified: {report.modified_count} · Removed:{" "}
                    {report.removed_count} · Unchanged: {report.unchanged_count}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] uppercase tracking-wider text-slate-400">Recalculation Status</div>
                  <div className="mt-2">
                    <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusPill(report.recalculation_status)}`}>
                      {report.recalculation_status}
                    </span>
                  </div>
                </div>
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="text-[11px] uppercase tracking-wider text-slate-400">Review Status</div>
                  <div className="mt-2">
                    <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusPill(report.review_status)}`}>
                      {report.review_status}
                    </span>
                  </div>
                </div>
              </div>

              {/* Affected Modules */}
              <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-200">Affected Modules</h3>
                {report.affected_modules.length === 0 ? (
                  <p className="text-xs text-slate-400">No downstream modules flagged as affected for this revision.</p>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    {report.affected_modules.map((m) => (
                      <div key={m.module} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                        <div className="font-semibold uppercase tracking-wide text-cyan-300">{m.module}</div>
                        <div className="mt-1 text-slate-400">{m.impact_count} affected record(s)</div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusPill(m.recalculation_status)}`}>
                            Recalc: {m.recalculation_status}
                          </span>
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusPill(m.review_status)}`}>
                            {m.review_status}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Changed Elements */}
              <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-200">
                  Changed Elements ({report.changed_elements.length})
                </h3>
                {report.changed_elements.length === 0 ? (
                  <p className="text-xs text-slate-400">No changed elements recorded between these revisions.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                        <tr>
                          <th className="py-2 pr-3">Change</th>
                          <th className="py-2 pr-3">Category / Element</th>
                          <th className="py-2 pr-3">Element ID / IFC GlobalId</th>
                          <th className="py-2 pr-3">Changed Fields</th>
                          <th className="py-2">Trace</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {report.changed_elements.map((ev) => (
                          <tr key={ev.id}>
                            <td className="py-2 pr-3">
                              <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${statusPill(ev.change_type)}`}>
                                {ev.change_type}
                              </span>
                            </td>
                            <td className="py-2 pr-3">
                              <div className="font-medium text-slate-100">{ev.element_name || ev.ifc_class}</div>
                              <div className="text-[11px] text-slate-400">
                                {ev.category} · {ev.storey_name || "No storey"}
                              </div>
                            </td>
                            <td className="py-2 pr-3 font-mono text-[10px] text-slate-400">
                              <div>{ev.element_id}</div>
                              {ev.ifc_global_id && <div className="text-slate-500">IFC: {ev.ifc_global_id}</div>}
                            </td>
                            <td className="py-2 pr-3 text-slate-300">
                              {ev.changed_fields.join(", ")}
                            </td>
                            <td className="py-2">
                              <button
                                type="button"
                                onClick={() => setSelectedElementId(ev.element_id)}
                                className="inline-flex items-center gap-1 rounded border border-cyan-500/40 px-2 py-1 text-[11px] text-cyan-300 hover:bg-cyan-950/50"
                              >
                                <Link2 className="h-3 w-3" /> Links
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      )}

      {tab === "notifications" && (
        <section className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <h3 className="text-sm font-semibold text-slate-200">Change Impact Notifications</h3>
          {(notifQ.data ?? []).length === 0 ? (
            <p className="text-xs text-slate-400">No change impact notifications for this project.</p>
          ) : (
            (notifQ.data ?? []).map((n) => (
              <div
                key={n.id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold uppercase text-cyan-300">{n.affected_module}</span>
                    <span className="font-mono text-[10px] text-slate-400">{n.reason_code}</span>
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusPill(n.recalculation_status)}`}>
                      Recalc: {n.recalculation_status}
                    </span>
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusPill(n.review_status)}`}>
                      {n.review_status}
                    </span>
                  </div>
                  <p className="text-slate-300">{n.reason_message}</p>
                  <div className="text-[10px] text-slate-500">
                    Rev {n.previous_rev_number ?? "?"} → Rev {n.new_rev_number ?? "?"} · {n.affected_entity_type} ({n.affected_entity_id})
                  </div>
                </div>
                {n.review_status === "REVIEW_REQUIRED" && (
                  <button
                    type="button"
                    onClick={() => ackMut.mutate(n.id)}
                    className="inline-flex items-center gap-1 rounded border border-emerald-500/40 px-2.5 py-1 text-[11px] text-emerald-300 hover:bg-emerald-950/50"
                  >
                    <CheckCircle2 className="h-3 w-3" /> Acknowledge
                  </button>
                )}
              </div>
            ))
          )}
        </section>
      )}

      {tab === "history" && (
        <section className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-xs">
          <h3 className="text-sm font-semibold text-slate-200">Project Element Change History</h3>
          {(historyQ.data ?? []).length === 0 ? (
            <p className="text-slate-400">No element change events recorded yet.</p>
          ) : (
            (historyQ.data ?? []).map((ev) => (
              <div
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
              >
                <div>
                  <span className={`mr-2 rounded-full border px-2 py-0.5 text-[10px] ${statusPill(ev.change_type)}`}>
                    {ev.change_type}
                  </span>
                  <span className="font-medium text-slate-100">{ev.element_name || ev.ifc_class}</span>
                  <span className="ml-2 text-slate-400">({ev.changed_fields.join(", ")})</span>
                </div>
                <span className="text-[10px] text-slate-500">{new Date(ev.created_at).toLocaleString()}</span>
              </div>
            ))
          )}
        </section>
      )}

      {tab === "issues" && (
        <section className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-xs">
          <h3 className="text-sm font-semibold text-slate-200">Coordination Issues & RFIs</h3>
          {(issuesQ.data ?? []).length === 0 ? (
            <p className="text-slate-400">No open coordination issues or orphaned 4D links.</p>
          ) : (
            (issuesQ.data ?? []).map((iss) => (
              <div key={iss.id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-100">{iss.title}</span>
                  <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusPill(iss.severity)}`}>
                    {iss.severity} · {iss.status}
                  </span>
                </div>
                <p className="mt-1 text-slate-400">{iss.description}</p>
              </div>
            ))
          )}
        </section>
      )}

      {/* Element Traceability Drawer */}
      {selectedElementId && (
        <div className="rounded-xl border border-cyan-500/40 bg-slate-900 p-4 text-xs">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-cyan-300">
              Element Traceability Dossier
            </h3>
            <button
              type="button"
              onClick={() => setSelectedElementId(null)}
              aria-label="Close traceability drawer"
              className="text-slate-400 hover:text-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          {traceQ.isLoading && <Loader2 className="h-4 w-4 animate-spin text-slate-400" />}
          {traceQ.data && (
            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="font-medium text-slate-200">Identity</div>
                <div className="mt-1 font-mono text-[10px] text-slate-400">
                  element_id: {traceQ.data.element_id}
                  <br />
                  ifc_global_id: {traceQ.data.ifc_global_id ?? "none"}
                  <br />
                  class: {traceQ.data.ifc_class} ({traceQ.data.category})
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="font-medium text-slate-200">Linked Records</div>
                <div className="mt-1 text-slate-400">
                  Revisions: {traceQ.data.revisions.length} · Quantities: {traceQ.data.quantity_links.length} · Costs:{" "}
                  {traceQ.data.cost_links.length} · Calcs: {traceQ.data.calculation_links.length} · Schedule Tasks:{" "}
                  {traceQ.data.schedule_links.length}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
