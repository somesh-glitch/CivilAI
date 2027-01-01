"""FastAPI router for the CivilAI AI Engineering Assistant module.

Exposes:
- `POST /query`: backward-compatible deterministic read-only grounded query endpoint.
- `GET /context`: live PostgreSQL project/revision context snapshot.
- `GET /tools`: registered deterministic backend tools & schemas.
- `POST /chat`: full project-aware conversational interface with structured requirement
  interpretation, Gemini function calling (when configured) or honest LOCAL_DEMONSTRATION_MODE,
  and direct execution of real deterministic CivilAI backend services.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, require_project_role
from app.core.errors import CivilAIError
from app.modules.ai_assistant.schemas import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantQueryRequest,
    AssistantQueryResponse,
    ProjectContextSnapshot,
    ToolDefinitionResponse,
)
from app.modules.ai_assistant.service import answer_grounded_query, handle_assistant_chat
from app.modules.ai_assistant.tools import TOOL_DEFINITIONS, build_project_context
from app.modules.projects.models import ProjectRevision, User

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/assistant",
    tags=["ai_assistant"],
)


def _ensure_revision(
    db: Session, *, project_id: uuid.UUID, revision_id: uuid.UUID
) -> ProjectRevision:
    revision = db.get(ProjectRevision, revision_id)
    if revision is None or revision.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found for this project.",
        )
    return revision


@router.get("/context", response_model=ProjectContextSnapshot)
def get_assistant_context(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProjectContextSnapshot:
    """Return the live PostgreSQL project/revision context snapshot used by the assistant."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision(db, project_id=project_id, revision_id=revision_id)
    return build_project_context(db, project_id, revision_id)


@router.get("/tools", response_model=list[ToolDefinitionResponse])
def list_assistant_tools(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ToolDefinitionResponse]:
    """List the deterministic backend tools callable by the AI assistant."""
    require_project_role(db, project_id=project_id, user=current_user)
    _ensure_revision(db, project_id=project_id, revision_id=revision_id)
    return list(TOOL_DEFINITIONS)


@router.post("/chat", response_model=AssistantChatResponse)
def chat_with_assistant(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: AssistantChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssistantChatResponse:
    """Execute a controlled, project-aware AI Engineering Assistant chat turn."""
    member = require_project_role(db, project_id=project_id, user=current_user)
    return handle_assistant_chat(
        db=db,
        request=request,
        actor=current_user,
        actor_role=member.role,
        project_id=project_id,
        revision_id=revision_id,
        payload=payload,
    )


@router.post("/query", response_model=AssistantQueryResponse)
def query_assistant(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: AssistantQueryRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssistantQueryResponse:
    """Execute a deterministic read-only grounded query with strict safety refusals."""
    require_project_role(db, project_id=project_id, user=current_user)
    return answer_grounded_query(
        db=db,
        project_id=project_id,
        revision_id=revision_id,
        question=payload.question,
    )
