"""Deterministic QTO extraction and BOQ pricing service using Pint + Decimal.

Honesty invariants:
- Never invent market unit rates or silently substitute $0 for missing rates.
- Never guess missing quantities or missing physical units; skip and flag explicitly.
- Preserve exact Decimal arithmetic for currency totals (quantized to 0.01).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import pint

from app.shared.enums import QtoSource
from app.shared.units import UnitValidationError, ureg

METHOD_VERSION = "1.0.0"

QTY_QUANTUM = Decimal("0.0001")
MONEY_QUANTUM = Decimal("0.01")
RATE_QUANTUM = Decimal("0.0001")
CONV_CLEAN_QUANTUM = Decimal("0.0000000001")

COUNT_UNITS = frozenset({"count", "ea", "each", "pcs", "pc", "unit", "units", "no", "nr", "nos"})

_UNIT_ALIASES: dict[str, str] = {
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
    "ft3": "ft^3",
    "ft³": "ft^3",
    "cuft": "ft^3",
    "in2": "in^2",
    "in²": "in^2",
    "in3": "in^3",
    "in³": "in^3",
    "yd2": "yd^2",
    "yd3": "yd^3",
    # IFC IfcSIUnitName enum strings stored by BIM parser/generator
    "metre": "m",
    "meter": "m",
    "milli_metre": "mm",
    "millimetre": "mm",
    "millimeter": "mm",
    "centi_metre": "cm",
    "centimetre": "cm",
    "centimeter": "cm",
    "deci_metre": "dm",
    "kilo_metre": "km",
    "square_metre": "m^2",
    "square_meter": "m^2",
    "square_milli_metre": "mm^2",
    "square_millimetre": "mm^2",
    "square_centi_metre": "cm^2",
    "square_centimetre": "cm^2",
    "cubic_metre": "m^3",
    "cubic_meter": "m^3",
    "cubic_milli_metre": "mm^3",
    "cubic_millimetre": "mm^3",
    "cubic_centi_metre": "cm^3",
    "cubic_centimetre": "cm^3",
    "foot": "ft",
    "square_foot": "ft^2",
    "cubic_foot": "ft^3",
    "inch": "in",
    "square_inch": "in^2",
    "cubic_inch": "in^3",
}

_TARGET_SI_UNITS: dict[str, str] = {
    "length": "m",
    "area": "m^2",
    "volume": "m^3",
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


def normalize_unit_symbol(unit: str) -> str:
    """Normalize common AEC unit aliases into canonical Pint expressions."""
    cleaned = unit.strip()
    lower = cleaned.lower()
    if lower in COUNT_UNITS:
        return "count"
    if lower in _UNIT_ALIASES:
        return _UNIT_ALIASES[lower]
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
        # Still validate unit expression via Pint so bogus identical strings are rejected.
        validate_unit_expression(norm_from)
        return value

    try:
        converted = ureg.Quantity(value, norm_from).to(norm_to)
        mag = converted.magnitude
        dec_mag = mag if isinstance(mag, Decimal) else Decimal(str(mag))
        # Clean tiny float-factor noise introduced by Pint's internal conversion factors.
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


def _flatten_qto_candidates(qto_json: dict[str, Any]) -> dict[str, list[tuple[str, Any, str | None]]]:
    """Collect candidate properties from flat or IFC-pset-nested qto_json dictionaries."""
    # Map normalized alias -> canonical metric + implied unit
    alias_lookup: dict[str, tuple[str, str | None]] = {}
    for canonical, aliases in _METRIC_ALIASES.items():
        for alias, implied_unit in aliases:
            alias_lookup[alias] = (canonical, implied_unit)

    candidates: dict[str, list[tuple[str, Any, str | None]]] = {
        "length": [],
        "area": [],
        "volume": [],
    }

    def _inspect_mapping(mapping: dict[str, Any], prefix: str) -> None:
        # Look up explicit sibling unit hints such as {"length": 300, "length_unit": "cm"}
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
                # Nested property set (e.g., {"Qto_WallBaseQuantities": {"Length": ...}})
                _inspect_mapping(value, prop_ref)

    _inspect_mapping(qto_json, "")
    return candidates


def extract_quantities_with_report(
    element_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract deterministic QTO lines plus explicit flags for missing/invalid quantities.

    For each element:
    - Always emits a discrete ``count`` line (1.0000) tagged ``GEOMETRY_DERIVED``.
    - Extracts ``length`` (``m``), ``area`` (``m^2``), and ``volume`` (``m^3``) strictly
      from ``qto_json`` tagged ``IFC_QTO_PSET``, normalizing compatible units via Pint.
    - Never guesses missing quantities or units; appends explicit skip records to ``flagged``.
    """
    qto_lines: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []

    for row in element_rows:
        element_id = row.get("element_id")
        category = str(row.get("category") or "UNKNOWN").strip() or "UNKNOWN"
        storey_name = row.get("storey_name")
        qto_json = row.get("qto_json")
        if not isinstance(qto_json, dict):
            qto_json = {}

        # 1. Always emit deterministic element count = 1.
        qto_lines.append(
            {
                "element_id": element_id,
                "category": category,
                "storey_name": storey_name,
                "metric_name": "count",
                "quantity": Decimal("1.0000"),
                "unit": "count",
                "source": QtoSource.GEOMETRY_DERIVED.value,
                "source_property_ref": "element_count",
            }
        )

        # Optional model-level fallback units provided by caller (e.g. BimModel units).
        fallback_units = {
            "length": row.get("length_unit"),
            "area": row.get("area_unit"),
            "volume": row.get("volume_unit"),
        }

        candidates = _flatten_qto_candidates(qto_json)

        for metric_name, target_unit in _TARGET_SI_UNITS.items():
            metric_candidates = candidates.get(metric_name, [])
            if not metric_candidates:
                flagged.append(
                    {
                        "element_id": str(element_id),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "MISSING_QUANTITY",
                        "source_property_ref": None,
                    }
                )
                continue

            # Select candidate in canonical priority order (first valid entry wins).
            extracted = False
            last_flag: dict[str, Any] | None = None
            for prop_ref, raw_val, raw_unit in metric_candidates:
                dec_val = _to_decimal(raw_val)
                if dec_val is None:
                    last_flag = {
                        "element_id": str(element_id),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "MISSING_OR_INVALID_VALUE",
                        "source_property_ref": prop_ref,
                    }
                    continue
                if dec_val <= Decimal("0"):
                    last_flag = {
                        "element_id": str(element_id),
                        "category": category,
                        "metric_name": metric_name,
                        "reason": "NON_POSITIVE_QUANTITY",
                        "source_property_ref": prop_ref,
                    }
                    continue

                unit_expr = raw_unit or (
                    str(fallback_units[metric_name]) if fallback_units.get(metric_name) else None
                )
                if not unit_expr:
                    last_flag = {
                        "element_id": str(element_id),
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
                        "category": category,
                        "metric_name": metric_name,
                        "reason": f"UNIT_MISMATCH:{unit_expr}->{target_unit}",
                        "source_property_ref": prop_ref,
                    }
                    continue

                qto_lines.append(
                    {
                        "element_id": element_id,
                        "category": category,
                        "storey_name": storey_name,
                        "metric_name": metric_name,
                        "quantity": converted.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                        "unit": target_unit,
                        "source": QtoSource.IFC_QTO_PSET.value,
                        "source_property_ref": prop_ref,
                    }
                )
                extracted = True
                break

            if not extracted and last_flag is not None:
                flagged.append(last_flag)

    return qto_lines, flagged


