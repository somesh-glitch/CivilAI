"""Unit, GDAL/GeoPandas sample-dataset, and live PostGIS tests for the GIS module."""

from __future__ import annotations

import io
import json
import math
import tempfile
import uuid
import zipfile
from pathlib import Path

import geopandas as gpd
import pyproj
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from sqlalchemy import text

from app.core.db import engine, probe_database
from app.core.errors import CivilAIError, register_exception_handlers
from app.core.ids import new_uuid7
from app.main import app as main_app
from app.modules.gis.router import router as gis_router
from app.modules.gis.schemas import (
    CoordinateTransformRequest,
    GisFeatureCollectionResponse,
    SetbackCheckRequest,
)
from app.modules.gis.service import (
    get_gis_capabilities,
    inspect_spatial_file,
    run_setback_check,
    transform_geojson_coordinates,
)
from app.shared.enums import ModuleName, ValidationStatus


def _rect_geojson(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
    }


def _rect_polygon_wgs84_from_utm43n(x0: float, y0: float, x1: float, y1: float) -> Polygon:
    to_wgs84 = pyproj.Transformer.from_crs("EPSG:32643", "EPSG:4326", always_xy=True)
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return Polygon([to_wgs84.transform(x, y) for x, y in pts])


def _make_gpkg_bytes(gdf: gpd.GeoDataFrame) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "sample_site.gpkg"
        gdf.to_file(out, driver="GPKG", engine="pyogrio")
        return out.read_bytes()


def _make_shapefile_zip_bytes(gdf: gpd.GeoDataFrame, *, include_prj: bool = True) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "sample_parcel.shp"
        gdf.to_file(out, driver="ESRI Shapefile", engine="pyogrio")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in Path(td).iterdir():
                if not include_prj and p.suffix.lower() == ".prj":
                    continue
                zf.write(p, arcname=p.name)
        return buf.getvalue()


def _db_available() -> bool:
    return probe_database().get("status") == "CONNECTED"


def test_refuses_geographic_epsg_4326_for_metric_calc() -> None:
    req = SetbackCheckRequest(
        parcel_geojson=_rect_geojson(77.0, 12.0, 77.001, 12.001),
        footprint_geojson=_rect_geojson(77.0002, 12.0002, 77.0008, 12.0008),
        source_epsg=4326,
        projected_epsg=4326,
        min_setback_m=3.0,
    )
    with pytest.raises(CivilAIError) as exc_info:
        run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "PROJECTED_CRS_REQUIRED"


def test_exact_metric_rectangle_parcel_epsg_32643() -> None:
    # Known sample: 100 m x 50 m parcel in UTM Zone 43N (EPSG:32643)
    parcel = _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0)
    # 80 m x 30 m footprint centred with exactly 10 m clearance on every side
    footprint = _rect_geojson(500010.0, 1400010.0, 500090.0, 1400040.0)

    req = SetbackCheckRequest(
        parcel_geojson=parcel,
        footprint_geojson=footprint,
        source_epsg=32643,
        projected_epsg=32643,
        min_setback_m=6.0,
        verified_by_user=True,
    )
    env, fp_wgs84 = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert env.module == ModuleName.GIS
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert "SP 7:2026" in (env.standard_ref or "")
    assert "disclaimer only" in (env.standard_ref or "").lower()
    assert len(env.inputs_hash) == 64
    assert isinstance(fp_wgs84, Polygon)

    assert math.isclose(env.outputs["area_m2"].value, 5000.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["perimeter_m"].value, 300.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["footprint_area_m2"].value, 2400.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["footprint_perimeter_m"].value, 220.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["min_clearance_m"].value, 10.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["encroachment_area_m2"].value, 0.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["coverage_ratio"].value, 0.48, rel_tol=0.0, abs_tol=1e-9)
    assert env.outputs["is_within_parcel"].value is True
    assert env.outputs["is_within_setbacks"].value is True


def test_wgs84_to_utm_transformation_matches_projected_result() -> None:
    parcel_utm = _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0)
    footprint_utm = _rect_geojson(500005.0, 1400005.0, 500095.0, 1400045.0)
    to_wgs84 = pyproj.Transformer.from_crs("EPSG:32643", "EPSG:4326", always_xy=True)

    def convert(poly: dict) -> dict:
        ring = [list(to_wgs84.transform(x, y)) for x, y in poly["coordinates"][0]]
        return {"type": "Polygon", "coordinates": [ring]}

    req = SetbackCheckRequest(
        parcel_geojson=convert(parcel_utm),
        footprint_geojson=convert(footprint_utm),
        source_epsg=4326,
        projected_epsg=32643,
        min_setback_m=8.0,
    )
    env, _ = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert math.isclose(env.outputs["area_m2"].value, 5000.0, rel_tol=1e-5)
    assert math.isclose(env.outputs["min_clearance_m"].value, 5.0, abs_tol=1e-3)
    assert env.outputs["is_within_parcel"].value is True
    assert env.outputs["is_within_setbacks"].value is False
    warning_codes = {w.code for w in env.warnings}
    assert "CRS_TRANSFORMED" in warning_codes
    assert "SETBACK_VIOLATION" in warning_codes


