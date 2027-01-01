import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StandardsRegistryPanel } from "./StandardsRegistryPanel";

const MOCK_LIST = {
  total: 2,
  registry_version: "2027.01.1",
  verified_date: "2027-01-01",
  copyright_notice: "Metadata and clause references only.",
  standards: [
    {
      id: "IS-456-2000",
      code_number: "IS 456:2000",
      title: "Plain and Reinforced Concrete — Code of Practice",
      edition_year: 2000,
      revision_label: "Fourth Revision",
      amendments: ["Amendment No. 6 (June 2024)"],
      status: "ACTIVE",
      verification_status: "VERIFIED_EDITION_AND_CLAUSE",
      category: "STRUCTURAL",
      applicable_modules: ["structural"],
      clauses: [
        {
          clause_ref: "Cl. 38.1 & Annex G",
          title: "Flexure",
          formula_summary: "M_u,lim = 0.36*f_ck*b*x_u,max*(d - 0.42*x_u,max)",
          inputs_required: ["b", "d", "f_ck", "f_y"],
          applicability: "Preliminary check",
          limits_note: null,
          implemented_in_engine: true,
        },
      ],
      formula_references: [],
      input_requirements: [],
      applicability_conditions: "Active BIS standard.",
      superseded_or_transition_note: null,
      engine_implementation_status: "PARTIAL_PRELIMINARY_CHECKS_IMPLEMENTED",
      source_note: "Verified 2027-01-01.",
      verified_date: "2027-01-01",
    },
    {
      id: "IS-1893-PART1-2025",
      code_number: "IS 1893 (Part 1):2025",
      title: "Earthquake Resistant Design (WITHDRAWN)",
      edition_year: 2025,
      revision_label: "Seventh Revision (WITHDRAWN)",
      amendments: [],
      status: "WITHDRAWN",
      verification_status: "EDITION_VERIFIED_CLAUSE_PENDING",
      category: "SEISMIC",
      applicable_modules: ["structural"],
      clauses: [],
      formula_references: [],
      input_requirements: [],
      applicability_conditions: "Do not use for design.",
      superseded_or_transition_note: "Use IS 1893 (Part 1):2016 instead.",
      engine_implementation_status: "WITHDRAWN_DO_NOT_USE",
      source_note: "Verified 2027-01-01.",
      verified_date: "2027-01-01",
    },
  ],
};

describe("StandardsRegistryPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      json: async () => MOCK_LIST,
    } as Response);
  });

  it("renders BIS registry entries, withdrawn notices, and search filter", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <StandardsRegistryPanel />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("IS 456:2000")).toBeInTheDocument();
      expect(screen.getByText("IS 1893 (Part 1):2025")).toBeInTheDocument();
    });
    expect(screen.getByText("WITHDRAWN")).toBeInTheDocument();
    expect(screen.getByText(/Use IS 1893 \(Part 1\):2016 instead/)).toBeInTheDocument();

    const search = screen.getByPlaceholderText(/Search IS code/);
    fireEvent.change(search, { target: { value: "456" } });
    expect(screen.getByText("IS 456:2000")).toBeInTheDocument();
    expect(screen.queryByText("IS 1893 (Part 1):2025")).not.toBeInTheDocument();
  });
});
