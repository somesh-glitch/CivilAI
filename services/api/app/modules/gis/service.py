"""CRS-safe PyProj + Shapely GIS site check service and GeoJSON feature builder."""

from __future__ import annotations

import math
import uuid
from typing import Any

import numpy as np
import pint
import pyproj
import shapely
from geoalchemy2.shape import to_shape
from pyproj.exceptions import CRSError
from shapely.errors import ShapelyError
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.gis.models import GisFootprint, GisParcel
from app.modules.gis.schemas import (
    GisFeature,
    GisFeatureCollectionResponse,
    SetbackCheckRequest,
)
from app.shared.enums import DataOrigin, ModuleName, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)
from app.shared.units import UnitValidationError, convert_quantity

METHOD_NAME = "parcel_footprint_setback_check_2d"
METHOD_VERSION = "1.0.0"

_ALLOWED_GEOM_TYPES = {"Polygon", "MultiPolygon"}
_CLEARANCE_TOL_M = 1e-9


def _resolve_crs(epsg: int, *, role: str) -> pyproj.CRS:
    """Resolve an EPSG code to a PyProj CRS or raise HTTP 400."""
    try:
        return pyproj.CRS.from_epsg(epsg)
    except (CRSError, ValueError, TypeError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_CRS",
            message=f"Invalid EPSG code {epsg} provided for {role}.",
            details={"epsg": epsg, "role": role, "reason": str(exc)},
        ) from exc


def _require_projected_metric_crs(epsg: int) -> pyproj.CRS:
    """Refuse geographic or non-metric CRS codes for planar metric calculations."""
    crs = _resolve_crs(epsg, role="projected_epsg")
    if not crs.is_projected:
        raise CivilAIError(
            status_code=400,
            error_code="PROJECTED_CRS_REQUIRED",
            message=(
                f"Metric calculations require a projected CRS; "
                f"EPSG:{epsg} ({crs.name}) is not projected."
            ),
            details={
                "projected_epsg": epsg,
                "crs_name": crs.name,
                "is_projected": crs.is_projected,
                "is_geographic": crs.is_geographic,
            },
        )

    axis_units = [ax.unit_name.lower() for ax in crs.axis_info]
    if any(not math.isclose(ax.unit_conversion_factor, 1.0, rel_tol=0.0, abs_tol=1e-9) for ax in crs.axis_info):
        raise CivilAIError(
            status_code=400,
            error_code="PROJECTED_CRS_REQUIRED",
            message=(
                f"Metric calculations require a projected CRS with metre linear units; "
                f"EPSG:{epsg} ({crs.name}) uses {axis_units}."
            ),
            details={
                "projected_epsg": epsg,
                "crs_name": crs.name,
                "axis_units": axis_units,
            },
        )
    return crs


def _parse_and_validate_polygon(geojson: dict[str, Any], *, label: str) -> Polygon | MultiPolygon:
    """Parse GeoJSON Polygon/MultiPolygon and reject invalid, empty, or self-intersecting shapes."""
    if not isinstance(geojson, dict):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} must be a GeoJSON geometry object.",
            details={"geometry": label},
        )

    geom_type = geojson.get("type")
    if geom_type not in _ALLOWED_GEOM_TYPES or "coordinates" not in geojson:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} must be a GeoJSON Polygon or MultiPolygon with coordinates.",
            details={"geometry": label, "received_type": geom_type},
        )

    try:
        geom: BaseGeometry = shape(geojson)
    except (ValueError, TypeError, KeyError, ShapelyError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} could not be parsed as a valid GeoJSON geometry.",
            details={"geometry": label, "reason": str(exc)},
        ) from exc

    if not isinstance(geom, (Polygon, MultiPolygon)):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} must resolve to a Polygon or MultiPolygon.",
            details={"geometry": label, "resolved_type": geom.geom_type},
        )

    if geom.is_empty:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} geometry is empty.",
            details={"geometry": label},
        )

    coords = shapely.get_coordinates(geom)
    if coords.size == 0 or not bool(shapely.is_valid(geom)):
        reason = explain_validity(geom) if coords.size > 0 else "No coordinate pairs found."
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} geometry is invalid: {reason}",
            details={"geometry": label, "reason": reason},
        )

    if not all(math.isfinite(float(v)) for v in coords.ravel()):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} geometry contains non-finite coordinate values.",
            details={"geometry": label},
        )

    if geom.area <= 0.0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} geometry must have strictly positive area.",
            details={"geometry": label, "area": float(geom.area)},
        )

    return geom


