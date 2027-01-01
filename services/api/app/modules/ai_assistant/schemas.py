"""Pydantic schemas for the CivilAI AI Engineering Assistant module.

Covers both the backward-compatible deterministic read-only `/query` contract
and the full project-aware tool-calling `/chat`, `/context`, and `/tools` contracts.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.shared.enums import ValidationStatus

AssistantProviderMode = Literal[
    "LOCAL_DEMONSTRATION_MODE",
    "LIVE_GEMINI",
    "UNAVAILABLE_PROVIDER",
]

ResultProvenanceLabel = Literal[
    "CALCULATED",
    "ESTIMATED",
    "PARAMETRIC_UNVERIFIED",
    "INDEPENDENTLY_CHECKED",
    "ENGINEER_APPROVED",
    "SYNTHETIC_DEMO",
    "NOT_APPLICABLE",
]


# ---------------------------------------------------------------------------
# Backward-compatible read-only /query contract
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Provider capabilities & tool catalog
# ---------------------------------------------------------------------------


class ToolDefinitionResponse(BaseModel):
    """Public metadata for a deterministic backend tool callable by the assistant."""

    name: str
    description: str
    category: Literal["read", "bim", "qto", "structural", "status", "guard"]
    mutates_state: bool
    safety_critical: bool
    allowed_roles: list[str]
    required_inputs: list[str]
    parameters_schema: dict[str, Any]


class AssistantCapabilitiesResponse(BaseModel):
    """Honest runtime status of the configurable AI provider and safety rules."""

    mode: AssistantProviderMode
    provider: str
    model: str | None = None
    external_llm_configured: bool
    live_ai_connected: bool
    demonstration_mode: bool
    can_approve_engineering: bool = False
    can_invent_inputs: bool = False
    provider_note: str
    supported_tools: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Project-aware context snapshot
# ---------------------------------------------------------------------------


class ProjectContextBimSummary(BaseModel):
    """Summary of the active BIM model persisted for the selected revision."""

    bim_model_id: uuid.UUID
    ifc_schema: str
    element_count: int
    length_unit: str | None = None
    area_unit: str | None = None
    volume_unit: str | None = None
    parser_engine: str
    data_origin: str | None = None
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    counts_by_storey: dict[str, int] = Field(default_factory=dict)


class ProjectContextQtoSummary(BaseModel):
    """Summary of the latest QTO snapshot persisted for the selected revision."""

    snapshot_id: uuid.UUID
    line_count: int
    element_count: int
    validation_status: ValidationStatus
    sources_breakdown: dict[str, int] = Field(default_factory=dict)


class ProjectContextCalcRunItem(BaseModel):
    """Compact summary of a persisted calculation run and its actual approval state."""

    calc_run_id: uuid.UUID
    module: str
    method_name: str
    software_engine: str
    validation_status: ValidationStatus
    is_safety_critical: bool
    is_synthetic_demo: bool
    reviewed: bool
    approved_by_engineer: bool
    latest_decision: str | None = None
    latest_reviewer_role: str | None = None


class ProjectContextSnapshot(BaseModel):
    """Grounded PostgreSQL snapshot injected into every assistant turn."""

    project_id: uuid.UUID
    project_code: str
    project_name: str
    building_type: str
    design_code_ref: str | None = None
    site_crs_epsg: int | None = None
    default_currency: str | None = None
    is_synthetic_demo: bool
    revision_id: uuid.UUID
    rev_number: int
    revision_label: str
    revision_status: str
    revision_locked: bool
    total_revisions: int
    buildings_count: int
    element_count: int
    element_counts_by_category: dict[str, int] = Field(default_factory=dict)
    open_issues_count: int
    bim_model: ProjectContextBimSummary | None = None
    latest_qto: ProjectContextQtoSummary | None = None
    calc_run_counts_by_status: dict[str, int] = Field(default_factory=dict)
    recent_calc_runs: list[ProjectContextCalcRunItem] = Field(default_factory=list)
    captured_at: datetime


# ---------------------------------------------------------------------------
# Structured requirement interpretation & tool execution results
# ---------------------------------------------------------------------------


class MissingInputItem(BaseModel):
    """Explicit required input missing from a user's request (never defaulted)."""

    name: str
    description: str
    expected_unit: str | None = None
    value_type: Literal["number", "string", "integer", "enum"] = "string"
    allowed_values: list[str] | None = None


