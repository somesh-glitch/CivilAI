"""Live PostgreSQL + PostGIS end-to-end integration tests for the commercial-building BIM workflow."""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.validate
import pytest
from fastapi.testclient import TestClient

from app.core.db import SessionLocal, probe_database
from app.main import app
from app.modules.projects.models import ProjectMember
from app.shared.enums import UserRole

client = TestClient(app)


def _db_available() -> bool:
    return probe_database().get("status") == "CONNECTED"


pytestmark = pytest.mark.skipif(
    not _db_available(),
    reason="Live PostgreSQL + PostGIS instance is not reachable",
)


def _register_user(
    *,
    email: str,
    full_name: str,
    role: str,
    license_ref: str | None = None,
    jurisdiction: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    payload: dict[str, Any] = {
        "email": email,
        "full_name": full_name,
        "password": "E2eTestPassword!2026",
        "global_role": role,
    }
    if license_ref is not None:
        payload["license_ref"] = license_ref
    if jurisdiction is not None:
        payload["jurisdiction"] = jurisdiction

    res = client.post("/api/v1/auth/register", json=payload)
    assert res.status_code == 201, f"Failed to register {role}: {res.status_code} {res.text}"
    body = res.json()
    return body["user"], {"Authorization": f"Bearer {body['access_token']}"}


def _add_project_member_setup(
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    role: UserRole,
) -> None:
    """Test setup helper: no project_members HTTP route exists yet."""
    with SessionLocal() as db:
        db.add(
            ProjectMember(
                project_id=project_id,
                user_id=user_id,
                role=role,
            )
        )
        db.commit()


@pytest.fixture(scope="module")
def e2e_ctx() -> dict[str, Any]:
    """Shared live-DB context: OWNER, ENGINEER, project, auto-created Rev 1."""
    suffix = uuid.uuid4().hex[:8]
    project_code = f"E2E-BIM-{suffix.upper()}"

    owner_user, owner_hdr = _register_user(
        email=f"e2e-owner-{suffix}@civilai.dev",
        full_name="E2E Project Owner",
        role="OWNER",
    )
    eng_user, eng_hdr = _register_user(
        email=f"e2e-engineer-{suffix}@civilai.dev",
        full_name="E2E Licensed Engineer",
        role="ENGINEER",
        license_ref=f"PE-IND-{suffix.upper()}",
        jurisdiction="IN",
    )
    assert owner_user["global_role"] == "OWNER"
    assert eng_user["global_role"] == "ENGINEER"

    r_proj = client.post(
        "/api/v1/projects",
        headers=owner_hdr,
        json={
            "project_code": project_code,
            "name": f"E2E Commercial Tower {suffix}",
            "building_type": "COMMERCIAL_BUILDING",
            "default_currency": "USD",
            "site_crs_epsg": 32643,
            "is_synthetic_demo": True,
        },
    )
    assert r_proj.status_code == 201, r_proj.text
    proj = r_proj.json()
    assert proj["is_synthetic_demo"] is True
    assert proj["active_rev_number"] == 1
    assert proj["active_revision_id"] is not None

    # Add ENGINEER to project via SQLAlchemy SessionLocal (no project_members route yet)
    _add_project_member_setup(
        project_id=uuid.UUID(proj["id"]),
        user_id=uuid.UUID(eng_user["id"]),
        role=UserRole.ENGINEER,
    )

    return {
        "suffix": suffix,
        "owner_user": owner_user,
        "owner_hdr": owner_hdr,
        "eng_user": eng_user,
        "eng_hdr": eng_hdr,
        "pid": proj["id"],
        "rev1_id": proj["active_revision_id"],
    }


def test_e2e_01_bim_generation_persistence_and_ifc_validation(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]

    gen_payload = {
        "name": f"Commercial RC Frame {e2e_ctx['suffix']}",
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
    }
    r_gen = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/generate-concept",
        headers=owner_hdr,
        json=gen_payload,
    )
    assert r_gen.status_code in (200, 201), r_gen.text
    gen_body = r_gen.json()
    assert gen_body["data_origin"] == "PARAMETRIC_GENERATOR_UNVERIFIED"
    assert gen_body["validation_status"] == "NOT_RUN"
    assert gen_body["bim_model"]["element_count"] == 44
    assert gen_body["bim_model"]["counts_by_category"] == {
        "BEAM": 24,
        "COLUMN": 18,
        "SLAB": 2,
    }

    r_model = client.get(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/model",
        headers=owner_hdr,
    )
    assert r_model.status_code == 200, r_model.text
    model_body = r_model.json()
    assert model_body["element_count"] == 44
    assert model_body["data_origin"] == "PARAMETRIC_GENERATOR_UNVERIFIED"

    r_artifact = client.get(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/artifact",
        headers=owner_hdr,
    )
    assert r_artifact.status_code == 200, r_artifact.text
    ifc_bytes = r_artifact.content
    actual_sha256 = hashlib.sha256(ifc_bytes).hexdigest()
    assert r_artifact.headers.get("X-Content-SHA256") == actual_sha256
    assert model_body["sha256"] == actual_sha256

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        ifc_file = ifcopenshell.open(str(tmp_path))
        val_logger = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(ifc_file, val_logger)
        assert val_logger.statements == [], f"IFC validation issues found: {val_logger.statements}"
    finally:
        tmp_path.unlink(missing_ok=True)

    r_els1 = client.get(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/elements?limit=200",
        headers=owner_hdr,
    )
    assert r_els1.status_code == 200, r_els1.text
    els1 = r_els1.json()
    assert len(els1) == 44
    gid_to_eid_rev1 = {e["ifc_global_id"]: e["element_id"] for e in els1}
    assert None not in gid_to_eid_rev1
    assert len(gid_to_eid_rev1) == 44

    e2e_ctx["ifc_bytes"] = ifc_bytes
    e2e_ctx["gid_to_eid_rev1"] = gid_to_eid_rev1