def _transform_geometry(
    geom: Polygon | MultiPolygon,
    *,
    src_crs: pyproj.CRS,
    dst_crs: pyproj.CRS,
    label: str,
) -> Polygon | MultiPolygon:
    """Transform geometry from source CRS to projected metric CRS using always_xy=True."""
    if src_crs.equals(dst_crs):
        return geom

    try:
        transformer = pyproj.Transformer.from_crs(src_crs, dst_crs, always_xy=True)

        def _project_coords(coords: np.ndarray) -> np.ndarray:
            xs, ys = transformer.transform(coords[:, 0], coords[:, 1])
            return np.column_stack((xs, ys))

        transformed = shapely.transform(geom, _project_coords, include_z=False)
    except (CRSError, ValueError, ShapelyError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="CRS_TRANSFORM_FAILED",
            message=f"Failed to transform {label} from {src_crs.to_string()} to {dst_crs.to_string()}.",
            details={"geometry": label, "reason": str(exc)},
        ) from exc

    if not isinstance(transformed, (Polygon, MultiPolygon)) or transformed.is_empty:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} became empty or non-polygonal after CRS transformation.",
            details={"geometry": label},
        )

    coords = shapely.get_coordinates(transformed)
    if not all(math.isfinite(float(v)) for v in coords.ravel()):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} produced non-finite coordinates after CRS transformation.",
            details={"geometry": label},
        )

    if not transformed.is_valid:
        reason = explain_validity(transformed)
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} became invalid after CRS transformation: {reason}",
            details={"geometry": label, "reason": reason},
        )

    return transformed


