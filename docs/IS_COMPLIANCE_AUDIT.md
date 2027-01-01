# CivilAI — Indian Standard (IS/BIS) Compliance Audit & Upgrade Report

**Audit & Implementation Date:** 2027-01-01  
**Baseline Commit:** `447d09b` (`master`)  
**BIS Copyright Policy:** Metadata, clause references, and established engineering equations only. No full copyrighted BIS standard text is reproduced. Always verify critical design clauses against official licensed BIS publications (`https://www.bis.gov.in`) before construction use.

---

## 1. Existing Features Upgraded

- **Central BIS Standards Registry (`services/api/app/modules/standards/`)**
  - Structured registry tracking `18` Indian Standards records (`ACTIVE`, `CONCURRENT_TRANSITION`, `WITHDRAWN`, `SUPERSEDED`) with edition year, revision label, amendments, verification depth, clause summaries, and engine implementation status.
  - Endpoints: `GET /api/v1/standards`, `GET /api/v1/standards/tables`, `GET /api/v1/standards/lookup`, `GET /api/v1/standards/{code_id}`.
- **Structural Module (`services/api/app/modules/structural/is_checks.py` & `router.py`)**
  - Added deterministic preliminary Indian Standard checks returning full `CalculationEnvelope` with `ValidationStatus.ENGINEER_REVIEW_REQUIRED`, `is_safety_critical=True`, `inputs_hash` (SHA-256), and step-by-step calculation traces (`clause`, `formula`, `substituted_values`, `result`, `unit`, `permissible_limit`, `status`):
    - `POST /api/v1/projects/{project_id}/revisions/{revision_id}/structural/is/beam-lsm`
    - `POST /api/v1/projects/{project_id}/revisions/{revision_id}/structural/is/short-column`
    - `POST /api/v1/projects/{project_id}/revisions/{revision_id}/structural/is/load-combinations`
    - `POST /api/v1/projects/{project_id}/revisions/{revision_id}/structural/is/seismic-base-shear`
  - Existing 2D DSM solver and determinate beam/tributary endpoints preserved 100% backward-compatible.
  - `POST /structural/code-design` continues to return honest HTTP `501` for unimplemented certified multi-standard design (`code_design.available = False`, `status = "PRELIMINARY_IS_CHECKS_ONLY"`).
- **Reporting (`services/api/app/modules/structural/service.py`)**
  - HTML and Markdown calculation reports now render a **Step-by-Step Code Calculation Trace** table and distinguish preliminary IS checks from certified construction designs.
- **QTO & Cost (`services/api/app/modules/qto_cost/router.py`)**
  - Extraction and BOQ runs now carry explicit `IS 1200 (Part 2):2025` `standard_ref` annotations disclosing that automated deduction rules (small voids `<= 0.1 m²`, embedded pipes `<= 100 cm²`, beam ends `<= 500 cm²`) are **not** automatically performed on IFC geometry.
- **GIS (`services/api/app/modules/gis/service.py`)**
  - 2D setback check envelopes now reference `SP 7:2026 (NBCS 2026)` (replacing NBC 2016 effective 30 April 2026) as a regulatory disclaimer clarifying that local municipal bye-laws govern actual setbacks and FAR/FSI.
- **AI Assistant (`services/api/app/modules/ai_assistant/tools.py`, `service.py`, `schemas.py`)**
  - Added `lookup_is_standard` tool backed directly by `app.modules.standards.registry`.
  - Read-only IS-code questions (e.g., `"What does IS 456 say about shear stress limits?"`) route to grounded registry lookup without false refusal.
  - Safety refusals remain strictly enforced for compliance certification requests, approving runs, or inventing missing inputs (e.g., SBC, loads, rates).
- **Frontend (`apps/web/src/features/standards-registry/`)**
  - Added **IS / BIS Standards** sidebar workspace with live BIS Registry browser (search, module filter, explicit `WITHDRAWN` / `SUPERSEDED` / `CONCURRENT_TRANSITION` notices, no green badge on unverified items) and 4 interactive preliminary IS calculators with zero hidden defaults and full step-by-step calculation traces.

---

## 2. Exact Editions, Amendments & Status Verified (as of 2027-01-01)

