import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ResultClassificationBadge } from "./ResultClassificationBadge";
import { StructuralWorkspace } from "./StructuralWorkspace";

const MOCK_ENGINES = {
  python_version: "3.13.7",
  active_engines: [
    {
      id: "dsm_2d_euler_bernoulli",
      name: "2D Direct Stiffness Method (Euler-Bernoulli Frame/Beam)",
      status: "AVAILABLE",
      software_engine: "numpy==2.6.0;scipy==1.18.1;pint==0.26.2;dsm_2d_euler_bernoulli",
      capabilities: ["Multi-member 2D plane frames"],
      limitations: ["Does NOT perform code capacity design"],
    },
  ],
  openseespy: {
    available: false,
    status: "UNAVAILABLE",
    package_installed: false,
    worker_url_configured: false,
    python_version: "3.13.7",
    required_windows_python: "3.12",
    reason: "Active runtime is Python 3.13.7 on Windows x64; openseespywin requires Python 3.12.",
    recommended_integration: "Deploy an isolated Python 3.12 worker.",
    endpoint_behavior: "Returns HTTP 501 INTEGRATION_NOT_CONFIGURED.",
  },
  code_design: {
    available: false,
    status: "UNAVAILABLE",
    reason: "Code design checks are not implemented.",
    endpoint_behavior: "Returns HTTP 501 INTEGRATION_NOT_CONFIGURED.",
  },
};

const MOCK_DEMOS = [
  {
    id: "demo-simply-supported-beam",
    title: "Simply Supported Beam (L = 6 m, w = 15 kN/m)",
    classification: "DEMONSTRATION",
    scope_note: "Scoped textbook demonstration.",
    reference_source: "Euler-Bernoulli",
    reference_expectations: { max_moment_kn_m: 67.5 },
    model: {
      model_name: "DEMONSTRATION — Simply Supported Beam (L = 6 m)",
      description: "Synthetic demo",
      design_code_note: null,
      is_synthetic_demo: true,
      demo_label: "DEMONSTRATION_SIMPLY_SUPPORTED_BEAM",
      verified_by_user: false,
      materials: [
        {
          id: "MAT-DEMO-C30",
          name: "Demo Material",
          elastic_modulus_value: 30,
          elastic_modulus_unit: "GPa",
        },
      ],
      sections: [
        {
          id: "SEC-DEMO-B1",
          name: "Demo Section",
          area_value: 0.15,
          area_unit: "m**2",
          inertia_value: 8e-4,
          inertia_unit: "m**4",
        },
      ],
      nodes: [
        {
          id: "N1",
          x_value: 0,
          y_value: 0,
          coord_unit: "m",
          restraint_ux: true,
          restraint_uy: true,
          restraint_rz: false,
        },
        {
          id: "N2",
          x_value: 6,
          y_value: 0,
          coord_unit: "m",
          restraint_ux: false,
          restraint_uy: true,
          restraint_rz: false,
        },
      ],
      members: [
        {
          id: "M1",
          start_node_id: "N1",
          end_node_id: "N2",
          material_id: "MAT-DEMO-C30",
          section_id: "SEC-DEMO-B1",
        },
      ],
      nodal_loads: [],
      member_loads: [
        {
          id: "L1",
          member_id: "M1",
          w_value: -15,
          load_unit: "kN/m",
          direction: "GLOBAL_Y",
          load_type: "OTHER",
        },
      ],
    },
  },
];

const MOCK_VALIDATION_OK = {
  is_valid: true,
  ready_for_analysis: true,
  stage: "INPUT_VALIDATION",
  node_count: 2,
  member_count: 1,
  material_count: 1,
  section_count: 1,
  load_count: 1,
  dof_count: 6,
  free_dof_count: 3,
  restrained_dof_count: 3,
  stiffness_condition_number: 12.4,
  checks_passed: ["All physical quantities passed Pint dimensionality validation."],
  errors: [],
  warnings: [],
  normalized_summary: {},
};

