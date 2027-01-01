"""CRS-safe GeoPandas / Shapely / PyProj / GDAL (pyogrio) GIS service and PostGIS builder."""

from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import uuid
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pint
import pyogrio
import pyproj
import shapely
from geoalchemy2.shape import from_shape, to_shape
from pyproj.exceptions import CRSError
from shapely.errors import ShapelyError
from shapely.geometry import (
    GeometryCollection,
    MultiPolygon,
    Polygon,
    mapping,
    shape,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union
from shapely.validation import explain_validity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import probe_database
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.gis.models import GisFootprint, GisParcel
from app.modules.gis.schemas import (
    AnalysisCapabilityStatus,
    CoordinateTransformRequest,
    CoordinateTransformResponse,
    CrsInfo,
    CrsInspectResponse,
    GeometryValidationSummary,
    GisCapabilitiesResponse,
    GisFeature,
    GisFeatureCollectionResponse,
    ImportedParcelSummary,
    ParcelImportRequest,
    ParcelImportResponse,
    SetbackCheckRequest,
    UtmSuggestion,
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

ALLOWED_GIS_EXTENSIONS = {".geojson", ".json", ".gpkg", ".zip", ".kml", ".fgb"}
_ALLOWED_POLYGON_TYPES = {"Polygon", "MultiPolygon"}
_CLEARANCE_TOL_M = 1e-9
_MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB safety guard
_MAX_FEATURES_PER_IMPORT = 500

_REPORTED_DRIVERS = ("GeoJSON", "GPKG", "ESRI Shapefile", "KML", "FlatGeobuf", "DXF")


def _crs_to_info(crs: pyproj.CRS) -> CrsInfo:
    """Serialize a PyProj CRS object into a clear CrsInfo contract."""
    epsg = crs.to_epsg()
    auth = crs.to_authority()
    axis_units = [ax.unit_name for ax in crs.axis_info]
    is_metric = bool(
        crs.is_projected
        and crs.axis_info
        and all(
            math.isclose(ax.unit_conversion_factor, 1.0, rel_tol=0.0, abs_tol=1e-9)
            for ax in crs.axis_info
        )
    )
    return CrsInfo(
        epsg=int(epsg) if epsg is not None else None,
        name=crs.name,
        authority=f"{auth[0]}:{auth[1]}" if auth else None,
        is_projected=bool(crs.is_projected),
        is_geographic=bool(crs.is_geographic),
        axis_units=axis_units,
        is_metric=is_metric,
        wkt=crs.to_wkt(),
    )


def _resolve_crs(epsg: int, *, role: str) -> pyproj.CRS:
    """Resolve an EPSG code to a PyProj CRS or raise HTTP 400."""
    try:
        return pyproj.CRS.from_epsg(epsg)
    except (CRSError, ValueError, TypeError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_CRS",
            message=f"Unsupported or invalid EPSG code {epsg} provided for {role}.",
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
    if any(
        not math.isclose(ax.unit_conversion_factor, 1.0, rel_tol=0.0, abs_tol=1e-9)
        for ax in crs.axis_info
    ):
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


def _suggest_utm_for_lonlat(lon: float, lat: float) -> UtmSuggestion | None:
    """Suggest a WGS84 UTM EPSG zone from a geographic centroid (advisory only)."""
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    if not (-180.0 <= lon <= 180.0 and -80.0 <= lat <= 84.0):
        return None
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    zone = min(max(zone, 1), 60)
    if lat >= 0.0:
        epsg = 32600 + zone
        hemi = "N"
    else:
        epsg = 32700 + zone
        hemi = "S"
    return UtmSuggestion(
        suggested_epsg=epsg,
        zone_name=f"WGS 84 / UTM zone {zone}{hemi}",
    )


def _check_geographic_bounds(geom: BaseGeometry, *, crs: pyproj.CRS, label: str) -> None:
    """Catch obvious projected coordinates mistakenly tagged as geographic degrees."""
    if not crs.is_geographic:
        return
    minx, miny, maxx, maxy = geom.bounds
    if minx < -180.001 or maxx > 180.001 or miny < -90.001 or maxy > 90.001:
        raise CivilAIError(
            status_code=400,
            error_code="COORDINATE_RANGE_INVALID",
            message=(
                f"{label} coordinates ({minx:.3f}, {miny:.3f})–({maxx:.3f}, {maxy:.3f}) "
                f"fall outside valid geographic bounds [-180..180, -90..90] for {crs.name}. "
                "Verify source_epsg — projected metre coordinates must not be declared as EPSG:4326."
            ),
            details={"geometry": label, "bounds": [minx, miny, maxx, maxy], "crs_name": crs.name},
        )


def _as_multipolygon(geom: Polygon | MultiPolygon) -> MultiPolygon:
    """Promote Polygon to MultiPolygon for PostGIS gis_parcels consistency."""
    if isinstance(geom, MultiPolygon):
        return geom
    return MultiPolygon([geom])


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
    if geom_type not in _ALLOWED_POLYGON_TYPES or "coordinates" not in geojson:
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
            message=f"{label} could not be parsed as a valid GeoJSON geometry: {exc}",
            details={"geometry": label, "reason": str(exc)},
        ) from exc

    return _validate_polygon_geometry(geom, label=label)


def _validate_polygon_geometry(geom: BaseGeometry, *, label: str) -> Polygon | MultiPolygon:
    """Validate a Shapely geometry is a non-empty, finite, valid, positive-area polygon."""
    if geom is None or geom.is_empty:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} geometry is empty.",
            details={"geometry": label},
        )

    if not isinstance(geom, (Polygon, MultiPolygon)):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} must be a Polygon or MultiPolygon (received {geom.geom_type}).",
            details={"geometry": label, "resolved_type": geom.geom_type},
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