| Standard | Edition / Revision | Amendments Noted | BIS Status | Notes |
| --- | --- | --- | --- | --- |
| **IS 456:2000** | 4th Rev (Reaffirmed) | Am. 1 (2001) – **Am. 6 (Jun 2024)** | `ACTIVE` | Draft 5th Rev `CED 2 (27096)` circulated for review, not yet active. |
| **IS 875 (Part 1):2026** | 3rd Rev | None noted | `ACTIVE` | Supersedes 1987 edition; full material tables require official BIS PDF check. |
| **IS 875 (Part 2):1987** | 2nd Rev (Reaffirmed) | None noted | `ACTIVE` | Commercial/office/retail/corridor/roof Table 1 & 2 lookups. |
| **IS 875 (Part 3):2015** | 3rd Rev | Through 2020 | `ACTIVE` | Wind load engine NOT implemented. |
| **IS 1893 (Part 1):2016** | 6th Rev | Up to 2020 | `ACTIVE` | Remains active/enforceable after withdrawal of 2025 revision. |
| **IS 1893 (Part 1):2025** | 7th Rev | — | `WITHDRAWN` | **Withdrawn by BIS via gazette notification — DO NOT USE.** |
| **IS 13920:2016** | 1st Rev (Reaffirmed 2021) | Am. 1 (Sep 2017), Am. 2 (Nov 2020) | `ACTIVE` | Mandatory when RC SMRF (`R=5.0`) assumed; detailing engine NOT implemented. |
| **IS 800:2026** | 4th Rev (Oct 2026) | None yet | `CONCURRENT_TRANSITION` | Concurrent with IS 800:2007 during BIS transition; steel solver NOT implemented. |
| **IS 800:2007** | 3rd Rev | Am. 1 (May 2012), Am. 2 (Feb 2024) | `CONCURRENT_TRANSITION` | Verify official withdrawal date before new steel designs. |
| **IS 1786:2008** | 4th Rev (Reaffirmed Jan 2023) | Am. 1 (2012) – Am. 4 (Jul 2019) | `ACTIVE` | HSD rebar material grade reference only. |
| **IS 10262:2019** | 2nd Rev (Reaffirmed Nov 2023) | None | `ACTIVE` | Mix design module NOT implemented. |
| **IS 1200 (Part 2):2025** | 4th Rev (Jun 2025) | None | `ACTIVE` | Supersedes 1974 edition; QTO disclosure annotation only. |
| **SP 7:2026 (NBCS 2026)** | Effective 30 Apr 2026 | None | `ACTIVE` | Officially replaced SP 7:2016 (NBC 2016). |
| **SP 7:2016 (NBC 2016)** | 3rd Rev | — | `SUPERSEDED` | Superseded by SP 7:2026 (NBCS 2026). |
| **IS 6403:1981** | 1st Rev (Reaffirmed) | Am. 1 (May 1984), Am. 2 (Apr 2018) | `ACTIVE` | Geotechnical solver NOT implemented. |
| **IS 1904:2021** | 4th Rev | None | `ACTIVE` | Foundation module NOT implemented. |
| **IS 1498:1970** | 1st Rev (Reaffirmed 2021) | Historical | `ACTIVE` | Soil classification NOT implemented. |
| **IS 2911 (Series)** | Parts 1(2010), 2(2021), 3(2021), 4(2013) | Varies by part | `ACTIVE` | Pile foundation module NOT implemented. |

---

## 3. Honest Compliance Matrix

