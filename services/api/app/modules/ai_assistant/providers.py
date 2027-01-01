"""Configurable AI provider layer (Gemini REST API + honest Local Demo Mode).

Design:
- Reads ``CIVILAI_LLM_ENABLED``, ``CIVILAI_LLM_PROVIDER``, ``CIVILAI_LLM_MODEL``,
  and ``CIVILAI_LLM_API_KEY`` from ``app.core.config.get_settings()``.
- When Gemini credentials are configured and enabled, ``GeminiProvider`` calls Google's
  official ``generateContent`` REST endpoint via ``httpx`` with native function calling.
- When credentials are NOT configured, resolves honestly to ``LOCAL_DEMONSTRATION_MODE``
  (never pretending that a live AI model is connected).
- On Gemini network/auth/API errors, returns an explicit error instead of hallucinating.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.modules.ai_assistant.schemas import (
    AssistantCapabilitiesResponse,
    AssistantProviderMode,
    ChatTurn,
    ProjectContextSnapshot,
)
from app.modules.ai_assistant.tools import (
    TOOL_DEFINITIONS,
    ToolExecutionContext,
    ToolExecutionOutcome,
    execute_tool,
    get_gemini_function_declarations,
)

logger = logging.getLogger("civilai.ai_assistant.providers")

_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_MAX_TOOL_ROUNDS = 4


@dataclass(frozen=True)
class ProviderStatus:
    mode: AssistantProviderMode
    provider: str
    model: str | None
    external_llm_configured: bool
    live_ai_connected: bool
    demonstration_mode: bool
    provider_note: str


def resolve_provider_status(settings: Settings | None = None) -> ProviderStatus:
    """Inspect runtime settings and honestly classify the active AI provider mode."""
    cfg = settings or get_settings()
    enabled = bool(cfg.civilai_llm_enabled)
    provider = (cfg.civilai_llm_provider or "").strip().lower()
    api_key = (cfg.civilai_llm_api_key or "").strip()
    model = (getattr(cfg, "civilai_llm_model", "") or "gemini-2.0-flash").strip()

    if not enabled or provider in {"", "none", "local", "local_demo", "demo"}:
        return ProviderStatus(
            mode="LOCAL_DEMONSTRATION_MODE",
            provider="local_demo",
            model=None,
            external_llm_configured=False,
            live_ai_connected=False,
            demonstration_mode=True,
            provider_note=(
                "No external LLM credentials configured. Running in clearly labelled LOCAL "
                "DEMONSTRATION MODE using deterministic requirement parsing and real CivilAI "
                "backend tool calls. No live AI model is connected."
            ),
        )

    if provider == "gemini":
        if not api_key:
            return ProviderStatus(
                mode="LOCAL_DEMONSTRATION_MODE",
                provider="gemini_unconfigured",
                model=model,
                external_llm_configured=False,
                live_ai_connected=False,
                demonstration_mode=True,
                provider_note=(
                    "CIVILAI_LLM_PROVIDER=gemini is set, but CIVILAI_LLM_API_KEY is empty. "
                    "Running in LOCAL DEMONSTRATION MODE (no live Gemini connection)."
                ),
            )
        return ProviderStatus(
            mode="LIVE_GEMINI",
            provider="gemini",
            model=model,
            external_llm_configured=True,
            live_ai_connected=True,
            demonstration_mode=False,
            provider_note=(
                f"Gemini API configured (model={model}). All engineering calculations still "
                "execute through deterministic CivilAI backend tools."
            ),
        )

    return ProviderStatus(
        mode="UNAVAILABLE_PROVIDER",
        provider=provider,
        model=model or None,
        external_llm_configured=False,
        live_ai_connected=False,
        demonstration_mode=False,
        provider_note=(
            f"Unsupported AI provider '{provider}'. Supported values are 'gemini' or empty/local_demo."
        ),
    )


def get_capabilities_response(settings: Settings | None = None) -> AssistantCapabilitiesResponse:
    status = resolve_provider_status(settings)
    return AssistantCapabilitiesResponse(
        mode=status.mode,
        provider=status.provider,
        model=status.model,
        external_llm_configured=status.external_llm_configured,
        live_ai_connected=status.live_ai_connected,
        demonstration_mode=status.demonstration_mode,
        can_approve_engineering=False,
        can_invent_inputs=False,
        provider_note=status.provider_note,
        supported_tools=[t.name for t in TOOL_DEFINITIONS],
    )


def build_system_instruction(context: ProjectContextSnapshot) -> str:
    """Strict CivilAI engineering honesty system prompt grounded in live project context."""
    ctx_json = json.dumps(
        {
            "project_code": context.project_code,
            "project_name": context.project_name,
            "building_type": context.building_type,
            "design_code_ref": context.design_code_ref,
            "revision_number": context.rev_number,
            "revision_label": context.revision_label,
            "revision_status": context.revision_status,
            "element_count": context.element_count,
            "has_bim_model": context.bim_model is not None,
            "has_qto_snapshot": context.latest_qto is not None,
            "calc_run_counts_by_status": context.calc_run_counts_by_status,
        }
    )
    return (
        "You are the CivilAI AI Engineering Assistant, a strictly controlled interface "
        "to the CivilAI civil engineering platform.\n"
        "MANDATORY RULES:\n"
        "1. NEVER fabricate, estimate, or invent engineering calculation numbers or missing inputs "
        "(loads, spans, soil values, unit rates, grades, setbacks, dimensions).\n"
        "2. When a user asks for a calculation, BIM generation, quantity extraction, or project fact, "
        "ALWAYS call the appropriate CivilAI tool/function and present its exact output.\n"
        "3. Always display physical units alongside every value, identify the calculation engine, "
        "list assumptions/limitations, distinguish ESTIMATED from CALCULATED results, and state "
        "whether the result has been reviewed.\n"
        "4. REFUSE to claim engineering approval unless the tool output shows "
        "approved_by_engineer=true with a persisted ApprovalRecord.\n"
        "5. For unconfigured workers (OpenSeesPy 3D FEA, code design checks, photogrammetry, "
        "external hazard APIs), call check_unavailable_service and report HTTP 501 honestly.\n"
        "6. If required inputs are missing, ask the user for those exact inputs instead of guessing.\n"
        f"CURRENT PROJECT CONTEXT: {ctx_json}"
    )


class ProviderCallError(RuntimeError):
    """Raised when a configured external AI provider fails cleanly."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass
class GeminiRunResult:
    reply_text: str
    outcomes: list[ToolExecutionOutcome]


class GeminiProvider:
    """Google Gemini REST API client with bounded multi-turn function calling."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.0-flash",
        timeout_seconds: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client

    def run_with_tools(
        self,
        *,
        message: str,
        history: list[ChatTurn],
        context: ProjectContextSnapshot,
        tool_ctx: ToolExecutionContext,
    ) -> GeminiRunResult:
        url = f"{_GEMINI_API_BASE}/{self.model}:generateContent"
        contents: list[dict[str, Any]] = []
        for turn in history[-12:]:
            contents.append(
                {
                    "role": "user" if turn.role == "user" else "model",
                    "parts": [{"text": turn.content}],
                }
            )
        contents.append({"role": "user", "parts": [{"text": message}]})

        tools_payload = [{"functionDeclarations": get_gemini_function_declarations()}]
        system_payload = {"parts": [{"text": build_system_instruction(context)}]}
        outcomes: list[ToolExecutionOutcome] = []

        owns_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self.timeout_seconds)
        try:
            for _round in range(_MAX_TOOL_ROUNDS):
                body = {
                    "system_instruction": system_payload,
                    "contents": contents,
                    "tools": tools_payload,
                    "generationConfig": {"temperature": 0.1},
                }
                try:
                    resp = client.post(
                        url,
                        headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                        json=body,
                    )
                except httpx.HTTPError as exc:
                    raise ProviderCallError(
                        "PROVIDER_UNREACHABLE",
                        f"Could not reach Gemini API ({self.model}): {exc}",
                    ) from exc

                if resp.status_code >= 400:
                    raise ProviderCallError(
                        f"GEMINI_HTTP_{resp.status_code}",
                        f"Gemini API returned HTTP {resp.status_code}: {resp.text[:300]}",
                    )

                try:
                    data = resp.json()
                except ValueError as exc:
                    raise ProviderCallError(
                        "PROVIDER_BAD_RESPONSE",
                        "Gemini API returned non-JSON response payload.",
                    ) from exc

                candidates = data.get("candidates") or []
                if not candidates:
                    raise ProviderCallError(
                        "PROVIDER_EMPTY_RESPONSE",
                        "Gemini API returned no candidate responses.",
                    )
                parts = (candidates[0].get("content") or {}).get("parts") or []
                fn_calls = [p["functionCall"] for p in parts if isinstance(p, dict) and "functionCall" in p]
                text_parts = [p["text"] for p in parts if isinstance(p, dict) and "text" in p]

                if not fn_calls:
                    final_text = "\n".join(text_parts).strip()
                    if not final_text and outcomes:
                        final_text = "\n\n".join(o.summary_text for o in outcomes)
                    return GeminiRunResult(
                        reply_text=final_text or "Gemini returned an empty response.",
                        outcomes=outcomes,
                    )

                contents.append({"role": "model", "parts": parts})
                fn_response_parts: list[dict[str, Any]] = []
                for fc in fn_calls:
                    fn_name = str(fc.get("name") or "")
                    fn_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    outcome = execute_tool(fn_name, fn_args, tool_ctx)
                    outcomes.append(outcome)
                    fn_response_parts.append(
                        {
                            "functionResponse": {
                                "name": fn_name,
                                "response": {
                                    "status": outcome.trace.status,
                                    "summary": outcome.summary_text,
                                    "data": outcome.model_payload,
                                },
                            }
                        }
                    )
                contents.append({"role": "user", "parts": fn_response_parts})

            logger.warning("gemini_max_tool_rounds_reached", extra={"model": self.model})
            return GeminiRunResult(
                reply_text="\n\n".join(o.summary_text for o in outcomes)
                or "Reached maximum tool-calling rounds without a final message.",
                outcomes=outcomes,
            )
        finally:
            if owns_client:
                client.close()