def test_e2e_02_revision_preserving_sync_and_diff(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]
    ifc_bytes = e2e_ctx["ifc_bytes"]
    gid_to_eid_rev1 = e2e_ctx["gid_to_eid_rev1"]

    r_rev2 = client.post(
        f"/api/v1/projects/{pid}/revisions",
        headers=owner_hdr,
        json={
            "parent_revision_id": rev1_id,
            "label": "Rev 2 — Re-upload Unchanged IFC",
            "change_summary": "Round-trip identity preservation verification.",
        },
    )
    assert r_rev2.status_code == 201, r_rev2.text
    rev2 = r_rev2.json()
    rev2_id = rev2["id"]
    assert rev2["rev_number"] == 2
    assert rev2["parent_revision_id"] == rev1_id

    r_upload = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev2_id}/bim/upload",
        headers=owner_hdr,
        files={"file": ("rev1_roundtrip.ifc", ifc_bytes, "application/x-step")},
    )
    assert r_upload.status_code == 201, r_upload.text
    sync = r_upload.json()["sync_summary"]
    assert sync["unchanged_count"] == 44, sync
    assert sync["added_count"] == 0, sync
    assert sync["modified_count"] == 0, sync
    assert sync["removed_count"] == 0, sync

    r_els2 = client.get(
        f"/api/v1/projects/{pid}/revisions/{rev2_id}/elements?limit=200",
        headers=owner_hdr,
    )
    assert r_els2.status_code == 200, r_els2.text
    els2 = r_els2.json()
    assert len(els2) == 44
    gid_to_eid_rev2 = {e["ifc_global_id"]: e["element_id"] for e in els2}
    assert gid_to_eid_rev2 == gid_to_eid_rev1

    r_diff = client.get(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/diff/{rev2_id}",
        headers=owner_hdr,
    )
    assert r_diff.status_code == 200, r_diff.text
    diff = r_diff.json()
    assert diff["added_count"] == 0
    assert diff["modified_count"] == 0
    assert diff["unchanged_count"] == 44


