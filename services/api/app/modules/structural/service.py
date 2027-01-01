"""Unit-checked determinate structural checks, NumPy/SciPy 2D frame DSM, and reports.

Theory & scope:
- Closed-form linear-elastic, homogeneous, prismatic 1D Euler-Bernoulli beam equations.
- NumPy + SciPy 2D Euler-Bernoulli Direct Stiffness Method (DSM) matrix frame solver.
- Strict Pint dimensionality validation & SI normalization via `app.shared.units`.
- Dynamic OpenSeesPy runtime investigation without fabricating FEA results.
- Never invents missing E, I, A, loads, boundary conditions, SDL, or load combination factors.
- Does NOT perform code-based capacity/serviceability design checks.
"""

from __future__ import annotations

import html
import importlib.util
import sys
from typing import Any
from uuid import UUID

import numpy as np
import pint
import scipy

from app.core.config import get_settings
from app.core.ids import new_uuid7
from app.modules.structural.frame_solver import (
    solve_frame_2d_dsm,
    validate_structural_model,
)
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    EngineCapabilitiesResponse,
    ResultClassification,
    StructuralModelRequest,
    SupportType,
    TributaryLoadRequest,
)
from app.modules.validation.schemas import CalcRunResponse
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
FRAME_DSM_METHOD_NAME = "direct_stiffness_2d_euler_bernoulli"
FRAME_DSM_METHOD_VERSION = "1.0.0"
EQUILIBRIUM_TOLERANCE = 1e-6


class EquilibriumCheckError(RuntimeError):
    """Raised if an internal static equilibrium or load-sum sanity check fails."""


class ModelValidationFailedError(ValueError):
    """Raised when a 2D structural model fails Stage 2 input validation."""

    def __init__(self, validation_payload: dict[str, Any]) -> None:
        super().__init__("Structural model failed input validation.")
        self.validation_payload = validation_payload


def _software_engine_tag() -> str:
    return f"closed_form_euler_bernoulli;pint=={pint.__version__}"


def _dsm_engine_tag() -> str:
    return f"numpy=={np.__version__};scipy=={scipy.__version__};pint=={pint.__version__};dsm_2d_euler_bernoulli"


def _is_same_unit(from_unit: str, target_unit: str) -> bool:
    return bool(ureg.Unit(from_unit) == ureg.Unit(target_unit))


def classify_result_label(
    *,
    is_synthetic_demo: bool,
    validation_status: ValidationStatus,
    outputs: dict[str, Any],
) -> ResultClassification:
    """Compute honest primary classification label for a structural calculation run."""
    if validation_status == ValidationStatus.APPROVED_BY_ENGINEER:
        return ResultClassification.ENGINEER_APPROVED
    if is_synthetic_demo:
        return ResultClassification.DEMONSTRATION
    ind_check_raw = outputs.get("independent_check")
    if isinstance(ind_check_raw, dict):
        ind_val = ind_check_raw.get("value") if "value" in ind_check_raw else ind_check_raw
        if isinstance(ind_val, dict) and ind_val.get("passed") is True:
            return ResultClassification.INDEPENDENTLY_CHECKED
    return ResultClassification.CALCULATED


