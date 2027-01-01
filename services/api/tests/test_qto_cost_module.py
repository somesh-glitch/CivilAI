"""Comprehensive unit & live-DB tests for IfcOpenShell QTO, unit conversions, versioned rates, costs, and BOQ reports."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.project
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError

from app.core.db import probe_database
from app.main import app
from app.modules.bim.schemas import ConceptBuildingRequest
from app.modules.bim.service import generate_concept_commercial_ifc4
from app.modules.qto_cost.reports import (
    build_boq_report_payload,
    render_boq_csv,
    render_boq_json,
    render_boq_pdf,
    render_boq_xlsx,
)
from app.modules.qto_cost.router import router
from app.modules.qto_cost.schemas import ESTIMATE_DISCLAIMER, CostCatalogCreateRequest
from app.modules.qto_cost.service import (
    convert_decimal_quantity,
    extract_quantities_from_elements,
    extract_quantities_from_ifc_bytes,
    extract_quantities_with_report,
    normalize_unit_symbol,
    price_qto_lines,
)
from app.shared.units import UnitValidationError


def test_extract_ifc_qto_pset_and_unit_conversion_cm_to_m() -> None:
    el_id = uuid.uuid4()
    elements = [
        {
            "element_id": el_id,
            "category": "Wall",
            "storey_name": "Level 1",
            "qto_json": {
                "Qto_WallBaseQuantities": {
                    "Length": {"value": 450, "unit": "cm"},
                    "NetSideArea": {"value": 135000, "unit": "cm^2"},
                    "NetVolume": {"value": 2700000, "unit": "cm^3"},
                }
            },
        }
    ]

    lines = extract_quantities_from_elements(elements)
    by_metric = {line["metric_name"]: line for line in lines}

    assert set(by_metric.keys()) == {"count", "length", "area", "volume"}
    assert by_metric["count"]["quantity"] == Decimal("1.0000")
    assert by_metric["count"]["unit"] == "count"
    assert by_metric["count"]["source"] == "GEOMETRY_DERIVED"
    assert by_metric["length"]["quantity"] == Decimal("4.5000")
    assert by_metric["length"]["unit"] == "m"
    assert by_metric["length"]["source"] == "IFC_QTO_PSET"
    assert by_metric["area"]["quantity"] == Decimal("13.5000")
    assert by_metric["area"]["unit"] == "m^2"
    assert by_metric["volume"]["quantity"] == Decimal("2.7000")
    assert by_metric["volume"]["unit"] == "m^3"


def test_ifc_unit_name_normalization_and_conversions() -> None:
    assert normalize_unit_symbol("METRE") == "m"
    assert normalize_unit_symbol("SQUARE_METRE") == "m^2"
    assert normalize_unit_symbol("CUBIC_METRE") == "m^3"
    assert normalize_unit_symbol("MILLI_METRE") == "mm"
    assert normalize_unit_symbol("CENTI_METRE") == "cm"
    assert normalize_unit_symbol("SQUARE_MILLI_METRE") == "mm^2"
    assert normalize_unit_symbol("CUBIC_CENTI_METRE") == "cm^3"
    assert normalize_unit_symbol("CUBIC_FOOT") == "ft^3"
    assert normalize_unit_symbol("nos") == "count"

    assert convert_decimal_quantity(Decimal("3500"), "MILLI_METRE", "METRE") == Decimal("3.5")
    assert convert_decimal_quantity(Decimal("2.5"), "CUBIC_METRE", "m^3") == Decimal("2.5")
    ft3_to_m3 = convert_decimal_quantity(Decimal("1"), "CUBIC_FOOT", "CUBIC_METRE")
    assert Decimal("0.0283") <= ft3_to_m3 <= Decimal("0.0284")

    with pytest.raises(UnitValidationError):
        convert_decimal_quantity(Decimal("5"), "SQUARE_METRE", "CUBIC_METRE")


def test_extract_skips_and_flags_missing_quantities_and_units() -> None:
    el_id = uuid.uuid4()
    elements = [
        {
            "element_id": el_id,
            "category": "Column",
            "storey_name": "Level 2",
            "qto_json": {
                "length": 350,
                "volume": None,
            },
        }
    ]

    lines, flagged = extract_quantities_with_report(elements)
    assert len(lines) == 1
    assert lines[0]["metric_name"] == "count"
    reasons = {f["metric_name"]: f["reason"] for f in flagged}
    assert reasons["length"] == "MISSING_UNIT"
    assert reasons["area"] == "MISSING_QUANTITY"
    assert reasons["volume"] == "MISSING_OR_INVALID_VALUE"


def test_extract_quantities_from_elements_deduplicates_duplicate_rows() -> None:
    el_id = uuid.uuid4()
    row = {
        "element_id": el_id,
        "category": "COLUMN",
        "storey_name": "Level 1",
        "qto_json": {"GrossVolume": 0.48},
        "volume_unit": "CUBIC_METRE",
    }
    lines = extract_quantities_from_elements([row, row])
    count_lines = [line for line in lines if line["metric_name"] == "count"]
    vol_lines = [line for line in lines if line["metric_name"] == "volume"]
    assert len(count_lines) == 1
    assert len(vol_lines) == 1
    assert vol_lines[0]["quantity"] == Decimal("0.4800")
    assert vol_lines[0]["source"] == "IFC_QTO_PSET"


def test_ifcopenshell_extraction_with_material_verified_concrete_and_floor_area() -> None:
    req = ConceptBuildingRequest(
        name="QTO Test Frame",
        footprint_width_m=12.0,
        footprint_length_m=8.0,
        bays_x=2,
        bays_y=2,
        storey_count=2,
        storey_height_m=3.5,
        column_width_m=0.4,
        column_depth_m=0.4,
        beam_width_m=0.3,
        beam_depth_m=0.5,
        slab_thickness_m=0.2,
        concrete_grade_label="M30 Concrete",
    )
    ifc_bytes, gen_summary = generate_concept_commercial_ifc4(req)
    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        ifc_file = ifcopenshell.open(str(tmp_path))
    finally:
        tmp_path.unlink(missing_ok=True)

    pid = uuid.uuid4()
    rid = uuid.uuid4()
    gid_map: dict[str, uuid.UUID] = {}
    for cls in ("IfcColumn", "IfcBeam", "IfcSlab"):
        for el in ifc_file.by_type(cls):
            gid_map[str(el.GlobalId)] = uuid.uuid4()

    lines, flagged, summary = extract_quantities_from_ifc_bytes(
        ifc_bytes,
        project_id=pid,
        revision_id=rid,
        element_id_by_global_id=gid_map,
    )
    assert summary["element_count"] == 44
    assert summary["element_counts_by_category"] == {"BEAM": 24, "COLUMN": 18, "SLAB": 2}
    assert summary["sources_breakdown"]["IFC_QTO_PSET"] > 0
    assert summary["sources_breakdown"]["GEOMETRY_DERIVED"] > 0
    assert summary["floor_area_by_storey"] == {
        "Level 1": {"value": "96.0000", "unit": "m^2"},
        "Level 2": {"value": "96.0000", "unit": "m^2"},
    }
    concrete_vol = Decimal(summary["concrete_volume_summary"]["verified_concrete_volume_m3"])
    expected_vol = Decimal(str(gen_summary["estimated_concrete_volume_m3"]))
    assert abs(concrete_vol - expected_vol) <= Decimal("0.01")
    assert summary["concrete_volume_summary"]["structural_elements_missing_material_label"] == 0
    assert flagged == []

    # Every line has full required provenance fields.
    for line in lines:
        assert line["project_id"] == pid
        assert line["revision_id"] == rid
        assert line["element_id"] is not None
        assert line["ifc_global_id"] is not None
        assert line["calculation_method"]
        assert line["source"] in {"IFC_QTO_PSET", "GEOMETRY_DERIVED"}


def test_ifcopenshell_extraction_geometry_fallback_and_unverified_concrete_flag() -> None:
    """When Qto psets and materials are absent, derive geometry volume honestly & flag missing material."""
    model = ifcopenshell.api.project.create_file(version="IFC4")
    proj = ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name="GeomOnly")
    ifcopenshell.api.unit.assign_unit(model, length={"is_metric": True, "raw": "METERS"})
    ctx = ifcopenshell.api.context.add_context(model, context_type="Model")
    body = ifcopenshell.api.context.add_context(
        model, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=ctx
    )
    site = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name="Site")
    bldg = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuilding", name="Bldg")
    storey = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuildingStorey", name="Level 1")
    ifcopenshell.api.aggregate.assign_object(model, products=[site], relating_object=proj)
    ifcopenshell.api.aggregate.assign_object(model, products=[bldg], relating_object=site)
    ifcopenshell.api.aggregate.assign_object(model, products=[storey], relating_object=bldg)

    col = ifcopenshell.api.root.create_entity(model, ifc_class="IfcColumn", name="C-NO-QTO")
    ifcopenshell.api.spatial.assign_container(model, products=[col], relating_structure=storey)
    prof = model.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=0.5, YDim=0.4)
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=prof,
        ExtrudedDirection=model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=3.0,
    )
    rep = model.create_entity(
        "IfcProductDefinitionShape",
        Representations=[
            model.create_entity(
                "IfcShapeRepresentation",
                ContextOfItems=body,
                RepresentationIdentifier="Body",
                RepresentationType="SweptSolid",
                Items=[solid],
            )
        ],
    )
    col.Representation = rep

    # Map to same element_id to also exercise deduplication guard when 2 elements share one DB element_id
    col2 = ifcopenshell.api.root.create_entity(model, ifc_class="IfcColumn", name="C-DUP-LINK")
    ifcopenshell.api.spatial.assign_container(model, products=[col2], relating_structure=storey)
    shared_eid = uuid.uuid4()

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        model.write(str(tmp_path))
        ifc_bytes = tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)

    lines, flagged, summary = extract_quantities_from_ifc_bytes(
        ifc_bytes,
        project_id=uuid.uuid4(),
        revision_id=uuid.uuid4(),
        element_id_by_global_id={str(col.GlobalId): shared_eid, str(col2.GlobalId): shared_eid},
    )
    assert summary["element_count"] == 1
    assert summary["duplicate_elements_prevented"] == 1
    by_metric = {line["metric_name"]: line for line in lines}
    assert by_metric["volume"]["quantity"] == Decimal("0.6000")
    assert by_metric["volume"]["source"] == "GEOMETRY_DERIVED"
    assert "ifc_extruded_rect_volume" in by_metric["volume"]["calculation_method"]
    assert "concrete_volume" not in by_metric
    assert any(f["reason"] == "MATERIAL_NOT_SPECIFIED_FOR_CONCRETE_CHECK" for f in flagged)


def test_pricing_exact_decimal_arithmetic_and_unit_conversion() -> None:
    qto_lines = [
        {"id": uuid.uuid4(), "category": "Beam", "metric_name": "length", "quantity": Decimal("250"), "unit": "cm"},
        {"id": uuid.uuid4(), "category": "Column", "metric_name": "volume", "quantity": Decimal("1.2500"), "unit": "m^3"},
        {"id": uuid.uuid4(), "category": "Column", "metric_name": "count", "quantity": Decimal("3"), "unit": "count"},
    ]
    catalog_items = [
        {"id": uuid.uuid4(), "cost_code": "BM-01", "category": "Beam", "metric_name": "length", "unit": "m", "unit_rate": Decimal("10.10")},
        {"id": uuid.uuid4(), "cost_code": "COL-VOL", "category": "Column", "metric_name": "volume", "unit": "m^3", "unit_rate": Decimal("100.3333")},
        {"id": uuid.uuid4(), "cost_code": "COL-EA", "category": "Column", "metric_name": "count", "unit": "ea", "unit_rate": Decimal("0.10")},
    ]

    result = price_qto_lines(qto_lines, catalog_items)
    assert result["priced_line_count"] == 3
    assert result["unpriced_line_count"] == 0
    assert result["unit_mismatch_count"] == 0

    lines_by_code = {line["cost_code"]: line for line in result["lines"]}
    assert lines_by_code["BM-01"]["converted_quantity"] == Decimal("2.5000")
    assert lines_by_code["BM-01"]["line_total"] == Decimal("25.25")
    assert lines_by_code["COL-VOL"]["line_total"] == Decimal("125.42")
    assert lines_by_code["COL-EA"]["line_total"] == Decimal("0.30")
    assert result["total_priced_amount"] == Decimal("150.97")


def test_unmatched_items_flagged_unpriced_never_zero() -> None:
    qto_lines = [
        {"id": uuid.uuid4(), "category": "Slab", "metric_name": "volume", "quantity": Decimal("10.0000"), "unit": "m^3"},
        {"id": uuid.uuid4(), "category": "Door", "metric_name": "count", "quantity": Decimal("4.0000"), "unit": "count"},
    ]
    catalog_items = [
        {"id": uuid.uuid4(), "cost_code": "SLB-01", "category": "Slab", "metric_name": "volume", "unit": "m^3", "unit_rate": Decimal("150.00")}
    ]

    result = price_qto_lines(qto_lines, catalog_items)
    assert result["priced_line_count"] == 1
    assert result["unpriced_line_count"] == 1
    assert result["total_priced_amount"] == Decimal("1500.00")
    door_line = next(line for line in result["lines"] if line["category"] == "Door")
    assert door_line["pricing_status"] == "UNPRICED"
    assert door_line["unit_rate"] is None
    assert door_line["line_total"] is None


def test_unit_mismatch_flagged_explicitly() -> None:
    qto_lines = [
        {"id": uuid.uuid4(), "category": "Wall", "metric_name": "area", "quantity": Decimal("25.0000"), "unit": "m^2"}
    ]
    catalog_items = [
        {"id": uuid.uuid4(), "cost_code": "WL-BAD", "category": "Wall", "metric_name": "area", "unit": "m^3", "unit_rate": Decimal("200.00")}
    ]

    result = price_qto_lines(qto_lines, catalog_items)
    assert result["priced_line_count"] == 0
    assert result["unpriced_line_count"] == 1
    assert result["unit_mismatch_count"] == 1
    assert result["lines"][0]["pricing_status"] == "UNIT_MISMATCH"
    assert result["lines"][0]["line_total"] is None


def test_boq_report_exporters_json_csv_xlsx_pdf_include_disclaimer() -> None:
    eid = uuid.uuid4()
    payload = build_boq_report_payload(
        project_code="CIV-RPT-1",
        project_name="Report Verification Building",
        is_synthetic_demo=True,
        estimate={
            "estimate_id": uuid.uuid4(),
            "project_id": uuid.uuid4(),
            "revision_id": uuid.uuid4(),
            "rev_number": 1,
            "qto_snapshot_id": uuid.uuid4(),
            "catalog_id": uuid.uuid4(),
            "catalog_name": "Owner Rates",
            "catalog_version_number": 2,
            "catalog_source_reference": "Internal Budget Sheet 2026",
            "catalog_effective_date": date(2026, 12, 31),
            "calc_run_id": uuid.uuid4(),
            "currency": "USD",
            "total_priced_amount": Decimal("450.00"),
            "priced_line_count": 1,
            "unpriced_line_count": 1,
            "unit_mismatch_count": 0,
            "validation_status": "DRAFT_COMPUTED",
            "created_at": None,
            "warnings": ["1 line(s) are UNPRICED and excluded."],
        },
        lines=[
            {
                "qto_line_id": uuid.uuid4(),
                "element_id": eid,
                "ifc_global_id": "2O2Fr$t4X7Zf8NOew3FLOH",
                "ifc_class": "IfcColumn",
                "element_name": "C-L1-G11",
                "storey_name": "Level 1",
                "category": "COLUMN",
                "metric_name": "concrete_volume",
                "quantity": Decimal("3.0000"),
                "qto_unit": "m^3",
                "qto_source": "IFC_QTO_PSET",
                "calculation_method": "material_verified_concrete_volume(M30):ifc_qto_pset:Qto_ColumnBaseQuantities.GrossVolume",
                "cost_code": "COL-M30",
                "description": "M30 Concrete Columns",
                "catalog_unit": "m^3",
                "converted_quantity": Decimal("3.0000"),
                "unit_rate": Decimal("150.0000"),
                "rate_source": "Internal Budget Sheet 2026",
                "effective_date": date(2026, 12, 31),
                "line_total": Decimal("450.00"),
                "pricing_status": "PRICED",
                "note": None,
            },
            {
                "qto_line_id": uuid.uuid4(),
                "element_id": uuid.uuid4(),
                "ifc_global_id": "3A1Br$t4X7Zf8NOew3FLOX",
                "ifc_class": "IfcBeam",
                "element_name": "B-L1-01",
                "storey_name": "Level 1",
                "category": "BEAM",
                "metric_name": "volume",
                "quantity": Decimal("1.5000"),
                "qto_unit": "m^3",
                "qto_source": "GEOMETRY_DERIVED",
                "calculation_method": "ifc_extruded_rect_volume:XDim*YDim*Depth",
                "cost_code": None,
                "description": None,
                "catalog_unit": None,
                "converted_quantity": None,
                "unit_rate": None,
                "rate_source": None,
                "effective_date": None,
                "line_total": None,
                "pricing_status": "UNPRICED",
                "note": "No user-supplied rate found for (BEAM, volume).",
            },
        ],
        catalog_items=[
            {
                "cost_code": "COL-M30",
                "description": "M30 Concrete Columns",
                "category": "COLUMN",
                "metric_name": "concrete_volume",
                "unit": "m^3",
                "unit_rate": Decimal("150.0000"),
                "rate_source": "Internal Budget Sheet 2026",
                "effective_date": date(2026, 12, 31),
            }
        ],
    )

    json_bytes = render_boq_json(payload)
    parsed_json = json.loads(json_bytes.decode("utf-8"))
    assert parsed_json["disclaimer"] == ESTIMATE_DISCLAIMER
    assert "NOT A CONTRACTOR QUOTATION OR CERTIFIED BOQ" in parsed_json["disclaimer"]
    assert parsed_json["report_classification"] == "INDICATIVE_INTERNAL_ESTIMATE"
    assert len(parsed_json["missing_and_mismatched_lines"]) == 1

    csv_text = render_boq_csv(payload).decode("utf-8")
    assert "NOT A CONTRACTOR QUOTATION OR CERTIFIED BOQ" in csv_text
    assert "UNPRICED" in csv_text
    assert "2O2Fr$t4X7Zf8NOew3FLOH" in csv_text

    xlsx_bytes = render_boq_xlsx(payload)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert set(wb.sheetnames) == {
        "Summary & Disclaimer",
        "BOQ Line Items",
        "Missing & Mismatched",
        "Rate Schedule Snapshot",
    }
    assert "NOT A CONTRACTOR QUOTATION OR CERTIFIED BOQ" in str(wb["Summary & Disclaimer"]["B2"].value)

    pdf_bytes = render_boq_pdf(payload)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000


def test_cost_catalog_schema_rejects_negative_rate_and_bad_currency() -> None:
    with pytest.raises(ValidationError):
        CostCatalogCreateRequest(
            name="Bad Rate Catalog",
            currency="USD",
            source_reference="Owner Estimate Rev 0",
            effective_date=date(2026, 12, 31),
            items=[
                {
                    "cost_code": "C-01",
                    "description": "Concrete",
                    "category": "Column",
                    "metric_name": "volume",
                    "unit": "m^3",
                    "unit_rate": Decimal("-5.00"),
                }
            ],
        )

    with pytest.raises(ValidationError):
        CostCatalogCreateRequest(
            name="Bad Currency Catalog",
            currency="US",
            source_reference="Owner Estimate Rev 0",
            effective_date=date(2026, 12, 31),
            items=[],
        )


def test_router_prefix_tags_and_required_routes() -> None:
    assert router.prefix == "/api/v1/projects/{project_id}"
    assert "qto_cost" in router.tags

    route_map = {(method, route.path) for route in router.routes for method in route.methods or []}
    assert ("POST", "/api/v1/projects/{project_id}/revisions/{revision_id}/qto/extract") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/qto/snapshots") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/qto/summary") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/qto/lines") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/cost-catalogs") in route_map
    assert ("POST", "/api/v1/projects/{project_id}/cost-catalogs") in route_map
    assert ("POST", "/api/v1/projects/{project_id}/cost-catalogs/{catalog_id}/versions") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/cost-estimates") in route_map
    assert ("POST", "/api/v1/projects/{project_id}/revisions/{revision_id}/cost-estimates") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/cost-estimates/{estimate_id}") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/cost-estimates/{estimate_id}/report") in route_map
    assert ("GET", "/api/v1/projects/{project_id}/units/convert") in route_map


@pytest.mark.skipif(probe_database().get("status") != "CONNECTED", reason="Live PostgreSQL not reachable")
def test_live_db_versioned_rates_ifcopenshell_qto_and_all_report_exports() -> None:
    client = TestClient(app)
    suffix = uuid.uuid4().hex[:8]
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"qto-live-{suffix}@civilai.dev",
            "full_name": "QTO Live Tester",
            "password": "QtoTestPassword!2026",
            "global_role": "OWNER",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    hdr = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    r_proj = client.post(
        "/api/v1/projects",
        headers=hdr,
        json={
            "project_code": f"QTO-{suffix.upper()}",
            "name": f"QTO Live Test {suffix}",
            "default_currency": "USD",
            "is_synthetic_demo": True,
        },
    )
    assert r_proj.status_code == 201, r_proj.text
    pid = r_proj.json()["id"]
    rev1_id = r_proj.json()["active_revision_id"]

    r_bim = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/bim/generate-concept",
        headers=hdr,
        json={
            "name": "QTO Frame",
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
            "concrete_grade_label": "M30 Concrete",
        },
    )
    assert r_bim.status_code == 201, r_bim.text

    r_qto = client.post(f"/api/v1/projects/{pid}/revisions/{rev1_id}/qto/extract", headers=hdr)
    assert r_qto.status_code == 201, r_qto.text
    qto = r_qto.json()
    assert "ifcopenshell==" in qto["extraction_engine"]
    assert qto["summary"]["element_count"] == 44
    assert Decimal(qto["summary"]["concrete_volume_summary"]["verified_concrete_volume_m3"]) > Decimal("0")
    assert len(qto["summary"]["floor_area_by_storey"]) == 2
    assert any(line["source"] == "IFC_QTO_PSET" for line in qto["lines"])

    # Create Rate Catalog v1
    r_v1 = client.post(
        f"/api/v1/projects/{pid}/cost-catalogs",
        headers=hdr,
        json={
            "name": "Project Rate Schedule",
            "currency": "USD",
            "source_reference": "Owner Quote v1",
            "effective_date": "2026-12-01",
            "items": [
                {
                    "cost_code": "COL-M30",
                    "description": "Column Concrete M30",
                    "category": "COLUMN",
                    "metric_name": "concrete_volume",
                    "unit": "m^3",
                    "unit_rate": "100.00",
                }
            ],
        },
    )
    assert r_v1.status_code == 201, r_v1.text
    cat_v1 = r_v1.json()
    assert cat_v1["version_number"] == 1

    # Create immutable v2 (does NOT mutate v1)
    r_v2 = client.post(
        f"/api/v1/projects/{pid}/cost-catalogs/{cat_v1['id']}/versions",
        headers=hdr,
        json={
            "source_reference": "Owner Quote v2 Revised",
            "effective_date": "2026-12-31",
            "items": [
                {
                    "cost_code": "COL-M30",
                    "description": "Column Concrete M30 (Revised)",
                    "category": "COLUMN",
                    "metric_name": "concrete_volume",
                    "unit": "m^3",
                    "unit_rate": "125.00",
                }
            ],
        },
    )
    assert r_v2.status_code == 201, r_v2.text
    cat_v2 = r_v2.json()
    assert cat_v2["version_number"] == 2
    assert cat_v2["parent_catalog_id"] == cat_v1["id"]

    # Confirm v1 rate untouched
    r_v1_check = client.get(f"/api/v1/projects/{pid}/cost-catalogs/{cat_v1['id']}", headers=hdr)
    assert r_v1_check.status_code == 200
    assert Decimal(str(r_v1_check.json()["items"][0]["unit_rate"])) == Decimal("100.0000")

    # Estimate with v2
    r_est = client.post(
        f"/api/v1/projects/{pid}/revisions/{rev1_id}/cost-estimates",
        headers=hdr,
        json={"catalog_id": cat_v2["id"], "qto_snapshot_id": qto["snapshot_id"]},
    )
    assert r_est.status_code == 201, r_est.text
    est = r_est.json()
    assert est["catalog_version_number"] == 2
    assert est["priced_line_count"] == 18
    assert est["unpriced_line_count"] > 0
    assert est["report_classification"] == "INDICATIVE_INTERNAL_ESTIMATE"
    assert "NOT A CONTRACTOR QUOTATION OR CERTIFIED BOQ" in est["disclaimer"]

    # Export all 4 report formats & verify SHA-256 header
    for fmt in ("json", "csv", "xlsx", "pdf"):
        r_rep = client.get(
            f"/api/v1/projects/{pid}/cost-estimates/{est['estimate_id']}/report?format={fmt}",
            headers=hdr,
        )
        assert r_rep.status_code == 200, f"{fmt}: {r_rep.text}"
        assert r_rep.headers.get("X-Content-SHA256") == hashlib.sha256(r_rep.content).hexdigest()
        assert r_rep.headers.get("X-Report-Classification") == "INDICATIVE_INTERNAL_ESTIMATE"
        if fmt == "pdf":
            assert r_rep.content.startswith(b"%PDF-")

    # Utility unit conversion endpoint
    r_conv = client.get(
        f"/api/v1/projects/{pid}/units/convert?value=1000&from_unit=MILLI_METRE&to_unit=METRE",
        headers=hdr,
    )
    assert r_conv.status_code == 200
    assert Decimal(r_conv.json()["converted_value"]) == Decimal("1")