def _transform_any_geometry(
    geom: BaseGeometry,
    *,
    src_crs: pyproj.CRS,
    dst_crs: pyproj.CRS,
    label: str,
) -> BaseGeometry:
    """Transform any Shapely geometry from src_crs to dst_crs using always_xy=True."""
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
            message=f"Failed to transform {label} from {src_crs.name} to {dst_crs.name}: {exc}",
            details={"geometry": label, "reason": str(exc)},
        ) from exc

    if transformed is None or transformed.is_empty:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} became empty after CRS transformation.",
            details={"geometry": label},
        )

    coords = shapely.get_coordinates(transformed)
    if coords.size == 0 or not all(math.isfinite(float(v)) for v in coords.ravel()):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} produced non-finite coordinates after CRS transformation.",
            details={"geometry": label},
        )
    return transformed


def _transform_geometry(
    geom: Polygon | MultiPolygon,
    *,
    src_crs: pyproj.CRS,
    dst_crs: pyproj.CRS,
    label: str,
) -> Polygon | MultiPolygon:
    """Transform Polygon/MultiPolygon and enforce validity after projection."""
    transformed = _transform_any_geometry(geom, src_crs=src_crs, dst_crs=dst_crs, label=label)
    if not isinstance(transformed, (Polygon, MultiPolygon)):
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=f"{label} became non-polygonal after CRS transformation.",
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


def _extract_geojson_crs(payload: dict[str, Any]) -> pyproj.CRS | None:
    """Extract an explicit CRS member from a GeoJSON document if present (legacy RFC/OGC)."""
    crs_member = payload.get("crs")
    if not crs_member:
        return None
    if not isinstance(crs_member, dict):
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CRS",
            message="GeoJSON 'crs' member is malformed and cannot be parsed.",
            details={"crs": crs_member},
        )
    props = crs_member.get("properties") or {}
    raw_name = props.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CRS",
            message="GeoJSON 'crs' member is missing properties.name.",
            details={"crs": crs_member},
        )
    try:
        return pyproj.CRS.from_user_input(raw_name.strip())
    except (CRSError, ValueError) as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CRS",
            message=f"Embedded GeoJSON CRS '{raw_name}' is not supported or recognized by PyProj.",
            details={"crs_name": raw_name, "reason": str(exc)},
        ) from exc


def _extract_features_from_geojson(
    payload: dict[str, Any],
) -> tuple[list[tuple[str | None, dict[str, Any], dict[str, Any]]], pyproj.CRS | None]:
    """Extract list of (name, geometry_dict, properties) plus any embedded CRS."""
    if not isinstance(payload, dict) or "type" not in payload:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOJSON",
            message="GeoJSON payload must be a JSON object with a 'type' field.",
        )

    embedded_crs = _extract_geojson_crs(payload)
    gtype = payload.get("type")

    items: list[tuple[str | None, dict[str, Any], dict[str, Any]]] = []
    if gtype == "FeatureCollection":
        features = payload.get("features")
        if not isinstance(features, list) or len(features) == 0:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOJSON",
                message="GeoJSON FeatureCollection contains no features.",
            )
        if len(features) > _MAX_FEATURES_PER_IMPORT:
            raise CivilAIError(
                status_code=400,
                error_code="TOO_MANY_FEATURES",
                message=f"FeatureCollection has {len(features)} features (maximum {_MAX_FEATURES_PER_IMPORT}).",
            )
        for idx, feat in enumerate(features):
            if not isinstance(feat, dict) or feat.get("type") != "Feature":
                raise CivilAIError(
                    status_code=400,
                    error_code="INVALID_GEOJSON",
                    message=f"Feature at index {idx} is not a valid GeoJSON Feature object.",
                )
            geom = feat.get("geometry")
            props = feat.get("properties") if isinstance(feat.get("properties"), dict) else {}
            if not isinstance(geom, dict):
                raise CivilAIError(
                    status_code=400,
                    error_code="INVALID_GEOMETRY",
                    message=f"Feature at index {idx} is missing a valid geometry object.",
                )
            feat_name = props.get("name") or props.get("Name") or props.get("parcel_name") or feat.get("id")
            items.append((str(feat_name) if feat_name is not None else None, geom, props))
    elif gtype == "Feature":
        geom = payload.get("geometry")
        props = payload.get("properties") if isinstance(payload.get("properties"), dict) else {}
        if not isinstance(geom, dict):
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOMETRY",
                message="GeoJSON Feature is missing a valid geometry object.",
            )
        feat_name = props.get("name") or props.get("Name") or props.get("parcel_name") or payload.get("id")
        items.append((str(feat_name) if feat_name is not None else None, geom, props))
    elif gtype in {"Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString", "MultiLineString", "GeometryCollection"}:
        items.append((None, payload, {}))
    else:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOJSON",
            message=f"Unsupported GeoJSON object type '{gtype}'.",
            details={"received_type": gtype},
        )
    return items, embedded_crs