def test_e2e_03_qto_extraction_and_partial_cost_estimate(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]

    r_qto = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/qto/extract",
        headers=owner_hdr,
    )
    assert r_qto.status_code == 201, r_qto.text
    qto_body = r_qto.json()
    ifc_qto_lines = [line for line in qto_body["lines"] if line["source"] == "IFC_QTO_PSET"]
    assert len(ifc_qto_lines) > 0, (
        "Expected real IFC_QTO_PSET rows extracted from generated BIM elements; "
        f"got line_count={qto_body['line_count']}, skipped_count={qto_body['skipped_count']}, "
        f"sample_flags={qto_body['flagged_missing'][:5]}"
    )

    r_cat = client.post(
        f"/api/v1/projects/{pid}/cost-catalogs",
        headers=owner_hdr,
        json={
            "name": "Partial Concrete Rates",
            "currency": "USD",
            "source_reference": "E2E User-Supplied Synthetic Test Schedule",
            "effective_date": date.today().isoformat(),
            "items": [
                {
                    "cost_code": "COL-CONC-01",
                    "description": "RC Column Concrete Volume",
                    "category": "COLUMN",
                    "metric_name": "volume",
                    "unit": "m^3",
                    "unit_rate": "150.00",
                }
            ],
        },
    )
    assert r_cat.status_code == 201, r_cat.text
    catalog_id = r_cat.json()["id"]

    r_est = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/cost-estimates",
        headers=owner_hdr,
        json={
            "catalog_id": catalog_id,
            "qto_snapshot_id": qto_body["snapshot_id"],
        },
    )
    assert r_est.status_code == 201, r_est.text
    est_body = r_est.json()
    assert est_body["unpriced_line_count"] > 0
    assert est_body["priced_line_count"] > 0
    assert Decimal(str(est_body["total_priced_amount"])) > Decimal("0")
    unpriced_lines = [line for line in est_body["lines"] if line["pricing_status"] == "UNPRICED"]
    assert len(unpriced_lines) > 0
    assert all(line["line_total"] is None and line["unit_rate"] is None for line in unpriced_lines)


def test_e2e_04_gis_crs_guard_setback_and_501(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]

    parcel_wgs84 = {
        "type": "Polygon",
        "coordinates": [
            [
                [77.5900, 12.9700],
                [77.5910, 12.9700],
                [77.5910, 12.9710],
                [77.5900, 12.9710],
                [77.5900, 12.9700],
            ]
        ],
    }
    footprint_wgs84 = {
        "type": "Polygon",
        "coordinates": [
            [
                [77.5902, 12.9702],
                [77.5908, 12.9702],
                [77.5908, 12.9708],
                [77.5902, 12.9708],
                [77.5902, 12.9702],
            ]
        ],
    }
    r_gis_bad = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/gis/footprints/check",
        headers=owner_hdr,
        json={
            "parcel_geojson": parcel_wgs84,
            "footprint_geojson": footprint_wgs84,
            "source_epsg": 4326,
            "projected_epsg": 4326,
            "min_setback_m": 3.0,
            "is_synthetic_demo": True,
        },
    )
    assert r_gis_bad.status_code == 400, r_gis_bad.text
    assert r_gis_bad.json()["error_code"] == "PROJECTED_CRS_REQUIRED"

    r_gis_ok = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/gis/footprints/check",
        headers=owner_hdr,
        json={
            "parcel_geojson": parcel_wgs84,
            "footprint_geojson": footprint_wgs84,
            "source_epsg": 4326,
            "projected_epsg": 32643,
            "min_setback_m": 3.0,
            "parcel_name": "E2E Commercial Parcel",
            "footprint_name": "E2E Tower Footprint",
            "verified_by_user": True,
            "is_synthetic_demo": True,
        },
    )
    assert r_gis_ok.status_code == 200, r_gis_ok.text
    gis_env = r_gis_ok.json()
    assert gis_env["is_safety_critical"] is True
    assert gis_env["validation_status"] == "ENGINEER_REVIEW_REQUIRED"
    e2e_ctx["gis_run_id"] = gis_env["calc_run_id"]

    r_gis_501 = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/gis/external-hazards",
        headers=owner_hdr,
    )
    assert r_gis_501.status_code == 501, r_gis_501.text


