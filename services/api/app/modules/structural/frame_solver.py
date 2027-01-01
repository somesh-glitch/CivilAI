"""NumPy + SciPy 2D Euler-Bernoulli Direct Stiffness Method (DSM) frame solver.

Coordinate & sign conventions (explicitly documented in every envelope and report):
- Global right-handed 2D axes: +X right (m), +Y up (m), +Rz counter-clockwise (rad).
- Global forces: +Fx right (kN), +Fy up (kN), +Mz CCW (kN*m).
- Local member axes from start node i -> end node j:
  +x' along member, +y' 90 deg CCW from +x', +rz' CCW.
- Internal force diagram convention along x in [0, L]:
  - Axial N(x): tension positive.
  - Shear V(x): upward left face positive (V(x) = V_i + q_y * x).
  - Moment M(x): sagging positive (M(x) = -M_i + V_i * x + 0.5 * q_y * x^2).

Scope:
- Linear-elastic, homogeneous, prismatic, small-displacement 2D frame/beam analysis.
- Does NOT perform P-Delta, shear deformation (Timoshenko), material nonlinearity,
  cracking, buckling, dynamic/modal analysis, or code capacity design checks.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import scipy.linalg

from app.modules.structural.schemas import (
    DemonstrationModelResponse,
    LoadDirection,
    LoadType,
    MaterialInput,
    MemberInput,
    MemberUniformLoadInput,
    ModelValidationResponse,
    NodalLoadInput,
    NodeInput,
    ResultClassification,
    SectionInput,
    StructuralModelRequest,
    ValidationIssue,
)
from app.shared.units import UnitValidationError, convert_quantity

EQUILIBRIUM_TOLERANCE = 1e-6
MIN_MEMBER_LENGTH_M = 1e-6
MAX_CONDITION_NUMBER = 1e12
DIAGRAM_SAMPLE_COUNT = 21


@dataclass
class NormalizedMaterial:
    id: str
    name: str
    e_pa: float
    original_e_value: float
    original_e_unit: str
    design_standard_note: str | None
    source_note: str | None


@dataclass
class NormalizedSection:
    id: str
    name: str
    a_m2: float
    i_m4: float
    depth_m: float | None
    original_a_value: float
    original_a_unit: str
    original_i_value: float
    original_i_unit: str
    source_note: str | None


@dataclass
class NormalizedNode:
    id: str
    label: str
    index: int
    x_m: float
    y_m: float
    restraint_ux: bool
    restraint_uy: bool
    restraint_rz: bool


@dataclass
class NormalizedMember:
    id: str
    label: str
    index: int
    start_node: NormalizedNode
    end_node: NormalizedNode
    material: NormalizedMaterial
    section: NormalizedSection
    length_m: float
    cos_t: float
    sin_t: float
    linked_element_id: str | None


@dataclass
class NormalizedNodalLoad:
    id: str
    node_id: str
    fx_n: float
    fy_n: float
    mz_nm: float
    load_type: str
    note: str | None


@dataclass
class NormalizedMemberLoad:
    id: str
    member_id: str
    w_n_m: float
    direction: LoadDirection
    load_type: str
    note: str | None


@dataclass
class NormalizedModel:
    materials: dict[str, NormalizedMaterial]
    sections: dict[str, NormalizedSection]
    nodes: dict[str, NormalizedNode]
    node_list: list[NormalizedNode]
    members: dict[str, NormalizedMember]
    member_list: list[NormalizedMember]
    nodal_loads: list[NormalizedNodalLoad]
    member_loads: list[NormalizedMemberLoad]


def _local_stiffness_matrix(e_pa: float, a_m2: float, i_m4: float, length_m: float) -> np.ndarray:
    """Return 6x6 Euler-Bernoulli 2D frame local stiffness matrix."""
    ea_l = e_pa * a_m2 / length_m
    ei = e_pa * i_m4
    l2 = length_m * length_m
    l3 = l2 * length_m
    k1 = 12.0 * ei / l3
    k2 = 6.0 * ei / l2
    k3 = 4.0 * ei / length_m
    k4 = 2.0 * ei / length_m
    return np.array(
        [
            [ea_l, 0.0, 0.0, -ea_l, 0.0, 0.0],
            [0.0, k1, k2, 0.0, -k1, k2],
            [0.0, k2, k3, 0.0, -k2, k4],
            [-ea_l, 0.0, 0.0, ea_l, 0.0, 0.0],
            [0.0, -k1, -k2, 0.0, k1, -k2],
            [0.0, k2, k4, 0.0, -k2, k3],
        ],
        dtype=np.float64,
    )


def _transformation_matrix(cos_t: float, sin_t: float) -> np.ndarray:
    """Return orthogonal 6x6 transformation matrix mapping global -> local DOFs."""
    r = np.array(
        [
            [cos_t, sin_t, 0.0],
            [-sin_t, cos_t, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    t = np.zeros((6, 6), dtype=np.float64)
    t[:3, :3] = r
    t[3:, 3:] = r
    return t


def _member_load_local_components(
    load: NormalizedMemberLoad, member: NormalizedMember
) -> tuple[float, float]:
    """Project member uniform load into local (q_x, q_y) N/m components."""
    if load.direction == LoadDirection.LOCAL_PERP:
        return 0.0, load.w_n_m
    # GLOBAL_Y: vector (0, w) projected onto local (+x'=(c,s), +y'=(-s,c))
    q_x = load.w_n_m * member.sin_t
    q_y = load.w_n_m * member.cos_t
    return q_x, q_y


def _assemble_global_system(
    norm: NormalizedModel,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, np.ndarray], dict[str, tuple[float, float]]]:
    """Assemble global K matrix, total nodal load vector, distributed equivalent vector, and member FEFs."""
    n_dof = len(norm.node_list) * 3
    k_global = np.zeros((n_dof, n_dof), dtype=np.float64)
    f_nodal = np.zeros(n_dof, dtype=np.float64)
    f_dist_eq = np.zeros(n_dof, dtype=np.float64)

    member_q_local: dict[str, tuple[float, float]] = {m.id: (0.0, 0.0) for m in norm.member_list}
    for load in norm.member_loads:
        m = norm.members[load.member_id]
        qx_add, qy_add = _member_load_local_components(load, m)
        qx0, qy0 = member_q_local[m.id]
        member_q_local[m.id] = (qx0 + qx_add, qy0 + qy_add)

    member_fef_local: dict[str, np.ndarray] = {}
    for m in norm.member_list:
        i_idx = m.start_node.index * 3
        j_idx = m.end_node.index * 3
        dofs = [i_idx, i_idx + 1, i_idx + 2, j_idx, j_idx + 1, j_idx + 2]

        k_l = _local_stiffness_matrix(
            m.material.e_pa, m.section.a_m2, m.section.i_m4, m.length_m
        )
        t_mat = _transformation_matrix(m.cos_t, m.sin_t)
        k_g = t_mat.T @ k_l @ t_mat

        k_global[np.ix_(dofs, dofs)] += k_g

        qx, qy = member_q_local[m.id]
        length = m.length_m
        f_eq_l = np.array(
            [
                0.5 * qx * length,
                0.5 * qy * length,
                qy * (length**2) / 12.0,
                0.5 * qx * length,
                0.5 * qy * length,
                -qy * (length**2) / 12.0,
            ],
            dtype=np.float64,
        )
        member_fef_local[m.id] = f_eq_l
        f_dist_eq[dofs] += t_mat.T @ f_eq_l

    for nload in norm.nodal_loads:
        n = norm.nodes[nload.node_id]
        base = n.index * 3
        f_nodal[base] += nload.fx_n
        f_nodal[base + 1] += nload.fy_n
        f_nodal[base + 2] += nload.mz_nm

    return k_global, f_nodal, f_dist_eq, member_fef_local, member_q_local


def _free_and_restrained_dofs(norm: NormalizedModel) -> tuple[list[int], list[int]]:
    free_dofs: list[int] = []
    restrained_dofs: list[int] = []
    for n in norm.node_list:
        base = n.index * 3
        for offset, is_restrained in enumerate((n.restraint_ux, n.restraint_uy, n.restraint_rz)):
            if is_restrained:
                restrained_dofs.append(base + offset)
            else:
                free_dofs.append(base + offset)
    return free_dofs, restrained_dofs


def validate_structural_model(
    model: StructuralModelRequest,
) -> tuple[ModelValidationResponse, NormalizedModel | None]:
    """Stage 2: Validate completeness, Pint units, geometry, connectivity, and stability."""
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []
    checks_passed: list[str] = []

    if model.is_synthetic_demo:
        warnings.append(
            ValidationIssue(
                severity="WARNING",
                code="SYNTHETIC_DEMO_MODEL",
                field="is_synthetic_demo",
                message=(
                    "Model is explicitly flagged as a DEMONSTRATION model and must not be used "
                    "for construction, permitting, or safety-critical decisions."
                ),
            )
        )

    # 1. Presence checks
    if not model.materials:
        errors.append(
            ValidationIssue(
                severity="ERROR",
                code="MISSING_MATERIALS",
                field="materials",
                message="At least one material property definition (E + unit) is required.",
            )
        )
    if not model.sections:
        errors.append(
            ValidationIssue(
                severity="ERROR",
                code="MISSING_SECTIONS",
                field="sections",
                message="At least one section property definition (A, I + units) is required.",
            )
        )
    if len(model.nodes) < 2:
        errors.append(
            ValidationIssue(
                severity="ERROR",
                code="INSUFFICIENT_NODES",
                field="nodes",
                message="At least two nodes are required to define a structural member.",
            )
        )
    if not model.members:
        errors.append(
            ValidationIssue(
                severity="ERROR",
                code="MISSING_MEMBERS",
                field="members",
                message="At least one structural member is required.",
            )
        )

    # 2. Validate & normalize materials
    norm_materials: dict[str, NormalizedMaterial] = {}
    for mat in model.materials:
        if mat.id in norm_materials:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_MATERIAL_ID",
                    field=f"materials.{mat.id}",
                    message=f"Duplicate material id '{mat.id}'.",
                )
            )
            continue
        try:
            e_pa = convert_quantity(mat.elastic_modulus_value, mat.elastic_modulus_unit, "Pa")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_MATERIAL_UNIT",
                    field=f"materials.{mat.id}.elastic_modulus_unit",
                    message=f"Material '{mat.id}': {exc}",
                )
            )
            continue
        norm_materials[mat.id] = NormalizedMaterial(
            id=mat.id,
            name=mat.name,
            e_pa=e_pa,
            original_e_value=mat.elastic_modulus_value,
            original_e_unit=mat.elastic_modulus_unit,
            design_standard_note=mat.design_standard_note,
            source_note=mat.source_note,
        )

    # 3. Validate & normalize sections
    norm_sections: dict[str, NormalizedSection] = {}
    for sec in model.sections:
        if sec.id in norm_sections:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_SECTION_ID",
                    field=f"sections.{sec.id}",
                    message=f"Duplicate section id '{sec.id}'.",
                )
            )
            continue
        try:
            a_m2 = convert_quantity(sec.area_value, sec.area_unit, "m**2")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_SECTION_AREA_UNIT",
                    field=f"sections.{sec.id}.area_unit",
                    message=f"Section '{sec.id}': {exc}",
                )
            )
            continue
        try:
            i_m4 = convert_quantity(sec.inertia_value, sec.inertia_unit, "m**4")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_SECTION_INERTIA_UNIT",
                    field=f"sections.{sec.id}.inertia_unit",
                    message=f"Section '{sec.id}': {exc}",
                )
            )
            continue
        depth_m: float | None = None
        if sec.depth_value is not None and sec.depth_unit is not None:
            try:
                depth_m = convert_quantity(sec.depth_value, sec.depth_unit, "m")
            except UnitValidationError as exc:
                errors.append(
                    ValidationIssue(
                        severity="ERROR",
                        code="INVALID_SECTION_DEPTH_UNIT",
                        field=f"sections.{sec.id}.depth_unit",
                        message=f"Section '{sec.id}': {exc}",
                    )
                )
                continue
        norm_sections[sec.id] = NormalizedSection(
            id=sec.id,
            name=sec.name,
            a_m2=a_m2,
            i_m4=i_m4,
            depth_m=depth_m,
            original_a_value=sec.area_value,
            original_a_unit=sec.area_unit,
            original_i_value=sec.inertia_value,
            original_i_unit=sec.inertia_unit,
            source_note=sec.source_note,
        )

    # 4. Validate & normalize nodes
    norm_nodes: dict[str, NormalizedNode] = {}
    node_list: list[NormalizedNode] = []
    for node in model.nodes:
        if node.id in norm_nodes:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_NODE_ID",
                    field=f"nodes.{node.id}",
                    message=f"Duplicate node id '{node.id}'.",
                )
            )
            continue
        try:
            x_m = convert_quantity(node.x_value, node.coord_unit, "m")
            y_m = convert_quantity(node.y_value, node.coord_unit, "m")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_NODE_COORD_UNIT",
                    field=f"nodes.{node.id}.coord_unit",
                    message=f"Node '{node.id}': {exc}",
                )
            )
            continue
        n_obj = NormalizedNode(
            id=node.id,
            label=node.label or node.id,
            index=len(node_list),
            x_m=x_m,
            y_m=y_m,
            restraint_ux=node.restraint_ux,
            restraint_uy=node.restraint_uy,
            restraint_rz=node.restraint_rz,
        )
        norm_nodes[node.id] = n_obj
        node_list.append(n_obj)

    # Detect coincident nodes
    for i in range(len(node_list)):
        for j in range(i + 1, len(node_list)):
            dist = math.hypot(node_list[j].x_m - node_list[i].x_m, node_list[j].y_m - node_list[i].y_m)
            if dist < MIN_MEMBER_LENGTH_M:
                errors.append(
                    ValidationIssue(
                        severity="ERROR",
                        code="COINCIDENT_NODES",
                        field=f"nodes.{node_list[j].id}",
                        message=(
                            f"Nodes '{node_list[i].id}' and '{node_list[j].id}' share identical coordinates."
                        ),
                    )
                )

    # 5. Validate & normalize members
    norm_members: dict[str, NormalizedMember] = {}
    member_list: list[NormalizedMember] = []
    connected_node_ids: set[str] = set()
    for mem in model.members:
        if mem.id in norm_members:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_MEMBER_ID",
                    field=f"members.{mem.id}",
                    message=f"Duplicate member id '{mem.id}'.",
                )
            )
            continue
        if mem.start_node_id == mem.end_node_id:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="SELF_CONNECTED_MEMBER",
                    field=f"members.{mem.id}",
                    message=f"Member '{mem.id}' start and end nodes must differ.",
                )
            )
            continue
        start = norm_nodes.get(mem.start_node_id)
        end = norm_nodes.get(mem.end_node_id)
        mat_obj = norm_materials.get(mem.material_id)
        sec_obj = norm_sections.get(mem.section_id)
        missing_refs: list[str] = []
        if start is None:
            missing_refs.append(f"start_node '{mem.start_node_id}'")
        if end is None:
            missing_refs.append(f"end_node '{mem.end_node_id}'")
        if mat_obj is None:
            missing_refs.append(f"material '{mem.material_id}'")
        if sec_obj is None:
            missing_refs.append(f"section '{mem.section_id}'")
        if missing_refs:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DANGLING_MEMBER_REFERENCE",
                    field=f"members.{mem.id}",
                    message=f"Member '{mem.id}' references undefined {', '.join(missing_refs)}.",
                )
            )
            continue
        assert start is not None and end is not None and mat_obj is not None and sec_obj is not None
        dx = end.x_m - start.x_m
        dy = end.y_m - start.y_m
        length = math.hypot(dx, dy)
        if length < MIN_MEMBER_LENGTH_M:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="ZERO_LENGTH_MEMBER",
                    field=f"members.{mem.id}",
                    message=f"Member '{mem.id}' has near-zero length ({length:.3e} m).",
                )
            )
            continue
        m_obj = NormalizedMember(
            id=mem.id,
            label=mem.label or mem.id,
            index=len(member_list),
            start_node=start,
            end_node=end,
            material=mat_obj,
            section=sec_obj,
            length_m=length,
            cos_t=dx / length,
            sin_t=dy / length,
            linked_element_id=str(mem.linked_element_id) if mem.linked_element_id else None,
        )
        norm_members[mem.id] = m_obj
        member_list.append(m_obj)
        connected_node_ids.add(start.id)
        connected_node_ids.add(end.id)

    for node in node_list:
        if member_list and node.id not in connected_node_ids:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="UNCONNECTED_NODE",
                    field=f"nodes.{node.id}",
                    message=f"Node '{node.id}' is not connected to any member (causes singular stiffness matrix).",
                )
            )

    # 6. Validate loads
    norm_nodal_loads: list[NormalizedNodalLoad] = []
    seen_load_ids: set[str] = set()
    for nl in model.nodal_loads:
        if nl.id in seen_load_ids:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_LOAD_ID",
                    field=f"nodal_loads.{nl.id}",
                    message=f"Duplicate load id '{nl.id}'.",
                )
            )
            continue
        seen_load_ids.add(nl.id)
        if nl.node_id not in norm_nodes:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DANGLING_LOAD_NODE",
                    field=f"nodal_loads.{nl.id}.node_id",
                    message=f"Nodal load '{nl.id}' references undefined node '{nl.node_id}'.",
                )
            )
            continue
        try:
            fx_n = convert_quantity(nl.fx_value, nl.force_unit, "N")
            fy_n = convert_quantity(nl.fy_value, nl.force_unit, "N")
            mz_nm = convert_quantity(nl.mz_value, nl.moment_unit, "N*m")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_NODAL_LOAD_UNIT",
                    field=f"nodal_loads.{nl.id}",
                    message=f"Nodal load '{nl.id}': {exc}",
                )
            )
            continue
        norm_nodal_loads.append(
            NormalizedNodalLoad(
                id=nl.id,
                node_id=nl.node_id,
                fx_n=fx_n,
                fy_n=fy_n,
                mz_nm=mz_nm,
                load_type=nl.load_type.value,
                note=nl.note,
            )
        )

    norm_member_loads: list[NormalizedMemberLoad] = []
    for ml in model.member_loads:
        if ml.id in seen_load_ids:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_LOAD_ID",
                    field=f"member_loads.{ml.id}",
                    message=f"Duplicate load id '{ml.id}'.",
                )
            )
            continue
        seen_load_ids.add(ml.id)
        if ml.member_id not in norm_members:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DANGLING_LOAD_MEMBER",
                    field=f"member_loads.{ml.id}.member_id",
                    message=f"Member load '{ml.id}' references undefined member '{ml.member_id}'.",
                )
            )
            continue
        try:
            w_n_m = convert_quantity(ml.w_value, ml.load_unit, "N/m")
        except UnitValidationError as exc:
            errors.append(
                ValidationIssue(
                    severity="ERROR",
                    code="INVALID_MEMBER_LOAD_UNIT",
                    field=f"member_loads.{ml.id}.load_unit",
                    message=f"Member load '{ml.id}': {exc}",
                )
            )
            continue
        norm_member_loads.append(
            NormalizedMemberLoad(
                id=ml.id,
                member_id=ml.member_id,
                w_n_m=w_n_m,
                direction=ml.direction,
                load_type=ml.load_type.value,
                note=ml.note,
            )
        )

    if not model.nodal_loads and not model.member_loads:
        warnings.append(
            ValidationIssue(
                severity="WARNING",
                code="NO_LOADS_SUPPLIED",
                field="loads",
                message=(
                    "No nodal or member loads were supplied. CivilAI does not invent self-weight or live loads; "
                    "zero-load analysis will produce zero displacements and reactions."
                ),
            )
        )
    else:
        warnings.append(
            ValidationIssue(
                severity="WARNING",
                code="UNFACTORED_LOADS_ONLY",
                field="loads",
                message=(
                    "Analysis applies supplied loads directly without automatic load combination factors. "
                    "Confirm factored ULS/SLS load combinations with a licensed structural engineer."
                ),
            )
        )

    # 7. Boundary condition & DOF count checks
    dof_count = len(node_list) * 3
    restrained_dof_count = sum(
        int(n.restraint_ux) + int(n.restraint_uy) + int(n.restraint_rz) for n in node_list
    )
    free_dof_count = dof_count - restrained_dof_count

    if restrained_dof_count < 3 and node_list:
        errors.append(
            ValidationIssue(
                severity="ERROR",
                code="INSUFFICIENT_RESTRAINTS",
                field="nodes",
                message=(
                    f"Only {restrained_dof_count} DOF(s) restrained; a stable 2D plane frame requires "
                    "at least 3 independent restraints to prevent rigid-body motion."
                ),
            )
        )

    if not errors:
        checks_passed.extend(
            [
                "Required materials, sections, nodes, and members are present.",
                "All physical quantities passed Pint dimensionality validation and SI conversion.",
                "All node/member/material/section/load cross-references are valid and unique.",
                "All members have non-zero length and no isolated nodes were detected.",
            ]
        )

    # 8. Matrix assembly & stability conditioning check (NumPy)
    cond_number: float | None = None
    norm_model: NormalizedModel | None = None
    if not errors:
        norm_model = NormalizedModel(
            materials=norm_materials,
            sections=norm_sections,
            nodes=norm_nodes,
            node_list=node_list,
            members=norm_members,
            member_list=member_list,
            nodal_loads=norm_nodal_loads,
            member_loads=norm_member_loads,
        )
        k_global, _, _, _, _ = _assemble_global_system(norm_model)
        free_dofs, _ = _free_and_restrained_dofs(norm_model)
        if not free_dofs:
            warnings.append(
                ValidationIssue(
                    severity="WARNING",
                    code="ALL_DOFS_RESTRAINED",
                    field="nodes",
                    message="All nodal DOFs are fully restrained; displacements will be identically zero.",
                )
            )
            checks_passed.append("All DOFs restrained (no free equations to solve).")
        else:
            k_ff = k_global[np.ix_(free_dofs, free_dofs)]
            # Apply symmetric Jacobi diagonal scaling to distinguish true mechanisms from SI unit scale spread (E*A/L vs EI/L^3)
            diag = np.diag(k_ff)
            if np.any(diag <= 0.0):
                errors.append(
                    ValidationIssue(
                        severity="ERROR",
                        code="SINGULAR_STIFFNESS_MATRIX",
                        field="nodes",
                        message=(
                            "Reduced stiffness matrix has non-positive diagonal stiffness — model is unstable "
                            "or contains an unrestrained mechanism."
                        ),
                    )
                )
                norm_model = None
            else:
                inv_sqrt = 1.0 / np.sqrt(diag)
                k_scaled = k_ff * np.outer(inv_sqrt, inv_sqrt)
                cond_number = float(np.linalg.cond(k_scaled))
                if not math.isfinite(cond_number) or cond_number > MAX_CONDITION_NUMBER:
                    errors.append(
                        ValidationIssue(
                            severity="ERROR",
                            code="UNSTABLE_OR_ILL_CONDITIONED",
                            field="nodes",
                            message=(
                                f"Scaled stiffness matrix is singular or ill-conditioned (cond = {cond_number:.3e}). "
                                "Check support boundary conditions for rigid-body mechanisms."
                            ),
                        )
                    )
                    norm_model = None
                else:
                    checks_passed.append(
                        f"Static stability verified (scaled stiffness condition number = {cond_number:.2e})."
                    )

    if not model.verified_by_user:
        warnings.append(
            ValidationIssue(
                severity="WARNING",
                code="INPUTS_NOT_USER_VERIFIED",
                field="verified_by_user",
                message="Inputs have not yet been explicitly attested as verified by the user/engineer.",
            )
        )

    is_valid = len(errors) == 0
    return (
        ModelValidationResponse(
            is_valid=is_valid,
            ready_for_analysis=is_valid,
            node_count=len(model.nodes),
            member_count=len(model.members),
            material_count=len(model.materials),
            section_count=len(model.sections),
            load_count=len(model.nodal_loads) + len(model.member_loads),
            dof_count=dof_count,
            free_dof_count=free_dof_count,
            restrained_dof_count=restrained_dof_count,
            stiffness_condition_number=cond_number,
            checks_passed=checks_passed,
            errors=errors,
            warnings=warnings,
            normalized_summary={
                "length_unit": "m",
                "force_unit": "kN",
                "moment_unit": "kN*m",
                "displacement_unit": "mm",
                "rotation_unit": "mrad",
                "total_member_length_m": round(sum(m.length_m for m in member_list), 6),
                "total_distributed_load_count": len(norm_member_loads),
                "total_nodal_load_count": len(norm_nodal_loads),
            },
        ),
        norm_model,
    )


def _attempt_independent_closed_form_check(
    norm: NormalizedModel,
    member_q_local: dict[str, tuple[float, float]],
    node_displacements: dict[str, dict[str, float]],
    reactions: dict[str, dict[str, float]],
    member_results: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Cross-check recognized single-span horizontal beams against closed-form Euler-Bernoulli theory."""
    if len(norm.member_list) != 1 or len(norm.node_list) != 2 or norm.nodal_loads:
        return None
    m = norm.member_list[0]
    if abs(m.sin_t) > 1e-9 or m.cos_t < 0:
        return None  # only horizontal left-to-right single-span beams
    qx, qy = member_q_local[m.id]
    if abs(qx) > 1e-9 or abs(qy) < 1e-12:
        return None

    w_down = -qy  # positive downward N/m
    span = m.length_m
    ei = m.material.e_pa * m.section.i_m4
    n1 = m.start_node
    n2 = m.end_node
    bc1 = (n1.restraint_ux, n1.restraint_uy, n1.restraint_rz)
    bc2 = (n2.restraint_ux, n2.restraint_uy, n2.restraint_rz)

    mr = member_results[m.id]
    # Identify classical boundary conditions
    case_name: str | None = None
    ref_source: str | None = None
    comparisons: list[dict[str, Any]] = []

    if bc1 == (True, True, False) and bc2 in ((False, True, False), (True, True, False)):
        case_name = "Simply Supported Beam under Uniform Load"
        ref_source = "Euler-Bernoulli closed-form: R=wL/2, M_max=wL^2/8, delta_mid=5wL^4/(384EI)"
        r1_ref = (w_down * span / 2.0) / 1000.0
        r2_ref = (w_down * span / 2.0) / 1000.0
        m_mid_ref = (w_down * span * span / 8.0) / 1000.0
        v_mid_ref = -(5.0 * w_down * span**4 / (384.0 * ei)) * 1000.0
        comparisons = [
            {"metric": "Start vertical reaction (kN)", "reference": r1_ref, "dsm": reactions[n1.id]["ry_kn"]},
            {"metric": "End vertical reaction (kN)", "reference": r2_ref, "dsm": reactions[n2.id]["ry_kn"]},
            {"metric": "Max sagging moment (kN*m)", "reference": m_mid_ref, "dsm": mr["max_positive_moment_kn_m"]},
            {"metric": "Midspan deflection (mm)", "reference": v_mid_ref, "dsm": mr["midspan_deflection_mm"]},
        ]
    elif bc1 == (True, True, True) and bc2 == (False, False, False):
        case_name = "Cantilever Beam under Uniform Load (Fixed Left)"
        ref_source = "Euler-Bernoulli closed-form: R=wL, M_fixed=-wL^2/2, delta_tip=wL^4/(8EI)"
        r1_ref = (w_down * span) / 1000.0
        m1_ref = (w_down * span * span / 2.0) / 1000.0
        v_tip_ref = -(w_down * span**4 / (8.0 * ei)) * 1000.0
        comparisons = [
            {"metric": "Fixed vertical reaction (kN)", "reference": r1_ref, "dsm": reactions[n1.id]["ry_kn"]},
            {"metric": "Fixed moment reaction (kN*m)", "reference": m1_ref, "dsm": reactions[n1.id]["rmz_kn_m"]},
            {"metric": "Free-end deflection (mm)", "reference": v_tip_ref, "dsm": node_displacements[n2.id]["uy_mm"]},
        ]
    elif bc1 == (True, True, True) and bc2 == (True, True, True):
        case_name = "Fixed-Fixed Beam under Uniform Load"
        ref_source = "Euler-Bernoulli closed-form: M_end=-wL^2/12, M_mid=wL^2/24, delta_mid=wL^4/(384EI)"
        r1_ref = (w_down * span / 2.0) / 1000.0
        m_end_ref = (w_down * span * span / 12.0) / 1000.0
        m_mid_ref = (w_down * span * span / 24.0) / 1000.0
        v_mid_ref = -(w_down * span**4 / (384.0 * ei)) * 1000.0
        comparisons = [
            {"metric": "Start vertical reaction (kN)", "reference": r1_ref, "dsm": reactions[n1.id]["ry_kn"]},
            {"metric": "Fixed-end moment reaction (kN*m)", "reference": m_end_ref, "dsm": reactions[n1.id]["rmz_kn_m"]},
            {"metric": "Midspan sagging moment (kN*m)", "reference": m_mid_ref, "dsm": mr["max_positive_moment_kn_m"]},
            {"metric": "Midspan deflection (mm)", "reference": v_mid_ref, "dsm": mr["midspan_deflection_mm"]},
        ]
    elif bc1 == (True, True, True) and bc2 in ((False, True, False), (True, True, False)):
        case_name = "Propped Cantilever Beam under Uniform Load"
        ref_source = "Euler-Bernoulli closed-form: R_fixed=5wL/8, R_roller=3wL/8, M_fixed=wL^2/8"
        r1_ref = (5.0 * w_down * span / 8.0) / 1000.0
        r2_ref = (3.0 * w_down * span / 8.0) / 1000.0
        m1_ref = (w_down * span * span / 8.0) / 1000.0
        comparisons = [
            {"metric": "Fixed vertical reaction (kN)", "reference": r1_ref, "dsm": reactions[n1.id]["ry_kn"]},
            {"metric": "Roller vertical reaction (kN)", "reference": r2_ref, "dsm": reactions[n2.id]["ry_kn"]},
            {"metric": "Fixed moment reaction (kN*m)", "reference": m1_ref, "dsm": reactions[n1.id]["rmz_kn_m"]},
        ]

    if case_name is None:
        return None

    max_rel_err_pct = 0.0
    enriched: list[dict[str, Any]] = []
    for item in comparisons:
        ref = float(item["reference"])
        dsm = float(item["dsm"])
        denom = max(abs(ref), 1e-12)
        rel_err_pct = abs(dsm - ref) / denom * 100.0
        max_rel_err_pct = max(max_rel_err_pct, rel_err_pct)
        enriched.append(
            {
                "metric": item["metric"],
                "reference_value": ref,
                "dsm_value": dsm,
                "relative_error_pct": rel_err_pct,
            }
        )

    passed = max_rel_err_pct <= 0.1
    return {
        "case_name": case_name,
        "reference_source": ref_source,
        "tolerance_pct": 0.1,
        "max_relative_error_pct": max_rel_err_pct,
        "passed": passed,
        "comparisons": enriched,
        "note": (
            "Independent analytical cross-check verifies numerical accuracy of the 2D DSM solver "
            "against closed-form Euler-Bernoulli mechanics ONLY. It is NOT a code-design check or "
            "licensed engineer approval."
        ),
    }


