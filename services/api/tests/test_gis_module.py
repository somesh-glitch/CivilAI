"""Unit and route tests for the GIS & Site Intelligence module."""

from __future__ import annotations

import math

import pyproj
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import CivilAIError, register_exception_handlers
from app.core.ids import new_uuid7
from app.modules.gis.router import router as gis_router
from app.modules.gis.schemas import GisFeatureCollectionResponse, SetbackCheckRequest
from app.modules.gis.service import run_setback_check
from app.shared.enums import ModuleName, ValidationStatus


def _rect_geojson(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
    }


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
    # 100 m x 50 m parcel in UTM Zone 43N (EPSG:32643)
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
    env = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert env.module == ModuleName.GIS
    assert env.is_safety_critical is True
    assert env.validation_status == ValidationStatus.ENGINEER_REVIEW_REQUIRED
    assert env.standard_ref is None
    assert len(env.inputs_hash) == 64

    assert math.isclose(env.outputs["area_m2"].value, 5000.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["perimeter_m"].value, 300.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["footprint_area_m2"].value, 2400.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["footprint_perimeter_m"].value, 220.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["min_clearance_m"].value, 10.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["encroachment_area_m2"].value, 0.0, rel_tol=0.0, abs_tol=1e-9)
    assert math.isclose(env.outputs["coverage_ratio"].value, 0.48, rel_tol=0.0, abs_tol=1e-9)
    assert env.outputs["is_within_parcel"].value is True
    assert env.outputs["is_within_setbacks"].value is True
    assert env.outputs["area_m2"].unit == "m^2"
    assert env.outputs["perimeter_m"].unit == "m"
    assert env.outputs["min_clearance_m"].unit == "m"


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
    env = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

    assert math.isclose(env.outputs["area_m2"].value, 5000.0, rel_tol=1e-5)
    assert math.isclose(env.outputs["min_clearance_m"].value, 5.0, abs_tol=1e-3)
    assert env.outputs["is_within_parcel"].value is True
    assert env.outputs["is_within_setbacks"].value is False
    warning_codes = {w.code for w in env.warnings}
    assert "CRS_TRANSFORMED" in warning_codes
    assert "SETBACK_VIOLATION" in warning_codes


def test_out_of_bounds_footprint_returns_not_within_parcel() -> None:
    parcel = _rect_geojson(500000.0, 1400000.0, 500100.0, 1400050.0)
    # Extends 20 m east past parcel boundary -> 20 m x 20 m = 400 m^2 outside
    footprint = _rect_geojson(500080.0, 1400010.0, 500120.0, 1400030.0)

    req = SetbackCheckRequest(
        parcel_geojson=parcel,
        footprint_geojson=footprint,
        source_epsg=32643,
        projected_epsg=32643,
        min_setback_m=0.0,
    )
    env = run_setback_check(req, project_id=new_uuid7(), revision_id=new_uuid7())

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


def test_router_exposes_expected_routes_and_honest_501() -> None:
    route_methods = {(r.path, frozenset(r.methods)) for r in gis_router.routes if hasattr(r, "methods")}
    prefix = "/api/v1/projects/{project_id}/revisions/{revision_id}/gis"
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
