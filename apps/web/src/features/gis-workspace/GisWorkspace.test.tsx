import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GisWorkspace } from "./GisWorkspace";
import type { GisCapabilitiesResponse, GisFeatureCollectionResponse } from "./types";

const mockCaps: GisCapabilitiesResponse = {
  geopandas_version: "1.2.1",
  shapely_version: "2.2.0",
  pyproj_version: "3.8.0",
  pyogrio_version: "0.13.0",
  gdal_version: "3.12.4",
  supported_vector_drivers: {
    GeoJSON: "raw",
    GPKG: "raw",
    "ESRI Shapefile": "raw",
  },
  rasterio_available: false,
  rasterio_version: null,
  rasterio_note: "Not installed. Required only when DEM/raster analysis is added.",
  postgis_status: { status: "CONNECTED", postgis: "ENABLED" },
  analyses: [
    {
      id: "site_boundary_import",
      name: "Site Boundary & GeoJSON Import",
      status: "AVAILABLE",
      requires_engineer_review: false,
      reason: "GeoJSON, GPKG, zipped Shapefile, KML, FlatGeobuf.",
    },
    {
      id: "terrain_analysis",
      name: "Terrain / Slope / Elevation Analysis",
      status: "UNAVAILABLE",
      requires_engineer_review: true,
      reason: "No DEM dataset available.",
    },
    {
      id: "flood_analysis",
      name: "Flood Hazard & Drainage Analysis",
      status: "UNAVAILABLE",
      requires_engineer_review: true,
      reason: "No flood dataset available.",
    },
    {
      id: "geotechnical_suitability",
      name: "Geotechnical Suitability & Soil Assessment",
      status: "UNAVAILABLE",
      requires_engineer_review: true,
      reason: "No borehole dataset available.",
    },
  ],
};

const mockFeatures: GisFeatureCollectionResponse = {
  type: "FeatureCollection",
  crs_epsg: 4326,
  bbox: [77.5, 12.9, 77.51, 12.91],
  features: [
    {
      type: "Feature",
      id: "parcel-actual-1",
      geometry: {
        type: "MultiPolygon",
        coordinates: [
          [
            [
              [77.5, 12.9],
              [77.501, 12.9],
              [77.501, 12.901],
              [77.5, 12.901],
              [77.5, 12.9],
            ],
          ],
        ],
      },
      properties: {
        feature_type: "parcel",
        name: "Surveyed Plot A",
        source_epsg: 4326,
        projected_epsg: 32643,
        area_m2: 12000,
        perimeter_m: 440,
        data_origin: "USER_UPLOAD",
        is_synthetic_demo: false,
      },
    },
    {
      type: "Feature",
      id: "parcel-demo-1",
      geometry: {
        type: "MultiPolygon",
        coordinates: [
          [
            [
              [77.505, 12.905],
              [77.506, 12.905],
              [77.506, 12.906],
              [77.505, 12.906],
              [77.505, 12.905],
            ],
          ],
        ],
      },
      properties: {
        feature_type: "parcel",
        name: "Demo Sample Site",
        source_epsg: 32643,
        projected_epsg: 32643,
        area_m2: 5000,
        perimeter_m: 300,
        data_origin: "SYNTHETIC_DEMO",
        is_synthetic_demo: true,
      },
    },
  ],
  metadata: {
    parcel_count: 2,
    footprint_count: 0,
    actual_parcel_count: 1,
    demo_parcel_count: 1,
    actual_footprint_count: 0,
    demo_footprint_count: 0,
    has_synthetic_demo_data: true,
    terrain_analysis_available: false,
    flood_analysis_available: false,
    geotechnical_suitability_available: false,
  },
};

describe("GisWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/gis/features")) {
          return { ok: true, json: async () => mockFeatures };
        }
        if (url.endsWith("/gis/capabilities")) {
          return { ok: true, json: async () => mockCaps };
        }
        if (url.endsWith("/gis/external-hazards")) {
          return {
            ok: false,
            status: 501,
            json: async () => ({
              error_code: "INTEGRATION_NOT_CONFIGURED",
              message: "Terrain, flood, and geotechnical APIs are not configured.",
            }),
          };
        }
        return { ok: false, status: 404, json: async () => ({ message: "Not found" }) };
      }),
    );
  });

  it("renders actual vs synthetic demo distinction and honest analysis limitations", async () => {
    render(<GisWorkspace projectId="proj-1" revisionId="rev-1" token="tok-1" />);

    await waitFor(() => {
      expect(screen.getAllByText("Surveyed Plot A").length).toBeGreaterThanOrEqual(2);
      expect(screen.getAllByText("Demo Sample Site").length).toBeGreaterThanOrEqual(2);
    });

    expect(screen.getByText(/Terrain analysis, flood analysis, and geotechnical suitability have NOT been performed/i)).toBeInTheDocument();
    expect(screen.getByText(/DEMONSTRATION DATA PRESENT/i)).toBeInTheDocument();

    // Selecting the demo parcel shows its SYNTHETIC DEMO badge in the dossier
    fireEvent.click(screen.getByTestId("map-feature-parcel-demo-1"));
    expect(screen.getAllByText(/SYNTHETIC DEMO/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/5,000 m²/i).length).toBeGreaterThanOrEqual(2);
  });

  it("refuses importing without explicit projected metric CRS", async () => {
    render(<GisWorkspace projectId="proj-1" revisionId="rev-1" token="tok-1" />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Import Boundary/i })).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /Import Boundary/i }));
    fireEvent.click(screen.getByRole("button", { name: /Paste GeoJSON/i }));

    // Submit form directly without filling projected_epsg
    const submitBtn = screen.getByRole("button", { name: /Validate & Import to PostGIS/i });
    const form = submitBtn.closest("form")!;
    fireEvent.submit(form);

    await waitFor(() => {
      const alerts = screen.getAllByRole("alert");
      expect(alerts.some((el) => /PROJECTED_CRS_REQUIRED/i.test(el.textContent ?? ""))).toBe(true);
    });
  });

  it("shows live stack versions and UNAVAILABLE status for terrain, flood, and geotechnical", async () => {
    render(<GisWorkspace projectId="proj-1" revisionId="rev-1" token="tok-1" />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Capabilities & Limits/i })).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /Capabilities & Limits/i }));
    expect(screen.getByText("3.12.4")).toBeInTheDocument();
    expect(screen.getByText("NOT INSTALLED")).toBeInTheDocument();
    expect(screen.getByText(/Terrain \/ Slope \/ Elevation Analysis/i)).toBeInTheDocument();
    expect(screen.getByText(/Flood Hazard & Drainage Analysis/i)).toBeInTheDocument();
    expect(screen.getByText(/Geotechnical Suitability & Soil Assessment/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Probe \/external-hazards/i }));
    await waitFor(() => {
      expect(screen.getByText(/HTTP 501 \(INTEGRATION_NOT_CONFIGURED\)/i)).toBeInTheDocument();
    });
  });
});