class ExtractedParameter(BaseModel):
    """Explicit value (and unit if physical) extracted from user input."""

    value: Any
    unit: str | None = None
    source: Literal["USER_MESSAGE", "STRUCTURED_INPUT"] = "USER_MESSAGE"


class InterpretedRequirement(BaseModel):
    """Structured interpretation of what the user requested before tool execution."""

    intent: str
    domain: Literal[
        "project",
        "bim",
        "qto_cost",
        "structural",
        "standards",
        "validation",
        "unavailable_service",
        "safety_refusal",
        "general",
    ]
    requested_action: str
    extracted_params: dict[str, ExtractedParameter] = Field(default_factory=dict)
    missing_required_inputs: list[MissingInputItem] = Field(default_factory=list)
    assumptions_identified: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    target_tool: str | None = None
    interpreter_source: Literal["GEMINI_API", "LOCAL_DEMO_RULE_PARSER", "SAFETY_GUARDRAIL"]


class ValueWithUnit(BaseModel):
    """Physical or counted value carrying an explicit unit and classification."""

    name: str
    value: Any
    unit: str | None = None
    formula_note: str | None = None
    provenance: ResultProvenanceLabel = "CALCULATED"


class CalculationResultCard(BaseModel):
    """Structured, honest engineering/platform result produced by a real backend service."""

    calc_run_id: uuid.UUID | None = None
    module: str
    method_name: str
    method_version: str | None = None
    software_engine: str
    result_classification: ResultProvenanceLabel
    validation_status: str
    is_safety_critical: bool = False
    is_synthetic_demo: bool = False
    reviewed: bool = False
    approved_by_engineer: bool = False
    approval_note: str
    inputs: list[ValueWithUnit] = Field(default_factory=list)
    outputs: list[ValueWithUnit] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    inputs_hash: str | None = None
    extra_metadata: dict[str, Any] = Field(default_factory=dict)


class ToolCallTrace(BaseModel):
    """Auditable trace of a single deterministic tool invocation."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: Literal["SUCCEEDED", "MISSING_INPUTS", "VALIDATION_ERROR", "UNAVAILABLE", "FORBIDDEN", "ERROR"]
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float = 0.0
    summary: str
    missing_inputs: list[MissingInputItem] = Field(default_factory=list)


class ChatTurn(BaseModel):
    """Previous conversation turn supplied by the client for multi-turn context."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AssistantChatRequest(BaseModel):
    """Request payload for the project-aware AI Engineering Assistant chat endpoint."""

    message: str = Field(..., min_length=1, max_length=4000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=30)
    structured_inputs: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional explicit typed inputs supplied via missing-input prompts (never guessed).",
    )
    requested_tool: str | None = Field(
        default=None,
        description="Optional explicit tool hint when submitting missing required inputs from the UI.",
    )


class AssistantChatResponse(BaseModel):
    """Honest, fully grounded conversational response from the CivilAI AI Assistant."""

    mode: AssistantProviderMode
    provider: str
    model: str | None = None
    live_ai_connected: bool
    external_llm_configured: bool
    demonstration_mode: bool
    answered: bool
    refused: bool
    refusal_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    reply: str
    interpretation: InterpretedRequirement
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)
    calculation_results: list[CalculationResultCard] = Field(default_factory=list)
    missing_required_inputs: list[MissingInputItem] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    citations: list[CitationItem] = Field(default_factory=list)
    context_summary: ProjectContextSnapshot | None = None
    can_approve_engineering: bool = False
    can_invent_inputs: bool = False
    timestamp: datetime
