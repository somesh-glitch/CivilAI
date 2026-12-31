# CivilAI — Engineering Calculation Policy

**Document Version:** 0.1.0-draft  
**Authority:** Mandatory Across All Modules, Agents, UI Components, AI Assistant, and Reports

> [!CAUTION]
> **CivilAI is decision-support and engineering workflow software — it is NOT a licensed professional engineer.**  
> No calculation produced by CivilAI may be used for construction, permitting, fabrication, procurement sign-off, or life-safety decisions without independent review and approval by a qualified, licensed civil/structural engineer in the applicable jurisdiction.

---

## 1. Non-Negotiable Core Rules

1. **Never Invent Engineering Inputs.**  
   Missing parameters (loads, soil bearing capacity, seismic zone, wind speed, concrete/steel grades, cover, rebar, boundary conditions, unit cost rates, setbacks, CRS) MUST halt execution with `MISSING_REQUIRED_INPUTS` and prompt the user/engineer. Defaults may exist **only** for pure software settings (e.g., pagination limit), never for engineering inputs.

2. **Never Invent Structural or Engineering Results.**  
   Unimplemented solvers (`OpenSeesPy` FEA, code-compliant RC/steel/foundation design, photogrammetry reconstruction, external hazard lookups) MUST return `501 NOT_IMPLEMENTED` / `INTEGRATION_NOT_CONFIGURED`. Mock, random, hardcoded, or LLM-generated numbers are strictly prohibited.

3. **Never Present Placeholder or Demo Values as Verified Outputs.**  
   Any synthetic demonstration file created for onboarding/testing MUST set `is_synthetic_demo = true`, `data_origin = SYNTHETIC_DEMO`, and trigger permanent visible UI/PDF watermarks.

4. **Mandatory Transparency Envelope.**  
   Every stored or displayed engineering result MUST carry:
   - `inputs`: exact values, units, source (`USER_MANUAL_INPUT`, `USER_UPLOAD`, `IFC_QTO_PSET`, etc.), and `verified_by_user` flag.
   - `outputs`: exact values, units, and concise formula/method reference.
   - `method_name`, `method_version`, and `software_engine` (package + version).
   - `standard_ref`: exact code clause if claiming code alignment, otherwise `null`.
   - `assumptions` and `limitations`: explicit plain-English statements understandable to a non-specialist project owner.
   - `warnings`: structured list of edge cases, unit conversions, geometry repairs, or missing checks.
   - `inputs_hash`: SHA-256 hash tying outputs cryptographically to exact inputs and `revision_id`.
   - `validation_status`: explicit lifecycle state.

5. **Unit Discipline via `Pint`.**  
   - Every physical number entering a calculation backend MUST carry an explicit unit string.
   - Backend validates physical dimensionality using `Pint` before computing (e.g., `kN/m` is valid for distributed line load; `kN` or `m` is rejected with HTTP `400`).
   - Internal computations normalize to documented SI units (`m`, `m^2`, `m^3`, `kN`, `kPa`, `MPa`, `kg`, `s`).
   - Displayed outputs preserve explicit units alongside values — never bare numbers.

6. **Coordinate Reference System (CRS) Discipline.**  
   - Never compute area, perimeter, length, setback, or clearance directly on geographic degrees (`EPSG:4326`).
   - Always project via `PyProj` to an explicit, user-confirmed metric CRS suitable for the site before measuring.

---

## 2. Validation Status State Machine

```mermaid
stateDiagram-v2
    [*] --> NOT_RUN
    NOT_RUN --> VERIFICATION_FAILED : schema / unit / equilibrium check fails
    NOT_RUN --> DRAFT_COMPUTED : non-safety-critical deterministic run succeeds
    NOT_RUN --> ENGINEER_REVIEW_REQUIRED : safety-critical deterministic run succeeds
    DRAFT_COMPUTED --> ENGINEER_REVIEW_REQUIRED : escalated for review
    ENGINEER_REVIEW_REQUIRED --> APPROVED_BY_ENGINEER : ENGINEER role approves matching inputs_hash
    ENGINEER_REVIEW_REQUIRED --> REJECTED_BY_ENGINEER : ENGINEER role rejects with rationale
    DRAFT_COMPUTED --> STALE_SUPERSEDED : upstream revision / input changed
    ENGINEER_REVIEW_REQUIRED --> STALE_SUPERSEDED : upstream revision / input changed
    APPROVED_BY_ENGINEER --> STALE_SUPERSEDED : upstream revision / input changed
    STALE_SUPERSEDED --> [*] : immutable history (re-run required)
    REJECTED_BY_ENGINEER --> [*] : immutable history (revise & re-run)
```

