import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AiAssistantWorkspace } from "./AiAssistantWorkspace";
import { aiAssistantApi } from "./api";
import type { AssistantCapabilitiesResponse, AssistantChatResponse, ProjectContextSnapshot } from "./types";

vi.mock("./api", () => ({
  aiAssistantApi: {
    getCapabilities: vi.fn(),
    getContext: vi.fn(),
    listTools: vi.fn(),
    sendChat: vi.fn(),
  },
}));

const demoCaps: AssistantCapabilitiesResponse = {
  mode: "LOCAL_DEMONSTRATION_MODE",
  provider: "local_demo",
  model: null,
  external_llm_configured: false,
  live_ai_connected: false,
  demonstration_mode: true,
  can_approve_engineering: false,
  can_invent_inputs: false,
  provider_note: "No external LLM credentials configured. Running in LOCAL DEMONSTRATION MODE.",
  supported_tools: ["get_project_info", "run_beam_2d_check"],
};

const sampleContext: ProjectContextSnapshot = {
  project_id: "p-1",
  project_code: "CIV-100",
  project_name: "Commercial Tower",
  building_type: "COMMERCIAL_BUILDING",
  design_code_ref: null,
  site_crs_epsg: null,
  default_currency: "USD",
  is_synthetic_demo: false,
  revision_id: "r-1",
  rev_number: 1,
  revision_label: "Baseline",
  revision_status: "DRAFT",
  revision_locked: false,
  total_revisions: 1,
  buildings_count: 1,
  element_count: 12,
  element_counts_by_category: { COLUMN: 12 },
  open_issues_count: 0,
  bim_model: null,
  latest_qto: null,
  calc_run_counts_by_status: { ENGINEER_REVIEW_REQUIRED: 1 },
  recent_calc_runs: [],
  captured_at: "2026-12-31T12:00:00Z",
};

function renderWorkspace() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AiAssistantWorkspace projectId="p-1" revisionId="r-1" token="tok-1" />
    </QueryClientProvider>,
  );
}