def _parse_spatial_file_to_gdf(
    *,
    filename: str,
    data: bytes,
) -> tuple[gpd.GeoDataFrame, str, pyproj.CRS | None, Literal_CrsSource, list[str]]:
    """Read an uploaded spatial file via GeoPandas + pyogrio (GDAL) or strict GeoJSON parser.

    NOTE: Does NOT silently assign EPSG:4326 to GeoJSON files that lack an explicit CRS member.
    """
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_GIS_EXTENSIONS:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_FILE_FORMAT",
            message=(
                f"Unsupported spatial file extension '{ext or '(none)'}'. "
                f"Allowed formats: {', '.join(sorted(ALLOWED_GIS_EXTENSIONS))}."
            ),
            details={"filename": filename, "allowed_extensions": sorted(ALLOWED_GIS_EXTENSIONS)},
        )

    if not data:
        raise CivilAIError(
            status_code=400,
            error_code="EMPTY_FILE",
            message="Uploaded spatial file is empty.",
            details={"filename": filename},
        )

    warnings: list[str] = []

    if ext in {".geojson", ".json"}:
        try:
            text = data.decode("utf-8-sig")
            raw = json.loads(text)
        except UnicodeDecodeError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_FILE_ENCODING",
                message=f"GeoJSON file '{filename}' is not valid UTF-8 text.",
            ) from exc
        except json.JSONDecodeError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOJSON",
                message=f"Invalid JSON syntax in '{filename}' at line {exc.lineno}, column {exc.colno}: {exc.msg}",
                details={"line": exc.lineno, "column": exc.colno},
            ) from exc

        items, embedded_crs = _extract_features_from_geojson(raw)
        geoms: list[BaseGeometry] = []
        rows: list[dict[str, Any]] = []
        for idx, (feat_name, geom_dict, props) in enumerate(items):
            try:
                geom = shape(geom_dict)
            except (ValueError, TypeError, KeyError, ShapelyError) as exc:
                raise CivilAIError(
                    status_code=400,
                    error_code="INVALID_GEOMETRY",
                    message=f"Feature {idx} in '{filename}' has malformed geometry: {exc}",
                    details={"feature_index": idx, "reason": str(exc)},
                ) from exc
            geoms.append(geom)
            row = dict(props)
            if feat_name is not None:
                row.setdefault("_civilai_name", feat_name)
            rows.append(row)

        gdf = gpd.GeoDataFrame(rows, geometry=geoms, crs=embedded_crs)
        if embedded_crs is None:
            warnings.append(
                "No embedded CRS member was found in this GeoJSON file. "
                "Per RFC 7946 modern GeoJSON often uses EPSG:4326, but CivilAI NEVER assumes a CRS silently — "
                "you must explicitly confirm source_epsg before import."
            )
            crs_source = "MISSING"
        else:
            crs_source = "EMBEDDED"
        return gdf, "GeoJSON", embedded_crs, crs_source, warnings

    # Binary/multi-file GDAL formats via pyogrio (GPKG, zipped Shapefile, KML, FlatGeobuf)
    with tempfile.TemporaryDirectory(prefix="civilai_gis_") as tmp_dir:
        tmp_root = Path(tmp_dir).resolve()
        target_path: Path

        if ext == ".zip":
            zip_path = tmp_root / "upload.zip"
            zip_path.write_bytes(data)
            try:
                with zipfile.ZipFile(zip_path) as zf:
                    total_size = sum(info.file_size for info in zf.infolist())
                    if total_size > _MAX_ZIP_UNCOMPRESSED_BYTES:
                        raise CivilAIError(
                            status_code=400,
                            error_code="ARCHIVE_TOO_LARGE",
                            message="ZIP archive exceeds the 100 MB uncompressed safety limit.",
                        )
                    extract_dir = tmp_root / "extracted"
                    extract_dir.mkdir()
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        dest = (extract_dir / info.filename).resolve()
                        if extract_dir.resolve() not in dest.parents:
                            raise CivilAIError(
                                status_code=400,
                                error_code="INVALID_ARCHIVE",
                                message="ZIP archive contains unsafe relative path entries.",
                            )
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info) as src, dest.open("wb") as dst:
                            dst.write(src.read())
            except zipfile.BadZipFile as exc:
                raise CivilAIError(
                    status_code=400,
                    error_code="INVALID_ARCHIVE",
                    message=f"File '{filename}' is not a valid ZIP archive.",
                ) from exc

            shp_files = sorted(extract_dir.rglob("*.shp"))
            if not shp_files:
                raise CivilAIError(
                    status_code=400,
                    error_code="MISSING_SHAPEFILE_COMPONENT",
                    message=(
                        "ZIP archive does not contain a .shp file. "
                        "A Shapefile archive must include .shp, .shx, .dbf (and ideally .prj for CRS)."
                    ),
                )
            if len(shp_files) > 1:
                warnings.append(
                    f"ZIP contained {len(shp_files)} .shp files; reading '{shp_files[0].name}'."
                )
            target_path = shp_files[0]
            missing_sidecars = [
                side for side in (".shx", ".dbf") if not target_path.with_suffix(side).exists()
            ]
            if missing_sidecars:
                raise CivilAIError(
                    status_code=400,
                    error_code="MISSING_SHAPEFILE_COMPONENT",
                    message=(
                        f"Shapefile '{target_path.name}' is missing required sidecar file(s): "
                        f"{', '.join(missing_sidecars)}."
                    ),
                    details={"missing_files": missing_sidecars},
                )
            driver_name = "ESRI Shapefile"
        else:
            target_path = tmp_root / f"upload{ext}"
            target_path.write_bytes(data)
            driver_name = {".gpkg": "GPKG", ".kml": "KML", ".fgb": "FlatGeobuf"}.get(ext, "GDAL")

        try:
            gdf = gpd.read_file(target_path, engine="pyogrio")
        except Exception as exc:  # noqa: BLE001 — translate GDAL/pyogrio reader errors cleanly
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_SPATIAL_FILE",
                message=f"Failed to read '{filename}' with GDAL/pyogrio ({driver_name}): {exc}",
                details={"filename": filename, "driver": driver_name, "reason": str(exc)},
            ) from exc

        if gdf.empty:
            raise CivilAIError(
                status_code=400,
                error_code="EMPTY_DATASET",
                message=f"Spatial file '{filename}' contains no features.",
                details={"filename": filename, "driver": driver_name},
            )

        if len(gdf) > _MAX_FEATURES_PER_IMPORT:
            raise CivilAIError(
                status_code=400,
                error_code="TOO_MANY_FEATURES",
                message=f"Dataset has {len(gdf)} features (maximum {_MAX_FEATURES_PER_IMPORT}).",
            )

        detected_crs: pyproj.CRS | None = None
        crs_source: Literal_CrsSource = "MISSING"
        if gdf.crs is not None:
            try:
                detected_crs = pyproj.CRS.from_user_input(gdf.crs)
                crs_source = "EMBEDDED"
            except (CRSError, ValueError) as exc:
                crs_source = "UNSUPPORTED"
                warnings.append(f"Embedded CRS could not be parsed by PyProj: {exc}")
        else:
            warnings.append(
                f"No embedded CRS was found in '{filename}' (missing .prj / SRS definition). "
                "You must explicitly provide source_epsg before import."
            )

        return gdf, driver_name, detected_crs, crs_source, warnings


# Simple alias for local readability
Literal_CrsSource = str


