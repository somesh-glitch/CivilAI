import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BimWorkspace } from "./BimWorkspace";
import { ConceptGeneratorForm } from "./ConceptGeneratorForm";
import { ElementDossier } from "./ElementDossier";
import type { BimElement } from "./types";

describe("BimWorkspace", () => {
  it("renders empty state when no revisionId is selected", () => {
    render(
      <BimWorkspace
        projectId="0194f2a0-1000-7000-8000-000000000001"
        revisionId={null}
        token="test-token"
      />,
    );

    expect(screen.getByText(/no revision selected/i)).toBeInTheDocument();
    expect(screen.getByText(/select a project revision/i)).toBeInTheDocument();
  });
});

describe("ConceptGeneratorForm", () => {
  it("shows PARAMETRIC_GENERATOR_UNVERIFIED disclaimer and identifies missing required fields", async () => {
    const onSubmit = vi.fn();
    render(<ConceptGeneratorForm onSubmit={onSubmit} />);

    expect(screen.getByText("PARAMETRIC_GENERATOR_UNVERIFIED")).toBeInTheDocument();
    expect(screen.getByText(/not an approved structural design/i)).toBeInTheDocument();

    // Ensure numeric fields start blank (no hidden defaults).
    expect(screen.getByLabelText(/building width x/i)).toHaveValue(null);
    expect(screen.getByLabelText(/grid spacing x/i)).toHaveValue(null);
    expect(screen.getByLabelText(/number of floors/i)).toHaveValue(null);

    fireEvent.click(screen.getByRole("button", { name: /generate conceptual ifc4/i }));

    await waitFor(() => {
      expect(screen.getByText(/missing required inputs:/i)).toBeInTheDocument();
      expect(screen.getByText(/building name is required/i)).toBeInTheDocument();
      expect(screen.getByText(/grid spacing x \(m\) is required/i)).toBeInTheDocument();
      expect(screen.getByText(/slab thickness \(m\) is required/i)).toBeInTheDocument();
    });
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("rejects zero/negative dimensions and inconsistent grid spacing", async () => {
    const onSubmit = vi.fn();
    render(<ConceptGeneratorForm onSubmit={onSubmit} />);

    fireEvent.change(screen.getByLabelText(/building name/i), { target: { value: "Bad Grid Tower" } });
    fireEvent.change(screen.getByLabelText(/building width x/i), { target: { value: "18" } });
    fireEvent.change(screen.getByLabelText(/building length y/i), { target: { value: "12" } });
    fireEvent.change(screen.getByLabelText(/grid spacing x/i), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText(/grid spacing y/i), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText(/number of floors/i), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText(/floor-to-floor height/i), { target: { value: "3.5" } });
    fireEvent.change(screen.getByLabelText(/column width/i), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText(/column depth/i), { target: { value: "0.45" } });
    fireEvent.change(screen.getByLabelText(/beam width/i), { target: { value: "0.3" } });
    fireEvent.change(screen.getByLabelText(/beam depth/i), { target: { value: "0.55" } });
    fireEvent.change(screen.getByLabelText(/slab thickness/i), { target: { value: "0.2" } });

    fireEvent.click(screen.getByRole("button", { name: /generate conceptual ifc4/i }));

    await waitFor(() => {
      expect(screen.getByText(/must be an exact whole multiple/i)).toBeInTheDocument();
      expect(screen.getByText(/column width \(m\) must be greater than 0/i)).toBeInTheDocument();
    });
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("submits explicit user inputs with grid spacing without inventing hidden defaults", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<ConceptGeneratorForm onSubmit={onSubmit} />);

    fireEvent.change(screen.getByLabelText(/building name/i), { target: { value: "Tower A" } });
    fireEvent.change(screen.getByLabelText(/building width x/i), { target: { value: "18" } });
    fireEvent.change(screen.getByLabelText(/building length y/i), { target: { value: "12" } });
    fireEvent.change(screen.getByLabelText(/grid spacing x/i), { target: { value: "6" } });
    fireEvent.change(screen.getByLabelText(/grid spacing y/i), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText(/number of floors/i), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText(/floor-to-floor height/i), { target: { value: "3.5" } });
    fireEvent.change(screen.getByLabelText(/column width/i), { target: { value: "0.45" } });
    fireEvent.change(screen.getByLabelText(/column depth/i), { target: { value: "0.45" } });
    fireEvent.change(screen.getByLabelText(/beam width/i), { target: { value: "0.3" } });
    fireEvent.change(screen.getByLabelText(/beam depth/i), { target: { value: "0.55" } });
    fireEvent.change(screen.getByLabelText(/slab thickness/i), { target: { value: "0.2" } });

    expect(screen.getByText(/3 bays \(4 grid lines along x\)/i)).toBeInTheDocument();
    expect(screen.getByText(/3 bays \(4 grid lines along y\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /generate conceptual ifc4/i }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });
    expect(onSubmit).toHaveBeenCalledWith({
      name: "Tower A",
      footprint_width_m: 18,
      footprint_length_m: 12,
      grid_spacing_x_m: 6,
      grid_spacing_y_m: 4,
      bays_x: 3,
      bays_y: 3,
      storey_count: 4,
      storey_height_m: 3.5,
      column_width_m: 0.45,
      column_depth_m: 0.45,
      beam_width_m: 0.3,
      beam_depth_m: 0.55,
      slab_thickness_m: 0.2,
      concrete_grade_label: null,
    });
  });
});

describe("ElementDossier", () => {
  it("displays element_id, ifc_global_id, category, and validation_status", () => {
    const sample: BimElement = {
      element_id: "0194f2a1-0000-7000-8000-000000000105",
      ifc_global_id: "2O2Fr$t4X7Zf8NOew3FNr2",
      ifc_class: "IfcColumn",
      category: "Column",
      name: "C1-L1",
      storey_name: "Level 1",
      material_name: "Concrete C30/37",
      change_type: "ADDED",
      validation_status: "ENGINEER_REVIEW_REQUIRED",
      data_origin: "PARAMETRIC_GENERATOR_UNVERIFIED",
      properties_json: { Pset_ColumnCommon: { IsExternal: false } },
      qto_json: { NetVolume: 0.70875 },
    };

    render(<ElementDossier element={sample} />);

    expect(screen.getByText("0194f2a1-0000-7000-8000-000000000105")).toBeInTheDocument();
    expect(screen.getByText("2O2Fr$t4X7Zf8NOew3FNr2")).toBeInTheDocument();
    expect(screen.getAllByText("Column").length).toBeGreaterThan(0);
    expect(screen.getByText("Engineer Review Required")).toBeInTheDocument();
    expect(screen.getAllByText(/PARAMETRIC_GENERATOR_UNVERIFIED/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Level 1")).toBeInTheDocument();
    expect(screen.getByText("Concrete C30/37")).toBeInTheDocument();
    expect(screen.getByText("NetVolume")).toBeInTheDocument();
  });
});
