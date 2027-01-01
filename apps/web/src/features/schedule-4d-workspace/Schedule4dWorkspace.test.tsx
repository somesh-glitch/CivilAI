import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Schedule4dWorkspace } from "./Schedule4dWorkspace";

const mockDetail = {
  schedule: {
    id: "sched-1",
    project_id: "proj-1",
    revision_id: "rev-1",
    name: "Demo Commercial Building Sequence (Unapproved)",
    description: "DEMONSTRATION DATA",
    start_date: "2027-01-04",
    calendar_type: "WORKING_DAYS_MON_FRI",
    is_demo_data: true,
    approval_status: "UNAPPROVED_DRAFT",
    solver_engine: "networkx==3.7;pandas==2.3.3",
    calc_run_id: null,
    validation_status: "DRAFT_COMPUTED",
    created_at: "2026-12-31T00:00:00Z",
    disclaimer: "UNAPPROVED DRAFT PROGRAMME",
  },
  tasks: [
    {
      id: "t1",
      schedule_version_id: "sched-1",
      wbs_code: "1.0",
      name: "Mobilization (Demo)",
      description: "Demo milestone",
      is_milestone: true,
      duration_days: 0,
      manual_start_date: null,
      manual_finish_date: null,
      data_origin: "SYNTHETIC_DEMO",
      resource_demand_json: {},
      early_start_day: 0,
      early_finish_day: 0,
      late_start_day: 0,
      late_finish_day: 0,
      total_float_days: 0,
      free_float_days: 0,
      is_critical: true,
      planned_start_date: "2027-01-04",
      planned_finish_date: "2027-01-04",
      element_ids: [],
      linked_elements: [],
      predecessors: [],
      successors: ["1.1 (FS)"],
    },
    {
      id: "t2",
      schedule_version_id: "sched-1",
      wbs_code: "1.1",
      name: "Excavation",
      description: "Bulk excavation",
      is_milestone: false,
      duration_days: 5,
      manual_start_date: null,
      manual_finish_date: null,
      data_origin: "SYNTHETIC_DEMO",
      resource_demand_json: { crew: 4 },
      early_start_day: 0,
      early_finish_day: 5,
      late_start_day: 0,
      late_finish_day: 5,
      total_float_days: 0,
      free_float_days: 0,
      is_critical: true,
      planned_start_date: "2027-01-04",
      planned_finish_date: "2027-01-08",
      element_ids: ["el-1"],
      linked_elements: [],
      predecessors: ["1.0 (FS)"],
      successors: [],
    },
  ],
  dependencies: [
    {
      id: "d1",
      schedule_version_id: "sched-1",
      predecessor_task_id: "t1",
      successor_task_id: "t2",
      dep_type: "FS",
      lag_days: 0,
      predecessor_wbs_code: "1.0",
      successor_wbs_code: "1.1",
    },
  ],
  validation: {
    schedule_id: "sched-1",
    is_valid: true,
    has_warnings: false,
    error_count: 0,
    warning_count: 0,
    info_count: 0,
    cycle_detected: false,
    cycle_display: null,
    issues: [],
    summary: {
      total_activities: 2,
      milestone_count: 1,
      task_count: 1,
      critical_count: 2,
      missing_duration_count: 0,
      invalid_date_count: 0,
      logic_unlinked_count: 0,
      bim_unlinked_count: 0,
      dependency_count: 1,
      total_task_days: 5,
      average_duration_days: 5,
      project_duration_days: 5,
      pandas_version: "2.3.3",
      networkx_version: "3.7",
    },
  },
  demo_label: "DEMONSTRATION DATA — Sample conceptual commercial-building construction sequence.",
};

const mockPrimavera = {
  direct_integration_supported: false,
  tested_with_primavera_software: false,
  summary: "Direct Oracle Primavera P6 integration is NOT supported or tested.",
  formats_investigated: [
    {
      format_name: "Primavera P6 XER",
      extension: ".xer",
      support_status: "NOT_IMPLEMENTED",
      tested_with_primavera_software: false,
      notes: "Proprietary format not implemented.",
    },
  ],
  recommended_exchange_workflow: ["Export CSV/XLSX for review."],
};

describe("Schedule4dWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/schedules/primavera-compatibility")) {
        return new Response(JSON.stringify(mockPrimavera), { status: 200 });
      }
      if (url.endsWith("/schedules")) {
        return new Response(JSON.stringify([mockDetail.schedule]), { status: 200 });
      }
      if (url.includes("/timeline-state")) {
        return new Response(
          JSON.stringify({
            schedule_id: "sched-1",
            target_date: "2027-01-20",
            element_states: { "el-1": "COMPLETED" },
            linked_task_count: 1,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/schedules/sched-1")) {
        return new Response(JSON.stringify(mockDetail), { status: 200 });
      }
      if (url.includes("/elements")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });
  });

  function renderWorkspace() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <Schedule4dWorkspace projectId="proj-1" revisionId="rev-1" token="test-token" />
      </QueryClientProvider>,
    );
  }

  it("renders unapproved disclaimer, demo banner, and Gantt chart", async () => {
    renderWorkspace();
    expect(await screen.findByText(/UNAPPROVED DRAFT PROGRAMME/i)).toBeInTheDocument();
    expect(await screen.findByText(/DEMONSTRATION DATA:/i)).toBeInTheDocument();
    expect(await screen.findByTestId("gantt-chart")).toBeInTheDocument();
    expect(screen.getByText("Excavation")).toBeInTheDocument();
    expect(screen.getByText("Mobilization (Demo)")).toBeInTheDocument();
  });

  it("switches to Export & Primavera tab and shows honest non-integration status", async () => {
    renderWorkspace();
    await screen.findByTestId("gantt-chart");
    fireEvent.click(screen.getByRole("button", { name: /Export & Primavera/i }));
    await waitFor(() => {
      expect(screen.getByText(/DIRECT INTEGRATION: NO \/ UNTESTED/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Primavera P6 XER/i)).toBeInTheDocument();
  });
});
