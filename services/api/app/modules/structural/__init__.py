"""Structural analysis & deterministic load-compilation module."""

from app.modules.structural.frame_solver import (
    build_demonstration_models,
    solve_frame_2d_dsm,
    validate_structural_model,
)
from app.modules.structural.router import router
from app.modules.structural.schemas import (
    Beam2DCheckRequest,
    ResultClassification,
    StructuralModelRequest,
    SupportType,
    TributaryLoadRequest,
)
from app.modules.structural.service import (
    check_determinate_beam_2d,
    classify_result_label,
    compile_tributary_gravity_loads,
    get_engine_capabilities,
    run_frame_2d_analysis,
)

__all__ = [
    "Beam2DCheckRequest",
    "ResultClassification",
    "StructuralModelRequest",
    "SupportType",
    "TributaryLoadRequest",
    "build_demonstration_models",
    "check_determinate_beam_2d",
    "classify_result_label",
    "compile_tributary_gravity_loads",
    "get_engine_capabilities",
    "router",
    "run_frame_2d_analysis",
    "solve_frame_2d_dsm",
    "validate_structural_model",
]