def _summarize_gdf_validation(gdf: gpd.GeoDataFrame) -> GeometryValidationSummary:
    """Validate geometries inside a GeoDataFrame and return structured issue list."""
    issues: list[str] = []
    valid_count = 0
    invalid_count = 0
    geom_types: set[str] = set()

    for idx, geom in enumerate(gdf.geometry):
        if geom is None or geom.is_empty:
            invalid_count += 1
            issues.append(f"Feature {idx}: geometry is empty or null.")
            continue
        geom_types.add(geom.geom_type)
        coords = shapely.get_coordinates(geom)
        if coords.size == 0 or not all(math.isfinite(float(v)) for v in coords.ravel()):
            invalid_count += 1
            issues.append(f"Feature {idx}: geometry contains non-finite or missing coordinates.")
            continue
        if not geom.is_valid:
            invalid_count += 1
            issues.append(f"Feature {idx}: {explain_validity(geom)}")
            continue
        if isinstance(geom, (Polygon, MultiPolygon)) and geom.area <= 0.0:
            invalid_count += 1
            issues.append(f"Feature {idx}: polygon has zero or negative area.")
            continue
        valid_count += 1

    return GeometryValidationSummary(
        feature_count=len(gdf),
        valid_count=valid_count,
        invalid_count=invalid_count,
        geometry_types=sorted(geom_types),
        issues=issues,
    )


def _resolve_source_crs_strict(
    *,
    embedded_crs: pyproj.CRS | None,
    crs_source: str,
    user_source_epsg: int | None,
    allow_crs_override: bool,
) -> tuple[pyproj.CRS, int, str, list[str]]:
    """Enforce CivilAI's strict rule: NEVER silently assume a CRS."""
    warnings: list[str] = []

    if crs_source == "UNSUPPORTED" and user_source_epsg is None:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CRS",
            message=(
                "The uploaded file's embedded CRS is unsupported or unreadable. "
                "Please supply an explicit supported source_epsg code."
            ),
        )

    if embedded_crs is None:
        if user_source_epsg is None:
            raise CivilAIError(
                status_code=400,
                error_code="MISSING_CRS",
                message=(
                    "No coordinate reference system (CRS) was found in the input data. "
                    "CivilAI never silently assumes a CRS. Please specify source_epsg explicitly "
                    "(for example, 4326 for WGS84 longitude/latitude or 32643 for UTM Zone 43N)."
                ),
            )
        src_crs = _resolve_crs(user_source_epsg, role="source_epsg")
        return src_crs, user_source_epsg, f"User-confirmed EPSG:{user_source_epsg} (no embedded CRS)", warnings

    # Embedded CRS exists
    embedded_epsg = embedded_crs.to_epsg()
    if user_source_epsg is not None:
        user_crs = _resolve_crs(user_source_epsg, role="source_epsg")
        if not embedded_crs.equals(user_crs):
            if not allow_crs_override:
                raise CivilAIError(
                    status_code=400,
                    error_code="CRS_MISMATCH",
                    message=(
                        f"Embedded CRS ({embedded_crs.name}"
                        f"{f', EPSG:{embedded_epsg}' if embedded_epsg else ''}) "
                        f"does not match supplied source_epsg EPSG:{user_source_epsg} ({user_crs.name}). "
                        "Confirm which CRS is correct or set allow_crs_override=true to override."
                    ),
                    details={
                        "embedded_crs": embedded_crs.name,
                        "embedded_epsg": embedded_epsg,
                        "supplied_source_epsg": user_source_epsg,
                    },
                )
            warnings.append(
                f"User explicitly overrode embedded CRS ({embedded_crs.name}) with EPSG:{user_source_epsg}."
            )
            return user_crs, user_source_epsg, f"User override EPSG:{user_source_epsg}", warnings
        return user_crs, user_source_epsg, f"Embedded CRS matched EPSG:{user_source_epsg}", warnings

    if embedded_epsg is None:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_CRS",
            message=(
                f"Embedded CRS '{embedded_crs.name}' does not map to a standard EPSG code. "
                "Please supply an explicit supported source_epsg code (with allow_crs_override=true if intentional)."
            ),
            details={"embedded_crs": embedded_crs.name},
        )
    return embedded_crs, int(embedded_epsg), f"Embedded CRS detected as EPSG:{embedded_epsg}", warnings


def inspect_spatial_file(*, filename: str, data: bytes) -> CrsInspectResponse:
    """Inspect an uploaded spatial file's CRS, bounds, geometry types, and validity."""
    gdf, driver_name, embedded_crs, crs_source, warnings = _parse_spatial_file_to_gdf(
        filename=filename,
        data=data,
    )
    validation = _summarize_gdf_validation(gdf)
    non_empty = gdf.geometry[~gdf.geometry.isna() & ~gdf.geometry.is_empty]
    bbox: list[float] | None = None
    utm_suggestion: UtmSuggestion | None = None

    if not non_empty.empty:
        total_bounds = non_empty.total_bounds
        if all(math.isfinite(float(v)) for v in total_bounds):
            bbox = [float(v) for v in total_bounds]
            if embedded_crs is not None:
                try:
                    wgs84 = pyproj.CRS.from_epsg(4326)
                    if embedded_crs.equals(wgs84):
                        cx = 0.5 * (bbox[0] + bbox[2])
                        cy = 0.5 * (bbox[1] + bbox[3])
                    else:
                        tr = pyproj.Transformer.from_crs(embedded_crs, wgs84, always_xy=True)
                        cx, cy = tr.transform(0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3]))
                    utm_suggestion = _suggest_utm_for_lonlat(float(cx), float(cy))
                except (CRSError, ValueError):
                    utm_suggestion = None
            elif -180.0 <= bbox[0] <= 180.0 and -180.0 <= bbox[2] <= 180.0 and -90.0 <= bbox[1] <= 90.0 and -90.0 <= bbox[3] <= 90.0:
                warnings.append(
                    "Coordinate values fall within longitude/latitude bounds [-180..180, -90..90], "
                    "which is consistent with geographic degrees (e.g., EPSG:4326), but this is NOT confirmed."
                )

    return CrsInspectResponse(
        filename=filename,
        detected_driver=driver_name,
        detected_crs=_crs_to_info(embedded_crs) if embedded_crs is not None else None,
        crs_source=crs_source,  # type: ignore[arg-type]
        feature_count=len(gdf),
        geometry_types=validation.geometry_types,
        bbox=bbox,
        utm_suggestion=utm_suggestion,
        validation=validation,
        warnings=warnings,
    )


