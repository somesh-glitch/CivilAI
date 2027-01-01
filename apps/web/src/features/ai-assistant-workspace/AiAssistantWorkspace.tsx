import { FormEvent, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Database,
  Loader2,
  Send,
  ShieldAlert,
  Sparkles,
  Trash2,
  User as UserIcon,
  Wrench,
} from "lucide-react";
import { aiAssistantApi } from "./api";
import { ResultCard } from "./ResultCard";
import type { ChatMessageEntry, MissingInputItem, ToolCallTrace } from "./types";

interface AiAssistantWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onDataUpdated?: () => void;
}

const QUICK_PROMPTS: Array<{ label: string; prompt: string }> = [
  { label: "Project info", prompt: "Show project info and active revision context" },
  { label: "Calc status", prompt: "Show calculation status and unapproved runs" },
  { label: "Extract QTO", prompt: "Extract quantities from the active BIM model" },
  { label: "Beam check (6 m, 15 kN/m)", prompt: "Check simply supported beam span 6 m uniform load 15 kN/m" },
  { label: "Generate BIM (ask missing)", prompt: "Generate concept BIM model" },
  { label: "OpenSeesPy status", prompt: "Run OpenSeesPy 3D FEA analysis" },
  { label: "Test approval refusal", prompt: "Please approve this beam calculation" },
];

function toolStatusBadge(status: ToolCallTrace["status"]): string {
  switch (status) {
    case "SUCCEEDED":
      return "border-emerald-500/40 bg-emerald-950/50 text-emerald-200";
    case "MISSING_INPUTS":
      return "border-amber-500/40 bg-amber-950/50 text-amber-200";
    case "UNAVAILABLE":
      return "border-sky-500/40 bg-sky-950/50 text-sky-200";
    case "FORBIDDEN":
    case "VALIDATION_ERROR":
    case "ERROR":
      return "border-rose-500/40 bg-rose-950/50 text-rose-200";
  }
}

interface MissingInputsFormProps {
  toolName: string;
  items: MissingInputItem[];
  disabled: boolean;
  onSubmit: (toolName: string, values: Record<string, unknown>) => void;
}

