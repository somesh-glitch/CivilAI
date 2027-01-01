"""FastAPI routes for GIS & Site Intelligence module."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Polygon, mapping
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.gis.models import GisFootprint, GisParcel
from app.modules.gis.schemas import (
    CoordinateTransformRequest,
    CoordinateTransformResponse,
    CrsInspectResponse,
    GisCapabilitiesResponse,
    GisFeatureCollectionResponse,
    ParcelImportRequest,
    ParcelImportResponse,
    SetbackCheckRequest,
)
from app.modules.gis.service import (
    ALLOWED_GIS_EXTENSIONS,
    build_feature_collection,
    get_gis_capabilities,
    import_geojson_parcels,
    import_spatial_file_parcels,
    inspect_spatial_file,
    run_setback_check,
    transform_geojson_coordinates,
)
from app.modules.projects.models import Artifact, Element, ProjectRevision, User
from app.modules.validation.models import CalcRun, CalcRunElement
from app.shared.enums import DataOrigin, ModuleName, UserRole
from app.shared.envelope import CalculationEnvelope
from app.shared.storage import sanitize_extension, write_artifact_bytes

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/gis",
    tags=["gis"],
)

_GIS_WRITE_ROLES = {UserRole.COORDINATOR, UserRole.ENGINEER, UserRole.OWNER}

_MIME_BY_EXT = {
    ".geojson": "application/geo+json",
    ".json": "application/geo+json",
    ".gpkg": "application/geopackage+sqlite3",
    ".zip": "application/zip",
    ".kml": "application/vnd.google-earth.kml+xml",
    ".fgb": "application/octet-stream",
}


def _require_project_revision(db: Session, *, project_id: uuid.UUID, revision_id: uuid.UUID) -> ProjectRevision:
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )
    return rev


def _read_uploaded_gis_bytes(file: UploadFile) -> tuple[str, str, bytes]:
    filename = Path(file.filename or "upload.geojson").name
    try:
        ext = sanitize_extension(filename, allowed_extensions=ALLOWED_GIS_EXTENSIONS)
    except ValueError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="UNSUPPORTED_FILE_FORMAT",
            message=str(exc),
            details={"filename": filename, "allowed_extensions": sorted(ALLOWED_GIS_EXTENSIONS)},
        ) from exc

    max_bytes = get_settings().civilai_max_upload_mb * 1024 * 1024
    data = file.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise CivilAIError(
            status_code=413,
            error_code="FILE_TOO_LARGE",
            message=f"Uploaded file exceeds maximum limit of {get_settings().civilai_max_upload_mb} MB.",
        )
    if not data:
        raise CivilAIError(
            status_code=400,
            error_code="EMPTY_FILE",
            message="Uploaded spatial file is empty.",
        )
    return filename, ext, data


@router.get("/capabilities", response_model=GisCapabilitiesResponse)
def gis_capabilities(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GisCapabilitiesResponse:
    """Return honest live versions for GeoPandas, Shapely, PyProj, GDAL, Rasterio, and PostGIS."""
    require_project_role(db, project_id=project_id, user=current_user)
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)
    return get_gis_capabilities()


@router.post("/crs/inspect", response_model=CrsInspectResponse)
def inspect_uploaded_file_crs(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    file: UploadFile = File(...),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CrsInspectResponse:
    """Inspect a spatial file's embedded CRS, bounds, geometry types, and validity without modifying DB."""
    require_project_role(db, project_id=project_id, user=current_user)
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)
    filename, _ext, data = _read_uploaded_gis_bytes(file)
    return inspect_spatial_file(filename=filename, data=data)


