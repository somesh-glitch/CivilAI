export type GisDataOrigin =
  | "USER_UPLOAD"
  | "USER_MANUAL_INPUT"
  | "PARAMETRIC_GENERATOR_UNVERIFIED"
  | "SYNTHETIC_DEMO"
  | "EXTERNAL_INTEGRATION";

export interface GeoJsonGeometry {
  type: string;
  coordinates: unknown;
}

export interface CrsInfo {
  epsg: number | null;
  name: string;
  authority: string | null;
  is_projected: boolean;
  is_geographic: boolean;
  axis_units: string[];
  is_metric: boolean;
  wkt: string | null;
}

export interface UtmSuggestion {
  suggested_epsg: number;
  zone_name: string;
  note: string;
}

export interface GeometryValidationSummary {
  feature_count: number;
  valid_count: number;
  invalid_count: number;
  geometry_types: string[];
  issues: string[];
}

export interface CrsInspectResponse {
  filename: string;
  detected_driver: string;
  detected_crs: CrsInfo | null;
  crs_source: "EMBEDDED" | "MISSING" | "UNSUPPORTED";
  feature_count: number;
  geometry_types: string[];
  bbox: number[] | null;
  utm_suggestion: UtmSuggestion | null;
  validation: GeometryValidationSummary;
  warnings: string[];
}

export interface ImportedParcelSummary {
  parcel_id: string;
  name: string;
  source_epsg: number;
  projected_epsg: number;
  area_m2: number;
  perimeter_m: number;
  data_origin: GisDataOrigin;
  is_synthetic_demo: boolean;
  geometry_wgs84: GeoJsonGeometry;
  bbox_wgs84: number[];
  crs_detection_note: string;
  warnings: string[];
}

export interface ParcelImportResponse {
  artifact_id: string | null;
  sha256: string | null;
  driver: string;
  source_crs: CrsInfo;
  projected_crs: CrsInfo;
  parcels: ImportedParcelSummary[];
  validation: GeometryValidationSummary;
  data_origin: GisDataOrigin;
  is_synthetic_demo: boolean;
  warnings: string[];
}

export interface ParcelImportRequest {
  name: string;
  geojson: Record<string, unknown>;
  source_epsg: number | null;
  projected_epsg: number;
  min_setback_m?: number | null;
  allow_crs_override?: boolean;
  is_synthetic_demo: boolean;
  verified_by_user: boolean;
}

export interface CoordinateTransformRequest {
  geojson: Record<string, unknown>;
  source_epsg: number;
  target_epsg: number;
}

export interface CoordinateTransformResponse {
  source_crs: CrsInfo;
  target_crs: CrsInfo;
  transformed_geojson: Record<string, unknown>;
  bbox: number[];
  area_m2: number | null;
  perimeter_m: number | null;
  metric_note: string;
}

export interface GisFeatureProperties {
  feature_type: "parcel" | "footprint";
  name: string;
  source_epsg: number;
  projected_epsg?: number | null;
  area_m2?: number | null;
  perimeter_m?: number | null;
  setback_rules?: Record<string, unknown> | null;
  calc_run_id?: string | null;
  artifact_id?: string | null;
  parcel_id?: string;
  element_id?: string | null;
  min_clearance_m?: number | null;
  is_within_parcel?: boolean | null;
  is_within_setbacks?: boolean | null;
  data_origin: GisDataOrigin;
  is_synthetic_demo: boolean;
  [key: string]: unknown;
}

export interface GisFeature {
  type: "Feature";
  id: string | null;
  geometry: GeoJsonGeometry;
  properties: GisFeatureProperties;
}

export interface GisFeatureCollectionResponse {
  type: "FeatureCollection";
  crs_epsg: number;
  bbox: number[] | null;
  features: GisFeature[];
  metadata: {
    project_id?: string;
    revision_id?: string;
    parcel_count?: number;
    footprint_count?: number;
    actual_parcel_count?: number;
    demo_parcel_count?: number;
    actual_footprint_count?: number;
    demo_footprint_count?: number;
    has_synthetic_demo_data?: boolean;
    terrain_analysis_available?: boolean;
    flood_analysis_available?: boolean;
    geotechnical_suitability_available?: boolean;
    [key: string]: unknown;
  };
}

export interface SetbackCheckRequest {
  parcel_geojson?: Record<string, unknown> | null;
  parcel_id?: string | null;
  footprint_geojson: Record<string, unknown>;
  source_epsg: number;
  projected_epsg: number;
  min_setback_m: number;
  parcel_name?: string | null;
  footprint_name?: string | null;
  persist_footprint?: boolean;
  verified_by_user: boolean;
  is_synthetic_demo: boolean;
}

export interface CalcOutputValue {
  value: unknown;
  unit: string | null;
  formula_note: string | null;
}

export interface CalcWarningItem {
  code: string;
  message: string;
}

export interface GisCalculationEnvelope {
  calc_run_id: string;
  project_id: string;
  revision_id: string;
  module: string;
  method_name: string;
  method_version: string;
  standard_ref: string | null;
  software_engine: string;
  outputs: Record<string, CalcOutputValue>;
  assumptions: string[];
  limitations: string[];
  warnings: CalcWarningItem[];
  inputs_hash: string;
  is_safety_critical: boolean;
  is_synthetic_demo: boolean;
  validation_status: string;
  executed_at: string;
}

export interface AnalysisCapabilityStatus {
  id: string;
  name: string;
  status: "AVAILABLE" | "UNAVAILABLE";
  requires_engineer_review: boolean;
  reason: string;
}

export interface GisCapabilitiesResponse {
  geopandas_version: string;
  shapely_version: string;
  pyproj_version: string;
  pyogrio_version: string;
  gdal_version: string;
  supported_vector_drivers: Record<string, string>;
  rasterio_available: boolean;
  rasterio_version: string | null;
  rasterio_note: string;
  postgis_status: {
    status: string;
    postgres_version?: string | null;
    postgis?: string;
    postgis_version?: string | null;
    detail?: string;
  };
  analyses: AnalysisCapabilityStatus[];
}

export interface GisWorkspaceProps {
  projectId: string;
  revisionId: string | null;
  token: string;
  onDataUpdated?: () => void;
}