def solve_frame_2d_dsm(norm: NormalizedModel) -> dict[str, Any]:
    """Execute NumPy/SciPy 2D Euler-Bernoulli Direct Stiffness Method analysis."""
    n_dof = len(norm.node_list) * 3
    k_global, f_nodal, f_dist_eq, member_fef_local, member_q_local = _assemble_global_system(norm)
    f_total = f_nodal + f_dist_eq

    free_dofs, restrained_dofs = _free_and_restrained_dofs(norm)
    u_global = np.zeros(n_dof, dtype=np.float64)
    cond_number: float | None = None

    if free_dofs:
        k_ff = k_global[np.ix_(free_dofs, free_dofs)]
        f_f = f_total[free_dofs]
        diag = np.diag(k_ff)
        inv_sqrt = 1.0 / np.sqrt(diag)
        k_scaled = k_ff * np.outer(inv_sqrt, inv_sqrt)
        cond_number = float(np.linalg.cond(k_scaled))
        if not math.isfinite(cond_number) or cond_number > MAX_CONDITION_NUMBER:
            raise ValueError(
                f"Stiffness matrix is singular or ill-conditioned (cond={cond_number:.3e})."
            )
        # Solve using diagonally scaled system for high numerical precision in SI units
        u_scaled = scipy.linalg.solve(k_scaled, f_f * inv_sqrt)
        u_global[free_dofs] = u_scaled * inv_sqrt

    # Support reactions: R = K*u - F_total (non-zero only at restrained DOFs)
    r_full = k_global @ u_global - f_total
    r_support = np.zeros(n_dof, dtype=np.float64)
    if restrained_dofs:
        r_support[restrained_dofs] = r_full[restrained_dofs]

    # Global static equilibrium verification (sum of external applied loads + support reactions = 0)
    sum_fx_n = float(np.sum(f_total[0::3] + r_support[0::3]))
    sum_fy_n = float(np.sum(f_total[1::3] + r_support[1::3]))
    sum_m_nm = 0.0
    for n in norm.node_list:
        base = n.index * 3
        net_x = f_total[base] + r_support[base]
        net_y = f_total[base + 1] + r_support[base + 1]
        net_m = f_total[base + 2] + r_support[base + 2]
        sum_m_nm += n.x_m * net_y - n.y_m * net_x + net_m

    max_force_scale = max(float(np.linalg.norm(f_total)), 1.0)
    if (
        abs(sum_fx_n) / 1000.0 > max(EQUILIBRIUM_TOLERANCE, max_force_scale / 1000.0 * 1e-8)
        or abs(sum_fy_n) / 1000.0 > max(EQUILIBRIUM_TOLERANCE, max_force_scale / 1000.0 * 1e-8)
        or abs(sum_m_nm) / 1000.0 > max(EQUILIBRIUM_TOLERANCE, max_force_scale / 1000.0 * 1e-7)
    ):
        raise RuntimeError(
            f"Global static equilibrium check failed: sum_Fx={sum_fx_n/1000:.3e} kN, "
            f"sum_Fy={sum_fy_n/1000:.3e} kN, sum_M={sum_m_nm/1000:.3e} kN*m."
        )

    # Assemble nodal outputs
    node_displacements: dict[str, dict[str, float]] = {}
    node_reactions: dict[str, dict[str, float]] = {}
    for n in norm.node_list:
        base = n.index * 3
        node_displacements[n.id] = {
            "x_m": n.x_m,
            "y_m": n.y_m,
            "ux_mm": float(u_global[base] * 1000.0),
            "uy_mm": float(u_global[base + 1] * 1000.0),
            "rz_mrad": float(u_global[base + 2] * 1000.0),
            "rz_rad": float(u_global[base + 2]),
        }
        if n.restraint_ux or n.restraint_uy or n.restraint_rz:
            node_reactions[n.id] = {
                "rx_kn": float(r_support[base] / 1000.0),
                "ry_kn": float(r_support[base + 1] / 1000.0),
                "rmz_kn_m": float(r_support[base + 2] / 1000.0),
                "restraint_ux": n.restraint_ux,
                "restraint_uy": n.restraint_uy,
                "restraint_rz": n.restraint_rz,
            }

    # Member end forces & exact Hermite internal force / deflection sampling
    member_results: dict[str, dict[str, Any]] = {}
    xi_samples = np.linspace(0.0, 1.0, DIAGRAM_SAMPLE_COUNT)
    max_abs_shear_kn = 0.0
    max_abs_moment_kn_m = 0.0
    max_abs_axial_kn = 0.0
    max_abs_disp_mm = 0.0

    for n_disp in node_displacements.values():
        max_abs_disp_mm = max(max_abs_disp_mm, math.hypot(n_disp["ux_mm"], n_disp["uy_mm"]))

    for m in norm.member_list:
        i_idx = m.start_node.index * 3
        j_idx = m.end_node.index * 3
        dofs = [i_idx, i_idx + 1, i_idx + 2, j_idx, j_idx + 1, j_idx + 2]
        u_e_global = u_global[dofs]
        t_mat = _transformation_matrix(m.cos_t, m.sin_t)
        u_e_local = t_mat @ u_e_global
        k_l = _local_stiffness_matrix(
            m.material.e_pa, m.section.a_m2, m.section.i_m4, m.length_m
        )
        f_end_local = k_l @ u_e_local - member_fef_local[m.id]

        n_i, v_i, m_i, n_j, v_j, m_j = [float(x) for x in f_end_local]
        qx, qy = member_q_local[m.id]
        length = m.length_m
        ei = m.material.e_pa * m.section.i_m4
        ea = m.material.e_pa * m.section.a_m2

        u_i, v_disp_i, th_i, u_j, v_disp_j, th_j = [float(x) for x in u_e_local]

        samples: list[dict[str, float]] = []
        m_pos_max = -math.inf
        m_neg_min = math.inf
        v_abs_max = 0.0
        n_abs_max = 0.0
        mid_deflection_mm = 0.0

        for idx, xi in enumerate(xi_samples):
            x = float(xi * length)
            axial_n = (-n_i - qx * x) / 1000.0
            shear_kn = (v_i + qy * x) / 1000.0
            moment_kn_m = (-m_i + v_i * x + 0.5 * qy * x * x) / 1000.0

            n1 = 1.0 - 3.0 * xi**2 + 2.0 * xi**3
            n2 = xi - 2.0 * xi**2 + xi**3
            n3 = 3.0 * xi**2 - 2.0 * xi**3
            n4 = -(xi**2) + xi**3

            v_local_m = (
                n1 * v_disp_i
                + n2 * length * th_i
                + n3 * v_disp_j
                + n4 * length * th_j
                + (qy * x * x * (length - x) ** 2) / (24.0 * ei)
            )
            u_local_m = (1.0 - xi) * u_i + xi * u_j + (qx * x * (length - x)) / (2.0 * ea)

            dx_global_m = m.cos_t * u_local_m - m.sin_t * v_local_m
            dy_global_m = m.sin_t * u_local_m + m.cos_t * v_local_m
            max_abs_disp_mm = max(
                max_abs_disp_mm, math.hypot(dx_global_m * 1000.0, dy_global_m * 1000.0)
            )

            m_pos_max = max(m_pos_max, moment_kn_m)
            m_neg_min = min(m_neg_min, moment_kn_m)
            v_abs_max = max(v_abs_max, abs(shear_kn))
            n_abs_max = max(n_abs_max, abs(axial_n))

            if idx == DIAGRAM_SAMPLE_COUNT // 2:
                mid_deflection_mm = float(v_local_m * 1000.0)

            samples.append(
                {
                    "x_m": round(x, 6),
                    "xi": round(float(xi), 4),
                    "axial_kn": float(axial_n),
                    "shear_kn": float(shear_kn),
                    "moment_kn_m": float(moment_kn_m),
                    "local_deflection_mm": float(v_local_m * 1000.0),
                    "global_ux_mm": float(dx_global_m * 1000.0),
                    "global_uy_mm": float(dy_global_m * 1000.0),
                }
            )

        max_abs_shear_kn = max(max_abs_shear_kn, v_abs_max)
        max_abs_moment_kn_m = max(max_abs_moment_kn_m, abs(m_pos_max), abs(m_neg_min))
        max_abs_axial_kn = max(max_abs_axial_kn, n_abs_max)

        member_results[m.id] = {
            "label": m.label,
            "start_node_id": m.start_node.id,
            "end_node_id": m.end_node.id,
            "material_id": m.material.id,
            "section_id": m.section.id,
            "linked_element_id": m.linked_element_id,
            "length_m": float(length),
            "angle_deg": float(math.degrees(math.atan2(m.sin_t, m.cos_t))),
            "end_forces_local": {
                "start_axial_kn": n_i / 1000.0,
                "start_shear_kn": v_i / 1000.0,
                "start_moment_kn_m": m_i / 1000.0,
                "end_axial_kn": n_j / 1000.0,
                "end_shear_kn": v_j / 1000.0,
                "end_moment_kn_m": m_j / 1000.0,
            },
            "max_abs_axial_kn": float(n_abs_max),
            "max_abs_shear_kn": float(v_abs_max),
            "max_positive_moment_kn_m": float(m_pos_max),
            "min_negative_moment_kn_m": float(m_neg_min),
            "max_abs_moment_kn_m": float(max(abs(m_pos_max), abs(m_neg_min))),
            "midspan_deflection_mm": mid_deflection_mm,
            "diagrams": samples,
        }

    independent_check = _attempt_independent_closed_form_check(
        norm, member_q_local, node_displacements, node_reactions, member_results
    )

    return {
        "solver": "direct_stiffness_2d_euler_bernoulli",
        "dof_count": n_dof,
        "free_dof_count": len(free_dofs),
        "restrained_dof_count": len(restrained_dofs),
        "stiffness_condition_number": cond_number,
        "equilibrium": {
            "sum_fx_residual_kn": sum_fx_n / 1000.0,
            "sum_fy_residual_kn": sum_fy_n / 1000.0,
            "sum_m_origin_residual_kn_m": sum_m_nm / 1000.0,
            "passed": True,
        },
        "summary": {
            "max_abs_displacement_mm": float(max_abs_disp_mm),
            "max_abs_shear_kn": float(max_abs_shear_kn),
            "max_abs_moment_kn_m": float(max_abs_moment_kn_m),
            "max_abs_axial_kn": float(max_abs_axial_kn),
        },
        "node_displacements": node_displacements,
        "support_reactions": node_reactions,
        "member_results": member_results,
        "independent_check": independent_check,
        "sign_convention": (
            "Global: +X right, +Y up, +Mz CCW. Member diagrams: axial tension +, "
            "shear upward left face +, bending moment sagging +."
        ),
    }


