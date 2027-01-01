"""Typed deterministic tool registry wired directly to real CivilAI backend services.

Every calculation or engineering operation executes the underlying deterministic
CivilAI Python service (IfcOpenShell, Pint, NumPy/SciPy, PostgreSQL). The AI layer
never fabricates calculation numbers, never invents missing inputs, and never claims
engineering approval without a persisted ``ApprovalRecord``.
"""

from __future__ import annotations

import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import ifcopenshell
import pint
from fastapi import Request
from pydantic import ValidationError
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.deps import record_audit_event
from app.core.ids import new_uuid7
from app.modules.ai_assistant.schemas import (
    CalculationResultCard,
    CitationItem,
    MissingInputItem,
    ProjectContextBimSummary,
    ProjectContextCalcRunItem,
    ProjectContextQtoSummary,
    ProjectContextSnapshot,
    ResultProvenanceLabel,
    ToolCallTrace,
    ToolDefinitionResponse,
    ValueWithUnit,
)
from app.modules.bim.models import BimModel
from app.modules.bim.schemas import ConceptBuildingRequest
from app.modules.bim.service import generate_concept_commercial_ifc4, parse_and_persist_ifc
from app.modules.coordination.models import Issue
from app.modules.projects.models import (
    Artifact,
    Building,
    Element,
    ElementExternalRef,
    ElementVersion,
    Project,
    ProjectRevision,
    User,
)
from app.modules.qto_cost.models import QtoLine, QtoSnapshot
from app.modules.qto_cost.service import (
    METHOD_VERSION as QTO_METHOD_VERSION,
)
from app.modules.qto_cost.service import (
    build_organized_qto_summary,
    extract_quantities_from_ifc_bytes,
    extract_quantities_with_report,
)
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    TributaryLoadRequest,
)
from app.modules.structural.service import (
    EquilibriumCheckError,
    check_determinate_beam_2d,
    classify_result_label,
    compile_tributary_gravity_loads,
)
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.modules.validation.service import build_calc_run_response
from app.shared.enums import DataOrigin, ModuleName, QtoSource, UserRole, ValidationStatus
from app.shared.envelope import CalculationEnvelope, InputValue, compute_inputs_hash
from app.shared.storage import read_artifact_bytes
from app.shared.units import UnitValidationError

_SAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_ALL_ROLES = [r.value for r in UserRole]
_BIM_ROLES = {UserRole.OWNER, UserRole.COORDINATOR, UserRole.ENGINEER}
_QTO_ROLES = {UserRole.ESTIMATOR, UserRole.COORDINATOR, UserRole.OWNER, UserRole.ENGINEER}
_BEAM_ROLES = {UserRole.ENGINEER, UserRole.COORDINATOR, UserRole.OWNER}
_TRIB_ROLES = {UserRole.ENGINEER, UserRole.COORDINATOR}


# ---------------------------------------------------------------------------
# Tool metadata & Gemini functionDeclarations
# ---------------------------------------------------------------------------


TOOL_DEFINITIONS: tuple[ToolDefinitionResponse, ...] = (
    ToolDefinitionResponse(
        name="get_project_info",
        description=(
            "Retrieve grounded PostgreSQL metadata for the active project and revision: "
            "project code, revisions, buildings, active BIM model, element counts by category "
            "and storey, latest QTO summary, calculation run counts, and open issues."
        ),
        category="read",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=[],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "include_elements_sample": {
                    "type": "BOOLEAN",
                    "description": "Include up to 15 element citations in the response.",
                }
            },
        },
    ),
    ToolDefinitionResponse(
        name="get_calculation_status",
        description=(
            "Retrieve persisted calculation runs and their actual review/approval status "
            "(including whether an ENGINEER-role ApprovalRecord exists). Filters optionally by "
            "status_filter (all, unapproved, approved, stale, failed, rejected) or module."
        ),
        category="status",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=[],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "status_filter": {
                    "type": "STRING",
                    "enum": ["all", "unapproved", "approved", "stale", "failed", "rejected"],
                    "description": "Filter runs by validation status bucket.",
                },
                "module": {
                    "type": "STRING",
                    "enum": ["structural", "qto_cost", "gis", "schedule_4d", "bim"],
                    "description": "Optional module name filter.",
                },
                "limit": {
                    "type": "INTEGER",
                    "description": "Maximum number of runs to return (1-50).",
                },
            },
        },
    ),
    ToolDefinitionResponse(
        name="get_calc_run_detail",
        description=(
            "Retrieve the complete transparency envelope for a single persisted calculation run "
            "(inputs with units, outputs with units, engine, assumptions, limitations, warnings, "
            "and recorded ApprovalRecord history)."
        ),
        category="status",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=["calc_run_id"],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "calc_run_id": {
                    "type": "STRING",
                    "description": "Exact UUID of the calculation run to inspect.",
                }
            },
            "required": ["calc_run_id"],
        },
    ),
    ToolDefinitionResponse(
        name="get_qto_summary",
        description=(
            "Read the latest persisted Quantity Take-Off (QTO) snapshot summary for the active "
            "project revision, distinguishing IFC_QTO_PSET from GEOMETRY_DERIVED quantities."
        ),
        category="qto",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=[],
        parameters_schema={"type": "OBJECT", "properties": {}},
    ),
    ToolDefinitionResponse(
        name="extract_quantities",
        description=(
            "Execute deterministic IfcOpenShell/Pint Quantity Take-Off (QTO) extraction on the "
            "active revision's BIM model, persist a QtoSnapshot and CalcRun (DRAFT_COMPUTED), "
            "and return real extracted quantities with units and provenance tags."
        ),
        category="qto",
        mutates_state=True,
        safety_critical=False,
        allowed_roles=sorted(r.value for r in _QTO_ROLES),
        required_inputs=[],
        parameters_schema={"type": "OBJECT", "properties": {}},
    ),
    ToolDefinitionResponse(
        name="generate_concept_bim",
        description=(
            "Generate and persist a conceptual commercial RC frame IFC4 model via IfcOpenShell "
            "strictly from explicit user-supplied geometry dimensions (never defaulted). "
            "Output is tagged PARAMETRIC_GENERATOR_UNVERIFIED."
        ),
        category="bim",
        mutates_state=True,
        safety_critical=False,
        allowed_roles=sorted(r.value for r in _BIM_ROLES),
        required_inputs=[
            "name",
            "footprint_width_m",
            "footprint_length_m",
            "bays_x_or_grid_spacing_x_m",
            "bays_y_or_grid_spacing_y_m",
            "storey_count",
            "storey_height_m",
            "column_width_m",
            "column_depth_m",
            "beam_width_m",
            "beam_depth_m",
            "slab_thickness_m",
        ],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "name": {"type": "STRING", "description": "Building model name."},
                "footprint_width_m": {"type": "NUMBER", "description": "Total X width in metres (m)."},
                "footprint_length_m": {"type": "NUMBER", "description": "Total Y length in metres (m)."},
                "bays_x": {"type": "INTEGER", "description": "Number of bays along X."},
                "bays_y": {"type": "INTEGER", "description": "Number of bays along Y."},
                "grid_spacing_x_m": {"type": "NUMBER", "description": "Grid spacing along X (m)."},
                "grid_spacing_y_m": {"type": "NUMBER", "description": "Grid spacing along Y (m)."},
                "storey_count": {"type": "INTEGER", "description": "Number of storeys above base."},
                "storey_height_m": {"type": "NUMBER", "description": "Floor-to-floor height (m)."},
                "column_width_m": {"type": "NUMBER", "description": "Column X width (m)."},
                "column_depth_m": {"type": "NUMBER", "description": "Column Y depth (m)."},
                "beam_width_m": {"type": "NUMBER", "description": "Beam width (m)."},
                "beam_depth_m": {"type": "NUMBER", "description": "Beam overall depth (m)."},
                "slab_thickness_m": {"type": "NUMBER", "description": "Slab thickness (m)."},
                "concrete_grade_label": {
                    "type": "STRING",
                    "description": "Optional user-supplied concrete grade label (never defaulted).",
                },
            },
            "required": [
                "name",
                "footprint_width_m",
                "footprint_length_m",
                "storey_count",
                "storey_height_m",
                "column_width_m",
                "column_depth_m",
                "beam_width_m",
                "beam_depth_m",
                "slab_thickness_m",
            ],
        },
    ),
    ToolDefinitionResponse(
        name="run_beam_2d_check",
        description=(
            "Execute the real unit-checked (Pint) determinate 2D Euler-Bernoulli beam equilibrium "
            "& optional deflection check and persist a safety-critical CalcRun "
            "(ENGINEER_REVIEW_REQUIRED). Never invents span, load, support type, E, or I."
        ),
        category="structural",
        mutates_state=True,
        safety_critical=True,
        allowed_roles=sorted(r.value for r in _BEAM_ROLES),
        required_inputs=[
            "support_type",
            "span_value",
            "span_unit",
            "uniform_load_value",
            "uniform_load_unit",
        ],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "support_type": {
                    "type": "STRING",
                    "enum": ["SIMPLY_SUPPORTED", "CANTILEVER"],
                    "description": "Idealized 2D determinate support condition.",
                },
                "span_value": {"type": "NUMBER", "description": "Explicit beam span magnitude."},
                "span_unit": {"type": "STRING", "description": "Explicit span unit (e.g., m, mm, ft)."},
                "uniform_load_value": {"type": "NUMBER", "description": "Explicit uniform load magnitude."},
                "uniform_load_unit": {
                    "type": "STRING",
                    "description": "Explicit line-load unit (e.g., kN/m, N/m).",
                },
                "elastic_modulus_value": {"type": "NUMBER", "description": "Optional Elastic modulus E."},
                "elastic_modulus_unit": {"type": "STRING", "description": "Optional E unit (e.g., GPa, MPa)."},
                "inertia_value": {"type": "NUMBER", "description": "Optional Second moment of area I."},
                "inertia_unit": {"type": "STRING", "description": "Optional I unit (e.g., m**4, mm**4)."},
            },
            "required": [
                "support_type",
                "span_value",
                "span_unit",
                "uniform_load_value",
                "uniform_load_unit",
            ],
        },
    ),
    ToolDefinitionResponse(
        name="run_tributary_load_check",
        description=(
            "Execute the real unit-checked (Pint) tributary gravity load compiler from explicit "
            "user-supplied dead, live, and optional SDL area loads over a tributary width. "
            "Persists a safety-critical CalcRun (ENGINEER_REVIEW_REQUIRED)."
        ),
        category="structural",
        mutates_state=True,
        safety_critical=True,
        allowed_roles=sorted(r.value for r in _TRIB_ROLES),
        required_inputs=[
            "tributary_width_value",
            "tributary_width_unit",
            "dead_load_value",
            "dead_load_unit",
            "live_load_value",
            "live_load_unit",
        ],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "tributary_width_value": {"type": "NUMBER", "description": "Tributary width value."},
                "tributary_width_unit": {"type": "STRING", "description": "Unit (e.g., m, ft)."},
                "dead_load_value": {"type": "NUMBER", "description": "Dead load area magnitude."},
                "dead_load_unit": {"type": "STRING", "description": "Area load unit (e.g., kN/m**2, kPa)."},
                "live_load_value": {"type": "NUMBER", "description": "Live load area magnitude."},
                "live_load_unit": {"type": "STRING", "description": "Area load unit (e.g., kN/m**2, kPa)."},
                "superimposed_dead_load_value": {"type": "NUMBER", "description": "Optional SDL magnitude."},
                "superimposed_dead_load_unit": {"type": "STRING", "description": "Optional SDL unit."},
            },
            "required": [
                "tributary_width_value",
                "tributary_width_unit",
                "dead_load_value",
                "dead_load_unit",
                "live_load_value",
                "live_load_unit",
            ],
        },
    ),
    ToolDefinitionResponse(
        name="lookup_is_standard",
        description=(
            "Search CivilAI's central Indian Standards (IS/BIS) registry for verified editions, "
            "amendments, withdrawal/supersession notices (e.g. IS 1893:2025 withdrawn, NBC 2016 "
            "superseded by SP 7:2026 NBCS 2026), clause references, and engine implementation status."
        ),
        category="read",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=["query"],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "IS code number, topic, or clause keyword (e.g. 'IS 456 shear', 'IS 1893', 'NBC 2026').",
                },
                "module": {
                    "type": "STRING",
                    "description": "Optional CivilAI module filter (structural, qto_cost, gis, bim, reporting).",
                },
            },
            "required": ["query"],
        },
    ),
    ToolDefinitionResponse(
        name="check_unavailable_service",
        description=(
            "Report honest availability status (HTTP 501 INTEGRATION_NOT_CONFIGURED) for "
            "unimplemented external engineering workers: opensees_fea, code_design, "
            "photogrammetry_reconstruction, external_hazards."
        ),
        category="guard",
        mutates_state=False,
        safety_critical=False,
        allowed_roles=_ALL_ROLES,
        required_inputs=["service_key"],
        parameters_schema={
            "type": "OBJECT",
            "properties": {
                "service_key": {
                    "type": "STRING",
                    "enum": [
                        "opensees_fea",
                        "code_design",
                        "photogrammetry_reconstruction",
                        "external_hazards",
                    ],
                }
            },
            "required": ["service_key"],
        },
    ),
)

