import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { ReadinessBadge } from "./components/ReadinessBadge";
import { useAppStore } from "./lib/store";

function renderApp() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <App />
    </QueryClientProvider>,
  );
}

describe("CivilAI Application Foundation", () => {
  beforeEach(() => {
    useAppStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("renders all four honest readiness badge variants", () => {
    render(
      <div>
        <ReadinessBadge readiness="WORKING" />
        <ReadinessBadge readiness="PROTOTYPE" />
        <ReadinessBadge readiness="UNAVAILABLE" />
        <ReadinessBadge readiness="PLANNED" />
      </div>,
    );
    expect(screen.getByText("Working")).toBeInTheDocument();
    expect(screen.getByText("Prototype")).toBeInTheDocument();
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.getByText("Planned")).toBeInTheDocument();
  });

  it("shows PostgreSQL auth panel when unauthenticated", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ modules: [] }), { status: 200 }),
    );
    renderApp();
    expect(screen.getByText("Sign In to CivilAI")).toBeInTheDocument();
    expect(screen.getByText(/does not fabricate engineering inputs/i)).toBeInTheDocument();
  });

  it("renders authenticated dashboard with live projects and honest module statuses", async () => {
    useAppStore.getState().setSession("test-jwt-token", {
      id: "u1",
      email: "owner@civilai.dev",
      full_name: "Test Owner",
      global_role: "OWNER",
      license_ref: null,
      jurisdiction: null,
      is_active: true,
      created_at: new Date().toISOString(),
    });

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/health")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: "ok",
              service: "civilai-api",
              version: "0.1.0",
              environment: "development",
              python_version: "3.13.7",
              dependencies: {
                database: { status: "CONNECTED", postgres_version: "16.16", postgis: "ENABLED", postgis_version: "3.4.2" },
                storage: { root: "d:/CivilAI/data/artifacts", exists: true, writable: true },
                opensees_worker: { status: "NOT_CONFIGURED", note: "" },
                photogrammetry_worker: { status: "NOT_CONFIGURED", note: "" },
                llm_provider: { status: "NOT_CONFIGURED", note: "" },
              },
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/modules/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              modules: [
                { id: "projects", name: "Projects", readiness: "WORKING", stage: "Stage 1", summary: "Live CRUD", real_capabilities: [], planned_integrations: [] },
                { id: "bim", name: "BIM Generation", readiness: "PROTOTYPE", stage: "Stage 2", summary: "Deps ready", real_capabilities: [], planned_integrations: [] },
                { id: "structural", name: "Structural Analysis", readiness: "UNAVAILABLE", stage: "Stage 6", summary: "Worker pending", real_capabilities: [], planned_integrations: [] },
                { id: "qto_cost", name: "QTO & Cost", readiness: "PLANNED", stage: "Stage 4", summary: "Schema ready", real_capabilities: [], planned_integrations: [] },
              ],
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "p1",
                project_code: "CIV-COM-0001",
                name: "Commercial Office Pilot",
                building_type: "COMMERCIAL_BUILDING",
                description: "Owner test project",
                design_code_ref: null,
                site_crs_epsg: null,
                default_currency: "USD",
                is_synthetic_demo: true,
                created_at: new Date().toISOString(),
                active_revision_id: "r1",
                active_rev_number: 1,
              },
            ]),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });

    renderApp();
    await waitFor(() => expect(screen.getByText("Commercial Office Pilot")).toBeInTheDocument());
    expect(screen.getByText("CIV-COM-0001")).toBeInTheDocument();
    expect(screen.getByText("Working Modules")).toBeInTheDocument();
    expect(screen.getByText("Prototype Modules")).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Planned").length).toBeGreaterThanOrEqual(2);
  });
});