### Transition Authorization Matrix
| Transition | Allowed Actors | Required Checks |
| :--- | :--- | :--- |
| `NOT_RUN → VERIFICATION_FAILED` | System | Failed unit, range, polygon, DAG cycle, or equilibrium check |
| `NOT_RUN → DRAFT_COMPUTED` | System | Non-safety-critical (`is_safety_critical = false`) deterministic run passed |
| `NOT_RUN → ENGINEER_REVIEW_REQUIRED` | System | Safety-critical (`is_safety_critical = true`) deterministic run passed |
| `ENGINEER_REVIEW_REQUIRED → APPROVED_BY_ENGINEER` | **`ENGINEER` role only** | Non-empty `rationale`, `reviewed_inputs_hash == inputs_hash`, not stale |
| `ENGINEER_REVIEW_REQUIRED → REJECTED_BY_ENGINEER` | **`ENGINEER` role only** | Non-empty `rationale`, `reviewed_inputs_hash == inputs_hash` |
| `ANY → STALE_SUPERSEDED` | System (`coordination`) | Upstream `revision_id` / element / input mutated |

**AI agents, `OWNER`, `COORDINATOR`, `ESTIMATOR`, and `VIEWER` roles can NEVER transition a safety-critical record to `APPROVED_BY_ENGINEER`.**

---

## 3. Classification of Safety-Critical Calculations

The following modules/methods MUST set `is_safety_critical = true`:
- All **structural** calculations (gravity load paths, equilibrium, beam/column/slab/wall checks, deflections, future `OpenSeesPy` FEA, seismic/wind/foundation design).
- **Geotechnical** bearing, settlement, slope stability, or excavation checks (future).
- **GIS setback / zoning / flood-zone compliance** checks affecting legal site envelope.
- **Fire/life-safety egress** checks (future).

Non-safety-critical (still require envelope transparency & `DRAFT_COMPUTED` status, may optionally be reviewed):
- QTO geometry extractions (`IFC_QTO_PSET` vs `GEOMETRY_DERIVED` flagged explicitly).
- Cost estimate arithmetic (must flag `UNPRICED` items explicitly).
- CPM / OR-Tools construction schedule arithmetic.
- AABB bounding-box overlap candidate screening.

---

## 4. Verification Requirements Before Enabling Any Solver

Before any new calculation method is merged and exposed as `MVP-REAL`:
1. **Closed-Form / Independent Benchmark Tests:** Automated `pytest` tests comparing outputs against independently verified textbook equations or published benchmark problems within explicit numerical tolerances (e.g., `<= 0.1%` for linear statics).
2. **Equilibrium / Conservation Sanity Checks:** E.g., sum of vertical reactions equals total applied vertical load (`ΣFy = 0`), sum of moments equals zero (`ΣM = 0`), sum of BOQ lines equals reported total, CPM critical path float equals `0`.
3. **Edge-Case & Negative Tests:** Zero/negative spans, zero durations, cyclic schedules, invalid/self-intersecting polygons, mismatched units, missing required fields.
4. **Honest Documentation:** Method docstring + UI panel state exact theory used (e.g., Euler-Bernoulli 1D vs Timoshenko), exclusions (e.g., self-weight, P-Delta, cracking, shear deformation), and applicable jurisdiction/code status.
5. **External Integration Gate:** External libraries (especially `OpenSeesPy`, photogrammetry pipelines, LLM providers) must pass an end-to-end smoke + benchmark test in the target environment before the UI or docs claim the integration works.

---

## 5. Rules for Explaining Results to a Non-Specialist Project Owner

Because the project owner is not a civil engineering specialist:
- Every calculation card in the UI and PDF report includes a **plain-English summary**: *"What this checks"*, *"What this does NOT check"*, and *"Next required human step"*.
- Red/Amber/Green indicators are ALWAYS paired with explicit text badges (`ENGINEER REVIEW REQUIRED`, `STALE — RE-RUN NEEDED`, `UNPRICED ITEMS`, `APPROVED BY ENGINEER`, `DEMO DATA`).
- Warnings never auto-collapse behind info icons when they affect safety, cost completeness, or validity.