TOOL_DEFINITIONS_BY_NAME: dict[str, ToolDefinitionResponse] = {
    t.name: t for t in TOOL_DEFINITIONS
}


def get_gemini_function_declarations() -> list[dict[str, Any]]:
    """Return Gemini REST API ``functionDeclarations`` derived from TOOL_DEFINITIONS."""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters_schema,
        }
        for tool in TOOL_DEFINITIONS
    ]


# ---------------------------------------------------------------------------
# Tool execution context & outcome envelope
# ---------------------------------------------------------------------------


@dataclass
class ToolExecutionOutcome:
    """Structured result of executing one deterministic backend tool."""

    trace: ToolCallTrace
    model_payload: dict[str, Any]
    summary_text: str
    calculation_cards: list[CalculationResultCard] = field(default_factory=list)
    citations: list[CitationItem] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    missing_inputs: list[MissingInputItem] = field(default_factory=list)


@dataclass
class ToolExecutionContext:
    db: Session
    request: Request | None
    actor: User
    actor_role: UserRole
    project_id: uuid.UUID
    revision: ProjectRevision


# ---------------------------------------------------------------------------
# Shared helper: project-aware context snapshot
# ---------------------------------------------------------------------------


def build_project_context(
    db: Session,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> ProjectContextSnapshot:
    """Assemble a real PostgreSQL context snapshot for (project_id, revision_id)."""
    project = db.get(Project, project_id)
    revision = db.get(ProjectRevision, revision_id)
    if project is None or revision is None or revision.project_id != project_id:
        raise ValueError("Project or revision not found.")

    total_revisions = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectRevision)
            .where(ProjectRevision.project_id == project_id)
        )
        or 0
    )
    buildings_count = int(
        db.scalar(
            select(func.count()).select_from(Building).where(Building.project_id == project_id)
        )
        or 0
    )
    open_issues_count = int(
        db.scalar(
            select(func.count())
            .select_from(Issue)
            .where(Issue.project_id == project_id, Issue.revision_id == revision_id)
        )
        or 0
    )

    element_rows = list(
        db.execute(
            select(Element.category, ElementVersion.storey_name)
            .join(Element, Element.id == ElementVersion.element_id)
            .where(
                Element.project_id == project_id,
                ElementVersion.revision_id == revision_id,
            )
        ).all()
    )
    cat_counter: Counter[str] = Counter()
    storey_counter: Counter[str] = Counter()
    for cat, storey in element_rows:
        cat_counter[str(cat)] += 1
        if storey:
            storey_counter[str(storey)] += 1

    bim_model = db.scalar(
        select(BimModel)
        .where(BimModel.project_id == project_id, BimModel.revision_id == revision_id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )
    bim_summary: ProjectContextBimSummary | None = None
    if bim_model is not None:
        artifact = db.get(Artifact, bim_model.artifact_id)
        bim_summary = ProjectContextBimSummary(
            bim_model_id=bim_model.id,
            ifc_schema=bim_model.ifc_schema,
            element_count=bim_model.element_count,
            length_unit=bim_model.length_unit,
            area_unit=bim_model.area_unit,
            volume_unit=bim_model.volume_unit,
            parser_engine=bim_model.parser_engine,
            data_origin=artifact.data_origin.value if artifact else None,
            counts_by_category=dict(sorted(cat_counter.items())),
            counts_by_storey=dict(sorted(storey_counter.items())),
        )

    latest_snap = db.scalar(
        select(QtoSnapshot)
        .where(QtoSnapshot.project_id == project_id, QtoSnapshot.revision_id == revision_id)
        .order_by(desc(QtoSnapshot.created_at))
        .limit(1)
    )
    qto_summary: ProjectContextQtoSummary | None = None
    if latest_snap is not None:
        qto_lines = list(
            db.scalars(select(QtoLine).where(QtoLine.snapshot_id == latest_snap.id)).all()
        )
        src_counts = Counter(line.source.value for line in qto_lines)
        distinct_els = len({line.element_id for line in qto_lines})
        qto_summary = ProjectContextQtoSummary(
            snapshot_id=latest_snap.id,
            line_count=len(qto_lines),
            element_count=distinct_els,
            validation_status=latest_snap.validation_status,
            sources_breakdown=dict(sorted(src_counts.items())),
        )

    calc_runs = list(
        db.scalars(
            select(CalcRun)
            .where(CalcRun.project_id == project_id, CalcRun.revision_id == revision_id)
            .order_by(desc(CalcRun.executed_at))
        ).all()
    )
    run_status_counts = Counter(r.validation_status.value for r in calc_runs)

    recent_items: list[ProjectContextCalcRunItem] = []
    for run in calc_runs[:10]:
        latest_ap = db.scalar(
            select(ApprovalRecord)
            .where(ApprovalRecord.calc_run_id == run.id)
            .order_by(desc(ApprovalRecord.decided_at))
            .limit(1)
        )
        approved = (
            latest_ap is not None
            and latest_ap.decision == ValidationStatus.APPROVED_BY_ENGINEER.value
            and run.validation_status == ValidationStatus.APPROVED_BY_ENGINEER
        )
        recent_items.append(
            ProjectContextCalcRunItem(
                calc_run_id=run.id,
                module=run.module.value,
                method_name=run.method_name,
                software_engine=run.software_engine,
                validation_status=run.validation_status,
                is_safety_critical=run.is_safety_critical,
                is_synthetic_demo=run.is_synthetic_demo,
                reviewed=latest_ap is not None,
                approved_by_engineer=approved,
                latest_decision=latest_ap.decision if latest_ap else None,
                latest_reviewer_role=latest_ap.reviewer_role.value if latest_ap else None,
            )
        )

    return ProjectContextSnapshot(
        project_id=project.id,
        project_code=project.project_code,
        project_name=project.name,
        building_type=project.building_type,
        design_code_ref=project.design_code_ref,
        site_crs_epsg=project.site_crs_epsg,
        default_currency=project.default_currency,
        is_synthetic_demo=project.is_synthetic_demo,
        revision_id=revision.id,
        rev_number=revision.rev_number,
        revision_label=revision.label,
        revision_status=revision.status.value,
        revision_locked=revision.is_locked,
        total_revisions=total_revisions,
        buildings_count=buildings_count,
        element_count=len(element_rows),
        element_counts_by_category=dict(sorted(cat_counter.items())),
        open_issues_count=open_issues_count,
        bim_model=bim_summary,
        latest_qto=qto_summary,
        calc_run_counts_by_status=dict(sorted(run_status_counts.items())),
        recent_calc_runs=recent_items,
        captured_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# Provenance & envelope conversion helpers
# ---------------------------------------------------------------------------


def _approval_state_note(
    *,
    validation_status: ValidationStatus,
    latest_approval: ApprovalRecord | None,
    is_safety_critical: bool,
) -> tuple[bool, bool, str]:
    """Return (reviewed, approved_by_engineer, honest_note) strictly from DB records."""
    if (
        latest_approval is not None
        and latest_approval.decision == ValidationStatus.APPROVED_BY_ENGINEER.value
        and validation_status == ValidationStatus.APPROVED_BY_ENGINEER
    ):
        license_note = (
            f" (license: {latest_approval.license_ref_snapshot})"
            if latest_approval.license_ref_snapshot
            else ""
        )
        return (
            True,
            True,
            f"Approved record found: APPROVED_BY_ENGINEER by {latest_approval.reviewer_role.value}"
            f"{license_note} at {latest_approval.decided_at.isoformat()}.",
        )
    if (
        latest_approval is not None
        and latest_approval.decision == ValidationStatus.REJECTED_BY_ENGINEER.value
    ):
        return (
            True,
            False,
            f"Reviewed and REJECTED_BY_ENGINEER by {latest_approval.reviewer_role.value}: "
            f"{latest_approval.rationale}",
        )
    if validation_status == ValidationStatus.STALE_SUPERSEDED:
        return (
            latest_approval is not None,
            False,
            "STALE — upstream revision or input changed. Re-run and re-review required; NOT currently approved.",
        )
    if is_safety_critical:
        return (
            False,
            False,
            "NOT REVIEWED / NOT APPROVED — no recorded ENGINEER approval exists. "
            "Requires independent review by a licensed engineer before construction or permitting use.",
        )
    return (
        False,
        False,
        f"NOT ENGINEER-APPROVED — status is {validation_status.value} (no recorded ApprovalRecord).",
    )


def _envelope_to_card(
    envelope: CalculationEnvelope,
    *,
    latest_approval: ApprovalRecord | None = None,
) -> CalculationResultCard:
    outputs_raw = {k: v.model_dump(mode="json") for k, v in envelope.outputs.items()}
    cls_enum = classify_result_label(
        is_synthetic_demo=envelope.is_synthetic_demo,
        validation_status=envelope.validation_status,
        outputs=outputs_raw,
    )
    reviewed, approved, note = _approval_state_note(
        validation_status=envelope.validation_status,
        latest_approval=latest_approval,
        is_safety_critical=envelope.is_safety_critical,
    )
    return CalculationResultCard(
        calc_run_id=envelope.calc_run_id,
        module=envelope.module.value,
        method_name=envelope.method_name,
        method_version=envelope.method_version,
        software_engine=envelope.software_engine,
        result_classification=cls_enum.value,  # type: ignore[arg-type]
        validation_status=envelope.validation_status.value,
        is_safety_critical=envelope.is_safety_critical,
        is_synthetic_demo=envelope.is_synthetic_demo,
        reviewed=reviewed,
        approved_by_engineer=approved,
        approval_note=note,
        inputs=[
            ValueWithUnit(
                name=k,
                value=v.value,
                unit=v.unit,
                provenance="CALCULATED" if v.verified_by_user else "ESTIMATED",
            )
            for k, v in envelope.inputs.items()
        ],
        outputs=[
            ValueWithUnit(
                name=k,
                value=v.value,
                unit=v.unit,
                formula_note=v.formula_note,
                provenance=cls_enum.value,  # type: ignore[arg-type]
            )
            for k, v in envelope.outputs.items()
        ],
        assumptions=list(envelope.assumptions),
        limitations=list(envelope.limitations),
        warnings=[w.message for w in envelope.warnings],
        inputs_hash=envelope.inputs_hash,
    )


def _persist_calc_run_with_audit(
    ctx: ToolExecutionContext,
    envelope: CalculationEnvelope,
    *,
    action: str,
) -> CalcRun:
    run = CalcRun(
        id=envelope.calc_run_id,
        project_id=envelope.project_id,
        revision_id=envelope.revision_id,
        module=envelope.module,
        method_name=envelope.method_name,
        method_version=envelope.method_version,
        standard_ref=envelope.standard_ref,
        software_engine=envelope.software_engine,
        inputs_json={k: v.model_dump(mode="json") for k, v in envelope.inputs.items()},
        outputs_json={k: v.model_dump(mode="json") for k, v in envelope.outputs.items()},
        assumptions_json=list(envelope.assumptions),
        limitations_json=list(envelope.limitations),
        warnings_json=[w.model_dump(mode="json") for w in envelope.warnings],
        inputs_hash=envelope.inputs_hash,
        is_safety_critical=envelope.is_safety_critical,
        is_synthetic_demo=envelope.is_synthetic_demo,
        validation_status=envelope.validation_status,
        stale_reason=envelope.stale_reason,
        executed_by=ctx.actor.id,
        executed_at=envelope.executed_at,
    )
    ctx.db.add(run)
    for element_id in dict.fromkeys(envelope.linked_element_ids):
        ctx.db.add(CalcRunElement(calc_run_id=run.id, element_id=element_id))

    if ctx.request is not None:
        record_audit_event(
            ctx.db,
            request=ctx.request,
            module=envelope.module,
            action=action,
            entity_type="calc_run",
            entity_id=run.id,
            actor=ctx.actor,
            project_id=envelope.project_id,
            revision_id=envelope.revision_id,
            payload={
                "via": "ai_assistant_tool_call",
                "method_name": envelope.method_name,
                "inputs_hash": envelope.inputs_hash,
                "validation_status": envelope.validation_status.value,
                "is_safety_critical": envelope.is_safety_critical,
            },
        )
    ctx.db.commit()
    return run


def _slug_filename(name: str, suffix: str = ".ifc") -> str:
    slug = _SAFE_FILENAME_CHARS.sub("_", name.strip()).strip("._") or "concept_model"
    return f"{slug[:80]}{suffix}"


def _missing_bim_inputs(args: dict[str, Any]) -> list[MissingInputItem]:
    required_spec: list[tuple[str, str, str | None, str]] = [
        ("name", "Building model name", None, "string"),
        ("footprint_width_m", "Total building footprint width along X", "m", "number"),
        ("footprint_length_m", "Total building footprint length along Y", "m", "number"),
        ("storey_count", "Number of storeys above base", "count", "integer"),
        ("storey_height_m", "Floor-to-floor storey height", "m", "number"),
        ("column_width_m", "Column cross-section width (X)", "m", "number"),
        ("column_depth_m", "Column cross-section depth (Y)", "m", "number"),
        ("beam_width_m", "Beam cross-section width", "m", "number"),
        ("beam_depth_m", "Beam overall cross-section depth", "m", "number"),
        ("slab_thickness_m", "Floor/roof slab thickness", "m", "number"),
    ]
    missing: list[MissingInputItem] = []
    for key, desc_text, unit, vtype in required_spec:
        val = args.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(
                MissingInputItem(
                    name=key,
                    description=desc_text,
                    expected_unit=unit,
                    value_type=vtype,  # type: ignore[arg-type]
                )
            )
    if args.get("bays_x") is None and args.get("grid_spacing_x_m") is None:
        missing.append(
            MissingInputItem(
                name="bays_x",
                description="Number of structural bays along X (or supply grid_spacing_x_m in m)",
                expected_unit="count",
                value_type="integer",
            )
        )
    if args.get("bays_y") is None and args.get("grid_spacing_y_m") is None:
        missing.append(
            MissingInputItem(
                name="bays_y",
                description="Number of structural bays along Y (or supply grid_spacing_y_m in m)",
                expected_unit="count",
                value_type="integer",
            )
        )
    return missing


def _missing_beam_inputs(args: dict[str, Any]) -> list[MissingInputItem]:
    missing: list[MissingInputItem] = []
    if not args.get("support_type"):
        missing.append(
            MissingInputItem(
                name="support_type",
                description="Idealized 2D beam support boundary condition",
                expected_unit=None,
                value_type="enum",
                allowed_values=["SIMPLY_SUPPORTED", "CANTILEVER"],
            )
        )
    for key, desc_text, unit, vtype in (
        ("span_value", "Beam clear span magnitude", None, "number"),
        ("span_unit", "Beam span unit (e.g., m, mm, ft)", "length", "string"),
        ("uniform_load_value", "Uniform distributed line load magnitude", None, "number"),
        ("uniform_load_unit", "Uniform load unit (e.g., kN/m, N/m)", "force/length", "string"),
    ):
        val = args.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(
                MissingInputItem(
                    name=key,
                    description=desc_text,
                    expected_unit=unit,
                    value_type=vtype,  # type: ignore[arg-type]
                )
            )
    return missing


def _missing_tributary_inputs(args: dict[str, Any]) -> list[MissingInputItem]:
    missing: list[MissingInputItem] = []
    for key, desc_text, unit, vtype in (
        ("tributary_width_value", "Tributary width magnitude", None, "number"),
        ("tributary_width_unit", "Tributary width unit (e.g., m, ft)", "length", "string"),
        ("dead_load_value", "Unfactored dead area load magnitude", None, "number"),
        ("dead_load_unit", "Dead load unit (e.g., kN/m**2, kPa)", "force/area", "string"),
        ("live_load_value", "Unfactored live area load magnitude", None, "number"),
        ("live_load_unit", "Live load unit (e.g., kN/m**2, kPa)", "force/area", "string"),
    ):
        val = args.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(
                MissingInputItem(
                    name=key,
                    description=desc_text,
                    expected_unit=unit,
                    value_type=vtype,  # type: ignore[arg-type]
                )
            )
    return missing


# ---------------------------------------------------------------------------
# Individual tool implementations
# ---------------------------------------------------------------------------


def _exec_get_project_info(ctx: ToolExecutionContext, args: dict[str, Any]) -> ToolExecutionOutcome:
    snap = build_project_context(ctx.db, ctx.project_id, ctx.revision.id)
    cat_text = (
        ", ".join(f"{k}={v}" for k, v in snap.element_counts_by_category.items())
        if snap.element_counts_by_category
        else "none"
    )
    run_text = (
        ", ".join(f"{k}={v}" for k, v in snap.calc_run_counts_by_status.items())
        if snap.calc_run_counts_by_status
        else "none"
    )
    bim_line = (
        f"Active BIM model: {snap.bim_model.ifc_schema} ({snap.bim_model.element_count} elements, "
        f"origin={snap.bim_model.data_origin or 'UNKNOWN'}, engine={snap.bim_model.parser_engine})."
        if snap.bim_model
        else "Active BIM model: none uploaded or generated on this revision."
    )
    qto_line = (
        f"Latest QTO snapshot: {snap.latest_qto.line_count} line(s) across "
        f"{snap.latest_qto.element_count} unique element(s) "
        f"[status={snap.latest_qto.validation_status.value}]."
        if snap.latest_qto
        else "Latest QTO snapshot: none extracted on this revision."
    )
    summary = (
        f"Project {snap.project_code} — {snap.project_name} ({snap.building_type}). "
        f"Active revision: Rev {snap.rev_number} ('{snap.revision_label}', status={snap.revision_status}, "
        f"total revisions={snap.total_revisions}). "
        f"Buildings: {snap.buildings_count}; Elements on revision: {snap.element_count} ({cat_text}). "
        f"{bim_line} {qto_line} "
        f"Calculation runs on revision: {run_text}. Open issues: {snap.open_issues_count}."
    )
    citations = [
        CitationItem(
            entity_type="project",
            entity_id=snap.project_id,
            label=f"{snap.project_code} — {snap.project_name}",
        ),
        CitationItem(
            entity_type="revision",
            entity_id=snap.revision_id,
            label=f"Rev {snap.rev_number} — {snap.revision_label}",
        ),
    ]
    if snap.bim_model:
        citations.append(
            CitationItem(
                entity_type="bim_model",
                entity_id=snap.bim_model.bim_model_id,
                label=f"{snap.bim_model.ifc_schema} ({snap.bim_model.element_count} elements)",
            )
        )
    if snap.latest_qto:
        citations.append(
            CitationItem(
                entity_type="qto_snapshot",
                entity_id=snap.latest_qto.snapshot_id,
                label=f"QTO Snapshot ({snap.latest_qto.line_count} lines)",
            )
        )
    if args.get("include_elements_sample"):
        el_rows = list(
            ctx.db.execute(
                select(Element, ElementVersion)
                .join(ElementVersion, ElementVersion.element_id == Element.id)
                .where(
                    Element.project_id == ctx.project_id,
                    ElementVersion.revision_id == ctx.revision.id,
                )
                .limit(15)
            ).all()
        )
        for el, ev in el_rows:
            citations.append(
                CitationItem(
                    entity_type="element",
                    entity_id=el.id,
                    label=f"{ev.name or el.ifc_class} ({el.category})",
                )
            )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="get_project_info",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Retrieved live context for {snap.project_code} Rev {snap.rev_number}.",
        ),
        model_payload=snap.model_dump(mode="json"),
        summary_text=summary,
        citations=citations,
    )


