"""FastAPI router for grounded read-only AI engineering assistant queries."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, require_project_role
from app.modules.ai_assistant.schemas import AssistantQueryRequest, AssistantQueryResponse
from app.modules.ai_assistant.service import answer_grounded_query
from app.modules.projects.models import User

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/revisions/{revision_id}/assistant",
    tags=["ai_assistant"],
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