def run_setback_check(
    request: SetbackCheckRequest,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    executed_by: uuid.UUID | None = None,
) -> CalculationEnvelope:
    """Execute CRS-safe 2D parcel containment, area, perimeter, and setback check."""
    # Validate setback unit discipline via Pint.
    try:
        min_setback_m = convert_quantity(request.min_setback_m, "m", "m")
    except UnitValidationError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNIT_VALIDATION_ERROR",
            message=str(exc),
        ) from exc

    if not math.isfinite(min_setback_m) or min_setback_m < 0.0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_SETBACK",
            message="min_setback_m must be a finite number greater than or equal to 0.",
            details={"min_setback_m": request.min_setback_m},
        )

    # Validate CRS before metric computation (strictly refuses EPSG:4326 and non-projected CRSs).
    dst_crs = _require_projected_metric_crs(request.projected_epsg)
    src_crs = _resolve_crs(request.source_epsg, role="source_epsg")

    # Parse and validate both GeoJSON geometries (rejects self-intersections / invalid shapes).
    parcel_src = _parse_and_validate_polygon(request.parcel_geojson, label="parcel_geojson")
    footprint_src = _parse_and_validate_polygon(request.footprint_geojson, label="footprint_geojson")

    # Transform to explicit projected metric CRS.
    parcel_proj = _transform_geometry(parcel_src, src_crs=src_crs, dst_crs=dst_crs, label="parcel_geojson")
    footprint_proj = _transform_geometry(
        footprint_src, src_crs=src_crs, dst_crs=dst_crs, label="footprint_geojson"
    )

    # Planar metric computations in projected_epsg via Shapely.
    area_m2 = float(parcel_proj.area)
    perimeter_m = float(parcel_proj.length)
    footprint_area_m2 = float(footprint_proj.area)
    footprint_perimeter_m = float(footprint_proj.length)

    if area_m2 <= 0.0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message="Projected parcel polygon has zero or negative area.",
            details={"area_m2": area_m2, "projected_epsg": request.projected_epsg},
        )

    is_within_parcel = bool(parcel_proj.covers(footprint_proj))
    if is_within_parcel:
        min_clearance_m = float(footprint_proj.distance(parcel_proj.boundary))
        encroachment_area_m2 = 0.0
    else:
        min_clearance_m = 0.0
        encroachment_area_m2 = float(footprint_proj.difference(parcel_proj).area)

    is_within_setbacks = bool(is_within_parcel and (min_clearance_m + _CLEARANCE_TOL_M >= min_setback_m))
    coverage_ratio = footprint_area_m2 / area_m2

    input_origin = DataOrigin.SYNTHETIC_DEMO if request.is_synthetic_demo else DataOrigin.USER_UPLOAD
    manual_origin = DataOrigin.SYNTHETIC_DEMO if request.is_synthetic_demo else DataOrigin.USER_MANUAL_INPUT

    inputs: dict[str, InputValue] = {
        "parcel_geojson": InputValue(
            value=request.parcel_geojson,
            unit=f"EPSG:{request.source_epsg}",
            source=input_origin,
            verified_by_user=request.verified_by_user,
        ),
        "footprint_geojson": InputValue(
            value=request.footprint_geojson,
            unit=f"EPSG:{request.source_epsg}",
            source=input_origin,
            verified_by_user=request.verified_by_user,
        ),
        "source_epsg": InputValue(
            value=request.source_epsg,
            unit=None,
            source=manual_origin,
            verified_by_user=request.verified_by_user,
        ),
        "projected_epsg": InputValue(
            value=request.projected_epsg,
            unit=None,
            source=manual_origin,
            verified_by_user=request.verified_by_user,
        ),
        "min_setback_m": InputValue(
            value=min_setback_m,
            unit="m",
            source=manual_origin,
            verified_by_user=request.verified_by_user,
        ),
    }

    outputs: dict[str, OutputValue] = {
        "area_m2": OutputValue(
            value=area_m2,
            unit="m^2",
            formula_note=f"Shapely planar polygon area of parcel in EPSG:{request.projected_epsg}",
        ),
        "perimeter_m": OutputValue(
            value=perimeter_m,
            unit="m",
            formula_note=f"Shapely planar boundary length of parcel in EPSG:{request.projected_epsg}",
        ),
        "footprint_area_m2": OutputValue(
            value=footprint_area_m2,
            unit="m^2",
            formula_note=f"Shapely planar polygon area of footprint in EPSG:{request.projected_epsg}",
        ),
        "footprint_perimeter_m": OutputValue(
            value=footprint_perimeter_m,
            unit="m",
            formula_note=f"Shapely planar boundary length of footprint in EPSG:{request.projected_epsg}",
        ),
        "coverage_ratio": OutputValue(
            value=coverage_ratio,
            unit="dimensionless",
            formula_note="footprint_area_m2 / area_m2",
        ),
        "is_within_parcel": OutputValue(
            value=is_within_parcel,
            unit=None,
            formula_note="parcel_proj.covers(footprint_proj)",
        ),
        "min_clearance_m": OutputValue(
            value=min_clearance_m,
            unit="m",
            formula_note=(
                "footprint_proj.distance(parcel_proj.boundary) when contained; 0.0 when outside parcel"
            ),
        ),
        "encroachment_area_m2": OutputValue(
            value=encroachment_area_m2,
            unit="m^2",
            formula_note="footprint_proj.difference(parcel_proj).area",
        ),
        "is_within_setbacks": OutputValue(
            value=is_within_setbacks,
            unit=None,
            formula_note="is_within_parcel and (min_clearance_m >= min_setback_m)",
        ),
    }

    warnings: list[WarningItem] = [
        WarningItem(
            code="REVIEW_REQUIRED",
            message=(
                "Safety-critical GIS site-envelope check requires independent review "
                "by a licensed civil engineer or surveyor."
            ),
        )
    ]
    if not src_crs.equals(dst_crs):
        warnings.append(
            WarningItem(
                code="CRS_TRANSFORMED",
                message=(
                    f"Input geometries were transformed from EPSG:{request.source_epsg} "
                    f"({src_crs.name}) to EPSG:{request.projected_epsg} ({dst_crs.name}) "
                    "using always_xy=True axis order."
                ),
            )
        )
    if not is_within_parcel:
        warnings.append(
            WarningItem(
                code="FOOTPRINT_OUTSIDE_PARCEL",
                message=(
                    f"Building footprint extends outside the parcel boundary "
                    f"(encroachment area: {encroachment_area_m2:.4f} m^2)."
                ),
            )
        )
    elif not is_within_setbacks:
        warnings.append(
            WarningItem(
                code="SETBACK_VIOLATION",
                message=(
                    f"Minimum clearance ({min_clearance_m:.4f} m) is less than the user-supplied "
                    f"minimum setback ({min_setback_m:.4f} m)."
                ),
            )
        )
    if request.is_synthetic_demo:
        warnings.append(
            WarningItem(
                code="SYNTHETIC_DEMO_DATA",
                message="Inputs were marked as synthetic demonstration data.",
            )
        )

    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        inputs=inputs,
    )

    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.GIS,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        standard_ref=None,
        software_engine=(
            f"shapely=={shapely.__version__};pyproj=={pyproj.__version__};pint=={pint.__version__}"
        ),
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            (
                f"Planar Euclidean measurements computed in user-supplied projected metric CRS "
                f"EPSG:{request.projected_epsg} ({dst_crs.name})."
            ),
            (
                "A single uniform minimum setback (min_setback_m) is applied equally to all "
                "parcel boundaries; differential front, side, and rear setbacks are not modelled."
            ),
            "2D horizontal footprint projection only; elevation, eaves, cantilevers, and basements are excluded.",
        ],
        limitations=[
            "Does NOT verify local municipal zoning bylaws, building codes, easements, rights-of-way, FAR/FSI, or height limits.",
            "Does NOT query external cadastral, seismic, flood-zone, or geotechnical soil hazard APIs.",
            "Does NOT replace a legally stamped land survey prepared by a licensed surveyor.",
        ],
        warnings=warnings,
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=request.is_synthetic_demo,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        linked_element_ids=list(request.linked_element_ids),
        executed_by=executed_by,
    )


