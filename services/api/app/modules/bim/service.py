"""Real IfcOpenShell IFC4 concept generator, IFC parser, and revision-stable persistence."""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import ifcopenshell.util.element
import ifcopenshell.util.placement
import ifcopenshell.util.unit
import ifcopenshell.validate
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import CivilAIError
from app.core.ids import new_uuid7
from app.modules.bim.models import BimModel
from app.modules.bim.schemas import BimRevisionSyncSummary, ConceptBuildingRequest
from app.modules.projects.models import (
    Artifact,
    Element,
    ElementExternalRef,
    ElementVersion,
    ProjectRevision,
)
from app.shared.enums import DataOrigin, ElementChangeType, ModuleName, ValidationStatus
from app.shared.storage import write_artifact_bytes

SUPPORTED_IFC_CLASS_TO_CATEGORY: dict[str, str] = {
    "IfcColumn": "COLUMN",
    "IfcBeam": "BEAM",
    "IfcSlab": "SLAB",
    "IfcWall": "WALL",
    "IfcFooting": "FOOTING",
    "IfcWindow": "WINDOW",
    "IfcDoor": "DOOR",
    "IfcStair": "STAIR",
}

PROVENANCE_PSET_NAME = "Pset_CivilAI_Provenance"
PROVENANCE_TAG = DataOrigin.PARAMETRIC_GENERATOR_UNVERIFIED.value


def _json_safe(value: Any) -> Any:
    """Convert IfcOpenShell values into deterministic JSON-serializable primitives."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 6)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items() if k != "id"}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


def _clean_psets(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Strip internal STEP entity ids and normalize values for stable hashing."""
    if not raw:
        return {}
    cleaned: dict[str, Any] = {}
    for pset_name, entries in sorted(raw.items()):
        if not isinstance(entries, dict):
            continue
        cleaned[str(pset_name)] = {
            str(k): _json_safe(v) for k, v in sorted(entries.items()) if k != "id"
        }
    return cleaned


