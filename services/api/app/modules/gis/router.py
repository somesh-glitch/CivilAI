"""FastAPI routes for GIS & Site Intelligence module."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.modules.gis.schemas import GisFeatureCollectionResponse, SetbackCheckRequest
from app.modules.gis.service import build_feature_collection, run_setback_check
from app.modules.projects.models import Element, ProjectRevision, User
from app.modules.validation.models import CalcRun, CalcRunElement
from app.shared.enums import ModuleName, UserRole
from app.shared.envelope import CalculationEnvelope

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/gis",
    tags=["gis"],
)

_GIS_WRITE_ROLES = {UserRole.COORDINATOR, UserRole.ENGINEER, UserRole.OWNER}


def _require_project_revision(db: Session, *, project_id: uuid.UUID, revision_id: uuid.UUID) -> ProjectRevision:
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )
    return rev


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

    envelope = run_setback_check(
        payload,
        project_id=project_id,
        revision_id=revision_id,
        executed_by=current_user.id,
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
    """Honest stub: never fabricate external cadastral, seismic, flood, or soil hazard results."""
    raise CivilAIError(
        status_code=501,
        error_code="INTEGRATION_NOT_CONFIGURED",
        message="External seismic, flood, cadastral, and soil hazard APIs are not configured.",
        details={
            "project_id": project_id,
            "revision_id": revision_id,
            "module": ModuleName.GIS.value,
            "planned_integrations": [
                "seismic_hazard_api",
                "flood_zone_api",
                "cadastral_api",
                "soil_survey_api",
            ],
        },
        recoverable=False,
    )
