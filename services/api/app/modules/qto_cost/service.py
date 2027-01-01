"""Deterministic IfcOpenShell QTO extraction and Decimal/Pint cost estimation service.

Honesty invariants:
- Never invent local market unit rates or silently substitute $0 for missing rates.
- Never guess missing quantities, missing physical units, or unstated concrete materials.
- Never double-count duplicate IFC elements (strict deduplication by GlobalId & element_id).
- Preserve exact Decimal arithmetic for currency totals (quantized to 0.01 ROUND_HALF_UP).
- Never label an estimate as a contractor quotation or certified BOQ.
"""

from __future__ import annotations

import math
import tempfile
import uuid
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
import ifcopenshell.util.unit
import pint

from app.shared.enums import QtoSource
from app.shared.units import UnitValidationError, ureg

METHOD_VERSION = "2.0.0"

QTY_QUANTUM = Decimal("0.0001")
MONEY_QUANTUM = Decimal("0.01")
RATE_QUANTUM = Decimal("0.0001")
CONV_CLEAN_QUANTUM = Decimal("0.0000000001")

COUNT_UNITS = frozenset({"count", "ea", "each", "pcs", "pc", "unit", "units", "no", "nr", "nos"})

_UNIT_ALIASES: dict[str, str] = {
    # Short area/volume/length aliases
    "m2": "m^2",
    "m²": "m^2",
    "sqm": "m^2",
    "sq.m": "m^2",
    "sq m": "m^2",
    "m3": "m^3",
    "m³": "m^3",
    "cum": "m^3",
    "cu.m": "m^3",
    "cu m": "m^3",
    "cm2": "cm^2",
    "cm²": "cm^2",
    "cm3": "cm^3",
    "cm³": "cm^3",
    "mm2": "mm^2",
    "mm²": "mm^2",
    "mm3": "mm^3",
    "mm³": "mm^3",
    "ft2": "ft^2",
    "ft²": "ft^2",
    "sqft": "ft^2",
    "sq.ft": "ft^2",
    "sq ft": "ft^2",
    "ft3": "ft^3",
    "ft³": "ft^3",
    "cuft": "ft^3",
    "cu.ft": "ft^3",
    "cu ft": "ft^3",
    "in2": "in^2",
    "in²": "in^2",
    "in3": "in^3",
    "in³": "in^3",
    "yd2": "yd^2",
    "yd3": "yd^3",
    # IFC IfcSIUnit enum names (with and without prefix underscores)
    "metre": "m",
    "meter": "m",
    "milli_metre": "mm",
    "millimetre": "mm",
    "millimeter": "mm",
    "centi_metre": "cm",
    "centimetre": "cm",
    "centimeter": "cm",
    "deci_metre": "dm",
    "decimetre": "dm",
    "decimeter": "dm",
    "kilo_metre": "km",
    "kilometre": "km",
    "kilometer": "km",
    "square_metre": "m^2",
    "square_meter": "m^2",
    "square_milli_metre": "mm^2",
    "square_millimetre": "mm^2",
    "square_millimeter": "mm^2",
    "square_centi_metre": "cm^2",
    "square_centimetre": "cm^2",
    "square_centimeter": "cm^2",
    "square_deci_metre": "dm^2",
    "square_decimetre": "dm^2",
    "square_kilo_metre": "km^2",
    "square_kilometre": "km^2",
    "cubic_metre": "m^3",
    "cubic_meter": "m^3",
    "cubic_milli_metre": "mm^3",
    "cubic_millimetre": "mm^3",
    "cubic_millimeter": "mm^3",
    "cubic_centi_metre": "cm^3",
    "cubic_centimetre": "cm^3",
    "cubic_centimeter": "cm^3",
    "cubic_deci_metre": "dm^3",
    "cubic_decimetre": "dm^3",
    # IFC conversion-based imperial unit names
    "foot": "ft",
    "feet": "ft",
    "international_foot": "ft",
    "inch": "in",
    "inches": "in",
    "yard": "yd",
    "square_foot": "ft^2",
    "square_feet": "ft^2",
    "square_inch": "in^2",
    "square_yard": "yd^2",
    "cubic_foot": "ft^3",
    "cubic_feet": "ft^3",
    "cubic_inch": "in^3",
    "cubic_yard": "yd^3",
    # Mass units (for future steel/rebar rate entries)
    "gram": "g",
    "kilo_gram": "kg",
    "kilogram": "kg",
    "tonne": "metric_ton",
    "metric_ton": "metric_ton",
    "ton": "metric_ton",
}

_TARGET_SI_UNITS: dict[str, str] = {
    "length": "m",
    "width": "m",
    "depth": "m",
    "height": "m",
    "thickness": "m",
    "cross_section_area": "m^2",
    "area": "m^2",
    "floor_area": "m^2",
    "volume": "m^3",
    "concrete_volume": "m^3",
}