def _persist_gdf_parcels(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    gdf: gpd.GeoDataFrame,
    driver_name: str,
    src_crs: pyproj.CRS,
    source_epsg: int,
    dst_crs: pyproj.CRS,
    projected_epsg: int,
    crs_note: str,
    default_name: str,
    min_setback_m: float | None,
    is_synthetic_demo: bool,
    artifact_id: uuid.UUID | None,
    sha256: str | None,
    warnings: list[str],
) -> ParcelImportResponse:
    """Validate, reproject, and store GeoDataFrame polygonal features into PostGIS gis_parcels."""
    validation = _summarize_gdf_validation(gdf)
    if validation.invalid_count > 0:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_GEOMETRY",
            message=(
                f"Geometry validation failed for {validation.invalid_count} of {validation.feature_count} "
                f"feature(s): {validation.issues[0]}"
            ),
            details={"validation": validation.model_dump()},
        )

    wgs84_crs = pyproj.CRS.from_epsg(4326)
    data_origin = DataOrigin.SYNTHETIC_DEMO if is_synthetic_demo else DataOrigin.USER_UPLOAD
    if is_synthetic_demo:
        warnings = [
            *warnings,
            "SYNTHETIC_DEMO: Imported dataset is flagged as demonstration data — NOT an actual site survey.",
        ]

    if min_setback_m is not None:
        try:
            min_setback_m = convert_quantity(min_setback_m, "m", "m")
        except UnitValidationError as exc:
            raise CivilAIError(
                status_code=400,
                error_code="UNIT_VALIDATION_ERROR",
                message=str(exc),
            ) from exc

    persisted: list[ImportedParcelSummary] = []

    for idx, row in gdf.iterrows():
        label = f"Feature {idx}"
        geom_src = _validate_polygon_geometry(row.geometry, label=label)
        _check_geographic_bounds(geom_src, crs=src_crs, label=label)

        geom_proj = _transform_geometry(geom_src, src_crs=src_crs, dst_crs=dst_crs, label=label)
        geom_wgs = _transform_geometry(geom_src, src_crs=src_crs, dst_crs=wgs84_crs, label=label)

        mp_proj = _as_multipolygon(geom_proj)
        mp_wgs = _as_multipolygon(geom_wgs)

        area_m2 = float(mp_proj.area)
        perimeter_m = float(mp_proj.length)
        if area_m2 <= 0.0:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOMETRY",
                message=f"{label} has zero or negative area after projection to EPSG:{projected_epsg}.",
            )

        raw_name = (
            row.get("_civilai_name")
            or row.get("name")
            or row.get("Name")
            or row.get("parcel_name")
            or None
        )
        parcel_name = (
            str(raw_name).strip()
            if raw_name is not None and str(raw_name).strip()
            else (default_name if len(gdf) == 1 else f"{default_name} #{len(persisted) + 1}")
        )

        # Preserve non-geometry attributes cleanly as JSON-safe metadata
        raw_props: dict[str, Any] = {}
        for col in gdf.columns:
            if col in {"geometry", "_civilai_name"}:
                continue
            val = row.get(col)
            if val is None or (isinstance(val, float) and math.isnan(val)):
                continue
            if hasattr(val, "item"):
                val = val.item()
            if isinstance(val, (str, int, float, bool)):
                raw_props[str(col)] = val
            else:
                raw_props[str(col)] = str(val)

        rules_meta: dict[str, Any] = {
            "driver": driver_name,
            "source_crs_name": src_crs.name,
            "projected_crs_name": dst_crs.name,
            "crs_detection_note": crs_note,
            "is_synthetic_demo": is_synthetic_demo,
            "original_properties": raw_props,
            "artifact_sha256": sha256,
            "min_setback_m": min_setback_m,
            "validation_summary": validation.model_dump(),
        }

        parcel = GisParcel(
            id=new_uuid7(),
            project_id=project_id,
            revision_id=revision_id,
            artifact_id=artifact_id,
            name=parcel_name,
            source_epsg=source_epsg,
            geom_wgs84=from_shape(mp_wgs, srid=4326),
            geom_projected=from_shape(mp_proj, srid=0),
            projected_epsg=projected_epsg,
            area_m2=Decimal(f"{area_m2:.4f}"),
            perimeter_m=Decimal(f"{perimeter_m:.4f}"),
            setback_rules_json=rules_meta,
            data_origin=data_origin,
        )
        db.add(parcel)
        db.flush()

        persisted.append(
            ImportedParcelSummary(
                parcel_id=parcel.id,
                name=parcel.name,
                source_epsg=source_epsg,
                projected_epsg=projected_epsg,
                area_m2=round(area_m2, 4),
                perimeter_m=round(perimeter_m, 4),
                data_origin=data_origin,
                is_synthetic_demo=is_synthetic_demo,
                geometry_wgs84=mapping(mp_wgs),
                bbox_wgs84=[float(v) for v in mp_wgs.bounds],
                crs_detection_note=crs_note,
                warnings=list(warnings),
            )
        )

    return ParcelImportResponse(
        artifact_id=artifact_id,
        sha256=sha256,
        driver=driver_name,
        source_crs=_crs_to_info(src_crs),
        projected_crs=_crs_to_info(dst_crs),
        parcels=persisted,
        validation=validation,
        data_origin=data_origin,
        is_synthetic_demo=is_synthetic_demo,
        warnings=warnings,
    )