def test_out_of_bounds_footprint_returns_not_within_parcel() -> None:
    parcel = _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0)
    footprint = _rect_geojson(500080.0, 1400010.0, 500120.0, 1400030.0)

    req = SetbackCheckRequest(
        parcel_geojson=parcel,
        footprint_geojson=footprint,
        source_epsg=32643,
        projected_epsg=32643,
        min_setback_m=0.0,
    )
    env, _ = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert env.outputs["is_within_parcel"].value is False
    assert env.outputs["is_within_setbacks"].value is False
    assert math.isclose(env.outputs["min_clearance_m"].value, 0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["encroachment_area_m2"].value, 400.0, abs_tol=1e-9)
    assert any(w.code == "FOOTPRINT_OUTSIDE_PARCEL" for w in env.warnings)


def test_self_intersecting_bowtie_polygon_rejected() -> None:
    bowtie = {
        "type": "Polygon",
        "coordinates": [
            [
                [500000.0, 1400000.0],
                [500050.0, 1400050.0],
                [500050.0, 1400000.0],
                [500000.0, 1400050.0],
                [500000.0, 1400000.0],
            ]
        ],
    }
    valid_fp = _rect_geojson(500010.0, 1400010.0, 500020.0, 1400020.0)

    req = SetbackCheckRequest(
        parcel_geojson=bowtie,
        footprint_geojson=valid_fp,
        source_epsg=32643,
        projected_epsg=32643,
        min_setback_m=1.0,
    )
    with pytest.raises(CivilAIError) as exc_info:
        run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "INVALID_GEOMETRY"


def test_coordinate_range_mismatch_rejected() -> None:
    # UTM metre coordinates mistakenly declared as EPSG:4326
    req = SetbackCheckRequest(
        parcel_geojson=_rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0),
        footprint_geojson=_rect_geojson(500010.0, 1400010.0, 500090.0, 1400040.0),
        source_epsg=4326,
        projected_epsg=32643,
        min_setback_m=3.0,
    )
    with pytest.raises(CivilAIError) as exc_info:
        run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "COORDINATE_RANGE_INVALID"


def test_inspect_geojson_never_silently_assumes_crs() -> None:
    poly = _rect_polygon_wgs84_from_utm43n(500000.0, 1400000.0, 500100.0, 1400050.0)
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Plot A"},
                "geometry": json.loads(gpd.GeoSeries([poly]).to_json())["features"][0]["geometry"],
            }
        ],
    }
    inspected = inspect_spatial_file(filename="plot_a.geojson", data=json.dumps(payload).encode("utf-8"))
    assert inspected.detected_driver == "GeoJSON"
    assert inspected.crs_source == "MISSING"
    assert inspected.detected_crs is None
    assert inspected.feature_count == 1
    assert inspected.validation.valid_count == 1
    assert any("NEVER assumes a CRS" in w for w in inspected.warnings)


def test_inspect_gpkg_and_shapefile_with_and_without_prj() -> None:
    poly_utm = Polygon(
        [(500000.0, 1400000.0), (500100.0, 1400000.0), (500100.0, 1400050.0), (500000.0, 1400050.0), (500000.0, 1400000.0)]
    )
    gdf = gpd.GeoDataFrame([{"name": "Known Site"}], geometry=[poly_utm], crs="EPSG:32643")

    gpkg_info = inspect_spatial_file(filename="known.gpkg", data=_make_gpkg_bytes(gdf))
    assert gpkg_info.detected_driver == "GPKG"
    assert gpkg_info.crs_source == "EMBEDDED"
    assert gpkg_info.detected_crs is not None
    assert gpkg_info.detected_crs.epsg == 32643
    assert gpkg_info.validation.valid_count == 1
    assert gpkg_info.utm_suggestion is not None
    assert gpkg_info.utm_suggestion.suggested_epsg == 32643

    shp_with_prj = inspect_spatial_file(
        filename="parcel.zip",
        data=_make_shapefile_zip_bytes(gdf, include_prj=True),
    )
    assert shp_with_prj.detected_driver == "ESRI Shapefile"
    assert shp_with_prj.crs_source == "EMBEDDED"
    assert shp_with_prj.detected_crs is not None
    assert shp_with_prj.detected_crs.epsg == 32643

    shp_no_prj = inspect_spatial_file(
        filename="parcel_noprj.zip",
        data=_make_shapefile_zip_bytes(gdf, include_prj=False),
    )
    assert shp_no_prj.detected_driver == "ESRI Shapefile"
    assert shp_no_prj.crs_source == "MISSING"
    assert shp_no_prj.detected_crs is None