_METRIC_ALIASES: dict[str, tuple[tuple[str, str | None], ...]] = {
    "length": (
        ("length", None),
        ("netlength", None),
        ("grosslength", None),
        ("length_m", "m"),
        ("length_cm", "cm"),
        ("length_mm", "mm"),
        ("length_ft", "ft"),
        ("length_in", "in"),
    ),
    "width": (
        ("width", None),
        ("overallwidth", None),
        ("width_m", "m"),
        ("width_mm", "mm"),
        ("width_cm", "cm"),
    ),
    "depth": (
        ("depth", None),
        ("depth_m", "m"),
        ("depth_mm", "mm"),
    ),
    "height": (
        ("height", None),
        ("netheight", None),
        ("grossheight", None),
        ("overallheight", None),
        ("height_m", "m"),
        ("height_mm", "mm"),
    ),
    "thickness": (
        ("thickness", None),
        ("slabthickness", None),
        ("thickness_m", "m"),
        ("thickness_mm", "mm"),
    ),
    "cross_section_area": (
        ("crosssectionarea", None),
        ("cross_section_area", None),
    ),
    "area": (
        ("area", None),
        ("netarea", None),
        ("grossarea", None),
        ("netsidearea", None),
        ("grosssidearea", None),
        ("netfootprintarea", None),
        ("grossfootprintarea", None),
        ("area_m2", "m^2"),
        ("area_cm2", "cm^2"),
        ("area_mm2", "mm^2"),
        ("area_ft2", "ft^2"),
    ),
    "floor_area": (
        ("netfloorarea", None),
        ("grossfloorarea", None),
        ("floorarea", None),
        ("floor_area", None),
        ("grossarea", None),
        ("netarea", None),
        ("netfootprintarea", None),
        ("grossfootprintarea", None),
    ),
    "volume": (
        ("volume", None),
        ("netvolume", None),
        ("grossvolume", None),
        ("volume_m3", "m^3"),
        ("volume_cm3", "cm^3"),
        ("volume_mm3", "mm^3"),
        ("volume_ft3", "ft^3"),
    ),
}

# Primary metrics kept mandatory for legacy extract_quantities_with_report flags.
_PRIMARY_LEGACY_METRICS: tuple[tuple[str, str], ...] = (
    ("length", "m"),
    ("area", "m^2"),
    ("volume", "m^3"),
)

# Physical IFC classes extracted during IfcOpenShell QTO.
_IFC_CLASS_TO_CATEGORY: dict[str, str] = {
    "IfcColumn": "COLUMN",
    "IfcBeam": "BEAM",
    "IfcSlab": "SLAB",
    "IfcWall": "WALL",
    "IfcWallStandardCase": "WALL",
    "IfcFooting": "FOOTING",
    "IfcPile": "PILE",
    "IfcDoor": "DOOR",
    "IfcWindow": "WINDOW",
    "IfcStair": "STAIR",
    "IfcStairFlight": "STAIR",
    "IfcRoof": "ROOF",
    "IfcMember": "MEMBER",
    "IfcPlate": "PLATE",
    "IfcCurtainWall": "CURTAIN_WALL",
    "IfcRailing": "RAILING",
    "IfcSpace": "SPACE",
}

_STRUCTURAL_CONCRETE_CLASSES = frozenset(
    {"IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting", "IfcPile", "IfcWall", "IfcWallStandardCase"}
)

_FLOOR_AREA_CLASSES = frozenset({"IfcSlab", "IfcSpace"})

_CONCRETE_KEYWORDS = (
    "concrete",
    "rcc",
    "reinforced concrete",
    "prestressed",
    "pcc",
    "lean concrete",
    "m15",
    "m20",
    "m25",
    "m30",
    "m35",
    "m40",
    "m45",
    "m50",
    "m55",
    "m60",
    "c20",
    "c25",
    "c30",
    "c35",
    "c40",
    "c45",
    "c50",
)


def normalize_unit_symbol(unit: str) -> str:
    """Normalize common AEC and IFC IfcSIUnit aliases into canonical Pint expressions."""
    cleaned = unit.strip()
    lower = cleaned.lower()
    if lower in COUNT_UNITS:
        return "count"
    if lower in _UNIT_ALIASES:
        return _UNIT_ALIASES[lower]
    underscored = lower.replace(" ", "_").replace("-", "_")
    if underscored in _UNIT_ALIASES:
        return _UNIT_ALIASES[underscored]
    # Handle IFC compound names like "SQUARE_MILLI_METRE" / "CUBIC_CENTI_METRE" cleanly.
    collapsed = underscored.replace("milli_metre", "millimetre").replace("centi_metre", "centimetre")
    if collapsed in _UNIT_ALIASES:
        return _UNIT_ALIASES[collapsed]
    return cleaned


def is_count_unit(unit: str) -> bool:
    """Return True if unit represents a discrete element count."""
    return unit.strip().lower() in COUNT_UNITS


def validate_unit_expression(unit: str) -> str:
    """Validate a unit string via Pint (allowing discrete count aliases)."""
    normalized = normalize_unit_symbol(unit)
    if normalized == "count":
        return normalized
    try:
        ureg.Quantity(Decimal("1"), normalized)
    except (pint.UndefinedUnitError, ValueError, TypeError) as exc:
        raise UnitValidationError(f"Invalid unit expression '{unit}': {exc}") from exc
    return normalized


def convert_decimal_quantity(value: Decimal, from_unit: str, to_unit: str) -> Decimal:
    """Convert a Decimal quantity between compatible units using Pint."""
    norm_from = normalize_unit_symbol(from_unit)
    norm_to = normalize_unit_symbol(to_unit)

    if norm_from == "count" and norm_to == "count":
        return value
    if norm_from == "count" or norm_to == "count":
        raise UnitValidationError(
            f"Incompatible unit '{from_unit}' for expected target '{to_unit}'."
        )

    if norm_from == norm_to:
        validate_unit_expression(norm_from)
        return value

    try:
        converted = ureg.Quantity(value, norm_from).to(norm_to)
        mag = converted.magnitude
        dec_mag = mag if isinstance(mag, Decimal) else Decimal(str(mag))
        return dec_mag.quantize(CONV_CLEAN_QUANTUM, rounding=ROUND_HALF_UP)
    except pint.DimensionalityError as exc:
        raise UnitValidationError(
            f"Incompatible unit '{from_unit}' for expected target '{to_unit}'."
        ) from exc
    except (pint.UndefinedUnitError, ValueError, TypeError, InvalidOperation) as exc:
        raise UnitValidationError(f"Invalid unit expression '{from_unit}': {exc}") from exc