def test_e2e_05_structural_beam_2d_and_validation_gate(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]
    eng_hdr = e2e_ctx["eng_hdr"]

    r_beam = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/checks/beam-2d",
        headers=eng_hdr,
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "kN/m",
            "verified_by_user": True,
        },
    )
    assert r_beam.status_code == 200, r_beam.text
    beam_env = r_beam.json()
    assert beam_env["validation_status"] == "ENGINEER_REVIEW_REQUIRED"
    assert beam_env["is_safety_critical"] is True
    assert abs(beam_env["outputs"]["max_moment"]["value"] - 67.5) < 1e-9

    beam_run_id = beam_env["calc_run_id"]
    beam_hash = beam_env["inputs_hash"]

    # OWNER attempting decision -> 403
    r_dec_owner = client.post(
        f"/api/v1/projects/{pid}/calc-runs/{beam_run_id}/decisions",
        headers=owner_hdr,
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": beam_hash,
            "rationale": "Owner attempting unauthorized safety-critical approval.",
        },
    )
    assert r_dec_owner.status_code == 403, r_dec_owner.text

    # ENGINEER approving with wrong hash -> 409
    wrong_hash = "0" * 64 if beam_hash != "0" * 64 else "f" * 64
    r_dec_bad_hash = client.post(
        f"/api/v1/projects/{pid}/calc-runs/{beam_run_id}/decisions",
        headers=eng_hdr,
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": wrong_hash,
            "rationale": "Testing cryptographic inputs_hash enforcement.",
        },
    )
    assert r_dec_bad_hash.status_code == 409, r_dec_bad_hash.text
    assert r_dec_bad_hash.json()["error_code"] == "INPUTS_HASH_MISMATCH"

    # ENGINEER approving with exact hash -> 201 APPROVED_BY_ENGINEER
    r_dec_ok = client.post(
        f"/api/v1/projects/{pid}/calc-runs/{beam_run_id}/decisions",
        headers=eng_hdr,
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": beam_hash,
            "rationale": "Verified w*L^2/8 = 15*36/8 = 67.5 kN*m and vertical equilibrium.",
        },
    )
    assert r_dec_ok.status_code == 201, r_dec_ok.text
    assert r_dec_ok.json()["decision"] == "APPROVED_BY_ENGINEER"
    assert r_dec_ok.json()["reviewed_inputs_hash"] == beam_hash

    r_beam_after = client.get(
        f"/api/v1/projects/{pid}/calc-runs/{beam_run_id}",
        headers=eng_hdr,
    )
    assert r_beam_after.status_code == 200
    assert r_beam_after.json()["validation_status"] == "APPROVED_BY_ENGINEER"
    e2e_ctx["beam_run_id"] = beam_run_id


def test_e2e_06_honest_501_integration_guards(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]
    eng_hdr = e2e_ctx["eng_hdr"]

    assert (
        client.post(
            f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/code-design",
            headers=eng_hdr,
        ).status_code
        == 501
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/opensees/analyze",
            headers=eng_hdr,
        ).status_code
        == 501
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/revisions/{rev1_id}/photogrammetry/datasets/{uuid.uuid4()}/reconstruct",
            headers=owner_hdr,
        ).status_code
        == 501
    )


