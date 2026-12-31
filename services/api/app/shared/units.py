"""Mandatory Pint-backed unit validation and SI conversion layer."""

import pint

ureg = pint.UnitRegistry()


class UnitValidationError(ValueError):
    """Raised when a supplied physical unit is invalid or dimensionally incompatible."""


def convert_quantity(value: float, from_unit: str, to_unit: str) -> float:
    """Validate dimensionality via Pint and convert value into target unit."""
    try:
        qty = ureg.Quantity(value, from_unit)
        converted = qty.to(to_unit)
        return float(converted.magnitude)
    except pint.DimensionalityError as exc:
        raise UnitValidationError(
            f"Incompatible unit '{from_unit}' for expected target '{to_unit}'."
        ) from exc
    except (pint.UndefinedUnitError, ValueError, TypeError) as exc:
        raise UnitValidationError(f"Invalid unit expression '{from_unit}': {exc}") from exc


def check_unit_compatible(unit: str, expected_unit: str) -> bool:
    """Return True if unit shares dimensionality with expected_unit."""
    try:
        return bool(ureg.Quantity(1.0, unit).is_compatible_with(expected_unit))
    except (pint.UndefinedUnitError, ValueError, TypeError):
        return False