describe("AiAssistantWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(aiAssistantApi.getCapabilities).mockResolvedValue(demoCaps);
    vi.mocked(aiAssistantApi.getContext).mockResolvedValue(sampleContext);
  });

  it("displays honest local demonstration mode banner and project context", async () => {
    renderWorkspace();
    expect(
      await screen.findByText(/LOCAL DEMONSTRATION MODE — No Live AI Model Connected/i),
    ).toBeInTheDocument();
    expect(await screen.findByText("CIV-100")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
  });

  it("renders tool call trace, units, engine, assumptions, and unapproved status", async () => {
    const beamReply: AssistantChatResponse = {
      mode: "LOCAL_DEMONSTRATION_MODE",
      provider: "local_demo",
      model: null,
      live_ai_connected: false,
      external_llm_configured: false,
      demonstration_mode: true,
      answered: true,
      refused: false,
      refusal_reason: null,
      error_code: null,
      error_message: null,
      reply: "Completed deterministic 2D beam check.",
      interpretation: {
        intent: "CALC_BEAM_2D",
        domain: "structural",
        requested_action: "Execute 2D beam check.",
        extracted_params: {},
        missing_required_inputs: [],
        assumptions_identified: ["Linear-elastic 1D beam"],
        ambiguities: [],
        target_tool: "run_beam_2d_check",
        interpreter_source: "LOCAL_DEMO_RULE_PARSER",
      },
      tool_calls: [
        {
          tool_name: "run_beam_2d_check",
          arguments: { span_value: 6, span_unit: "m" },
          status: "SUCCEEDED",
          error_code: null,
          error_message: null,
          duration_ms: 4.2,
          summary: "Executed determinate 2D beam check.",
          missing_inputs: [],
        },
      ],
      calculation_results: [
        {
          calc_run_id: "c-1",
          module: "structural",
          method_name: "simply_supported_beam_euler_bernoulli_2d",
          method_version: "1.0.0",
          software_engine: "closed_form_euler_bernoulli;pint==0.24",
          result_classification: "CALCULATED",
          validation_status: "ENGINEER_REVIEW_REQUIRED",
          is_safety_critical: true,
          is_synthetic_demo: false,
          reviewed: false,
          approved_by_engineer: false,
          approval_note: "NOT REVIEWED / NOT APPROVED — no recorded ENGINEER approval exists.",
          inputs: [{ name: "span", value: 6, unit: "m", provenance: "CALCULATED" }],
          outputs: [
            { name: "max_moment", value: 67.5, unit: "kN*m", formula_note: "w*L^2/8", provenance: "CALCULATED" },
          ],
          assumptions: ["Linear-elastic, homogeneous beam"],
          limitations: ["No code design check"],
          warnings: [],
          inputs_hash: "abcdef0123456789abcdef0123456789",
          extra_metadata: {},
        },
      ],
      missing_required_inputs: [],
      assumptions: ["Linear-elastic, homogeneous beam"],
      citations: [{ entity_type: "calc_run", entity_id: "c-1", label: "structural:beam [ENGINEER_REVIEW_REQUIRED]" }],
      context_summary: sampleContext,
      can_approve_engineering: false,
      can_invent_inputs: false,
      timestamp: "2026-12-31T12:00:00Z",
    };
    vi.mocked(aiAssistantApi.sendChat).mockResolvedValue(beamReply);

    renderWorkspace();
    fireEvent.click(screen.getByRole("button", { name: "Beam check (6 m, 15 kN/m)" }));

    expect(await screen.findByText(/Completed deterministic 2D beam check/i)).toBeInTheDocument();
    expect(screen.getByText("closed_form_euler_bernoulli;pint==0.24")).toBeInTheDocument();
    expect(screen.getByText("67.5")).toBeInTheDocument();
    expect(screen.getByText("kN*m")).toBeInTheDocument();
    expect(screen.getByText("Linear-elastic, homogeneous beam")).toBeInTheDocument();
    expect(screen.getByText(/NOT REVIEWED \/ NOT APPROVED/i)).toBeInTheDocument();
    expect(screen.queryByText("APPROVED BY ENGINEER")).not.toBeInTheDocument();
  });

  it("renders missing required inputs form and submits explicit values", async () => {
    const missingReply: AssistantChatResponse = {
      mode: "LOCAL_DEMONSTRATION_MODE",
      provider: "local_demo",
      model: null,
      live_ai_connected: false,
      external_llm_configured: false,
      demonstration_mode: true,
      answered: true,
      refused: false,
      refusal_reason: null,
      error_code: "MISSING_REQUIRED_INPUTS",
      error_message: "Missing span",
      reply: "Missing required 2D beam inputs.",
      interpretation: {
        intent: "CALC_BEAM_2D",
        domain: "structural",
        requested_action: "Run beam check",
        extracted_params: {},
        missing_required_inputs: [
          { name: "span_value", description: "Beam span", expected_unit: "m", value_type: "number" },
        ],
        assumptions_identified: [],
        ambiguities: [],
        target_tool: "run_beam_2d_check",
        interpreter_source: "LOCAL_DEMO_RULE_PARSER",
      },
      tool_calls: [
        {
          tool_name: "run_beam_2d_check",
          arguments: {},
          status: "MISSING_INPUTS",
          error_code: "MISSING_REQUIRED_INPUTS",
          error_message: "Missing span",
          duration_ms: 1.0,
          summary: "Missing 1 input.",
          missing_inputs: [
            { name: "span_value", description: "Beam span", expected_unit: "m", value_type: "number" },
          ],
        },
      ],
      calculation_results: [],
      missing_required_inputs: [
        { name: "span_value", description: "Beam span", expected_unit: "m", value_type: "number" },
      ],
      assumptions: [],
      citations: [],
      context_summary: sampleContext,
      can_approve_engineering: false,
      can_invent_inputs: false,
      timestamp: "2026-12-31T12:00:00Z",
    };
    vi.mocked(aiAssistantApi.sendChat).mockResolvedValue(missingReply);

    renderWorkspace();
    const input = screen.getByPlaceholderText(/Ask for project info/i);
    fireEvent.change(input, { target: { value: "Check a beam" } });
    fireEvent.click(screen.getByRole("button", { name: /Send/i }));

    expect(await screen.findByText(/Missing required inputs for/i)).toBeInTheDocument();
    const spanInput = screen.getByPlaceholderText("Beam span");
    fireEvent.change(spanInput, { target: { value: "8" } });
    fireEvent.click(screen.getByRole("button", { name: /Submit Inputs & Execute Tool/i }));

    await waitFor(() => {
      expect(aiAssistantApi.sendChat).toHaveBeenCalledTimes(2);
    });
    expect(vi.mocked(aiAssistantApi.sendChat).mock.calls[1][2]).toMatchObject({
      structured_inputs: { span_value: 8 },
      requested_tool: "run_beam_2d_check",
    });
  });

  it("displays API errors honestly when backend request fails", async () => {
    vi.mocked(aiAssistantApi.sendChat).mockRejectedValue(new Error("Service unavailable (503)"));
    renderWorkspace();

    fireEvent.click(screen.getByRole("button", { name: "Project info" }));
    expect(await screen.findByText("Service unavailable (503)")).toBeInTheDocument();
  });
});