def import_spatial_file_parcels(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    filename: str,
    data: bytes,
    parcel_name: str | None,
    source_epsg: int | None,
    projected_epsg: int,
    min_setback_m: float | None,
    allow_crs_override: bool,
    is_synthetic_demo: bool,
    artifact_id: uuid.UUID,
    sha256: str,
) -> ParcelImportResponse:
    """Parse an uploaded file, enforce strict CRS/geometry checks, and persist parcels to PostGIS."""
    dst_crs = _require_projected_metric_crs(projected_epsg)
    gdf, driver_name, embedded_crs, crs_source, warnings = _parse_spatial_file_to_gdf(
        filename=filename,
        data=data,
    )
    src_crs, resolved_src_epsg, crs_note, crs_warnings = _resolve_source_crs_strict(
        embedded_crs=embedded_crs,
        crs_source=crs_source,
        user_source_epsg=source_epsg,
        allow_crs_override=allow_crs_override,
    )
    warnings.extend(crs_warnings)

    default_name = (parcel_name or "").strip() or Path(filename).stem or "Imported Site Parcel"
    return _persist_gdf_parcels(
        db,
        project_id=project_id,
        revision_id=revision_id,
        gdf=gdf,
        driver_name=driver_name,
        src_crs=src_crs,
        source_epsg=resolved_src_epsg,
        dst_crs=dst_crs,
        projected_epsg=projected_epsg,
        crs_note=crs_note,
        default_name=default_name,
        min_setback_m=min_setback_m,
        is_synthetic_demo=is_synthetic_demo,
        artifact_id=artifact_id,
        sha256=sha256,
        warnings=warnings,
    )


def import_geojson_parcels(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    request: ParcelImportRequest,
) -> ParcelImportResponse:
    """Import site boundary parcels directly from a GeoJSON JSON body into PostGIS."""
    dst_crs = _require_projected_metric_crs(request.projected_epsg)
    items, embedded_crs = _extract_features_from_geojson(request.geojson)
    crs_source = "EMBEDDED" if embedded_crs is not None else "MISSING"
    src_crs, resolved_src_epsg, crs_note, warnings = _resolve_source_crs_strict(
        embedded_crs=embedded_crs,
        crs_source=crs_source,
        user_source_epsg=request.source_epsg,
        allow_crs_override=request.allow_crs_override,
    )

    geoms: list[BaseGeometry] = []
    rows: list[dict[str, Any]] = []
    for idx, (feat_name, geom_dict, props) in enumerate(items):
        try:
            geom = shape(geom_dict)
        except (ValueError, TypeError, KeyError, ShapelyError) as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOMETRY",
                message=f"Feature {idx} has malformed GeoJSON geometry: {exc}",
                details={"feature_index": idx, "reason": str(exc)},
            ) from exc
        geoms.append(geom)
        row = dict(props)
        if feat_name is not None:
            row.setdefault("_civilai_name", feat_name)
        rows.append(row)

    gdf = gpd.GeoDataFrame(rows, geometry=geoms, crs=src_crs)
    return _persist_gdf_parcels(
        db,
        project_id=project_id,
        revision_id=revision_id,
        gdf=gdf,
        driver_name="GeoJSON",
        src_crs=src_crs,
        source_epsg=resolved_src_epsg,
        dst_crs=dst_crs,
        projected_epsg=request.projected_epsg,
        crs_note=crs_note,
        default_name=request.name.strip(),
        min_setback_m=request.min_setback_m,
        is_synthetic_demo=request.is_synthetic_demo,
        artifact_id=None,
        sha256=None,
        warnings=warnings,
    )


def transform_geojson_coordinates(request: CoordinateTransformRequest) -> CoordinateTransformResponse:
    """Transform a GeoJSON geometry, Feature, or FeatureCollection between two explicit EPSG codes."""
    src_crs = _resolve_crs(request.source_epsg, role="source_epsg")
    dst_crs = _resolve_crs(request.target_epsg, role="target_epsg")

    items, _ = _extract_features_from_geojson(request.geojson)
    transformed_geoms: list[BaseGeometry] = []
    out_features: list[dict[str, Any]] = []

    for idx, (feat_name, geom_dict, props) in enumerate(items):
        try:
            geom = shape(geom_dict)
        except (ValueError, TypeError, KeyError, ShapelyError) as exc:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOMETRY",
                message=f"Feature {idx} geometry could not be parsed: {exc}",
            ) from exc
        if geom.is_empty:
            raise CivilAIError(
                status_code=400,
                error_code="INVALID_GEOMETRY",
                message=f"Feature {idx} geometry is empty.",
            )
        _check_geographic_bounds(geom, crs=src_crs, label=f"Feature {idx}")
        proj_geom = _transform_any_geometry(geom, src_crs=src_crs, dst_crs=dst_crs, label=f"Feature {idx}")
        transformed_geoms.append(proj_geom)
        out_props = dict(props)
        if feat_name is not None:
            out_props.setdefault("name", feat_name)
        out_features.append(
            {
                "type": "Feature",
                "properties": out_props,
                "geometry": mapping(proj_geom),
            }
        )

    union_geom = unary_union(transformed_geoms) if len(transformed_geoms) > 1 else transformed_geoms[0]
    bbox = [float(v) for v in union_geom.bounds]

    src_info = _crs_to_info(src_crs)
    dst_info = _crs_to_info(dst_crs)

    area_m2: float | None = None
    perimeter_m: float | None = None
    if dst_info.is_metric:
        polys = [
            g for g in transformed_geoms if isinstance(g, (Polygon, MultiPolygon))
        ]
        if polys:
            merged_polys = unary_union(polys)
            area_m2 = round(float(merged_polys.area), 4)
            perimeter_m = round(float(merged_polys.length), 4)
            metric_note = f"Planar area and perimeter computed in projected metric CRS EPSG:{dst_info.epsg}."
        else:
            metric_note = "Input contains no polygonal geometries; area is not applicable."
    else:
        metric_note = (
            f"Target CRS EPSG:{request.target_epsg} ({dst_info.name}) is not a projected metric CRS. "
            "Area and perimeter are intentionally omitted to avoid invalid degree-based measurements."
        )

    orig_type = request.geojson.get("type")
    if orig_type == "FeatureCollection":
        transformed_geojson: dict[str, Any] = {
            "type": "FeatureCollection",
            "features": out_features,
        }
    elif orig_type == "Feature":
        transformed_geojson = out_features[0]
    else:
        transformed_geojson = out_features[0]["geometry"]

    return CoordinateTransformResponse(
        source_crs=src_info,
        target_crs=dst_info,
        transformed_geojson=transformed_geojson,
        bbox=bbox,
        area_m2=area_m2,
        perimeter_m=perimeter_m,
        metric_note=metric_note,
    )


