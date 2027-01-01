import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReportingWorkspace } from "./ReportingWorkspace";
import { reportingApi } from "./api";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    reportingApi: {
      getCatalog: vi.fn(),
      listReports: vi.fn(),
      generateReport: vi.fn(),
      downloadReport: vi.fn(),
    },
  };
});

afterEach(() => {
  vi.clearAllMocks();
});

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("ReportingWorkspace", () => {
  it("renders report catalog and existing snapshots with honest DEMO / UNAPPROVED badges", async () => {
    vi.mocked(reportingApi.getCatalog).mockResolvedValue([
      {
        report_type: "PROJECT_OVERVIEW",
        number: 1,
        title: "Project Overview Report",
        description: "Executive snapshot of project metadata.",
        primary_module: "projects",
        landscape_pdf: false,
        supported_formats: ["pdf", "xlsx", "csv", "json", "html"],
      },
      {
        report_type: "VALIDATION_APPROVAL_STATUS",
        number: 10,
        title: "Engineering Validation & Approval Status Report",
        description: "Audit-ready approval verification register.",
        primary_module: "validation",
        landscape_pdf: true,
        supported_formats: ["pdf", "xlsx", "csv", "json", "html"],
      },
    ]);
    vi.mocked(reportingApi.listReports).mockResolvedValue([
      {
        id: "rep-1",
        project_id: "proj-1",
        revision_id: "rev-1",
        rev_number: 1,
        artifact_id: "art-1",
        report_type: "STRUCTURAL_CALCULATION_RECORD",
        title: "Structural Calculation Record",
        format: "pdf",
        filename: "demo_rev1_structural.pdf",
        mime_type: "application/pdf",
        size_bytes: 12345,
        sha256: "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
        contains_unapproved_safety_critical: true,
        is_synthetic_demo: true,
        included_calc_run_ids: ["run-1"],
        generated_by: "user-1",
        generated_at: "2027-01-01T00:00:00Z",
        download_url: "/api/v1/projects/proj-1/reports/rep-1/download",
      },
    ]);

    renderWithQuery(
      <ReportingWorkspace
        projectId="proj-1"
        revisionId="rev-1"
        token="tok"
        userRole="ENGINEER"
      />,
    );

    expect(await screen.findByText(/1\. Project Overview Report/i)).toBeInTheDocument();
    expect(screen.getByText(/10\. Engineering Validation & Approval Status Report/i)).toBeInTheDocument();
    expect(await screen.findByText("DEMO DATA")).toBeInTheDocument();
    expect(screen.getByText("UNAPPROVED SC")).toBeInTheDocument();
  });

  it("triggers report generation when clicking Save Snapshot Only", async () => {
    vi.mocked(reportingApi.getCatalog).mockResolvedValue([
      {
        report_type: "PROJECT_OVERVIEW",
        number: 1,
        title: "Project Overview Report",
        description: "Executive snapshot.",
        primary_module: "projects",
        landscape_pdf: false,
        supported_formats: ["pdf", "xlsx", "csv", "json", "html"],
      },
    ]);
    vi.mocked(reportingApi.listReports).mockResolvedValue([]);
    vi.mocked(reportingApi.generateReport).mockResolvedValue({
      id: "rep-new",
      project_id: "proj-1",
      revision_id: "rev-1",
      rev_number: 1,
      artifact_id: "art-new",
      report_type: "PROJECT_OVERVIEW",
      title: "Project Overview Report",
      format: "pdf",
      filename: "proj_rev1_overview.pdf",
      mime_type: "application/pdf",
      size_bytes: 5000,
      sha256: "1".repeat(64),
      contains_unapproved_safety_critical: false,
      is_synthetic_demo: false,
      included_calc_run_ids: [],
      generated_by: "user-1",
      generated_at: "2027-01-01T00:00:00Z",
      download_url: "/api/v1/projects/proj-1/reports/rep-new/download",
    });

    renderWithQuery(
      <ReportingWorkspace
        projectId="proj-1"
        revisionId="rev-1"
        token="tok"
        userRole="OWNER"
      />,
    );

    const saveBtn = await screen.findByRole("button", { name: /Save Snapshot Only/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(reportingApi.generateReport).toHaveBeenCalledWith(
        "proj-1",
        "rev-1",
        { report_type: "PROJECT_OVERVIEW", format: "pdf", notes: null },
        "tok",
      );
    });
  });
});
