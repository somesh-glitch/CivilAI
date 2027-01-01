# CivilAI — User Guide (Non-Specialist Walkthrough)

Welcome to **CivilAI**. This guide walks through the commercial-building pilot workflow step-by-step without assuming civil engineering expertise.

> [!IMPORTANT]
> Always read the status badges on every screen:
> - **`Working`** — Verified real backend + database + UI functionality.
> - **`Prototype`** — Working foundation with explicit scope limits (for example, 2D structural frames only).
> - **`Unavailable`** — External worker or dataset is not configured (returns honest errors, never fake data).
> - **`DEMONSTRATION DATA` / `SYNTHETIC DEMO`** — Sample data only; **never** use for real construction or permitting.

---

## 1. Sign In or Create an Account
1. Open `http://localhost:5173`.
2. Click **Create Account**. Choose a **Platform Role**:
   - **Project Owner (`OWNER`)** — creates projects, runs workflows, views dashboards & reports. *Cannot* approve safety-critical engineering calculations.
   - **Civil / Structural Engineer (`ENGINEER`)** — can review and approve/reject safety-critical calculations.
   - **BIM / GIS Coordinator (`COORDINATOR`)**, **Cost Estimator (`ESTIMATOR`)**, or **Read-Only Viewer (`VIEWER`)**.
3. Use a standard email domain (reserved domains like `.local` or `.test` are rejected by `email-validator`).

## 2. Create a Commercial Building Project
1. Click **New Project** in the sidebar.
2. Enter an uppercase **Project Code** (e.g., `CIV-COM-0001`), **Project Name**, and **Building Type**.
3. Optionally enter your **Design Code Reference**, **Projected CRS EPSG**, and **ISO Currency** (CivilAI never silently invents these).
4. Check **Mark as synthetic demo project** whenever experimenting with sample files from `samples/`.
5. Submit **Create Project**. PostgreSQL creates both the project and its initial **`Rev 1`** baseline.

## 3. Generate or Upload a BIM Model & View It in 3D
1. Open **BIM Generation & 3D Viewer** from the sidebar.
2. **Option A — Generate Concept:** Open **Generate Concept**, enter every explicit dimension (or copy values from [`samples/demo_commercial_building_inputs.json`](../samples/demo_commercial_building_inputs.json)), and click **Generate Conceptual IFC4**.
   - Note: Grid spacing must divide the footprint width/length cleanly into whole bays.
   - CivilAI automatically re-opens and validates the exported IFC4 with `IfcOpenShell` before saving.
3. **Option B — Upload `.ifc`:** Upload an existing IFC4/IFC2x3 file (such as `samples/demo_commercial_building.ifc`).
4. Open the **3D Viewer** tab:
   - Rotate (left-drag), zoom (scroll), pan (right-drag), or click **Reset View**.
   - Open **Visibility** to toggle Columns/Beams/Slabs, individual **Storeys**, **See-through Slabs**, or the **Structural Grid**.
   - Click any column, beam, or slab to open its **Element Dossier** (`element_id`, `IFC GlobalId`, storey, quantities, provenance).
5. Click **Export IFC** to download the real `.ifc` binary.

## 4. Import Site Data (GIS & Site Intelligence)
1. Open **GIS & Site Intelligence**.
2. Open **Import Boundary** and upload a `.geojson`, `.gpkg`, zipped Shapefile (`.zip`), `.kml`, or `.fgb` (or paste `samples/demo_site_parcel_utm43n.geojson`).
3. Confirm an explicit **projected metric CRS** (e.g., `EPSG:32643`) for area/setback calculations — CivilAI refuses metric measurements on geographic degrees (`EPSG:4326`).
4. Terrain, flood, and geotechnical analyses are explicitly marked **`UNAVAILABLE`**.

## 5. Extract Quantities & Build an Indicative Cost Estimate
1. Open **Quantity Take-Off & Cost** → **Extract Quantities**. Review extracted counts, concrete volumes, and floor areas (with source tags: `IFC_QTO_PSET` vs `GEOMETRY_DERIVED`).
2. Open **Versioned Rate Database** → create a rate catalog with explicit **Currency**, **Rate Source**, **Effective Date**, and your own unit rates (never guessed market rates).
   - Sample synthetic rates are available in `samples/demo_cost_rates_usd.json`.
3. Open **Cost Estimate & BOQ Report** → run **Calculate Indicative Estimate**.
   - Items without matching rates are flagged **`UNPRICED`** (never silently `$0`).
   - Download **PDF**, **XLSX**, **CSV**, or **JSON** reports.

## 6. Construction Scheduling & 4D BIM
1. Open **Construction Scheduling & 4D**.
2. Create a schedule manually or click **Load Demo Commercial Sequence** (clearly marked `DEMONSTRATION DATA` / `UNAPPROVED DRAFT`).
3. Validate logic (`NetworkX` catches circular dependencies and `Pandas` flags missing durations/unlinked tasks), run **CPM**, optionally run **OR-Tools CP-SAT** resource leveling, and inspect the interactive **Gantt chart**.
4. Direct Oracle Primavera P6 `.xer` export is **not** supported or tested; `.csv`/`.xlsx` and an untested `.xml` draft are provided for review.

## 7. Structural Analysis (2D Prototype Only)
1. Open **Structural Analysis & Design**.
2. Follow the 5 stages: **Model Prep** (or opt-in demo from `samples/demo_structural_frame_2d.json`) → **Input Validation** → **NumPy/SciPy 2D DSM Analysis** → **Results & Report** (Deformed/Shear/Moment diagrams + HTML/MD/JSON downloads) → **Engineering Review & Approval** (`ENGINEER` role only).
3. `OpenSeesPy` 3D FEA and design code capacity checks (`IS`/`ACI`/`AISC`/`Eurocode`) are **not implemented** (`501`).

## 8. Track Changes Across Revisions (Coordination)
1. When you create `Rev 2` and upload a modified IFC4 file (preserving `GlobalId`s), CivilAI **automatically**:
   - Keeps the exact same **`element_id`** for unchanged/modified elements.
   - Logs **element change history** (`ADDED` / `MODIFIED` / `REMOVED`, geometry vs property changes).
   - Marks affected **QTO snapshots**, **Cost estimates**, **Structural runs**, and **Schedule links** as **`STALE_SUPERSEDED` / `REVIEW_REQUIRED` / `ORPHANED_4D_LINK`**.
   - **Never silently recalculates or approves anything.** Historical results and approvals stay attached to their original revision.
2. Open **Cross-Module Coordination** to review **Affected Modules**, **Changed Elements**, **Element Traceability Dossier**, **Notifications** (acknowledge without approving), and **Issues & RFIs**.

## 9. Use the AI Engineering Assistant
1. Open **AI Engineering Assistant**.
2. Without a Gemini API key in `.env`, the assistant runs honestly in **`LOCAL_DEMONSTRATION_MODE`**.
3. It can invoke real backend tools (project info, BIM IFC4, QTO, 2D beam/tributary checks, calc status) and **refuses** requests to invent missing engineering inputs, certify code compliance, or approve safety-critical calculations.

## 10. Export Reports
1. Open **Reporting & Document Export**.
2. Choose any of the **10 report types** and **5 formats** (`PDF`, `XLSX`, `CSV`, `JSON`, `HTML`).
3. Click **Generate & Download Report** or **Save Snapshot Only**. Demo data exports automatically carry `DEMONSTRATION DATA` watermarks, and unapproved safety-critical items carry prominent warning banners.