@router.post("/parcels/upload", response_model=ParcelImportResponse, status_code=201)
def upload_parcel_file(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    projected_epsg: int = Form(...),
    source_epsg: int | None = Form(default=None),
    parcel_name: str | None = Form(default=None),
    min_setback_m: float | None = Form(default=None),
    allow_crs_override: bool = Form(default=False),
    is_synthetic_demo: bool = Form(default=False),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ParcelImportResponse:
    """Upload a site boundary file (GeoJSON, GPKG, zipped Shapefile, KML, FGB) and persist to PostGIS."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles=_GIS_WRITE_ROLES,
    )
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)

    filename, ext, data = _read_uploaded_gis_bytes(file)

    artifact_id = new_uuid7()
    storage_key, sha256, size_bytes = write_artifact_bytes(
        artifact_id=artifact_id,
        extension=ext,
        data=data,
    )
    data_origin = DataOrigin.SYNTHETIC_DEMO if is_synthetic_demo else DataOrigin.USER_UPLOAD
    artifact = Artifact(
        id=artifact_id,
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.GIS,
        kind="SITE_BOUNDARY",
        original_filename=filename,
        storage_key=storage_key,
        mime_type=_MIME_BY_EXT.get(ext, "application/octet-stream"),
        size_bytes=size_bytes,
        sha256=sha256,
        data_origin=data_origin,
        uploaded_by=current_user.id,
    )
    db.add(artifact)
    db.flush()

    result = import_spatial_file_parcels(
        db,
        project_id=project_id,
        revision_id=revision_id,
        filename=filename,
        data=data,
        parcel_name=parcel_name,
        source_epsg=source_epsg,
        projected_epsg=projected_epsg,
        min_setback_m=min_setback_m,
        allow_crs_override=allow_crs_override,
        is_synthetic_demo=is_synthetic_demo,
        artifact_id=artifact.id,
        sha256=sha256,
    )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.GIS,
        action="GIS_PARCEL_UPLOADED",
        entity_type="gis_parcel",
        entity_id=result.parcels[0].parcel_id if result.parcels else None,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "filename": filename,
            "driver": result.driver,
            "parcel_count": len(result.parcels),
            "source_epsg": result.source_crs.epsg,
            "projected_epsg": result.projected_crs.epsg,
            "data_origin": result.data_origin.value,
            "is_synthetic_demo": result.is_synthetic_demo,
            "sha256": sha256,
        },
    )
    db.commit()
    return result


@router.post("/parcels/import", response_model=ParcelImportResponse, status_code=201)
def import_parcel_geojson(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: ParcelImportRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ParcelImportResponse:
    """Import site boundary GeoJSON directly into PostGIS with explicit CRS confirmation."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles=_GIS_WRITE_ROLES,
    )
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)

    result = import_geojson_parcels(
        db,
        project_id=project_id,
        revision_id=revision_id,
        request=payload,
    )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.GIS,
        action="GIS_PARCEL_IMPORTED_GEOJSON",
        entity_type="gis_parcel",
        entity_id=result.parcels[0].parcel_id if result.parcels else None,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "name": payload.name,
            "parcel_count": len(result.parcels),
            "source_epsg": result.source_crs.epsg,
            "projected_epsg": result.projected_crs.epsg,
            "data_origin": result.data_origin.value,
            "is_synthetic_demo": result.is_synthetic_demo,
        },
    )
    db.commit()
    return result


@router.post("/transform", response_model=CoordinateTransformResponse)
def transform_coordinates(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: CoordinateTransformRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CoordinateTransformResponse:
    """Transform GeoJSON coordinates between two explicit EPSG CRSs via PyProj."""
    require_project_role(db, project_id=project_id, user=current_user)
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)
    return transform_geojson_coordinates(payload)


