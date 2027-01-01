"""Live PostgreSQL integration tests for Cross-Module Coordination & Revision Management.

Proves end-to-end:
- Globally unique project_id & persistent element_id across revisions
- Model & element revision tracking + change history
- Real links: QTO->Element, Cost->QTO, Structural Calc->Revision+Element, Schedule->Element
- Automatic downstream impact flagging when a BIM column/beam changes or an element is removed
- NO silent recalculation or silent approval; old results & approvals stay tied to original revision
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import ifcopenshell
import pytest
from fastapi.testclient import TestClient

from app.core.db import SessionLocal, probe_database
from app.main import app
from app.modules.projects.models import ProjectMember
from app.modules.qto_cost.models import CostEstimate, QtoSnapshot
from app.modules.schedule_4d.models import ScheduleTaskElement, ScheduleVersion
from app.modules.validation.models import ApprovalRecord, CalcRun
from app.shared.enums import UserRole

client = TestClient(app)

pytestmark = pytest.mark.skipif(
    probe_database().get("status") != "CONNECTED",
    reason="Live PostgreSQL + PostGIS instance required",
)


def _register(email: str, role: str, name: str) -> tuple[str, dict[str, str], str]:
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword!123", "global_role": role},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    return data["access_token"], {"Authorization": f"Bearer {data['access_token']}"}, data["user"]["id"]


def _mutate_ifc_modify_column_and_remove_beam(ifc_bytes: bytes, mod_col_gid: str, rem_beam_gid: str) -> bytes:
    """Use real IfcOpenShell to modify one column's cross-section/name and remove one beam."""
    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tf_in:
        tf_in.write(ifc_bytes)
        in_path = Path(tf_in.name)
    out_path = in_path.with_name(f"mod_{in_path.name}")
    try:
        model = ifcopenshell.open(str(in_path))
        col = model.by_guid(mod_col_gid)
        assert col is not None
        col.Name = f"{col.Name}-RESIZED"
        # Update IfcQuantityVolume inside column Qto pset to simulate geometry/quantity change
        for rel in getattr(col, "IsDefinedBy", []):
            pdef = getattr(rel, "RelatingPropertyDefinition", None)
            if pdef and pdef.is_a("IfcElementQuantity"):
                for q in pdef.Quantities or []:
                    if q.is_a("IfcQuantityVolume"):
                        q.VolumeValue = float(q.VolumeValue) * 1.5

        beam = model.by_guid(rem_beam_gid)
        assert beam is not None
        model.remove(beam)

        model.write(str(out_path))
        return out_path.read_bytes()
    finally:
        in_path.unlink(missing_ok=True)
        out_path.unlink(missing_ok=True)


