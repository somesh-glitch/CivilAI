"""Unit tests for the BIM module: parametric grid validation, IfcGrid, IFC4 export/re-import, and router contract."""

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
    _verify_exported_ifc_roundtrip,
    generate_concept_commercial_ifc4,
    parse_ifc_bytes,
)


def _sample_request(**overrides) -> ConceptBuildingRequest:
    base = {
        "name": "Apex Commercial Tower",
        "footprint_width_m": 18.0,
        "footprint_length_m": 12.0,
        "grid_spacing_x_m": 6.0,
        "grid_spacing_y_m": 4.0,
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

    # Missing grid definition
    with pytest.raises(ValidationError, match="grid input"):
        _sample_request(grid_spacing_x_m=None, bays_x=None)

    # Non-positive dimensions
    with pytest.raises(ValidationError):
        _sample_request(footprint_width_m=0.0)
    with pytest.raises(ValidationError):
        _sample_request(grid_spacing_x_m=-2.0)
    with pytest.raises(ValidationError):
        _sample_request(storey_count=0)
    with pytest.raises(ValidationError):
        _sample_request(slab_thickness_m=-0.1)

    # Inconsistent grid spacing (non-multiple of building dimension)
    with pytest.raises(ValidationError, match="inconsistent"):
        _sample_request(footprint_width_m=18.0, grid_spacing_x_m=5.0)
    with pytest.raises(ValidationError, match="cannot exceed"):
        _sample_request(footprint_length_m=12.0, grid_spacing_y_m=15.0)
    with pytest.raises(ValidationError, match="Inconsistent X-direction grid inputs"):
        _sample_request(footprint_width_m=18.0, grid_spacing_x_m=6.0, bays_x=4)

    # Member dimensions exceeding spacing or storey height
    with pytest.raises(ValidationError, match="column_width_m"):
        _sample_request(column_width_m=6.5)
    with pytest.raises(ValidationError, match="beam_width_m"):
        _sample_request(beam_width_m=4.5)
    with pytest.raises(ValidationError):
        _sample_request(storey_height_m=0.6, slab_thickness_m=0.2, beam_depth_m=0.5)


def test_concept_request_supports_legacy_bays_x_y_input() -> None:
    req = _sample_request(grid_spacing_x_m=None, grid_spacing_y_m=None, bays_x=3, bays_y=2)
    assert req.resolved_bays_x == 3
    assert req.resolved_bays_y == 2
    assert req.resolved_grid_spacing_x_m == pytest.approx(6.0)
    assert req.resolved_grid_spacing_y_m == pytest.approx(6.0)


def test_generate_concept_commercial_ifc4_structure_grid_geometry_units_and_provenance() -> None:
    req = _sample_request()
    ifc_bytes, summary = generate_concept_commercial_ifc4(req)

    # 18 / 6 = 3 bays X, 12 / 4 = 3 bays Y
    expected_cols = 3 * 4 * 4  # 48
    expected_beams = 3 * (3 * 4 + 4 * 3)  # 72
    expected_slabs = 3  # 3
    expected_total = expected_cols + expected_beams + expected_slabs  # 123

    assert summary["ifc_schema"] == "IFC4"
    assert summary["data_origin"] == PROVENANCE_TAG
    assert summary["validation_status"] == "NOT_RUN"
    assert summary["bays_x"] == 3
    assert summary["bays_y"] == 3
    assert summary["grid_spacing_x_m"] == 6.0
    assert summary["grid_spacing_y_m"] == 4.0
    assert summary["column_count"] == expected_cols
    assert summary["beam_count"] == expected_beams
    assert summary["slab_count"] == expected_slabs
    assert summary["element_count"] == expected_total
    assert summary["units"]["length_unit"] == "METRE"
    assert summary["export_verification"] == {
        "reopened_and_parsed": True,
        "schema_validation_issues": 0,
        "schema_validation_messages": [],
        "verified_element_count": expected_total,
        "verified_unique_global_ids": expected_total,
        "verified_storeys": 3,
        "verified_grid_u_axes": 4,
        "verified_grid_v_axes": 4,
    }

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
    assert len(ifc_file.by_type("IfcGrid")) == 1
    grid = ifc_file.by_type("IfcGrid")[0]
    assert [a.AxisTag for a in grid.UAxes] == ["A", "B", "C", "D"]
    assert [a.AxisTag for a in grid.VAxes] == ["1", "2", "3", "4"]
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


def test_parse_ifc_bytes_roundtrip_deterministic_hash_grid_and_modification_detection() -> None:
    req = _sample_request(
        footprint_width_m=12.0,
        footprint_length_m=6.0,
        grid_spacing_x_m=6.0,
        grid_spacing_y_m=6.0,
        storey_count=2,
        concrete_grade_label=None,
    )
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
    assert len(parsed_a["spatial_tree"]["grids"]) == 1
    parsed_grid = parsed_a["spatial_tree"]["grids"][0]
    assert [a["tag"] for a in parsed_grid["u_axes"]] == ["A", "B", "C"]
    assert [a["tag"] for a in parsed_grid["v_axes"]] == ["1", "2"]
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


def test_export_roundtrip_reports_mismatch_error() -> None:
    req = _sample_request(
        footprint_width_m=12.0,
        footprint_length_m=6.0,
        grid_spacing_x_m=6.0,
        grid_spacing_y_m=6.0,
        storey_count=1,
    )
    ifc_bytes, _ = generate_concept_commercial_ifc4(req)
    with pytest.raises(ValueError, match="mismatch"):
        _verify_exported_ifc_roundtrip(
            ifc_bytes,
            expected_element_gids={"FAKE_GLOBAL_ID": "IfcColumn"},
            expected_storey_count=1,
            expected_u_axes=3,
            expected_v_axes=2,
        )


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