def get_engine_capabilities() -> EngineCapabilitiesResponse:
    """Report live runtime availability of NumPy/SciPy DSM, Pint, OpenSeesPy, and code design."""
    settings = get_settings()
    py_ver = sys.version.split()[0]
    py_major_minor = (sys.version_info.major, sys.version_info.minor)
    opensees_spec = importlib.util.find_spec("openseespy")
    worker_url_configured = bool(settings.civilai_opensees_worker_url)

    opensees_available = False
    opensees_status = "UNAVAILABLE"
    if worker_url_configured:
        opensees_status = "WORKER_URL_CONFIGURED_UNVERIFIED"
        opensees_reason = (
            "CIVILAI_OPENSEES_WORKER_URL is set, but live worker handshake/benchmarks are not "
            "yet verified in this module."
        )
    elif opensees_spec is not None and py_major_minor == (3, 12):
        opensees_available = True
        opensees_status = "LOCAL_PACKAGE_FOUND_UNBENCHMARKED"
        opensees_reason = (
            "openseespy package detected in Python 3.12 runtime; dedicated CivilAI adapter & "
            "benchmark gate required before enabling."
        )
    else:
        if sys.platform == "win32" and py_major_minor != (3, 12):
            opensees_reason = (
                f"Active runtime is Python {py_ver} on Windows x64. The `openseespywin` wheel binds "
                "directly to python312.dll (requires Python 3.12). `openseespy` is not installed and "
                "no external worker URL (CIVILAI_OPENSEES_WORKER_URL) is configured."
            )
        else:
            opensees_reason = (
                f"`openseespy` package is not installed in Python {py_ver} and no external worker URL "
                "(CIVILAI_OPENSEES_WORKER_URL) is configured."
            )

    return EngineCapabilitiesResponse(
        python_version=py_ver,
        active_engines=[
            {
                "id": "dsm_2d_euler_bernoulli",
                "name": "2D Direct Stiffness Method (Euler-Bernoulli Frame/Beam)",
                "status": "AVAILABLE",
                "software_engine": _dsm_engine_tag(),
                "capabilities": [
                    "Multi-member 2D plane frames, continuous beams, cantilevers, propped cantilevers, portal frames",
                    "NumPy global stiffness assembly & Jacobi-scaled condition-number stability check",
                    "SciPy linear solve (scipy.linalg.solve)",
                    "Exact Hermite + fixed-end particular deflection, shear & moment diagrams",
                    "Automatic global static equilibrium check (sum Fx, sum Fy, sum M)",
                    "Automatic independent closed-form cross-check for single-span horizontal beams",
                ],
                "limitations": [
                    "Linear-elastic small-displacement 2D only (no P-Delta, shear deformation, cracking, or dynamics)",
                    "Does NOT perform code capacity design (IS/ACI/AISC/Eurocode)",
                ],
            },
            {
                "id": "closed_form_euler_bernoulli",
                "name": "Determinate 2D Beam & Tributary Gravity Load Checks",
                "status": "AVAILABLE",
                "software_engine": _software_engine_tag(),
                "capabilities": [
                    "Simply supported & cantilever uniform-load closed-form checks",
                    "Unfactored tributary gravity line load compilation (DL + optional SDL + LL)",
                    "Strict Pint dimensional validation & SI conversion",
                ],
                "limitations": [
                    "Single-span determinate beams only; no code design checks or load factor combinations",
                ],
            },
        ],
        openseespy={
            "available": opensees_available,
            "status": opensees_status,
            "package_installed": opensees_spec is not None,
            "worker_url_configured": worker_url_configured,
            "python_version": py_ver,
            "required_windows_python": "3.12",
            "reason": opensees_reason,
            "recommended_integration": (
                "Deploy an isolated Python 3.12 worker (Docker/WSL2 Linux or Python 3.12 venv) "
                "exposing OpenSeesPy and configure CIVILAI_OPENSEES_WORKER_URL. Pass independent "
                "benchmark verification before enabling."
            ),
            "endpoint_behavior": "POST /structural/opensees/analyze returns honest HTTP 501 INTEGRATION_NOT_CONFIGURED.",
        },
        code_design={
            "available": False,
            "status": "PRELIMINARY_IS_CHECKS_ONLY",
            "implemented_checks": [
                "IS 456:2000 (Am. 1-6) singly & doubly reinforced RC beam + stirrups (/is/beam-lsm, /is/beam-detailed)",
                "IS 456:2000 torsion (/is/torsion) & flanged T-beam (/is/t-beam)",
                "IS 456:2000 short axial (/is/short-column) & slender/biaxial column (/is/biaxial-column)",
                "IS 456:2000 Table 18 / IS 875 load combinations (/is/load-combinations)",
                "IS 875 (Part 3):2015 static wind (/is/wind-load) & gust screening (/is/wind-gust)",
                "IS 1893 (Part 1):2016 base shear (/is/seismic-base-shear) & vertical distribution/drift (/is/seismic-distribution)",
                "IS 13920:2016 ductile detailing screening (/is/ductile-is13920)",
                "IS 800:2007/2026 steel member limit states (/is/steel-member)",
                "IS 10262:2019 concrete trial mix proportioning (/is/mix-design)",
                "IS 6403:1981 shallow bearing capacity (/is/bearing-capacity), IS 8009 elastic settlement (/is/settlement), IS 2911 cohesive pile (/is/pile-capacity), IS 1498 soil classification (/is/soil-classification)",
                "IS 1200 (Part 2):2025 concrete deduction rule calculator (/is/qto-deductions)",
            ],
            "not_implemented": [
                "Automated full-building 3D dynamic response spectrum / nonlinear time-history FEA (OpenSeesPy)",
                "Long-term clay consolidation settlement, pile group efficiency, granular piles & rock sockets",
                "Steel lateral-torsional buckling (Cl. 8.2.2) & bolted/welded connection design",
                "IS 13920 joint shear reinforcement (Cl. 9) & shear wall boundary elements (Cl. 10)",
            ],
            "reason": (
                "Preliminary deterministic IS 456/875/1893 checks are implemented with step-by-step clause "
                "traceability and always return ENGINEER_REVIEW_REQUIRED. Full certified code design remains UNAVAILABLE."
            ),
            "endpoint_behavior": "POST /structural/code-design returns honest HTTP 501 INTEGRATION_NOT_CONFIGURED.",
        },
    )


