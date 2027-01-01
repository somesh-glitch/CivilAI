"""Authoritative central Indian Standards (IS/BIS) registry & shared lookup tables.

Copyright & honesty policy:
- No full copyrighted BIS standard text is reproduced here.
- Every edition, amendment, withdrawal, and clause reference reflects BIS status checked
  on 2027-01-01; anything not directly verified against official BIS PDF text is flagged
  honestly rather than claimed fully verified.
- Calculation engines and the AI assistant read from this single module so references
  never drift or get fabricated across files.
"""

from __future__ import annotations

from app.modules.standards.schemas import (
    ClauseEntry,
    ReferenceTablesResponse,
    StandardCategory,
    StandardEntry,
    StandardStatus,
    StandardVerificationStatus,
)

REGISTRY_VERSION = "2027.01.1"
REGISTRY_VERIFIED_DATE = "2027-01-01"
BIS_COPYRIGHT_NOTICE = (
    "Metadata, clause references, and well-established design equations only. "
    "No copyrighted BIS standard text is reproduced. Verify critical clauses against "
    "official licensed BIS publications (https://www.bis.gov.in) before construction."
)

# ---------------------------------------------------------------------------
# Verified quantitative reference tables (single source of truth)
# ---------------------------------------------------------------------------

# IS 456:2000 Table 20 — Maximum Shear Stress, tau_c,max (N/mm^2 = MPa)
IS456_TAU_C_MAX_MPA: dict[str, float] = {
    "M15": 2.5,
    "M20": 2.8,
    "M25": 3.1,
    "M30": 3.5,
    "M35": 3.7,
    "M40+": 4.0,
}

# IS 456:2000 Table 19 — Design Shear Strength of Concrete, tau_c (N/mm^2 = MPa)
IS456_TAU_C_PT_BREAKPOINTS: tuple[float, ...] = (
    0.15,
    0.25,
    0.50,
    0.75,
    1.00,
    1.25,
    1.50,
    1.75,
    2.00,
    2.25,
    2.50,
    2.75,
    3.00,
)
IS456_TAU_C_VALUES_MPA: dict[str, tuple[float, ...]] = {
    "M20": (0.28, 0.36, 0.48, 0.56, 0.62, 0.67, 0.72, 0.75, 0.79, 0.81, 0.82, 0.82, 0.82),
    "M25": (0.29, 0.36, 0.49, 0.57, 0.64, 0.70, 0.74, 0.78, 0.82, 0.85, 0.88, 0.90, 0.92),
    "M30": (0.29, 0.37, 0.50, 0.59, 0.66, 0.71, 0.76, 0.80, 0.84, 0.88, 0.91, 0.94, 0.96),
    "M35": (0.29, 0.37, 0.50, 0.59, 0.67, 0.73, 0.78, 0.82, 0.86, 0.90, 0.93, 0.96, 0.99),
    "M40+": (0.30, 0.38, 0.51, 0.60, 0.68, 0.74, 0.79, 0.84, 0.88, 0.92, 0.95, 0.98, 1.01),
}

# IS 456:2000 Cl. 36.4.1 / Table 18 — Partial Safety Factors (gamma_f) for Loads
IS456_LOAD_COMBINATIONS_TABLE_18: list[dict[str, object]] = [
    {
        "id": "ULS_DL_LL",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.5 (DL + LL)",
        "dl_factor": 1.5,
        "ll_factor": 1.5,
        "wl_factor": 0.0,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Primary gravity load combination.",
    },
    {
        "id": "ULS_DL_WL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.5 (DL + WL)",
        "dl_factor": 1.5,
        "ll_factor": 0.0,
        "wl_factor": 1.5,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Adverse dead load with wind (+direction). Repeat for reversed wind direction.",
    },
    {
        "id": "ULS_DL_WL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.5 (DL - WL)",
        "dl_factor": 1.5,
        "ll_factor": 0.0,
        "wl_factor": -1.5,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Adverse dead load with reversed wind (-direction).",
    },
    {
        "id": "ULS_09DL_WL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "0.9 DL + 1.5 WL",
        "dl_factor": 0.9,
        "ll_factor": 0.0,
        "wl_factor": 1.5,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Stabilizing DL check against overturning/uplift (+wind).",
    },
    {
        "id": "ULS_09DL_WL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "0.9 DL - 1.5 WL",
        "dl_factor": 0.9,
        "ll_factor": 0.0,
        "wl_factor": -1.5,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Stabilizing DL check against overturning/uplift (-wind).",
    },
    {
        "id": "ULS_DL_EL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.5 (DL + EL)",
        "dl_factor": 1.5,
        "ll_factor": 0.0,
        "wl_factor": 0.0,
        "el_factor": 1.5,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Adverse dead load with earthquake (+direction).",
    },
    {
        "id": "ULS_DL_EL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.5 (DL - EL)",
        "dl_factor": 1.5,
        "ll_factor": 0.0,
        "wl_factor": 0.0,
        "el_factor": -1.5,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Adverse dead load with reversed earthquake (-direction).",
    },
    {
        "id": "ULS_09DL_EL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "0.9 DL + 1.5 EL",
        "dl_factor": 0.9,
        "ll_factor": 0.0,
        "wl_factor": 0.0,
        "el_factor": 1.5,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Stabilizing DL check against overturning/uplift (+earthquake).",
    },
    {
        "id": "ULS_09DL_EL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "0.9 DL - 1.5 EL",
        "dl_factor": 0.9,
        "ll_factor": 0.0,
        "wl_factor": 0.0,
        "el_factor": -1.5,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Stabilizing DL check against overturning/uplift (-earthquake).",
    },
    {
        "id": "ULS_DL_LL_WL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.2 (DL + LL + WL)",
        "dl_factor": 1.2,
        "ll_factor": 1.2,
        "wl_factor": 1.2,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Combined gravity + wind (+direction).",
    },
    {
        "id": "ULS_DL_LL_WL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.2 (DL + LL - WL)",
        "dl_factor": 1.2,
        "ll_factor": 1.2,
        "wl_factor": -1.2,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Combined gravity + wind (-direction).",
    },
    {
        "id": "ULS_DL_LL_EL_POS",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.2 (DL + LL + EL)",
        "dl_factor": 1.2,
        "ll_factor": 1.2,
        "wl_factor": 0.0,
        "el_factor": 1.2,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Combined gravity + earthquake (+direction).",
    },
    {
        "id": "ULS_DL_LL_EL_NEG",
        "limit_state": "LIMIT_STATE_OF_COLLAPSE",
        "label": "1.2 (DL + LL - EL)",
        "dl_factor": 1.2,
        "ll_factor": 1.2,
        "wl_factor": 0.0,
        "el_factor": -1.2,
        "clause": "IS 456:2000 Cl. 36.4.1, Table 18",
        "note": "Combined gravity + earthquake (-direction).",
    },
    {
        "id": "SLS_DL_LL",
        "limit_state": "LIMIT_STATE_OF_SERVICEABILITY",
        "label": "1.0 (DL + LL)",
        "dl_factor": 1.0,
        "ll_factor": 1.0,
        "wl_factor": 0.0,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1 / Table 18",
        "note": "Working/serviceability gravity combination for deflection and cracking checks.",
    },
    {
        "id": "SLS_DL_WL",
        "limit_state": "LIMIT_STATE_OF_SERVICEABILITY",
        "label": "1.0 (DL + WL)",
        "dl_factor": 1.0,
        "ll_factor": 0.0,
        "wl_factor": 1.0,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1 / Table 18",
        "note": "Serviceability dead + wind combination (verify against official Table 18 footnotes).",
    },
    {
        "id": "SLS_DL_08LL_08WL",
        "limit_state": "LIMIT_STATE_OF_SERVICEABILITY",
        "label": "1.0 DL + 0.8 LL + 0.8 WL",
        "dl_factor": 1.0,
        "ll_factor": 0.8,
        "wl_factor": 0.8,
        "el_factor": 0.0,
        "clause": "IS 456:2000 Cl. 36.4.1 / Table 18",
        "note": "Serviceability combined gravity + wind (verify against official BIS text).",
    },
]

