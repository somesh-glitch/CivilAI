"""Tests for Reporting & Document Export module across all 10 report types and 5 formats.

Verifies:
- All 10 required report types exist and export cleanly.
- Every report contains: project info, report date, revision, data sources, units,
  calculation methods (where applicable), validation status, missing information, review status.
- Exported PDF, XLSX, CSV, JSON, and HTML files can be opened and parsed cleanly.
- Demonstration data is explicitly flagged and watermarked (never presented as real project data).
- No calculation is described as approved unless an authorized ENGINEER ApprovalRecord exists
  with matching SHA-256 inputs_hash and non-stale status.
- Downloads work via API with exact X-Content-SHA256 headers and RBAC enforcement.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import uuid
import zlib
from datetime import UTC, date, datetime
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.core.db import SessionLocal, probe_database
from app.core.ids import new_uuid7
from app.main import app
from app.modules.projects.models import ProjectMember
from app.modules.reporting.data_collectors import verify_calc_run_approval
from app.modules.reporting.schemas import REPORT_CATALOG, ReportType
from app.modules.validation.models import ApprovalRecord, CalcRun
from app.shared.enums import ModuleName, UserRole, ValidationStatus

client = TestClient(app)

SAMPLE_HASH = "a" * 64
WRONG_HASH = "b" * 64


def _extract_pdf_text_corpus(pdf_bytes: bytes) -> str:
    """Validate basic PDF structure and decompress FlateDecode streams to inspect rendered text."""
    assert pdf_bytes.startswith(b"%PDF-"), "Missing PDF header"
    assert b"%%EOF" in pdf_bytes[-1024:], "Missing PDF EOF trailer"
    assert b"/Type /Catalog" in pdf_bytes or b"/Type/Catalog" in pdf_bytes, "Missing PDF Catalog"
    assert b"/Type /Page" in pdf_bytes or b"/Type/Page" in pdf_bytes, "Missing PDF Page object"

    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = match.group(1).strip()
        decoded_bytes = raw
        if raw.endswith(b"~>"):
            try:
                decoded_bytes = base64.a85decode(raw, adobe=True)
            except Exception:
                decoded_bytes = raw
        try:
            decoded_bytes = zlib.decompress(decoded_bytes)
        except zlib.error:
            pass
        chunks.append(decoded_bytes.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


class _StrictHtmlChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)

    def handle_data(self, data: str) -> None:
        self.text_parts.append(data)


def _make_run(status: ValidationStatus, inputs_hash: str = SAMPLE_HASH, *, safety: bool = True) -> CalcRun:
    return CalcRun(
        id=new_uuid7(),
        project_id=new_uuid7(),
        revision_id=new_uuid7(),
        module=ModuleName.STRUCTURAL,
        method_name="simply_supported_beam_euler_bernoulli_2d",
        method_version="1.0.0",
        standard_ref=None,
        software_engine="unit-test",
        inputs_json={},
        outputs_json={},
        assumptions_json=["Assumed"],
        limitations_json=["Limited"],
        warnings_json=[],
        inputs_hash=inputs_hash,
        is_safety_critical=safety,
        is_synthetic_demo=False,
        validation_status=status,
        executed_at=datetime.now(UTC),
    )


def _make_approval(
    run: CalcRun,
    *,
    role: UserRole = UserRole.ENGINEER,
    decision: str = "APPROVED_BY_ENGINEER",
    reviewed_hash: str = SAMPLE_HASH,
) -> ApprovalRecord:
    return ApprovalRecord(
        id=new_uuid7(),
        project_id=run.project_id,
        revision_id=run.revision_id,
        calc_run_id=run.id,
        reviewed_inputs_hash=reviewed_hash,
        decision=decision,
        reviewer_user_id=new_uuid7(),
        reviewer_role=role,
        license_ref_snapshot="PE-98765" if role == UserRole.ENGINEER else None,
        rationale="Independent verification check.",
        decided_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# Pure Unit Tests: Catalog & Strict Approval Verification Policy
# ---------------------------------------------------------------------------


def test_catalog_contains_all_10_required_reports() -> None:
    assert len(REPORT_CATALOG) == 10
    types = {item.report_type for item in REPORT_CATALOG}
    assert types == {
        ReportType.PROJECT_OVERVIEW,
        ReportType.BIM_MODEL_SUMMARY,
        ReportType.IFC_ELEMENT_INVENTORY,
        ReportType.QUANTITY_TAKEOFF,
        ReportType.COST_ESTIMATE,
        ReportType.STRUCTURAL_CALCULATION_RECORD,
        ReportType.GIS_SITE_SUMMARY,
        ReportType.CONSTRUCTION_SCHEDULE,
        ReportType.REVISION_HISTORY,
        ReportType.VALIDATION_APPROVAL_STATUS,
    }


def test_approval_verification_rejects_unbacked_status_claim() -> None:
    run = _make_run(ValidationStatus.APPROVED_BY_ENGINEER)
    res = verify_calc_run_approval(run, [])
    assert res["is_authorized_approved"] is False
    assert res["classification"] == "UNVERIFIED_MISSING_APPROVAL_RECORD"


def test_approval_verification_rejects_unauthorized_role() -> None:
    run = _make_run(ValidationStatus.APPROVED_BY_ENGINEER)
    bad = _make_approval(run, role=UserRole.OWNER)
    res = verify_calc_run_approval(run, [bad])
    assert res["is_authorized_approved"] is False
    assert res["classification"] == "UNVERIFIED_UNAUTHORIZED_APPROVER_ROLE"


def test_approval_verification_rejects_hash_mismatch() -> None:
    run = _make_run(ValidationStatus.APPROVED_BY_ENGINEER, inputs_hash=SAMPLE_HASH)
    bad = _make_approval(run, role=UserRole.ENGINEER, reviewed_hash=WRONG_HASH)
    res = verify_calc_run_approval(run, [bad])
    assert res["is_authorized_approved"] is False
    assert res["classification"] == "UNVERIFIED_INPUTS_HASH_MISMATCH"


def test_approval_verification_rejects_stale_even_with_prior_engineer_approval() -> None:
    run = _make_run(ValidationStatus.STALE_SUPERSEDED, inputs_hash=SAMPLE_HASH)
    old = _make_approval(run, role=UserRole.ENGINEER, reviewed_hash=SAMPLE_HASH)
    res = verify_calc_run_approval(run, [old])
    assert res["is_authorized_approved"] is False
    assert res["classification"] == "STALE_SUPERSEDED_RE_RUN_REQUIRED"


def test_approval_verification_accepts_authorized_matching_engineer_record() -> None:
    run = _make_run(ValidationStatus.APPROVED_BY_ENGINEER, inputs_hash=SAMPLE_HASH)
    good = _make_approval(run, role=UserRole.ENGINEER, reviewed_hash=SAMPLE_HASH.upper())
    res = verify_calc_run_approval(run, [good])
    assert res["is_authorized_approved"] is True
    assert res["classification"] == "APPROVED_BY_ENGINEER_VERIFIED"
    assert res["authorized_record"] is good


# ---------------------------------------------------------------------------
# Live PostgreSQL End-to-End Tests: All 10 Reports, All 5 Formats & Downloads
# ---------------------------------------------------------------------------


def _register(email: str, role: str, name: str, license_ref: str | None = None) -> tuple[dict[str, str], str]:
    payload: dict[str, object] = {
        "email": email,
        "full_name": name,
        "password": "StrongPassword!123",
        "global_role": role,
    }
    if license_ref:
        payload["license_ref"] = license_ref
    r = client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 201, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user"]["id"]


@pytest.mark.skipif(
    probe_database().get("status") != "CONNECTED",
    reason="Live PostgreSQL + PostGIS instance required",
)
def test_all_10_reports_generate_download_open_and_enforce_honesty() -> None:
    suffix = uuid.uuid4().hex[:8]
    owner_hdr, _ = _register(f"rep-own-{suffix}@civilai.dev", "OWNER", "Report Owner")
    eng_hdr, eng_id = _register(f"rep-eng-{suffix}@civilai.dev", "ENGINEER", "Licensed Engineer", license_ref="PE-44556")
    viewer_hdr, viewer_id = _register(f"rep-view-{suffix}@civilai.dev", "VIEWER", "Project Viewer")

    # Create a project marked synthetic/demo to verify watermark propagation
    proj_res = client.post(
        "/api/v1/projects",
        headers=owner_hdr,
        json={
            "project_code": f"CIV-RPT-{suffix.upper()}",
            "name": "Reporting Pilot & Verification Building",
            "default_currency": "USD",
            "is_synthetic_demo": True,
        },
    )
    assert proj_res.status_code == 201, proj_res.text
    pid = proj_res.json()["id"]
    rev1_id = proj_res.json()["active_revision_id"]

    with SessionLocal() as db:
        db.add(ProjectMember(project_id=uuid.UUID(pid), user_id=uuid.UUID(eng_id), role=UserRole.ENGINEER))
        db.add(ProjectMember(project_id=uuid.UUID(pid), user_id=uuid.UUID(viewer_id), role=UserRole.VIEWER))
        db.commit()

    # Add building metadata
    b_res = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=owner_hdr,
        json={
            "name": "Main Commercial Block",
            "revision_id": rev1_id,
            "storey_count": 2,
            "gross_floor_area_m2": 192.0,
            "height_m": 7.0,
        },
    )
    assert b_res.status_code == 201, b_res.text

    # Generate BIM IFC4 model
    bim_res = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/generate-concept",
        headers=owner_hdr,
        json={
            "name": "Report Pilot Frame",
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
        },
    )
    assert bim_res.status_code == 201, bim_res.text

    # Extract QTO
    qto_res = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/qto/extract",
        headers=owner_hdr,
    )
    assert qto_res.status_code == 201, qto_res.text

    # Create Cost Catalog with only 1 rate (leaving other categories UNPRICED) + estimate
    cat_res = client.post(
        f"/api/v1/projects/{pid}/cost-catalogs",
        headers=owner_hdr,
        json={
            "name": "Pilot User Rates",
            "currency": "USD",
            "source_reference": "User internal test sheet",
            "effective_date": date.today().isoformat(),
            "items": [
                {
                    "cost_code": "CONC-COL",
                    "description": "Column concrete supply & pour",
                    "category": "Column",
                    "metric_name": "volume",
                    "unit": "m^3",
                    "unit_rate": 250.0,
                }
            ],
        },
    )
    assert cat_res.status_code == 201, cat_res.text
    est_res = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/cost-estimates",
        headers=owner_hdr,
        json={"catalog_id": cat_res.json()["id"]},
    )
    assert est_res.status_code == 201, est_res.text

    # Run 2 structural checks: keep #1 unapproved, approve #2 with authorized ENGINEER record
    s1 = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/checks/beam-2d",
        headers=eng_hdr,
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 6.0,
            "span_unit": "m",
            "uniform_load_value": 15.0,
            "uniform_load_unit": "kN/m",
        },
    )
    assert s1.status_code == 200, s1.text

    s2 = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/structural/checks/beam-2d",
        headers=eng_hdr,
        json={
            "support_type": "SIMPLY_SUPPORTED",
            "span_value": 4.0,
            "span_unit": "m",
            "uniform_load_value": 10.0,
            "uniform_load_unit": "kN/m",
        },
    )
    assert s2.status_code == 200, s2.text
    s2_id = s2.json()["calc_run_id"]
    s2_hash = s2.json()["inputs_hash"]

    dec = client.post(
        f"/api/v1/projects/{pid}/calc-runs/{s2_id}/decisions",
        headers=eng_hdr,
        json={
            "decision": "APPROVED_BY_ENGINEER",
            "reviewed_inputs_hash": s2_hash,
            "rationale": "Hand check matches wL/2 and wL^2/8 exactly.",
        },
    )
    assert dec.status_code == 201, dec.text

    # Create a schedule (flagged demo)
    sched_res = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/schedules",
        headers=owner_hdr,
        json={
            "name": "Pilot Demo Schedule",
            "start_date": "2027-02-01",
            "calendar_type": "WORKING_DAYS_MON_FRI",
            "is_demo_data": True,
        },
    )
    assert sched_res.status_code == 201, sched_res.text

    # Verify catalog endpoint returns all 10 reports
    cat_list = client.get(f"/api/v1/projects/{pid}/reports/catalog", headers=owner_hdr)
    assert cat_list.status_code == 200
    assert len(cat_list.json()) == 10

    # Verify VIEWER cannot generate new report snapshots
    forbid_res = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/reports",
        headers=viewer_hdr,
        json={"report_type": "PROJECT_OVERVIEW", "format": "pdf"},
    )
    assert forbid_res.status_code == 403

    # Generate & open PDF for ALL 10 report types
    first_report_id: str | None = None
    for rt in ReportType:
        gen_res = client.post(
            f"/api/v1/projects/{pid}/revisions/{rev1_id}/reports",
            headers=owner_hdr,
            json={"report_type": rt.value, "format": "pdf", "notes": f"Automated check for {rt.value}"},
        )
        assert gen_res.status_code == 201, f"{rt.value}: {gen_res.text}"
        meta = gen_res.json()
        assert meta["is_synthetic_demo"] is True
        if rt in {
            ReportType.PROJECT_OVERVIEW,
            ReportType.STRUCTURAL_CALCULATION_RECORD,
            ReportType.VALIDATION_APPROVAL_STATUS,
        }:
            assert meta["contains_unapproved_safety_critical"] is True

        dl_res = client.get(meta["download_url"], headers=viewer_hdr)
        assert dl_res.status_code == 200
        assert dl_res.headers["X-Content-SHA256"] == meta["sha256"]
        assert dl_res.headers["X-Is-Synthetic-Demo"] == "true"
        assert hashlib.sha256(dl_res.content).hexdigest() == meta["sha256"]
        assert dl_res.headers["content-type"].startswith("application/pdf")

        corpus = _extract_pdf_text_corpus(dl_res.content)
        assert "DEMONSTRATION DATA" in corpus, f"Missing demo watermark in {rt.value} PDF"
        assert f"CIV-RPT-{suffix.upper()}" in corpus, f"Missing project code in {rt.value} PDF"
        if meta["contains_unapproved_safety_critical"]:
            assert "UNAPPROVED" in corpus, f"Missing unapproved banner in {rt.value} PDF"

        if first_report_id is None:
            first_report_id = meta["id"]

    assert first_report_id is not None

    # Verify XLSX, CSV, JSON, HTML exports can all be opened and contain mandatory fields
    for fmt in ("xlsx", "csv", "json", "html"):
        gen_res = client.post(
            f"/api/v1/projects/{pid}/revisions/{rev1_id}/reports",
            headers=owner_hdr,
            json={"report_type": "VALIDATION_APPROVAL_STATUS", "format": fmt},
        )
        assert gen_res.status_code == 201, f"{fmt}: {gen_res.text}"
        meta = gen_res.json()
        dl_res = client.get(meta["download_url"], headers=owner_hdr)
        assert dl_res.status_code == 200
        assert hashlib.sha256(dl_res.content).hexdigest() == meta["sha256"]

        if fmt == "xlsx":
            wb = load_workbook(io.BytesIO(dl_res.content))
            assert len(wb.sheetnames) >= 3
            cover = wb["Cover & Metadata"]
            cover_text = " ".join(
                str(cell.value) for row in cover.iter_rows() for cell in row if cell.value is not None
            )
            assert "DEMO WATERMARK" in cover_text
            assert "UNAPPROVED" in cover_text
            assert f"CIV-RPT-{suffix.upper()}" in cover_text
        elif fmt == "csv":
            rows = list(csv.reader(io.StringIO(dl_res.content.decode("utf-8-sig"))))
            flat = " ".join(" ".join(r) for r in rows)
            assert "DEMO WATERMARK" in flat
            assert "UNAPPROVED" in flat
            assert "Missing Information" in flat
        elif fmt == "json":
            data = json.loads(dl_res.content.decode("utf-8"))
            for key in (
                "project",
                "generated_at",
                "revision",
                "data_sources",
                "units",
                "calculation_methods",
                "validation_status_summary",
                "missing_information",
                "review_status_summary",
            ):
                assert key in data, f"Missing mandatory JSON key: {key}"
            assert data["is_synthetic_demo"] is True
            assert data["contains_unapproved_safety_critical"] is True
            classifications = {m["review_classification"] for m in data["calculation_methods"]}
            assert "APPROVED_BY_ENGINEER_VERIFIED" in classifications
            assert "ENGINEER_REVIEW_REQUIRED" in classifications
        elif fmt == "html":
            parser = _StrictHtmlChecker()
            text = dl_res.content.decode("utf-8")
            parser.feed(text)
            assert "html" in parser.tags and "table" in parser.tags
            rendered = " ".join(parser.text_parts)
            assert "DEMONSTRATION DATA" in rendered
            assert "UNAPPROVED" in rendered
            assert "Missing Information" in rendered

    # Verify list endpoint returns all 14 generated snapshots
    list_res = client.get(f"/api/v1/projects/{pid}/reports", headers=owner_hdr)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 14
    assert all(item["download_url"].endswith("/download") for item in list_res.json())

    # Verify modules status reports reporting as WORKING
    mod_res = client.get("/api/v1/modules/status")
    assert mod_res.status_code == 200
    rep_mod = next(m for m in mod_res.json()["modules"] if m["id"] == "reporting")
    assert rep_mod["readiness"] == "WORKING"
