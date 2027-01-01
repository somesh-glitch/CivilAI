"""Orchestration service for generating, persisting, listing, and downloading reports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.projects.models import Artifact, Project, ProjectRevision, User
from app.modules.reporting.data_collectors import collect_report_document
from app.modules.reporting.models import Report
from app.modules.reporting.renderers import render_report
from app.modules.reporting.schemas import (
    REPORT_CATALOG,
    REPORT_CATALOG_BY_TYPE,
    GenerateReportRequest,
    ReportCatalogItem,
    ReportFormat,
    ReportResponse,
    ReportType,
)
from app.shared.enums import DataOrigin, ModuleName
from app.shared.storage import read_artifact_bytes, write_artifact_bytes


def get_report_catalog() -> list[ReportCatalogItem]:
    """Return metadata for all 10 supported CivilAI report types."""
    return list(REPORT_CATALOG)


def _format_from_artifact(artifact: Artifact) -> ReportFormat:
    kind = (artifact.kind or "").upper()
    for fmt in ReportFormat:
        if kind == f"REPORT_{fmt.value.upper()}":
            return fmt
    ext = artifact.original_filename.rsplit(".", 1)[-1].lower() if "." in artifact.original_filename else ""
    for fmt in ReportFormat:
        if ext == fmt.value:
            return fmt
    return ReportFormat.PDF


def _slug(text: str, max_len: int = 40) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text).strip("_")
    return cleaned[:max_len] or "project"


def _to_response(
    report: Report,
    artifact: Artifact,
    rev_number: int | None,
) -> ReportResponse:
    rt = ReportType(report.report_type)
    meta = REPORT_CATALOG_BY_TYPE.get(rt)
    fmt = _format_from_artifact(artifact)
    return ReportResponse(
        id=report.id,
        project_id=report.project_id,
        revision_id=report.revision_id,
        rev_number=rev_number,
        artifact_id=artifact.id,
        report_type=rt,
        title=meta.title if meta else report.report_type,
        format=fmt,
        filename=artifact.original_filename,
        mime_type=artifact.mime_type,
        size_bytes=int(artifact.size_bytes),
        sha256=artifact.sha256,
        contains_unapproved_safety_critical=bool(report.contains_unapproved_safety_critical),
        is_synthetic_demo=bool(report.is_synthetic_demo),
        included_calc_run_ids=[str(x) for x in (report.included_calc_run_ids_json or [])],
        generated_by=report.generated_by,
        generated_at=report.generated_at,
        download_url=f"/api/v1/projects/{report.project_id}/reports/{report.id}/download",
    )


def generate_and_persist_report(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: GenerateReportRequest,
    actor: User,
) -> tuple[ReportResponse, Report, Artifact]:
    """Generate an immutable report artifact and persist Report + Artifact rows.

    Flushes without committing so the caller commits atomically with the audit event.
    """
    project = db.get(Project, project_id)
    if project is None or project.archived_at is not None:
        raise CivilAIError(
            status_code=404,
            error_code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
    revision = db.get(ProjectRevision, revision_id)
    if revision is None or revision.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Project revision not found in this project.",
        )

    report_id = new_uuid7()
    artifact_id = new_uuid7()
    generated_at = datetime.now(UTC)

    doc = collect_report_document(
        db,
        report_id=report_id,
        project=project,
        revision=revision,
        payload=payload,
        generated_by=actor,
        generated_at=generated_at,
    )

    content_bytes, media_type, ext = render_report(doc, payload.format)
    storage_key, sha256_hex, size_bytes = write_artifact_bytes(
        artifact_id=artifact_id,
        extension=ext,
        data=content_bytes,
    )

    ts_slug = generated_at.strftime("%Y%m%dT%H%M%SZ")
    filename = (
        f"{_slug(project.project_code)}_rev{revision.rev_number}_"
        f"{payload.report_type.value.lower()}_{ts_slug}{ext}"
    )

    artifact = Artifact(
        id=artifact_id,
        project_id=project.id,
        revision_id=revision.id,
        module=ModuleName.REPORTING,
        kind=f"REPORT_{payload.format.value.upper()}",
        original_filename=filename,
        storage_key=storage_key,
        mime_type=media_type,
        size_bytes=size_bytes,
        sha256=sha256_hex,
        data_origin=(
            DataOrigin.SYNTHETIC_DEMO
            if doc["is_synthetic_demo"]
            else DataOrigin.USER_MANUAL_INPUT
        ),
        uploaded_by=actor.id,
        created_at=generated_at,
    )
    db.add(artifact)
    db.flush()

    report = Report(
        id=report_id,
        project_id=project.id,
        revision_id=revision.id,
        artifact_id=artifact.id,
        report_type=payload.report_type.value,
        contains_unapproved_safety_critical=bool(doc["contains_unapproved_safety_critical"]),
        is_synthetic_demo=bool(doc["is_synthetic_demo"]),
        included_calc_run_ids_json=list(doc["included_calc_run_ids"]),
        generated_by=actor.id,
        generated_at=generated_at,
    )
    db.add(report)
    db.flush()

    return _to_response(report, artifact, revision.rev_number), report, artifact


def list_reports(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID | None = None,
    report_type: ReportType | None = None,
    limit: int = 100,
) -> list[ReportResponse]:
    """List immutable report snapshots for a project."""
    stmt = (
        select(Report, Artifact, ProjectRevision.rev_number)
        .join(Artifact, Artifact.id == Report.artifact_id)
        .join(ProjectRevision, ProjectRevision.id == Report.revision_id)
        .where(Report.project_id == project_id)
        .order_by(desc(Report.generated_at))
        .limit(limit)
    )
    if revision_id is not None:
        stmt = stmt.where(Report.revision_id == revision_id)
    if report_type is not None:
        stmt = stmt.where(Report.report_type == report_type.value)

    rows = db.execute(stmt).all()
    return [_to_response(rep, art, rev_num) for rep, art, rev_num in rows]


def get_report_or_404(
    db: Session,
    *,
    project_id: uuid.UUID,
    report_id: uuid.UUID,
) -> tuple[Report, Artifact, ProjectRevision]:
    """Fetch report snapshot + artifact + revision strictly scoped to project_id."""
    report = db.get(Report, report_id)
    if report is None or report.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REPORT_NOT_FOUND",
            message="Report not found in this project.",
        )
    artifact = db.get(Artifact, report.artifact_id)
    revision = db.get(ProjectRevision, report.revision_id)
    if artifact is None or revision is None:
        raise CivilAIError(
            status_code=404,
            error_code="REPORT_ARTIFACT_MISSING",
            message="Report artifact metadata is missing.",
        )
    return report, artifact, revision


def load_report_bytes(artifact: Artifact) -> bytes:
    """Read persisted report bytes safely via content-addressed storage helper."""
    try:
        return read_artifact_bytes(storage_key=artifact.storage_key)
    except (FileNotFoundError, ValueError) as exc:
        raise CivilAIError(
            status_code=404,
            error_code="REPORT_FILE_NOT_FOUND",
            message="Report file could not be located in artifact storage.",
            details={"artifact_id": str(artifact.id)},
        ) from exc