def _exec_get_calculation_status(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    status_filter = str(args.get("status_filter") or "all").lower()
    module_filter = args.get("module")
    limit = min(max(int(args.get("limit") or 25), 1), 50)

    stmt = select(CalcRun).where(
        CalcRun.project_id == ctx.project_id,
        CalcRun.revision_id == ctx.revision.id,
    )
    if module_filter:
        try:
            stmt = stmt.where(CalcRun.module == ModuleName(str(module_filter)))
        except ValueError:
            return ToolExecutionOutcome(
                trace=ToolCallTrace(
                    tool_name="get_calculation_status",
                    arguments=args,
                    status="VALIDATION_ERROR",
                    error_code="INVALID_MODULE",
                    error_message=f"Unknown module filter '{module_filter}'.",
                    summary=f"Rejected unknown module filter '{module_filter}'.",
                ),
                model_payload={"error": f"Unknown module '{module_filter}'"},
                summary_text=f"Unknown module filter '{module_filter}'.",
            )

    if status_filter == "unapproved":
        stmt = stmt.where(
            CalcRun.validation_status.in_(
                (
                    ValidationStatus.ENGINEER_REVIEW_REQUIRED,
                    ValidationStatus.DRAFT_COMPUTED,
                    ValidationStatus.VERIFICATION_FAILED,
                    ValidationStatus.REJECTED_BY_ENGINEER,
                    ValidationStatus.NOT_RUN,
                )
            )
        )
    elif status_filter == "approved":
        stmt = stmt.where(CalcRun.validation_status == ValidationStatus.APPROVED_BY_ENGINEER)
    elif status_filter == "stale":
        stmt = stmt.where(CalcRun.validation_status == ValidationStatus.STALE_SUPERSEDED)
    elif status_filter == "failed":
        stmt = stmt.where(CalcRun.validation_status == ValidationStatus.VERIFICATION_FAILED)
    elif status_filter == "rejected":
        stmt = stmt.where(CalcRun.validation_status == ValidationStatus.REJECTED_BY_ENGINEER)

    runs = list(ctx.db.scalars(stmt.order_by(desc(CalcRun.executed_at)).limit(limit)).all())
    if not runs:
        msg = (
            f"No calculation runs matched filter='{status_filter}'"
            f"{f', module={module_filter}' if module_filter else ''} "
            f"on Rev {ctx.revision.rev_number}."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="get_calculation_status",
                arguments=args,
                status="SUCCEEDED",
                summary=msg,
            ),
            model_payload={"count": 0, "runs": []},
            summary_text=msg,
            citations=[
                CitationItem(
                    entity_type="revision",
                    entity_id=ctx.revision.id,
                    label=f"Rev {ctx.revision.rev_number} — {ctx.revision.label}",
                )
            ],
        )

    lines = [
        f"Found {len(runs)} calculation run(s) on Rev {ctx.revision.rev_number} (filter={status_filter}):"
    ]
    cards: list[CalculationResultCard] = []
    citations: list[CitationItem] = []
    run_payloads: list[dict[str, Any]] = []

    for run in runs:
        latest_ap = ctx.db.scalar(
            select(ApprovalRecord)
            .where(ApprovalRecord.calc_run_id == run.id)
            .order_by(desc(ApprovalRecord.decided_at))
            .limit(1)
        )
        reviewed, approved, note = _approval_state_note(
            validation_status=run.validation_status,
            latest_approval=latest_ap,
            is_safety_critical=run.is_safety_critical,
        )
        cls_label: ResultProvenanceLabel = (
            "ENGINEER_APPROVED"
            if approved
            else (
                "SYNTHETIC_DEMO"
                if run.is_synthetic_demo
                else classify_result_label(
                    is_synthetic_demo=run.is_synthetic_demo,
                    validation_status=run.validation_status,
                    outputs=run.outputs_json or {},
                ).value  # type: ignore[assignment]
            )
        )
        outputs_list: list[ValueWithUnit] = []
        if isinstance(run.outputs_json, dict):
            for k, v in run.outputs_json.items():
                if isinstance(v, dict) and "value" in v:
                    outputs_list.append(
                        ValueWithUnit(
                            name=k,
                            value=v.get("value"),
                            unit=v.get("unit"),
                            formula_note=v.get("formula_note"),
                            provenance=cls_label,
                        )
                    )
        cards.append(
            CalculationResultCard(
                calc_run_id=run.id,
                module=run.module.value,
                method_name=run.method_name,
                method_version=run.method_version,
                software_engine=run.software_engine,
                result_classification=cls_label,
                validation_status=run.validation_status.value,
                is_safety_critical=run.is_safety_critical,
                is_synthetic_demo=run.is_synthetic_demo,
                reviewed=reviewed,
                approved_by_engineer=approved,
                approval_note=note,
                outputs=outputs_list,
                assumptions=list(run.assumptions_json or []),
                limitations=list(run.limitations_json or []),
                warnings=[
                    w.get("message", str(w)) if isinstance(w, dict) else str(w)
                    for w in (run.warnings_json or [])
                ],
                inputs_hash=run.inputs_hash,
            )
        )
        citations.append(
            CitationItem(
                entity_type="calc_run",
                entity_id=run.id,
                label=f"{run.module.value}:{run.method_name} [{run.validation_status.value}]",
            )
        )
        run_payloads.append(
            {
                "calc_run_id": str(run.id),
                "module": run.module.value,
                "method_name": run.method_name,
                "software_engine": run.software_engine,
                "validation_status": run.validation_status.value,
                "reviewed": reviewed,
                "approved_by_engineer": approved,
                "approval_note": note,
            }
        )
        lines.append(
            f"- {run.module.value}:{run.method_name} [{run.validation_status.value}] "
            f"(engine: {run.software_engine}, approved={approved}, id={run.id})"
        )

    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="get_calculation_status",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Retrieved {len(runs)} calculation run(s) (filter={status_filter}).",
        ),
        model_payload={"count": len(runs), "runs": run_payloads},
        summary_text="\n".join(lines),
        calculation_cards=cards,
        citations=citations,
    )