def get_gis_capabilities() -> GisCapabilitiesResponse:
    """Return honest live versions for GeoPandas/Shapely/PyProj/GDAL/Rasterio/PostGIS."""
    all_drivers = pyogrio.list_drivers()
    reported_drivers = {k: all_drivers.get(k, "UNAVAILABLE") for k in _REPORTED_DRIVERS}

    gdal_ver = ".".join(str(x) for x in pyogrio.__gdal_version__)
    rasterio_spec = importlib.util.find_spec("rasterio")
    rasterio_available = rasterio_spec is not None
    rasterio_version: str | None = None
    if rasterio_available:
        import rasterio  # type: ignore[import-not-found]

        rasterio_version = getattr(rasterio, "__version__", None)

    db_status = probe_database()
    postgis_live = db_status.get("status") == "CONNECTED" and db_status.get("postgis") == "ENABLED"

    analyses = [
        AnalysisCapabilityStatus(
            id="site_boundary_import",
            name="Site Boundary & GeoJSON Import",
            status="AVAILABLE",
            requires_engineer_review=False,
            reason="GeoJSON, GeoPackage (.gpkg), zipped Shapefile (.zip), KML, and FlatGeobuf via GeoPandas + GDAL/pyogrio.",
        ),
        AnalysisCapabilityStatus(
            id="crs_identification_and_transform",
            name="CRS Identification & Transformation",
            status="AVAILABLE",
            requires_engineer_review=False,
            reason="PyProj CRS inspection and explicit EPSG transformation (never silently assumes a CRS).",
        ),
        AnalysisCapabilityStatus(
            id="geometry_validation",
            name="Geometry Validation",
            status="AVAILABLE",
            requires_engineer_review=False,
            reason="Shapely validity, self-intersection, empty/zero-area, finite-coordinate, and bounds checks.",
        ),
        AnalysisCapabilityStatus(
            id="spatial_storage",
            name="PostGIS Spatial Storage",
            status="AVAILABLE" if postgis_live else "UNAVAILABLE",
            requires_engineer_review=False,
            reason=(
                "Live PostgreSQL/PostGIS storing WGS84 display geometries and projected metric geometries."
                if postgis_live
                else "PostgreSQL/PostGIS database is not currently connected."
            ),
        ),
        AnalysisCapabilityStatus(
            id="footprint_setback_check_2d",
            name="2D Footprint Containment & Uniform Setback Check",
            status="AVAILABLE",
            requires_engineer_review=True,
            reason="Deterministic Shapely/PyProj metric check returning CalculationEnvelope (ENGINEER_REVIEW_REQUIRED).",
        ),
        AnalysisCapabilityStatus(
            id="terrain_analysis",
            name="Terrain / Slope / Elevation Analysis",
            status="UNAVAILABLE",
            requires_engineer_review=True,
            reason=(
                "No DEM/DTM raster dataset has been uploaded and no validated terrain solver is configured."
                if rasterio_available
                else "Rasterio is not installed, no DEM/DTM elevation dataset is available, and no validated terrain solver is configured."
            ),
        ),
        AnalysisCapabilityStatus(
            id="flood_analysis",
            name="Flood Hazard & Drainage Analysis",
            status="UNAVAILABLE",
            requires_engineer_review=True,
            reason="No flood-hazard raster, rainfall hydrology dataset, or validated hydraulic model is configured.",
        ),
        AnalysisCapabilityStatus(
            id="geotechnical_suitability",
            name="Geotechnical Suitability & Soil Assessment",
            status="UNAVAILABLE",
            requires_engineer_review=True,
            reason="No borehole logs, laboratory soil test data, or validated geotechnical model is available.",
        ),
    ]

    return GisCapabilitiesResponse(
        geopandas_version=gpd.__version__,
        shapely_version=shapely.__version__,
        pyproj_version=pyproj.__version__,
        pyogrio_version=pyogrio.__version__,
        gdal_version=gdal_ver,
        supported_vector_drivers=reported_drivers,
        rasterio_available=rasterio_available,
        rasterio_version=rasterio_version,
        rasterio_note=(
            f"Rasterio {rasterio_version} installed."
            if rasterio_available
            else "Not installed. Not required for vector site boundary/GeoJSON workflows; required only when DEM/raster analysis is added."
        ),
        postgis_status=db_status,
        analyses=analyses,
    )