# IS 875 (Part 1):2026 & IS 456:2000 commonly referenced unit weights (kN/m^3)
IS875_PART1_UNIT_WEIGHTS_KN_M3: dict[str, dict[str, object]] = {
    "reinforced_cement_concrete": {
        "label": "Reinforced Cement Concrete (RCC)",
        "unit_weight_kn_m3": 25.0,
        "standard_ref": "IS 875 (Part 1):2026 / IS 456:2000",
        "verification": "Commonly adopted design density; verify exact grade/aggregate table in official IS 875 (Part 1):2026.",
    },
    "plain_cement_concrete": {
        "label": "Plain Cement Concrete (PCC)",
        "unit_weight_kn_m3": 24.0,
        "standard_ref": "IS 875 (Part 1):2026 / IS 456:2000",
        "verification": "Commonly adopted design density; verify exact grade/aggregate table in official IS 875 (Part 1):2026.",
    },
}

# IS 875 (Part 2):1987 Table 1 — Reference imposed loads for commercial occupancies (user must confirm!)
IS875_PART2_COMMERCIAL_IMPOSED_LOADS: list[dict[str, object]] = [
    {
        "occupancy_key": "office_general",
        "label": "Business & Office — General rooms (without separate storage)",
        "udl_kn_m2": 2.5,
        "concentrated_kn": 2.7,
        "clause": "IS 875 (Part 2):1987, Table 1",
    },
    {
        "occupancy_key": "office_storage_files",
        "label": "Business & Office — File / record / storage rooms",
        "udl_kn_m2": 5.0,
        "concentrated_kn": 4.5,
        "clause": "IS 875 (Part 2):1987, Table 1",
    },
    {
        "occupancy_key": "mercantile_retail_shop",
        "label": "Mercantile — Retail shops / shopping floors",
        "udl_kn_m2": 4.0,
        "concentrated_kn": 3.6,
        "clause": "IS 875 (Part 2):1987, Table 1",
        "note": "Check exact sub-classification (2.7–3.6 kN concentrated) in official BIS Table 1.",
    },
    {
        "occupancy_key": "corridors_stairs_office",
        "label": "Corridors, passages, lobbies & staircases (office/commercial)",
        "udl_kn_m2": 4.0,
        "concentrated_kn": 4.5,
        "clause": "IS 875 (Part 2):1987, Table 1",
        "note": "Minimum 4.0 kN/m² or as per floor serviced if higher.",
    },
    {
        "occupancy_key": "roof_flat_access",
        "label": "Flat roof (slope ≤ 10°) — With access (minimum reference)",
        "udl_kn_m2": 1.5,
        "concentrated_kn": 1.8,
        "clause": "IS 875 (Part 2):1987, Table 2",
        "note": "Verify exact occupancy load if terrace is used for assembly/public access.",
    },
    {
        "occupancy_key": "roof_flat_no_access",
        "label": "Flat roof (slope ≤ 10°) — Access for maintenance only",
        "udl_kn_m2": 0.75,
        "concentrated_kn": 0.9,
        "clause": "IS 875 (Part 2):1987, Table 2",
    },
]

# IS 1893 (Part 1):2016 — Seismic zone factors Z (Table 3)
IS1893_ZONE_FACTORS_TABLE_3: dict[str, float] = {
    "II": 0.10,
    "III": 0.16,
    "IV": 0.24,
    "V": 0.36,
}

# IS 1893 (Part 1):2016 — Importance factor I (Table 8)
IS1893_IMPORTANCE_FACTORS_TABLE_8: dict[str, float] = {
    "ORDINARY": 1.0,
    "IMPORTANT": 1.2,
    "CRITICAL_LIFELINE": 1.5,
}

# IS 1893 (Part 1):2016 — Response reduction factor R (Table 9)
IS1893_RESPONSE_REDUCTION_TABLE_9: dict[str, float] = {
    "RC_OMRF": 3.0,  # Permitted only in Zone II
    "RC_SMRF": 5.0,  # Detailed to IS 13920
    "RC_ORDINARY_SHEAR_WALL": 4.0,
    "RC_DUCTILE_SHEAR_WALL": 5.0,
    "STEEL_SMF": 5.0,
}