def build_demonstration_models() -> list[DemonstrationModelResponse]:
    """Return explicitly scoped, synthetic demonstration models (never auto-executed)."""
    ss_beam = StructuralModelRequest(
        model_name="DEMONSTRATION — Simply Supported Beam (L = 6 m)",
        description=(
            "Scoped textbook demonstration model matching Euler-Bernoulli closed-form equations. "
            "SYNTHETIC EXAMPLE ONLY — do not use for construction."
        ),
        design_code_note="None — analysis demonstration only (no code checks).",
        is_synthetic_demo=True,
        demo_label="DEMONSTRATION_SIMPLY_SUPPORTED_BEAM",
        verified_by_user=False,
        materials=[
            MaterialInput(
                id="MAT-DEMO-C30",
                name="Demo Elastic Material (E = 30 GPa)",
                elastic_modulus_value=30.0,
                elastic_modulus_unit="GPa",
                source_note="SYNTHETIC_DEMO textbook benchmark value",
            )
        ],
        sections=[
            SectionInput(
                id="SEC-DEMO-B1",
                name="Demo Rectangular Section (A = 0.15 m², I = 8e-4 m⁴)",
                area_value=0.15,
                area_unit="m**2",
                inertia_value=8.0e-4,
                inertia_unit="m**4",
                depth_value=0.5,
                depth_unit="m",
                source_note="SYNTHETIC_DEMO textbook benchmark value",
            )
        ],
        nodes=[
            NodeInput(
                id="N1",
                label="Left Pin",
                x_value=0.0,
                y_value=0.0,
                coord_unit="m",
                restraint_ux=True,
                restraint_uy=True,
                restraint_rz=False,
            ),
            NodeInput(
                id="N2",
                label="Right Roller",
                x_value=6.0,
                y_value=0.0,
                coord_unit="m",
                restraint_ux=False,
                restraint_uy=True,
                restraint_rz=False,
            ),
        ],
        members=[
            MemberInput(
                id="M1",
                label="Demo Beam Span",
                start_node_id="N1",
                end_node_id="N2",
                material_id="MAT-DEMO-C30",
                section_id="SEC-DEMO-B1",
            )
        ],
        nodal_loads=[],
        member_loads=[
            MemberUniformLoadInput(
                id="L1",
                member_id="M1",
                w_value=-15.0,
                load_unit="kN/m",
                direction=LoadDirection.GLOBAL_Y,
                load_type=LoadType.OTHER,
                note="SYNTHETIC_DEMO downward uniform load (unfactored)",
            )
        ],
    )

    portal_frame = StructuralModelRequest(
        model_name="DEMONSTRATION — 2D Single-Bay Portal Frame (6 m × 4 m)",
        description=(
            "Scoped indeterminate 2D portal frame demonstrating multi-member matrix stiffness analysis "
            "with NumPy/SciPy under vertical gravity and lateral load. SYNTHETIC EXAMPLE ONLY."
        ),
        design_code_note="None — analysis demonstration only (no code checks).",
        is_synthetic_demo=True,
        demo_label="DEMONSTRATION_PORTAL_FRAME_2D",
        verified_by_user=False,
        materials=[
            MaterialInput(
                id="MAT-DEMO-ELASTIC",
                name="Demo Elastic Frame Material (E = 30 GPa)",
                elastic_modulus_value=30.0,
                elastic_modulus_unit="GPa",
                source_note="SYNTHETIC_DEMO illustrative stiffness",
            )
        ],
        sections=[
            SectionInput(
                id="SEC-DEMO-COL",
                name="Demo Column (A = 0.16 m², I = 2.133e-3 m⁴)",
                area_value=0.16,
                area_unit="m**2",
                inertia_value=2.133333e-3,
                inertia_unit="m**4",
                depth_value=0.4,
                depth_unit="m",
                source_note="SYNTHETIC_DEMO 400×400 mm gross uncracked section",
            ),
            SectionInput(
                id="SEC-DEMO-BEAM",
                name="Demo Beam (A = 0.15 m², I = 3.125e-3 m⁴)",
                area_value=0.15,
                area_unit="m**2",
                inertia_value=3.125e-3,
                inertia_unit="m**4",
                depth_value=0.5,
                depth_unit="m",
                source_note="SYNTHETIC_DEMO 300×500 mm gross uncracked section",
            ),
        ],
        nodes=[
            NodeInput(
                id="N1",
                label="Left Base (Fixed)",
                x_value=0.0,
                y_value=0.0,
                coord_unit="m",
                restraint_ux=True,
                restraint_uy=True,
                restraint_rz=True,
            ),
            NodeInput(
                id="N2",
                label="Left Eave",
                x_value=0.0,
                y_value=4.0,
                coord_unit="m",
            ),
            NodeInput(
                id="N3",
                label="Right Eave",
                x_value=6.0,
                y_value=4.0,
                coord_unit="m",
            ),
            NodeInput(
                id="N4",
                label="Right Base (Fixed)",
                x_value=6.0,
                y_value=0.0,
                coord_unit="m",
                restraint_ux=True,
                restraint_uy=True,
                restraint_rz=True,
            ),
        ],
        members=[
            MemberInput(
                id="M1",
                label="Left Column",
                start_node_id="N1",
                end_node_id="N2",
                material_id="MAT-DEMO-ELASTIC",
                section_id="SEC-DEMO-COL",
            ),
            MemberInput(
                id="M2",
                label="Roof Beam",
                start_node_id="N2",
                end_node_id="N3",
                material_id="MAT-DEMO-ELASTIC",
                section_id="SEC-DEMO-BEAM",
            ),
            MemberInput(
                id="M3",
                label="Right Column",
                start_node_id="N4",
                end_node_id="N3",
                material_id="MAT-DEMO-ELASTIC",
                section_id="SEC-DEMO-COL",
            ),
        ],
        nodal_loads=[
            NodalLoadInput(
                id="NL1",
                node_id="N2",
                fx_value=20.0,
                fy_value=0.0,
                mz_value=0.0,
                force_unit="kN",
                moment_unit="kN*m",
                load_type=LoadType.WIND,
                note="SYNTHETIC_DEMO lateral point load at left eave",
            )
        ],
        member_loads=[
            MemberUniformLoadInput(
                id="ML1",
                member_id="M2",
                w_value=-18.0,
                load_unit="kN/m",
                direction=LoadDirection.GLOBAL_Y,
                load_type=LoadType.OTHER,
                note="SYNTHETIC_DEMO downward gravity UDL on roof beam",
            )
        ],
    )

    return [
        DemonstrationModelResponse(
            id="demo-simply-supported-beam",
            title="Simply Supported Beam (L = 6 m, w = 15 kN/m)",
            classification=ResultClassification.DEMONSTRATION,
            scope_note=(
                "Demonstrates full 5-stage workflow with exact closed-form Euler-Bernoulli "
                "cross-check against the NumPy/SciPy 2D Direct Stiffness solver."
            ),
            reference_source="Hibbeler Structural Analysis / Roark's Formulas (Euler-Bernoulli 1D beam)",
            reference_expectations={
                "reaction_left_kn": 45.0,
                "reaction_right_kn": 45.0,
                "max_moment_kn_m": 67.5,
                "midspan_deflection_mm": -10.546875,
            },
            model=ss_beam,
        ),
        DemonstrationModelResponse(
            id="demo-portal-frame-2d",
            title="2D Single-Bay Portal Frame (6 m × 4 m)",
            classification=ResultClassification.DEMONSTRATION,
            scope_note=(
                "Demonstrates multi-member statically indeterminate 2D frame analysis using "
                "NumPy matrix assembly and SciPy linear solve with global equilibrium verification."
            ),
            reference_source="Kassimali Matrix Analysis of Structures — 2D Plane Frame DSM",
            reference_expectations={
                "total_vertical_reaction_kn": 108.0,
                "total_horizontal_reaction_kn": -20.0,
                "note": "Exact member moments depend on relative column/beam EI stiffness ratio.",
            },
            model=portal_frame,
        ),
    ]