def run_setback_check(
    request: SetbackCheckRequest,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    executed_by: uuid.UUID | None = None,
    parcel_geojson_override: dict[str, Any] | None = None,
    parcel_source_epsg_override: int | None = None,
    parcel_is_synthetic_demo: bool = False,
) -> tuple[CalculationEnvelope, Polygon | MultiPolygon]:
    """Execute CRS-safe 2D parcel containment, area, perimeter, and setback check.

    Returns (CalculationEnvelope, footprint_wgs84_geometry).
    """
    # Note: parcel_geojson_override supports loading a stored PostGIS parcel cleanly.
    parcel_dict = parcel_geojson_override if parcel_geojson_override is not None else request.parcel_geojson
    if parcel_dict is None:
        raise CivilAIError(
            status_code=400,
            error_code="MISSING_REQUIRED_INPUTS",
            message="Provide either parcel_geojson or an existing parcel_id.",
            details={"missing_fields": ["parcel_geojson"]},
        )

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
    parcel_src_epsg = parcel_source_epsg_override if parcel_source_epsg_override is not None else request.source_epsg
    parcel_src_crs = _resolve_crs(parcel_src_epsg, role="parcel_source_epsg")
    fp_src_crs = _resolve_crs(request.source_epsg, role="source_epsg")
    wgs84_crs = pyproj.CRS.from_epsg(4326)

    # Parse and validate both GeoJSON geometries (rejects self-intersections / invalid shapes).
    parcel_src = _parse_and_validate_polygon(parcel_dict, label="parcel_geojson")
    footprint_src = _parse_and_validate_polygon(request.footprint_geojson, label="footprint_geojson")
    _check_geographic_bounds(parcel_src, crs=parcel_src_crs, label="parcel_geojson")
    _check_geographic_bounds(footprint_src, crs=fp_src_crs, label="footprint_geojson")

    # Transform to explicit projected metric CRS.
    parcel_proj = _transform_geometry(
        parcel_src, src_crs=parcel_src_crs, dst_crs=dst_crs, label="parcel_geojson"
    )
    footprint_proj = _transform_geometry(
        footprint_src, src_crs=fp_src_crs, dst_crs=dst_crs, label="footprint_geojson"
    )
    footprint_wgs84 = _transform_geometry(
        footprint_src, src_crs=fp_src_crs, dst_crs=wgs84_crs, label="footprint_geojson"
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

    is_demo = bool(request.is_synthetic_demo or parcel_is_synthetic_demo)
    input_origin = DataOrigin.SYNTHETIC_DEMO if is_demo else DataOrigin.USER_UPLOAD
    manual_origin = DataOrigin.SYNTHETIC_DEMO if is_demo else DataOrigin.USER_MANUAL_INPUT

    inputs: dict[str, InputValue] = {
        "parcel_geojson": InputValue(
            value=parcel_dict,
            unit=f"EPSG:{parcel_src_epsg}",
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
    if not fp_src_crs.equals(dst_crs):
        warnings.append(
            WarningItem(
                code="CRS_TRANSFORMED",
                message=(
                    f"Input geometries were transformed from EPSG:{request.source_epsg} "
                    f"({fp_src_crs.name}) to EPSG:{request.projected_epsg} ({dst_crs.name}) "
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
    if is_demo:
        warnings.append(
            WarningItem(
                code="SYNTHETIC_DEMO_DATA",
                message="Inputs or linked parcel were marked as synthetic demonstration data.",
            )
        )

    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        inputs=inputs,
    )

    envelope = CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.GIS,
        method_name=METHOD_NAME,
        method_version=METHOD_VERSION,
        standard_ref="SP 7:2026 (NBCS 2026) — regulatory disclaimer only; local municipal bye-laws govern",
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
            "Does NOT verify SP 7:2026 (NBCS 2026, which replaced NBC 2016 effective 30 April 2026) provisions, local municipal zoning bylaws, easements, rights-of-way, FAR/FSI, fire setbacks, or height limits.",
            "Does NOT perform terrain/slope analysis, flood/drainage analysis, or geotechnical suitability assessment.",
            "Does NOT query external cadastral, seismic, flood-zone, or geotechnical soil hazard APIs.",
            "Does NOT replace a legally stamped land survey prepared by a licensed surveyor.",
        ],
        warnings=warnings,
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=is_demo,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        linked_element_ids=list(request.linked_element_ids),
        executed_by=executed_by,
    )
    return envelope, footprint_wgs84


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

    parcel_origin_map: dict[uuid.UUID, DataOrigin] = {p.id: p.data_origin for p in parcels}

    features: list[GisFeature] = []
    all_shapes: list[BaseGeometry] = []
    actual_parcels = 0
    demo_parcels = 0
    actual_footprints = 0
    demo_footprints = 0

    for p in parcels:
        shp = to_shape(p.geom_wgs84)
        all_shapes.append(shp)
        is_demo = p.data_origin == DataOrigin.SYNTHETIC_DEMO
        if is_demo:
            demo_parcels += 1
        else:
            actual_parcels += 1
        features.append(
            GisFeature(
                id=str(p.id),
                geometry=mapping(shp),
                properties={
                    "feature_type": "parcel",
                    "name": p.name,
                    "source_epsg": p.source_epsg,
                    "projected_epsg": p.projected_epsg,
                    "area_m2": float(p.area_m2) if p.area_m2 is not None else None,
                    "perimeter_m": float(p.perimeter_m) if p.perimeter_m is not None else None,
                    "setback_rules": p.setback_rules_json,
                    "calc_run_id": str(p.calc_run_id) if p.calc_run_id else None,
                    "artifact_id": str(p.artifact_id) if p.artifact_id else None,
                    "data_origin": p.data_origin.value,
                    "is_synthetic_demo": is_demo,
                },
            )
        )

    for fp in footprints:
        shp = to_shape(fp.geom_wgs84)
        all_shapes.append(shp)
        parent_origin = parcel_origin_map.get(fp.parcel_id, DataOrigin.USER_UPLOAD)
        is_demo = parent_origin == DataOrigin.SYNTHETIC_DEMO
        if is_demo:
            demo_footprints += 1
        else:
            actual_footprints += 1
        features.append(
            GisFeature(
                id=str(fp.id),
                geometry=mapping(shp),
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
                    "data_origin": parent_origin.value,
                    "is_synthetic_demo": is_demo,
                },
            )
        )

    bbox: list[float] | None = None
    if all_shapes:
        bounds = GeometryCollection(all_shapes).bounds
        if all(math.isfinite(float(v)) for v in bounds):
            bbox = [float(v) for v in bounds]

    return GisFeatureCollectionResponse(
        type="FeatureCollection",
        crs_epsg=4326,
        bbox=bbox,
        features=features,
        metadata={
            "project_id": str(project_id),
            "revision_id": str(revision_id),
            "parcel_count": len(parcels),
            "footprint_count": len(footprints),
            "actual_parcel_count": actual_parcels,
            "demo_parcel_count": demo_parcels,
            "actual_footprint_count": actual_footprints,
            "demo_footprint_count": demo_footprints,
            "has_synthetic_demo_data": (demo_parcels + demo_footprints) > 0,
            "terrain_analysis_available": False,
            "flood_analysis_available": False,
            "geotechnical_suitability_available": False,
        },
    )