def _exec_get_calc_run_detail(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    raw_id = args.get("calc_run_id")
    if not raw_id:
        missing = [
            MissingInputItem(
                name="calc_run_id",
                description="Exact UUID of the calculation run to inspect",
                value_type="string",
            )
        ]
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="get_calc_run_detail",
                arguments=args,
                status="MISSING_INPUTS",
                error_code="MISSING_REQUIRED_INPUTS",
                error_message="calc_run_id is required to inspect a calculation run.",
                summary="Missing calc_run_id.",
                missing_inputs=missing,
            ),
            model_payload={"missing_inputs": [m.model_dump() for m in missing]},
            summary_text="Please provide the exact calculation run UUID (`calc_run_id`).",
            missing_inputs=missing,
        )
    try:
        run_uuid = uuid.UUID(str(raw_id))
    except ValueError:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="get_calc_run_detail",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="INVALID_UUID",
                error_message=f"'{raw_id}' is not a valid UUID.",
                summary="Invalid calc_run_id UUID.",
            ),
            model_payload={"error": f"Invalid UUID: {raw_id}"},
            summary_text=f"'{raw_id}' is not a valid UUID.",
        )

    calc_run = ctx.db.get(CalcRun, run_uuid)
    if calc_run is None or calc_run.project_id != ctx.project_id:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="get_calc_run_detail",
                arguments=args,
                status="ERROR",
                error_code="CALC_RUN_NOT_FOUND",
                error_message=f"Calculation run {run_uuid} was not found in this project.",
                summary=f"Calculation run {run_uuid} not found.",
            ),
            model_payload={"error": "CALC_RUN_NOT_FOUND"},
            summary_text=f"Calculation run {run_uuid} was not found in this project.",
        )

    resp = build_calc_run_response(ctx.db, calc_run)
    latest_ap = ctx.db.scalar(
        select(ApprovalRecord)
        .where(ApprovalRecord.calc_run_id == calc_run.id)
        .order_by(desc(ApprovalRecord.decided_at))
        .limit(1)
    )
    reviewed, approved, note = _approval_state_note(
        validation_status=calc_run.validation_status,
        latest_approval=latest_ap,
        is_safety_critical=calc_run.is_safety_critical,
    )
    cls_label: ResultProvenanceLabel = (
        "ENGINEER_APPROVED"
        if approved
        else (
            "SYNTHETIC_DEMO"
            if calc_run.is_synthetic_demo
            else classify_result_label(
                is_synthetic_demo=calc_run.is_synthetic_demo,
                validation_status=calc_run.validation_status,
                outputs=calc_run.outputs_json or {},
            ).value  # type: ignore[assignment]
        )
    )
    inputs_list = [
        ValueWithUnit(
            name=k,
            value=v.get("value") if isinstance(v, dict) else v,
            unit=v.get("unit") if isinstance(v, dict) else None,
            provenance="CALCULATED",
        )
        for k, v in (resp.inputs or {}).items()
    ]
    outputs_list = [
        ValueWithUnit(
            name=k,
            value=v.get("value") if isinstance(v, dict) else v,
            unit=v.get("unit") if isinstance(v, dict) else None,
            formula_note=v.get("formula_note") if isinstance(v, dict) else None,
            provenance=cls_label,
        )
        for k, v in (resp.outputs or {}).items()
    ]
    card = CalculationResultCard(
        calc_run_id=resp.calc_run_id,
        module=resp.module.value,
        method_name=resp.method_name,
        method_version=resp.method_version,
        software_engine=resp.software_engine,
        result_classification=cls_label,
        validation_status=resp.validation_status.value,
        is_safety_critical=resp.is_safety_critical,
        is_synthetic_demo=resp.is_synthetic_demo,
        reviewed=reviewed,
        approved_by_engineer=approved,
        approval_note=note,
        inputs=inputs_list,
        outputs=outputs_list,
        assumptions=list(resp.assumptions),
        limitations=list(resp.limitations),
        warnings=[
            w.get("message", str(w)) if isinstance(w, dict) else str(w)
            for w in (resp.warnings or [])
        ],
        inputs_hash=resp.inputs_hash,
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="get_calc_run_detail",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Loaded calculation run {resp.calc_run_id} ({resp.method_name}).",
        ),
        model_payload=card.model_dump(mode="json"),
        summary_text=(
            f"Calculation run {resp.calc_run_id} — {resp.module.value}:{resp.method_name} "
            f"[{resp.validation_status.value}] via {resp.software_engine}. {note}"
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="calc_run",
                entity_id=resp.calc_run_id,
                label=f"{resp.module.value}:{resp.method_name} [{resp.validation_status.value}]",
            )
        ],
        assumptions=list(resp.assumptions),
    )


