"""BIM FastAPI routes: upload, conceptual IFC4 generation, model metadata, and raw artifact streaming."""

from __future__ import annotations

import re
import uuid
from collections import Counter

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.modules.bim.models import BimModel
from app.modules.bim.schemas import (
    BimGenerateResponse,
    BimModelResponse,
    BimUploadResponse,
    ConceptBuildingRequest,
    IfcExportVerification,
)
from app.modules.bim.service import generate_concept_commercial_ifc4, parse_and_persist_ifc
from app.modules.coordination.service import analyze_and_record_revision_impact
from app.modules.projects.models import (
    Artifact,
    Element,
    ElementVersion,
    ProjectRevision,
    User,
)
from app.shared.enums import DataOrigin, ModuleName, UserRole, ValidationStatus
from app.shared.storage import read_artifact_bytes, sanitize_extension

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/bim",
    tags=["bim"],
)

_SAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_MUTATION_ROLES = {UserRole.OWNER, UserRole.COORDINATOR, UserRole.ENGINEER}


def _get_revision_in_project(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> ProjectRevision:
    rev = db.get(ProjectRevision, revision_id)
    if rev is None or rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )
    return rev


def _slug_filename(name: str, suffix: str = ".ifc") -> str:
    slug = _SAFE_FILENAME_CHARS.sub("_", name.strip()).strip("._")
    if not slug:
        slug = "concept_model"
    return f"{slug[:80]}{suffix}"


def _build_bim_model_response(
    db: Session,
    *,
    bim_model: BimModel,
    artifact: Artifact | None,
    counts_by_category: dict[str, int] | None = None,
    counts_by_storey: dict[str, int] | None = None,
) -> BimModelResponse:
    if counts_by_category is None or counts_by_storey is None:
        cat_counter: Counter[str] = Counter()
        storey_counter: Counter[str] = Counter()
        rows = db.execute(
            select(Element.category, ElementVersion.storey_name)
            .join(Element, Element.id == ElementVersion.element_id)
            .where(ElementVersion.revision_id == bim_model.revision_id)
        ).all()
        for cat, storey in rows:
            cat_counter[str(cat)] += 1
            if storey:
                storey_counter[str(storey)] += 1
        counts_by_category = dict(sorted(cat_counter.items()))
        counts_by_storey = dict(sorted(storey_counter.items()))

    return BimModelResponse(
        id=bim_model.id,
        project_id=bim_model.project_id,
        revision_id=bim_model.revision_id,
        artifact_id=bim_model.artifact_id,
        ifc_schema=bim_model.ifc_schema,
        spatial_tree_json=bim_model.spatial_tree_json,
        element_count=bim_model.element_count,
        length_unit=bim_model.length_unit,
        area_unit=bim_model.area_unit,
        volume_unit=bim_model.volume_unit,
        parser_engine=bim_model.parser_engine,
        parse_warnings_json=bim_model.parse_warnings_json,
        counts_by_category=counts_by_category,
        counts_by_storey=counts_by_storey,
        data_origin=artifact.data_origin if artifact else None,
        sha256=artifact.sha256 if artifact else None,
        original_filename=artifact.original_filename if artifact else None,
        created_at=bim_model.created_at,
    )


@router.post("/upload", response_model=BimUploadResponse, status_code=201)
async def upload_ifc_model(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BimUploadResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles=_MUTATION_ROLES,
    )
    revision = _get_revision_in_project(db, project_id=project_id, revision_id=revision_id)

    filename = file.filename or ""
    try:
        ext = sanitize_extension(filename, allowed_extensions={".ifc"})
    except ValueError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_FILE_EXTENSION",
            message=str(exc),
        ) from exc

    max_bytes = get_settings().civilai_max_upload_mb * 1024 * 1024
    raw_bytes = await file.read()
    if not raw_bytes:
        raise CivilAIError(
            status_code=400,
            error_code="EMPTY_FILE",
            message="Uploaded IFC file is empty.",
        )
    if len(raw_bytes) > max_bytes:
        raise CivilAIError(
            status_code=413,
            error_code="FILE_TOO_LARGE",
            message=f"IFC file exceeds maximum allowed size of {get_settings().civilai_max_upload_mb} MB.",
        )

    bim_model, artifact, sync_summary, parsed = parse_and_persist_ifc(
        db,
        project_id=project_id,
        revision=revision,
        data=raw_bytes,
        original_filename=filename,
        data_origin=DataOrigin.USER_UPLOAD,
        uploaded_by=current_user.id,
        extension=ext,
    )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.BIM,
        action="IFC_UPLOADED",
        entity_type="bim_model",
        entity_id=bim_model.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "artifact_id": str(artifact.id),
            "sha256": artifact.sha256,
            "ifc_schema": bim_model.ifc_schema,
            "element_count": bim_model.element_count,
            "sync_summary": sync_summary.model_dump(),
        },
    )
    if revision.parent_revision_id is not None:
        corr_raw = getattr(request.state, "correlation_id", None)
        try:
            corr_uuid = uuid.UUID(str(corr_raw)) if corr_raw else None
        except ValueError:
            corr_uuid = None
        analyze_and_record_revision_impact(
            db,
            project_id=project_id,
            new_revision_id=revision_id,
            previous_revision_id=revision.parent_revision_id,
            actor=current_user,
            correlation_id=corr_uuid,
        )
    db.commit()
    db.refresh(bim_model)
    db.refresh(artifact)

    return BimUploadResponse(
        bim_model=_build_bim_model_response(
            db,
            bim_model=bim_model,
            artifact=artifact,
            counts_by_category=parsed["counts_by_category"],
            counts_by_storey=parsed["counts_by_storey"],
        ),
        artifact_id=artifact.id,
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
        original_filename=artifact.original_filename,
        data_origin=artifact.data_origin,
        validation_status=ValidationStatus.NOT_RUN,
        sync_summary=sync_summary,
        warnings=parsed["warnings"],
    )


