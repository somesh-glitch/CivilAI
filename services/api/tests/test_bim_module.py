"""Unit tests for the BIM module: IFC4 concept generator, parser, hashing, and router contract."""

from __future__ import annotations

import tempfile
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.pset
import ifcopenshell.util.element
import pytest
from pydantic import ValidationError

from app.modules.bim.router import router
from app.modules.bim.schemas import ConceptBuildingRequest
from app.modules.bim.service import (
    PROVENANCE_PSET_NAME,
    PROVENANCE_TAG,
    generate_concept_commercial_ifc4,
    parse_ifc_bytes,
)


def _sample_request(**overrides) -> ConceptBuildingRequest:
    base = {
        "name": "Apex Commercial Tower",
        "footprint_width_m": 18.0,
        "footprint_length_m": 12.0,
        "bays_x": 3,
        "bays_y": 2,
        "storey_count": 3,
        "storey_height_m": 3.6,
        "column_width_m": 0.45,
        "column_depth_m": 0.45,
        "beam_width_m": 0.30,
        "beam_depth_m": 0.55,
        "slab_thickness_m": 0.18,
        "concrete_grade_label": "M30",
    }
    base.update(overrides)
    return ConceptBuildingRequest(**base)


def test_concept_request_rejects_missing_and_invalid_dimensions() -> None:
    # Missing required fields (no hidden engineering defaults)
    with pytest.raises(ValidationError):
        ConceptBuildingRequest(name="Missing Params")  # type: ignore[call-arg]

    # Non-positive dimensions
    with pytest.raises(ValidationError):
        _sample_request(footprint_width_m=0.0)
    with pytest.raises(ValidationError):
        _sample_request(bays_x=0)
    with pytest.raises(ValidationError):
        _sample_request(storey_count=0)
    with pytest.raises(ValidationError):
        _sample_request(slab_thickness_m=-0.1)

    # Beam + slab exceeding storey height
    with pytest.raises(ValidationError):
        _sample_request(storey_height_m=0.6, slab_thickness_m=0.2, beam_depth_m=0.5)


