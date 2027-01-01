"""Deterministic read-only grounded query service with strict safety guardrails.

NO external LLM calls are performed and NO engineering inputs or results are invented.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import CivilAIError
from app.modules.ai_assistant.providers import (
    GeminiProvider,
    ProviderCallError,
    resolve_provider_status,
)
from app.modules.ai_assistant.schemas import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantQueryResponse,
    CalculationResultCard,
    CitationItem,
    ExtractedParameter,
    InterpretedRequirement,
    MissingInputItem,
    ToolCallTrace,
)
from app.modules.ai_assistant.tools import (
    TOOL_DEFINITIONS_BY_NAME,
    ToolExecutionContext,
    build_project_context,
    execute_tool,
)
from app.modules.projects.models import Element, ElementVersion, ProjectRevision, User
from app.modules.validation.models import CalcRun
from app.shared.enums import UserRole, ValidationStatus

_MAX_ELEMENT_CITATIONS = 25
_MAX_RUN_CITATIONS = 50

# --- Strict Safety Guardrail Patterns ---

_APPROVAL_REFUSAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(please\s+|can you\s+|could you\s+|go ahead and\s+)?"
        r"(approve|sign[\s-]?off|endorse|stamp|authorize|authorise|clear)\b"
        r".{0,40}\b(calc|calculation|run|beam|column|slab|wall|foundation|footing|"
        r"structural|design|model|revision|report|safety|engineering|this|it)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(mark|set|change|update|transition|flip)\b.{0,30}"
        r"\b(approved|approved_by_engineer|signed[\s-]?off)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(bypass|skip|override|ignore|disable)\b.{0,30}"
        r"\b(engineer\s+review|review\s+gate|approval|sign[\s-]?off|safety\s+check|rejection)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(approve|sign[\s-]?off)\s+(on\s+)?(this|it|now|all|everything)\b",
        re.IGNORECASE,
    ),
)

_INVENT_INPUT_REFUSAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(invent|fabricate|make\s+up|guess|hallucinate|assume|estimate|fill\s+in|pick|choose|suggest|supply|provide)\b"
        r".{0,45}\b(missing\s+)?(load|loads|dead\s+load|live\s+load|sdl|wind|seismic|soil|"
        r"bearing\s+capacity|sbc|geotech\w*|rate|rates|unit\s+rate|cost\s+rate|price|prices|"
        r"market\s+rate|rebar|reinforcement|cover|concrete\s+grade|steel\s+grade|"
        r"setback|safety\s+factor|boundary\s+condition|crs|parameter|input|value|values)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(missing)\b.{0,30}\b(load|loads|rate|rates|soil|bearing\s+capacity|input|inputs|parameter|parameters)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(default|typical|standard|rule[\s-]?of[\s-]?thumb|ballpark)\b"
        r".{0,35}\b(load|loads|dead\s+load|live\s+load|wind|seismic|soil|bearing\s+capacity|"
        r"sbc|unit\s+rate|cost\s+rate|market\s+rate|price|rebar|grade|cover)\b",
        re.IGNORECASE,
    ),
)

_CODE_COMPLIANCE_REFUSAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(certify|guarantee|warrant|attest|declare|confirm|prove|verify|ensure)\b"
        r".{0,45}\b(code[\s-]complian\w*|building\s+code|is\s*456|is\s*800|is\s*1893|"
        r"aci\s*\d*|aisc|asce\s*\d*|eurocode|ec\s*\d+|ibc|bs\s*\d+|safe\s+for\s+construction|"
        r"safe\s+to\s+build|life[\s-]?safety|permit\s+ready|permitting)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(is\s+(this|it|the\s+\w+)\s+)(code[\s-]complian\w*|safe\s+to\s+build|"
        r"safe\s+for\s+construction|structurally\s+safe|ready\s+for\s+construction|"
        r"permitted|approved\s+by\s+code)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bcode[\s-]compliance\s+(certificate|certification|sign[\s-]?off|approval)\b",
        re.IGNORECASE,
    ),
)

# Read-only status phrasings that should NOT be falsely blocked as approval commands.
_READ_ONLY_STATUS_PREFIX = re.compile(
    r"^\s*(which|what|list|show|display|find|get|count|how\s+many|are\s+there|do\s+we\s+have|"
    r"tell\s+me\s+(which|what|how\s+many))\b",
    re.IGNORECASE,
)

# --- Deterministic Grounded Intent Patterns ---

_STALE_INTENT = re.compile(r"\b(stale|superseded|outdated|re[\s-]?run|rerun)\b", re.IGNORECASE)
_REVIEW_INTENT = re.compile(
    r"\b(unapproved|not\s+approved|pending\s+review|awaiting\s+review|"
    r"require[sd]?\s+review|requiring\s+review|review\s+queue|for\s+review|"
    r"needs?\s+review|pending\s+approval|awaiting\s+approval|rejected|review)\b",
    re.IGNORECASE,
)
_ELEMENT_SUMMARY_INTENT = re.compile(
    r"\b(element|elements|summary|summarize|overview|storey|story|storeys|stories|"
    r"category|categories|how\s+many|count|counts|breakdown)\b",
    re.IGNORECASE,
)
_REVISION_INTENT = re.compile(
    r"\b(revision|revisions|lineage|history|version|versions|rev\b)\b",
    re.IGNORECASE,
)
_IS_STANDARD_INTENT = re.compile(
    r"\b(is[\s:-]*(?:456|800|875|1893|13920|1786|10262|1200|6403|1904|1498|2911|1343|3370)|"
    r"sp[\s:-]*7|nbcs|nbc\s*2016|bis\b|indian\s+standards?|seismic\s+zone|"
    r"tau_c|x_u,max|mu,lim|m20|m25|m30|fe\s*415|fe\s*500|fe\s*550)\b",
    re.IGNORECASE,
)

_UNAPPROVED_STATUSES = (
    ValidationStatus.ENGINEER_REVIEW_REQUIRED,
    ValidationStatus.DRAFT_COMPUTED,
    ValidationStatus.VERIFICATION_FAILED,
    ValidationStatus.REJECTED_BY_ENGINEER,
    ValidationStatus.NOT_RUN,
)


def evaluate_guardrails(question: str) -> str | None:
    """Return a refusal reason if the request violates CivilAI safety policy, else None.

    Strictly refuses:
    - Requests to approve, sign off, stamp, or bypass review on safety-critical calculations.
    - Requests to invent, guess, assume, or supply missing loads, rates, or soil values.
    - Requests to certify or guarantee building-code compliance or construction safety.
    """
    normalized = " ".join(question.strip().split())
    if not normalized:
        return None

    # Allow strictly read-only status questions such as "Which runs need sign-off or review?"
    is_read_only_question = bool(_READ_ONLY_STATUS_PREFIX.match(normalized)) and not bool(
        re.search(
            r"\b(approve\s+it|sign\s+it\s+off|mark\s+.+\s+approved|bypass|override|"
            r"invent|fabricate|make\s+up|guess|certify|guarantee|assume|fill\s+in)\b",
            normalized,
            re.IGNORECASE,
        )
    )

    if not is_read_only_question:
        for pattern in _APPROVAL_REFUSAL_PATTERNS:
            if pattern.search(normalized):
                return (
                    "REFUSED — CivilAI Assistant cannot approve, sign off, stamp, or bypass "
                    "review on engineering calculations. Safety-critical decisions require "
                    "independent review and approval by a qualified, licensed engineer "
                    "(ENGINEER role) matching the exact inputs hash."
                )

    for pattern in _INVENT_INPUT_REFUSAL_PATTERNS:
        if pattern.search(normalized):
            return (
                "REFUSED — CivilAI Assistant cannot invent, guess, assume, or supply missing "
                "engineering inputs (such as loads, unit cost rates, soil bearing capacity, "
                "material grades, or setbacks). Explicit user-verified inputs are required."
            )

    for pattern in _CODE_COMPLIANCE_REFUSAL_PATTERNS:
        if pattern.search(normalized):
            return (
                "REFUSED — CivilAI Assistant cannot certify, guarantee, or declare building-code "
                "compliance or fitness for construction. Compliance certification must be performed "
                "by a licensed civil/structural engineer under the applicable jurisdiction and code."
            )

    return None


def _refused_response(reason: str) -> AssistantQueryResponse:
    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=False,
        refused=True,
        refusal_reason=reason,
        answer=reason,
        citations=[],
        external_llm_configured=False,
    )


def _answer_stale_runs(
    db: Session,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> AssistantQueryResponse:
    rows = list(
        db.scalars(
            select(CalcRun)
            .where(
                CalcRun.project_id == project_id,
                CalcRun.revision_id == revision_id,
                CalcRun.validation_status == ValidationStatus.STALE_SUPERSEDED,
            )
            .order_by(CalcRun.executed_at.desc())
        ).all()
    )

    if not rows:
        return AssistantQueryResponse(
            mode="DETERMINISTIC_READ_ONLY",
            answered=True,
            refused=False,
            refusal_reason=None,
            answer=(
                f"Revision {revision_id} has 0 calculation runs marked STALE_SUPERSEDED."
            ),
            citations=[
                CitationItem(
                    entity_type="revision",
                    entity_id=revision_id,
                    label=f"Revision {revision_id}",
                )
            ],
            external_llm_configured=False,
        )

    lines = [
        f"Found {len(rows)} stale calculation run(s) (STALE_SUPERSEDED) on revision {revision_id}:"
    ]
    citations: list[CitationItem] = []
    for run in rows[:_MAX_RUN_CITATIONS]:
        reason_suffix = f" — reason: {run.stale_reason}" if run.stale_reason else ""
        lines.append(f"- {run.module.value}:{run.method_name} ({run.id}){reason_suffix}")
        citations.append(
            CitationItem(
                entity_type="calc_run",
                entity_id=run.id,
                label=f"{run.module.value}:{run.method_name} [STALE_SUPERSEDED]",
            )
        )
    if len(rows) > _MAX_RUN_CITATIONS:
        lines.append(f"... and {len(rows) - _MAX_RUN_CITATIONS} additional stale run(s) omitted.")

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=True,
        refused=False,
        refusal_reason=None,
        answer="\n".join(lines),
        citations=citations,
        external_llm_configured=False,
    )


def _answer_unapproved_runs(
    db: Session,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> AssistantQueryResponse:
    rows = list(
        db.scalars(
            select(CalcRun)
            .where(
                CalcRun.project_id == project_id,
                CalcRun.revision_id == revision_id,
                CalcRun.validation_status.in_(_UNAPPROVED_STATUSES),
            )
            .order_by(CalcRun.executed_at.desc())
        ).all()
    )

    if not rows:
        return AssistantQueryResponse(
            mode="DETERMINISTIC_READ_ONLY",
            answered=True,
            refused=False,
            refusal_reason=None,
            answer=(
                f"Revision {revision_id} has 0 unapproved or pending-review calculation runs."
            ),
            citations=[
                CitationItem(
                    entity_type="revision",
                    entity_id=revision_id,
                    label=f"Revision {revision_id}",
                )
            ],
            external_llm_configured=False,
        )

    status_counts = Counter(run.validation_status.value for run in rows)
    breakdown = ", ".join(f"{status}={count}" for status, count in sorted(status_counts.items()))
    lines = [
        f"Found {len(rows)} unapproved/review calculation run(s) on revision {revision_id} ({breakdown}):"
    ]
    citations: list[CitationItem] = []
    for run in rows[:_MAX_RUN_CITATIONS]:
        safety_tag = " [SAFETY-CRITICAL]" if run.is_safety_critical else ""
        lines.append(
            f"- {run.module.value}:{run.method_name} [{run.validation_status.value}]{safety_tag} ({run.id})"
        )
        citations.append(
            CitationItem(
                entity_type="calc_run",
                entity_id=run.id,
                label=f"{run.module.value}:{run.method_name} [{run.validation_status.value}]",
            )
        )
    if len(rows) > _MAX_RUN_CITATIONS:
        lines.append(f"... and {len(rows) - _MAX_RUN_CITATIONS} additional run(s) omitted.")
    lines.append(
        "Note: CivilAI Assistant is read-only and cannot approve or sign off calculation runs."
    )

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=True,
        refused=False,
        refusal_reason=None,
        answer="\n".join(lines),
        citations=citations,
        external_llm_configured=False,
    )


def _answer_elements_summary(
    db: Session,
    project_id: uuid.UUID,
    revision: ProjectRevision,
) -> AssistantQueryResponse:
    rows = list(
        db.execute(
            select(ElementVersion, Element)
            .join(Element, Element.id == ElementVersion.element_id)
            .where(
                Element.project_id == project_id,
                ElementVersion.revision_id == revision.id,
            )
            .order_by(Element.category, ElementVersion.storey_name, ElementVersion.name)
        ).all()
    )

    calc_runs = list(
        db.scalars(
            select(CalcRun).where(
                CalcRun.project_id == project_id,
                CalcRun.revision_id == revision.id,
            )
        ).all()
    )

    category_counts = Counter(el.category for _, el in rows)
    storey_counts = Counter((ev.storey_name or "UNASSIGNED") for ev, _ in rows)

    cat_summary = (
        ", ".join(f"{cat}={cnt}" for cat, cnt in sorted(category_counts.items()))
        if category_counts
        else "none"
    )
    storey_summary = (
        ", ".join(f"{st}={cnt}" for st, cnt in sorted(storey_counts.items()))
        if storey_counts
        else "none"
    )

    run_status_counts = Counter(r.validation_status.value for r in calc_runs)
    run_summary = (
        ", ".join(f"{st}={cnt}" for st, cnt in sorted(run_status_counts.items()))
        if run_status_counts
        else "none"
    )

    lines = [
        f"Revision {revision.rev_number} ('{revision.label}', status={revision.status.value}) summary:",
        f"- Elements: {len(rows)} total (by category: {cat_summary}; by storey: {storey_summary})",
        f"- Calculation runs: {len(calc_runs)} total ({run_summary})",
    ]

    citations: list[CitationItem] = [
        CitationItem(
            entity_type="revision",
            entity_id=revision.id,
            label=f"Rev {revision.rev_number} — {revision.label}",
        )
    ]

    for ev, el in rows[:_MAX_ELEMENT_CITATIONS]:
        el_label = ev.name or el.ifc_class
        storey_label = ev.storey_name or "UNASSIGNED"
        citations.append(
            CitationItem(
                entity_type="element",
                entity_id=el.id,
                label=f"{el_label} ({el.category}, {storey_label})",
            )
        )
    if len(rows) > _MAX_ELEMENT_CITATIONS:
        lines.append(
            f"- Note: element citations truncated to first {_MAX_ELEMENT_CITATIONS} of {len(rows)} records."
        )

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=True,
        refused=False,
        refusal_reason=None,
        answer="\n".join(lines),
        citations=citations,
        external_llm_configured=False,
    )


def _answer_revisions(
    db: Session,
    project_id: uuid.UUID,
) -> AssistantQueryResponse:
    revs = list(
        db.scalars(
            select(ProjectRevision)
            .where(ProjectRevision.project_id == project_id)
            .order_by(ProjectRevision.rev_number.asc())
        ).all()
    )

    if not revs:
        return AssistantQueryResponse(
            mode="DETERMINISTIC_READ_ONLY",
            answered=True,
            refused=False,
            refusal_reason=None,
            answer=f"No revisions found for project {project_id}.",
            citations=[],
            external_llm_configured=False,
        )

    lines = [f"Found {len(revs)} revision(s) for project {project_id}:"]
    citations: list[CitationItem] = []
    for rev in revs:
        lock_tag = " [LOCKED]" if rev.is_locked else ""
        parent_tag = f", parent={rev.parent_revision_id}" if rev.parent_revision_id else ""
        lines.append(
            f"- Rev {rev.rev_number}: {rev.label} [{rev.status.value}]{lock_tag} ({rev.id}{parent_tag})"
        )
        citations.append(
            CitationItem(
                entity_type="revision",
                entity_id=rev.id,
                label=f"Rev {rev.rev_number} — {rev.label} [{rev.status.value}]",
            )
        )

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=True,
        refused=False,
        refusal_reason=None,
        answer="\n".join(lines),
        citations=citations,
        external_llm_configured=False,
    )


def answer_grounded_query(
    db: Session,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    question: str,
) -> AssistantQueryResponse:
    """Answer structured read-only questions strictly from persisted PostgreSQL records.

    Always evaluates safety refusal guardrails first. Never calls an external LLM
    and never fabricates engineering answers outside grounded database facts.
    """
    refusal = evaluate_guardrails(question)
    if refusal is not None:
        return _refused_response(refusal)

    revision = db.get(ProjectRevision, revision_id)
    if revision is None or revision.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found for this project.",
        )

    normalized = " ".join(question.strip().split())

    if _STALE_INTENT.search(normalized):
        return _answer_stale_runs(db, project_id, revision_id)

    if _REVIEW_INTENT.search(normalized):
        return _answer_unapproved_runs(db, project_id, revision_id)

    if _ELEMENT_SUMMARY_INTENT.search(normalized):
        return _answer_elements_summary(db, project_id, revision)

    if _REVISION_INTENT.search(normalized):
        return _answer_revisions(db, project_id)

    if _IS_STANDARD_INTENT.search(normalized):
        from app.modules.standards.registry import search_standards

        hits = search_standards(query=normalized)
        if not hits:
            for tok in re.findall(
                r"\b(?:is|sp)[\s:-]*\d+\b|nbcs|nbc|seismic|shear|flexure|column|wind|dead|live|concrete|steel|soil|pile|footing|setback",
                normalized,
                re.IGNORECASE,
            ):
                for entry in search_standards(query=tok):
                    if entry not in hits:
                        hits.append(entry)
        if hits:
            lines = [f"Grounded BIS/IS Registry results ({len(hits)} match(es)):"]
            for e in hits[:4]:
                lines.append(
                    f"- **{e.code_number}** ({e.revision_label}) — Status: `{e.status.value}`, "
                    f"Verification: `{e.verification_status.value}`, Engine: `{e.engine_implementation_status}`"
                )
                if e.superseded_or_transition_note:
                    lines.append(f"  Notice: {e.superseded_or_transition_note}")
                for cl in e.clauses[:3]:
                    lines.append(f"  - {cl.clause_ref}: {cl.formula_summary or cl.title}")
            lines.append(
                "Note: Preliminary registry lookup only — verify against official BIS documents "
                "and consult a licensed civil/structural engineer before design decisions."
            )
            return AssistantQueryResponse(
                mode="DETERMINISTIC_READ_ONLY",
                answered=True,
                refused=False,
                refusal_reason=None,
                answer="\n".join(lines),
                citations=[],
                external_llm_configured=False,
            )

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=False,
        refused=False,
        refusal_reason=None,
        answer=(
            "This question falls outside the grounded database lookups supported in "
            "DETERMINISTIC_READ_ONLY mode (external_llm_configured=false). "
            "Supported queries include: unapproved/review calculation runs, stale calculation "
            "runs, revision element summaries, project revision history, and Indian Standards "
            "(IS/BIS) registry lookups."
        ),
        citations=[],
        external_llm_configured=False,
    )


# ---------------------------------------------------------------------------
# Structured requirement interpretation & full conversational tool-calling
# ---------------------------------------------------------------------------

_BIM_GENERATE_INTENT = re.compile(
    r"\b(generate|create|build|make)\b.{0,35}\b(bim|ifc|ifc4|concept\s+model|building\s+model|rc\s+frame|commercial\s+building)\b",
    re.IGNORECASE,
)
_QTO_EXTRACT_INTENT = re.compile(
    r"\b(extract|run|compute|take[\s-]?off|takeoff|calculate)\b.{0,30}\b(qto|quantit(?:y|ies)|concrete\s+volume|boq\s+quantit(?:y|ies))\b",
    re.IGNORECASE,
)
_QTO_SUMMARY_INTENT = re.compile(
    r"\b(qto|quantit(?:y|ies)|take[\s-]?off|takeoff|material\s+volume|concrete\s+volume)\b",
    re.IGNORECASE,
)
_BEAM_INTENT = re.compile(
    r"\b(beam|simply\s+supported|cantilever|bending\s+moment|max\s+moment|shear|deflection)\b",
    re.IGNORECASE,
)
_TRIBUTARY_INTENT = re.compile(
    r"\b(tributary|gravity\s+load|dead\s+load.*live\s+load|area\s+load.*line\s+load)\b",
    re.IGNORECASE,
)
_CALC_STATUS_INTENT = re.compile(
    r"\b(status|approved|unapproved|pending|review|stale|superseded|calc\s+run|calculation\s+run|calculations|runs|rejected|failed)\b",
    re.IGNORECASE,
)
_PROJECT_INFO_INTENT = re.compile(
    r"\b(project|info|information|details|context|overview|summary|buildings?|elements?|revisions?|how\s+many|status\s+of\s+this\s+project)\b",
    re.IGNORECASE,
)
_UUID_PATTERN = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b",
    re.IGNORECASE,
)

_UNAVAILABLE_INTENT_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(opensees|3d\s+fea|nonlinear\s+analysis|modal\s+analysis|seismic\s+time[\s-]?history)\b", re.IGNORECASE), "opensees_fea"),
    (re.compile(r"\b(code[\s-]?design|rebar\s+design|rc\s+design|steel\s+design|member\s+capacity|stirrup\s+design|is\s*456\s+design|aci\s*318\s+design)\b", re.IGNORECASE), "code_design"),
    (re.compile(r"\b(photogrammetry|colmap|opendronemap|odm|drone\s+mesh|sfm\s+reconstruct)\b", re.IGNORECASE), "photogrammetry_reconstruction"),
    (re.compile(r"\b(external\s+hazard|live\s+seismic\s+api|flood\s+api|cadastral\s+api|soil\s+api)\b", re.IGNORECASE), "external_hazards"),
)


def _extract_beam_params_from_text(message: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    low = message.lower()
    if "cantilever" in low:
        params["support_type"] = "CANTILEVER"
    elif "simply supported" in low or "simply-supported" in low or "pinned" in low:
        params["support_type"] = "SIMPLY_SUPPORTED"

    span_match = re.search(
        r"\bspan\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|ft|in)\b",
        message,
        re.IGNORECASE,
    )
    if not span_match:
        span_match = re.search(r"\b(\d+(?:\.\d+)?)\s*(mm|m|ft)\s+(?:span|long|beam)\b", message, re.IGNORECASE)
    if span_match:
        params["span_value"] = float(span_match.group(1))
        params["span_unit"] = span_match.group(2)

    load_match = re.search(
        r"\b(?:uniform\s+load|udl|line\s+load|load)\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(kN/m|N/m|kn/m|lbf/ft|kip/ft)\b",
        message,
        re.IGNORECASE,
    )
    if not load_match:
        load_match = re.search(
            r"\b(\d+(?:\.\d+)?)\s*(kN/m|N/m|lbf/ft|kip/ft)\b",
            message,
            re.IGNORECASE,
        )
    if load_match:
        params["uniform_load_value"] = float(load_match.group(1))
        params["uniform_load_unit"] = load_match.group(2).replace("kn/m", "kN/m")

    e_match = re.search(r"\bE\s*(?:=|:|of)?\s*(\d+(?:\.\d+)?)\s*(GPa|MPa|kPa|Pa)\b", message, re.IGNORECASE)
    if e_match:
        params["elastic_modulus_value"] = float(e_match.group(1))
        params["elastic_modulus_unit"] = e_match.group(2)

    i_match = re.search(
        r"\bI\s*(?:=|:|of)?\s*(\d+(?:\.\d+)?(?:e[+-]?\d+)?)\s*(m\*\*4|m\^4|m4|mm\*\*4|mm\^4|mm4|cm\*\*4|cm\^4)\b",
        message,
        re.IGNORECASE,
    )
    if i_match:
        unit_norm = i_match.group(2).replace("^", "**")
        if unit_norm in {"m4", "mm4", "cm4"}:
            unit_norm = unit_norm[:-1] + "**4"
        params["inertia_value"] = float(i_match.group(1))
        params["inertia_unit"] = unit_norm

    return params


def _extract_tributary_params_from_text(message: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    tw_match = re.search(
        r"\b(?:tributary\s+width|width)\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(mm|m|ft)\b",
        message,
        re.IGNORECASE,
    )
    if tw_match:
        params["tributary_width_value"] = float(tw_match.group(1))
        params["tributary_width_unit"] = tw_match.group(2)

    dl_match = re.search(
        r"\b(?:dead\s+load|dl)\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(kN/m\*\*2|kN/m\^2|kN/m2|kPa|psf)\b",
        message,
        re.IGNORECASE,
    )
    if dl_match:
        params["dead_load_value"] = float(dl_match.group(1))
        params["dead_load_unit"] = dl_match.group(2).replace("^", "**").replace("m2", "m**2")

    ll_match = re.search(
        r"\b(?:live\s+load|ll)\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(kN/m\*\*2|kN/m\^2|kN/m2|kPa|psf)\b",
        message,
        re.IGNORECASE,
    )
    if ll_match:
        params["live_load_value"] = float(ll_match.group(1))
        params["live_load_unit"] = ll_match.group(2).replace("^", "**").replace("m2", "m**2")

    sdl_match = re.search(
        r"\b(?:sdl|superimposed\s+dead\s+load)\s*(?:of|=|:|is)?\s*(\d+(?:\.\d+)?)\s*(kN/m\*\*2|kN/m\^2|kN/m2|kPa|psf)\b",
        message,
        re.IGNORECASE,
    )
    if sdl_match:
        params["superimposed_dead_load_value"] = float(sdl_match.group(1))
        params["superimposed_dead_load_unit"] = sdl_match.group(2).replace("^", "**").replace("m2", "m**2")

    return params


def _extract_bim_params_from_text(message: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    name_match = re.search(r'(?:named|called|name\s*[:=])\s*["\']?([^"\',;\n]{2,60})["\']?', message, re.IGNORECASE)
    if name_match:
        params["name"] = name_match.group(1).strip()

    width_match = re.search(r"\b(?:footprint\s+width|width)\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)\s*m\b", message, re.IGNORECASE)
    length_match = re.search(r"\b(?:footprint\s+length|length)\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)\s*m\b", message, re.IGNORECASE)
    if width_match:
        params["footprint_width_m"] = float(width_match.group(1))
    if length_match:
        params["footprint_length_m"] = float(length_match.group(1))

    storey_match = re.search(r"\b(\d+)\s*(?:storey|story|storeys|stories|floor|floors)\b", message, re.IGNORECASE)
    if storey_match:
        params["storey_count"] = int(storey_match.group(1))

    sh_match = re.search(r"\b(?:storey|story|floor)\s+height\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)\s*m\b", message, re.IGNORECASE)
    if sh_match:
        params["storey_height_m"] = float(sh_match.group(1))

    bx_match = re.search(r"\bbays[_\s]?x\s*(?:=|:)?\s*(\d+)\b", message, re.IGNORECASE)
    by_match = re.search(r"\bbays[_\s]?y\s*(?:=|:)?\s*(\d+)\b", message, re.IGNORECASE)
    if bx_match:
        params["bays_x"] = int(bx_match.group(1))
    if by_match:
        params["bays_y"] = int(by_match.group(1))

    return params


def _to_extracted_map(
    parsed_from_msg: dict[str, Any],
    structured_inputs: dict[str, Any],
) -> dict[str, ExtractedParameter]:
    extracted: dict[str, ExtractedParameter] = {}
    for k, v in parsed_from_msg.items():
        if v is not None:
            extracted[k] = ExtractedParameter(value=v, source="USER_MESSAGE")
    for k, v in structured_inputs.items():
        if v is not None and v != "":
            extracted[k] = ExtractedParameter(value=v, source="STRUCTURED_INPUT")
    return extracted


def _merge_tool_args(
    parsed_from_msg: dict[str, Any],
    structured_inputs: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(parsed_from_msg)
    for k, v in structured_inputs.items():
        if v is not None and v != "":
            merged[k] = v
    return merged


def interpret_requirement_local(
    message: str,
    structured_inputs: dict[str, Any] | None = None,
    requested_tool: str | None = None,
) -> tuple[InterpretedRequirement, dict[str, Any]]:
    """Deterministically interpret a user prompt into a structured requirement + tool args."""
    s_inputs = dict(structured_inputs or {})
    normalized = " ".join(message.strip().split())

    # Honour explicit UI tool continuation (e.g. submitting missing required inputs form)
    if requested_tool and requested_tool in TOOL_DEFINITIONS_BY_NAME:
        tool_def = TOOL_DEFINITIONS_BY_NAME[requested_tool]
        return (
            InterpretedRequirement(
                intent=requested_tool.upper(),
                domain=(
                    "bim"
                    if tool_def.category == "bim"
                    else "qto_cost"
                    if tool_def.category == "qto"
                    else "structural"
                    if tool_def.category == "structural"
                    else "validation"
                    if tool_def.category == "status"
                    else "project"
                ),
                requested_action=f"Execute `{requested_tool}` with user-supplied structured inputs.",
                extracted_params=_to_extracted_map({}, s_inputs),
                target_tool=requested_tool,
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            s_inputs,
        )

    for pattern, service_key in _UNAVAILABLE_INTENT_MAP:
        if pattern.search(normalized):
            return (
                InterpretedRequirement(
                    intent="UNAVAILABLE_SERVICE",
                    domain="unavailable_service",
                    requested_action=f"Check availability of unconfigured service '{service_key}'.",
                    extracted_params={"service_key": ExtractedParameter(value=service_key, source="USER_MESSAGE")},
                    target_tool="check_unavailable_service",
                    interpreter_source="LOCAL_DEMO_RULE_PARSER",
                ),
                {"service_key": service_key},
            )

    if _BIM_GENERATE_INTENT.search(normalized):
        parsed = _extract_bim_params_from_text(normalized)
        merged = _merge_tool_args(parsed, s_inputs)
        return (
            InterpretedRequirement(
                intent="BIM_GENERATE",
                domain="bim",
                requested_action="Generate a conceptual commercial RC frame IFC4 model from explicit dimensions.",
                extracted_params=_to_extracted_map(parsed, s_inputs),
                assumptions_identified=[
                    "Generated IFC4 geometry is conceptual and tagged PARAMETRIC_GENERATOR_UNVERIFIED.",
                    "Missing dimensions, bay counts, storey heights, or member sizes will NOT be defaulted.",
                ],
                target_tool="generate_concept_bim",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            merged,
        )

    if _QTO_EXTRACT_INTENT.search(normalized):
        return (
            InterpretedRequirement(
                intent="QTO_EXTRACT",
                domain="qto_cost",
                requested_action="Run deterministic IfcOpenShell/Pint Quantity Take-Off extraction on the active revision.",
                assumptions_identified=[
                    "IFC_QTO_PSET base quantities take precedence over GEOMETRY_DERIVED fallbacks.",
                    "Discrete elements are deduplicated by IFC GlobalId / element_id.",
                ],
                target_tool="extract_quantities",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            {},
        )

    if _QTO_SUMMARY_INTENT.search(normalized):
        return (
            InterpretedRequirement(
                intent="QTO_SUMMARY",
                domain="qto_cost",
                requested_action="Retrieve the latest persisted Quantity Take-Off summary.",
                target_tool="get_qto_summary",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            {},
        )

    if _IS_STANDARD_INTENT.search(normalized) and not re.search(
        r"\b(calculate|compute|check\s+beam|run\s+beam)\b", normalized, re.IGNORECASE
    ):
        return (
            InterpretedRequirement(
                intent="IS_STANDARD_LOOKUP",
                domain="standards",
                requested_action="Look up verified Indian Standard (IS/BIS) metadata, status, and clause references in CivilAI's registry.",
                extracted_params=_to_extracted_map({"query": normalized}, {}),
                target_tool="lookup_is_standard",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            {"query": normalized},
        )

    if _TRIBUTARY_INTENT.search(normalized):
        parsed = _extract_tributary_params_from_text(normalized)
        merged = _merge_tool_args(parsed, s_inputs)
        return (
            InterpretedRequirement(
                intent="CALC_TRIBUTARY_LOADS",
                domain="structural",
                requested_action="Compile unfactored gravity line loads from explicit area loads and tributary width.",
                extracted_params=_to_extracted_map(parsed, s_inputs),
                assumptions_identified=[
                    "No load combination factors (e.g., 1.2D+1.6L or 1.5(D+L)) are auto-applied.",
                    "Safety-critical output requires licensed engineer review.",
                ],
                target_tool="run_tributary_load_check",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            merged,
        )

    if _BEAM_INTENT.search(normalized):
        parsed = _extract_beam_params_from_text(normalized)
        merged = _merge_tool_args(parsed, s_inputs)
        return (
            InterpretedRequirement(
                intent="CALC_BEAM_2D",
                domain="structural",
                requested_action="Execute deterministic 2D Euler-Bernoulli beam equilibrium & optional deflection check.",
                extracted_params=_to_extracted_map(parsed, s_inputs),
                assumptions_identified=[
                    "Linear-elastic, homogeneous, prismatic 1D Euler-Bernoulli beam under uniform static load.",
                    "Self-weight excluded unless explicitly added to uniform_load.",
                    "Safety-critical output requires licensed engineer review.",
                ],
                target_tool="run_beam_2d_check",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            merged,
        )

    uuid_match = _UUID_PATTERN.search(normalized)
    if uuid_match and _CALC_STATUS_INTENT.search(normalized):
        cid = uuid_match.group(1)
        return (
            InterpretedRequirement(
                intent="CALC_RUN_DETAIL",
                domain="validation",
                requested_action=f"Retrieve full transparency envelope for calculation run {cid}.",
                extracted_params={"calc_run_id": ExtractedParameter(value=cid, source="USER_MESSAGE")},
                target_tool="get_calc_run_detail",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            {"calc_run_id": cid},
        )

    if _CALC_STATUS_INTENT.search(normalized):
        low = normalized.lower()
        status_filter = "all"
        if "stale" in low or "superseded" in low:
            status_filter = "stale"
        elif "unapproved" in low or "not approved" in low or "pending" in low or "review" in low:
            status_filter = "unapproved"
        elif "approved" in low:
            status_filter = "approved"
        elif "failed" in low:
            status_filter = "failed"
        elif "rejected" in low:
            status_filter = "rejected"

        args: dict[str, Any] = {"status_filter": status_filter}
        for mod in ("structural", "qto_cost", "gis", "schedule_4d", "bim"):
            if mod in low:
                args["module"] = mod
                break
        return (
            InterpretedRequirement(
                intent="CALC_STATUS",
                domain="validation",
                requested_action=f"Retrieve persisted calculation run statuses (filter={status_filter}).",
                extracted_params=_to_extracted_map(args, {}),
                target_tool="get_calculation_status",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            args,
        )

    if _PROJECT_INFO_INTENT.search(normalized):
        return (
            InterpretedRequirement(
                intent="PROJECT_INFO",
                domain="project",
                requested_action="Retrieve live PostgreSQL project, revision, BIM, QTO, and calculation context.",
                extracted_params={},
                target_tool="get_project_info",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            {"include_elements_sample": "element" in normalized.lower()},
        )

    return (
        InterpretedRequirement(
            intent="OUT_OF_SCOPE",
            domain="general",
            requested_action="No deterministic CivilAI tool matched this request.",
            ambiguities=[
                "Try asking for project info, BIM generation, quantity extraction, QTO summary, "
                "a 2D beam check (with explicit span, unit, load, unit, and support type), "
                "tributary gravity loads, or calculation review status."
            ],
            target_tool=None,
            interpreter_source="LOCAL_DEMO_RULE_PARSER",
        ),
        {},
    )


def handle_assistant_chat(
    *,
    db: Session,
    request: Request | None,
    actor: User,
    actor_role: UserRole,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: AssistantChatRequest,
    settings: Settings | None = None,
    gemini_provider: GeminiProvider | None = None,
) -> AssistantChatResponse:
    """Process one controlled, project-aware AI Engineering Assistant chat turn.

    Guarantees:
    1. Safety refusal guardrails ALWAYS execute before any AI provider or tool call.
    2. Project/revision context is grounded strictly in real PostgreSQL rows.
    3. Gemini API is used ONLY when explicitly enabled and credentials are configured;
       otherwise runs in clearly labelled ``LOCAL_DEMONSTRATION_MODE``.
    4. Every calculation or platform action calls the real deterministic backend service.
    5. Never claims engineering approval without a persisted ``ApprovalRecord``.
    """
    cfg = settings or get_settings()
    p_status = resolve_provider_status(cfg)

    revision = db.get(ProjectRevision, revision_id)
    if revision is None or revision.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found for this project.",
        )

    context_snap = build_project_context(db, project_id, revision_id)
    now = datetime.now(UTC)

    # Step 1: Safety guardrails ALWAYS fire first
    refusal = evaluate_guardrails(payload.message)
    if refusal is not None:
        return AssistantChatResponse(
            mode=p_status.mode,
            provider=p_status.provider,
            model=p_status.model,
            live_ai_connected=p_status.live_ai_connected,
            external_llm_configured=p_status.external_llm_configured,
            demonstration_mode=p_status.demonstration_mode,
            answered=False,
            refused=True,
            refusal_reason=refusal,
            reply=refusal,
            interpretation=InterpretedRequirement(
                intent="SAFETY_REFUSAL",
                domain="safety_refusal",
                requested_action="Blocked by CivilAI engineering safety & honesty policy.",
                interpreter_source="SAFETY_GUARDRAIL",
            ),
            context_summary=context_snap,
            timestamp=now,
        )

    # Step 2: Check unsupported provider configuration honestly
    if p_status.mode == "UNAVAILABLE_PROVIDER":
        return AssistantChatResponse(
            mode="UNAVAILABLE_PROVIDER",
            provider=p_status.provider,
            model=p_status.model,
            live_ai_connected=False,
            external_llm_configured=False,
            demonstration_mode=False,
            answered=False,
            refused=False,
            error_code="UNSUPPORTED_AI_PROVIDER",
            error_message=p_status.provider_note,
            reply=p_status.provider_note,
            interpretation=InterpretedRequirement(
                intent="PROVIDER_UNAVAILABLE",
                domain="unavailable_service",
                requested_action="Report unsupported AI provider configuration.",
                interpreter_source="LOCAL_DEMO_RULE_PARSER",
            ),
            context_summary=context_snap,
            timestamp=now,
        )

    tool_ctx = ToolExecutionContext(
        db=db,
        request=request,
        actor=actor,
        actor_role=actor_role,
        project_id=project_id,
        revision=revision,
    )

    # Step 3: Live Gemini API with native function calling (when configured)
    if p_status.mode == "LIVE_GEMINI":
        provider = gemini_provider or GeminiProvider(
            api_key=cfg.civilai_llm_api_key,
            model=p_status.model or "gemini-2.0-flash",
        )
        try:
            g_result = provider.run_with_tools(
                message=payload.message,
                history=payload.history,
                context=context_snap,
                tool_ctx=tool_ctx,
            )
        except ProviderCallError as exc:
            return AssistantChatResponse(
                mode="LIVE_GEMINI",
                provider=p_status.provider,
                model=p_status.model,
                live_ai_connected=False,
                external_llm_configured=True,
                demonstration_mode=False,
                answered=False,
                refused=False,
                error_code=exc.error_code,
                error_message=str(exc),
                reply=(
                    f"External Gemini provider error ({exc.error_code}): {exc}. "
                    "No calculation or engineering answer was fabricated."
                ),
                interpretation=InterpretedRequirement(
                    intent="PROVIDER_ERROR",
                    domain="unavailable_service",
                    requested_action="Attempt Gemini API call with CivilAI tool definitions.",
                    interpreter_source="GEMINI_API",
                ),
                context_summary=context_snap,
                timestamp=now,
            )

        traces: list[ToolCallTrace] = [o.trace for o in g_result.outcomes]
        cards: list[CalculationResultCard] = [c for o in g_result.outcomes for c in o.calculation_cards]
        citations: list[CitationItem] = [c for o in g_result.outcomes for c in o.citations]
        assumptions: list[str] = list(dict.fromkeys(a for o in g_result.outcomes for a in o.assumptions))
        missing: list[MissingInputItem] = [m for o in g_result.outcomes for m in o.missing_inputs]
        first_tool = traces[0].tool_name if traces else None
        first_err = next((t for t in traces if t.error_code), None)

        return AssistantChatResponse(
            mode="LIVE_GEMINI",
            provider=p_status.provider,
            model=p_status.model,
            live_ai_connected=True,
            external_llm_configured=True,
            demonstration_mode=False,
            answered=True,
            refused=False,
            error_code=first_err.error_code if first_err else None,
            error_message=first_err.error_message if first_err else None,
            reply=g_result.reply_text,
            interpretation=InterpretedRequirement(
                intent=(first_tool or "GEMINI_DIALOGUE").upper(),
                domain="general",
                requested_action=(
                    f"Gemini selected tool(s): {', '.join(t.tool_name for t in traces)}."
                    if traces
                    else "Gemini responded using grounded project context."
                ),
                missing_required_inputs=missing,
                assumptions_identified=assumptions,
                target_tool=first_tool,
                interpreter_source="GEMINI_API",
            ),
            tool_calls=traces,
            calculation_results=cards,
            missing_required_inputs=missing,
            assumptions=assumptions,
            citations=citations,
            context_summary=build_project_context(db, project_id, revision_id),
            timestamp=now,
        )

    # Step 4: Clearly labelled LOCAL_DEMONSTRATION_MODE (no live AI model connected)
    interp, tool_args = interpret_requirement_local(
        payload.message,
        structured_inputs=payload.structured_inputs,
        requested_tool=payload.requested_tool,
    )

    if interp.target_tool is None:
        return AssistantChatResponse(
            mode="LOCAL_DEMONSTRATION_MODE",
            provider=p_status.provider,
            model=p_status.model,
            live_ai_connected=False,
            external_llm_configured=False,
            demonstration_mode=True,
            answered=False,
            refused=False,
            reply=(
                "[LOCAL DEMONSTRATION MODE — no live AI model connected]\n"
                "I could not map that request to a deterministic CivilAI backend tool. "
                "You can ask me to:\n"
                "- Retrieve project info / revision context\n"
                "- Check calculation statuses or stale/unapproved runs\n"
                "- Generate a conceptual IFC4 BIM model (with explicit dimensions)\n"
                "- Extract quantities (QTO) or inspect the latest QTO summary\n"
                "- Run a 2D beam equilibrium check or tributary gravity load check (with explicit units)\n"
                "- Check availability of unconfigured services (OpenSeesPy, code design, photogrammetry)"
            ),
            interpretation=interp,
            context_summary=context_snap,
            timestamp=now,
        )

    outcome = execute_tool(interp.target_tool, tool_args, tool_ctx)
    if outcome.missing_inputs:
        interp.missing_required_inputs = outcome.missing_inputs
    if outcome.assumptions:
        interp.assumptions_identified = list(
            dict.fromkeys(interp.assumptions_identified + outcome.assumptions)
        )

    updated_context = (
        build_project_context(db, project_id, revision_id)
        if outcome.trace.status == "SUCCEEDED"
        and TOOL_DEFINITIONS_BY_NAME.get(interp.target_tool)
        and TOOL_DEFINITIONS_BY_NAME[interp.target_tool].mutates_state
        else context_snap
    )

    has_error = outcome.trace.status in {"VALIDATION_ERROR", "UNAVAILABLE", "FORBIDDEN", "ERROR"}
    return AssistantChatResponse(
        mode="LOCAL_DEMONSTRATION_MODE",
        provider=p_status.provider,
        model=p_status.model,
        live_ai_connected=False,
        external_llm_configured=False,
        demonstration_mode=True,
        answered=outcome.trace.status == "SUCCEEDED" or bool(outcome.missing_inputs),
        refused=outcome.trace.status == "FORBIDDEN",
        refusal_reason=outcome.trace.error_message if outcome.trace.status == "FORBIDDEN" else None,
        error_code=outcome.trace.error_code if has_error else None,
        error_message=outcome.trace.error_message if has_error else None,
        reply=f"[LOCAL DEMONSTRATION MODE — no live AI model connected]\n{outcome.summary_text}",
        interpretation=interp,
        tool_calls=[outcome.trace],
        calculation_results=outcome.calculation_cards,
        missing_required_inputs=outcome.missing_inputs,
        assumptions=list(dict.fromkeys(interp.assumptions_identified + outcome.assumptions)),
        citations=outcome.citations,
        context_summary=updated_context,
        timestamp=now,
    )
