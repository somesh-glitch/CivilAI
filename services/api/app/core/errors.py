"""Standardized API error envelope and exception handlers."""

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ErrorEnvelope(BaseModel):
    error_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str
    recoverable: bool = True


class CivilAIError(Exception):
    """Domain error translated cleanly into ErrorEnvelope."""

    def __init__(
        self,
        *,
        status_code: int,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
        recoverable: bool = True,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details or {}
        self.recoverable = recoverable


def _corr_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", "unknown")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(CivilAIError)
    async def handle_civilai_error(request: Request, exc: CivilAIError) -> JSONResponse:
        payload = ErrorEnvelope(
            error_code=exc.error_code,
            message=exc.message,
            details=exc.details,
            correlation_id=_corr_id(request),
            recoverable=exc.recoverable,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        payload = ErrorEnvelope(
            error_code=f"HTTP_{exc.status_code}",
            message=str(exc.detail),
            details={},
            correlation_id=_corr_id(request),
            recoverable=exc.status_code < 500,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        safe_errors = jsonable_encoder(exc.errors())
        first_msg = (
            safe_errors[0].get("msg", "Request payload failed schema validation.")
            if isinstance(safe_errors, list) and safe_errors and isinstance(safe_errors[0], dict)
            else "Request payload failed schema validation."
        )
        payload = ErrorEnvelope(
            error_code="VALIDATION_ERROR",
            message=str(first_msg),
            details={"errors": safe_errors},
            correlation_id=_corr_id(request),
            recoverable=True,
        )
        return JSONResponse(status_code=422, content=jsonable_encoder(payload.model_dump()))