@router.post("/generate-concept", response_model=BimGenerateResponse, status_code=201)
def generate_concept_bim_model(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: ConceptBuildingRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BimGenerateResponse:
    require_project_role(
        db,
        project_id=project_id,
        user=current_user,
        allowed_roles=_MUTATION_ROLES,
    )
    revision = _get_revision_in_project(db, project_id=project_id, revision_id=revision_id)

    try:
        ifc_bytes, summary = generate_concept_commercial_ifc4(payload)
    except Exception as exc:
        raise CivilAIError(
            status_code=500,
            error_code="BIM_EXPORT_FAILED",
            message=f"Failed to generate or verify exported IFC4 file: {exc}",
        ) from exc

    filename = _slug_filename(payload.name, suffix=".ifc")
    export_verification_raw = summary.get("export_verification")
    export_verification = (
        IfcExportVerification(**export_verification_raw)
        if isinstance(export_verification_raw, dict)
        else None
    )

    bim_model, artifact, sync_summary, parsed = parse_and_persist_ifc(
        db,
        project_id=project_id,
        revision=revision,
        data=ifc_bytes,
        original_filename=filename,
        data_origin=DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED,
        uploaded_by=current_user.id,
        extension=".ifc",
    )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.BIM,
        action="CONCEPT_BIM_GENERATED",
        entity_type="bim_model",
        entity_id=bim_model.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "artifact_id": str(artifact.id),
            "sha256": artifact.sha256,
            "data_origin": DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED.value,
            "element_count": bim_model.element_count,
            "grid_global_id": summary.get("grid_global_id"),
            "inputs": payload.model_dump(),
            "sync_summary": sync_summary.model_dump(),
            "export_verification": export_verification.model_dump() if export_verification else None,
        },
    )
    if revision.parent_revision_id is not None:
        corr_raw = getattr(request.state, "correlation_id", None)
        try:
            corr_uuid = uuid.UUID(str(corr_raw)) if corr_raw else None
        except ValueError:
            corr_uuid = None
        analyze_and_record_revision_impact(
            db,
            project_id=project_id,
            new_revision_id=revision_id,
            previous_revision_id=revision.parent_revision_id,
            actor=current_user,
            correlation_id=corr_uuid,
        )
    db.commit()
    db.refresh(bim_model)
    db.refresh(artifact)

    return BimGenerateResponse(
        bim_model=_build_bim_model_response(
            db,
            bim_model=bim_model,
            artifact=artifact,
            counts_by_category=parsed["counts_by_category"],
            counts_by_storey=parsed["counts_by_storey"],
        ),
        artifact_id=artifact.id,
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
        original_filename=artifact.original_filename,
        data_origin=DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED,
        validation_status=ValidationStatus.NOT_RUN,
        summary=summary,
        sync_summary=sync_summary,
        export_verification=export_verification,
        warnings=parsed["warnings"],
    )


@router.get("/model", response_model=BimModelResponse)
def get_active_bim_model(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BimModelResponse:
    require_project_role(db, project_id=project_id, user=current_user)
    _get_revision_in_project(db, project_id=project_id, revision_id=revision_id)

    bim_model = db.scalar(
        select(BimModel)
        .where(BimModel.project_id == project_id, BimModel.revision_id == revision_id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )
    if bim_model is None:
        raise CivilAIError(
            status_code=404,
            error_code="BIM_MODEL_NOT_FOUND",
            message="No BIM model has been uploaded or generated for this revision.",
        )
    artifact = db.get(Artifact, bim_model.artifact_id)
    return _build_bim_model_response(db, bim_model=bim_model, artifact=artifact)


@router.get("/artifact")
def download_bim_artifact(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    require_project_role(db, project_id=project_id, user=current_user)
    _get_revision_in_project(db, project_id=project_id, revision_id=revision_id)

    bim_model = db.scalar(
        select(BimModel)
        .where(BimModel.project_id == project_id, BimModel.revision_id == revision_id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )
    if bim_model is None:
        raise CivilAIError(
            status_code=404,
            error_code="BIM_MODEL_NOT_FOUND",
            message="No BIM model artifact exists for this revision.",
        )
    artifact = db.get(Artifact, bim_model.artifact_id)
    if artifact is None:
        raise CivilAIError(
            status_code=404,
            error_code="ARTIFACT_NOT_FOUND",
            message="Stored BIM artifact record is missing.",
        )

    try:
        content = read_artifact_bytes(storage_key=artifact.storage_key)
    except (FileNotFoundError, ValueError) as exc:
        raise CivilAIError(
            status_code=404,
            error_code="ARTIFACT_BLOB_MISSING",
            message="Stored IFC artifact binary could not be retrieved.",
        ) from exc

    safe_dl_name = _SAFE_FILENAME_CHARS.sub("_", artifact.original_filename).strip("._") or "model.ifc"
    return Response(
        content=content,
        media_type="application/x-step",
        headers={
            "X-Content-SHA256": artifact.sha256,
            "Content-Disposition": f'attachment; filename="{safe_dl_name}"',
        },
    )