# IS 456:2000 Cl. 38.1 — steel yield strengths supported via IS 1786:2008 / Fe 250
IS456_STEEL_XU_MAX_RATIO: dict[str, float] = {
    "Fe250": 0.53,
    "Fe415": 0.48,
    "Fe500": 0.46,
    "Fe550": 0.44,
}

# SP 16 Table F — Compression reinforcement stress f_sc (MPa) for doubly reinforced beams
SP16_TABLE_F_D_PRIME_OVER_D: tuple[float, ...] = (0.05, 0.10, 0.15, 0.20)
SP16_TABLE_F_FSC_MPA: dict[str, tuple[float, ...]] = {
    "415": (355.0, 353.0, 342.0, 329.0),
    "500": (424.0, 412.0, 395.0, 370.0),
}

# IS 875 (Part 3):2015 Table 2 — Terrain roughness & height factor k_2 (Class B: 20-50 m)
IS875_PART3_HEIGHTS_M: tuple[float, ...] = (10.0, 15.0, 20.0, 30.0, 50.0)
IS875_PART3_K2_CLASS_B: dict[str, tuple[float, ...]] = {
    "1": (1.05, 1.09, 1.12, 1.15, 1.20),
    "2": (1.00, 1.05, 1.07, 1.12, 1.17),
    "3": (0.91, 0.97, 1.01, 1.06, 1.12),
    "4": (0.80, 0.80, 0.80, 0.88, 0.98),
}


def compute_is456_tau_c(fck_mpa: float, pt_percent: float) -> tuple[float, str, bool]:
    """Compute IS 456:2000 Table 19 design shear strength tau_c (MPa) via linear interpolation.

    Returns (tau_c_mpa, grade_band_used, extrapolated_warning).
    """
    if fck_mpa < 20.0:
        # Table 19 begins at M20 for RCC; use M20 row only with explicit warning? Better raise!
        raise ValueError("IS 456:2000 Table 19 RCC shear strength starts at M20 (fck >= 20 MPa).")
    if fck_mpa >= 40.0:
        band = "M40+"
    elif fck_mpa >= 35.0:
        band = "M35"
    elif fck_mpa >= 30.0:
        band = "M30"
    elif fck_mpa >= 25.0:
        band = "M25"
    else:
        band = "M20"

    vals = IS456_TAU_C_VALUES_MPA[band]
    bps = IS456_TAU_C_PT_BREAKPOINTS
    clamped_warn = False
    if pt_percent <= bps[0]:
        return vals[0], band, clamped_warn
    if pt_percent >= bps[-1]:
        clamped_warn = pt_percent > bps[-1]
        return vals[-1], band, clamped_warn

    for idx in range(len(bps) - 1):
        x0, x1 = bps[idx], bps[idx + 1]
        if x0 <= pt_percent <= x1:
            y0, y1 = vals[idx], vals[idx + 1]
            t = (pt_percent - x0) / (x1 - x0)
            return y0 + t * (y1 - y0), band, clamped_warn
    return vals[-1], band, clamped_warn


def compute_is456_tau_c_max(fck_mpa: float) -> tuple[float, str]:
    """Return IS 456:2000 Table 20 maximum shear stress tau_c,max (MPa) and grade band."""
    if fck_mpa >= 40.0:
        return IS456_TAU_C_MAX_MPA["M40+"], "M40+"
    if fck_mpa >= 35.0:
        return IS456_TAU_C_MAX_MPA["M35"], "M35"
    if fck_mpa >= 30.0:
        return IS456_TAU_C_MAX_MPA["M30"], "M30"
    if fck_mpa >= 25.0:
        return IS456_TAU_C_MAX_MPA["M25"], "M25"
    if fck_mpa >= 20.0:
        return IS456_TAU_C_MAX_MPA["M20"], "M20"
    if fck_mpa >= 15.0:
        return IS456_TAU_C_MAX_MPA["M15"], "M15"
    raise ValueError("IS 456:2000 Table 20 does not cover concrete below M15 (fck < 15 MPa).")


# ---------------------------------------------------------------------------
# Central Registry Entries
# ---------------------------------------------------------------------------