def test_cross_module_revision_impact_and_historical_preservation() -> None:
    suffix = uuid.uuid4().hex[:8]
    _, owner_hdr, _ = _register(f"coord-own-{suffix}@civilai.dev", "OWNER", "Coord Owner")
    _, eng_hdr, eng_id = _register(f"coord-eng-{suffix}@civilai.dev", "ENGINEER", "Coord Engineer")

    # 1. Create commercial building project (Rev 1 auto-created)
    proj = client.post(
        "/api/v1/projects",
        headers=owner_hdr,
        json={
            "project_code": f"CIV-CRD-{suffix.upper()}",
            "name": "Coordination Commercial Pilot",
            "default_currency": "USD",
            "is_synthetic_demo": True,
        },
    )
    assert proj.status_code == 201, proj.text
    pid = proj.json()["id"]
    rev1_id = proj.json()["active_revision_id"]

    # Attach engineer member for approval gate
    with SessionLocal() as db:
        db.add(ProjectMember(project_id=uuid.UUID(pid), user_id=uuid.UUID(eng_id), role=UserRole.ENGINEER))
        db.commit()

    # 2. Generate Rev 1 conceptual IFC4 (2x2 bays, 2 storeys => 44 elements)
    gen = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/generate-concept",
        headers=owner_hdr,
        json={
            "name": "Coord Pilot Frame",
            "footprint_width_m": 12.0,
            "footprint_length_m": 8.0,
            "bays_x": 2,
            "bays_y": 2,
            "storey_count": 2,
            "storey_height_m": 3.5,
            "column_width_m": 0.4,
            "column_depth_m": 0.4,
            "beam_width_m": 0.3,
            "beam_depth_m": 0.5,
            "slab_thickness_m": 0.2,
            "concrete_grade_label": "M30",
        },
    )
    assert gen.status_code == 201, gen.text
    rev1_ifc = client.get(f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/artifact", headers=owner_hdr).content

    elems_r1 = client.get(f"/api/v1/projects/{pid}/revisions/{rev1_id}/elements?limit=200", headers=owner_hdr).json()
    assert len(elems_r1) == 44
    col_r1 = next(e for e in elems_r1 if e["category"] == "COLUMN")
    beams_r1 = [e for e in elems_r1 if e["category"] == "BEAM"]
    linked_beam = beams_r1[0]
    removed_beam = beams_r1[1]

    # 3. Extract QTO for Rev 1 (linked to element_ids)
    qto = client.post(f"/api/v1/projects/{pid}/revisions/{rev1_id}/qto/extract", headers=owner_hdr)
    assert qto.status_code in (200, 201), qto.text
    snap_id = uuid.UUID(qto.json()["snapshot_id"])

    # 4. Create cost catalog & indicative cost estimate for Rev 1 (linked to qto_lines)
    cat = client.post(
        f"/api/v1/projects/{pid}/cost-catalogs",
        headers=owner_hdr,
        json={
            "name": f"Catalog-{suffix}",
            "currency": "USD",
            "source_reference": "Synthetic test catalog",
            "effective_date": str(date.today()),
            "items": [
                {
                    "cost_code": "COL-VOL",
                    "description": "Column concrete volume",
                    "category": "COLUMN",
                    "metric_name": "volume",
                    "unit": "m^3",
                    "unit_rate": 150.0,
                }
            ],
        },
    )
    assert cat.status_code == 201, cat.text
    est = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/cost-estimates",
        headers=owner_hdr,
        json={"catalog_id": cat.json()["id"], "snapshot_id": str(snap_id)},
    )
    assert est.status_code in (200, 201), est.text
    est_id = uuid.UUID(est.json()["estimate_id"])
    orig_cost_total = Decimal(str(est.json()["total_priced_amount"]))

    # 5. Run structural 2D beam check linked to linked_beam element_id & approve as ENGINEER on Rev 1
    beam_calc = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/checks/beam-2d",
        headers=eng_hdr,
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "kN/m",
            "linked_element_ids": [linked_beam["element_id"]],
        },
    )
    assert beam_calc.status_code == 200, beam_calc.text
    calc_id = uuid.UUID(beam_calc.json()["calc_run_id"])
    inputs_hash = beam_calc.json()["inputs_hash"]

    appr = client.post(
        f"/api/v1/projects/{pid}/calc-runs/{calc_id}/decisions",
        headers=eng_hdr,
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": inputs_hash,
            "rationale": "Rev 1 baseline beam equilibrium reviewed and approved.",
        },
    )
    assert appr.status_code == 201, appr.text
    approval_id = uuid.UUID(appr.json()["id"])

    # 6. Create Schedule on Rev 1 and link activities to col_r1 (modified later) and removed_beam (removed later)
    sched = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/schedules",
        headers=owner_hdr,
        json={"name": "Baseline Schedule", "start_date": str(date.today())},
    )
    assert sched.status_code == 201, sched.text
    sched_id = sched.json()["id"]

    t_col = client.post(
        f"/api/v1/schedules/{sched_id}/tasks",
        headers=owner_hdr,
        json={"wbs_code": "1.1", "name": "Pour Column", "duration_days": 5},
    ).json()["id"]
    t_rem = client.post(
        f"/api/v1/schedules/{sched_id}/tasks",
        headers=owner_hdr,
        json={"wbs_code": "1.2", "name": "Pour Removed Beam", "duration_days": 4},
    ).json()["id"]

    with SessionLocal() as db:
        db.add(ScheduleTaskElement(task_id=uuid.UUID(t_col), element_id=uuid.UUID(col_r1["element_id"]), link_status="ACTIVE"))
        db.add(ScheduleTaskElement(task_id=uuid.UUID(t_rem), element_id=uuid.UUID(removed_beam["element_id"]), link_status="ACTIVE"))
        db.commit()

    # 7. Create Rev 2 and upload modified IFC (1 column modified, 1 beam removed, all other GlobalIds preserved)
    rev2 = client.post(
        f"/api/v1/projects/{pid}/revisions",
        headers=owner_hdr,
        json={"parent_revision_id": rev1_id, "label": "Rev 2 — Resize Column & Remove Beam"},
    )
    assert rev2.status_code == 201, rev2.text
    rev2_id = rev2.json()["id"]

    rev2_ifc = _mutate_ifc_modify_column_and_remove_beam(
        rev1_ifc, col_r1["ifc_global_id"], removed_beam["ifc_global_id"]
    )
    up = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev2_id}/bim/upload",
        headers=owner_hdr,
        files={"file": ("coord_rev2.ifc", rev2_ifc, "application/x-step")},
    )
    assert up.status_code == 201, up.text

    # Verify persistent element_id kept identically for modified column
    elems_r2 = client.get(f"/api/v1/projects/{pid}/revisions/{rev2_id}/elements?limit=200", headers=owner_hdr).json()
    assert len(elems_r2) == 43
    col_r2 = next(e for e in elems_r2 if e["ifc_global_id"] == col_r1["ifc_global_id"])
    assert col_r2["element_id"] == col_r1["element_id"]
    assert col_r2["change_type"] == "MODIFIED"

    # 8. Inspect Revision Impact Report (automatically generated on Rev 2 upload!)
    report_res = client.get(
        f"/api/v1/projects/{pid}/coordination/revisions/{rev2_id}/impact",
        headers=owner_hdr,
    )
    assert report_res.status_code == 200, report_res.text
    report = report_res.json()
    assert report["previous_revision"]["id"] == rev1_id
    assert report["new_revision"]["id"] == rev2_id
    assert report["modified_count"] == 1
    assert report["removed_count"] == 1
    assert report["unchanged_count"] == 42
    assert report["recalculation_status"] == "REQUIRED"
    assert report["review_status"] == "REVIEW_REQUIRED"

    affected_mods = {m["module"] for m in report["affected_modules"]}
    assert {"qto_cost", "structural", "schedule_4d"}.issubset(affected_mods)

    # 9. Prove NO silent recalculation & old results/approvals stay linked to Rev 1!
    with SessionLocal() as db:
        snap = db.get(QtoSnapshot, snap_id)
        assert snap is not None and snap.validation_status.value == "STALE_SUPERSEDED"
        assert str(snap.revision_id) == rev1_id

        est_row = db.get(CostEstimate, est_id)
        assert est_row is not None and est_row.validation_status.value == "STALE_SUPERSEDED"
        assert est_row.total_priced_amount == orig_cost_total  # NOT silently recalculated!
        assert str(est_row.revision_id) == rev1_id

        calc_row = db.get(CalcRun, calc_id)
        assert calc_row is not None and calc_row.validation_status.value == "STALE_SUPERSEDED"
        assert str(calc_row.revision_id) == rev1_id  # stays tied to Rev 1!
        assert "Rev 2" in (calc_row.stale_reason or "")

        appr_row = db.get(ApprovalRecord, approval_id)
        assert appr_row is not None
        assert appr_row.decision == "APPROVED_BY_ENGINEER"
        assert str(appr_row.revision_id) == rev1_id  # historical approval immutable!

        col_link = db.get(ScheduleTaskElement, (uuid.UUID(t_col), uuid.UUID(col_r1["element_id"])))
        rem_link = db.get(ScheduleTaskElement, (uuid.UUID(t_rem), uuid.UUID(removed_beam["element_id"])))
        assert col_link is not None and col_link.link_status == "REVIEW_REQUIRED"
        assert rem_link is not None and rem_link.link_status == "ORPHANED_BY_REVISION"

        sv_row = db.get(ScheduleVersion, uuid.UUID(sched_id))
        assert sv_row is not None and sv_row.validation_status.value == "STALE_SUPERSEDED"

    # 10. Check orphaned 4D issue was created automatically
    issues = client.get(f"/api/v1/projects/{pid}/issues", headers=owner_hdr).json()
    assert any(i["category"] == "ORPHANED_4D_LINK" for i in issues)

    # 11. Check Element Traceability Dossier for modified column (element -> rev -> qto -> cost -> sched -> history)
    trace = client.get(
        f"/api/v1/projects/{pid}/coordination/elements/{col_r1['element_id']}/traceability",
        headers=owner_hdr,
    )
    assert trace.status_code == 200, trace.text
    tdata = trace.json()
    assert len(tdata["revisions"]) == 2
    assert len(tdata["change_history"]) == 1
    assert len(tdata["quantity_links"]) >= 1
    assert len(tdata["cost_links"]) >= 1
    assert len(tdata["schedule_links"]) == 1

    # 12. Check notifications + acknowledgement does NOT re-approve calc
    notifs = client.get(
        f"/api/v1/projects/{pid}/coordination/notifications?unread_only=true",
        headers=owner_hdr,
    ).json()
    assert len(notifs) >= 4
    first_notif_id = notifs[0]["id"]
    ack = client.patch(
        f"/api/v1/projects/{pid}/coordination/impacts/{first_notif_id}",
        headers=owner_hdr,
        json={"review_status": "ACKNOWLEDGED", "acknowledgement_note": "Noted — queued for engineer rerun."},
    )
    assert ack.status_code == 200
    assert ack.json()["is_read"] is True
    assert ack.json()["review_status"] == "ACKNOWLEDGED"

    # Structural calc stays STALE_SUPERSEDED even after acknowledging notification
    with SessionLocal() as db:
        assert db.get(CalcRun, calc_id).validation_status.value == "STALE_SUPERSEDED"
