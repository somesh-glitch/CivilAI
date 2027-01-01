"""Cross-module coordination, element change history, and impact propagation engine.

CRITICAL SAFETY CONTRACT:
- Never silently recalculates downstream quantities, costs, schedules, or structural analyses.
- Never modifies or carries over ApprovalRecord decisions from an older revision.
- Marks affected downstream records STALE_SUPERSEDED / REVIEW_REQUIRED / ORPHANED_BY_REVISION
  while keeping every historical result linked to its original model revision.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.coordination.models import (
    ChangeImpactRecord,
    ElementChangeEvent,
    Issue,
    IssueElement,
)
from app.modules.coordination.schemas import (
    AffectedModuleSummary,
    ChangeImpactRecordResponse,
    ElementChangeEventResponse,
    ElementTraceabilityResponse,
    RevisionBrief,
    RevisionImpactReportResponse,
)
from app.modules.projects.models import (
    AuditEvent,
    Element,
    ElementExternalRef,
    ElementVersion,
    ProjectRevision,
    User,
)
from app.modules.qto_cost.models import (
    CostEstimate,
    CostEstimateLine,
    QtoLine,
    QtoSnapshot,
)
from app.modules.schedule_4d.models import (
    ScheduleTask,
    ScheduleTaskElement,
    ScheduleVersion,
)
from app.modules.validation.models import ApprovalRecord, CalcRun, CalcRunElement
from app.shared.enums import (
    ElementChangeType,
    IssueSeverity,
    IssueStatus,
    ModuleName,
    UserRole,
    ValidationStatus,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _rev_brief(rev: ProjectRevision) -> RevisionBrief:
    return RevisionBrief(
        id=rev.id,
        rev_number=rev.rev_number,
        label=rev.label,
        status=rev.status.value,
        parent_revision_id=rev.parent_revision_id,
        created_at=rev.created_at,
    )


def _bbox_dict(ev: ElementVersion | None) -> dict[str, Any] | None:
    if ev is None or (ev.bbox_min_json is None and ev.bbox_max_json is None):
        return None
    return {"min": ev.bbox_min_json, "max": ev.bbox_max_json}


def _to_change_event_response(ev: ElementChangeEvent) -> ElementChangeEventResponse:
    return ElementChangeEventResponse(
        id=ev.id,
        project_id=ev.project_id,
        previous_revision_id=ev.previous_revision_id,
        new_revision_id=ev.new_revision_id,
        element_id=ev.element_id,
        ifc_global_id=ev.ifc_global_id,
        ifc_class=ev.ifc_class,
        category=ev.category,
        element_name=ev.element_name,
        storey_name=ev.storey_name,
        change_type=ev.change_type,
        geometry_changed=ev.geometry_changed,
        properties_changed=ev.properties_changed,
        changed_fields=list(ev.changed_fields_json or []),
        previous_bbox=ev.previous_bbox_json,
        new_bbox=ev.new_bbox_json,
        created_at=ev.created_at,
    )


def _to_impact_response(
    rec: ChangeImpactRecord,
    rev_numbers: dict[uuid.UUID, int],
) -> ChangeImpactRecordResponse:
    return ChangeImpactRecordResponse(
        id=rec.id,
        project_id=rec.project_id,
        previous_revision_id=rec.previous_revision_id,
        new_revision_id=rec.new_revision_id,
        previous_rev_number=rev_numbers.get(rec.previous_revision_id),
        new_rev_number=rev_numbers.get(rec.new_revision_id),
        element_id=rec.element_id,
        affected_module=rec.affected_module,
        affected_entity_type=rec.affected_entity_type,
        affected_entity_id=rec.affected_entity_id,
        reason_code=rec.reason_code,
        reason_message=rec.reason_message,
        recalculation_status=rec.recalculation_status,
        review_status=rec.review_status,
        is_read=rec.is_read,
        acknowledged_by=rec.acknowledged_by,
        acknowledged_at=rec.acknowledged_at,
        acknowledgement_note=rec.acknowledgement_note,
        created_at=rec.created_at,
    )


def _detect_changed_fields(prev: ElementVersion, curr: ElementVersion) -> tuple[bool, bool, list[str]]:
    changed: list[str] = []
    geom_changed = (
        prev.geometry_hash != curr.geometry_hash
        or prev.bbox_min_json != curr.bbox_min_json
        or prev.bbox_max_json != curr.bbox_max_json
    )
    if geom_changed:
        changed.append("geometry")

    props_changed = False
    if prev.name != curr.name:
        changed.append("name")
        props_changed = True
    if prev.storey_name != curr.storey_name:
        changed.append("storey_name")
        props_changed = True
    if prev.material_name != curr.material_name:
        changed.append("material_name")
        props_changed = True
    if prev.qto_json != curr.qto_json:
        changed.append("qto_json")
        props_changed = True
    if prev.properties_json != curr.properties_json or prev.properties_hash != curr.properties_hash:
        changed.append("properties_json")
        props_changed = True
    return geom_changed, props_changed, changed


def _upsert_impact(
    db: Session,
    *,
    project_id: uuid.UUID,
    previous_revision_id: uuid.UUID,
    new_revision_id: uuid.UUID,
    element_id: uuid.UUID | None,
    affected_module: ModuleName,
    affected_entity_type: str,
    affected_entity_id: uuid.UUID,
    reason_code: str,
    reason_message: str,
    recalculation_status: str = "REQUIRED",
    review_status: str = "REVIEW_REQUIRED",
) -> ChangeImpactRecord:
    existing = db.scalar(
        select(ChangeImpactRecord).where(
            ChangeImpactRecord.new_revision_id == new_revision_id,
            ChangeImpactRecord.affected_module == affected_module,
            ChangeImpactRecord.affected_entity_type == affected_entity_type,
            ChangeImpactRecord.affected_entity_id == affected_entity_id,
            ChangeImpactRecord.reason_code == reason_code,
        )
    )
    if existing is not None:
        return existing

    rec = ChangeImpactRecord(
        id=new_uuid7(),
        project_id=project_id,
        previous_revision_id=previous_revision_id,
        new_revision_id=new_revision_id,
        element_id=element_id,
        affected_module=affected_module,
        affected_entity_type=affected_entity_type,
        affected_entity_id=affected_entity_id,
        reason_code=reason_code,
        reason_message=reason_message,
        recalculation_status=recalculation_status,
        review_status=review_status,
        is_read=False,
    )
    db.add(rec)
    return rec


def analyze_and_record_revision_impact(
    db: Session,
    *,
    project_id: uuid.UUID,
    new_revision_id: uuid.UUID,
    previous_revision_id: uuid.UUID | None = None,
    actor: User | None = None,
    correlation_id: uuid.UUID | None = None,
) -> RevisionImpactReportResponse:
    """Compare two revisions, persist element change history, and flag affected downstream records.

    Does NOT recalculate or approve any output. All old results remain linked to their
    original revision_id.
    """
    new_rev = db.get(ProjectRevision, new_revision_id)
    if new_rev is None or new_rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="New revision not found in this project.",
        )

    prev_rev_id = previous_revision_id or new_rev.parent_revision_id
    if prev_rev_id is None:
        # First baseline revision — no predecessor to diff against
        return get_revision_impact_report(db, project_id=project_id, new_revision_id=new_revision_id)

    prev_rev = db.get(ProjectRevision, prev_rev_id)
    if prev_rev is None or prev_rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Previous revision not found in this project.",
        )
    if prev_rev.id == new_rev.id:
        raise CivilAIError(
            status_code=400,
            error_code="SAME_REVISION",
            message="previous_revision_id and new_revision_id must be different revisions.",
        )

    elements_map = {
        el.id: el for el in db.scalars(select(Element).where(Element.project_id == project_id)).all()
    }
    ext_map = {
        ref.element_id: ref.external_key
        for ref in db.scalars(
            select(ElementExternalRef).where(
                ElementExternalRef.project_id == project_id,
                ElementExternalRef.system == "IFC_GLOBAL_ID",
            )
        ).all()
    }
    prev_vers = {
        ev.element_id: ev
        for ev in db.scalars(select(ElementVersion).where(ElementVersion.revision_id == prev_rev.id)).all()
    }
    new_vers = {
        ev.element_id: ev
        for ev in db.scalars(select(ElementVersion).where(ElementVersion.revision_id == new_rev.id)).all()
    }

    existing_events = {
        ev.element_id: ev
        for ev in db.scalars(
            select(ElementChangeEvent).where(
                ElementChangeEvent.previous_revision_id == prev_rev.id,
                ElementChangeEvent.new_revision_id == new_rev.id,
            )
        ).all()
    }

    added_ids: set[uuid.UUID] = set()
    modified_ids: set[uuid.UUID] = set()
    removed_ids: set[uuid.UUID] = set()
    geom_changed_ids: set[uuid.UUID] = set()
    unchanged_count = 0

    for eid in sorted(set(prev_vers) | set(new_vers), key=str):
        el = elements_map.get(eid)
        if el is None:
            continue
        pv = prev_vers.get(eid)
        nv = new_vers.get(eid)

        if pv is None and nv is not None:
            ctype = ElementChangeType.ADDED
            geom_ch, prop_ch, fields = True, True, ["added_element"]
            added_ids.add(eid)
            geom_changed_ids.add(eid)
            ref_ev = nv
        elif pv is not None and nv is None:
            ctype = ElementChangeType.REMOVED
            geom_ch, prop_ch, fields = True, True, ["removed_element"]
            removed_ids.add(eid)
            geom_changed_ids.add(eid)
            ref_ev = pv
        elif pv is not None and nv is not None:
            geom_ch, prop_ch, fields = _detect_changed_fields(pv, nv)
            if geom_ch or prop_ch:
                ctype = ElementChangeType.MODIFIED
                modified_ids.add(eid)
                if geom_ch:
                    geom_changed_ids.add(eid)
            else:
                unchanged_count += 1
                continue
            ref_ev = nv
        else:
            continue

        if eid in existing_events:
            ev_rec = existing_events[eid]
            ev_rec.change_type = ctype
            ev_rec.geometry_changed = geom_ch
            ev_rec.properties_changed = prop_ch
            ev_rec.changed_fields_json = fields
            ev_rec.previous_bbox_json = _bbox_dict(pv)
            ev_rec.new_bbox_json = _bbox_dict(nv)
        else:
            db.add(
                ElementChangeEvent(
                    id=new_uuid7(),
                    project_id=project_id,
                    previous_revision_id=prev_rev.id,
                    new_revision_id=new_rev.id,
                    element_id=eid,
                    ifc_global_id=ext_map.get(eid),
                    ifc_class=el.ifc_class,
                    category=el.category,
                    element_name=ref_ev.name,
                    storey_name=ref_ev.storey_name,
                    change_type=ctype,
                    geometry_changed=geom_ch,
                    properties_changed=prop_ch,
                    changed_fields_json=fields,
                    previous_bbox_json=_bbox_dict(pv),
                    new_bbox_json=_bbox_dict(nv),
                )
            )

    all_changed_ids = added_ids | modified_ids | removed_ids
    stale_reason = (
        f"Superseded by Rev {new_rev.rev_number} ({new_rev.label}): "
        f"{len(added_ids)} added, {len(modified_ids)} modified, {len(removed_ids)} removed elements. "
        "Re-run and review required."
    )

    if all_changed_ids:
        # 1. Quantity-to-element links -> mark affected QtoSnapshots STALE_SUPERSEDED
        prev_snapshots = db.scalars(
            select(QtoSnapshot).where(
                QtoSnapshot.project_id == project_id,
                QtoSnapshot.revision_id == prev_rev.id,
            )
        ).all()
        affected_snapshot_ids: set[uuid.UUID] = set()
        for snap in prev_snapshots:
            linked_qto_elems = set(
                db.scalars(select(QtoLine.element_id).where(QtoLine.snapshot_id == snap.id)).all()
            )
            hit_elems = linked_qto_elems & (modified_ids | removed_ids)
            if hit_elems or added_ids:
                snap.validation_status = ValidationStatus.STALE_SUPERSEDED
                affected_snapshot_ids.add(snap.id)
                rep_elem = next(iter(sorted(hit_elems, key=str)), None)
                sample_cat = (
                    elements_map[rep_elem].category if rep_elem and rep_elem in elements_map else "MODEL"
                )
                reason_code = (
                    "ELEMENT_GEOMETRY_CHANGED"
                    if hit_elems & geom_changed_ids
                    else ("ELEMENT_REMOVED" if hit_elems & removed_ids else "MODEL_REVISION_SUPERSEDED")
                )
                _upsert_impact(
                    db,
                    project_id=project_id,
                    previous_revision_id=prev_rev.id,
                    new_revision_id=new_rev.id,
                    element_id=rep_elem,
                    affected_module=ModuleName.QTO_COST,
                    affected_entity_type="qto_snapshot",
                    affected_entity_id=snap.id,
                    reason_code=reason_code,
                    reason_message=(
                        f"{sample_cat} / model elements changed between Rev {prev_rev.rev_number} and "
                        f"Rev {new_rev.rev_number} ({len(hit_elems)} linked changed, {len(added_ids)} added). "
                        "QTO snapshot marked STALE_SUPERSEDED; re-extraction required."
                    ),
                )

        # 2. Cost-to-quantity links -> mark dependent CostEstimates STALE_SUPERSEDED
        if affected_snapshot_ids:
            prev_estimates = db.scalars(
                select(CostEstimate).where(
                    CostEstimate.project_id == project_id,
                    CostEstimate.qto_snapshot_id.in_(affected_snapshot_ids),
                )
            ).all()
            for est in prev_estimates:
                est.validation_status = ValidationStatus.STALE_SUPERSEDED
                _upsert_impact(
                    db,
                    project_id=project_id,
                    previous_revision_id=prev_rev.id,
                    new_revision_id=new_rev.id,
                    element_id=None,
                    affected_module=ModuleName.QTO_COST,
                    affected_entity_type="cost_estimate",
                    affected_entity_id=est.id,
                    reason_code="QUANTITY_CHANGED_COST_STALE",
                    reason_message=(
                        f"Linked QTO snapshot for Rev {prev_rev.rev_number} was superseded by "
                        f"Rev {new_rev.rev_number}. Cost estimate NOT recalculated automatically; "
                        "re-run after updated QTO extraction."
                    ),
                )

        # 3. Structural / GIS / other CalcRuns linked to previous_revision_id
        #    Old CalcRun stays linked to prev_rev.id and ApprovalRecord stays immutable on prev_rev.id!
        prev_calcs = db.scalars(
            select(CalcRun).where(
                CalcRun.project_id == project_id,
                CalcRun.revision_id == prev_rev.id,
            )
        ).all()
        for calc in prev_calcs:
            linked_calc_elems = set(
                db.scalars(
                    select(CalcRunElement.element_id).where(CalcRunElement.calc_run_id == calc.id)
                ).all()
            )
            hit_calc_elems = linked_calc_elems & all_changed_ids
            should_flag = bool(hit_calc_elems) or calc.module in {
                ModuleName.STRUCTURAL,
                ModuleName.QTO_COST,
            }
            if not should_flag:
                continue

            calc.validation_status = ValidationStatus.STALE_SUPERSEDED
            calc.stale_reason = stale_reason
            rep_elem = next(iter(sorted(hit_calc_elems, key=str)), None)
            _upsert_impact(
                db,
                project_id=project_id,
                previous_revision_id=prev_rev.id,
                new_revision_id=new_rev.id,
                element_id=rep_elem,
                affected_module=calc.module,
                affected_entity_type="calc_run",
                affected_entity_id=calc.id,
                reason_code="STRUCTURAL_RERUN_REQUIRED"
                if calc.module == ModuleName.STRUCTURAL
                else "MODEL_REVISION_SUPERSEDED",
                reason_message=(
                    f"{calc.method_name} (Rev {prev_rev.rev_number}) is superseded by Rev {new_rev.rev_number}. "
                    "Original calculation and any prior approval remain tied to Rev "
                    f"{prev_rev.rev_number}; re-run and engineer review required."
                ),
            )

        # 4. Schedule activity-to-element links
        prev_scheds = db.scalars(
            select(ScheduleVersion).where(
                ScheduleVersion.project_id == project_id,
                ScheduleVersion.revision_id == prev_rev.id,
            )
        ).all()
        for sched in prev_scheds:
            task_rows = db.execute(
                select(ScheduleTaskElement, ScheduleTask)
                .join(ScheduleTask, ScheduleTask.id == ScheduleTaskElement.task_id)
                .where(ScheduleTask.schedule_version_id == sched.id)
            ).all()
            sched_impacted = False
            for link, task in task_rows:
                if link.element_id in removed_ids:
                    link.link_status = "ORPHANED_BY_REVISION"
                    sched_impacted = True
                    _upsert_impact(
                        db,
                        project_id=project_id,
                        previous_revision_id=prev_rev.id,
                        new_revision_id=new_rev.id,
                        element_id=link.element_id,
                        affected_module=ModuleName.SCHEDULE_4D,
                        affected_entity_type="schedule_task",
                        affected_entity_id=task.id,
                        reason_code="ORPHANED_4D_LINK",
                        reason_message=(
                            f"Activity '{task.wbs_code} {task.name}' links to element removed in "
                            f"Rev {new_rev.rev_number}. Link marked ORPHANED_BY_REVISION."
                        ),
                        recalculation_status="REQUIRED",
                    )
                    # Create coordination issue if not already present for this revision + task
                    existing_issue = db.scalar(
                        select(Issue)
                        .join(IssueElement, IssueElement.issue_id == Issue.id)
                        .where(
                            Issue.project_id == project_id,
                            Issue.revision_id == new_rev.id,
                            Issue.category == "ORPHANED_4D_LINK",
                            IssueElement.element_id == link.element_id,
                        )
                    )
                    if existing_issue is None:
                        iss = Issue(
                            id=new_uuid7(),
                            project_id=project_id,
                            revision_id=new_rev.id,
                            title=f"Orphaned 4D Link: {task.wbs_code} {task.name}",
                            description=(
                                f"Element {link.element_id} linked to schedule activity '{task.name}' "
                                f"was removed between Rev {prev_rev.rev_number} and Rev {new_rev.rev_number}."
                            ),
                            category="ORPHANED_4D_LINK",
                            severity=IssueSeverity.WARNING,
                            status=IssueStatus.OPEN,
                            assigned_role=UserRole.COORDINATOR,
                            created_by=actor.id if actor else None,
                        )
                        db.add(iss)
                        db.flush()
                        db.add(IssueElement(issue_id=iss.id, element_id=link.element_id))
                elif link.element_id in modified_ids:
                    link.link_status = "REVIEW_REQUIRED"
                    sched_impacted = True
                    _upsert_impact(
                        db,
                        project_id=project_id,
                        previous_revision_id=prev_rev.id,
                        new_revision_id=new_rev.id,
                        element_id=link.element_id,
                        affected_module=ModuleName.SCHEDULE_4D,
                        affected_entity_type="schedule_task",
                        affected_entity_id=task.id,
                        reason_code="SCHEDULE_ELEMENT_MODIFIED",
                        reason_message=(
                            f"Activity '{task.wbs_code} {task.name}' links to an element modified in "
                            f"Rev {new_rev.rev_number}. Review durations and 4D mapping."
                        ),
                    )
            if sched_impacted:
                sched.validation_status = ValidationStatus.STALE_SUPERSEDED

    db.add(
        AuditEvent(
            id=new_uuid7(),
            project_id=project_id,
            revision_id=new_rev.id,
            correlation_id=correlation_id or new_uuid7(),
            actor_user_id=actor.id if actor else None,
            actor_role=actor.global_role.value if actor else "SYSTEM",
            module=ModuleName.COORDINATION,
            action="CHANGE_IMPACT_ANALYZED",
            entity_type="project_revision",
            entity_id=new_rev.id,
            payload_json={
                "previous_revision_id": str(prev_rev.id),
                "new_revision_id": str(new_rev.id),
                "added_count": len(added_ids),
                "modified_count": len(modified_ids),
                "removed_count": len(removed_ids),
                "unchanged_count": unchanged_count,
            },
        )
    )
    db.flush()
    return get_revision_impact_report(db, project_id=project_id, new_revision_id=new_rev.id)


def get_revision_impact_report(
    db: Session,
    *,
    project_id: uuid.UUID,
    new_revision_id: uuid.UUID,
) -> RevisionImpactReportResponse:
    new_rev = db.get(ProjectRevision, new_revision_id)
    if new_rev is None or new_rev.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="REVISION_NOT_FOUND",
            message="Revision not found in this project.",
        )
    prev_rev = (
        db.get(ProjectRevision, new_rev.parent_revision_id)
        if new_rev.parent_revision_id is not None
        else None
    )

    revs = db.scalars(select(ProjectRevision).where(ProjectRevision.project_id == project_id)).all()
    rev_numbers = {r.id: r.rev_number for r in revs}

    events = db.scalars(
        select(ElementChangeEvent)
        .where(
            ElementChangeEvent.project_id == project_id,
            ElementChangeEvent.new_revision_id == new_revision_id,
        )
        .order_by(ElementChangeEvent.category, ElementChangeEvent.element_name)
    ).all()

    impacts = db.scalars(
        select(ChangeImpactRecord)
        .where(
            ChangeImpactRecord.project_id == project_id,
            ChangeImpactRecord.new_revision_id == new_revision_id,
        )
        .order_by(desc(ChangeImpactRecord.created_at))
    ).all()

    added_count = sum(1 for e in events if e.change_type == ElementChangeType.ADDED)
    modified_count = sum(1 for e in events if e.change_type == ElementChangeType.MODIFIED)
    removed_count = sum(1 for e in events if e.change_type == ElementChangeType.REMOVED)

    prev_count = (
        len(db.scalars(select(ElementVersion.id).where(ElementVersion.revision_id == prev_rev.id)).all())
        if prev_rev is not None
        else 0
    )
    unchanged_count = max(prev_count - modified_count - removed_count, 0)

    by_mod: dict[ModuleName, list[ChangeImpactRecord]] = defaultdict(list)
    for rec in impacts:
        by_mod[rec.affected_module].append(rec)

    affected_modules: list[AffectedModuleSummary] = []
    for mod, recs in sorted(by_mod.items(), key=lambda item: item[0].value):
        recalc = "REQUIRED" if any(r.recalculation_status == "REQUIRED" for r in recs) else "NOT_REQUIRED"
        review = (
            "REVIEW_REQUIRED"
            if any(r.review_status == "REVIEW_REQUIRED" for r in recs)
            else "ACKNOWLEDGED"
        )
        affected_modules.append(
            AffectedModuleSummary(
                module=mod,
                impact_count=len(recs),
                recalculation_status=recalc,
                review_status=review,
                reasons=sorted({r.reason_code for r in recs}),
            )
        )

    overall_recalc = (
        "REQUIRED" if any(r.recalculation_status == "REQUIRED" for r in impacts) else "NOT_REQUIRED"
    )
    overall_review = (
        "REVIEW_REQUIRED"
        if any(r.review_status == "REVIEW_REQUIRED" for r in impacts)
        else ("NO_IMPACTS" if not impacts else "ACKNOWLEDGED")
    )

    return RevisionImpactReportResponse(
        project_id=project_id,
        previous_revision=_rev_brief(prev_rev) if prev_rev else None,
        new_revision=_rev_brief(new_rev),
        total_changed_elements=len(events),
        added_count=added_count,
        modified_count=modified_count,
        removed_count=removed_count,
        unchanged_count=unchanged_count,
        recalculation_status=overall_recalc,
        review_status=overall_review,
        changed_elements=[_to_change_event_response(e) for e in events],
        affected_modules=affected_modules,
        impacts=[_to_impact_response(r, rev_numbers) for r in impacts],
    )


def get_element_traceability(
    db: Session,
    *,
    project_id: uuid.UUID,
    element_id: uuid.UUID,
) -> ElementTraceabilityResponse:
    el = db.get(Element, element_id)
    if el is None or el.project_id != project_id:
        raise CivilAIError(
            status_code=404,
            error_code="ELEMENT_NOT_FOUND",
            message="Element not found in this project.",
        )

    revs = {
        r.id: r
        for r in db.scalars(select(ProjectRevision).where(ProjectRevision.project_id == project_id)).all()
    }
    rev_numbers = {rid: r.rev_number for rid, r in revs.items()}

    ext_gid = db.scalar(
        select(ElementExternalRef.external_key).where(
            ElementExternalRef.project_id == project_id,
            ElementExternalRef.element_id == element_id,
            ElementExternalRef.system == "IFC_GLOBAL_ID",
        )
    )

    versions = db.scalars(
        select(ElementVersion)
        .join(ProjectRevision, ProjectRevision.id == ElementVersion.revision_id)
        .where(ElementVersion.element_id == element_id)
        .order_by(ProjectRevision.rev_number)
    ).all()

    change_events = db.scalars(
        select(ElementChangeEvent)
        .where(ElementChangeEvent.project_id == project_id, ElementChangeEvent.element_id == element_id)
        .order_by(desc(ElementChangeEvent.created_at))
    ).all()

    qto_rows = db.execute(
        select(QtoLine, QtoSnapshot)
        .join(QtoSnapshot, QtoSnapshot.id == QtoLine.snapshot_id)
        .where(QtoLine.project_id == project_id, QtoLine.element_id == element_id)
    ).all()
    qto_line_ids = [ql.id for ql, _ in qto_rows]

    cost_rows = (
        db.execute(
            select(CostEstimateLine, CostEstimate)
            .join(CostEstimate, CostEstimate.id == CostEstimateLine.estimate_id)
            .where(CostEstimateLine.qto_line_id.in_(qto_line_ids))
        ).all()
        if qto_line_ids
        else []
    )

    calc_rows = db.execute(
        select(CalcRun)
        .join(CalcRunElement, CalcRunElement.calc_run_id == CalcRun.id)
        .where(CalcRun.project_id == project_id, CalcRunElement.element_id == element_id)
        .order_by(desc(CalcRun.executed_at))
    ).all()

    sched_rows = db.execute(
        select(ScheduleTaskElement, ScheduleTask, ScheduleVersion)
        .join(ScheduleTask, ScheduleTask.id == ScheduleTaskElement.task_id)
        .join(ScheduleVersion, ScheduleVersion.id == ScheduleTask.schedule_version_id)
        .where(ScheduleVersion.project_id == project_id, ScheduleTaskElement.element_id == element_id)
    ).all()

    issue_rows = db.scalars(
        select(Issue)
        .join(IssueElement, IssueElement.issue_id == Issue.id)
        .where(Issue.project_id == project_id, IssueElement.element_id == element_id)
        .order_by(desc(Issue.created_at))
    ).all()

    impact_rows = db.scalars(
        select(ChangeImpactRecord)
        .where(ChangeImpactRecord.project_id == project_id, ChangeImpactRecord.element_id == element_id)
        .order_by(desc(ChangeImpactRecord.created_at))
    ).all()

    calc_links: list[dict[str, Any]] = []
    for c in calc_rows:
        latest_app = db.scalar(
            select(ApprovalRecord)
            .where(ApprovalRecord.calc_run_id == c.id)
            .order_by(desc(ApprovalRecord.decided_at))
            .limit(1)
        )
        calc_links.append(
            {
                "calc_run_id": str(c.id),
                "revision_id": str(c.revision_id),
                "rev_number": rev_numbers.get(c.revision_id),
                "module": c.module.value,
                "method_name": c.method_name,
                "validation_status": c.validation_status.value,
                "stale_reason": c.stale_reason,
                "original_approval": (
                    {
                        "approval_id": str(latest_app.id),
                        "decision": latest_app.decision,
                        "revision_id": str(latest_app.revision_id),
                        "decided_at": latest_app.decided_at.isoformat(),
                    }
                    if latest_app
                    else None
                ),
            }
        )

    return ElementTraceabilityResponse(
        project_id=project_id,
        element_id=element_id,
        ifc_global_id=ext_gid,
        ifc_class=el.ifc_class,
        category=el.category,
        created_in_revision_id=el.created_in_revision_id,
        revisions=[
            {
                "revision_id": str(v.revision_id),
                "rev_number": rev_numbers.get(v.revision_id),
                "change_type": v.change_type.value,
                "name": v.name,
                "storey_name": v.storey_name,
                "material_name": v.material_name,
                "bbox_min": v.bbox_min_json,
                "bbox_max": v.bbox_max_json,
                "geometry_hash": v.geometry_hash,
                "properties_hash": v.properties_hash,
            }
            for v in versions
        ],
        change_history=[_to_change_event_response(e) for e in change_events],
        quantity_links=[
            {
                "qto_line_id": str(ql.id),
                "snapshot_id": str(snap.id),
                "revision_id": str(ql.revision_id),
                "rev_number": rev_numbers.get(ql.revision_id),
                "metric_name": ql.metric_name,
                "quantity": float(ql.quantity),
                "unit": ql.unit,
                "source": ql.source.value,
                "snapshot_status": snap.validation_status.value,
            }
            for ql, snap in qto_rows
        ],
        cost_links=[
            {
                "cost_estimate_line_id": str(cel.id),
                "estimate_id": str(est.id),
                "qto_line_id": str(cel.qto_line_id),
                "revision_id": str(est.revision_id),
                "rev_number": rev_numbers.get(est.revision_id),
                "currency": est.currency,
                "pricing_status": cel.pricing_status,
                "line_total": float(cel.line_total) if cel.line_total is not None else None,
                "estimate_status": est.validation_status.value,
            }
            for cel, est in cost_rows
        ],
        calculation_links=calc_links,
        schedule_links=[
            {
                "task_id": str(task.id),
                "wbs_code": task.wbs_code,
                "task_name": task.name,
                "schedule_version_id": str(sv.id),
                "revision_id": str(sv.revision_id),
                "rev_number": rev_numbers.get(sv.revision_id),
                "link_status": link.link_status,
                "schedule_status": sv.validation_status.value,
            }
            for link, task, sv in sched_rows
        ],
        issues=[
            {
                "issue_id": str(i.id),
                "revision_id": str(i.revision_id),
                "title": i.title,
                "category": i.category,
                "severity": i.severity.value,
                "status": i.status.value,
            }
            for i in issue_rows
        ],
        impacts=[_to_impact_response(r, rev_numbers) for r in impact_rows],
    )
