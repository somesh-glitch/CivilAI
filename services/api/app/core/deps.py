"""FastAPI dependencies for authentication, RBAC, and audit logging."""

from __future__ import annotations

import uuid
from typing import Any

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.core.security import decode_access_token
from app.modules.projects.models import AuditEvent, ProjectMember, User
from app.shared.enums import ModuleName, UserRole

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> User:
    if credentials is None or not credentials.credentials:
        raise CivilAIError(
            status_code=401,
            error_code="AUTHENTICATION_REQUIRED",
            message="Missing Bearer authentication token.",
        )
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(claims["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise CivilAIError(
            status_code=401,
            error_code="INVALID_TOKEN",
            message="Invalid or expired authentication token.",
        ) from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise CivilAIError(
            status_code=401,
            error_code="USER_INACTIVE",
            message="Account not found or inactive.",
        )
    return user


def require_project_role(
    db: Session,
    *,
    project_id: uuid.UUID,
    user: User,
    allowed_roles: set[UserRole] | None = None,
) -> ProjectMember:
    member = db.get(ProjectMember, (project_id, user.id))
    if member is None:
        raise CivilAIError(
            status_code=404,
            error_code="PROJECT_NOT_FOUND",
            message="Project not found or you do not have access.",
        )
    if allowed_roles is not None and member.role not in allowed_roles:
        raise CivilAIError(
            status_code=403,
            error_code="FORBIDDEN_ROLE",
            message=f"Role '{member.role.value}' is not authorized for this action.",
            details={"allowed_roles": sorted(r.value for r in allowed_roles)},
        )
    return member


def record_audit_event(
    db: Session,
    *,
    request: Request,
    module: ModuleName,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    actor: User | None,
    project_id: uuid.UUID | None = None,
    revision_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> AuditEvent:
    corr_raw = getattr(request.state, "correlation_id", None)
    try:
        corr_uuid = uuid.UUID(str(corr_raw)) if corr_raw else new_uuid7()
    except ValueError:
        corr_uuid = new_uuid7()

    event = AuditEvent(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        correlation_id=corr_uuid,
        actor_user_id=actor.id if actor else None,
        actor_role=actor.global_role.value if actor else "ANONYMOUS",
        module=module,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        payload_json=payload or {},
    )
    db.add(event)
    return event