def compute_properties_hash(
    *,
    ifc_class: str,
    name: str | None,
    storey_name: str | None,
    material_name: str | None,
    properties_json: dict[str, Any],
    qto_json: dict[str, Any],
) -> str:
    """Deterministic SHA-256 hash of canonical element metadata, properties, and QTOs."""
    payload = {
        "ifc_class": ifc_class,
        "name": name,
        "storey_name": storey_name,
        "material_name": material_name,
        "properties_json": properties_json,
        "qto_json": qto_json,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _compute_geometry_hash(
    *,
    bbox_min: list[float] | None,
    bbox_max: list[float] | None,
    matrix: list[list[float]] | None,
) -> str | None:
    if bbox_min is None and bbox_max is None and matrix is None:
        return None
    payload = {
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "matrix": [[round(float(v), 6) for v in row] for row in matrix] if matrix else None,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _placement_matrix(x: float, y: float, z: float) -> list[list[float]]:
    return [
        [1.0, 0.0, 0.0, x],
        [0.0, 1.0, 0.0, y],
        [0.0, 0.0, 1.0, z],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _beam_x_matrix(x: float, y: float, z: float) -> list[list[float]]:
    """Right-handed basis mapping local +Z -> world +X, local +X -> world +Y, local +Y -> world +Z."""
    return [
        [0.0, 0.0, 1.0, x],
        [1.0, 0.0, 0.0, y],
        [0.0, 1.0, 0.0, z],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _beam_y_matrix(x: float, y: float, z: float) -> list[list[float]]:
    """Right-handed basis mapping local +Z -> world +Y, local +X -> world -X, local +Y -> world +Z."""
    return [
        [-1.0, 0.0, 0.0, x],
        [0.0, 0.0, 1.0, y],
        [0.0, 1.0, 0.0, z],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _add_extruded_box_representation(
    model: ifcopenshell.file,
    *,
    body_context: Any,
    width_x: float,
    depth_y: float,
    height_z: float,
) -> Any:
    """Create a real IFC4 IfcExtrudedAreaSolid centered on local XY and extruded along +Z."""
    origin = model.createIfcCartesianPoint((0.0, 0.0))
    ref_dir = model.createIfcDirection((1.0, 0.0))
    profile_pos = model.createIfcAxis2Placement2D(origin, ref_dir)
    profile = model.createIfcRectangleProfileDef(
        ProfileType="AREA",
        ProfileName=f"Rect_{width_x:.3f}x{depth_y:.3f}",
        Position=profile_pos,
        XDim=float(width_x),
        YDim=float(depth_y),
    )
    solid_pos = model.createIfcAxis2Placement3D(
        model.createIfcCartesianPoint((0.0, 0.0, 0.0)),
        model.createIfcDirection((0.0, 0.0, 1.0)),
        model.createIfcDirection((1.0, 0.0, 0.0)),
    )
    extruded_solid = model.createIfcExtrudedAreaSolid(
        SweptArea=profile,
        Position=solid_pos,
        ExtrudedDirection=model.createIfcDirection((0.0, 0.0, 1.0)),
        Depth=float(height_z),
    )
    return model.createIfcShapeRepresentation(
        ContextOfItems=body_context,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[extruded_solid],
    )


def _attach_provenance_pset(
    model: ifcopenshell.file,
    product: Any,
    *,
    concrete_grade_label: str | None,
) -> None:
    pset = ifcopenshell.api.pset.add_pset(model, product=product, name=PROVENANCE_PSET_NAME)
    props: dict[str, Any] = {
        "CivilAI_Provenance": PROVENANCE_TAG,
        "ValidationStatus": ValidationStatus.NOT_RUN.value,
        "IsStructuralDesignVerified": False,
    }
    if concrete_grade_label:
        props["ConcreteGradeLabel"] = concrete_grade_label
    ifcopenshell.api.pset.edit_pset(model, pset=pset, properties=props)


def _grid_axis_letter(index: int) -> str:
    """Convert 0-based index to Excel-style structural grid label (A, B, ..., Z, AA, AB...)."""
    n = index
    chars: list[str] = []
    while True:
        chars.append(chr(ord("A") + (n % 26)))
        n = (n // 26) - 1
        if n < 0:
            break
    return "".join(reversed(chars))


def _create_structural_grid(
    model: ifcopenshell.file,
    *,
    name: str,
    model_context: Any,
    ground_storey: Any,
    x_coords: list[float],
    y_coords: list[float],
    concrete_grade_label: str | None,
) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]]]:
    """Create a schema-valid IFC4 IfcGrid with UAxes (X lines, A/B/C...) and VAxes (Y lines, 1/2/3...)."""
    foot_context = ifcopenshell.api.context.add_context(
        model,
        context_type="Plan",
        context_identifier="FootPrint",
        target_view="PLAN_VIEW",
        parent=model_context,
    )
    max_x = x_coords[-1]
    max_y = y_coords[-1]

    u_axes_entities: list[Any] = []
    u_axes_meta: list[dict[str, Any]] = []
    for i, x in enumerate(x_coords):
        tag = _grid_axis_letter(i)
        p1 = model.createIfcCartesianPoint((float(x), 0.0))
        p2 = model.createIfcCartesianPoint((float(x), float(max_y)))
        curve = model.createIfcPolyline([p1, p2])
        axis = model.createIfcGridAxis(AxisTag=tag, AxisCurve=curve, SameSense=True)
        u_axes_entities.append(axis)
        u_axes_meta.append({"tag": tag, "coord_m": round(float(x), 6), "start": [round(float(x), 6), 0.0], "end": [round(float(x), 6), round(float(max_y), 6)]})

    v_axes_entities: list[Any] = []
    v_axes_meta: list[dict[str, Any]] = []
    for j, y in enumerate(y_coords):
        tag = str(j + 1)
        p1 = model.createIfcCartesianPoint((0.0, float(y)))
        p2 = model.createIfcCartesianPoint((float(max_x), float(y)))
        curve = model.createIfcPolyline([p1, p2])
        axis = model.createIfcGridAxis(AxisTag=tag, AxisCurve=curve, SameSense=True)
        v_axes_entities.append(axis)
        v_axes_meta.append({"tag": tag, "coord_m": round(float(y), 6), "start": [0.0, round(float(y), 6)], "end": [round(float(max_x), 6), round(float(y), 6)]})

    grid = ifcopenshell.api.root.create_entity(
        model,
        ifc_class="IfcGrid",
        name=f"{name} Structural Grid",
    )
    grid.UAxes = u_axes_entities
    grid.VAxes = v_axes_entities
    grid_rep = model.createIfcShapeRepresentation(
        ContextOfItems=foot_context,
        RepresentationIdentifier="FootPrint",
        RepresentationType="GeometricCurveSet",
        Items=[
            model.createIfcGeometricCurveSet(
                [ax.AxisCurve for ax in (*u_axes_entities, *v_axes_entities)]
            )
        ],
    )
    ifcopenshell.api.geometry.assign_representation(model, product=grid, representation=grid_rep)
    ifcopenshell.api.geometry.edit_object_placement(
        model, product=grid, matrix=_placement_matrix(0.0, 0.0, 0.0)
    )
    ifcopenshell.api.spatial.assign_container(
        model, products=[grid], relating_structure=ground_storey
    )
    _attach_provenance_pset(model, grid, concrete_grade_label=concrete_grade_label)
    return grid, u_axes_meta, v_axes_meta


def _verify_exported_ifc_roundtrip(
    ifc_bytes: bytes,
    *,
    expected_element_gids: dict[str, str],
    expected_storey_count: int,
    expected_u_axes: int,
    expected_v_axes: int,
) -> dict[str, Any]:
    """Re-open exported IFC bytes, run schema validation, and confirm element types and IDs."""
    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        reopened = ifcopenshell.open(str(tmp_path))
        logger = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(reopened, logger)
        issue_messages = [
            str(stmt.get("message", stmt)) for stmt in (logger.statements or [])
        ]

        found_gids: dict[str, str] = {}
        for cls_name in ("IfcColumn", "IfcBeam", "IfcSlab"):
            for entity in reopened.by_type(cls_name):
                gid = str(entity.GlobalId)
                if gid in found_gids:
                    raise ValueError(f"Duplicate GlobalId '{gid}' detected on re-import.")
                found_gids[gid] = str(entity.is_a())

        if found_gids != expected_element_gids:
            missing = set(expected_element_gids) - set(found_gids)
            extra = set(found_gids) - set(expected_element_gids)
            raise ValueError(
                f"Re-imported IFC element IDs/types mismatch: missing={len(missing)}, extra={len(extra)}."
            )

        storeys = reopened.by_type("IfcBuildingStorey")
        if len(storeys) != expected_storey_count:
            raise ValueError(
                f"Re-imported IFC storey count mismatch: expected {expected_storey_count}, got {len(storeys)}."
            )

        grids = reopened.by_type("IfcGrid")
        u_count = len(grids[0].UAxes or ()) if grids else 0
        v_count = len(grids[0].VAxes or ()) if grids else 0
        if not grids or u_count != expected_u_axes or v_count != expected_v_axes:
            raise ValueError(
                f"Re-imported IFC structural grid mismatch: grids={len(grids)}, "
                f"UAxes={u_count} (expected {expected_u_axes}), VAxes={v_count} (expected {expected_v_axes})."
            )

        if issue_messages:
            raise ValueError(
                f"IFC4 schema validation reported {len(issue_messages)} issue(s): {issue_messages[:3]}"
            )

        return {
            "reopened_and_parsed": True,
            "schema_validation_issues": len(issue_messages),
            "schema_validation_messages": issue_messages,
            "verified_element_count": len(found_gids),
            "verified_unique_global_ids": len(set(found_gids)),
            "verified_storeys": len(storeys),
            "verified_grid_u_axes": u_count,
            "verified_grid_v_axes": v_count,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


def generate_concept_commercial_ifc4(req: ConceptBuildingRequest) -> tuple[bytes, dict[str, Any]]:
    """Generate a valid IFC4 commercial building RC grid/frame from explicit user dimensions.

    Returns ``(ifc_bytes, summary_dict)``.
    Every element carries real ``IfcExtrudedAreaSolid`` 3D geometry in metric SI units (METRE),
    explicit provenance tags (``CivilAI_Provenance = PARAMETRIC_GENERATOR_UNVERIFIED``),
    and base quantities (``Qto_ColumnBaseQuantities``, ``Qto_BeamBaseQuantities``, ``Qto_SlabBaseQuantities``).
    """
    model = ifcopenshell.api.project.create_file(version="IFC4")

    # Spatial hierarchy root must exist before assigning units in IFC4
    project = ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name=req.name)

    # Explicit metric SI units (no prefix = METRE, SQUARE_METRE, CUBIC_METRE)
    length_unit = ifcopenshell.api.unit.add_si_unit(model, unit_type="LENGTHUNIT")
    area_unit = ifcopenshell.api.unit.add_si_unit(model, unit_type="AREAUNIT")
    volume_unit = ifcopenshell.api.unit.add_si_unit(model, unit_type="VOLUMEUNIT")
    ifcopenshell.api.unit.assign_unit(model, units=[length_unit, area_unit, volume_unit])

    model_context = ifcopenshell.api.context.add_context(model, context_type="Model")
    body_context = ifcopenshell.api.context.add_context(
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=model_context,
    )

    site = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name=f"{req.name} Site")
    building = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuilding", name=req.name)
    ifcopenshell.api.aggregate.assign_object(model, products=[site], relating_object=project)
    ifcopenshell.api.aggregate.assign_object(model, products=[building], relating_object=site)
    ifcopenshell.api.geometry.edit_object_placement(model, product=site, matrix=_placement_matrix(0, 0, 0))
    ifcopenshell.api.geometry.edit_object_placement(model, product=building, matrix=_placement_matrix(0, 0, 0))
    _attach_provenance_pset(model, building, concrete_grade_label=req.concrete_grade_label)

    # Optional explicit user-supplied material label (never defaulted silently)
    material = None
    if req.concrete_grade_label:
        material = ifcopenshell.api.material.add_material(
            model, name=req.concrete_grade_label, category="concrete"
        )

    bays_x = req.resolved_bays_x
    bays_y = req.resolved_bays_y
    bay_x = req.resolved_grid_spacing_x_m
    bay_y = req.resolved_grid_spacing_y_m
    x_coords = [i * bay_x for i in range(bays_x + 1)]
    y_coords = [j * bay_y for j in range(bays_y + 1)]
    col_height = req.storey_height_m - req.slab_thickness_m
    beam_z_offset = req.storey_height_m - req.slab_thickness_m - (req.beam_depth_m / 2.0)
    slab_z_offset = req.storey_height_m - req.slab_thickness_m

    column_count = 0
    beam_count = 0
    slab_count = 0
    total_concrete_volume_m3 = 0.0
    expected_element_gids: dict[str, str] = {}
    ground_storey = None

    col_area = req.column_width_m * req.column_depth_m
    col_volume = col_area * col_height
    beam_area = req.beam_width_m * req.beam_depth_m
    slab_area = req.footprint_width_m * req.footprint_length_m
    slab_volume = slab_area * req.slab_thickness_m

    for s in range(req.storey_count):
        elevation = s * req.storey_height_m
        level_num = s + 1
        storey = ifcopenshell.api.root.create_entity(
            model, ifc_class="IfcBuildingStorey", name=f"Level {level_num}"
        )
        storey.Elevation = float(elevation)
        ifcopenshell.api.aggregate.assign_object(model, products=[storey], relating_object=building)
        ifcopenshell.api.geometry.edit_object_placement(
            model, product=storey, matrix=_placement_matrix(0.0, 0.0, elevation)
        )
        if ground_storey is None:
            ground_storey = storey

        # Columns at every grid intersection
        for i, x in enumerate(x_coords):
            for j, y in enumerate(y_coords):
                col = ifcopenshell.api.root.create_entity(
                    model,
                    ifc_class="IfcColumn",
                    name=f"C-L{level_num}-{_grid_axis_letter(i)}{j + 1}",
                )
                ifcopenshell.api.spatial.assign_container(
                    model, products=[col], relating_structure=storey
                )
                ifcopenshell.api.geometry.edit_object_placement(
                    model,
                    product=col,
                    matrix=_placement_matrix(x, y, elevation),
                )
                rep = _add_extruded_box_representation(
                    model,
                    body_context=body_context,
                    width_x=req.column_width_m,
                    depth_y=req.column_depth_m,
                    height_z=col_height,
                )
                ifcopenshell.api.geometry.assign_representation(model, product=col, representation=rep)
                if material is not None:
                    ifcopenshell.api.material.assign_material(model, products=[col], material=material)
                _attach_provenance_pset(model, col, concrete_grade_label=req.concrete_grade_label)
                qto = ifcopenshell.api.pset.add_qto(model, product=col, name="Qto_ColumnBaseQuantities")
                ifcopenshell.api.pset.edit_qto(
                    model,
                    qto=qto,
                    properties={
                        "Length": round(col_height, 6),
                        "CrossSectionArea": round(col_area, 6),
                        "GrossVolume": round(col_volume, 6),
                        "NetVolume": round(col_volume, 6),
                    },
                )
                expected_element_gids[str(col.GlobalId)] = "IfcColumn"
                column_count += 1
                total_concrete_volume_m3 += col_volume

        # Beams along X
        beam_x_vol = beam_area * bay_x
        for j, y in enumerate(y_coords):
            for i in range(bays_x):
                beam = ifcopenshell.api.root.create_entity(
                    model,
                    ifc_class="IfcBeam",
                    name=f"BX-L{level_num}-G{j + 1}-{_grid_axis_letter(i)}{_grid_axis_letter(i + 1)}",
                )
                ifcopenshell.api.spatial.assign_container(
                    model, products=[beam], relating_structure=storey
                )
                ifcopenshell.api.geometry.edit_object_placement(
                    model,
                    product=beam,
                    matrix=_beam_x_matrix(x_coords[i], y, elevation + beam_z_offset),
                )
                rep = _add_extruded_box_representation(
                    model,
                    body_context=body_context,
                    width_x=req.beam_width_m,
                    depth_y=req.beam_depth_m,
                    height_z=bay_x,
                )
                ifcopenshell.api.geometry.assign_representation(model, product=beam, representation=rep)
                if material is not None:
                    ifcopenshell.api.material.assign_material(model, products=[beam], material=material)
                _attach_provenance_pset(model, beam, concrete_grade_label=req.concrete_grade_label)
                qto = ifcopenshell.api.pset.add_qto(model, product=beam, name="Qto_BeamBaseQuantities")
                ifcopenshell.api.pset.edit_qto(
                    model,
                    qto=qto,
                    properties={
                        "Length": round(bay_x, 6),
                        "CrossSectionArea": round(beam_area, 6),
                        "GrossVolume": round(beam_x_vol, 6),
                        "NetVolume": round(beam_x_vol, 6),
                    },
                )
                expected_element_gids[str(beam.GlobalId)] = "IfcBeam"
                beam_count += 1
                total_concrete_volume_m3 += beam_x_vol

        # Beams along Y
        beam_y_vol = beam_area * bay_y
        for i, x in enumerate(x_coords):
            for j in range(bays_y):
                beam = ifcopenshell.api.root.create_entity(
                    model,
                    ifc_class="IfcBeam",
                    name=f"BY-L{level_num}-{_grid_axis_letter(i)}-{j + 1}{j + 2}",
                )
                ifcopenshell.api.spatial.assign_container(
                    model, products=[beam], relating_structure=storey
                )
                ifcopenshell.api.geometry.edit_object_placement(
                    model,
                    product=beam,
                    matrix=_beam_y_matrix(x, y_coords[j], elevation + beam_z_offset),
                )
                rep = _add_extruded_box_representation(
                    model,
                    body_context=body_context,
                    width_x=req.beam_width_m,
                    depth_y=req.beam_depth_m,
                    height_z=bay_y,
                )
                ifcopenshell.api.geometry.assign_representation(model, product=beam, representation=rep)
                if material is not None:
                    ifcopenshell.api.material.assign_material(model, products=[beam], material=material)
                _attach_provenance_pset(model, beam, concrete_grade_label=req.concrete_grade_label)
                qto = ifcopenshell.api.pset.add_qto(model, product=beam, name="Qto_BeamBaseQuantities")
                ifcopenshell.api.pset.edit_qto(
                    model,
                    qto=qto,
                    properties={
                        "Length": round(bay_y, 6),
                        "CrossSectionArea": round(beam_area, 6),
                        "GrossVolume": round(beam_y_vol, 6),
                        "NetVolume": round(beam_y_vol, 6),
                    },
                )
                expected_element_gids[str(beam.GlobalId)] = "IfcBeam"
                beam_count += 1
                total_concrete_volume_m3 += beam_y_vol

        # Floor/roof slab spanning the full footprint at top of storey
        slab = ifcopenshell.api.root.create_entity(
            model,
            ifc_class="IfcSlab",
            name=f"S-L{level_num}",
        )
        slab.PredefinedType = "ROOF" if level_num == req.storey_count else "FLOOR"
        ifcopenshell.api.spatial.assign_container(model, products=[slab], relating_structure=storey)
        ifcopenshell.api.geometry.edit_object_placement(
            model,
            product=slab,
            matrix=_placement_matrix(
                req.footprint_width_m / 2.0,
                req.footprint_length_m / 2.0,
                elevation + slab_z_offset,
            ),
        )
        rep = _add_extruded_box_representation(
            model,
            body_context=body_context,
            width_x=req.footprint_width_m,
            depth_y=req.footprint_length_m,
            height_z=req.slab_thickness_m,
        )
        ifcopenshell.api.geometry.assign_representation(model, product=slab, representation=rep)
        if material is not None:
            ifcopenshell.api.material.assign_material(model, products=[slab], material=material)
        _attach_provenance_pset(model, slab, concrete_grade_label=req.concrete_grade_label)
        qto = ifcopenshell.api.pset.add_qto(model, product=slab, name="Qto_SlabBaseQuantities")
        ifcopenshell.api.pset.edit_qto(
            model,
            qto=qto,
            properties={
                "Width": round(req.footprint_width_m, 6),
                "Length": round(req.footprint_length_m, 6),
                "Depth": round(req.slab_thickness_m, 6),
                "GrossArea": round(slab_area, 6),
                "NetArea": round(slab_area, 6),
                "GrossVolume": round(slab_volume, 6),
                "NetVolume": round(slab_volume, 6),
            },
        )
        expected_element_gids[str(slab.GlobalId)] = "IfcSlab"
        slab_count += 1
        total_concrete_volume_m3 += slab_volume

    # Genuine IFC4 structural grid (UAxes: A, B, C... along Y at X coordinates; VAxes: 1, 2, 3... along X at Y coordinates)
    assert ground_storey is not None
    grid_entity, u_axes_meta, v_axes_meta = _create_structural_grid(
        model,
        name=req.name,
        model_context=model_context,
        ground_storey=ground_storey,
        x_coords=x_coords,
        y_coords=y_coords,
        concrete_grade_label=req.concrete_grade_label,
    )

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        model.write(str(tmp_path))
        ifc_bytes = tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)

    # Re-open the exported IFC binary and verify schema validity, element types, GlobalIds, storeys, and grid
    export_verification = _verify_exported_ifc_roundtrip(
        ifc_bytes,
        expected_element_gids=expected_element_gids,
        expected_storey_count=req.storey_count,
        expected_u_axes=len(u_axes_meta),
        expected_v_axes=len(v_axes_meta),
    )

    summary = {
        "ifc_schema": model.schema,
        "data_origin": PROVENANCE_TAG,
        "validation_status": ValidationStatus.NOT_RUN.value,
        "name": req.name,
        "footprint_width_m": req.footprint_width_m,
        "footprint_length_m": req.footprint_length_m,
        "grid_spacing_x_m": round(bay_x, 4),
        "grid_spacing_y_m": round(bay_y, 4),
        "bays_x": bays_x,
        "bays_y": bays_y,
        "bay_spacing_x_m": round(bay_x, 4),
        "bay_spacing_y_m": round(bay_y, 4),
        "grid_global_id": str(grid_entity.GlobalId),
        "grid_u_axes": u_axes_meta,
        "grid_v_axes": v_axes_meta,
        "storey_count": req.storey_count,
        "storey_height_m": req.storey_height_m,
        "total_height_m": round(req.storey_count * req.storey_height_m, 4),
        "gross_floor_area_m2": round(slab_area * req.storey_count, 4),
        "column_count": column_count,
        "beam_count": beam_count,
        "slab_count": slab_count,
        "element_count": column_count + beam_count + slab_count,
        "estimated_concrete_volume_m3": round(total_concrete_volume_m3, 4),
        "concrete_grade_label": req.concrete_grade_label,
        "units": {"length_unit": "METRE", "area_unit": "SQUARE_METRE", "volume_unit": "CUBIC_METRE"},
        "parser_engine": f"ifcopenshell=={ifcopenshell.version}",
        "export_verification": export_verification,
    }
    return ifc_bytes, summary


def _extract_unit_name(ifc_file: ifcopenshell.file, unit_type: str) -> str | None:
    unit = ifcopenshell.util.unit.get_project_unit(ifc_file, unit_type)
    if unit is None:
        return None
    prefix = getattr(unit, "Prefix", None)
    name = getattr(unit, "Name", None)
    if name:
        return f"{prefix}_{name}" if prefix else str(name)
    return None


def _extract_material_name(element: Any) -> str | None:
    mat = ifcopenshell.util.element.get_material(element)
    if mat is None:
        return None
    if hasattr(mat, "Name") and mat.Name:
        return str(mat.Name)
    if mat.is_a("IfcMaterialLayerSetUsage") and mat.ForLayerSet:
        layer_set = mat.ForLayerSet
        if getattr(layer_set, "LayerSetName", None):
            return str(layer_set.LayerSetName)
        layers = getattr(layer_set, "MaterialLayers", None) or []
        names = [str(ly.Material.Name) for ly in layers if ly.Material and ly.Material.Name]
        return ", ".join(names) if names else None
    if mat.is_a("IfcMaterialList"):
        names = [str(m.Name) for m in (mat.Materials or []) if m.Name]
        return ", ".join(names) if names else None
    return None


def _extract_extruded_rect_aabb(
    element: Any,
    matrix: list[list[float]] | None,
) -> tuple[list[float] | None, list[float] | None]:
    """Compute world AABB analytically for simple IfcExtrudedAreaSolid + IfcRectangleProfileDef."""
    if matrix is None:
        return None, None
    rep = getattr(element, "Representation", None)
    if rep is None:
        return None, None
    for shape_rep in rep.Representations or []:
        if getattr(shape_rep, "RepresentationIdentifier", None) != "Body":
            continue
        for item in shape_rep.Items or []:
            if not item.is_a("IfcExtrudedAreaSolid"):
                continue
            swept = item.SweptArea
            if swept is None or not swept.is_a("IfcRectangleProfileDef"):
                continue
            hx = float(swept.XDim) / 2.0
            hy = float(swept.YDim) / 2.0
            depth = float(item.Depth)
            direction = item.ExtrudedDirection.DirectionRatios
            dz = depth if (len(direction) >= 3 and direction[2] >= 0) else -depth
            z_lo, z_hi = (0.0, dz) if dz >= 0 else (dz, 0.0)
            local_corners = [
                (sx, sy, sz)
                for sx in (-hx, hx)
                for sy in (-hy, hy)
                for sz in (z_lo, z_hi)
            ]
            world_pts = []
            for lx, ly, lz in local_corners:
                wx = matrix[0][0] * lx + matrix[0][1] * ly + matrix[0][2] * lz + matrix[0][3]
                wy = matrix[1][0] * lx + matrix[1][1] * ly + matrix[1][2] * lz + matrix[1][3]
                wz = matrix[2][0] * lx + matrix[2][1] * ly + matrix[2][2] * lz + matrix[2][3]
                world_pts.append((wx, wy, wz))
            xs = [p[0] for p in world_pts]
            ys = [p[1] for p in world_pts]
            zs = [p[2] for p in world_pts]
            return (
                [round(min(xs), 6), round(min(ys), 6), round(min(zs), 6)],
                [round(max(xs), 6), round(max(ys), 6), round(max(zs), 6)],
            )
    return None, None


def _extract_grid_axes(axes: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for axis in axes or []:
        tag = str(axis.AxisTag) if getattr(axis, "AxisTag", None) else "?"
        curve = getattr(axis, "AxisCurve", None)
        points: list[list[float]] = []
        if curve is not None and curve.is_a("IfcPolyline"):
            for pt in curve.Points or []:
                coords = list(pt.Coordinates)
                points.append([round(float(c), 6) for c in coords[:2]])
        entry: dict[str, Any] = {"tag": tag}
        if len(points) >= 2:
            entry["start"] = points[0]
            entry["end"] = points[-1]
        result.append(entry)
    return result


def _extract_grids(ifc_file: ifcopenshell.file) -> list[dict[str, Any]]:
    grids: list[dict[str, Any]] = []
    for grid in ifc_file.by_type("IfcGrid"):
        grids.append(
            {
                "global_id": str(grid.GlobalId),
                "name": str(grid.Name) if getattr(grid, "Name", None) else None,
                "u_axes": _extract_grid_axes(getattr(grid, "UAxes", None)),
                "v_axes": _extract_grid_axes(getattr(grid, "VAxes", None)),
            }
        )
    return grids


def _build_spatial_tree(
    ifc_file: ifcopenshell.file,
    storey_element_counts: Counter[str],
    warnings: list[str],
) -> dict[str, Any]:
    projects = ifc_file.by_type("IfcProject")
    if not projects:
        warnings.append("Missing IfcProject entity in IFC file.")
        return {"project": None, "sites": []}

    project = projects[0]
    sites_payload: list[dict[str, Any]] = []
    sites = ifc_file.by_type("IfcSite")
    if not sites:
        warnings.append("Missing IfcSite entity in IFC file.")

    for site in sites:
        buildings_payload: list[dict[str, Any]] = []
        rel_buildings = [
            obj
            for rel in (getattr(site, "IsDecomposedBy", None) or [])
            for obj in (getattr(rel, "RelatedObjects", None) or [])
            if obj.is_a("IfcBuilding")
        ]
        for bldg in rel_buildings:
            storeys_payload: list[dict[str, Any]] = []
            rel_storeys = [
                obj
                for rel in (getattr(bldg, "IsDecomposedBy", None) or [])
                for obj in (getattr(rel, "RelatedObjects", None) or [])
                if obj.is_a("IfcBuildingStorey")
            ]
            rel_storeys.sort(key=lambda st: float(st.Elevation or 0.0))
            for st in rel_storeys:
                st_name = str(st.Name) if st.Name else str(st.GlobalId)
                storeys_payload.append(
                    {
                        "global_id": str(st.GlobalId),
                        "name": st_name,
                        "elevation": float(st.Elevation) if st.Elevation is not None else None,
                        "element_count": int(storey_element_counts.get(st_name, 0)),
                    }
                )
            buildings_payload.append(
                {
                    "global_id": str(bldg.GlobalId),
                    "name": str(bldg.Name) if bldg.Name else None,
                    "storeys": storeys_payload,
                }
            )
        sites_payload.append(
            {
                "global_id": str(site.GlobalId),
                "name": str(site.Name) if site.Name else None,
                "buildings": buildings_payload,
            }
        )

    if not ifc_file.by_type("IfcBuilding"):
        warnings.append("Missing IfcBuilding entity in IFC file.")
    if not ifc_file.by_type("IfcBuildingStorey"):
        warnings.append("Missing IfcBuildingStorey entity in IFC file.")

    return {
        "project": {
            "global_id": str(project.GlobalId),
            "name": str(project.Name) if project.Name else None,
        },
        "sites": sites_payload,
        "grids": _extract_grids(ifc_file),
    }


def _resolve_category(element: Any, queried_class: str) -> str:
    cls_name = str(element.is_a())
    if cls_name in SUPPORTED_IFC_CLASS_TO_CATEGORY:
        return SUPPORTED_IFC_CLASS_TO_CATEGORY[cls_name]
    return SUPPORTED_IFC_CLASS_TO_CATEGORY[queried_class]


def parse_ifc_bytes(data: bytes) -> dict[str, Any]:
    """Parse raw IFC bytes using IfcOpenShell without mutating any DB or storage state."""
    if not data or not data.strip():
        raise ValueError("IFC payload is empty.")

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)

    try:
        try:
            ifc_file = ifcopenshell.open(str(tmp_path))
        except Exception as exc:
            raise ValueError(f"Failed to parse IFC file: {exc}") from exc

        warnings: list[str] = []
        length_unit = _extract_unit_name(ifc_file, "LENGTHUNIT")
        area_unit = _extract_unit_name(ifc_file, "AREAUNIT")
        volume_unit = _extract_unit_name(ifc_file, "VOLUMEUNIT")
        if length_unit is None:
            warnings.append("No explicit LENGTHUNIT assigned in IFC project.")

        seen_global_ids: set[str] = set()
        seen_step_ids: set[int] = set()
        elements: list[dict[str, Any]] = []
        storey_counts: Counter[str] = Counter()
        category_counts: Counter[str] = Counter()

        for queried_class in SUPPORTED_IFC_CLASS_TO_CATEGORY:
            for el in ifc_file.by_type(queried_class):
                step_id = int(el.id())
                if step_id in seen_step_ids:
                    continue
                seen_step_ids.add(step_id)

                global_id = getattr(el, "GlobalId", None)
                if not global_id:
                    warnings.append(f"Skipping {el.is_a()} #{step_id} with missing GlobalId.")
                    continue
                global_id_str = str(global_id)
                if global_id_str in seen_global_ids:
                    warnings.append(f"Duplicate GlobalId '{global_id_str}' detected; skipping duplicate.")
                    continue
                seen_global_ids.add(global_id_str)

                ifc_class = str(el.is_a())
                category = _resolve_category(el, queried_class)
                name = str(el.Name) if getattr(el, "Name", None) else None

                container = ifcopenshell.util.element.get_container(el)
                storey_name: str | None = None
                if container is not None and container.is_a("IfcBuildingStorey"):
                    storey_name = str(container.Name) if container.Name else str(container.GlobalId)
                    storey_counts[storey_name] += 1
                else:
                    warnings.append(f"Element {global_id_str} ({ifc_class}) is not contained in an IfcBuildingStorey.")

                material_name = _extract_material_name(el)
                properties_json = _clean_psets(
                    ifcopenshell.util.element.get_psets(el, psets_only=True)
                )
                qto_json = _clean_psets(
                    ifcopenshell.util.element.get_psets(el, qtos_only=True)
                )

                matrix: list[list[float]] | None = None
                if getattr(el, "ObjectPlacement", None) is not None:
                    try:
                        np_mat = ifcopenshell.util.placement.get_local_placement(el.ObjectPlacement)
                        matrix = [[float(v) for v in row] for row in np_mat.tolist()]
                    except Exception:
                        matrix = None
                        warnings.append(f"Could not evaluate placement matrix for {global_id_str}.")

                bbox_min, bbox_max = _extract_extruded_rect_aabb(el, matrix)
                geometry_hash = _compute_geometry_hash(
                    bbox_min=bbox_min,
                    bbox_max=bbox_max,
                    matrix=matrix,
                )
                properties_hash = compute_properties_hash(
                    ifc_class=ifc_class,
                    name=name,
                    storey_name=storey_name,
                    material_name=material_name,
                    properties_json=properties_json,
                    qto_json=qto_json,
                )

                category_counts[category] += 1
                elements.append(
                    {
                        "global_id": global_id_str,
                        "ifc_class": ifc_class,
                        "category": category,
                        "name": name,
                        "storey_name": storey_name,
                        "material_name": material_name,
                        "properties_json": properties_json,
                        "qto_json": qto_json,
                        "bbox_min_json": bbox_min,
                        "bbox_max_json": bbox_max,
                        "geometry_hash": geometry_hash,
                        "properties_hash": properties_hash,
                    }
                )

        if not elements:
            warnings.append("No supported physical building elements found in IFC file.")

        spatial_tree = _build_spatial_tree(ifc_file, storey_counts, warnings)
        return {
            "ifc_schema": str(ifc_file.schema),
            "parser_engine": f"ifcopenshell=={ifcopenshell.version}",
            "units": {
                "length_unit": length_unit,
                "area_unit": area_unit,
                "volume_unit": volume_unit,
            },
            "spatial_tree": spatial_tree,
            "elements": elements,
            "counts_by_category": dict(sorted(category_counts.items())),
            "counts_by_storey": dict(sorted(storey_counts.items())),
            "warnings": warnings,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


def parse_and_persist_ifc(
    db: Session,
    *,
    project_id: uuid.UUID,
    revision: ProjectRevision,
    data: bytes,
    original_filename: str,
    data_origin: DataOrigin,
    uploaded_by: uuid.UUID | None,
    extension: str = ".ifc",
) -> tuple[BimModel, Artifact, BimRevisionSyncSummary, dict[str, Any]]:
    """Parse IFC bytes, store content-addressed artifact, and sync stable element_ids across revisions.

    Preserves 1:1 ``element_id`` mapping per ``(project_id, 'IFC_GLOBAL_ID', global_id)``.
    Does NOT commit — caller controls transaction boundary so audit events commit atomically.
    """
    if revision.is_locked:
        raise CivilAIError(
            status_code=409,
            error_code="REVISION_LOCKED",
            message="Cannot modify BIM model on a locked revision.",
        )

    try:
        parsed = parse_ifc_bytes(data)
    except ValueError as exc:
        raise CivilAIError(
            status_code=400,
            error_code="INVALID_IFC_FILE",
            message=str(exc),
        ) from exc

    safe_display_name = Path(original_filename).name or "model.ifc"
    artifact_id = new_uuid7()
    storage_key, sha256_hex, size_bytes = write_artifact_bytes(
        artifact_id=artifact_id,
        extension=extension,
        data=data,
    )

    artifact = Artifact(
        id=artifact_id,
        project_id=project_id,
        revision_id=revision.id,
        module=ModuleName.BIM,
        kind="IFC",
        original_filename=safe_display_name,
        storage_key=storage_key,
        mime_type="application/x-step",
        size_bytes=size_bytes,
        sha256=sha256_hex,
        data_origin=data_origin,
        uploaded_by=uploaded_by,
    )
    db.add(artifact)
    db.flush()

    units = parsed["units"]
    bim_model = BimModel(
        id=new_uuid7(),
        project_id=project_id,
        revision_id=revision.id,
        artifact_id=artifact.id,
        ifc_schema=parsed["ifc_schema"],
        spatial_tree_json=parsed["spatial_tree"],
        element_count=len(parsed["elements"]),
        length_unit=units.get("length_unit"),
        area_unit=units.get("area_unit"),
        volume_unit=units.get("volume_unit"),
        parser_engine=parsed["parser_engine"],
        parse_warnings_json=parsed["warnings"],
    )
    db.add(bim_model)
    db.flush()

    # Load existing IFC GlobalId mappings for this project (stable identity across revisions)
    ext_refs = db.scalars(
        select(ElementExternalRef).where(
            ElementExternalRef.project_id == project_id,
            ElementExternalRef.system == "IFC_GLOBAL_ID",
        )
    ).all()
    gid_to_element_id: dict[str, uuid.UUID] = {r.external_key: r.element_id for r in ext_refs}

    # Load parent revision snapshot (if any) for ADDED/MODIFIED/UNCHANGED classification
    parent_versions: dict[uuid.UUID, ElementVersion] = {}
    if revision.parent_revision_id is not None:
        parent_rows = db.scalars(
            select(ElementVersion).where(ElementVersion.revision_id == revision.parent_revision_id)
        ).all()
        parent_versions = {row.element_id: row for row in parent_rows}

    # Load any existing ElementVersions on this revision (supports re-upload/re-generate on draft rev)
    existing_rev_versions: dict[uuid.UUID, ElementVersion] = {
        row.element_id: row
        for row in db.scalars(
            select(ElementVersion).where(ElementVersion.revision_id == revision.id)
        ).all()
    }

    added_count = 0
    modified_count = 0
    unchanged_count = 0
    seen_element_ids: set[uuid.UUID] = set()

    for elem in parsed["elements"]:
        gid = elem["global_id"]
        element_id = gid_to_element_id.get(gid)
        if element_id is None:
            element_id = new_uuid7()
            db.add(
                Element(
                    id=element_id,
                    project_id=project_id,
                    ifc_class=elem["ifc_class"],
                    category=elem["category"],
                    created_in_revision_id=revision.id,
                )
            )
            db.flush()
            db.add(
                ElementExternalRef(
                    id=new_uuid7(),
                    project_id=project_id,
                    element_id=element_id,
                    system="IFC_GLOBAL_ID",
                    external_key=gid,
                )
            )
            gid_to_element_id[gid] = element_id

        seen_element_ids.add(element_id)
        parent_ver = parent_versions.get(element_id)
        if parent_ver is None:
            change_type = ElementChangeType.ADDED
            added_count += 1
        elif (
            parent_ver.properties_hash == elem["properties_hash"]
            and parent_ver.geometry_hash == elem["geometry_hash"]
        ):
            change_type = ElementChangeType.UNCHANGED
            unchanged_count += 1
        else:
            change_type = ElementChangeType.MODIFIED
            modified_count += 1

        existing_ver = existing_rev_versions.get(element_id)
        if existing_ver is not None:
            existing_ver.change_type = change_type
            existing_ver.name = elem["name"]
            existing_ver.storey_name = elem["storey_name"]
            existing_ver.material_name = elem["material_name"]
            existing_ver.properties_json = elem["properties_json"]
            existing_ver.qto_json = elem["qto_json"]
            existing_ver.bbox_min_json = elem["bbox_min_json"]
            existing_ver.bbox_max_json = elem["bbox_max_json"]
            existing_ver.geometry_hash = elem["geometry_hash"]
            existing_ver.properties_hash = elem["properties_hash"]
            existing_ver.data_origin = data_origin
            existing_ver.validation_status = ValidationStatus.NOT_RUN
        else:
            db.add(
                ElementVersion(
                    id=new_uuid7(),
                    element_id=element_id,
                    revision_id=revision.id,
                    change_type=change_type,
                    name=elem["name"],
                    storey_name=elem["storey_name"],
                    material_name=elem["material_name"],
                    properties_json=elem["properties_json"],
                    qto_json=elem["qto_json"],
                    bbox_min_json=elem["bbox_min_json"],
                    bbox_max_json=elem["bbox_max_json"],
                    geometry_hash=elem["geometry_hash"],
                    properties_hash=elem["properties_hash"],
                    data_origin=data_origin,
                    validation_status=ValidationStatus.NOT_RUN,
                )
            )

    removed_count = len(set(parent_versions.keys()) - seen_element_ids)
    sync_summary = BimRevisionSyncSummary(
        added_count=added_count,
        modified_count=modified_count,
        removed_count=removed_count,
        unchanged_count=unchanged_count,
    )
    db.flush()
    return bim_model, artifact, sync_summary, parsed