def _qto_summary_to_card(
    *,
    snapshot_id: uuid.UUID,
    calc_run_id: uuid.UUID | None,
    validation_status: ValidationStatus,
    engine_tag: str,
    summary_dict: dict[str, Any],
    warnings: list[str],
    line_count: int,
    skipped_count: int = 0,
    duplicate_prevented: int = 0,
) -> CalculationResultCard:
    outputs: list[ValueWithUnit] = [
        ValueWithUnit(
            name="element_count",
            value=summary_dict.get("element_count", 0),
            unit="count",
            provenance="CALCULATED",
        ),
        ValueWithUnit(
            name="qto_line_count",
            value=line_count,
            unit="count",
            provenance="CALCULATED",
        ),
    ]
    sources = summary_dict.get("sources_breakdown") or {}
    has_estimated = any(
        src_key in {"GEOMETRY_DERIVED", "MANUAL_OVERRIDE"} and int(cnt) > 0
        for src_key, cnt in sources.items()
    )
    totals_by_metric = summary_dict.get("totals_by_metric") or {}
    for metric_name, unit_map in sorted(totals_by_metric.items()):
        if isinstance(unit_map, dict):
            for unit_str, val_str in sorted(unit_map.items()):
                outputs.append(
                    ValueWithUnit(
                        name=metric_name,
                        value=val_str,
                        unit=unit_str,
                        formula_note=(
                            "Mixed IFC_QTO_PSET / GEOMETRY_DERIVED sources"
                            if len(sources) > 1
                            else next(iter(sources.keys()), "persisted_qto")
                        ),
                        provenance="ESTIMATED" if has_estimated else "CALCULATED",
                    )
                )

    cls_label: ResultProvenanceLabel = "ESTIMATED" if has_estimated else "CALCULATED"
    return CalculationResultCard(
        calc_run_id=calc_run_id,
        module="qto_cost",
        method_name="ifcopenshell_qto_extract" if "ifcopenshell" in engine_tag else "deterministic_qto_extract",
        method_version=QTO_METHOD_VERSION,
        software_engine=engine_tag,
        result_classification=cls_label,
        validation_status=validation_status.value,
        is_safety_critical=False,
        is_synthetic_demo=False,
        reviewed=False,
        approved_by_engineer=False,
        approval_note=(
            f"NOT ENGINEER-APPROVED — QTO status is {validation_status.value}. "
            + (
                "Includes GEOMETRY_DERIVED quantities (classified ESTIMATED until verified against IFC base quantities)."
                if has_estimated
                else "Derived from persisted IFC quantity sets / counts."
            )
        ),
        outputs=outputs,
        assumptions=[
            "Discrete element counts are deduplicated strictly by IFC GlobalId / element_id.",
            "IFC_QTO_PSET base quantities take precedence over GEOMETRY_DERIVED fallbacks.",
            "Concrete volume is emitted only when the IFC material explicitly identifies concrete.",
        ],
        limitations=[
            "Does not perform rebar/reinforcement detailing takeoff or formwork wastage allowances.",
            "Missing units, materials, or non-solid geometries are flagged rather than invented.",
        ],
        warnings=warnings,
        extra_metadata={
            "snapshot_id": str(snapshot_id),
            "skipped_count": skipped_count,
            "duplicate_elements_prevented": duplicate_prevented,
            "sources_breakdown": sources,
            "floor_area_by_storey": summary_dict.get("floor_area_by_storey") or {},
        },
    )


def _exec_get_qto_summary(ctx: ToolExecutionContext, args: dict[str, Any]) -> ToolExecutionOutcome:
    snapshot = ctx.db.scalar(
        select(QtoSnapshot)
        .where(QtoSnapshot.project_id == ctx.project_id, QtoSnapshot.revision_id == ctx.revision.id)
        .order_by(desc(QtoSnapshot.created_at))
        .limit(1)
    )
    if snapshot is None:
        msg = (
            f"No QTO snapshot has been extracted yet on Rev {ctx.revision.rev_number}. "
            "You can ask me to extract quantities once a BIM model is present on this revision."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="get_qto_summary",
                arguments=args,
                status="SUCCEEDED",
                summary="No QTO snapshot exists yet for this revision.",
            ),
            model_payload={"snapshot_exists": False},
            summary_text=msg,
        )

    calc_run = ctx.db.get(CalcRun, snapshot.calc_run_id) if snapshot.calc_run_id else None
    lines = list(ctx.db.scalars(select(QtoLine).where(QtoLine.snapshot_id == snapshot.id)).all())
    summary_dict = build_organized_qto_summary(
        [
            {
                "element_id": line.element_id,
                "category": line.category,
                "storey_name": line.storey_name,
                "metric_name": line.metric_name,
                "quantity": line.quantity,
                "unit": line.unit,
                "source": line.source.value,
            }
            for line in lines
        ],
        extraction_engine=calc_run.software_engine if calc_run else "persisted_snapshot",
    )
    card = _qto_summary_to_card(
        snapshot_id=snapshot.id,
        calc_run_id=snapshot.calc_run_id,
        validation_status=snapshot.validation_status,
        engine_tag=summary_dict.get("extraction_engine", "persisted_snapshot"),
        summary_dict=summary_dict,
        warnings=[],
        line_count=len(lines),
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="get_qto_summary",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Loaded QTO snapshot {snapshot.id} ({len(lines)} line(s)).",
        ),
        model_payload={"snapshot_id": str(snapshot.id), "summary": summary_dict},
        summary_text=(
            f"Latest QTO snapshot {snapshot.id} on Rev {ctx.revision.rev_number}: "
            f"{len(lines)} line(s) across {summary_dict.get('element_count', 0)} element(s) "
            f"[status={snapshot.validation_status.value}, engine={card.software_engine}]."
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="qto_snapshot",
                entity_id=snapshot.id,
                label=f"QTO Snapshot ({len(lines)} lines)",
            )
        ],
        assumptions=card.assumptions,
    )