STANDARDS_REGISTRY: tuple[StandardEntry, ...] = (
    StandardEntry(
        id="IS-456-2000",
        code_number="IS 456:2000",
        title="Plain and Reinforced Concrete — Code of Practice",
        edition_year=2000,
        revision_label="Fourth Revision (Reaffirmed)",
        amendments=[
            "Amendment No. 1 (2001)",
            "Amendment No. 2 (2005)",
            "Amendment No. 3 (2007)",
            "Amendment No. 4 (2013)",
            "Amendment No. 5 (July 2019)",
            "Amendment No. 6 (June 2024 — composite cement IS 16415 & LC3 IS 18189)",
        ],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.STRUCTURAL,
        applicable_modules=["structural", "bim", "reporting", "ai_assistant"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 6.2.2",
                title="Flexural tensile strength of concrete (f_cr)",
                formula_summary="f_cr = 0.7 * sqrt(f_ck) N/mm²",
                inputs_required=["f_ck (MPa)"],
                applicability="Normal concrete modulus of rupture estimate.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 6.2.3.1",
                title="Short-term static modulus of elasticity of concrete (E_c)",
                formula_summary="E_c = 5000 * sqrt(f_ck) N/mm²",
                inputs_required=["f_ck (MPa)"],
                applicability="Linear-elastic concrete stiffness parameter.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 23.2.1",
                title="Control of deflection by basic span-to-effective-depth ratio (L/d)",
                formula_summary="Basic L/d <= 7 (cantilever), 20 (simply supported), 26 (continuous) for spans <= 10 m.",
                inputs_required=["support_condition", "span (m)", "effective_depth (mm)"],
                applicability="Preliminary check; modification factors for tension/compression steel (Fig. 4 & 5) require detailed verification.",
                limits_note="For spans > 10 m multiply basic value by 10/span (except cantilevers).",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 25.4",
                title="Minimum eccentricity of compression members",
                formula_summary="e_min = max(l_u/500 + D/30, 20 mm)",
                inputs_required=["unsupported_length (mm)", "lateral_dimension (mm)"],
                applicability="All reinforced concrete columns.",
                limits_note="Short axial formula Cl. 39.3 requires e_min <= 0.05 * D.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 26.5.1.1",
                title="Minimum and maximum tension reinforcement in beams",
                formula_summary="A_st,min = 0.85 * b * d / f_y ; A_st,max = 0.04 * b * D",
                inputs_required=["b (mm)", "d (mm)", "D (mm)", "f_y (MPa)"],
                applicability="Reinforced concrete flexural beams.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 26.5.3.1",
                title="Longitudinal reinforcement limits in columns",
                formula_summary="0.008 * A_g <= A_sc <= 0.06 * A_g (0.04 * A_g practical at laps)",
                inputs_required=["A_g (mm²)", "A_sc (mm²)"],
                applicability="Reinforced concrete columns.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 36.4.1 & Table 18",
                title="Partial safety factors for loads (gamma_f)",
                formula_summary="ULS: 1.5(DL+LL), 1.5(DL±WL/EL), 0.9DL±1.5(WL/EL), 1.2(DL+LL±WL/EL)",
                inputs_required=["DL", "LL", "WL (optional)", "EL (optional)"],
                applicability="Limit state design load combinations.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 36.4.2",
                title="Partial safety factors for material strength (gamma_m)",
                formula_summary="Concrete gamma_m = 1.5 ; Steel gamma_m = 1.15",
                inputs_required=[],
                applicability="Limit state of collapse.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 38.1 & Annex G",
                title="Limit state of collapse: flexure (rectangular singly reinforced section)",
                formula_summary="x_u,max/d = 700/(1100+0.87*f_y); M_u,lim = 0.36*f_ck*b*x_u,max*(d-0.42*x_u,max)",
                inputs_required=["b (mm)", "d (mm)", "D (mm)", "f_ck (MPa)", "f_y (MPa)", "M_u (kN·m)"],
                applicability="Preliminary singly reinforced rectangular RC beam check. Doubly reinforced, flanged (T/L), torsion, and ductile detailing are not computed.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 39.3",
                title="Short axially loaded members in compression",
                formula_summary="P_u = 0.4 * f_ck * A_c + 0.67 * f_y * A_sc",
                inputs_required=["b (mm)", "D (mm)", "unsupported_length (mm)", "f_ck (MPa)", "f_y (MPa)", "A_sc (mm²)", "P_u,factored (kN)"],
                applicability="Short columns (l_eff/D <= 12) where e_min <= 0.05 * D.",
                limits_note="Slender columns or biaxial bending require P-M interaction curves / SP 16 (not implemented).",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 40, Table 19 & Table 20",
                title="Limit state of collapse: nominal shear stress and limits",
                formula_summary="tau_v = V_u / (b * d) <= tau_c,max (Table 20); compare vs tau_c (Table 19)",
                inputs_required=["V_u (kN)", "b (mm)", "d (mm)", "f_ck (MPa)", "A_st (mm²)"],
                applicability="Rectangular beams of uniform depth.",
                limits_note="If tau_v > tau_c,max, resize section; stirrup spacing computed via /is/beam-detailed.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Annex G.1.2 & SP 16 Table F",
                title="Doubly reinforced rectangular beam flexure (A_sc & A_st2)",
                formula_summary="M_u2 = M_u - M_u,lim; A_sc = M_u2/((f_sc - 0.446*f_ck)*(d - d')); A_st = A_st1 + A_st2",
                inputs_required=["b (mm)", "D (mm)", "d (mm)", "d' (mm)", "f_ck (MPa)", "f_y (MPa)", "M_u (kN·m)"],
                applicability="Preliminary rectangular doubly reinforced beams.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 40.4, Cl. 26.5.1.5 & Cl. 26.5.1.6",
                title="Vertical shear stirrup spacing design (s_v)",
                formula_summary="V_us = V_u - tau_c*b*d; s_v = min(0.87*f_ys*A_sv*d/V_us, 0.87*f_ys*A_sv/(0.4*b), 0.75*d, 300 mm)",
                inputs_required=["V_u (kN)", "stirrup_dia (mm)", "stirrup_legs", "stirrup_fy (MPa)"],
                applicability="Vertical closed stirrups (non-torsional, non-seismic).",
                implemented_in_engine=True,
            ),
        ],
        formula_references=[
            "E_c = 5000*sqrt(f_ck)",
            "f_cr = 0.7*sqrt(f_ck)",
            "M_u,lim = 0.36*f_ck*b*x_u,max*(d - 0.42*x_u,max)",
            "tau_v = V_u/(b*d)",
            "P_u = 0.4*f_ck*A_c + 0.67*f_y*A_sc",
        ],
        input_requirements=["f_ck", "f_y", "member dimensions (b, D, d)", "factored demands (M_u, V_u, P_u)"],
        applicability_conditions="General plain and reinforced concrete buildings in India. Preliminary draft 5th Rev CED 2 (27096) is circulated for review and NOT yet active.",
        superseded_or_transition_note="IS 456:2000 (with Am. 1–6) remains the active BIS standard as of 2027-01-01.",
        engine_implementation_status="PARTIAL_PRELIMINARY_CHECKS_IMPLEMENTED",
        source_note="BIS catalogue status & established technical clauses verified via web search on 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-875-PART1-2026",
        code_number="IS 875 (Part 1):2026",
        title="Design Loads Other than Earthquake for Buildings and Structures — Part 1: Dead Loads",
        edition_year=2026,
        revision_label="Third Revision",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.LOADS,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Unit weights reference (unverified exact clause)",
                title="Concrete unit weights (PCC / RCC)",
                formula_summary="PCC: 24 kN/m³ ; RCC: 25 kN/m³",
                inputs_required=["material_type", "member_thickness_or_volume"],
                applicability="Reference only; exact 2026 table/clause numbering requires official BIS PDF verification.",
                implemented_in_engine=False,
            ),
        ],
        formula_references=["Dead load area intensity = thickness * unit_weight"],
        input_requirements=["material classification", "member geometry", "user confirmation of unit weight"],
        applicability_conditions="Supersedes IS 875 (Part 1):1987 for unit weights of building, construction, and stored materials.",
        superseded_or_transition_note="Supersedes IS 875 (Part 1):1987.",
        engine_implementation_status="REFERENCE_HELPER_ONLY",
        source_note="BIS 2026 3rd revision publication confirmed via search on 2027-01-01; exact clause numbers require official BIS PDF.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-875-PART2-1987",
        code_number="IS 875 (Part 2):1987",
        title="Code of Practice for Design Loads (Other Than Earthquake) — Part 2: Imposed Loads",
        edition_year=1987,
        revision_label="Second Revision (Reaffirmed)",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.LOADS,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Table 1",
                title="Imposed floor loads for commercial, office & mercantile occupancies",
                formula_summary="Office general: 2.5 kN/m²; Office storage/files: 5.0 kN/m²; Retail shops: 4.0 kN/m²; Corridors/stairs (office): 4.0 kN/m².",
                inputs_required=["occupancy_category", "user_confirmation"],
                applicability="Minimum characteristic imposed loads; local occupancy specifics may govern higher values.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Table 2",
                title="Imposed loads on flat roofs (slope <= 10 deg)",
                formula_summary="Access provided: 1.5 kN/m² min; Maintenance access only: 0.75 kN/m².",
                inputs_required=["roof_access_type"],
                applicability="Plan projection area of flat/low-slope roofs.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["Table 1 & Table 2 occupancy load lookup"],
        input_requirements=["occupancy type", "roof access type", "user-confirmed area loads"],
        applicability_conditions="Buildings and structures other than earthquake loads.",
        engine_implementation_status="REFERENCE_LOOKUP_IMPLEMENTED",
        source_note="Verified via search on 2027-01-01; confirm sub-classifications in official BIS Table 1.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-875-PART3-2015",
        code_number="IS 875 (Part 3):2015",
        title="Design Loads (Other Than Earthquake) — Part 3: Wind Loads",
        edition_year=2015,
        revision_label="Third Revision",
        amendments=["Amendments through 2020 (verify latest BIS amendment sheet)"],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.LOADS,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 6.3 & Table 2",
                title="Design wind speed (V_z) and terrain/height factor (k_2, Class B)",
                formula_summary="V_z = V_b * k_1 * k_2 * k_3 * k_4",
                inputs_required=["V_b (m/s)", "z (m)", "terrain_category (1-4)", "k_1", "k_3", "k_4"],
                applicability="Static wind speed calculation (Class B horizontal dimension 20–50 m).",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 7.2 & Cl. 7.3",
                title="Design wind pressure (p_z, p_d) and force (F)",
                formula_summary="p_z = 0.6 * V_z² ; p_d = K_d * K_a * K_c * p_z ; F = C_p,net * A * p_d",
                inputs_required=["K_d", "K_a", "K_c", "optional C_p,net & area A"],
                applicability="Static pressure method; dynamic gust factor (Cl. 10) not automated.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["V_z = V_b * k_1 * k_2 * k_3 * k_4", "p_z = 0.6 * V_z²", "p_d = K_d * K_a * K_c * p_z"],
        input_requirements=["basic wind speed V_b", "terrain category", "topography k_3", "cyclonic k_4", "probability k_1"],
        applicability_conditions="Static wind pressure engine implemented; verify V_b map & C_pe/C_pi against official BIS PDF.",
        engine_implementation_status="STATIC_WIND_PRESSURE_IMPLEMENTED",
        source_note="Edition and Clauses 6.3 / 7.2 / Table 2 verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1893-PART1-2016",
        code_number="IS 1893 (Part 1):2016",
        title="Criteria for Earthquake Resistant Design of Structures — Part 1: General Provisions and Buildings",
        edition_year=2016,
        revision_label="Sixth Revision",
        amendments=["Amendments up to 2020 (verify exact amendment count in official BIS portal)"],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.SEISMIC,
        applicable_modules=["structural", "gis", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 6.4.2 & Fig. 2",
                title="Design horizontal seismic coefficient (A_h) and response spectrum (S_a/g)",
                formula_summary="A_h = (Z/2) * (I/R) * (S_a/g) for 5% damping across Soil Types I, II, III",
                inputs_required=["seismic_zone", "soil_type", "I", "R", "T_a (s)"],
                applicability="Equivalent static method for regular low-to-medium-rise buildings.",
                limits_note="Does NOT include dynamic response spectrum analysis, vertical seismic effects, torsional irregularity, or soil liquefaction.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Table 3",
                title="Seismic zone factors (Z)",
                formula_summary="Zone II = 0.10, Zone III = 0.16, Zone IV = 0.24, Zone V = 0.36",
                inputs_required=["seismic_zone"],
                applicability="Official seismic zone map of India.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Table 8",
                title="Importance factor (I)",
                formula_summary="Ordinary = 1.0, Important = 1.2, Critical/Lifeline = 1.5",
                inputs_required=["importance_class"],
                applicability="Functional importance of building post-earthquake.",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Table 9",
                title="Response reduction factor (R)",
                formula_summary="RC OMRF = 3.0 (Zone II only), RC SMRF = 5.0, RC Shear Wall = 4.0 (ord.) / 5.0 (ductile), Steel SMF = 5.0",
                inputs_required=["structural_system"],
                applicability="Requires matching detailing standard (e.g., IS 13920 for SMRF).",
                implemented_in_engine=True,
            ),
            ClauseEntry(
                clause_ref="Cl. 7.6.1 & Cl. 7.6.2",
                title="Design seismic base shear (V_B) and approximate fundamental natural period (T_a)",
                formula_summary="V_B = A_h * W ; T_a = 0.075*h^0.75 (RC MRF bare), 0.080*h^0.75 (Steel MRF), 0.09*h/sqrt(d) (other/infilled)",
                inputs_required=["seismic_weight_W (kN)", "building_height_h (m)", "base_dimension_d (m, for infilled/other)"],
                applicability="Preliminary equivalent static base shear only.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["A_h = (Z/2)*(I/R)*(S_a/g)", "V_B = A_h * W"],
        input_requirements=["seismic zone", "soil type", "importance class", "structural system", "height h", "seismic weight W"],
        applicability_conditions="Active legally enforceable edition after withdrawal of IS 1893 (Part 1):2025.",
        superseded_or_transition_note="IS 1893 (Part 1):2025 (7th Rev) was WITHDRAWN by BIS via gazette notification; IS 1893 (Part 1):2016 remains active.",
        engine_implementation_status="EQUIVALENT_STATIC_BASE_SHEAR_IMPLEMENTED",
        source_note="Verified via web search on 2027-01-01 including BIS withdrawal status of 2025 revision.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1893-PART1-2025",
        code_number="IS 1893 (Part 1):2025",
        title="Criteria for Earthquake Resistant Design of Structures — Part 1 (WITHDRAWN)",
        edition_year=2025,
        revision_label="Seventh Revision (WITHDRAWN)",
        amendments=[],
        status=StandardStatus.WITHDRAWN,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.SEISMIC,
        applicable_modules=["ai_assistant", "structural"],
        clauses=[],
        formula_references=[],
        input_requirements=[],
        applicability_conditions="DO NOT USE FOR DESIGN. Withdrawn by BIS via gazette notification following MoHUA and industry review.",
        superseded_or_transition_note="Use IS 1893 (Part 1):2016 instead.",
        engine_implementation_status="WITHDRAWN_DO_NOT_USE",
        source_note="Withdrawal verified via web search on 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-13920-2016",
        code_number="IS 13920:2016",
        title="Ductile Design and Detailing of Reinforced Concrete Structures Subjected to Seismic Forces",
        edition_year=2016,
        revision_label="First Revision (Reaffirmed 2021)",
        amendments=["Amendment No. 1 (Sep 2017)", "Amendment No. 2 (Nov 2020)"],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.SEISMIC,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 6.1, 6.2.1/2, 6.3.5, 7.1.2, 7.2.1",
                title="Ductile beam/column geometry, steel ratios, hinge spacing & SCWB check",
                formula_summary="rho_min=0.24*sqrt(f_ck)/f_y, rho_max=0.025, s<=min(d/4, 8*db, 100 mm), sum M_c>=1.4*sum M_b",
                inputs_required=["beam/column dims", "steel area", "hinge hoop spacing", "sum M_c", "sum M_b"],
                applicability="Mandatory for RC SMRF (R=5.0) under IS 1893 (Part 1):2016.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["sum M_c >= 1.4 sum M_b", "s <= min(d/4, 8*db, 100 mm)"],
        input_requirements=["member dimensions", "longitudinal steel", "hoop spacing", "joint flexural capacities"],
        applicability_conditions="Preliminary screening implemented (/is/ductile-is13920); joint shear (Cl. 9) & confining A_sh (Cl. 7.4.7) require engineer review.",
        engine_implementation_status="PRELIMINARY_DUCTILE_CHECKS_IMPLEMENTED",
        source_note="Edition, amendments, and key Clauses 6 & 7 verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-800-2026",
        code_number="IS 800:2026",
        title="General Construction in Steel — Code of Practice",
        edition_year=2026,
        revision_label="Fourth Revision (Concurrent Transition)",
        amendments=[],
        status=StandardStatus.CONCURRENT_TRANSITION,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.STEEL,
        applicable_modules=["structural", "ai_assistant"],
        clauses=[],
        formula_references=[],
        input_requirements=["steel section geometry", "steel grade"],
        applicability_conditions="Published October 2026; runs concurrently with IS 800:2007 during BIS transition period. Preliminary limit-state steel check implemented (/is/steel-member) — verify edition-specific provisions.",
        superseded_or_transition_note="Concurrent with IS 800:2007 until BIS withdraws the 2007 edition.",
        engine_implementation_status="PRELIMINARY_STEEL_MEMBER_IMPLEMENTED",
        source_note="Edition status verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-800-2007",
        code_number="IS 800:2007",
        title="General Construction in Steel — Code of Practice",
        edition_year=2007,
        revision_label="Third Revision (Transitioning Out)",
        amendments=["Amendment No. 1 (May 2012)", "Amendment No. 2 (Feb 2024)"],
        status=StandardStatus.CONCURRENT_TRANSITION,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.STEEL,
        applicable_modules=["structural", "ai_assistant"],
        clauses=[],
        formula_references=[],
        input_requirements=["steel section geometry", "steel grade"],
        applicability_conditions="Concurrent transition alongside IS 800:2026; preliminary tension/compression/bending/shear checks implemented (/is/steel-member).",
        superseded_or_transition_note="Verify exact BIS withdrawal date before starting new steel designs.",
        engine_implementation_status="PRELIMINARY_STEEL_MEMBER_IMPLEMENTED",
        source_note="Edition status verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1786-2008",
        code_number="IS 1786:2008",
        title="High Strength Deformed Steel Bars and Wires for Concrete Reinforcement",
        edition_year=2008,
        revision_label="Fourth Revision (Reaffirmed Jan 2023)",
        amendments=[
            "Amendment No. 1 (2012)",
            "Amendment No. 2 (2013)",
            "Amendment No. 3 (Mar 2017 — Fe 650/700)",
            "Amendment No. 4 (Jul 2019)",
        ],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.MATERIALS,
        applicable_modules=["structural", "bim", "qto_cost", "ai_assistant"],
        clauses=[],
        formula_references=["Fe 415 / Fe 500 / Fe 500D / Fe 550 / Fe 550D / Fe 600 yield strength reference"],
        input_requirements=["reinforcement grade"],
        applicability_conditions="Reinforcing bar material specification for RC calculations.",
        engine_implementation_status="MATERIAL_GRADE_REFERENCE_ONLY",
        source_note="Edition and amendments verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-10262-2019",
        code_number="IS 10262:2019",
        title="Concrete Mix Proportioning — Guidelines",
        edition_year=2019,
        revision_label="Second Revision (Reaffirmed Nov 2023)",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.MATERIALS,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 4.2 (Table 1), Cl. 5.3 (Table 4), Cl. 5.5",
                title="Target strength, water content & absolute volume trial mix",
                formula_summary="f'_ck = max(f_ck + 1.65*S, f_ck + X); Table 4 water (10/20/40 mm = 208/186/165 kg/m³)",
                inputs_required=["f_ck", "std_dev S", "aggregate size", "slump", "w/c", "specific gravities"],
                applicability="Starting trial mix ONLY; IS 516 28-day cube testing mandatory.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["f'_ck = max(f_ck + 1.65*S, f_ck + X)", "Absolute volume method"],
        input_requirements=["exposure w/c & cement limits", "aggregate specific gravities", "target slump"],
        applicability_conditions="Starting trial mix implemented (/is/mix-design); lab validation mandatory.",
        engine_implementation_status="TRIAL_MIX_ENGINE_IMPLEMENTED",
        source_note="Edition and Tables 1 & 4 verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1200-PART2-2025",
        code_number="IS 1200 (Part 2):2025",
        title="Method of Measurement of Building and Civil Engineering Works — Part 2: Concrete Works",
        edition_year=2025,
        revision_label="Fourth Revision (June 2025)",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.MEASUREMENT_QTO,
        applicable_modules=["qto_cost", "bim", "reporting", "ai_assistant"],
        clauses=[
            ClauseEntry(
                clause_ref="Deduction rules (verify exact subclause in official 2025 PDF)",
                title="Concrete volume measurement & deduction thresholds",
                formula_summary=(
                    "Volume in m³ (nearest 0.01 m³ convention); no deduction for reinforcement steel, "
                    "small openings <= 0.1 m² area, small embedded pipes <= 100 cm², or beam ends <= 500 cm²."
                ),
                inputs_required=["IFC element geometry / Qto_BaseQuantities"],
                applicability="Disclosed alongside QTO extraction; automated deduction logic for voids/pockets is NOT performed by IfcOpenShell extractor.",
                implemented_in_engine=False,
            ),
        ],
        formula_references=["Concrete volume in m³"],
        input_requirements=["BIM IFC4 elements with verified geometry"],
        applicability_conditions="Supersedes IS 1200 (Part 2):1974. Interactive deduction rule calculator available at /is/qto-deductions (IFC extractor does not auto-deduct voids).",
        superseded_or_transition_note="Supersedes IS 1200 (Part 2):1974.",
        engine_implementation_status="DEDUCTION_RULE_CALCULATOR_IMPLEMENTED",
        source_note="Edition and core deduction conventions verified via search 2027-01-01; exact 2025 clause numbers pending official BIS PDF.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="SP-7-2026",
        code_number="SP 7:2026 (NBCS 2026)",
        title="National Building Construction Standards 2026",
        edition_year=2026,
        revision_label="NBCS 2026 (Effective 30 April 2026)",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.BUILDING_CODE,
        applicable_modules=["gis", "bim", "reporting", "ai_assistant"],
        clauses=[],
        formula_references=[],
        input_requirements=["local municipal bye-laws", "site occupancy & zoning parameters"],
        applicability_conditions="Overarching national framework for building safety, fire, services, and materials. Local municipal development control rules govern actual site setbacks and FAR/FSI.",
        superseded_or_transition_note="Officially replaced SP 7:2016 (NBC 2016) effective 30 April 2026.",
        engine_implementation_status="REGULATORY_DISCLAIMER_ONLY",
        source_note="Supersession of NBC 2016 verified via search 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="SP-7-2016",
        code_number="SP 7:2016 (NBC 2016)",
        title="National Building Code of India 2016 (SUPERSEDED)",
        edition_year=2016,
        revision_label="Third Revision (SUPERSEDED by SP 7:2026)",
        amendments=[],
        status=StandardStatus.SUPERSEDED,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.BUILDING_CODE,
        applicable_modules=["ai_assistant", "gis"],
        clauses=[],
        formula_references=[],
        input_requirements=[],
        applicability_conditions="Superseded by SP 7:2026 (NBCS 2026) effective 30 April 2026.",
        superseded_or_transition_note="Refer to SP 7:2026 (NBCS 2026) and current local municipal bye-laws.",
        engine_implementation_status="SUPERSEDED_REFERENCE_ONLY",
        source_note="Supersession verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-6403-1981",
        code_number="IS 6403:1981",
        title="Code of Practice for Determination of Bearing Capacity of Shallow Foundations",
        edition_year=1981,
        revision_label="First Revision (Reaffirmed)",
        amendments=["Amendment No. 1 (May 1984)", "Amendment No. 2 (Apr 2018)"],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.GEOTECHNICAL,
        applicable_modules=["structural", "ai_assistant", "gis", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Cl. 5.1.2, Table 1 & Table 2",
                title="Net ultimate & net safe bearing capacity (general & local shear)",
                formula_summary=(
                    "q_nu = c'*N_c*s_c*d_c*i_c + q*(N_q-1)*s_q*d_q*i_q + 0.5*B*gamma*N_gamma*s_g*d_g*i_g*W'"
                ),
                inputs_required=["c", "phi", "gamma", "B", "L", "D_f", "water table", "inclination alpha", "FOS"],
                applicability="Shear bearing capacity only; settlement (IS 8009) must be checked separately.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["N_q = tan²(45+phi/2)*exp(pi*tan phi)", "N_gamma = 2*(N_q+1)*tan phi"],
        input_requirements=["soil cohesion c", "friction angle phi", "unit weight gamma", "footing B, L, D_f", "water table", "FOS"],
        applicability_conditions="All soil inputs must come from a licensed geotechnical investigation report (never invented).",
        engine_implementation_status="PRELIMINARY_SHEAR_CAPACITY_IMPLEMENTED",
        source_note="Edition, amendments, and Cl. 5.1.2 formulas verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1904-2021",
        code_number="IS 1904:2021",
        title="General Requirements for Design and Construction of Foundations in Soils — Code of Practice",
        edition_year=2021,
        revision_label="Fourth Revision",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.EDITION_VERIFIED_CLAUSE_PENDING,
        category=StandardCategory.GEOTECHNICAL,
        applicable_modules=["ai_assistant"],
        clauses=[],
        formula_references=[],
        input_requirements=["site geotechnical report"],
        applicability_conditions="Geotechnical foundation module NOT implemented in CivilAI.",
        engine_implementation_status="NOT_IMPLEMENTED",
        source_note="Edition verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-1498-1970",
        code_number="IS 1498:1970",
        title="Classification and Identification of Soils for General Engineering Purposes",
        edition_year=1970,
        revision_label="First Revision (Reaffirmed through 2021)",
        amendments=["Historical amendments integrated"],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.GEOTECHNICAL,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Casagrande A-line",
                title="ISCS coarse/fine soil classification",
                formula_summary="PI = 0.73 * (LL - 20)",
                inputs_required=["gravel %", "sand %", "fines %", "LL", "PL", "optional Cu/Cc"],
                applicability="Mineral soils from IS 2720 lab tests (organic soils require oven-dry check).",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["A-line: PI = 0.73*(LL - 20)"],
        input_requirements=["sieve analysis", "Atterberg limits"],
        applicability_conditions="Implemented (/is/soil-classification).",
        engine_implementation_status="ISCS_CLASSIFIER_IMPLEMENTED",
        source_note="Edition and A-line formula verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-8009-PART1-1976",
        code_number="IS 8009 (Part 1):1976",
        title="Code of Practice for Calculation of Settlements of Foundations — Part 1: Shallow Foundations",
        edition_year=1976,
        revision_label="Reaffirmed",
        amendments=[],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.GEOTECHNICAL,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Elastic settlement",
                title="Immediate elastic settlement (S_i)",
                formula_summary="S_i = q * B * (1 - mu²) * I_f / E_s",
                inputs_required=["q (kPa)", "B (m)", "mu", "I_f", "E_s (kPa)", "permissible_mm"],
                applicability="Immediate settlement only; long-term consolidation settlement separate.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["S_i = q*B*(1 - mu²)*I_f/E_s"],
        input_requirements=["elastic modulus E_s", "Poisson's ratio mu", "influence factor I_f"],
        applicability_conditions="Immediate elastic settlement implemented (/is/settlement).",
        engine_implementation_status="ELASTIC_SETTLEMENT_IMPLEMENTED",
        source_note="Elastic settlement equation verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
    StandardEntry(
        id="IS-2911-SERIES",
        code_number="IS 2911 (Series)",
        title="Design and Construction of Pile Foundations — Code of Practice",
        edition_year=2021,
        revision_label="Part 1 (2010), Part 2 (2021), Part 3 (2021), Part 4 (2013)",
        amendments=["Varies by part; Parts 2 & 3 (2021) have 0 amendments."],
        status=StandardStatus.ACTIVE,
        verification_status=StandardVerificationStatus.VERIFIED_EDITION_AND_CLAUSE,
        category=StandardCategory.GEOTECHNICAL,
        applicable_modules=["structural", "ai_assistant", "reporting"],
        clauses=[
            ClauseEntry(
                clause_ref="Part 1/Sec 2:2010 Annex B",
                title="Static axial capacity of single pile in cohesive soil",
                formula_summary="Q_u = 9 * c_p * A_p + alpha * c_bar * A_s",
                inputs_required=["diameter", "length", "c_u tip", "c_u shaft", "alpha", "FOS"],
                applicability="Must be verified by pile load test per Part 4:2013.",
                implemented_in_engine=True,
            ),
        ],
        formula_references=["Q_u = 9*c_p*A_p + alpha*c_bar*A_s"],
        input_requirements=["pile geometry", "undrained cohesion", "adhesion factor alpha", "FOS"],
        applicability_conditions="Cohesive single-pile static check implemented (/is/pile-capacity).",
        engine_implementation_status="COHESIVE_SINGLE_PILE_IMPLEMENTED",
        source_note="Part-level editions & cohesive Annex B formula verified 2027-01-01.",
        verified_date=REGISTRY_VERIFIED_DATE,
    ),
)

STANDARDS_BY_ID: dict[str, StandardEntry] = {s.id.upper(): s for s in STANDARDS_REGISTRY}


def get_standard(code_or_id: str) -> StandardEntry | None:
    """Resolve a standard by ID or fuzzy code number (e.g., 'IS 456', 'is-456-2000', '1893')."""
    raw = code_or_id.strip().upper()
    if raw in STANDARDS_BY_ID:
        return STANDARDS_BY_ID[raw]
    normalized = raw.replace(" ", "").replace(":", "").replace("-", "").replace("(", "").replace(")", "")
    for entry in STANDARDS_REGISTRY:
        entry_key = (
            entry.code_number.upper()
            .replace(" ", "")
            .replace(":", "")
            .replace("-", "")
            .replace("(", "")
            .replace(")", "")
        )
        if normalized == entry_key:
            return entry
    return None


def search_standards(query: str = "", module: str | None = None) -> list[StandardEntry]:
    """Search the central BIS standards registry by keyword, code number, clause, or module."""
    q = query.strip().lower()
    mod = module.strip().lower() if module else None
    results: list[StandardEntry] = []
    for entry in STANDARDS_REGISTRY:
        if mod and mod not in [m.lower() for m in entry.applicable_modules]:
            continue
        if not q:
            results.append(entry)
            continue
        haystack = " ".join(
            [
                entry.id,
                entry.code_number,
                entry.title,
                entry.category.value,
                entry.applicability_conditions,
                entry.superseded_or_transition_note or "",
                " ".join(entry.amendments),
                " ".join(c.clause_ref + " " + c.title + " " + (c.formula_summary or "") for c in entry.clauses),
            ]
        ).lower()
        tokens = [t for t in q.split() if t]
        if all(tok in haystack for tok in tokens):
            results.append(entry)
    return results


def build_reference_tables_response() -> ReferenceTablesResponse:
    """Return all verified BIS lookup tables exposed by the registry."""
    return ReferenceTablesResponse(
        is456_tau_c_max_mpa=IS456_TAU_C_MAX_MPA,
        is456_tau_c_table_19={
            "pt_percent_breakpoints": list(IS456_TAU_C_PT_BREAKPOINTS),
            "values_mpa": {k: list(v) for k, v in IS456_TAU_C_VALUES_MPA.items()},
        },
        is456_load_combinations_table_18=IS456_LOAD_COMBINATIONS_TABLE_18,
        is875_part1_unit_weights_kn_m3=IS875_PART1_UNIT_WEIGHTS_KN_M3,
        is875_part2_commercial_imposed_loads_kn_m2=IS875_PART2_COMMERCIAL_IMPOSED_LOADS,
        is1893_zone_factors_table_3=IS1893_ZONE_FACTORS_TABLE_3,
        is1893_importance_factors_table_8=IS1893_IMPORTANCE_FACTORS_TABLE_8,
        is1893_response_reduction_table_9=IS1893_RESPONSE_REDUCTION_TABLE_9,
        disclaimer=BIS_COPYRIGHT_NOTICE,
    )