def run_frame_2d_analysis(
    *,
    project_id: UUID,
    revision_id: UUID,
    payload: StructuralModelRequest,
    executed_by: UUID | None = None,
) -> CalculationEnvelope:
    """Validate and solve a 2D structural frame/beam model via NumPy/SciPy DSM."""
    validation_report, norm_model = validate_structural_model(payload)
    if not validation_report.is_valid or norm_model is None:
        raise ModelValidationFailedError(validation_report.model_dump(mode="json"))

    results = solve_frame_2d_dsm(norm_model)

    data_origin = (
        DataOrigin.SYNTHETIC_DEMO if payload.is_synthetic_demo else DataOrigin.USER_MANUAL_INPUT
    )
    inputs: dict[str, InputValue] = {
        "model_name": InputValue(
            value=payload.model_name,
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "description": InputValue(
            value=payload.description,
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "design_code_note": InputValue(
            value=payload.design_code_note,
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "materials": InputValue(
            value=[m.model_dump(mode="json") for m in payload.materials],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "sections": InputValue(
            value=[s.model_dump(mode="json") for s in payload.sections],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "nodes": InputValue(
            value=[n.model_dump(mode="json") for n in payload.nodes],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "members": InputValue(
            value=[m.model_dump(mode="json") for m in payload.members],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "nodal_loads": InputValue(
            value=[nl.model_dump(mode="json") for nl in payload.nodal_loads],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
        "member_loads": InputValue(
            value=[ml.model_dump(mode="json") for ml in payload.member_loads],
            unit=None,
            source=data_origin,
            verified_by_user=payload.verified_by_user,
        ),
    }

    ind_check = results["independent_check"]
    classification = (
        ResultClassification.DEMONSTRATION
        if payload.is_synthetic_demo
        else (
            ResultClassification.INDEPENDENTLY_CHECKED
            if isinstance(ind_check, dict) and ind_check.get("passed") is True
            else ResultClassification.CALCULATED
        )
    )

    outputs: dict[str, OutputValue] = {
        "result_classification": OutputValue(
            value=classification.value,
            unit=None,
            formula_note="DEMONSTRATION | CALCULATED | INDEPENDENTLY_CHECKED | ENGINEER_APPROVED",
        ),
        "max_abs_displacement": OutputValue(
            value=results["summary"]["max_abs_displacement_mm"],
            unit="mm",
            formula_note="max ||u|| across nodes and sampled member points",
        ),
        "max_abs_shear": OutputValue(
            value=results["summary"]["max_abs_shear_kn"],
            unit="kN",
            formula_note="max |V(x)| across all members",
        ),
        "max_abs_moment": OutputValue(
            value=results["summary"]["max_abs_moment_kn_m"],
            unit="kN*m",
            formula_note="max |M(x)| across all members",
        ),
        "max_abs_axial": OutputValue(
            value=results["summary"]["max_abs_axial_kn"],
            unit="kN",
            formula_note="max |N(x)| across all members",
        ),
        "equilibrium": OutputValue(
            value=results["equilibrium"],
            unit="kN / kN*m",
            formula_note="sum(F_ext + R_sup) == 0",
        ),
        "dof_summary": OutputValue(
            value={
                "dof_count": results["dof_count"],
                "free_dof_count": results["free_dof_count"],
                "restrained_dof_count": results["restrained_dof_count"],
                "stiffness_condition_number": results["stiffness_condition_number"],
            },
            unit=None,
            formula_note="3 DOFs per 2D node [ux, uy, rz]; Jacobi-scaled condition number",
        ),
        "node_displacements": OutputValue(
            value=results["node_displacements"],
            unit="mm / mrad",
            formula_note="scipy.linalg.solve(K_ff, F_f)",
        ),
        "support_reactions": OutputValue(
            value=results["support_reactions"],
            unit="kN / kN*m",
            formula_note="R = K*u - F_total at restrained DOFs",
        ),
        "member_results": OutputValue(
            value=results["member_results"],
            unit="kN / kN*m / mm",
            formula_note="f_local = k_l * T * u_e - f_fef_local; Hermite + particular deflection",
        ),
        "sign_convention": OutputValue(
            value=results["sign_convention"],
            unit=None,
            formula_note="Global right-handed +X/+Y/+Mz(CCW); sagging moment +",
        ),
    }
    if ind_check is not None:
        outputs["independent_check"] = OutputValue(
            value=ind_check,
            unit="% error",
            formula_note=ind_check.get("reference_source"),
        )

    warnings: list[WarningItem] = [
        WarningItem(code=w.code, message=w.message) for w in validation_report.warnings
    ]
    if not any(w.code == "REVIEW_REQUIRED" for w in warnings):
        warnings.append(
            WarningItem(
                code="REVIEW_REQUIRED",
                message=(
                    "Safety-critical structural analysis output requires review and approval by a "
                    "qualified licensed structural engineer before any real-world use."
                ),
            )
        )
    warnings.append(
        WarningItem(
            code="NO_CODE_DESIGN_CHECK",
            message=(
                "Analysis only: NO structural design code checks (IS 456 / IS 800 / ACI 318 / "
                "AISC 360 / Eurocode) have been executed. Do not treat any member as passing design."
            ),
        )
    )

    linked_element_ids = [m.linked_element_id for m in payload.members if m.linked_element_id is not None]

    inputs_hash = compute_inputs_hash(
        revision_id=revision_id,
        method_name=FRAME_DSM_METHOD_NAME,
        method_version=FRAME_DSM_METHOD_VERSION,
        inputs=inputs,
    )

    return CalculationEnvelope(
        calc_run_id=new_uuid7(),
        project_id=project_id,
        revision_id=revision_id,
        module=ModuleName.STRUCTURAL,
        method_name=FRAME_DSM_METHOD_NAME,
        method_version=FRAME_DSM_METHOD_VERSION,
        standard_ref=None,
        software_engine=_dsm_engine_tag(),
        inputs=inputs,
        outputs=outputs,
        assumptions=[
            "Linear-elastic, homogeneous, prismatic 2D Euler-Bernoulli frame elements (3 DOFs/node).",
            "Small-displacement theory; rigid moment-resisting joints unless modeled separately.",
            "Shear deformation, cracking, and self-weight are excluded unless explicitly added by the user.",
            results["sign_convention"],
        ],
        limitations=[
            "Does NOT perform code capacity design, cracking, shear stirrup, or deflection limit checks",
            "Does NOT perform P-Delta / second-order effects, buckling, dynamic/seismic modal, or 3D torsional analysis.",
            "Does NOT apply ULS/SLS load combination factors automatically — user supplies exact unfactored/factored loads.",
            "Does NOT use OpenSeesPy FEA (requires isolated Python 3.12 worker on Windows).",
        ],
        warnings=warnings,
        inputs_hash=inputs_hash,
        is_safety_critical=True,
        is_synthetic_demo=payload.is_synthetic_demo,
        validation_status=ValidationStatus.ENGINEER_REVIEW_REQUIRED,
        stale_reason=None,
        linked_element_ids=linked_element_ids,
        executed_by=executed_by,
    )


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
    """Compile unfactored gravity line load from explicit area loads and tributary width."""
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
                message="superimposed_dead_load was not supplied and is excluded (not assumed).",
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


def _fmt_num(val: Any, digits: int = 4) -> str:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if abs(val) >= 1e5 or (0 < abs(val) < 1e-4):
            return f"{val:.3e}"
        return f"{val:.{digits}f}".rstrip("0").rstrip(".") or "0"
    return str(val)


def generate_calculation_report_markdown(calc: CalcRunResponse) -> str:
    """Generate a transparent, audit-ready Markdown calculation report."""
    classification = classify_result_label(
        is_synthetic_demo=calc.is_synthetic_demo,
        validation_status=calc.validation_status,
        outputs=calc.outputs,
    )
    lines: list[str] = [
        "# CivilAI Structural Calculation Report",
        "",
        "> **CRITICAL ENGINEERING NOTICE:** CivilAI is decision-support software and NOT a licensed professional engineer. "
        "Preliminary IS 456:2000 (Am. 1-6), IS 875, and IS 1893 (Part 1):2016 checks (when run) are NOT certified construction designs; "
        "full detailing (IS 13920), steel (IS 800), and geotechnical (IS 6403/2911) checks are NOT implemented. "
        "A qualified licensed structural engineer must review methodology, standards versions, and results before any real-world use.",
        "",
    ]
    if calc.is_synthetic_demo:
        lines.extend(
            [
                "> **DEMONSTRATION / SYNTHETIC DATA:** This run used a scoped demonstration model and must NOT be used for construction or permitting.",
                "",
            ]
        )

    lines.extend(
        [
            "## 1. Calculation Metadata",
            f"- **Calculation Run ID:** `{calc.calc_run_id}`",
            f"- **Project ID:** `{calc.project_id}`",
            f"- **Revision ID:** `{calc.revision_id}`",
            f"- **Result Classification:** **{classification.value}**",
            f"- **Validation Status:** `{calc.validation_status.value}`",
            f"- **Safety-Critical:** `{'YES' if calc.is_safety_critical else 'NO'}`",
            f"- **Synthetic Demo:** `{'YES' if calc.is_synthetic_demo else 'NO'}`",
            f"- **Method:** `{calc.method_name}` v`{calc.method_version}`",
            f"- **Software Engine:** `{calc.software_engine}`",
            f"- **Design Standard Reference:** `{calc.standard_ref or 'None (analysis only)'}`",
            f"- **Executed At (UTC):** `{calc.executed_at.isoformat()}`",
            f"- **Inputs SHA-256 Hash:** `{calc.inputs_hash}`",
            "",
            "## 2. Recorded Inputs",
        ]
    )

    for key, val in calc.inputs.items():
        inner = val.get("value") if isinstance(val, dict) else val
        unit = val.get("unit") if isinstance(val, dict) else None
        if isinstance(inner, (list, dict)):
            lines.append(f"- **{key}:** `{inner}`")
        else:
            unit_str = f" {unit}" if unit else ""
            lines.append(f"- **{key}:** `{inner}{unit_str}`")

    lines.extend(["", "## 3. Analysis Results"])
    for key, val in calc.outputs.items():
        if key in {"member_results", "node_displacements", "support_reactions", "independent_check", "calculation_steps"}:
            continue
        inner = val.get("value") if isinstance(val, dict) else val
        unit = val.get("unit") if isinstance(val, dict) else None
        note = val.get("formula_note") if isinstance(val, dict) else None
        unit_str = f" {unit}" if unit else ""
        note_str = f" — *{note}*" if note else ""
        lines.append(f"- **{key}:** `{_fmt_num(inner) if isinstance(inner, (int, float)) else inner}{unit_str}`{note_str}")

    if "calculation_steps" in calc.outputs:
        csteps = calc.outputs["calculation_steps"].get("value", [])
        if isinstance(csteps, list) and csteps:
            lines.extend(
                [
                    "",
                    "### Step-by-Step Code Calculation Trace",
                    "| # | Clause | Check | Formula | Substituted Values | Result | Limit | Status |",
                    "| ---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for s in csteps:
                res_txt = f"{s.get('result', '')} {s.get('unit') or ''}".strip()
                lines.append(
                    f"| {s.get('step', '')} | {s.get('clause', '')} | {s.get('title', '')} | "
                    f"`{s.get('formula', '')}` | `{s.get('substituted_values', '')}` | {res_txt} | "
                    f"{s.get('permissible_limit') or '—'} | `{s.get('status', '')}` |"
                )

    if "support_reactions" in calc.outputs:
        sr = calc.outputs["support_reactions"].get("value", {})
        if isinstance(sr, dict) and sr:
            lines.extend(["", "### Support Reactions", "| Node | Rx (kN) | Ry (kN) | Rmz (kN*m) | Restraints |", "| :--- | ---: | ---: | ---: | :--- |"])
            for nid, r in sr.items():
                rest = "".join(
                    label
                    for flag, label in [
                        (r.get("restraint_ux"), "Ux "),
                        (r.get("restraint_uy"), "Uy "),
                        (r.get("restraint_rz"), "Rz"),
                    ]
                    if flag
                ).strip()
                lines.append(
                    f"| `{nid}` | {_fmt_num(r.get('rx_kn', 0))} | {_fmt_num(r.get('ry_kn', 0))} | {_fmt_num(r.get('rmz_kn_m', 0))} | {rest} |"
                )

    if "node_displacements" in calc.outputs:
        nd = calc.outputs["node_displacements"].get("value", {})
        if isinstance(nd, dict) and nd:
            lines.extend(["", "### Nodal Displacements", "| Node | x (m) | y (m) | ux (mm) | uy (mm) | rz (mrad) |", "| :--- | ---: | ---: | ---: | ---: | ---: |"])
            for nid, d in nd.items():
                lines.append(
                    f"| `{nid}` | {_fmt_num(d.get('x_m', 0))} | {_fmt_num(d.get('y_m', 0))} | {_fmt_num(d.get('ux_mm', 0))} | {_fmt_num(d.get('uy_mm', 0))} | {_fmt_num(d.get('rz_mrad', 0))} |"
                )

    if "member_results" in calc.outputs:
        mr = calc.outputs["member_results"].get("value", {})
        if isinstance(mr, dict) and mr:
            lines.extend(["", "### Member Summary Forces", "| Member | Length (m) | Max |N| (kN) | Max |V| (kN) | Max +M (kN*m) | Min -M (kN*m) | Mid Defl (mm) |", "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |"])
            for mid, m in mr.items():
                lines.append(
                    f"| `{mid}` | {_fmt_num(m.get('length_m', 0))} | {_fmt_num(m.get('max_abs_axial_kn', 0))} | {_fmt_num(m.get('max_abs_shear_kn', 0))} | {_fmt_num(m.get('max_positive_moment_kn_m', 0))} | {_fmt_num(m.get('min_negative_moment_kn_m', 0))} | {_fmt_num(m.get('midspan_deflection_mm', 0))} |"
                )

    if "independent_check" in calc.outputs:
        ic = calc.outputs["independent_check"].get("value", {})
        if isinstance(ic, dict) and ic:
            lines.extend(
                [
                    "",
                    "### Independent Analytical Cross-Check",
                    f"- **Case:** {ic.get('case_name')}",
                    f"- **Reference:** {ic.get('reference_source')}",
                    f"- **Status:** `{'PASSED' if ic.get('passed') else 'FAILED'}` (max error: `{_fmt_num(ic.get('max_relative_error_pct', 0), 6)}%` vs tolerance `{ic.get('tolerance_pct')}%`)",
                    "",
                    "| Metric | Reference | DSM Solver | Error (%) |",
                    "| :--- | ---: | ---: | ---: |",
                ]
            )
            for c in ic.get("comparisons", []):
                lines.append(
                    f"| {c.get('metric')} | {_fmt_num(c.get('reference_value'))} | {_fmt_num(c.get('dsm_value'))} | {_fmt_num(c.get('relative_error_pct'), 6)} |"
                )

    lines.extend(["", "## 4. Assumptions"])
    for a in calc.assumptions:
        lines.append(f"- {a}")

    lines.extend(["", "## 5. Limitations"])
    for lim in calc.limitations:
        lines.append(f"- {lim}")

    lines.extend(["", "## 6. Warnings"])
    if calc.warnings:
        for w in calc.warnings:
            lines.append(f"- **`{w.get('code', 'WARNING')}`:** {w.get('message', '')}")
    else:
        lines.append("- None recorded.")

    lines.extend(["", "## 7. Engineering Review & Approval History"])
    if calc.approvals:
        for ap in calc.approvals:
            lines.append(
                f"- **{ap.decision}** by `{ap.reviewer_user_id}` (`{ap.reviewer_role.value}`, license: `{ap.license_ref_snapshot or 'N/A'}`) on `{ap.decided_at.isoformat()}` — Hash: `{ap.reviewed_inputs_hash}` — Rationale: {ap.rationale}"
            )
    else:
        lines.append("- No engineer approval or rejection recorded yet.")

    return "\n".join(lines) + "\n"


def generate_calculation_report_html(calc: CalcRunResponse) -> str:
    """Generate a self-contained printable HTML calculation report with HTML escaping."""
    classification = classify_result_label(
        is_synthetic_demo=calc.is_synthetic_demo,
        validation_status=calc.validation_status,
        outputs=calc.outputs,
    )
    esc = html.escape
    banner_color = "#7c2d12" if calc.is_synthetic_demo else "#1e293b"

    def _rows_html(headers: list[str], rows: list[list[str]]) -> str:
        th = "".join(f"<th>{esc(h)}</th>" for h in headers)
        tr = "".join(
            "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows
        )
        return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"

    reaction_html = ""
    if "support_reactions" in calc.outputs and isinstance(calc.outputs["support_reactions"].get("value"), dict):
        sr = calc.outputs["support_reactions"]["value"]
        rows = [
            [
                str(nid),
                _fmt_num(r.get("rx_kn", 0)),
                _fmt_num(r.get("ry_kn", 0)),
                _fmt_num(r.get("rmz_kn_m", 0)),
                "".join(
                    lbl for flag, lbl in [(r.get("restraint_ux"), "Ux "), (r.get("restraint_uy"), "Uy "), (r.get("restraint_rz"), "Rz")] if flag
                ).strip(),
            ]
            for nid, r in sr.items()
        ]
        if rows:
            reaction_html = "<h3>Support Reactions</h3>" + _rows_html(
                ["Node", "Rx (kN)", "Ry (kN)", "Rmz (kN*m)", "Restraints"], rows
            )

    disp_html = ""
    if "node_displacements" in calc.outputs and isinstance(calc.outputs["node_displacements"].get("value"), dict):
        nd = calc.outputs["node_displacements"]["value"]
        rows = [
            [
                str(nid),
                _fmt_num(d.get("x_m", 0)),
                _fmt_num(d.get("y_m", 0)),
                _fmt_num(d.get("ux_mm", 0)),
                _fmt_num(d.get("uy_mm", 0)),
                _fmt_num(d.get("rz_mrad", 0)),
            ]
            for nid, d in nd.items()
        ]
        if rows:
            disp_html = "<h3>Nodal Displacements</h3>" + _rows_html(
                ["Node", "x (m)", "y (m)", "ux (mm)", "uy (mm)", "rz (mrad)"], rows
            )

    member_html = ""
    if "member_results" in calc.outputs and isinstance(calc.outputs["member_results"].get("value"), dict):
        mr = calc.outputs["member_results"]["value"]
        rows = [
            [
                str(mid),
                _fmt_num(m.get("length_m", 0)),
                _fmt_num(m.get("max_abs_axial_kn", 0)),
                _fmt_num(m.get("max_abs_shear_kn", 0)),
                _fmt_num(m.get("max_positive_moment_kn_m", 0)),
                _fmt_num(m.get("min_negative_moment_kn_m", 0)),
                _fmt_num(m.get("midspan_deflection_mm", 0)),
            ]
            for mid, m in mr.items()
        ]
        if rows:
            member_html = "<h3>Member Summary Forces</h3>" + _rows_html(
                ["Member", "Length (m)", "Max |N| (kN)", "Max |V| (kN)", "Max +M (kN*m)", "Min -M (kN*m)", "Mid Defl (mm)"],
                rows,
            )

    scalar_rows = []
    for k, v in calc.outputs.items():
        if k in {"member_results", "node_displacements", "support_reactions", "independent_check", "calculation_steps"}:
            continue
        inner = v.get("value") if isinstance(v, dict) else v
        unit = v.get("unit") if isinstance(v, dict) else ""
        note = v.get("formula_note") if isinstance(v, dict) else ""
        val_str = _fmt_num(inner) if isinstance(inner, (int, float)) else str(inner)
        scalar_rows.append([k, val_str, str(unit or ""), str(note or "")])

    steps_html = ""
    if "calculation_steps" in calc.outputs and isinstance(calc.outputs["calculation_steps"].get("value"), list):
        csteps = calc.outputs["calculation_steps"]["value"]
        if csteps:
            st_rows = [
                [
                    str(s.get("step", "")),
                    str(s.get("clause", "")),
                    str(s.get("title", "")),
                    str(s.get("formula", "")),
                    str(s.get("substituted_values", "")),
                    f"{s.get('result', '')} {s.get('unit') or ''}".strip(),
                    str(s.get("permissible_limit") or "—"),
                    str(s.get("status", "")),
                ]
                for s in csteps
            ]
            steps_html = "<h3>Step-by-Step Code Calculation Trace</h3>" + _rows_html(
                ["#", "Clause", "Check", "Formula", "Substituted Values", "Result", "Limit", "Status"],
                st_rows,
            )

    ic_html = ""
    if "independent_check" in calc.outputs and isinstance(calc.outputs["independent_check"].get("value"), dict):
        ic = calc.outputs["independent_check"]["value"]
        ic_rows = [
            [
                str(c.get("metric", "")),
                _fmt_num(c.get("reference_value", 0)),
                _fmt_num(c.get("dsm_value", 0)),
                _fmt_num(c.get("relative_error_pct", 0), 6) + "%",
            ]
            for c in ic.get("comparisons", [])
        ]
        ic_html = (
            f"<h3>Independent Analytical Cross-Check ({esc('PASSED' if ic.get('passed') else 'FAILED')})</h3>"
            f"<p>{esc(str(ic.get('case_name', '')))} — {esc(str(ic.get('reference_source', '')))}</p>"
            + _rows_html(["Metric", "Reference", "DSM Solver", "Relative Error"], ic_rows)
        )

    approvals_html = (
        "<ul>"
        + "".join(
            f"<li><strong>{esc(ap.decision)}</strong> by {esc(str(ap.reviewer_user_id))} "
            f"({esc(ap.reviewer_role.value)}, license: {esc(ap.license_ref_snapshot or 'N/A')}) "
            f"on {esc(ap.decided_at.isoformat())} — {esc(ap.rationale)}</li>"
            for ap in calc.approvals
        )
        + "</ul>"
        if calc.approvals
        else "<p>No engineer approval or rejection recorded yet.</p>"
    )

    demo_banner = (
        "<div class='banner demo'>DEMONSTRATION / SYNTHETIC DATA — NOT FOR CONSTRUCTION OR PERMITTING</div>"
        if calc.is_synthetic_demo
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>CivilAI Structural Report — {esc(str(calc.calc_run_id))}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; color: #0f172a; margin: 24px; line-height: 1.45; }}
  h1, h2, h3 {{ margin: 18px 0 8px; color: #0f172a; }}
  .banner {{ padding: 10px 14px; border-radius: 6px; margin-bottom: 12px; font-size: 13px; }}
  .warn {{ background: #fef3c7; border: 1px solid #f59e0b; color: #78350f; }}
  .demo {{ background: {banner_color}; color: #fef3c7; font-weight: 700; letter-spacing: 0.04em; }}
  .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; background: #e2e8f0; }}
  table {{ border-collapse: collapse; width: 100%; margin: 8px 0 16px; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #f1f5f9; }}
  .meta {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 18px; font-size: 12px; }}
  @media print {{ body {{ margin: 10mm; }} }}
</style>
</head>
<body>
  <h1>CivilAI Structural Calculation Report</h1>
  {demo_banner}
  <div class="banner warn">
    <strong>Engineering Notice:</strong> CivilAI is decision-support software, NOT a licensed professional engineer.
    Preliminary IS 456:2000 (Am. 1-6), IS 875, and IS 1893 (Part 1):2016 checks (when run) are NOT certified construction designs;
    full detailing (IS 13920), steel (IS 800), and geotechnical (IS 6403/2911) checks are NOT implemented.
    A qualified licensed engineer must review methodology, standards versions, and results before real-world use.
  </div>
  <h2>1. Metadata</h2>
  <div class="meta">
    <div><strong>Classification:</strong> <span class="badge">{esc(classification.value)}</span></div>
    <div><strong>Validation Status:</strong> {esc(calc.validation_status.value)}</div>
    <div><strong>Calc Run ID:</strong> <code>{esc(str(calc.calc_run_id))}</code></div>
    <div><strong>Inputs SHA-256:</strong> <code>{esc(calc.inputs_hash)}</code></div>
    <div><strong>Method:</strong> {esc(calc.method_name)} v{esc(calc.method_version)}</div>
    <div><strong>Engine:</strong> {esc(calc.software_engine)}</div>
    <div><strong>Executed At:</strong> {esc(calc.executed_at.isoformat())}</div>
    <div><strong>Standard Ref:</strong> {esc(calc.standard_ref or "None (analysis only)")}</div>
  </div>
  <h2>2. Summary Outputs</h2>
  {_rows_html(["Output", "Value", "Unit", "Formula / Note"], scalar_rows)}
  {steps_html}
  {reaction_html}
  {disp_html}
  {member_html}
  {ic_html}
  <h2>3. Assumptions</h2>
  <ul>{"".join(f"<li>{esc(a)}</li>" for a in calc.assumptions)}</ul>
  <h2>4. Limitations</h2>
  <ul>{"".join(f"<li>{esc(lim)}</li>" for lim in calc.limitations)}</ul>
  <h2>5. Warnings</h2>
  <ul>{"".join(f"<li><strong>{esc(str(w.get('code', 'WARNING')))}:</strong> {esc(str(w.get('message', '')))}</li>" for w in calc.warnings)}</ul>
  <h2>6. Engineering Review & Approval History</h2>
  {approvals_html}
</body>
</html>
"""