const MOCK_RUN_ENV = {
  calc_run_id: "run-001",
  project_id: "proj-1",
  revision_id: "rev-1",
  module: "structural",
  method_name: "direct_stiffness_2d_euler_bernoulli",
  method_version: "1.0.0",
  standard_ref: null,
  software_engine: "numpy==2.6.0;scipy==1.18.1;pint==0.26.2;dsm_2d_euler_bernoulli",
  inputs: {
    model_name: { value: "DEMONSTRATION — Simply Supported Beam (L = 6 m)" },
    materials: { value: MOCK_DEMOS[0].model.materials },
    sections: { value: MOCK_DEMOS[0].model.sections },
    nodes: { value: MOCK_DEMOS[0].model.nodes, verified_by_user: false },
    members: { value: MOCK_DEMOS[0].model.members },
    nodal_loads: { value: [] },
    member_loads: { value: MOCK_DEMOS[0].model.member_loads },
  },
  outputs: {
    result_classification: { value: "DEMONSTRATION" },
    equilibrium: {
      value: {
        sum_fx_residual_kn: 0,
        sum_fy_residual_kn: 0,
        sum_m_origin_residual_kn_m: 0,
        passed: true,
      },
    },
    support_reactions: {
      value: {
        N1: { rx_kn: 0, ry_kn: 45, rmz_kn_m: 0, restraint_ux: true, restraint_uy: true, restraint_rz: false },
        N2: { rx_kn: 0, ry_kn: 45, rmz_kn_m: 0, restraint_ux: false, restraint_uy: true, restraint_rz: false },
      },
    },
    node_displacements: {
      value: {
        N1: { x_m: 0, y_m: 0, ux_mm: 0, uy_mm: 0, rz_mrad: -5.625, rz_rad: -0.005625 },
        N2: { x_m: 6, y_m: 0, ux_mm: 0, uy_mm: 0, rz_mrad: 5.625, rz_rad: 0.005625 },
      },
    },
    member_results: {
      value: {
        M1: {
          label: "M1",
          start_node_id: "N1",
          end_node_id: "N2",
          material_id: "MAT-DEMO-C30",
          section_id: "SEC-DEMO-B1",
          linked_element_id: null,
          length_m: 6,
          angle_deg: 0,
          end_forces_local: {
            start_axial_kn: 0,
            start_shear_kn: 45,
            start_moment_kn_m: 0,
            end_axial_kn: 0,
            end_shear_kn: 45,
            end_moment_kn_m: 0,
          },
          max_abs_axial_kn: 0,
          max_abs_shear_kn: 45,
          max_positive_moment_kn_m: 67.5,
          min_negative_moment_kn_m: 0,
          max_abs_moment_kn_m: 67.5,
          midspan_deflection_mm: -10.546875,
          diagrams: [
            { x_m: 0, xi: 0, axial_kn: 0, shear_kn: 45, moment_kn_m: 0, local_deflection_mm: 0, global_ux_mm: 0, global_uy_mm: 0 },
            { x_m: 3, xi: 0.5, axial_kn: 0, shear_kn: 0, moment_kn_m: 67.5, local_deflection_mm: -10.546875, global_ux_mm: 0, global_uy_mm: -10.546875 },
            { x_m: 6, xi: 1, axial_kn: 0, shear_kn: -45, moment_kn_m: 0, local_deflection_mm: 0, global_ux_mm: 0, global_uy_mm: 0 },
          ],
        },
      },
    },
  },
  assumptions: ["Linear-elastic 2D Euler-Bernoulli"],
  limitations: ["No code design checks"],
  warnings: [{ code: "NO_CODE_DESIGN_CHECK", message: "Analysis only." }],
  inputs_hash: "a".repeat(64),
  is_safety_critical: true,
  is_synthetic_demo: true,
  validation_status: "ENGINEER_REVIEW_REQUIRED",
  stale_reason: null,
  linked_element_ids: [],
  executed_by: "u1",
  executed_at: new Date().toISOString(),
  approvals: [],
};