def test_invalid_file_formats_and_corrupt_archives_rejected() -> None:
    with pytest.raises(CivilAIError) as exc1:
        inspect_spatial_file(filename="bad.txt", data=b"not a map")
    assert exc1.value.error_code == "UNSUPPORTED_FILE_FORMAT"

    with pytest.raises(CivilAIError) as exc2:
        inspect_spatial_file(filename="bad.geojson", data=b"{not-valid-json")
    assert exc2.value.error_code == "INVALID_GEOJSON"

    with pytest.raises(CivilAIError) as exc3:
        inspect_spatial_file(filename="corrupt.zip", data=b"PK-not-a-zip")
    assert exc3.value.error_code == "INVALID_ARCHIVE"


def test_coordinate_transform_endpoint_logic_and_honest_capabilities() -> None:
    # Known exact round-trip: UTM 43N -> WGS84 -> UTM 43N
    utm_rect = _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0)
    to_wgs = transform_geojson_coordinates(
        CoordinateTransformRequest(geojson=utm_rect, source_epsg=32643, target_epsg=4326)
    )
    assert to_wgs.target_crs.epsg == 4326
    assert to_wgs.area_m2 is None  # Must NOT report metric area in EPSG:4326!
    assert to_wgs.perimeter_m is None

    back_utm = transform_geojson_coordinates(
        CoordinateTransformRequest(geojson=to_wgs.transformed_geojson, source_epsg=4326, target_epsg=32643)
    )
    assert back_utm.target_crs.epsg == 32643
    assert back_utm.area_m2 is not None
    assert math.isclose(back_utm.area_m2, 5000.0, rel_tol=1e-5)
    assert back_utm.perimeter_m is not None
    assert math.isclose(back_utm.perimeter_m, 300.0, rel_tol=1e-5)

    caps = get_gis_capabilities()
    assert caps.supported_vector_drivers["GeoJSON"] != "UNAVAILABLE"
    assert caps.supported_vector_drivers["GPKG"] != "UNAVAILABLE"
    assert caps.supported_vector_drivers["ESRI Shapefile"] != "UNAVAILABLE"
    analysis_map = {a.id: a.status for a in caps.analyses}
    assert analysis_map["terrain_analysis"] == "UNAVAILABLE"
    assert analysis_map["flood_analysis"] == "UNAVAILABLE"
    assert analysis_map["geotechnical_suitability"] == "UNAVAILABLE"


def test_router_exposes_expected_routes_and_honest_501() -> None:
    route_methods = {(r.path, frozenset(r.methods)) for r in gis_router.routes if hasattr(r, "methods")}
    prefix = "/api/v1/projects/{project_id}/revisions/{revision_id}/gis"
    assert any(path == f"{prefix}/capabilities" and "GET" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/crs/inspect" and "POST" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/parcels/upload" and "POST" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/parcels/import" and "POST" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/transform" and "POST" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/footprints/check" and "POST" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/features" and "GET" in methods for path, methods in route_methods)
    assert any(path == f"{prefix}/external-hazards" and "POST" in methods for path, methods in route_methods)

    empty_fc = GisFeatureCollectionResponse()
    assert empty_fc.type == "FeatureCollection"
    assert empty_fc.features == []

    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(gis_router)
    client = TestClient(test_app)

    res = client.post(f"/api/v1/projects/{new_uuid7()}/revisions/{new_uuid7()}/gis/external-hazards")
    assert res.status_code == 501
    assert res.json()["error_code"] == "INTEGRATION_NOT_CONFIGURED"