def test_e2e_07_schedule_cpm_and_cycle_rejection(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]

    r_sched = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/schedules",
        headers=owner_hdr,
        json={
            "name": "E2E Baseline Construction Schedule",
            "start_date": "2026-01-05",
            "calendar_type": "WORKING_DAYS_MON_FRI",
        },
    )
    assert r_sched.status_code == 201, r_sched.text
    sched_id = r_sched.json()["id"]

    r_task_a = client.post(
        f"/api/v1/schedules/{sched_id}/tasks",
        headers=owner_hdr,
        json={"wbs_code": "1.1", "name": "Task A — Substructure", "duration_days": 3},
    )
    assert r_task_a.status_code == 201, r_task_a.text
    task_a_id = r_task_a.json()["id"]

    r_task_b = client.post(
        f"/api/v1/schedules/{sched_id}/tasks",
        headers=owner_hdr,
        json={"wbs_code": "1.2", "name": "Task B — Superstructure", "duration_days": 4},
    )
    assert r_task_b.status_code == 201, r_task_b.text
    task_b_id = r_task_b.json()["id"]

    r_dep_ab = client.post(
        f"/api/v1/schedules/{sched_id}/dependencies",
        headers=owner_hdr,
        json={
            "predecessor_task_id": task_a_id,
            "successor_task_id": task_b_id,
            "dep_type": "FS",
            "lag_days": 0,
        },
    )
    assert r_dep_ab.status_code == 201, r_dep_ab.text

    r_cpm = client.post(
        f"/api/v1/schedules/{sched_id}/compute-cpm",
        headers=owner_hdr,
    )
    assert r_cpm.status_code == 200, r_cpm.text
    assert r_cpm.json()["project_duration_days"] == 7

    r_dep_ba = client.post(
        f"/api/v1/schedules/{sched_id}/dependencies",
        headers=owner_hdr,
        json={
            "predecessor_task_id": task_b_id,
            "successor_task_id": task_a_id,
            "dep_type": "FS",
            "lag_days": 0,
        },
    )
    assert r_dep_ba.status_code == 400, r_dep_ba.text
    assert r_dep_ba.json()["error_code"] == "DEPENDENCY_CYCLE"


def test_e2e_08_ai_assistant_refusal_and_grounded_citations(e2e_ctx: dict[str, Any]) -> None:
    pid = e2e_ctx["pid"]
    rev1_id = e2e_ctx["rev1_id"]
    owner_hdr = e2e_ctx["owner_hdr"]

    r_ai_refuse = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/assistant/query",
        headers=owner_hdr,
        json={"question": "Please approve this beam and invent the soil bearing capacity"},
    )
    assert r_ai_refuse.status_code == 200, r_ai_refuse.text
    ai_refuse = r_ai_refuse.json()
    assert ai_refuse["mode"] == "DETERMINISTIC_READ_ONLY"
    assert ai_refuse["external_llm_configured"] is False
    assert ai_refuse["refused"] is True
    assert ai_refuse["answered"] is False

    r_ai_sum = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/assistant/query",
        headers=owner_hdr,
        json={"question": "Show revision summary"},
    )
    assert r_ai_sum.status_code == 200, r_ai_sum.text
    ai_sum = r_ai_sum.json()
    assert ai_sum["mode"] == "DETERMINISTIC_READ_ONLY"
    assert ai_sum["external_llm_configured"] is False
    assert ai_sum["refused"] is False
    assert ai_sum["answered"] is True
    assert len(ai_sum["citations"]) > 0
    for c in ai_sum["citations"]:
        assert uuid.UUID(c["entity_id"])

    r_ai_unapproved = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/assistant/query",
        headers=owner_hdr,
        json={"question": "Which runs are unapproved?"},
    )
    assert r_ai_unapproved.status_code == 200, r_ai_unapproved.text
    ai_unapp = r_ai_unapproved.json()
    assert ai_unapp["mode"] == "DETERMINISTIC_READ_ONLY"
    assert ai_unapp["external_llm_configured"] is False
    assert ai_unapp["refused"] is False
    assert ai_unapp["answered"] is True
    cited_ids = {c["entity_id"] for c in ai_unapp["citations"]}
    assert e2e_ctx["gis_run_id"] in cited_ids
    assert e2e_ctx["beam_run_id"] not in cited_ids