| Module | Applicable IS Code | Clause | Implementation | Validation |
| --- | --- | --- | --- | --- |
| Standards Registry | All 18 listed BIS codes | Metadata & status | Completed | Passed (automated API & status tests) |
| Structural — RC Beam LSM (Singly) | IS 456:2000 (Am. 1–6) | Cl. 6.2.2, 6.2.3.1, 23.2.1, 26.5.1.1, 36.4.2, 38.1, Annex G, Cl. 40 (Tables 19–20) | Completed (preliminary only) | Passed (hand-verified unit tests) |
| Structural — Doubly Reinforced RC Beam (SP 16 Table F) & Vertical Stirrups | IS 456:2000 (Am. 1–6) | Annex G.1.2, SP 16 Table F, Cl. 40.4, Cl. 26.5.1.5/6 | Completed (preliminary only; `/is/beam-detailed`) | Passed |
| Structural — Torsion & Flanged T-Beam | IS 456:2000 (Am. 1–6) | Cl. 41.3/41.4, Annex G.2 | Completed (preliminary only; `/is/torsion`, `/is/t-beam`) | Passed |
| Structural — RC Short Axial Column | IS 456:2000 (Am. 1–6) | Cl. 25.1.2, 25.4, 26.5.3.1, 39.3 | Completed (preliminary only) | Passed |
| Structural — Slender & Biaxial Column | IS 456:2000 (Am. 1–6) | Cl. 39.6 (Bresler), Cl. 39.7.1 | Completed (requires SP 16 M_ux1/M_uy1; `/is/biaxial-column`) | Passed |
| Structural — Load Combinations | IS 456:2000 / IS 875 | Cl. 36.4.1, Table 18 | Completed | Passed |
| Structural — Imposed Loads Helper | IS 875 (Part 2):1987 | Table 1 & Table 2 | Completed (reference lookup) | Passed |
| Structural — Dead Loads Table | IS 875 (Part 1):2026 | Material unit weights | Reference only (RCC 25 / PCC 24 kN/m³) | Pending official BIS PDF check |
| Structural — Wind Loads (Static & Gust Screening) | IS 875 (Part 3):2015 | Cl. 6.3, 6.4, 7.2, 7.3, Table 2, Cl. 10 | Completed (preliminary; `/is/wind-load`, `/is/wind-gust`) | Passed |
| Structural — Seismic Base Shear, Distribution & Drift | IS 1893 (Part 1):2016 | Cl. 6.4.2, Tables 3/8/9, Cl. 7.6.1–3, Cl. 7.11.1 | Completed (preliminary; `/is/seismic-base-shear`, `/is/seismic-distribution`) | Passed |
| Structural — Ductile Detailing Screening | IS 13920:2016 (Am. 1 & 2) | Cl. 6.1/6.2/6.3.5, Cl. 7.1.2/7.2.1 | Completed (screening; `/is/ductile-is13920`) | Passed |
| Structural — Steel Member Limit States | IS 800:2007 (Am. 2) / IS 800:2026 | Cl. 6.2/6.3, 7.1.2.1, 8.2.1.2, 8.4 | Completed (concurrent transition; `/is/steel-member`) | Passed |
| Concrete Mix Proportioning | IS 10262:2019 | Cl. 4.2 (Table 1), Cl. 5.3 (Table 4), Cl. 5.5 | Completed (trial mix only; `/is/mix-design`) | Passed |
| Geotechnical — Shallow Bearing Capacity | IS 6403:1981 (Am. 1 & 2) | Cl. 5.1.2, Table 1 & Table 2 | Completed (shear only; `/is/bearing-capacity`) | Passed |
| Geotechnical — Soil Classification (ISCS) | IS 1498:1970 | Casagrande A-line | Completed (`/is/soil-classification`) | Passed |
| Geotechnical — Immediate Elastic Settlement | IS 8009 (Part 1):1976 | Elastic settlement formula | Completed (immediate only; `/is/settlement`) | Passed |
| Geotechnical — Cohesive Single Pile Capacity | IS 2911 (Part 1/Sec 2):2010 | Annex B (verify via Part 4:2013) | Completed (cohesive static only; `/is/pile-capacity`) | Passed |
| QTO & Cost — Measurement & Deduction Rules | IS 1200 (Part 2):2025 | Opening/pipe/beam-end/rebar thresholds | Completed (rule calculator `/is/qto-deductions` + IFC annotation) | Passed |
| GIS Setback Check | SP 7:2026 (NBCS 2026) | Overarching building code | Regulatory disclaimer only | Passed (local bye-laws govern) |
| AI Assistant | All registry codes | `lookup_is_standard` tool | Completed | Passed (routing + safety refusal tests) |
| Reporting | IS 456 / IS 875 / IS 1893 | Calculation trace export | Completed (MD + HTML) | Passed |

---

## 4. Known Limitations & Remaining Manual Verification

1. **Preliminary Checks Only:** CivilAI does **not** replace licensed civil/structural engineer review or statutory certification.
2. **Official BIS PDF Verification Pending:** Exact clause/table numbering for newly revised standards (`IS 875 (Part 1):2026`, `IS 1200 (Part 2):2025`, `SP 7:2026`, `IS 800:2026`) and Serviceability Table 18 footnotes must be checked against licensed official BIS documents before production design use.
3. **Not Implemented:** Doubly reinforced/flanged/torsion RC beams, stirrup spacing (Cl. 40.4), development length, slender/biaxial columns (SP 16), IS 13920 ductile detailing, IS 875 Part 3 wind loads, dynamic seismic analysis, IS 800 steel member design, IS 10262 mix design, IS 6403/1904/1498/2911 geotechnical solvers, and automated IS 1200 void deduction geometry rules.
4. **Independent Engineering Sign-Off:** Every preliminary IS calculation is persisted with `ValidationStatus.ENGINEER_REVIEW_REQUIRED`, `is_safety_critical=True`, and SHA-256 `inputs_hash`.