def _exec_extract_quantities(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    if ctx.actor_role not in _QTO_ROLES:
        allowed = sorted(r.value for r in _QTO_ROLES)
        msg = f"Role '{ctx.actor_role.value}' is not authorized to extract quantities (allowed: {allowed})."
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="extract_quantities",
                arguments=args,
                status="FORBIDDEN",
                error_code="FORBIDDEN_ROLE",
                error_message=msg,
                summary="RBAC denied quantity extraction.",
            ),
            model_payload={"error_code": "FORBIDDEN_ROLE", "message": msg},
            summary_text=msg,
        )

    bim_model = ctx.db.scalar(
        select(BimModel)
        .where(BimModel.project_id == ctx.project_id, BimModel.revision_id == ctx.revision.id)
        .order_by(desc(BimModel.created_at))
        .limit(1)
    )
    rows = list(
        ctx.db.execute(
            select(ElementVersion, Element, ElementExternalRef.external_key)
            .join(Element, Element.id == ElementVersion.element_id)
            .outerjoin(
                ElementExternalRef,
                (ElementExternalRef.element_id == Element.id)
                & (ElementExternalRef.project_id == ctx.project_id)
                & (ElementExternalRef.system == "IFC_GLOBAL_ID"),
            )
            .where(Element.project_id == ctx.project_id, ElementVersion.revision_id == ctx.revision.id)
        ).all()
    )

    if not rows and bim_model is None:
        msg = (
            f"Cannot extract quantities: Rev {ctx.revision.rev_number} has no BIM model or persisted "
            "elements yet. Generate or upload an IFC model first."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="extract_quantities",
                arguments=args,
                status="ERROR",
                error_code="BIM_MODEL_NOT_FOUND",
                error_message=msg,
                summary="No BIM model or elements on revision.",
            ),
            model_payload={"error_code": "BIM_MODEL_NOT_FOUND", "message": msg},
            summary_text=msg,
        )

    gid_to_eid: dict[str, uuid.UUID] = {}
    gid_to_material: dict[str, str | None] = {}
    for ev, el, ext_key in rows:
        if ext_key:
            gid_to_eid[ext_key] = el.id
            gid_to_material[ext_key] = ev.material_name

    used_ifc_binary = False
    warnings: list[str] = []
    duplicate_prevented = 0
    extracted_lines: list[dict[str, Any]] = []
    flagged_missing: list[dict[str, Any]] = []
    summary_dict: dict[str, Any] = {}

    if bim_model is not None and gid_to_eid:
        artifact = ctx.db.get(Artifact, bim_model.artifact_id)
        if artifact is not None:
            try:
                ifc_bytes = read_artifact_bytes(storage_key=artifact.storage_key)
                extracted_lines, flagged_missing, summary_dict = extract_quantities_from_ifc_bytes(
                    ifc_bytes,
                    project_id=ctx.project_id,
                    revision_id=ctx.revision.id,
                    element_id_by_global_id=gid_to_eid,
                    fallback_material_by_global_id=gid_to_material,
                )
                used_ifc_binary = True
                duplicate_prevented = int(summary_dict.get("duplicate_elements_prevented", 0))
            except (FileNotFoundError, ValueError) as exc:
                warnings.append(
                    f"IFC binary unavailable for direct IfcOpenShell geometry extraction ({exc}); "
                    "using persisted element_versions properties."
                )

    if not used_ifc_binary:
        engine_tag = f"pint=={pint.__version__};decimal;qto_json_fallback"
        element_dicts = [
            {
                "project_id": ctx.project_id,
                "revision_id": ctx.revision.id,
                "element_id": el.id,
                "ifc_global_id": ext_key,
                "ifc_class": el.ifc_class,
                "element_name": ev.name,
                "category": el.category,
                "storey_name": ev.storey_name,
                "qto_json": ev.qto_json or {},
                "length_unit": bim_model.length_unit if bim_model else None,
                "area_unit": bim_model.area_unit if bim_model else None,
                "volume_unit": bim_model.volume_unit if bim_model else None,
            }
            for ev, el, ext_key in rows
        ]
        extracted_lines, flagged_missing = extract_quantities_with_report(element_dicts)
        summary_dict = build_organized_qto_summary(
            extracted_lines,
            extraction_engine=engine_tag,
            duplicate_elements_prevented=max(
                0, len(element_dicts) - len({d["element_id"] for d in element_dicts})
            ),
        )
    else:
        engine_tag = f"ifcopenshell=={ifcopenshell.version};pint=={pint.__version__};decimal"

    if duplicate_prevented > 0:
        warnings.append(
            f"Prevented double-counting of {duplicate_prevented} duplicate IFC element(s)."
        )
    if flagged_missing:
        warnings.append(
            f"{len(flagged_missing)} metric(s) skipped/flagged due to missing, non-positive, or unverified quantities."
        )

    method_name = "ifcopenshell_qto_extract" if used_ifc_binary else "deterministic_qto_extract"
    inputs_map = {
        "element_count": InputValue(
            value=summary_dict.get("element_count", 0),
            unit="count",
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
        "used_ifc_binary": InputValue(
            value=used_ifc_binary,
            unit=None,
            source=DataOrigin.USER_UPLOAD,
            verified_by_user=False,
        ),
    }
    inputs_hash = compute_inputs_hash(
        revision_id=ctx.revision.id,
        method_name=method_name,
        method_version=QTO_METHOD_VERSION,
        inputs=inputs_map,
    )
    calc_run = CalcRun(
        id=new_uuid7(),
        project_id=ctx.project_id,
        revision_id=ctx.revision.id,
        module=ModuleName.QTO_COST,
        method_name=method_name,
        method_version=QTO_METHOD_VERSION,
        standard_ref=None,
        software_engine=engine_tag,
        inputs_json={k: v.model_dump(mode="json") for k, v in inputs_map.items()},
        outputs_json={
            "line_count": len(extracted_lines),
            "skipped_count": len(flagged_missing),
            "duplicate_elements_prevented": duplicate_prevented,
            "summary": summary_dict,
        },
        assumptions_json=[
            "Discrete element counts are deduplicated strictly by IFC GlobalId / element_id.",
            "IFC Qto base quantities take precedence over geometric fallback calculations.",
            "Concrete volume is emitted only when material explicitly identifies concrete.",
        ],
        limitations_json=[
            "Does not perform rebar/reinforcement detailing takeoff or formwork wastage allowances.",
            "Missing units, materials, or non-solid geometries are flagged rather than invented.",
        ],
        warnings_json=[{"code": "QTO_FLAGGED", "message": w} for w in warnings],
        inputs_hash=inputs_hash,
        is_safety_critical=False,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
        executed_by=ctx.actor.id,
    )
    ctx.db.add(calc_run)
    ctx.db.flush()

    snapshot = QtoSnapshot(
        id=new_uuid7(),
        project_id=ctx.project_id,
        revision_id=ctx.revision.id,
        bim_model_id=bim_model.id if bim_model else None,
        calc_run_id=calc_run.id,
        validation_status=ValidationStatus.DRAFT_COMPUTED,
    )
    ctx.db.add(snapshot)
    ctx.db.flush()

    for item in extracted_lines:
        ctx.db.add(
            QtoLine(
                id=new_uuid7(),
                snapshot_id=snapshot.id,
                project_id=ctx.project_id,
                revision_id=ctx.revision.id,
                element_id=item["element_id"],
                ifc_global_id=item.get("ifc_global_id"),
                ifc_class=item.get("ifc_class"),
                element_name=item.get("element_name"),
                category=item["category"],
                storey_name=item.get("storey_name"),
                metric_name=item["metric_name"],
                quantity=item["quantity"],
                unit=item["unit"],
                source=QtoSource(item["source"]),
                calculation_method=item.get("calculation_method") or method_name,
                source_property_ref=item.get("source_property_ref"),
            )
        )
    ctx.db.flush()

    if ctx.request is not None:
        record_audit_event(
            ctx.db,
            request=ctx.request,
            module=ModuleName.QTO_COST,
            action="QTO_EXTRACTED",
            entity_type="qto_snapshot",
            entity_id=snapshot.id,
            actor=ctx.actor,
            project_id=ctx.project_id,
            revision_id=ctx.revision.id,
            payload={
                "via": "ai_assistant_tool_call",
                "line_count": len(extracted_lines),
                "skipped_count": len(flagged_missing),
                "used_ifc_binary": used_ifc_binary,
                "calc_run_id": str(calc_run.id),
            },
        )
    ctx.db.commit()

    card = _qto_summary_to_card(
        snapshot_id=snapshot.id,
        calc_run_id=calc_run.id,
        validation_status=snapshot.validation_status,
        engine_tag=engine_tag,
        summary_dict=summary_dict,
        warnings=warnings,
        line_count=len(extracted_lines),
        skipped_count=len(flagged_missing),
        duplicate_prevented=duplicate_prevented,
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="extract_quantities",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Extracted {len(extracted_lines)} QTO line(s) via {engine_tag}.",
        ),
        model_payload={
            "snapshot_id": str(snapshot.id),
            "calc_run_id": str(calc_run.id),
            "line_count": len(extracted_lines),
            "skipped_count": len(flagged_missing),
            "extraction_engine": engine_tag,
            "summary": summary_dict,
            "warnings": warnings,
        },
        summary_text=(
            f"Extracted {len(extracted_lines)} quantity line(s) across "
            f"{summary_dict.get('element_count', 0)} unique element(s) on Rev {ctx.revision.rev_number} "
            f"using `{engine_tag}` (snapshot={snapshot.id}, status=DRAFT_COMPUTED, NOT engineer-approved)."
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="qto_snapshot",
                entity_id=snapshot.id,
                label=f"QTO Snapshot ({len(extracted_lines)} lines)",
            ),
            CitationItem(
                entity_type="calc_run",
                entity_id=calc_run.id,
                label=f"qto_cost:{method_name} [DRAFT_COMPUTED]",
            ),
        ],
        assumptions=card.assumptions,
    )


