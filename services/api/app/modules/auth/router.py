"""Authentication routes (/api/v1/auth/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, record_audit_event
from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.core.security import create_access_token, hash_password, verify_password
from app.modules.projects.models import User
from app.modules.projects.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.shared.enums import ModuleName

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _to_user_response(u: User) -> UserResponse:
    return UserResponse(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        global_role=u.global_role,
        license_ref=u.license_ref,
        jurisdiction=u.jurisdiction,
        is_active=u.is_active,
        created_at=u.created_at,
    )


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:  # noqa: B008
    email_norm = payload.email.lower().strip()
    existing = db.scalar(select(User).where(User.email == email_norm))
    if existing is not None:
        raise CivilAIError(
            status_code=409,
            error_code="EMAIL_ALREADY_REGISTERED",
            message="An account with this email already exists.",
        )

    user = User(
        id=new_uuid7(),
        email=email_norm,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        global_role=payload.global_role,
        license_ref=payload.license_ref,
        jurisdiction=payload.jurisdiction,
    )
    db.add(user)
    db.flush()

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="USER_REGISTERED",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        payload={"role": user.global_role.value},
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(subject=str(user.id), role=user.global_role)
    return TokenResponse(access_token=token, user=_to_user_response(user))


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:  # noqa: B008
    email_norm = payload.email.lower().strip()
    user = db.scalar(select(User).where(User.email == email_norm))
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise CivilAIError(
            status_code=401,
            error_code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    record_audit_event(
        db,
        request=request,
        module=ModuleName.PROJECTS,
        action="USER_LOGIN",
        entity_type="user",
        entity_id=user.id,
        actor=user,
    )
    db.commit()

    token = create_access_token(subject=str(user.id), role=user.global_role)
    return TokenResponse(access_token=token, user=_to_user_response(user))


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:  # noqa: B008
    return _to_user_response(current_user)
