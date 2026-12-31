"""Unit tests for QTO extraction, Decimal BOQ pricing, schemas, and router contract."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.qto_cost.router import router
from app.modules.qto_cost.schemas import CostCatalogCreateRequest
from app.modules.qto_cost.service import (
    extract_quantities_from_elements,
    extract_quantities_with_report,
    price_qto_lines,
)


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
    assert by_metric["area"]["source"] == "IFC_QTO_PSET"

    assert by_metric["volume"]["quantity"] == Decimal("2.7000")
    assert by_metric["volume"]["unit"] == "m^3"
    assert by_metric["volume"]["source"] == "IFC_QTO_PSET"


def test_extract_skips_and_flags_missing_quantities_and_units() -> None:
    el_id = uuid.uuid4()
    elements = [
        {
            "element_id": el_id,
            "category": "Column",
            "storey_name": "Level 2",
            "qto_json": {
                "length": 350,  # Missing unit: must NOT guess
                "volume": None,  # Missing value: must NOT guess
            },
        }
    ]

    lines, flagged = extract_quantities_with_report(elements)

    assert len(lines) == 1
    assert lines[0]["metric_name"] == "count"
    assert lines[0]["quantity"] == Decimal("1.0000")

    reasons = {f["metric_name"]: f["reason"] for f in flagged}
    assert reasons["length"] == "MISSING_UNIT"
    assert reasons["area"] == "MISSING_QUANTITY"
    assert reasons["volume"] == "MISSING_OR_INVALID_VALUE"


def test_pricing_exact_decimal_arithmetic_and_unit_conversion() -> None:
    qto_lines = [
        {
            "id": uuid.uuid4(),
            "category": "Beam",
            "metric_name": "length",
            "quantity": Decimal("250"),
            "unit": "cm",
        },
        {
            "id": uuid.uuid4(),
            "category": "Column",
            "metric_name": "volume",
            "quantity": Decimal("1.2500"),
            "unit": "m^3",
        },
        {
            "id": uuid.uuid4(),
            "category": "Column",
            "metric_name": "count",
            "quantity": Decimal("3"),
            "unit": "count",
        },
    ]
    catalog_items = [
        {
            "id": uuid.uuid4(),
            "cost_code": "BM-01",
            "category": "Beam",
            "metric_name": "length",
            "unit": "m",
            "unit_rate": Decimal("10.10"),
        },
        {
            "id": uuid.uuid4(),
            "cost_code": "COL-VOL",
            "category": "Column",
            "metric_name": "volume",
            "unit": "m^3",
            "unit_rate": Decimal("100.3333"),
        },
        {
            "id": uuid.uuid4(),
            "cost_code": "COL-EA",
            "category": "Column",
            "metric_name": "count",
            "unit": "ea",
            "unit_rate": Decimal("0.10"),
        },
    ]

    result = price_qto_lines(qto_lines, catalog_items)

    assert result["priced_line_count"] == 3
    assert result["unpriced_line_count"] == 0
    assert result["unit_mismatch_count"] == 0

    lines_by_code = {line["cost_code"]: line for line in result["lines"]}
    # 2.5 m * 10.10 = 25.25
    assert lines_by_code["BM-01"]["converted_quantity"] == Decimal("2.5000")
    assert lines_by_code["BM-01"]["line_total"] == Decimal("25.25")
    # 1.25 * 100.3333 = 125.416625 -> 125.42 (ROUND_HALF_UP)
    assert lines_by_code["COL-VOL"]["line_total"] == Decimal("125.42")
    # 3 * 0.10 = 0.30 (exact Decimal, no binary float drift)
    assert lines_by_code["COL-EA"]["line_total"] == Decimal("0.30")
    assert result["total_priced_amount"] == Decimal("150.97")


def test_unmatched_items_flagged_unpriced_never_zero() -> None:
    qto_lines = [
        {
            "id": uuid.uuid4(),
            "category": "Slab",
            "metric_name": "volume",
            "quantity": Decimal("10.0000"),
            "unit": "m^3",
        },
        {
            "id": uuid.uuid4(),
            "category": "Door",
            "metric_name": "count",
            "quantity": Decimal("4.0000"),
            "unit": "count",
        },
    ]
    catalog_items = [
        {
            "id": uuid.uuid4(),
            "cost_code": "SLB-01",
            "category": "Slab",
            "metric_name": "volume",
            "unit": "m^3",
            "unit_rate": Decimal("150.00"),
        }
    ]

    result = price_qto_lines(qto_lines, catalog_items)

    assert result["priced_line_count"] == 1
    assert result["unpriced_line_count"] == 1
    assert result["unmatched_count"] == 1
    assert result["total_priced_amount"] == Decimal("1500.00")

    door_line = next(line for line in result["lines"] if line["category"] == "Door")
    assert door_line["pricing_status"] == "UNPRICED"
    assert door_line["unit_rate"] is None
    assert door_line["line_total"] is None
    assert door_line["line_total"] != Decimal("0")


def test_unit_mismatch_flagged_explicitly() -> None:
    qto_lines = [
        {
            "id": uuid.uuid4(),
            "category": "Wall",
            "metric_name": "area",
            "quantity": Decimal("25.0000"),
            "unit": "m^2",
        }
    ]
    catalog_items = [
        {
            "id": uuid.uuid4(),
            "cost_code": "WL-BAD",
            "category": "Wall",
            "metric_name": "area",
            "unit": "m^3",
            "unit_rate": Decimal("200.00"),
        }
    ]

    result = price_qto_lines(qto_lines, catalog_items)

    assert result["priced_line_count"] == 0
    assert result["unpriced_line_count"] == 1
    assert result["unit_mismatch_count"] == 1
    assert result["total_priced_amount"] == Decimal("0.00")

    wall_line = result["lines"][0]
    assert wall_line["pricing_status"] == "UNIT_MISMATCH"
    assert wall_line["unit_rate"] is None
    assert wall_line["line_total"] is None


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
    assert ("GET", "/api/v1/projects/{project_id}/revisions/{revision_id}/qto/lines") in route_map
    assert ("POST", "/api/v1/projects/{project_id}/cost-catalogs") in route_map
    assert (
        "POST",
        "/api/v1/projects/{project_id}/revisions/{revision_id}/cost-estimates",
    ) in route_map
