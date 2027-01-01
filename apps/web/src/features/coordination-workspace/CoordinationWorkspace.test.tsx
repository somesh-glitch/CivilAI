import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CoordinationWorkspace } from "./CoordinationWorkspace";

describe("CoordinationWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays previous/new revisions, changed elements, affected modules, and recalculation/review status", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/impact")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: "p1",
              previous_revision: { id: "r1", rev_number: 1, label: "Rev 1 Baseline", status: "DRAFT", parent_revision_id: null, created_at: new Date().toISOString() },
              new_revision: { id: "r2", rev_number: 2, label: "Rev 2 Column Update", status: "DRAFT", parent_revision_id: "r1", created_at: new Date().toISOString() },
              total_changed_elements: 1,
              added_count: 0,
              modified_count: 1,
              removed_count: 0,
              unchanged_count: 43,
              recalculation_status: "REQUIRED",
              review_status: "REVIEW_REQUIRED",
              changed_elements: [
                {
                  id: "ev1",
                  project_id: "p1",
                  previous_revision_id: "r1",
                  new_revision_id: "r2",
                  element_id: "el-col-1",
                  ifc_global_id: "01ABC",
                  ifc_class: "IfcColumn",
                  category: "COLUMN",
                  element_name: "C-L1-G11",
                  storey_name: "Level 1",
                  change_type: "MODIFIED",
                  geometry_changed: true,
                  properties_changed: true,
                  changed_fields: ["geometry", "qto_json"],
                  created_at: new Date().toISOString(),
                },
              ],
              affected_modules: [
                { module: "qto_cost", impact_count: 2, recalculation_status: "REQUIRED", review_status: "REVIEW_REQUIRED", reasons: ["ELEMENT_GEOMETRY_CHANGED"] },
                { module: "structural", impact_count: 1, recalculation_status: "REQUIRED", review_status: "REVIEW_REQUIRED", reasons: ["STRUCTURAL_RERUN_REQUIRED"] },
              ],
              impacts: [],
              policy_notice: "No silent recalculation.",
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <CoordinationWorkspace projectId="p1" revisionId="r2" token="tok" />
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("C-L1-G11")).toBeInTheDocument());
    expect(screen.getByText(/No Silent Recalculation or Approval/i)).toBeInTheDocument();
    expect(screen.getByText(/Rev 1 \(Rev 1 Baseline\)/)).toBeInTheDocument();
    expect(screen.getByText(/Rev 2 \(Rev 2 Column Update\)/)).toBeInTheDocument();
    expect(screen.getByText("qto_cost")).toBeInTheDocument();
    expect(screen.getByText("structural")).toBeInTheDocument();
    expect(screen.getByText("REQUIRED")).toBeInTheDocument();
    expect(screen.getAllByText("REVIEW_REQUIRED").length).toBeGreaterThanOrEqual(3);
  });
});