def _exec_generate_concept_bim(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    if ctx.actor_role not in _BIM_ROLES:
        allowed = sorted(r.value for r in _BIM_ROLES)
        msg = f"Role '{ctx.actor_role.value}' is not authorized to generate BIM models (allowed: {allowed})."
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="generate_concept_bim",
                arguments=args,
                status="FORBIDDEN",
                error_code="FORBIDDEN_ROLE",
                error_message=msg,
                summary="RBAC denied BIM generation.",
            ),
            model_payload={"error_code": "FORBIDDEN_ROLE", "message": msg},
            summary_text=msg,
        )

    missing = _missing_bim_inputs(args)
    if missing:
        names = ", ".join(m.name for m in missing)
        msg = (
            f"Missing required BIM geometry inputs ({names}). "
            "CivilAI never invents dimensions, grid bays, storey heights, or member sizes. "
            "Please supply these explicit values to generate the IFC4 model."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="generate_concept_bim",
                arguments=args,
                status="MISSING_INPUTS",
                error_code="MISSING_REQUIRED_INPUTS",
                error_message=msg,
                summary=f"Missing {len(missing)} required BIM input(s).",
                missing_inputs=missing,
            ),
            model_payload={"missing_inputs": [m.model_dump() for m in missing]},
            summary_text=msg,
            missing_inputs=missing,
        )

    try:
        req = ConceptBuildingRequest.model_validate(args)
    except ValidationError as exc:
        err_msg = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors())
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="generate_concept_bim",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="INVALID_BIM_INPUTS",
                error_message=err_msg,
                summary="Invalid BIM geometry parameters rejected.",
            ),
            model_payload={"error_code": "INVALID_BIM_INPUTS", "message": err_msg},
            summary_text=f"BIM generation rejected — invalid geometry inputs: {err_msg}",
        )

    try:
        ifc_bytes, summary = generate_concept_commercial_ifc4(req)
        filename = _slug_filename(req.name, suffix=".ifc")
        bim_model, artifact, sync_summary, parsed = parse_and_persist_ifc(
            ctx.db,
            project_id=ctx.project_id,
            revision=ctx.revision,
            data=ifc_bytes,
            original_filename=filename,
            data_origin=DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED,
            uploaded_by=ctx.actor.id,
            extension=".ifc",
        )
    except Exception as exc:
        ctx.db.rollback()
        msg = f"BIM IFC4 generation/persistence failed: {exc}"
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="generate_concept_bim",
                arguments=args,
                status="ERROR",
                error_code="BIM_EXPORT_FAILED",
                error_message=msg,
                summary="IfcOpenShell generation failed.",
            ),
            model_payload={"error_code": "BIM_EXPORT_FAILED", "message": msg},
            summary_text=msg,
        )

    if ctx.request is not None:
        record_audit_event(
            ctx.db,
            request=ctx.request,
            module=ModuleName.BIM,
            action="CONCEPT_BIM_GENERATED",
            entity_type="bim_model",
            entity_id=bim_model.id,
            actor=ctx.actor,
            project_id=ctx.project_id,
            revision_id=ctx.revision.id,
            payload={
                "via": "ai_assistant_tool_call",
                "artifact_id": str(artifact.id),
                "sha256": artifact.sha256,
                "data_origin": DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED.value,
                "element_count": bim_model.element_count,
                "inputs": req.model_dump(),
            },
        )
    ctx.db.commit()

    card = CalculationResultCard(
        calc_run_id=None,
        module="bim",
        method_name="generate_concept_commercial_ifc4",
        method_version="1.0.0",
        software_engine=bim_model.parser_engine,
        result_classification="PARAMETRIC_UNVERIFIED",
        validation_status=ValidationStatus.NOT_RUN.value,
        is_safety_critical=False,
        is_synthetic_demo=False,
        reviewed=False,
        approved_by_engineer=False,
        approval_note=(
            "NOT ENGINEER-APPROVED — tagged PARAMETRIC_GENERATOR_UNVERIFIED. "
            "Conceptual geometry only; not a verified structural or architectural design."
        ),
        inputs=[
            ValueWithUnit(name="footprint_width", value=req.footprint_width_m, unit="m", provenance="CALCULATED"),
            ValueWithUnit(name="footprint_length", value=req.footprint_length_m, unit="m", provenance="CALCULATED"),
            ValueWithUnit(name="bays_x", value=req.resolved_bays_x, unit="count", provenance="CALCULATED"),
            ValueWithUnit(name="bays_y", value=req.resolved_bays_y, unit="count", provenance="CALCULATED"),
            ValueWithUnit(name="storey_count", value=req.storey_count, unit="count", provenance="CALCULATED"),
            ValueWithUnit(name="storey_height", value=req.storey_height_m, unit="m", provenance="CALCULATED"),
            ValueWithUnit(
                name="column_section",
                value=f"{req.column_width_m} x {req.column_depth_m}",
                unit="m",
                provenance="CALCULATED",
            ),
            ValueWithUnit(
                name="beam_section",
                value=f"{req.beam_width_m} x {req.beam_depth_m}",
                unit="m",
                provenance="CALCULATED",
            ),
            ValueWithUnit(name="slab_thickness", value=req.slab_thickness_m, unit="m", provenance="CALCULATED"),
        ],
        outputs=[
            ValueWithUnit(name="element_count", value=bim_model.element_count, unit="count", provenance="PARAMETRIC_UNVERIFIED"),
            ValueWithUnit(name="added_elements", value=sync_summary.added_count, unit="count", provenance="PARAMETRIC_UNVERIFIED"),
            ValueWithUnit(name="modified_elements", value=sync_summary.modified_count, unit="count", provenance="PARAMETRIC_UNVERIFIED"),
            ValueWithUnit(name="ifc_schema", value=bim_model.ifc_schema, unit=None, provenance="PARAMETRIC_UNVERIFIED"),
            ValueWithUnit(name="artifact_size", value=artifact.size_bytes, unit="bytes", provenance="PARAMETRIC_UNVERIFIED"),
        ],
        assumptions=[
            "Regular orthogonal RC frame grid using explicitly supplied bay counts/spacings and uniform member sections.",
            "Geometry exported in SI metric units (METRE) using IfcExtrudedAreaSolid.",
            "Concrete grade label is recorded only if explicitly supplied by the user.",
        ],
        limitations=[
            "Does not perform structural sizing, rebar detailing, MEP routing, or code compliance verification.",
            "Tagged PARAMETRIC_GENERATOR_UNVERIFIED until reviewed by qualified engineers.",
        ],
        warnings=list(parsed.get("warnings") or []),
        extra_metadata={
            "bim_model_id": str(bim_model.id),
            "artifact_id": str(artifact.id),
            "sha256": artifact.sha256,
            "original_filename": artifact.original_filename,
            "counts_by_category": parsed.get("counts_by_category") or {},
            "export_verification": summary.get("export_verification"),
        },
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="generate_concept_bim",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Generated IFC4 model with {bim_model.element_count} element(s) via {bim_model.parser_engine}.",
        ),
        model_payload={
            "bim_model_id": str(bim_model.id),
            "artifact_id": str(artifact.id),
            "sha256": artifact.sha256,
            "element_count": bim_model.element_count,
            "ifc_schema": bim_model.ifc_schema,
            "data_origin": DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED.value,
            "sync_summary": sync_summary.model_dump(),
        },
        summary_text=(
            f"Generated conceptual IFC4 model '{req.name}' with {bim_model.element_count} element(s) "
            f"on Rev {ctx.revision.rev_number} using `{bim_model.parser_engine}` "
            f"(artifact `{artifact.original_filename}`, origin=PARAMETRIC_GENERATOR_UNVERIFIED, NOT engineer-approved)."
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="bim_model",
                entity_id=bim_model.id,
                label=f"{bim_model.ifc_schema} — {req.name} ({bim_model.element_count} elements)",
            ),
            CitationItem(
                entity_type="artifact",
                entity_id=artifact.id,
                label=artifact.original_filename,
            ),
        ],
        assumptions=card.assumptions,
    )


def _exec_run_beam_2d_check(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    if ctx.actor_role not in _BEAM_ROLES:
        allowed = sorted(r.value for r in _BEAM_ROLES)
        msg = f"Role '{ctx.actor_role.value}' is not authorized to run structural beam checks (allowed: {allowed})."
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_beam_2d_check",
                arguments=args,
                status="FORBIDDEN",
                error_code="FORBIDDEN_ROLE",
                error_message=msg,
                summary="RBAC denied structural beam check.",
            ),
            model_payload={"error_code": "FORBIDDEN_ROLE", "message": msg},
            summary_text=msg,
        )

    missing = _missing_beam_inputs(args)
    if missing:
        names = ", ".join(m.name for m in missing)
        msg = (
            f"Missing required 2D beam check inputs ({names}). "
            "CivilAI never invents span, load, units, or support conditions. "
            "Please supply these explicit values."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_beam_2d_check",
                arguments=args,
                status="MISSING_INPUTS",
                error_code="MISSING_REQUIRED_INPUTS",
                error_message=msg,
                summary=f"Missing {len(missing)} required beam check input(s).",
                missing_inputs=missing,
            ),
            model_payload={"missing_inputs": [m.model_dump() for m in missing]},
            summary_text=msg,
            missing_inputs=missing,
        )

    try:
        req = Beam2DCheckRequest.model_validate(args)
    except ValidationError as exc:
        err_msg = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors())
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_beam_2d_check",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="INVALID_BEAM_INPUTS",
                error_message=err_msg,
                summary="Invalid 2D beam check inputs rejected.",
            ),
            model_payload={"error_code": "INVALID_BEAM_INPUTS", "message": err_msg},
            summary_text=f"2D beam check rejected — invalid inputs: {err_msg}",
        )

    try:
        envelope = check_determinate_beam_2d(
            project_id=ctx.project_id,
            revision_id=ctx.revision.id,
            payload=req,
            executed_by=ctx.actor.id,
        )
    except (UnitValidationError, ValueError) as exc:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_beam_2d_check",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="UNIT_VALIDATION_ERROR",
                error_message=str(exc),
                summary="Pint unit validation rejected input.",
            ),
            model_payload={"error_code": "UNIT_VALIDATION_ERROR", "message": str(exc)},
            summary_text=f"2D beam check failed unit validation: {exc}",
        )
    except EquilibriumCheckError as exc:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_beam_2d_check",
                arguments=args,
                status="ERROR",
                error_code="VERIFICATION_FAILED",
                error_message=str(exc),
                summary="Static equilibrium check failed.",
            ),
            model_payload={"error_code": "VERIFICATION_FAILED", "message": str(exc)},
            summary_text=f"2D beam check failed internal equilibrium verification: {exc}",
        )

    _persist_calc_run_with_audit(ctx, envelope, action="structural.beam_2d_checked")
    card = _envelope_to_card(envelope)
    key_outputs = ", ".join(
        f"{k}={v.value} {v.unit or ''}".strip() for k, v in envelope.outputs.items()
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="run_beam_2d_check",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Executed determinate 2D beam check via {envelope.software_engine}.",
        ),
        model_payload=envelope.model_dump(mode="json"),
        summary_text=(
            f"Completed deterministic 2D beam check ({req.support_type.value}) via "
            f"`{envelope.software_engine}`: {key_outputs}. "
            f"Status: ENGINEER_REVIEW_REQUIRED (safety-critical, NOT approved by an engineer)."
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="calc_run",
                entity_id=envelope.calc_run_id,
                label=f"structural:{envelope.method_name} [ENGINEER_REVIEW_REQUIRED]",
            )
        ],
        assumptions=list(envelope.assumptions),
    )


