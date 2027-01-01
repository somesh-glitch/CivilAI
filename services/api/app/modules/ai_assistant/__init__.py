"""CivilAI AI Engineering Assistant module (configurable Gemini + local demo mode)."""

from app.modules.ai_assistant.providers import get_capabilities_response, resolve_provider_status
from app.modules.ai_assistant.router import router
from app.modules.ai_assistant.schemas import (
    AssistantCapabilitiesResponse,
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantQueryRequest,
    AssistantQueryResponse,
    CitationItem,
)
from app.modules.ai_assistant.service import (
    answer_grounded_query,
    evaluate_guardrails,
    handle_assistant_chat,
    interpret_requirement_local,
)
from app.modules.ai_assistant.tools import TOOL_DEFINITIONS, execute_tool

__all__ = [
    "AssistantCapabilitiesResponse",
    "AssistantChatRequest",
    "AssistantChatResponse",
    "AssistantQueryRequest",
    "AssistantQueryResponse",
    "CitationItem",
    "TOOL_DEFINITIONS",
    "answer_grounded_query",
    "evaluate_guardrails",
    "execute_tool",
    "get_capabilities_response",
    "handle_assistant_chat",
    "interpret_requirement_local",
    "resolve_provider_status",
    "router",
]