def _to_decimal(raw: Any) -> Decimal | None:
    """Parse raw numeric value strictly into a finite Decimal (rejects bool/NaN/Inf)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw if raw.is_finite() else None
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        try:
            d = Decimal(str(raw))
        except InvalidOperation:
            return None
        return d if d.is_finite() else None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            d = Decimal(text)
        except InvalidOperation:
            return None
        return d if d.is_finite() else None
    return None


def _is_concrete_material(material_name: str | None) -> bool:
    if not material_name:
        return False
    lower = material_name.strip().lower()
    if any(kw in lower for kw in _CONCRETE_KEYWORDS):
        # Avoid matching e.g. "steel" accidentally; keywords above are concrete-specific.
        tokens = set(lower.replace("-", " ").replace("_", " ").replace("/", " ").split())
        for kw in _CONCRETE_KEYWORDS:
            if " " in kw:
                if kw in lower:
                    return True
            elif kw in tokens or (len(kw) >= 4 and kw in lower):
                return True
    return False


def _flatten_qto_candidates(qto_json: dict[str, Any]) -> dict[str, list[tuple[str, Any, str | None]]]:
    """Collect candidate properties from flat or IFC-pset-nested qto_json dictionaries."""
    alias_lookup: dict[str, tuple[str, str | None]] = {}
    for canonical, aliases in _METRIC_ALIASES.items():
        for alias, implied_unit in aliases:
            alias_lookup[alias] = (canonical, implied_unit)

    candidates: dict[str, list[tuple[str, Any, str | None]]] = defaultdict(list)

    def _inspect_mapping(mapping: dict[str, Any], prefix: str) -> None:
        for key, value in mapping.items():
            key_norm = str(key).strip().lower().replace(" ", "")
            prop_ref = f"{prefix}.{key}" if prefix else str(key)

            if key_norm in alias_lookup:
                canonical, implied_unit = alias_lookup[key_norm]
                sibling_unit = mapping.get(f"{key}_unit") or mapping.get(f"{canonical}_unit")
                if isinstance(value, dict):
                    raw_val = value.get("value")
                    raw_unit = value.get("unit") or sibling_unit or implied_unit
                    candidates[canonical].append((prop_ref, raw_val, str(raw_unit) if raw_unit else None))
                else:
                    raw_unit = sibling_unit or implied_unit
                    candidates[canonical].append((prop_ref, value, str(raw_unit) if raw_unit else None))
            elif isinstance(value, dict):
                _inspect_mapping(value, prop_ref)

    _inspect_mapping(qto_json, "")
    return candidates


def _extract_ifc_unit_string(ifc_file: ifcopenshell.file, unit_type: str) -> str | None:
    """Read project unit from IFC file and normalize into canonical Pint syntax."""
    unit = ifcopenshell.util.unit.get_project_unit(ifc_file, unit_type)
    if unit is None:
        return None
    prefix = getattr(unit, "Prefix", None)
    name = getattr(unit, "Name", None)
    if not name:
        return None
    raw = f"{prefix}_{name}" if prefix else str(name)
    return normalize_unit_symbol(raw)


def _extract_ifc_material_name(element: Any) -> str | None:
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


def _derive_extruded_solid_quantities(
    element: Any,
    *,
    length_unit: str | None,
) -> dict[str, tuple[Decimal, str, str, str]]:
    """Analytically compute dimensions, profile area, and volume from IfcExtrudedAreaSolid.

    Returns mapping: metric_name -> (si_value_decimal, si_unit, calculation_method, source_property_ref).
    """
    if not length_unit:
        return {}
    rep = getattr(element, "Representation", None)
    if rep is None:
        return {}

    for shape_rep in getattr(rep, "Representations", None) or []:
        if getattr(shape_rep, "RepresentationIdentifier", None) not in {"Body", None}:
            continue
        for item in getattr(shape_rep, "Items", None) or []:
            if not item.is_a("IfcExtrudedAreaSolid"):
                continue
            swept = getattr(item, "SweptArea", None)
            depth_raw = _to_decimal(getattr(item, "Depth", None))
            if swept is None or depth_raw is None or depth_raw <= Decimal("0"):
                continue

            try:
                depth_m = convert_decimal_quantity(depth_raw, length_unit, "m")
            except UnitValidationError:
                continue

            derived: dict[str, tuple[Decimal, str, str, str]] = {}
            if swept.is_a("IfcRectangleProfileDef"):
                x_raw = _to_decimal(getattr(swept, "XDim", None))
                y_raw = _to_decimal(getattr(swept, "YDim", None))
                if x_raw is None or y_raw is None or x_raw <= 0 or y_raw <= 0:
                    continue
                try:
                    x_m = convert_decimal_quantity(x_raw, length_unit, "m")
                    y_m = convert_decimal_quantity(y_raw, length_unit, "m")
                except UnitValidationError:
                    continue
                area_m2 = x_m * y_m
                vol_m3 = area_m2 * depth_m
                if element.is_a("IfcSlab"):
                    derived["length"] = (max(x_m, y_m), "m", "ifc_extruded_rect:max(XDim,YDim)", "IfcRectangleProfileDef.XDim/YDim")
                    derived["width"] = (min(x_m, y_m), "m", "ifc_extruded_rect:min(XDim,YDim)", "IfcRectangleProfileDef.XDim/YDim")
                    derived["thickness"] = (depth_m, "m", "ifc_extruded_rect:Depth", "IfcExtrudedAreaSolid.Depth")
                    derived["area"] = (area_m2, "m^2", "ifc_extruded_rect_area:XDim*YDim", "IfcRectangleProfileDef.XDim*YDim")
                    derived["floor_area"] = (area_m2, "m^2", "ifc_extruded_slab_floor_area:XDim*YDim", "IfcRectangleProfileDef.XDim*YDim")
                elif element.is_a("IfcColumn"):
                    derived["width"] = (x_m, "m", "ifc_extruded_rect:XDim", "IfcRectangleProfileDef.XDim")
                    derived["depth"] = (y_m, "m", "ifc_extruded_rect:YDim", "IfcRectangleProfileDef.YDim")
                    derived["length"] = (depth_m, "m", "ifc_extruded_rect:Depth", "IfcExtrudedAreaSolid.Depth")
                    derived["cross_section_area"] = (area_m2, "m^2", "ifc_extruded_rect_area:XDim*YDim", "IfcRectangleProfileDef.XDim*YDim")
                elif element.is_a("IfcBeam"):
                    derived["width"] = (x_m, "m", "ifc_extruded_rect:XDim", "IfcRectangleProfileDef.XDim")
                    derived["depth"] = (y_m, "m", "ifc_extruded_rect:YDim", "IfcRectangleProfileDef.YDim")
                    derived["length"] = (depth_m, "m", "ifc_extruded_rect:Depth", "IfcExtrudedAreaSolid.Depth")
                    derived["cross_section_area"] = (area_m2, "m^2", "ifc_extruded_rect_area:XDim*YDim", "IfcRectangleProfileDef.XDim*YDim")
                else:
                    derived["width"] = (x_m, "m", "ifc_extruded_rect:XDim", "IfcRectangleProfileDef.XDim")
                    derived["depth"] = (y_m, "m", "ifc_extruded_rect:YDim", "IfcRectangleProfileDef.YDim")
                    derived["length"] = (depth_m, "m", "ifc_extruded_rect:Depth", "IfcExtrudedAreaSolid.Depth")
                    derived["area"] = (area_m2, "m^2", "ifc_extruded_rect_area:XDim*YDim", "IfcRectangleProfileDef.XDim*YDim")
                derived["volume"] = (
                    vol_m3,
                    "m^3",
                    "ifc_extruded_rect_volume:XDim*YDim*Depth",
                    "IfcExtrudedAreaSolid(IfcRectangleProfileDef)",
                )
                return derived

            if swept.is_a("IfcCircleProfileDef"):
                r_raw = _to_decimal(getattr(swept, "Radius", None))
                if r_raw is None or r_raw <= 0:
                    continue
                try:
                    r_m = convert_decimal_quantity(r_raw, length_unit, "m")
                except UnitValidationError:
                    continue
                area_m2 = Decimal(str(math.pi)) * r_m * r_m
                vol_m3 = area_m2 * depth_m
                derived["length"] = (depth_m, "m", "ifc_extruded_circle:Depth", "IfcExtrudedAreaSolid.Depth")
                derived["cross_section_area"] = (
                    area_m2,
                    "m^2",
                    "ifc_extruded_circle_area:pi*Radius^2",
                    "IfcCircleProfileDef.Radius",
                )
                derived["volume"] = (
                    vol_m3,
                    "m^3",
                    "ifc_extruded_circle_volume:pi*Radius^2*Depth",
                    "IfcExtrudedAreaSolid(IfcCircleProfileDef)",
                )
                return derived

    return {}


def _derive_mesh_volume_m3(element: Any) -> Decimal | None:
    """Fallback geometry volume via IfcOpenShell triangulated mesh signed tetrahedron sum (m^3)."""
    if getattr(element, "Representation", None) is None:
        return None
    try:
        settings = ifcopenshell.geom.settings()
        settings.set(settings.USE_WORLD_COORDS, True)
        shape = ifcopenshell.geom.create_shape(settings, element)
        verts = shape.geometry.verts  # flat [x0, y0, z0, ...] in metres
        faces = shape.geometry.faces  # flat [i0, i1, i2, ...]
        if not verts or not faces:
            return None
        signed_vol = 0.0
        for idx in range(0, len(faces), 3):
            i0, i1, i2 = faces[idx] * 3, faces[idx + 1] * 3, faces[idx + 2] * 3
            x0, y0, z0 = verts[i0], verts[i0 + 1], verts[i0 + 2]
            x1, y1, z1 = verts[i1], verts[i1 + 1], verts[i1 + 2]
            x2, y2, z2 = verts[i2], verts[i2 + 1], verts[i2 + 2]
            signed_vol += (
                x0 * (y1 * z2 - y2 * z1)
                - y0 * (x1 * z2 - x2 * z1)
                + z0 * (x1 * y2 - x2 * y1)
            ) / 6.0
        vol = abs(signed_vol)
        if not math.isfinite(vol) or vol <= 1e-12:
            return None
        return Decimal(str(round(vol, 6)))
    except Exception:  # noqa: BLE001 — geometry tessellation may fail on non-solid elements
        return None


def build_organized_qto_summary(
    qto_lines: list[dict[str, Any]],
    *,
    extraction_engine: str,
    duplicate_elements_prevented: int = 0,
    concrete_unverified_count: int = 0,
) -> dict[str, Any]:
    """Build structured QTO rollup (element counts, concrete volume, floor areas, structural quantities)."""
    seen_elements: dict[str, str] = {}
    totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0.0000"))
    floor_area_by_storey: dict[str, Decimal] = defaultdict(lambda: Decimal("0.0000"))
    structural_rollup: dict[str, dict[str, tuple[Decimal, str]]] = defaultdict(dict)
    sources_breakdown: Counter[str] = Counter()
    concrete_total = Decimal("0.0000")
    concrete_line_count = 0

    for line in qto_lines:
        eid = str(line.get("element_id"))
        cat = str(line.get("category") or "UNKNOWN")
        metric = str(line.get("metric_name") or "")
        unit = str(line.get("unit") or "")
        qty = _to_decimal(line.get("quantity")) or Decimal("0.0000")
        src = str(line.get("source") or "")
        storey = str(line.get("storey_name") or "UNASSIGNED")

        if eid not in seen_elements:
            seen_elements[eid] = cat
        sources_breakdown[src] += 1
        totals[(metric, unit)] += qty

        if metric == "floor_area" and unit == "m^2":
            floor_area_by_storey[storey] += qty
        if metric == "concrete_volume" and unit == "m^3":
            concrete_total += qty
            concrete_line_count += 1

        if metric in {"count", "length", "area", "floor_area", "volume", "concrete_volume"}:
            prev_val, _ = structural_rollup[cat].get(metric, (Decimal("0.0000"), unit))
            structural_rollup[cat][metric] = (prev_val + qty, unit)

    cat_counts = Counter(seen_elements.values())
    totals_by_metric = {
        metric: {"value": str(val.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)), "unit": unit}
        for (metric, unit), val in sorted(totals.items())
    }
    floor_area_formatted = {
        storey: {"value": str(val.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)), "unit": "m^2"}
        for storey, val in sorted(floor_area_by_storey.items())
    }
    structural_formatted = {
        cat: {
            metric: {"value": str(val.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)), "unit": unit}
            for metric, (val, unit) in sorted(metrics.items())
        }
        for cat, metrics in sorted(structural_rollup.items())
    }

    return {
        "element_count": len(seen_elements),
        "element_counts_by_category": dict(sorted(cat_counts.items())),
        "totals_by_metric": totals_by_metric,
        "floor_area_by_storey": floor_area_formatted,
        "concrete_volume_summary": {
            "verified_concrete_volume_m3": str(concrete_total.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)),
            "verified_element_count": concrete_line_count,
            "structural_elements_missing_material_label": concrete_unverified_count,
            "note": (
                "Concrete volume includes only elements whose IFC material explicitly identifies concrete."
                if concrete_unverified_count > 0
                else "Concrete volume summed strictly from elements with material verified as concrete."
            ),
        },
        "structural_member_quantities": structural_formatted,
        "sources_breakdown": dict(sorted(sources_breakdown.items())),
        "duplicate_elements_prevented": duplicate_elements_prevented,
        "extraction_engine": extraction_engine,
    }


def extract_quantities_from_ifc_bytes(
    ifc_bytes: bytes,
    *,
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    element_id_by_global_id: dict[str, uuid.UUID],
    fallback_material_by_global_id: dict[str, str | None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Extract deterministic, deduplicated QTO lines directly from an IFC artifact using IfcOpenShell.

    Extracts:
    - Element counts (deduplicated strictly by GlobalId and resolved element_id)
    - Concrete volume (where element material explicitly identifies concrete)
    - Floor areas (IfcSlab / IfcSpace)
    - Structural member quantities & relevant dimensions
    - Full provenance: project_id, revision_id, element_id, ifc_global_id, ifc_class,
      element_name, source, calculation_method, source_property_ref.
    """
    if not ifc_bytes or not ifc_bytes.strip():
        raise ValueError("IFC bytes are empty.")

    with tempfile.NamedTemporaryFile(suffix=".ifc", delete=False) as tmp:
        tmp.write(ifc_bytes)
        tmp_path = Path(tmp.name)
    try:
        ifc_file = ifcopenshell.open(str(tmp_path))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Failed to parse IFC file with IfcOpenShell: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    length_unit = _extract_ifc_unit_string(ifc_file, "LENGTHUNIT")
    area_unit = _extract_ifc_unit_string(ifc_file, "AREAUNIT")
    volume_unit = _extract_ifc_unit_string(ifc_file, "VOLUMEUNIT")
    fallback_units = {
        "length": length_unit,
        "width": length_unit,
        "depth": length_unit,
        "height": length_unit,
        "thickness": length_unit,
        "cross_section_area": area_unit,
        "area": area_unit,
        "floor_area": area_unit,
        "volume": volume_unit,
        "concrete_volume": volume_unit,
    }

    qto_lines: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    seen_global_ids: set[str] = set()
    seen_element_ids: set[uuid.UUID] = set()
    duplicate_elements_prevented = 0
    concrete_unverified_count = 0

    for ifc_class, category in _IFC_CLASS_TO_CATEGORY.items():
        try:
            entities = ifc_file.by_type(ifc_class)
        except RuntimeError:
            # Class does not exist in this IFC schema version (e.g. IfcWallStandardCase in IFC4X3).
            continue
        for el in entities:
            gid = str(getattr(el, "GlobalId", "") or "").strip()
            if not gid:
                continue
            if gid in seen_global_ids:
                duplicate_elements_prevented += 1
                continue

            element_id = element_id_by_global_id.get(gid)
            if element_id is None:
                flagged.append(
                    {
                        "element_id": "",
                        "ifc_global_id": gid,
                        "category": category,
                        "metric_name": "element_link",
                        "reason": "UNLINKED_IFC_ELEMENT",
                        "source_property_ref": f"{ifc_class}.GlobalId",
                    }
                )
                continue

            if element_id in seen_element_ids:
                duplicate_elements_prevented += 1
                continue

            seen_global_ids.add(gid)
            seen_element_ids.add(element_id)

            actual_class = str(el.is_a())
            el_name = str(el.Name) if getattr(el, "Name", None) else None
            storey = ifcopenshell.util.element.get_container(el)
            storey_name = str(storey.Name) if storey and getattr(storey, "Name", None) else None
            material_name = _extract_ifc_material_name(el)
            if material_name is None and fallback_material_by_global_id:
                material_name = fallback_material_by_global_id.get(gid)

            def _emit(
                metric_name: str,
                qty: Decimal,
                unit: str,
                source: QtoSource,
                calc_method: str,
                prop_ref: str | None,
                *,
                _eid: uuid.UUID = element_id,
                _gid: str = gid,
                _cls: str = actual_class,
                _name: str | None = el_name,
                _cat: str = category,
                _storey: str | None = storey_name,
            ) -> None:
                qto_lines.append(
                    {
                        "project_id": project_id,
                        "revision_id": revision_id,
                        "element_id": _eid,
                        "ifc_global_id": _gid,
                        "ifc_class": _cls,
                        "element_name": _name,
                        "category": _cat,
                        "storey_name": _storey,
                        "metric_name": metric_name,
                        "quantity": qty.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                        "unit": unit,
                        "source": source.value,
                        "calculation_method": calc_method,
                        "source_property_ref": prop_ref,
                    }
                )

            # 1. Always emit deduplicated count = 1.
            _emit(
                "count",
                Decimal("1.0000"),
                "count",
                QtoSource.GEOMETRY_DERIVED,
                "unique_ifc_element_count",
                f"{actual_class}.GlobalId={gid}",
            )

            # 2. Extract IFC Qto base quantities first.
            qtos = ifcopenshell.util.element.get_psets(el, qtos_only=True) or {}
            candidates = _flatten_qto_candidates(qtos)
            extracted_metrics: dict[str, tuple[Decimal, str, QtoSource, str, str]] = {}

            for metric_name, target_unit in _TARGET_SI_UNITS.items():
                if metric_name == "concrete_volume":
                    continue
                if metric_name == "floor_area" and actual_class not in _FLOOR_AREA_CLASSES:
                    continue
                for prop_ref, raw_val, raw_unit in candidates.get(metric_name, []):
                    dec_val = _to_decimal(raw_val)
                    if dec_val is None or dec_val <= Decimal("0"):
                        continue
                    unit_expr = raw_unit or fallback_units.get(metric_name)
                    if not unit_expr:
                        flagged.append(
                            {
                                "element_id": str(element_id),
                                "ifc_global_id": gid,
                                "category": category,
                                "metric_name": metric_name,
                                "reason": "MISSING_UNIT",
                                "source_property_ref": prop_ref,
                            }
                        )
                        continue
                    try:
                        converted = convert_decimal_quantity(dec_val, unit_expr, target_unit)
                    except UnitValidationError:
                        flagged.append(
                            {
                                "element_id": str(element_id),
                                "ifc_global_id": gid,
                                "category": category,
                                "metric_name": metric_name,
                                "reason": f"UNIT_MISMATCH:{unit_expr}->{target_unit}",
                                "source_property_ref": prop_ref,
                            }
                        )
                        continue
                    extracted_metrics[metric_name] = (
                        converted,
                        target_unit,
                        QtoSource.IFC_QTO_PSET,
                        f"ifc_qto_pset:{prop_ref}",
                        prop_ref,
                    )
                    break

            # 3. Fill missing quantities/dimensions from actual IFC geometry (analytic extrusion first, mesh fallback).
            geom_derived = _derive_extruded_solid_quantities(el, length_unit=length_unit)
            for metric_name, (val, unit, method, prop_ref) in geom_derived.items():
                if metric_name in extracted_metrics:
                    continue
                if metric_name == "floor_area" and actual_class not in _FLOOR_AREA_CLASSES:
                    continue
                extracted_metrics[metric_name] = (
                    val,
                    unit,
                    QtoSource.GEOMETRY_DERIVED,
                    method,
                    prop_ref,
                )

            if "volume" not in extracted_metrics and actual_class != "IfcSpace":
                mesh_vol = _derive_mesh_volume_m3(el)
                if mesh_vol is not None:
                    extracted_metrics["volume"] = (
                        mesh_vol,
                        "m^3",
                        "ifcopenshell_mesh_volume:signed_tetrahedra",
                        f"{actual_class}.Representation",
                    )

            # Emit all extracted quantities for this element.
            for metric_name, (val, unit, src, method, prop_ref) in extracted_metrics.items():
                _emit(metric_name, val, unit, src, method, prop_ref)

            # 4. Concrete volume: emit ONLY when material explicitly identifies concrete (never guess!).
            if actual_class in _STRUCTURAL_CONCRETE_CLASSES:
                if "volume" in extracted_metrics:
                    vol_val, vol_unit, vol_src, vol_method, vol_ref = extracted_metrics["volume"]
                    if _is_concrete_material(material_name):
                        _emit(
                            "concrete_volume",
                            vol_val,
                            vol_unit,
                            vol_src,
                            f"material_verified_concrete_volume({material_name}):{vol_method}",
                            vol_ref,
                        )
                    elif material_name is None:
                        concrete_unverified_count += 1
                        flagged.append(
                            {
                                "element_id": str(element_id),
                                "ifc_global_id": gid,
                                "category": category,
                                "metric_name": "concrete_volume",
                                "reason": "MATERIAL_NOT_SPECIFIED_FOR_CONCRETE_CHECK",
                                "source_property_ref": f"{actual_class}.HasAssociations(Material)",
                            }
                        )
                else:
                    flagged.append(
                        {
                            "element_id": str(element_id),
                            "ifc_global_id": gid,
                            "category": category,
                            "metric_name": "volume",
                            "reason": "MISSING_VOLUME_AND_SOLID_GEOMETRY",
                            "source_property_ref": None,
                        }
                    )

    engine_tag = f"ifcopenshell=={ifcopenshell.version};pint=={pint.__version__};decimal"
    summary = build_organized_qto_summary(
        qto_lines,
        extraction_engine=engine_tag,
        duplicate_elements_prevented=duplicate_elements_prevented,
        concrete_unverified_count=concrete_unverified_count,
    )
    return qto_lines, flagged, summary