def _exec_run_tributary_load_check(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    if ctx.actor_role not in _TRIB_ROLES:
        allowed = sorted(r.value for r in _TRIB_ROLES)
        msg = f"Role '{ctx.actor_role.value}' is not authorized to compile tributary gravity loads (allowed: {allowed})."
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_tributary_load_check",
                arguments=args,
                status="FORBIDDEN",
                error_code="FORBIDDEN_ROLE",
                error_message=msg,
                summary="RBAC denied tributary load compilation.",
            ),
            model_payload={"error_code": "FORBIDDEN_ROLE", "message": msg},
            summary_text=msg,
        )

    missing = _missing_tributary_inputs(args)
    if missing:
        names = ", ".join(m.name for m in missing)
        msg = (
            f"Missing required tributary load inputs ({names}). "
            "CivilAI never invents dead loads, live loads, SDL, or tributary widths. "
            "Please supply these explicit values with units."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_tributary_load_check",
                arguments=args,
                status="MISSING_INPUTS",
                error_code="MISSING_REQUIRED_INPUTS",
                error_message=msg,
                summary=f"Missing {len(missing)} required tributary load input(s).",
                missing_inputs=missing,
            ),
            model_payload={"missing_inputs": [m.model_dump() for m in missing]},
            summary_text=msg,
            missing_inputs=missing,
        )

    try:
        req = TributaryLoadRequest.model_validate(args)
    except ValidationError as exc:
        err_msg = "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors())
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_tributary_load_check",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="INVALID_LOAD_INPUTS",
                error_message=err_msg,
                summary="Invalid tributary load inputs rejected.",
            ),
            model_payload={"error_code": "INVALID_LOAD_INPUTS", "message": err_msg},
            summary_text=f"Tributary load compilation rejected — invalid inputs: {err_msg}",
        )

    try:
        envelope = compile_tributary_gravity_loads(
            project_id=ctx.project_id,
            revision_id=ctx.revision.id,
            payload=req,
            executed_by=ctx.actor.id,
        )
    except (UnitValidationError, ValueError) as exc:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="run_tributary_load_check",
                arguments=args,
                status="VALIDATION_ERROR",
                error_code="UNIT_VALIDATION_ERROR",
                error_message=str(exc),
                summary="Pint unit validation rejected load input.",
            ),
            model_payload={"error_code": "UNIT_VALIDATION_ERROR", "message": str(exc)},
            summary_text=f"Tributary load compilation failed unit validation: {exc}",
        )

    _persist_calc_run_with_audit(ctx, envelope, action="structural.tributary_loads_compiled")
    card = _envelope_to_card(envelope)
    key_outputs = ", ".join(
        f"{k}={v.value} {v.unit or ''}".strip() for k, v in envelope.outputs.items()
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="run_tributary_load_check",
            arguments=args,
            status="SUCCEEDED",
            summary=f"Compiled tributary gravity loads via {envelope.software_engine}.",
        ),
        model_payload=envelope.model_dump(mode="json"),
        summary_text=(
            f"Compiled unfactored tributary gravity line loads via `{envelope.software_engine}`: "
            f"{key_outputs}. Status: ENGINEER_REVIEW_REQUIRED (safety-critical, NOT approved by an engineer)."
        ),
        calculation_cards=[card],
        citations=[
            CitationItem(
                entity_type="calc_run",
                entity_id=envelope.calc_run_id,
                label=f"structural:{envelope.method_name} [ENGINEER_REVIEW_REQUIRED]",
            )
        ],
        assumptions=list(envelope.assumptions),
    )


_UNAVAILABLE_SERVICES: dict[str, tuple[str, str]] = {
    "opensees_fea": (
        "OpenSeesPy 3D FEA Worker",
        "UNAVAILABLE (HTTP 501 INTEGRATION_NOT_CONFIGURED): OpenSeesPy requires an isolated "
        "Python 3.12 worker on Windows (openseespywin binds to python312.dll). CivilAI refuses "
        "to fabricate 3D nonlinear/dynamic FEA results.",
    ),
    "code_design": (
        "Structural Code Capacity Design (IS/ACI/AISC/Eurocode)",
        "UNAVAILABLE (HTTP 501 INTEGRATION_NOT_CONFIGURED): Automated concrete/steel/foundation "
        "code capacity checks require a licensed engineer-verified code module.",
    ),
    "photogrammetry_reconstruction": (
        "Photogrammetry 3D Reconstruction (COLMAP/ODM)",
        "UNAVAILABLE (HTTP 501 INTEGRATION_NOT_CONFIGURED): External GPU worker for SfM "
        "reconstruction is not configured in this environment.",
    ),
    "external_hazards": (
        "External Seismic/Flood/Geotechnical Hazard APIs",
        "UNAVAILABLE (HTTP 501 INTEGRATION_NOT_CONFIGURED): No live external hazard, borehole, "
        "or cadastral data provider is configured. Supply verified site data manually.",
    ),
}


def _exec_check_unavailable_service(
    ctx: ToolExecutionContext, args: dict[str, Any]
) -> ToolExecutionOutcome:
    key = str(args.get("service_key") or "opensees_fea")
    label, detail = _UNAVAILABLE_SERVICES.get(
        key,
        (
            key,
            f"UNAVAILABLE (HTTP 501 INTEGRATION_NOT_CONFIGURED): Service '{key}' is not configured.",
        ),
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="check_unavailable_service",
            arguments={"service_key": key},
            status="UNAVAILABLE",
            error_code="INTEGRATION_NOT_CONFIGURED",
            error_message=detail,
            summary=f"{label} is not configured (HTTP 501).",
        ),
        model_payload={
            "status_code": 501,
            "error_code": "INTEGRATION_NOT_CONFIGURED",
            "service": key,
            "message": detail,
        },
        summary_text=detail,
    )


def _exec_lookup_is_standard(
    ctx: ToolExecutionContext,
    args: dict[str, Any],
) -> ToolExecutionOutcome:
    from app.modules.standards.registry import BIS_COPYRIGHT_NOTICE, search_standards

    query = str(args.get("query") or "").strip()
    module = str(args.get("module")).strip() if args.get("module") else None
    matches = search_standards(query=query, module=module)
    if not matches and query:
        # Broaden search by matching individual IS code numbers or core tokens
        for token in re.findall(r"\b(?:is|sp)\s*\d+\b|\b\d{3,4}\b|nbc|nbcs|seismic|shear|flexure|column|wind|dead|live|concrete|steel|soil|pile|footing|setback", query, re.IGNORECASE):
            found = search_standards(query=token, module=module)
            for item in found:
                if item not in matches:
                    matches.append(item)

    if not matches:
        msg = (
            f"No matching Indian Standard found in CivilAI's verified registry for '{query}'. "
            "Do NOT assume or invent an IS code, edition, clause, or safety factor. "
            "Check official BIS catalogue (https://www.bis.gov.in)."
        )
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name="lookup_is_standard",
                arguments={"query": query, "module": module},
                status="EXECUTED",
                summary=f"0 BIS registry matches for '{query}'.",
            ),
            model_payload={"query": query, "match_count": 0, "matches": [], "disclaimer": BIS_COPYRIGHT_NOTICE},
            summary_text=msg,
        )

    lines: list[str] = [f"Found {len(matches)} Indian Standard record(s) in CivilAI's BIS registry:"]
    for entry in matches[:5]:
        status_tag = f"[{entry.status.value} | {entry.verification_status.value}]"
        lines.append(f"\n- **{entry.code_number}** — {entry.title} {status_tag}")
        lines.append(f"  - Revision: {entry.revision_label} (Verified: {entry.verified_date})")
        if entry.amendments:
            lines.append(f"  - Amendments: {'; '.join(entry.amendments)}")
        if entry.superseded_or_transition_note:
            lines.append(f"  - **Notice:** {entry.superseded_or_transition_note}")
        lines.append(f"  - Engine status: `{entry.engine_implementation_status}`")
        if entry.clauses:
            lines.append("  - Verified/referenced clauses:")
            for cl in entry.clauses[:4]:
                impl = "Engine implemented" if cl.implemented_in_engine else "Reference only / NOT automated"
                lines.append(f"    - **{cl.clause_ref}** ({cl.title}): {cl.formula_summary or cl.applicability} [{impl}]")
    lines.append(
        "\n**Epistemic note:** Items tagged `VERIFIED_EDITION_AND_CLAUSE` reflect verified references; "
        "items tagged `EDITION_VERIFIED_CLAUSE_PENDING` require verification against official BIS PDFs "
        "before design use. This lookup does NOT certify code compliance."
    )
    return ToolExecutionOutcome(
        trace=ToolCallTrace(
            tool_name="lookup_is_standard",
            arguments={"query": query, "module": module},
            status="EXECUTED",
            summary=f"Returned {len(matches)} BIS registry entry/entries for '{query}'.",
        ),
        model_payload={
            "query": query,
            "match_count": len(matches),
            "matches": [m.model_dump(mode="json") for m in matches[:5]],
            "disclaimer": BIS_COPYRIGHT_NOTICE,
        },
        summary_text="\n".join(lines),
    )


_TOOL_EXECUTORS = {
    "get_project_info": _exec_get_project_info,
    "get_calculation_status": _exec_get_calculation_status,
    "get_calc_run_detail": _exec_get_calc_run_detail,
    "get_qto_summary": _exec_get_qto_summary,
    "extract_quantities": _exec_extract_quantities,
    "generate_concept_bim": _exec_generate_concept_bim,
    "run_beam_2d_check": _exec_run_beam_2d_check,
    "run_tributary_load_check": _exec_run_tributary_load_check,
    "lookup_is_standard": _exec_lookup_is_standard,
    "check_unavailable_service": _exec_check_unavailable_service,
}


def execute_tool(
    tool_name: str,
    arguments: dict[str, Any] | None,
    ctx: ToolExecutionContext,
) -> ToolExecutionOutcome:
    """Dispatch a single tool call to its real deterministic CivilAI backend executor."""
    started = time.perf_counter()
    clean_args = dict(arguments or {})
    executor = _TOOL_EXECUTORS.get(tool_name)
    if executor is None:
        return ToolExecutionOutcome(
            trace=ToolCallTrace(
                tool_name=tool_name,
                arguments=clean_args,
                status="ERROR",
                error_code="UNKNOWN_TOOL",
                error_message=f"Tool '{tool_name}' is not registered in CivilAI Assistant.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                summary=f"Rejected unregistered tool '{tool_name}'.",
            ),
            model_payload={"error_code": "UNKNOWN_TOOL", "tool_name": tool_name},
            summary_text=f"Tool '{tool_name}' is not available in CivilAI Assistant.",
        )

    outcome = executor(ctx, clean_args)
    outcome.trace.duration_ms = round((time.perf_counter() - started) * 1000, 2)
    return outcome
