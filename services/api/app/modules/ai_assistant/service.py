"""Deterministic read-only grounded query service with strict safety guardrails.

NO external LLM calls are performed and NO engineering inputs or results are invented.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.modules.ai_assistant.schemas import AssistantQueryResponse, CitationItem
from app.modules.projects.models import Element, ElementVersion, ProjectRevision
from app.modules.validation.models import CalcRun
from app.shared.enums import ValidationStatus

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

    return AssistantQueryResponse(
        mode="DETERMINISTIC_READ_ONLY",
        answered=False,
        refused=False,
        refusal_reason=None,
        answer=(
            "This question falls outside the grounded database lookups supported in "
            "DETERMINISTIC_READ_ONLY mode (external_llm_configured=false). "
            "Supported queries include: unapproved/review calculation runs, stale calculation "
            "runs, revision element summaries, and project revision history."
        ),
        citations=[],
        external_llm_configured=False,
    )
