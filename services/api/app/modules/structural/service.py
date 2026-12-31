"""Unit-checked determinate structural checks (Euler-Bernoulli 2D beam & tributary loads).

Theory & scope:
- Closed-form linear-elastic, homogeneous, prismatic 1D Euler-Bernoulli beam equations.
- Strict Pint dimensionality validation & SI normalization via `app.shared.units`.
- Never invents missing E, I, SDL, or load combination factors.
- Does NOT perform OpenSeesPy FEA or code-based capacity/serviceability design.
"""

from __future__ import annotations

from uuid import UUID

import pint

from app.core.ids import new_uuid7
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    SupportType,
    TributaryLoadRequest,
)
from app.shared.enums import DataOrigin, ModuleName, ValidationStatus
from app.shared.envelope import (
    CalculationEnvelope,
    InputValue,
    OutputValue,
    WarningItem,
    compute_inputs_hash,
)
from app.shared.units import convert_quantity, ureg

METHOD_VERSION = "1.0.0"
EQUILIBRIUM_TOLERANCE = 1e-6


class EquilibriumCheckError(RuntimeError):
    """Raised if an internal static equilibrium or load-sum sanity check fails."""


def _software_engine_tag() -> str:
    return f"closed_form_euler_bernoulli;pint=={pint.__version__}"


def _is_same_unit(from_unit: str, target_unit: str) -> bool:
    return bool(ureg.Unit(from_unit) == ureg.Unit(target_unit))


