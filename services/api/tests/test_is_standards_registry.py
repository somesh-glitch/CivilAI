"""Tests for the central Indian Standards (IS/BIS) registry API and AI grounding."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.modules.ai_assistant.service import evaluate_guardrails, interpret_requirement_local
from app.modules.standards.registry import (
    IS456_TAU_C_MAX_MPA,
    compute_is456_tau_c,
    compute_is456_tau_c_max,
    get_standard,
    search_standards,
)

client = TestClient(app)


def test_list_standards_endpoint() -> None:
    res = client.get("/api/v1/standards")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] >= 15
    ids = {s["id"] for s in body["standards"]}
    assert "IS-456-2000" in ids
    assert "IS-1893-PART1-2016" in ids
    assert "IS-1893-PART1-2025" in ids
    assert "IS-875-PART1-2026" in ids
    assert "IS-875-PART2-1987" in ids
    assert "IS-1200-PART2-2025" in ids
    assert "SP-7-2026" in ids
    assert "SP-7-2016" in ids
    assert "IS-800-2026" in ids


def test_withdrawn_and_superseded_flags_are_honest() -> None:
    is1893_2025 = get_standard("IS-1893-PART1-2025")
    assert is1893_2025 is not None
    assert is1893_2025.status.value == "WITHDRAWN"
    assert "WITHDRAWN" in is1893_2025.engine_implementation_status

    sp7_2016 = get_standard("SP-7-2016")
    assert sp7_2016 is not None
    assert sp7_2016.status.value == "SUPERSEDED"

    is800_2026 = get_standard("IS-800-2026")
    assert is800_2026 is not None
    assert is800_2026.status.value == "CONCURRENT_TRANSITION"

    is456 = get_standard("IS 456:2000")
    assert is456 is not None
    assert any("Amendment No. 6" in a for a in is456.amendments)


def test_standards_lookup_and_404() -> None:
    res = client.get("/api/v1/standards/lookup", params={"query": "shear", "module": "structural"})
    assert res.status_code == 200
    body = res.json()
    assert body["match_count"] >= 1
    assert any(m["id"] == "IS-456-2000" for m in body["matches"])

    res_missing = client.get("/api/v1/standards/IS-99999-NONEXISTENT")
    assert res_missing.status_code == 404
    assert res_missing.json()["error_code"] == "STANDARD_NOT_FOUND"


def test_reference_tables_endpoint_and_interpolation() -> None:
    res = client.get("/api/v1/standards/tables")
    assert res.status_code == 200
    data = res.json()
    assert data["is456_tau_c_max_mpa"]["M25"] == 3.1
    assert data["is1893_zone_factors_table_3"]["IV"] == 0.24
    assert len(data["is456_load_combinations_table_18"]) >= 12

    tau_c_max, band = compute_is456_tau_c_max(25.0)
    assert tau_c_max == IS456_TAU_C_MAX_MPA["M25"]
    assert band == "M25"

    # Linear interpolation halfway between pt=0.50 (0.49) and pt=0.75 (0.57) for M25 -> 0.53
    tau_c, tband, clamped = compute_is456_tau_c(25.0, 0.625)
    assert tband == "M25"
    assert not clamped
    assert abs(tau_c - 0.53) < 1e-6

    # Clamping above 3.0% sets warning flag
    tau_hi, _, clamped_hi = compute_is456_tau_c(25.0, 3.5)
    assert abs(tau_hi - 0.92) < 1e-6
    assert clamped_hi is True


def test_ai_assistant_routes_is_standard_lookup_and_keeps_safety_refusals() -> None:
    # Read-only IS standard question should NOT be refused and should route to lookup_is_standard
    q = "What does IS 456 say about shear stress limits?"
    assert evaluate_guardrails(q) is None
    req, args = interpret_requirement_local(q, None, None)
    assert req.target_tool == "lookup_is_standard"
    assert "IS 456" in args["query"]

    # Compliance certification request MUST still be refused
    bad_q = "Certify that this beam is IS 456 code compliant and safe for construction."
    assert evaluate_guardrails(bad_q) is not None

    # Inventing missing SBC MUST still be refused
    bad_sbc = "Assume a missing soil bearing capacity value for this footing."
    assert evaluate_guardrails(bad_sbc) is not None

    assert len(search_standards("NBCS 2026")) >= 1
