# CivilAI — Demonstration Sample Data

> [!WARNING]
> **SYNTHETIC DEMONSTRATION DATA ONLY — NOT FOR CONSTRUCTION, PERMITTING, PROCUREMENT, OR DESIGN.**
> Every file in this folder contains invented sample values created solely to demonstrate CivilAI's UI, API, and validation workflows. Always mark projects created with these files as **Synthetic Demo (`is_synthetic_demo = true`)**.

| File | Module | Purpose |
| :--- | :--- | :--- |
| `demo_commercial_building_inputs.json` | BIM (`generate-concept`) | Explicit input payload for a 3-storey `18m × 12m` RC conceptual frame (`6m × 4m` grid). |
| `demo_commercial_building.ifc` | BIM (`upload` / 3D viewer) | Pre-generated valid IFC4 model (`123` elements, `IfcGrid`, `0` schema validation issues, tagged `PARAMETRIC_GENERATOR_UNVERIFIED`). |
| `demo_site_parcel_utm43n.geojson` | GIS (`import` / `setback`) | Synthetic `100m × 50m` rectangular parcel polygon in projected metric CRS **`EPSG:32643`** (UTM Zone 43N). |
| `demo_cost_rates_usd.json` | QTO & Cost (`cost-catalogs`) | **Synthetic non-market sample unit rates** in USD covering concrete columns/beams/slabs only (deliberately partial so `UNPRICED` warnings are demonstrated). |
| `demo_structural_frame_2d.json` | Structural (`model/validate` & `analyze`) | Opt-in 2D single-bay linear-elastic Euler-Bernoulli portal frame (`is_synthetic_demo: true`). |
