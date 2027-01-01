"""Live PostgreSQL + PostGIS integration tests for Stage 1 DB-Backend."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import engine, probe_database
from app.main import app

client = TestClient(app)


def _db_available() -> bool:
    return probe_database().get("status") == "CONNECTED"


pytestmark = pytest.mark.skipif(
    not _db_available(),
    reason="Live PostgreSQL + PostGIS instance is not reachable",
)


def test_health_reports_connected_postgres_and_postgis() -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    db = res.json()["dependencies"]["database"]
    assert db["status"] == "CONNECTED"
    assert db["postgis"] == "ENABLED"
    assert db["postgis_version"] is not None


def test_postgis_metric_geometry_query() -> None:
    with engine.connect() as conn:
        area = conn.execute(
            text(
                "SELECT ST_Area(ST_Transform("
                "ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))', 3857), 3857"
                "))"
            )
        ).scalar_one()
    assert abs(float(area) - 100.0) < 1e-6


def test_auth_project_revision_lifecycle_and_rbac() -> None:
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"owner-{suffix}@civilai.dev"
    viewer_email = f"viewer-{suffix}@civilai.dev"
    code = f"CIV-TST-{suffix.upper()}"

    # Register OWNER
    r_own = client.post(
        "/api/v1/auth/register",
        json={
            "email": owner_email,
            "full_name": "Test Owner",
            "password": "TestPassword!234",
            "global_role": "OWNER",
        },
    )
    assert r_own.status_code == 201, r_own.text
    owner_tok = r_own.json()["access_token"]
    owner_hdr = {"Authorization": f"Bearer {owner_tok}"}

    # Register VIEWER
    r_view = client.post(
        "/api/v1/auth/register",
        json={
            "email": viewer_email,
            "full_name": "Test Viewer",
            "password": "TestPassword!234",
            "global_role": "VIEWER",
        },
    )
    assert r_view.status_code == 201
    viewer_hdr = {"Authorization": f"Bearer {r_view.json()['access_token']}"}

    # VIEWER cannot create project (403)
    assert (
        client.post(
            "/api/v1/projects",
            headers=viewer_hdr,
            json={"project_code": f"{code}-DENY", "name": "Denied"},
        ).status_code
        == 403
    )

    # OWNER creates project + initial Rev 1
    r_proj = client.post(
        "/api/v1/projects",
        headers=owner_hdr,
        json={
            "project_code": code,
            "name": "Pilot Commercial Building (DB Test)",
            "default_currency": "USD",
            "is_synthetic_demo": True,
        },
    )
    assert r_proj.status_code == 201, r_proj.text
    proj = r_proj.json()
    pid = proj["id"]
    rev1_id = proj["active_revision_id"]
    assert proj["active_rev_number"] == 1

    # Duplicate project_code rejected (409)
    assert (
        client.post(
            "/api/v1/projects",
            headers=owner_hdr,
            json={"project_code": code, "name": "Duplicate"},
        ).status_code
        == 409
    )

    # Cross-user project isolation (404)
    assert client.get(f"/api/v1/projects/{pid}", headers=viewer_hdr).status_code == 404

    # Create Rev 2 with parent lineage
    r_rev2 = client.post(
        f"/api/v1/projects/{pid}/revisions",
        headers=owner_hdr,
        json={"parent_revision_id": rev1_id, "label": "Rev 2 — Floor Height Update"},
    )
    assert r_rev2.status_code == 201
    rev2 = r_rev2.json()
    assert rev2["rev_number"] == 2
    assert rev2["parent_revision_id"] == rev1_id

    # Update project metadata (PATCH)
    r_upd = client.patch(
        f"/api/v1/projects/{pid}",
        headers=owner_hdr,
        json={"name": "Pilot Commercial Building (Updated)", "design_code_ref": "IS_456_2000"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["name"] == "Pilot Commercial Building (Updated)"
    assert r_upd.json()["design_code_ref"] == "IS_456_2000"

    # Create & list Building persisted in PostgreSQL
    r_bldg = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=owner_hdr,
        json={
            "name": "Commercial Tower A",
            "building_type": "COMMERCIAL_BUILDING",
            "revision_id": rev2["id"],
            "storey_count": 4,
            "gross_floor_area_m2": 3200.5,
            "height_m": 15.2,
        },
    )
    assert r_bldg.status_code == 201, r_bldg.text
    assert r_bldg.json()["storey_count"] == 4
    r_bldgs = client.get(f"/api/v1/projects/{pid}/buildings", headers=owner_hdr)
    assert r_bldgs.status_code == 200
    assert len(r_bldgs.json()) == 1

    # Summary returns exact persisted DB counts (zero fake numbers)
    r_sum = client.get(f"/api/v1/projects/{pid}/summary", headers=owner_hdr)
    assert r_sum.status_code == 200
    counts = r_sum.json()
    assert counts["revisions"] == 2
    assert counts["buildings"] == 1
    assert counts["engineering_calculations"] == 0
    assert counts["building_elements"] == 0

    # Module status endpoint honestly classifies using the valid readiness taxonomy
    r_mod = client.get("/api/v1/modules/status")
    assert r_mod.status_code == 200
    readiness_set = {m["readiness"] for m in r_mod.json()["modules"]}
    assert readiness_set.issubset({"WORKING", "PROTOTYPE", "UNAVAILABLE", "PLANNED"})
    assert {"WORKING", "PROTOTYPE", "UNAVAILABLE"}.issubset(readiness_set)

    # Diff Rev 1 vs Rev 2 succeeds
    r_diff = client.get(f"/api/v1/projects/{pid}/revisions/{rev1_id}/diff/{rev2['id']}", headers=owner_hdr)
    assert r_diff.status_code == 200
    assert r_diff.json()["added_count"] == 0

    # Audit events recorded
    r_aud = client.get(f"/api/v1/projects/{pid}/audit-events", headers=owner_hdr)
    assert r_aud.status_code == 200
    actions = {e["action"] for e in r_aud.json()}
    assert {"PROJECT_CREATED", "PROJECT_UPDATED", "REVISION_CREATED", "BUILDING_CREATED"}.issubset(actions)

    # Soft-archive project (DELETE) hides it from active list while preserving audit history
    r_del = client.delete(f"/api/v1/projects/{pid}", headers=owner_hdr)
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "ARCHIVED"
    assert client.get(f"/api/v1/projects/{pid}", headers=owner_hdr).status_code == 404

    # DB trigger blocks UPDATE/DELETE on audit_events
    with engine.begin() as conn:
        with pytest.raises(Exception):  # noqa: B017
            conn.execute(text("UPDATE audit_events SET action = 'TAMPERED' WHERE project_id = :pid"), {"pid": pid})

    # Clean up test project data by disabling nothing? Keep test isolated via separate cleanup note:
    # We intentionally do NOT delete audit_events (append-only invariant holds!).
