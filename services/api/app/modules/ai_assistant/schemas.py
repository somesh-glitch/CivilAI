"""Pydantic schemas for the deterministic read-only AI assistant module."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class AssistantQueryRequest(BaseModel):
    """Natural-language question scoped to a project revision."""

    question: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Read-only query about persisted project revision facts.",
    )


class CitationItem(BaseModel):
    """Exact persisted database record citation supporting a grounded response."""

    entity_type: str = Field(..., description="Entity kind (e.g., calc_run, element, revision).")
    entity_id: uuid.UUID = Field(..., description="Exact UUID of the cited database record.")
    label: str = Field(..., description="Short human-readable identifier for the cited record.")


class AssistantQueryResponse(BaseModel):
    """Honest response envelope for deterministic read-only grounded queries."""

    mode: Literal["DETERMINISTIC_READ_ONLY"] = "DETERMINISTIC_READ_ONLY"
    answered: bool
    refused: bool
    refusal_reason: str | None = None
    answer: str
    citations: list[CitationItem] = Field(default_factory=list)
    external_llm_configured: bool = False