@pytest.mark.skipif(not _db_available(), reason="Live PostgreSQL + PostGIS instance is not reachable")
def test_live_postgis_gis_workspace_end_to_end() -> None:
    client = TestClient(main_app)
    suffix = uuid.uuid4().hex[:8]
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"gis-{suffix}@civilai.dev",
            "full_name": "GIS Test Engineer",
            "password": "TestPassword!234",
            "global_role": "OWNER",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    hdr = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    r_proj = client.post(
        "/api/v1/projects",
        headers=hdr,
        json={
            "project_code": f"GIS-{suffix.upper()}",
            "name": "GIS PostGIS Verification Project",
            "is_synthetic_demo": True,
        },
    )
    assert r_proj.status_code == 201, r_proj.text
    pid = r_proj.json()["id"]
    rid = r_proj.json()["active_revision_id"]
    base = f"/api/v1/projects/{pid}/revisions/{rid}/gis"

    # 1. GeoJSON without CRS & without source_epsg MUST fail with MISSING_CRS
    no_crs_gj = {
        "name": "Missing CRS Plot",
        "geojson": _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0),
        "projected_epsg": 32643,
        "is_synthetic_demo": True,
    }
    r_miss = client.post(f"{base}/parcels/import", headers=hdr, json=no_crs_gj)
    assert r_miss.status_code == 400
    assert r_miss.json()["error_code"] == "MISSING_CRS"

    # 2. Import actual parcel from known GPKG file (GDAL/pyogrio)
    poly_utm = Polygon(
        [(500000.0, 1400000.0), (500100.0, 1400000.0), (500100.0, 1400050.0), (500000.0, 1400050.0), (500000.0, 1400000.0)]
    )
    gpkg_bytes = _make_gpkg_bytes(gpd.GeoDataFrame([{"name": "Survey Parcel A"}], geometry=[poly_utm], crs="EPSG:32643"))
    r_up = client.post(
        f"{base}/parcels/upload",
        headers=hdr,
        files={"file": ("survey_a.gpkg", gpkg_bytes, "application/geopackage+sqlite3")},
        data={"projected_epsg": "32643", "is_synthetic_demo": "false"},
    )
    assert r_up.status_code == 201, r_up.text
    up_body = r_up.json()
    assert up_body["data_origin"] == "USER_UPLOAD"
    assert up_body["is_synthetic_demo"] is False
    assert math.isclose(up_body["parcels"][0]["area_m2"], 5000.0, abs_tol=1e-2)
    actual_parcel_id = up_body["parcels"][0]["parcel_id"]

    # 3. Import clearly tagged SYNTHETIC_DEMO parcel via GeoJSON paste
    r_demo = client.post(
        f"{base}/parcels/import",
        headers=hdr,
        json={
            "name": "Demo Sample Parcel",
            "geojson": _rect_geojson(500150.0, 1400000.0, 500250.0, 1400050.0),
            "source_epsg": 32643,
            "projected_epsg": 32643,
            "is_synthetic_demo": True,
        },
    )
    assert r_demo.status_code == 201, r_demo.text
    assert r_demo.json()["data_origin"] == "SYNTHETIC_DEMO"

    # 4. Run setback check against persisted parcel and persist footprint
    r_chk = client.post(
        f"{base}/footprints/check",
        headers=hdr,
        json={
            "parcel_id": actual_parcel_id,
            "footprint_geojson": _rect_geojson(500010.0, 1400010.0, 500090.0, 1400040.0),
            "source_epsg": 32643,
            "projected_epsg": 32643,
            "min_setback_m": 6.0,
            "footprint_name": "Main Block Footprint",
            "persist_footprint": True,
        },
    )
    assert r_chk.status_code == 200, r_chk.text
    chk = r_chk.json()
    assert chk["outputs"]["is_within_parcel"]["value"] is True
    assert chk["outputs"]["is_within_setbacks"]["value"] is True
    assert math.isclose(chk["outputs"]["min_clearance_m"]["value"], 10.0, abs_tol=1e-2)

    # 5. FeatureCollection cleanly distinguishes actual vs demo & honest limitations
    r_fc = client.get(f"{base}/features", headers=hdr)
    assert r_fc.status_code == 200, r_fc.text
    fc = r_fc.json()
    assert fc["metadata"]["actual_parcel_count"] == 1
    assert fc["metadata"]["demo_parcel_count"] == 1
    assert fc["metadata"]["actual_footprint_count"] == 1
    assert fc["metadata"]["has_synthetic_demo_data"] is True
    assert fc["metadata"]["terrain_analysis_available"] is False
    assert fc["metadata"]["flood_analysis_available"] is False
    assert fc["metadata"]["geotechnical_suitability_available"] is False

    # 6. Verify PostGIS actually stored metric area cleanly via SQL
    with engine.connect() as conn:
        st_area = conn.execute(
            text("SELECT ST_Area(geom_projected) FROM gis_parcels WHERE id = :pid"),
            {"pid": actual_parcel_id},
        ).scalar_one()
    assert math.isclose(float(st_area), 5000.0, abs_tol=1e-2)

    # Soft-archive test project (preserving append-only audit trail)
    assert client.delete(f"/api/v1/projects/{pid}", headers=hdr).status_code == 200
