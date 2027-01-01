import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { QtoCostWorkspace } from "./QtoCostWorkspace";

vi.mock("./api", () => ({
  QtoCostApiError: class extends Error {},
  qtoCostApi: {
    listSnapshots: vi.fn().mockResolvedValue([]),
    getSummary: vi.fn().mockResolvedValue(null),
    listQtoLines: vi.fn().mockResolvedValue([]),
    listCatalogs: vi.fn().mockResolvedValue([]),
    listEstimates: vi.fn().mockResolvedValue([]),
  },
}));

describe("QtoCostWorkspace", () => {
  it("renders honesty disclaimer rejecting contractor quotation / certified BOQ claims", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <QtoCostWorkspace projectId="proj-1" revisionId="rev-1" token="tok-1" />
      </QueryClientProvider>,
    );

    expect(
      screen.getByText(/NOT a Contractor Quotation or Certified BOQ/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Run QTO Extraction/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Versioned Rate Database/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Cost Estimate & BOQ Report/i })).toBeInTheDocument();
  });
});