def test_generate_concept_commercial_ifc4_structure_geometry_units_and_provenance() -> None:
    req = _sample_request()
    ifc_bytes, summary = generate_concept_commercial_ifc4(req)

    expected_cols = req.storey_count * (req.bays_x + 1) * (req.bays_y + 1)  # 3 * 4 * 3 = 36
    expected_beams = req.storey_count * (
        req.bays_x * (req.bays_y + 1) + (req.bays_x + 1) * req.bays_y
    )  # 3 * (9 + 8) = 51
    expected_slabs = req.storey_count  # 3
    expected_total = expected_cols + expected_beams + expected_slabs  # 90

    assert summary["ifc_schema"] == "IFC4"
    assert summary["data_origin"] == PROVENANCE_TAG
    assert summary["validation_status"] == "NOT_RUN"
    assert summary["column_count"] == expected_cols
    assert summary["beam_count"] == expected_beams
    assert summary["slab_count"] == expected_slabs
    assert summary["element_count"] == expected_total
    assert summary["units"]["length_unit"] == "METRE"

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        ifc_file = ifcopenshell.open(str(tmp_path))
    finally:
        tmp_path.unlink(missing_ok=True)

    assert ifc_file.schema == "IFC4"
    assert len(ifc_file.by_type("IfcProject")) == 1
    assert len(ifc_file.by_type("IfcSite")) == 1
    assert len(ifc_file.by_type("IfcBuilding")) == 1
    assert len(ifc_file.by_type("IfcBuildingStorey")) == req.storey_count
    assert len(ifc_file.by_type("IfcColumn")) == expected_cols
    assert len(ifc_file.by_type("IfcBeam")) == expected_beams
    assert len(ifc_file.by_type("IfcSlab")) == expected_slabs

    # Verify explicit SI METRE length unit
    len_units = [u for u in ifc_file.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT"]
    assert len(len_units) == 1
    assert len_units[0].Name == "METRE"
    assert len_units[0].Prefix is None

    # Verify every physical element has a real IfcExtrudedAreaSolid, provenance pset, and base QTO
    for cls_name, qto_name in (
        ("IfcColumn", "Qto_ColumnBaseQuantities"),
        ("IfcBeam", "Qto_BeamBaseQuantities"),
        ("IfcSlab", "Qto_SlabBaseQuantities"),
    ):
        for el in ifc_file.by_type(cls_name):
            assert el.ObjectPlacement is not None
            assert el.Representation is not None
            items = [
                item
                for rep in el.Representation.Representations
                for item in rep.Items
            ]
            assert any(item.is_a("IfcExtrudedAreaSolid") for item in items)

            psets = ifcopenshell.util.element.get_psets(el, psets_only=True)
            assert PROVENANCE_PSET_NAME in psets
            assert psets[PROVENANCE_PSET_NAME]["CivilAI_Provenance"] == PROVENANCE_TAG

            qtos = ifcopenshell.util.element.get_psets(el, qtos_only=True)
            assert qto_name in qtos
            assert qtos[qto_name]["GrossVolume"] > 0


def test_parse_ifc_bytes_roundtrip_deterministic_hash_and_modification_detection() -> None:
    req = _sample_request(bays_x=2, bays_y=1, storey_count=2, concrete_grade_label=None)
    ifc_bytes, summary = generate_concept_commercial_ifc4(req)

    parsed_a = parse_ifc_bytes(ifc_bytes)
    parsed_b = parse_ifc_bytes(ifc_bytes)

    assert parsed_a["ifc_schema"] == "IFC4"
    assert parsed_a["units"]["length_unit"] == "METRE"
    assert parsed_a["units"]["area_unit"] == "SQUARE_METRE"
    assert parsed_a["units"]["volume_unit"] == "CUBIC_METRE"
    assert len(parsed_a["elements"]) == summary["element_count"]
    assert parsed_a["counts_by_category"] == {
        "BEAM": summary["beam_count"],
        "COLUMN": summary["column_count"],
        "SLAB": summary["slab_count"],
    }
    assert len(parsed_a["spatial_tree"]["sites"]) == 1
    assert len(parsed_a["spatial_tree"]["sites"][0]["buildings"]) == 1
    assert len(parsed_a["spatial_tree"]["sites"][0]["buildings"][0]["storeys"]) == 2
    assert parsed_a["warnings"] == []

    # Verify GlobalId preservation, analytic AABBs, and deterministic properties_hash
    by_gid_a = {e["global_id"]: e for e in parsed_a["elements"]}
    by_gid_b = {e["global_id"]: e for e in parsed_b["elements"]}
    assert set(by_gid_a) == set(by_gid_b)
    for gid, el_a in by_gid_a.items():
        assert el_a["properties_hash"] == by_gid_b[gid]["properties_hash"]
        assert el_a["bbox_min_json"] is not None
        assert el_a["bbox_max_json"] is not None
        assert el_a["material_name"] is None  # no silent default when omitted
        assert el_a["properties_json"][PROVENANCE_PSET_NAME]["CivilAI_Provenance"] == PROVENANCE_TAG

    # Modify a single column property and confirm only that column's properties_hash changes
    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        ifc_mod = ifcopenshell.open(str(tmp_path))
        target_col = ifc_mod.by_type("IfcColumn")[0]
        target_gid = str(target_col.GlobalId)
        custom_pset = ifcopenshell.api.pset.add_pset(ifc_mod, product=target_col, name="Pset_Custom")
        ifcopenshell.api.pset.edit_pset(
            ifc_mod, pset=custom_pset, properties={"FireRating": "2HR"}
        )
        ifc_mod.write(str(tmp_path))
        modified_bytes = tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)

    parsed_mod = parse_ifc_bytes(modified_bytes)
    by_gid_mod = {e["global_id"]: e for e in parsed_mod["elements"]}
    assert set(by_gid_mod) == set(by_gid_a)

    changed_gids = [
        gid for gid, orig in by_gid_a.items() if orig["properties_hash"] != by_gid_mod[gid]["properties_hash"]
    ]
    assert changed_gids == [target_gid]


def test_parse_ifc_bytes_rejects_empty_and_corrupt_input() -> None:
    with pytest.raises(ValueError, match="empty"):
        parse_ifc_bytes(b"")
    with pytest.raises(ValueError, match="Failed to parse IFC"):
        parse_ifc_bytes(b"NOT AN IFC FILE")


def test_router_imports_and_exposes_expected_endpoints() -> None:
    prefix = "/api/v1/projects/{project_id}/revisions/{revision_id}/bim"
    assert router.prefix == prefix

    route_methods: dict[str, set[str]] = {}
    for route in router.routes:
        methods = set(getattr(route, "methods", set()))
        route_methods.setdefault(route.path, set()).update(methods)

    expected = {
        f"{prefix}/upload": "POST",
        f"{prefix}/generate-concept": "POST",
        f"{prefix}/model": "GET",
        f"{prefix}/artifact": "GET",
    }
    for path, method in expected.items():
        assert path in route_methods, f"Missing route path: {path}"
        assert method in route_methods[path], f"Missing method {method} on {path}"