describe("StructuralWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/structural/engines")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_ENGINES), { status: 200 }));
      }
      if (url.includes("/structural/demonstrations")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_DEMOS), { status: 200 }));
      }
      if (url.includes("/structural/runs/run-001/report")) {
        return Promise.resolve(new Response("<h1>CivilAI Report</h1>", { status: 200 }));
      }
      if (url.includes("/structural/runs")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes("/elements")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes("/model/validate")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_VALIDATION_OK), { status: 200 }));
      }
      if (url.includes("/model/analyze")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_RUN_ENV), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });
  });

  it("renders all four required result classification labels", () => {
    render(
      <div>
        <ResultClassificationBadge classification="DEMONSTRATION" />
        <ResultClassificationBadge classification="CALCULATED" />
        <ResultClassificationBadge classification="INDEPENDENTLY_CHECKED" />
        <ResultClassificationBadge classification="ENGINEER_APPROVED" />
      </div>,
    );
    expect(screen.getByText("Demonstration")).toBeInTheDocument();
    expect(screen.getByText("Calculated")).toBeInTheDocument();
    expect(screen.getByText("Independently checked")).toBeInTheDocument();
    expect(screen.getByText("Engineer approved")).toBeInTheDocument();
  });

  it("separates all 5 stages and starts with empty model (no invented inputs)", async () => {
    render(
      <StructuralWorkspace
        projectId="proj-1"
        revisionId="rev-1"
        token="tok"
        userRole="OWNER"
      />,
    );

    await waitFor(() => expect(screen.getByText(/Load Demo: SS Beam/i)).toBeInTheDocument());
    expect(screen.getByText("Model Preparation")).toBeInTheDocument();
    expect(screen.getByText("Input Validation")).toBeInTheDocument();
    expect(screen.getByText("Analysis Engine")).toBeInTheDocument();
    expect(screen.getByText("Results & Report")).toBeInTheDocument();
    expect(screen.getByText("Review & Approval")).toBeInTheDocument();

    // Starts honestly empty
    expect(screen.getByText(/No structural nodes entered yet/i)).toBeInTheDocument();
    expect(screen.getByText(/Analysis Only — No Design Code Compliance Claimed/i)).toBeInTheDocument();
  });

  it("loads opt-in demonstration, validates, analyzes, previews report, and enforces ENGINEER role gate", async () => {
    render(
      <StructuralWorkspace
        projectId="proj-1"
        revisionId="rev-1"
        token="tok"
        userRole="OWNER"
      />,
    );

    await waitFor(() => expect(screen.getByText(/Load Demo: SS Beam/i)).toBeInTheDocument());
    fireEvent.click(screen.getByText(/Load Demo: SS Beam/i));
    expect(screen.getByText(/Scoped synthetic demonstration model loaded/i)).toBeInTheDocument();

    // Stage 2 validation
    fireEvent.click(screen.getByText("Input Validation"));
    fireEvent.click(screen.getByText("Validate Model Inputs"));
    await waitFor(() =>
      expect(screen.getByText(/Validation PASSED/i)).toBeInTheDocument(),
    );

    // Stage 3 engine displays honest OpenSeesPy unavailability & runs DSM
    fireEvent.click(screen.getByText("Analysis Engine"));
    expect(screen.getByText(/OpenSeesPy FEA Integration/i)).toBeInTheDocument();
    expect(screen.getByText(/openseespywin requires Python 3.12/i)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Run NumPy \/ SciPy 2D DSM Analysis/i));

    // Stage 4 results & report
    await waitFor(() =>
      expect(screen.getByText(/Global Static Equilibrium Check: PASSED/i)).toBeInTheDocument(),
    );
    expect(screen.getByText("67.500")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Preview HTML Report/i));
    await waitFor(() =>
      expect(screen.getByTitle("Structural calculation report preview")).toBeInTheDocument(),
    );

    // Stage 5 approval gate blocks OWNER
    fireEvent.click(screen.getByText("Review & Approval"));
    expect(screen.getByText(/Your active role is/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Record Append-Only Decision/i })).toBeDisabled();
  });
});