def extract_quantities_with_report(
    element_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract deterministic QTO lines from persisted element_versions dicts (fallback when no IFC binary).

    Deduplicates strictly by ``element_id``. Normalizes IFC SI unit names (``METRE``,
    ``SQUARE_METRE``, ``CUBIC_METRE``, etc.) via Pint. Never guesses missing quantities or units.
    """
    qto_lines: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    seen_element_ids: set[str] = set()

    for row in element_rows:
        element_id = row.get("element_id")
        eid_key = str(element_id)
        if eid_key in seen_element_ids:
            continue
        seen_element_ids.add(eid_key)

        category = str(row.get("category") or "UNKNOWN").strip() or "UNKNOWN"
        storey_name = row.get("storey_name")
        qto_json = row.get("qto_json")
        if not isinstance(qto_json, dict):
            qto_json = {}

        # 1. Always emit deterministic element count = 1.
        qto_lines.append(
            {
                "project_id": row.get("project_id"),
                "revision_id": row.get("revision_id"),
                "element_id": element_id,
                "ifc_global_id": row.get("ifc_global_id"),
                "ifc_class": row.get("ifc_class"),
                "element_name": row.get("element_name"),
                "category": category,
                "storey_name": storey_name,
                "metric_name": "count",
                "quantity": Decimal("1.0000"),
                "unit": "count",
                "source": QtoSource.GEOMETRY_DERIVED.value,
                "calculation_method": "unique_element_id_count",
                "source_property_ref": "element_count",
            }
        )

        fallback_units = {
            "length": normalize_unit_symbol(str(row["length_unit"])) if row.get("length_unit") else None,
            "area": normalize_unit_symbol(str(row["area_unit"])) if row.get("area_unit") else None,
            "volume": normalize_unit_symbol(str(row["volume_unit"])) if row.get("volume_unit") else None,
        }

        candidates = _flatten_qto_candidates(qto_json)

        for metric_name, target_unit in _PRIMARY_LEGACY_METRICS:
            metric_candidates = candidates.get(metric_name, [])
            if not metric_candidates:
                flagged.append(
                    {
                        "element_id": str(element_id),
                        "ifc_global_id": row.get("ifc_global_id"),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "MISSING_QUANTITY",
                        "source_property_ref": None,
                    }
                )
                continue

            extracted = False
            last_flag: dict[str, Any] | None = None
            for prop_ref, raw_val, raw_unit in metric_candidates:
                dec_val = _to_decimal(raw_val)
                if dec_val is None:
                    last_flag = {
                        "element_id": str(element_id),
                        "ifc_global_id": row.get("ifc_global_id"),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "MISSING_OR_INVALID_VALUE",
                        "source_property_ref": prop_ref,
                    }
                    continue
                if dec_val <= Decimal("0"):
                    last_flag = {
                        "element_id": str(element_id),
                        "ifc_global_id": row.get("ifc_global_id"),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "NON_POSITIVE_QUANTITY",
                        "source_property_ref": prop_ref,
                    }
                    continue

                unit_expr = raw_unit or fallback_units.get(metric_name)
                if not unit_expr:
                    last_flag = {
                        "element_id": str(element_id),
                        "ifc_global_id": row.get("ifc_global_id"),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "MISSING_UNIT",
                        "source_property_ref": prop_ref,
                    }
                    continue

                try:
                    converted = convert_decimal_quantity(dec_val, unit_expr, target_unit)
                except UnitValidationError:
                    last_flag = {
                        "element_id": str(element_id),
                        "ifc_global_id": row.get("ifc_global_id"),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": f"UNIT_MISMATCH:{unit_expr}->{target_unit}",
                        "source_property_ref": prop_ref,
                    }
                    continue

                qto_lines.append(
                    {
                        "project_id": row.get("project_id"),
                        "revision_id": row.get("revision_id"),
                        "element_id": element_id,
                        "ifc_global_id": row.get("ifc_global_id"),
                        "ifc_class": row.get("ifc_class"),
                        "element_name": row.get("element_name"),
                        "category": category,
                        "storey_name": storey_name,
                        "metric_name": metric_name,
                        "quantity": converted.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                        "unit": target_unit,
                        "source": QtoSource.IFC_QTO_PSET.value,
                        "calculation_method": f"ifc_qto_pset_json:{prop_ref}",
                        "source_property_ref": prop_ref,
                    }
                )
                extracted = True
                break

            if not extracted and last_flag is not None:
                flagged.append(last_flag)

    return qto_lines, flagged


def extract_quantities_from_elements(element_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract deterministic QTO lines from element rows using Pint + Decimal."""
    qto_lines, _ = extract_quantities_with_report(element_rows)
    return qto_lines


def price_qto_lines(
    qto_lines: list[dict[str, Any]],
    catalog_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Price QTO lines against user-supplied catalog items using exact Decimal arithmetic.

    Matching rules:
    - Matches strictly by ``(category, metric_name)`` (case-insensitive, trimmed).
    - Converts compatible units via Pint; marks incompatible units ``UNIT_MISMATCH``.
    - Marks unmatched lines ``UNPRICED`` with ``unit_rate=None`` and ``line_total=None``
      (never substitutes ``$0``).
    """
    catalog_index: dict[tuple[str, str], dict[str, Any]] = {}
    for item in catalog_items:
        cat = item.get("category")
        metric = item.get("metric_name")
        if cat is None or metric is None:
            continue
        key = (str(cat).strip().lower(), str(metric).strip().lower())
        if key[0] and key[1] and key not in catalog_index:
            catalog_index[key] = item

    result_lines: list[dict[str, Any]] = []
    total_priced_amount = Decimal("0.00")
    priced_line_count = 0
    unpriced_line_count = 0
    unit_mismatch_count = 0
    unmatched_count = 0

    for line in qto_lines:
        qto_line_id = line.get("id") or line.get("qto_line_id")
        category = str(line.get("category") or "").strip()
        metric_name = str(line.get("metric_name") or "").strip()
        qto_unit = str(line.get("unit") or "").strip()
        qty_dec = _to_decimal(line.get("quantity"))

        common_meta = {
            "qto_line_id": qto_line_id,
            "element_id": line.get("element_id"),
            "ifc_global_id": line.get("ifc_global_id"),
            "ifc_class": line.get("ifc_class"),
            "element_name": line.get("element_name"),
            "storey_name": line.get("storey_name"),
            "qto_source": line.get("source"),
            "calculation_method": line.get("calculation_method"),
            "category": category or None,
            "metric_name": metric_name or None,
            "qto_unit": qto_unit,
        }

        if qty_dec is None:
            unpriced_line_count += 1
            unmatched_count += 1
            result_lines.append(
                {
                    **common_meta,
                    "cost_item_id": None,
                    "cost_code": None,
                    "description": None,
                    "quantity": Decimal("0.0000"),
                    "catalog_unit": None,
                    "converted_quantity": None,
                    "unit_rate": None,
                    "rate_source": None,
                    "effective_date": None,
                    "line_total": None,
                    "pricing_status": "UNPRICED",
                    "note": "Invalid or missing quantity value.",
                }
            )
            continue

        key = (category.lower(), metric_name.lower())
        matched = catalog_index.get(key)

        if matched is None:
            unpriced_line_count += 1
            unmatched_count += 1
            result_lines.append(
                {
                    **common_meta,
                    "cost_item_id": None,
                    "cost_code": None,
                    "description": None,
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "catalog_unit": None,
                    "converted_quantity": None,
                    "unit_rate": None,
                    "rate_source": None,
                    "effective_date": None,
                    "line_total": None,
                    "pricing_status": "UNPRICED",
                    "note": f"No user-supplied rate found for ({category}, {metric_name}).",
                }
            )
            continue

        rate_dec = _to_decimal(matched.get("unit_rate"))
        if rate_dec is None:
            unpriced_line_count += 1
            unmatched_count += 1
            result_lines.append(
                {
                    **common_meta,
                    "cost_item_id": matched.get("id"),
                    "cost_code": matched.get("cost_code"),
                    "description": matched.get("description"),
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "catalog_unit": str(matched.get("unit") or "").strip() or None,
                    "converted_quantity": None,
                    "unit_rate": None,
                    "rate_source": matched.get("rate_source"),
                    "effective_date": matched.get("effective_date"),
                    "line_total": None,
                    "pricing_status": "UNPRICED",
                    "note": "Catalog item has no unit rate specified.",
                }
            )
            continue
        if rate_dec < Decimal("0"):
            raise ValueError(
                f"Catalog item '{matched.get('cost_code')}' has negative unit_rate: {rate_dec}"
            )

        catalog_unit = str(matched.get("unit") or "").strip()
        try:
            converted_qty = convert_decimal_quantity(qty_dec, qto_unit, catalog_unit)
        except UnitValidationError as exc:
            unpriced_line_count += 1
            unit_mismatch_count += 1
            result_lines.append(
                {
                    **common_meta,
                    "cost_item_id": matched.get("id"),
                    "cost_code": matched.get("cost_code"),
                    "description": matched.get("description"),
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "catalog_unit": catalog_unit or None,
                    "converted_quantity": None,
                    "unit_rate": None,
                    "rate_source": matched.get("rate_source"),
                    "effective_date": matched.get("effective_date"),
                    "line_total": None,
                    "pricing_status": "UNIT_MISMATCH",
                    "note": str(exc),
                }
            )
            continue

        quantized_rate = rate_dec.quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP)
        line_total = (converted_qty * rate_dec).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
        total_priced_amount = (total_priced_amount + line_total).quantize(
            MONEY_QUANTUM, rounding=ROUND_HALF_UP
        )
        priced_line_count += 1

        note = None
        if normalize_unit_symbol(qto_unit) != normalize_unit_symbol(catalog_unit):
            note = f"Converted {qty_dec.quantize(QTY_QUANTUM)} {qto_unit} -> {converted_qty.quantize(QTY_QUANTUM)} {catalog_unit}."

        result_lines.append(
            {
                **common_meta,
                "cost_item_id": matched.get("id"),
                "cost_code": matched.get("cost_code"),
                "description": matched.get("description"),
                "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                "catalog_unit": catalog_unit,
                "converted_quantity": converted_qty.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                "unit_rate": quantized_rate,
                "rate_source": matched.get("rate_source"),
                "effective_date": matched.get("effective_date"),
                "line_total": line_total,
                "pricing_status": "PRICED",
                "note": note,
            }
        )

    return {
        "lines": result_lines,
        "total_priced_amount": total_priced_amount,
        "priced_line_count": priced_line_count,
        "unpriced_line_count": unpriced_line_count,
        "unit_mismatch_count": unit_mismatch_count,
        "unmatched_count": unmatched_count,
    }