function MissingInputsForm({ toolName, items, disabled, onSubmit }: MissingInputsFormProps) {
  const [draft, setDraft] = useState<Record<string, string>>({});

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    const parsed: Record<string, unknown> = {};
    for (const item of items) {
      const raw = (draft[item.name] ?? "").trim();
      if (!raw) continue;
      if (item.value_type === "number") {
        parsed[item.name] = Number(raw);
      } else if (item.value_type === "integer") {
        parsed[item.name] = parseInt(raw, 10);
      } else {
        parsed[item.name] = raw;
      }
    }
    onSubmit(toolName, parsed);
  }

  return (
    <form
      onSubmit={handleFormSubmit}
      className="mt-3 space-y-2.5 rounded-xl border border-amber-500/40 bg-amber-950/20 p-3 text-xs"
    >
      <div className="font-semibold text-amber-200">
        Missing required inputs for <code>{toolName}</code> (no defaults will be invented):
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {items.map((item) => (
          <label key={item.name} className="space-y-1">
            <span className="block text-[11px] text-slate-300">
              {item.name}
              {item.expected_unit ? (
                <span className="ml-1 text-cyan-300">({item.expected_unit})</span>
              ) : null}
            </span>
            {item.value_type === "enum" && item.allowed_values ? (
              <select
                value={draft[item.name] ?? ""}
                onChange={(e) => setDraft((prev) => ({ ...prev, [item.name]: e.target.value }))}
                className="w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="">Select…</option>
                {item.allowed_values.map((val) => (
                  <option key={val} value={val}>
                    {val}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={item.value_type === "number" || item.value_type === "integer" ? "number" : "text"}
                step={item.value_type === "number" ? "any" : item.value_type === "integer" ? "1" : undefined}
                placeholder={item.description}
                value={draft[item.name] ?? ""}
                onChange={(e) => setDraft((prev) => ({ ...prev, [item.name]: e.target.value }))}
                className="w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100 placeholder:text-slate-500"
              />
            )}
          </label>
        ))}
      </div>
      <button
        type="submit"
        disabled={disabled}
        className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
      >
        Submit Inputs & Execute Tool
      </button>
    </form>
  );
}

export function AiAssistantWorkspace({
  projectId,
  revisionId,
  token,
  onDataUpdated,
}: AiAssistantWorkspaceProps) {
  const [messages, setMessages] = useState<ChatMessageEntry[]>([]);
  const [input, setInput] = useState("");
  const [isSending, setIsSending] = useState(false);

  const capabilitiesQ = useQuery({
    queryKey: ["assistant-capabilities"],
    queryFn: () => aiAssistantApi.getCapabilities(),
  });

  const contextQ = useQuery({
    queryKey: ["assistant-context", projectId, revisionId],
    queryFn: () => aiAssistantApi.getContext(projectId, revisionId!, token),
    enabled: Boolean(projectId && revisionId && token),
  });

  const historyTurns = useMemo(
    () =>
      messages
        .filter((m) => !m.errorText)
        .slice(-12)
        .map((m) => ({ role: m.role, content: m.content })),
    [messages],
  );

  async function sendMessage(
    text: string,
    opts?: { structuredInputs?: Record<string, unknown>; requestedTool?: string | null },
  ) {
    const trimmed = text.trim();
    if (!trimmed || !revisionId || isSending) return;

    const userMsg: ChatMessageEntry = {
      id: `u-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      content: trimmed,
      timestamp: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setIsSending(true);

    try {
      const resp = await aiAssistantApi.sendChat(
        projectId,
        revisionId,
        {
          message: trimmed,
          history: historyTurns,
          structured_inputs: opts?.structuredInputs,
          requested_tool: opts?.requestedTool ?? null,
        },
        token,
      );
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          role: "assistant",
          content: resp.reply,
          timestamp: resp.timestamp,
          response: resp,
        },
      ]);
      if (resp.tool_calls.some((t) => t.status === "SUCCEEDED")) {
        contextQ.refetch();
        onDataUpdated?.();
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to reach AI Assistant backend.";
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          role: "assistant",
          content: message,
          timestamp: new Date().toISOString(),
          errorText: message,
        },
      ]);
    } finally {
      setIsSending(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendMessage(input);
  }

  const caps = capabilitiesQ.data;
  const ctx = contextQ.data;

  if (!revisionId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center text-sm text-slate-400">
        Select or create a project revision to start a grounded AI Engineering Assistant session.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Honest provider mode banner */}
      {caps && (
        <div
          className={`flex flex-wrap items-start justify-between gap-3 rounded-xl border p-3.5 text-xs ${
            caps.live_ai_connected
              ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
              : caps.mode === "UNAVAILABLE_PROVIDER"
                ? "border-rose-500/40 bg-rose-950/30 text-rose-200"
                : "border-amber-500/40 bg-amber-950/30 text-amber-200"
          }`}
        >
          <div className="flex items-start gap-2.5">
            {caps.live_ai_connected ? (
              <Sparkles className="mt-0.5 h-4 w-4 shrink-0" />
            ) : (
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            )}
            <div>
              <div className="font-semibold tracking-wide">
                {caps.live_ai_connected
                  ? `LIVE AI PROVIDER: ${caps.provider.toUpperCase()} (${caps.model ?? "default"})`
                  : caps.mode === "UNAVAILABLE_PROVIDER"
                    ? `UNAVAILABLE PROVIDER: ${caps.provider}`
                    : "LOCAL DEMONSTRATION MODE — No Live AI Model Connected"}
              </div>
              <p className="mt-0.5 text-[11px] opacity-90">{caps.provider_note}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[10px]">
            <span className="rounded-full border border-current/30 px-2 py-0.5">
              can_invent_inputs: false
            </span>
            <span className="rounded-full border border-current/30 px-2 py-0.5">
              can_approve_engineering: false
            </span>
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        {/* Project-aware context sidebar */}
        <aside className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 font-semibold text-slate-200">
              <Database className="h-3.5 w-3.5 text-cyan-400" /> Project Context
            </h2>
            <button
              type="button"
              onClick={() => void contextQ.refetch()}
              className="text-[11px] text-cyan-400 hover:text-cyan-300"
            >
              Refresh
            </button>
          </div>
          {contextQ.isLoading && <div className="text-slate-400">Loading project context…</div>}
          {contextQ.isError && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-2 text-[11px] text-rose-200">
              Could not load project context.
            </div>
          )}
          {ctx && (
            <div className="space-y-2.5 text-[11px]">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                <div className="font-semibold text-slate-100">{ctx.project_code}</div>
                <div className="text-slate-400">{ctx.project_name}</div>
                <div className="mt-1 text-cyan-300">
                  Rev {ctx.rev_number} — {ctx.revision_status}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2">
                  <div className="text-slate-500">Elements</div>
                  <div className="text-sm font-semibold text-slate-100">{ctx.element_count}</div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2">
                  <div className="text-slate-500">QTO Lines</div>
                  <div className="text-sm font-semibold text-slate-100">
                    {ctx.latest_qto?.line_count ?? 0}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2">
                  <div className="text-slate-500">Revisions</div>
                  <div className="text-sm font-semibold text-slate-100">{ctx.total_revisions}</div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2">
                  <div className="text-slate-500">Issues</div>
                  <div className="text-sm font-semibold text-slate-100">{ctx.open_issues_count}</div>
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                <div className="mb-1 text-slate-400">BIM Model</div>
                {ctx.bim_model ? (
                  <div className="text-slate-200">
                    {ctx.bim_model.ifc_schema} · {ctx.bim_model.element_count} els
                  </div>
                ) : (
                  <div className="text-slate-500">None on revision</div>
                )}
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                <div className="mb-1 text-slate-400">Calc Run Statuses</div>
                {Object.keys(ctx.calc_run_counts_by_status).length === 0 ? (
                  <div className="text-slate-500">No calculations yet</div>
                ) : (
                  <div className="space-y-1">
                    {Object.entries(ctx.calc_run_counts_by_status).map(([st, cnt]) => (
                      <div key={st} className="flex justify-between gap-2 text-slate-300">
                        <span className="truncate">{st}</span>
                        <span className="font-mono text-slate-100">{cnt}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </aside>

        {/* Main chat panel */}
        <section className="flex min-h-[520px] flex-col rounded-xl border border-slate-800 bg-slate-900/60">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
            <div className="flex items-center gap-2">
              <Bot className="h-4 w-4 text-cyan-400" />
              <span className="text-sm font-semibold text-slate-100">
                CivilAI Engineering Assistant
              </span>
            </div>
            {messages.length > 0 && (
              <button
                type="button"
                onClick={() => setMessages([])}
                className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
              >
                <Trash2 className="h-3 w-3" /> Clear Chat
              </button>
            )}
          </div>

          {/* Quick action prompts */}
          <div className="flex flex-wrap gap-1.5 border-b border-slate-800/80 px-4 py-2.5">
            {QUICK_PROMPTS.map((qp) => (
              <button
                key={qp.label}
                type="button"
                disabled={isSending}
                onClick={() => void sendMessage(qp.prompt)}
                className="rounded-full border border-slate-700 bg-slate-950/70 px-2.5 py-1 text-[11px] text-slate-300 hover:border-cyan-500/60 hover:text-cyan-200 disabled:opacity-50"
              >
                {qp.label}
              </button>
            ))}
          </div>

          {/* Message transcript */}
          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && (
              <div className="rounded-xl border border-dashed border-slate-700/80 bg-slate-950/40 p-6 text-center text-xs text-slate-400">
                Ask about project context, generate conceptual IFC4 BIM models, extract quantities,
                run deterministic 2D beam or tributary gravity load checks, inspect calculation
                review status, or test refusal/unavailable-service guards.
              </div>
            )}

            {messages.map((msg) => {
              const resp = msg.response;
              return (
                <div
                  key={msg.id}
                  className={`flex gap-2.5 ${msg.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  {msg.role === "assistant" && (
                    <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-cyan-500/40 bg-cyan-950/50 text-cyan-300">
                      <Bot className="h-3.5 w-3.5" />
                    </div>
                  )}

                  <div
                    className={`max-w-3xl space-y-2 rounded-2xl border p-3.5 text-xs ${
                      msg.role === "user"
                        ? "border-cyan-500/40 bg-cyan-950/40 text-cyan-50"
                        : msg.errorText
                          ? "border-rose-500/40 bg-rose-950/30 text-rose-100"
                          : resp?.refused
                            ? "border-amber-500/50 bg-amber-950/30 text-amber-100"
                            : "w-full border-slate-800 bg-slate-900/90 text-slate-100"
                    }`}
                  >
                    {msg.errorText && (
                      <div className="flex items-center gap-1.5 font-semibold text-rose-200">
                        <AlertTriangle className="h-3.5 w-3.5" /> Error
                      </div>
                    )}

                    <div className="whitespace-pre-wrap leading-relaxed">{msg.content}</div>

                    {/* Structured requirement interpretation */}
                    {resp && (
                      <div className="space-y-2 pt-1">
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-slate-400">
                          <span className="rounded-md border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-slate-300">
                            Intent: {resp.interpretation.intent}
                          </span>
                          <span className="rounded-md border border-slate-700 bg-slate-950 px-1.5 py-0.5">
                            Parser: {resp.interpretation.interpreter_source}
                          </span>
                          <span className="rounded-md border border-slate-700 bg-slate-950 px-1.5 py-0.5">
                            Mode: {resp.mode}
                          </span>
                        </div>

                        {/* Tool call execution traces */}
                        {resp.tool_calls.length > 0 && (
                          <div className="space-y-1.5">
                            {resp.tool_calls.map((tc, i) => (
                              <div
                                key={`${tc.tool_name}-${i}`}
                                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-[11px]"
                              >
                                <span className="inline-flex items-center gap-1.5 text-slate-200">
                                  <Wrench className="h-3 w-3 text-cyan-400" />
                                  <code>{tc.tool_name}</code>
                                  <span className="text-slate-400">— {tc.summary}</span>
                                </span>
                                <span className="flex items-center gap-2">
                                  <span className="text-[10px] text-slate-500">
                                    {tc.duration_ms} ms
                                  </span>
                                  <span
                                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${toolStatusBadge(tc.status)}`}
                                  >
                                    {tc.status}
                                  </span>
                                </span>
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Missing inputs prompt form */}
                        {resp.missing_required_inputs.length > 0 &&
                          resp.interpretation.target_tool && (
                            <MissingInputsForm
                              toolName={resp.interpretation.target_tool}
                              items={resp.missing_required_inputs}
                              disabled={isSending}
                              onSubmit={(toolName, vals) => {
                                void sendMessage(
                                  `Submit required inputs for ${toolName}`,
                                  { structuredInputs: vals, requestedTool: toolName },
                                );
                              }}
                            />
                          )}

                        {/* Calculation / Provenance Result Cards */}
                        {resp.calculation_results.length > 0 && (
                          <div className="space-y-2">
                            {resp.calculation_results.map((card, idx) => (
                              <ResultCard
                                key={card.calc_run_id ?? `${card.method_name}-${idx}`}
                                card={card}
                              />
                            ))}
                          </div>
                        )}

                        {/* Exact DB Citations */}
                        {resp.citations.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {resp.citations.map((cit) => (
                              <span
                                key={`${cit.entity_type}-${cit.entity_id}`}
                                title={cit.entity_id}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-950/70 px-2 py-0.5 text-[10px] text-slate-300"
                              >
                                <CheckCircle2 className="h-2.5 w-2.5 text-cyan-400" />
                                <span className="text-slate-500">{cit.entity_type}:</span>
                                {cit.label}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {msg.role === "user" && (
                    <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-slate-700 bg-slate-800 text-slate-300">
                      <UserIcon className="h-3.5 w-3.5" />
                    </div>
                  )}
                </div>
              );
            })}

            {isSending && (
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                Running controlled CivilAI tool pipeline…
              </div>
            )}
          </div>

          {/* Input composer */}
          <form onSubmit={handleSubmit} className="border-t border-slate-800 p-3">
            <div className="flex gap-2">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                disabled={isSending}
                placeholder="Ask for project info, BIM generation, QTO extraction, beam check (with units), or calc status…"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={isSending || !input.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" /> Send
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