def check_determinate_beam_2d(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: Beam2DCheckRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Compute reactions, max shear, max moment, and optional deflection for a 2D beam.

    Boundary conditions supported:
    - `SIMPLY_SUPPORTED`: pinned-roller beam under uniform distributed load `w`.
    - `CANTILEVER`: fixed-free beam under uniform distributed load `w`.

    Raises:
        UnitValidationError: If any supplied unit is invalid or dimensionally incompatible.
        EquilibriumCheckError: If vertical reaction sum fails to match total applied load.
    """
    span_m = convert_quantity(payload.span_value, payload.span_unit, "m")
    w_kn_m = convert_quantity(payload.uniform_load_value, payload.uniform_load_unit, "kN/m")
    w_n_m = convert_quantity(payload.uniform_load_value, payload.uniform_load_unit, "N/m")

    has_e = (
        payload.elastic_modulus_value is not None and payload.elastic_modulus_unit is not None
    )
    has_i = payload.inertia_value is not None and payload.inertia_unit is not None

    e_pa: float | None = None
    i_m4: float | None = None
    if has_e:
        assert payload.elastic_modulus_value is not None and payload.elastic_modulus_unit is not None
        e_pa = convert_quantity(payload.elastic_modulus_value, payload.elastic_modulus_unit, "Pa")
    if has_i:
        assert payload.inertia_value is not None and payload.inertia_unit is not None
        i_m4 = convert_quantity(payload.inertia_value, payload.inertia_unit, "m**4")

    inputs: dict[str, InputValue] = {
        "support_type": InputValue(
            value=payload.support_type.value,
            unit=None,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
        "span": InputValue(
            value=payload.span_value,
            unit=payload.span_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
        "uniform_load": InputValue(
            value=payload.uniform_load_value,
            unit=payload.uniform_load_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
    }
    if has_e:
        inputs["elastic_modulus"] = InputValue(
            value=payload.elastic_modulus_value,
            unit=payload.elastic_modulus_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        )
    if has_i:
        inputs["moment_of_inertia"] = InputValue(
            value=payload.inertia_value,
            unit=payload.inertia_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        )

    warnings: list[WarningItem] = []

    converted_notes: list[str] = []
    if not _is_same_unit(payload.span_unit, "m"):
        converted_notes.append(f"span '{payload.span_unit}' -> 'm'")
    if not _is_same_unit(payload.uniform_load_unit, "kN/m"):
        converted_notes.append(f"uniform_load '{payload.uniform_load_unit}' -> 'kN/m'")
    if has_e and payload.elastic_modulus_unit and not _is_same_unit(payload.elastic_modulus_unit, "Pa"):
        converted_notes.append(f"elastic_modulus '{payload.elastic_modulus_unit}' -> 'Pa'")
    if has_i and payload.inertia_unit and not _is_same_unit(payload.inertia_unit, "m**4"):
        converted_notes.append(f"moment_of_inertia '{payload.inertia_unit}' -> 'm**4'")
    if converted_notes:
        warnings.append(
            WarningItem(
                code="UNIT_CONVERSION_APPLIED",
                message="Inputs converted to SI internally: " + ", ".join(converted_notes) + ".",
            )
        )

    total_load_kn = w_kn_m * span_m
    outputs: dict[str, OutputValue] = {}

    if payload.support_type == SupportType.SIMPLY_SUPPORTED:
        method_name = "simply_supported_beam_euler_bernoulli_2d"
        reaction_left_kn = total_load_kn / 2.0
        reaction_right_kn = total_load_kn / 2.0
        max_shear_kn = total_load_kn / 2.0
        max_moment_kn_m = w_kn_m * (span_m**2) / 8.0
        sum_reactions_kn = reaction_left_kn + reaction_right_kn
        equilibrium_residual_kn = abs(sum_reactions_kn - total_load_kn)
        if equilibrium_residual_kn >= EQUILIBRIUM_TOLERANCE:
            raise EquilibriumCheckError(
                f"Vertical equilibrium check failed: |sum_reactions - total_load| = {equilibrium_residual_kn:.3e} kN."
            )
        outputs["reaction_left"] = OutputValue(
            value=reaction_left_kn, unit="kN", formula_note="w*L/2"
        )
        outputs["reaction_right"] = OutputValue(
            value=reaction_right_kn, unit="kN", formula_note="w*L/2"
        )
        outputs["max_shear"] = OutputValue(value=max_shear_kn, unit="kN", formula_note="w*L/2")
        outputs["max_moment"] = OutputValue(
            value=max_moment_kn_m, unit="kN*m", formula_note="w*L^2/8"
        )
        outputs["total_applied_load"] = OutputValue(
            value=total_load_kn, unit="kN", formula_note="w*L"
        )
        outputs["equilibrium_residual"] = OutputValue(
            value=equilibrium_residual_kn,
            unit="kN",
            formula_note="|reaction_left + reaction_right - w*L|",
        )
        if e_pa is not None and i_m4 is not None:
            delta_m = (5.0 * w_n_m * (span_m**4)) / (384.0 * e_pa * i_m4)
            delta_mm = convert_quantity(delta_m, "m", "mm")
            outputs["max_deflection"] = OutputValue(
                value=delta_mm, unit="mm", formula_note="5*w*L^4/(384*E*I)"
            )
        support_assumption = (
            "Ideal pinned-roller boundary conditions; self-weight excluded unless added to uniform_load."
        )
    else:
        method_name = "cantilever_beam_euler_bernoulli_2d"
        reaction_fixed_kn = total_load_kn
        max_shear_kn = total_load_kn
        max_moment_kn_m = w_kn_m * (span_m**2) / 2.0
        sum_reactions_kn = reaction_fixed_kn
        equilibrium_residual_kn = abs(sum_reactions_kn - total_load_kn)
        if equilibrium_residual_kn >= EQUILIBRIUM_TOLERANCE:
            raise EquilibriumCheckError(
                f"Vertical equilibrium check failed: |sum_reactions - total_load| = {equilibrium_residual_kn:.3e} kN."
            )
        outputs["reaction_fixed"] = OutputValue(
            value=reaction_fixed_kn, unit="kN", formula_note="w*L"
        )
        outputs["max_shear"] = OutputValue(value=max_shear_kn, unit="kN", formula_note="w*L")
        outputs["max_moment"] = OutputValue(
            value=max_moment_kn_m,
            unit="kN*m",
            formula_note="w*L^2/2 (magnitude at fixed support)",
        )
        outputs["total_applied_load"] = OutputValue(
            value=total_load_kn, unit="kN", formula_note="w*L"
        )
        outputs["equilibrium_residual"] = OutputValue(
            value=equilibrium_residual_kn,
            unit="kN",
            formula_note="|reaction_fixed - w*L|",
        )
        if e_pa is not None and i_m4 is not None:
            delta_m = (w_n_m * (span_m**4)) / (8.0 * e_pa * i_m4)
            delta_mm = convert_quantity(delta_m, "m", "mm")
            outputs["max_deflection"] = OutputValue(
                value=delta_mm, unit="mm", formula_note="w*L^4/(8*E*I)"
            )
        support_assumption = (
            "Ideal fully fixed support and free tip; self-weight excluded unless added to uniform_load."
        )

    if e_pa is None or i_m4 is None:
        missing_parts: list[str] = []
        if e_pa is None:
            missing_parts.append("elastic_modulus (E)")
        if i_m4 is None:
            missing_parts.append("moment_of_inertia (I)")
        warnings.append(
            WarningItem(
                code="DEFLECTION_OMITTED",
                message=(
                    "Deflection output omitted because "
                    + " and ".join(missing_parts)
                    + " not supplied. CivilAI never invents material stiffness or section inertia."
                ),
            )
        )

    warnings.append(
        WarningItem(
            code="REVIEW_REQUIRED",
            message="Safety-critical output requires review by a licensed structural engineer.",
        )
    )

    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=method_name,
        method_version=METHOD_VERSION,
        inputs=inputs,
    )

    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name=method_name,
        method_version=METHOD_VERSION,
        standard_ref=None,
        software_engine=_software_engine_tag(),
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Linear-elastic, homogeneous, prismatic 1D Euler-Bernoulli beam under static uniform load.",
            support_assumption,
            "Small deflections and negligible shear deformation assumed.",
        ],
        limitations=[
            "Does NOT perform code capacity design, cracking, shear stirrup, or deflection limit checks",
            "Does NOT include P-Delta effects, dynamic/seismic/wind loads, torsion, or support flexibility.",
            "Uses idealized 2D determinate mechanics only — NOT a replacement for 3D FEA or licensed engineering review.",
        ],
        warnings=warnings,
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stale_reason=None,
        linked_element_ids=list(payload.linked_element_ids),
        executed_by=executed_by,
    )


def compile_tributary_gravity_loads(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: TributaryLoadRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Compile unfactored gravity line load from explicit area loads and tributary width.

    Formula:
        `unfactored_line_load = (DL + SDL + LL) * tributary_width`  (`kPa * m -> kN/m` via Pint)

    Raises:
        UnitValidationError: If any supplied unit is invalid or dimensionally incompatible.
        EquilibriumCheckError: If component line loads fail to sum to the reported total.
    """
    method_name = "tributary_gravity_line_load"

    tributary_width_m = convert_quantity(
        payload.tributary_width_value, payload.tributary_width_unit, "m"
    )
    dead_load_kpa = convert_quantity(payload.dead_load_value, payload.dead_load_unit, "kPa")
    live_load_kpa = convert_quantity(payload.live_load_value, payload.live_load_unit, "kPa")

    has_sdl = (
        payload.superimposed_dead_load_value is not None
        and payload.superimposed_dead_load_unit is not None
    )
    sdl_kpa = 0.0
    if has_sdl:
        assert (
            payload.superimposed_dead_load_value is not None
            and payload.superimposed_dead_load_unit is not None
        )
        sdl_kpa = convert_quantity(
            payload.superimposed_dead_load_value, payload.superimposed_dead_load_unit, "kPa"
        )

    inputs: dict[str, InputValue] = {
        "tributary_width": InputValue(
            value=payload.tributary_width_value,
            unit=payload.tributary_width_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
        "dead_load": InputValue(
            value=payload.dead_load_value,
            unit=payload.dead_load_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
        "live_load": InputValue(
            value=payload.live_load_value,
            unit=payload.live_load_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        ),
    }
    if has_sdl:
        inputs["superimposed_dead_load"] = InputValue(
            value=payload.superimposed_dead_load_value,
            unit=payload.superimposed_dead_load_unit,
            source=DataOrigin.USER_MANUAL_INPUT,
            verified_by_user=payload.verified_by_user,
        )

    warnings: list[WarningItem] = []

    converted_notes: list[str] = []
    if not _is_same_unit(payload.tributary_width_unit, "m"):
        converted_notes.append(f"tributary_width '{payload.tributary_width_unit}' -> 'm'")
    if not _is_same_unit(payload.dead_load_unit, "kPa"):
        converted_notes.append(f"dead_load '{payload.dead_load_unit}' -> 'kPa'")
    if not _is_same_unit(payload.live_load_unit, "kPa"):
        converted_notes.append(f"live_load '{payload.live_load_unit}' -> 'kPa'")
    if (
        has_sdl
        and payload.superimposed_dead_load_unit
        and not _is_same_unit(payload.superimposed_dead_load_unit, "kPa")
    ):
        converted_notes.append(
            f"superimposed_dead_load '{payload.superimposed_dead_load_unit}' -> 'kPa'"
        )
    if converted_notes:
        warnings.append(
            WarningItem(
                code="UNIT_CONVERSION_APPLIED",
                message="Inputs converted to SI internally: " + ", ".join(converted_notes) + ".",
            )
        )

    width_q = ureg.Quantity(tributary_width_m, "m")
    dead_line_kn_m = float((ureg.Quantity(dead_load_kpa, "kPa") * width_q).to("kN/m").magnitude)
    live_line_kn_m = float((ureg.Quantity(live_load_kpa, "kPa") * width_q).to("kN/m").magnitude)
    sdl_line_kn_m = (
        float((ureg.Quantity(sdl_kpa, "kPa") * width_q).to("kN/m").magnitude) if has_sdl else 0.0
    )

    total_area_kpa = dead_load_kpa + sdl_kpa + live_load_kpa
    unfactored_line_kn_m = float(
        (ureg.Quantity(total_area_kpa, "kPa") * width_q).to("kN/m").magnitude
    )

    sum_residual = abs((dead_line_kn_m + sdl_line_kn_m + live_line_kn_m) - unfactored_line_kn_m)
    if sum_residual >= EQUILIBRIUM_TOLERANCE:
        raise EquilibriumCheckError(
            f"Tributary load summation check failed: residual = {sum_residual:.3e} kN/m."
        )

    outputs: dict[str, OutputValue] = {
        "dead_line_load": OutputValue(
            value=dead_line_kn_m, unit="kN/m", formula_note="DL * tributary_width"
        ),
        "live_line_load": OutputValue(
            value=live_line_kn_m, unit="kN/m", formula_note="LL * tributary_width"
        ),
        "total_area_load": OutputValue(
            value=total_area_kpa,
            unit="kPa",
            formula_note="DL + SDL + LL (unfactored)" if has_sdl else "DL + LL (unfactored; SDL omitted)",
        ),
        "unfactored_line_load": OutputValue(
            value=unfactored_line_kn_m,
            unit="kN/m",
            formula_note="(DL + SDL + LL) * tributary_width"
            if has_sdl
            else "(DL + LL) * tributary_width",
        ),
    }
    if has_sdl:
        outputs["superimposed_dead_line_load"] = OutputValue(
            value=sdl_line_kn_m, unit="kN/m", formula_note="SDL * tributary_width"
        )
    else:
        warnings.append(
            WarningItem(
                code="SDL_OMITTED",
                message=(
                    "superimposed_dead_load was not supplied and is excluded (not assumed)."
                ),
            )
        )

    warnings.append(
        WarningItem(
            code="UNFACTORED_SERVICE_LOAD",
            message=(
                "Output is an unfactored service load — load combination factors require engineer confirmation "
                "for the applicable design code and jurisdiction."
            ),
        )
    )
    warnings.append(
        WarningItem(
            code="REVIEW_REQUIRED",
            message="Safety-critical output requires review by a licensed structural engineer.",
        )
    )

    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=method_name,
        method_version=METHOD_VERSION,
        inputs=inputs,
    )

    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name=method_name,
        method_version=METHOD_VERSION,
        standard_ref=None,
        software_engine=_software_engine_tag(),
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Uniform gravity area loads distributed linearly across a constant tributary width.",
            "Dead load, live load, and optional superimposed dead load are strictly user-supplied and unfactored.",
        ],
        limitations=[
            "Does NOT apply load combination factors (ULS/SLS) — load combination factors require engineer confirmation.",
            "Does NOT perform live load reduction, pattern loading, self-weight estimation, or code capacity design.",
            "Does NOT include lateral (wind/seismic), point, or trapezoidal loads.",
        ],
        warnings=warnings,
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=False,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stale_reason=None,
        linked_element_ids=list(payload.linked_element_ids),
        executed_by=executed_by,
    )
