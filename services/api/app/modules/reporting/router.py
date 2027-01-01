"""FastAPI router for Reporting & Document Export across all 10 CivilAI report types."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event, require_project_role
from app.core.errors import CivilAIError
from app.modules.projects.models import User
from app.modules.reporting.schemas import (
    GenerateReportRequest,
    ReportCatalogItem,
    ReportResponse,
    ReportType,
)
from app.modules.reporting.service import (
    _to_response,
    generate_and_persist_report,
    get_report_catalog,
    get_report_or_404,
    list_reports,
    load_report_bytes,
)
from app.shared.enums import ModuleName, UserRole

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["reporting"])


@router.get("/reports/catalog", response_model=list[ReportCatalogItem])
def report_catalog(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ReportCatalogItem]:
    """List metadata for all 10 supported report types and export formats."""
    require_project_role(db, project_id=project_id, user=current_user)
    return get_report_catalog()


@router.get("/reports", response_model=list[ReportResponse])
def get_project_reports(
    project_id: uuid.UUID,
    revision_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    report_type: ReportType | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ReportResponse]:
    """List generated immutable report snapshots for a project."""
    require_project_role(db, project_id=project_id, user=current_user)
    return list_reports(
        db,
        project_id=project_id,
        revision_id=revision_id,
        report_type=report_type,
        limit=limit,
    )


@router.post(
    "/revisions/{revision_id}/reports",
    response_model=ReportResponse,
    status_code=201,
)
def create_report_snapshot(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: GenerateReportRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ReportResponse:
    """Generate and persist an immutable report snapshot (PDF/XLSX/CSV/JSON/HTML)."""
    member = require_project_role(db, project_id=project_id, user=current_user)
    if member.role == UserRole.VIEWER:
        raise CivilAIError(
            status_code=403,
            error_code="FORBIDDEN_ROLE",
            message="VIEWER accounts cannot generate new report snapshots.",
        )

    resp, report, artifact = generate_and_persist_report(
        db,
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
        actor=current_user,
    )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.REPORTING,
        action="REPORT_GENERATED",
        entity_type="report",
        entity_id=report.id,
        actor=current_user,
        project_id=project_id,
        revision_id=revision_id,
        payload={
            "report_type": report.report_type,
            "format": payload.format.value,
            "artifact_id": str(artifact.id),
            "sha256": artifact.sha256,
            "size_bytes": artifact.size_bytes,
            "is_synthetic_demo": report.is_synthetic_demo,
            "contains_unapproved_safety_critical": report.contains_unapproved_safety_critical,
            "included_calc_run_ids": report.included_calc_run_ids_json,
        },
    )
    db.commit()
    return resp


@router.get("/reports/{report_id}", response_model=ReportResponse)
def get_report_metadata(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ReportResponse:
    """Fetch metadata for a previously generated report snapshot."""
    require_project_role(db, project_id=project_id, user=current_user)
    report, artifact, revision = get_report_or_404(db, project_id=project_id, report_id=report_id)
    return _to_response(report, artifact, revision.rev_number)


@router.get("/reports/{report_id}/download")
def download_report(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Download an immutable report artifact with SHA-256 and honesty headers."""
    require_project_role(db, project_id=project_id, user=current_user)
    report, artifact, _ = get_report_or_404(db, project_id=project_id, report_id=report_id)
    data = load_report_bytes(artifact)
    return Response(
        content=data,
        media_type=artifact.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{artifact.original_filename}"',
            "X-Content-SHA256": artifact.sha256,
            "X-Report-Type": report.report_type,
            "X-Is-Synthetic-Demo": "true" if report.is_synthetic_demo else "false",
            "X-Contains-Unapproved-Safety-Critical": (
                "true" if report.contains_unapproved_safety_critical else "false"
            ),
            "Cache-Control": "no-store",
        },
    )