def build_feature_collection(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> GisFeatureCollectionResponse:
    """Load persisted PostGIS parcels and footprints for a revision as a WGS84 GeoJSON FeatureCollection."""
    parcels = db.scalars(
        select(GisParcel).where(
            GisParcel.project_id == project_id,
            GisParcel.revision_id == revision_id,
        )
    ).all()
    footprints = db.scalars(
        select(GisFootprint).where(
            GisFootprint.project_id == project_id,
            GisFootprint.revision_id == revision_id,
        )
    ).all()

    features: list[GisFeature] = []
    for p in parcels:
        geom_dict: dict[str, Any] = mapping(to_shape(p.geom_wgs84))
        features.append(
            GisFeature(
                id=str(p.id),
                geometry=geom_dict,
                properties={
                    "feature_type": "parcel",
                    "name": p.name,
                    "source_epsg": p.source_epsg,
                    "projected_epsg": p.projected_epsg,
                    "area_m2": float(p.area_m2) if p.area_m2 is not None else None,
                    "perimeter_m": float(p.perimeter_m) if p.perimeter_m is not None else None,
                    "setback_rules": p.setback_rules_json,
                    "calc_run_id": str(p.calc_run_id) if p.calc_run_id else None,
                    "data_origin": p.data_origin.value,
                },
            )
        )

    for fp in footprints:
        geom_dict = mapping(to_shape(fp.geom_wgs84))
        features.append(
            GisFeature(
                id=str(fp.id),
                geometry=geom_dict,
                properties={
                    "feature_type": "footprint",
                    "name": fp.name,
                    "parcel_id": str(fp.parcel_id),
                    "element_id": str(fp.element_id) if fp.element_id else None,
                    "source_epsg": fp.source_epsg,
                    "min_clearance_m": float(fp.min_clearance_m) if fp.min_clearance_m is not None else None,
                    "is_within_parcel": fp.is_within_parcel,
                    "is_within_setbacks": fp.is_within_setbacks,
                    "calc_run_id": str(fp.calc_run_id) if fp.calc_run_id else None,
                },
            )
        )

    return GisFeatureCollectionResponse(
        type="FeatureCollection",
        crs_epsg=4326,
        features=features,
        metadata={
            "project_id": str(project_id),
            "revision_id": str(revision_id),
            "parcel_count": len(parcels),
            "footprint_count": len(footprints),
        },
    )