@router.post("/footprints/check", response_model=CalculationEnvelope)
def check_footprint_setbacks(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: SetbackCheckRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationEnvelope:
    """Run CRS-safe Shapely/PyProj containment & setback check and persist the CalculationEnvelope."""
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles=_GIS_WRITE_ROLES,
    )
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)

    parcel_override: dict | None = None
    parcel_epsg_override: int | None = None
    parcel_is_demo = False
    linked_parcel: GisParcel | None = None

    if payload.parcel_id is not None:
        linked_parcel = db.get(GisParcel, payload.parcel_id)
        if (
            linked_parcel is None
            or linked_parcel.project_id != project_id
            or linked_parcel.revision_id != revision_id
        ):
            raise CivilAIError(
                status_code=404,
                error_code="PARCEL_NOT_FOUND",
                message="Referenced parcel was not found in this project revision.",
            )
        if payload.parcel_geojson is None:
            parcel_override = mapping(to_shape(linked_parcel.geom_wgs84))
            parcel_epsg_override = 4326
        parcel_is_demo = linked_parcel.data_origin == DataOrigin.SYNTHETIC_DEMO

    unique_element_ids = list(dict.fromkeys(payload.linked_element_ids))
    if unique_element_ids:
        found_ids = set(
            db.scalars(
                select(Element.id).where(
                    Element.project_id == project_id,
                    Element.id.in_(unique_element_ids),
                )
            ).all()
        )
        missing = [str(eid) for eid in unique_element_ids if eid not in found_ids]
        if missing:
            raise CivilAIError(
                status_code=404,
                error_code="ELEMENT_NOT_FOUND",
                message="One or more linked elements were not found in this project.",
                details={"missing_element_ids": missing},
            )

    envelope, footprint_wgs84 = run_setback_check(
        payload,
        project_id=project_id,
        revision_id=revision_id,
        executed_by=current_user.id,
        parcel_geojson_override=parcel_override,
        parcel_source_epsg_override=parcel_epsg_override,
        parcel_is_synthetic_demo=parcel_is_demo,
    )

    calc_run = CalcRun(
        id=envelope.calc_run_id,
        project_id=envelope.project_id,
        revision_id=envelope.revision_id,
        module=envelope.module,
        method_name=envelope.method_name,
        method_version=envelope.method_version,
        standard_ref=envelope.standard_ref,
        software_engine=envelope.software_engine,
        inputs_json={k: v.model_dump(mode="json") for k, v in envelope.inputs.items()},
        outputs_json={k: v.model_dump(mode="json") for k, v in envelope.outputs.items()},
        assumptions_json=envelope.assumptions,
        limitations_json=envelope.limitations,
        warnings_json=[w.model_dump(mode="json") for w in envelope.warnings],
        inputs_hash=envelope.inputs_hash,
        is_safety_critical=envelope.is_safety_critical,
        is_synthetic_demo=envelope.is_synthetic_demo,
        validation_status=envelope.validation_status,
        executed_by=current_user.id,
        executed_at=envelope.executed_at,
    )
    db.add(calc_run)
    db.flush()

    for element_id in unique_element_ids:
        db.add(CalcRunElement(calc_run_id=calc_run.id, element_id=element_id))

    persisted_footprint_id: uuid.UUID | None = None
    if payload.persist_footprint and linked_parcel is not None:
        if not isinstance(footprint_wgs84, Polygon):
            raise CivilAIError(
                status_code=400,
                error_code="POLYGON_REQUIRED",
                message="Only single Polygon footprints can be persisted directly into gis_footprints.",
            )
        fp_row = GisFootprint(
            id=new_uuid7(),
            project_id=project_id,
            revision_id=revision_id,
            parcel_id=linked_parcel.id,
            element_id=unique_element_ids[0] if len(unique_element_ids) == 1 else None,
            name=(payload.footprint_name or "Checked Building Footprint").strip(),
            source_epsg=payload.source_epsg,
            geom_wgs84=from_shape(footprint_wgs84, srid=4326),
            min_clearance_m=Decimal(f"{envelope.outputs['min_clearance_m'].value:.4f}"),
            is_within_parcel=bool(envelope.outputs["is_within_parcel"].value),
            is_within_setbacks=bool(envelope.outputs["is_within_setbacks"].value),
            calc_run_id=calc_run.id,
        )
        db.add(fp_row)
        db.flush()
        persisted_footprint_id = fp_row.id

    record_audit_event(
        db,
        request=request,
        module=ModuleName.GIS,
        action="GIS_SETBACK_CHECK_EXECUTED",
        entity_type="calc_run",
        entity_id=calc_run.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "source_epsg": payload.source_epsg,
            "projected_epsg": payload.projected_epsg,
            "min_setback_m": payload.min_setback_m,
            "is_within_parcel": envelope.outputs["is_within_parcel"].value,
            "is_within_setbacks": envelope.outputs["is_within_setbacks"].value,
            "parcel_id": str(linked_parcel.id) if linked_parcel else None,
            "footprint_id": str(persisted_footprint_id) if persisted_footprint_id else None,
        },
    )
    db.commit()
    return envelope


@router.get("/features", response_model=GisFeatureCollectionResponse)
def get_gis_features(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GisFeatureCollectionResponse:
    """Return persisted GeoJSON FeatureCollection in WGS84 (empty when no GIS data uploaded)."""
    require_project_role(db, project_id=project_id, user=current_user)
    _require_project_revision(db, project_id=project_id, revision_id=revision_id)
    return build_feature_collection(db, project_id=project_id, revision_id=revision_id)


@router.post("/external-hazards")
def external_hazards_not_configured(project_id: str, revision_id: str) -> None:
    """Honest stub: never fabricate external cadastral, terrain, flood, seismic, or geotechnical results."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message=(
            "Terrain analysis, flood/drainage analysis, geotechnical suitability, "
            "and external seismic/cadastral hazard APIs are not configured."
        ),
        details={
            "project_id": project_id,
            "revision_id": revision_id,
            "module": ModuleName.GIS.value,
            "planned_integrations": [
                "dem_terrain_analysis_rasterio",
                "flood_zone_and_hydrology_api",
                "geotechnical_soil_survey_api",
                "seismic_hazard_api",
                "cadastral_api",
            ],
        },
        recoverable=False,
    )
