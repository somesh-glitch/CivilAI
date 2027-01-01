"""FastAPI router exposing CivilAI's central Indian Standards (IS/BIS) registry."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.errors import CivilAIError
from app.modules.standards.registry import (
    BIS_COPYRIGHT_NOTICE,
    REGISTRY_VERIFIED_DATE,
    REGISTRY_VERSION,
    STANDARDS_REGISTRY,
    build_reference_tables_response,
    get_standard,
    search_standards,
)
from app.modules.standards.schemas import (
    ReferenceTablesResponse,
    StandardEntry,
    StandardsListResponse,
    StandardsLookupResponse,
)

router = APIRouter(prefix="/api/v1/standards", tags=["standards"])


@router.get("", response_model=StandardsListResponse)
def list_standards() -> StandardsListResponse:
    """List all tracked BIS / Indian Standard records with edition, amendment & status metadata."""
    return StandardsListResponse(
        total=len(STANDARDS_REGISTRY),
        registry_version=REGISTRY_VERSION,
        verified_date=REGISTRY_VERIFIED_DATE,
        copyright_notice=BIS_COPYRIGHT_NOTICE,
        standards=list(STANDARDS_REGISTRY),
    )


@router.get("/tables", response_model=ReferenceTablesResponse)
def get_reference_tables() -> ReferenceTablesResponse:
    """Expose verified BIS quantitative lookup tables used by CivilAI calculation engines."""
    return build_reference_tables_response()


@router.get("/lookup", response_model=StandardsLookupResponse)
def lookup_standards(
    query: str = Query(default="", description="Keyword, IS code number, or clause reference."),
    module: str | None = Query(default=None, description="Optional CivilAI module filter."),
) -> StandardsLookupResponse:
    """Search the central BIS standards registry for grounded citations."""
    matches = search_standards(query=query, module=module)
    return StandardsLookupResponse(
        query=query,
        module=module,
        match_count=len(matches),
        matches=matches,
        disclaimer=BIS_COPYRIGHT_NOTICE,
    )


@router.get("/{code_id}", response_model=StandardEntry)
def get_standard_detail(code_id: str) -> StandardEntry:
    """Retrieve a single BIS standard entry by registry ID or code number."""
    entry = get_standard(code_id)
    if entry is None:
        raise CivilAIError(
            status_code=404,
            error_code="STANDARD_NOT_FOUND",
            message=f"Indian Standard '{code_id}' is not present in CivilAI's verified registry.",
            details={"requested": code_id},
            recoverable=True,
        )
    return entry