def extract_quantities_from_elements(element_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract deterministic QTO lines from element rows using Pint + Decimal.

    Missing or invalid quantities are skipped rather than guessed. Call
    ``extract_quantities_with_report`` when explicit skip flags are also needed.
    """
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

        if qty_dec is None:
            unpriced_line_count += 1
            unmatched_count += 1
            result_lines.append(
                {
                    "qto_line_id": qto_line_id,
                    "cost_item_id": None,
                    "cost_code": None,
                    "category": category or None,
                    "metric_name": metric_name or None,
                    "quantity": Decimal("0.0000"),
                    "qto_unit": qto_unit,
                    "catalog_unit": None,
                    "converted_quantity": None,
                    "unit_rate": None,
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
                    "qto_line_id": qto_line_id,
                    "cost_item_id": None,
                    "cost_code": None,
                    "category": category or None,
                    "metric_name": metric_name or None,
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "qto_unit": qto_unit,
                    "catalog_unit": None,
                    "converted_quantity": None,
                    "unit_rate": None,
                    "line_total": None,
                    "pricing_status": "UNPRICED",
                    "note": f"No catalog rate found for ({category}, {metric_name}).",
                }
            )
            continue

        rate_dec = _to_decimal(matched.get("unit_rate"))
        if rate_dec is None:
            unpriced_line_count += 1
            unmatched_count += 1
            result_lines.append(
                {
                    "qto_line_id": qto_line_id,
                    "cost_item_id": matched.get("id"),
                    "cost_code": matched.get("cost_code"),
                    "category": category or None,
                    "metric_name": metric_name or None,
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "qto_unit": qto_unit,
                    "catalog_unit": str(matched.get("unit") or "").strip() or None,
                    "converted_quantity": None,
                    "unit_rate": None,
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
                    "qto_line_id": qto_line_id,
                    "cost_item_id": matched.get("id"),
                    "cost_code": matched.get("cost_code"),
                    "category": category or None,
                    "metric_name": metric_name or None,
                    "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                    "qto_unit": qto_unit,
                    "catalog_unit": catalog_unit or None,
                    "converted_quantity": None,
                    "unit_rate": None,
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

        result_lines.append(
            {
                "qto_line_id": qto_line_id,
                "cost_item_id": matched.get("id"),
                "cost_code": matched.get("cost_code"),
                "category": category or None,
                "metric_name": metric_name or None,
                "quantity": qty_dec.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                "qto_unit": qto_unit,
                "catalog_unit": catalog_unit,
                "converted_quantity": converted_qty.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP),
                "unit_rate": quantized_rate,
                "line_total": line_total,
                "pricing_status": "PRICED",
                "note": None,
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
