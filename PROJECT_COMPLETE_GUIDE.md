# OptiCam-Retail (`OptiCam Studio`) — Complete Project Breakdown & Guide

> **How to use this document:** This guide explains **every single part of OptiCam-Retail** from the ground up — what problem it solves, how the optical math works, how the camera optimizer thinks, how the 2.5D editor and 3D simulator run at smooth frame rates, what every folder and file does, and how to run, test, and extend the system. You do **not** need prior context to understand the entire codebase after reading this guide.
>
> *(Looking for concise quick-start instructions or detailed JSON authoring rules? See [README.md](README.md), [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md), [GLOSSARY.md](GLOSSARY.md), and [PRESET_JSON_SPEC.md](PRESET_JSON_SPEC.md).)*

---

## Table of Contents
1. [The Big Picture: What OptiCam-Retail Is & Why It Matters](#1-the-big-picture-what-opticam-retail-is--why-it-matters)
2. [Core Concepts Explained Simply](#2-core-concepts-explained-simply)
3. [System Architecture & End-to-End Data Flow](#3-system-architecture--end-to-end-data-flow)
4. [Data Model, Coordinate System & Validation Limits](#4-data-model-coordinate-system--validation-limits)
5. [Optical Physics, CRAVED Risk & Dual-Height Scoring (`v2`)](#5-optical-physics-craved-risk--dual-height-scoring-v2)
6. [Camera Optimization Engine (`kpi_hybrid` & Min-K)](#6-camera-optimization-engine-kpi_hybrid--min-k)
7. [Interactive Studio Workflow (`Mặt bằng` → `Kết quả`)](#7-interactive-studio-workflow-mặt-bằng--kết-quả)
8. [2.5D & 3D Rendering Engines and Performance Architecture](#8-25d--3d-rendering-engines-and-performance-architecture)
9. [Blueprint & Multi-Photo Importers (`backend/importers/`)](#9-blueprint--multi-photo-importers-backendimporters)
10. [Complete File-by-File Codebase Map](#10-complete-file-by-file-codebase-map)
11. [Complete Inventory of All 34 Built-In Store Presets](#11-complete-inventory-of-all-34-built-in-store-presets)
12. [Scientific Validation & Benchmark Highlights (`v1`–`v2`)](#12-scientific-validation--benchmark-highlights-v1v2)
13. [Quick Start, REST API Summary & Testing Commands](#13-quick-start-rest-api-summary--testing-commands)

---

## 1. The Big Picture: What OptiCam-Retail Is & Why It Matters

In real retail stores (mini-marts, pharmacies, convenience stores, supermarkets, and hypermarkets), installers usually place CCTV cameras by intuition — sticking one in each ceiling corner and hoping for the best. That leads to three common failures:
1. **Wasted budget or wrong lens aim:** Corner cameras cover empty walkways well while missing high-value merchandise aisles or cash registers.
2. **Shelves block lower visibility ("Head-Only" blind spots):** A wall camera mounted at `2.4 m` may clearly see a shopper's face (`1.6 m` above the floor) *over* a `1.5 m` gondola shelf, while the shelf completely blocks the view of the shopper's **hands (`1.0 m`)** pocketing small items (`cosmetics`, `alcohol`, `razors`) below shelf height.
3. **Low resolution far away:** A camera can technically "see" across a `15 m` store, yet produce too few pixels per meter (`PPM`) to identify a face (`< 250 PPM`) or even recognize what item someone picked up (`< 125 PPM`).

**OptiCam-Retail** solves all three problems in one interactive workspace:
- You design or load a floor plan (`28 m²` mini-marts up to `10,000 m²` multi-department hypermarkets and **2–5 floor** buildings) in **2.5D** and **3D**.
- You assign real retail risks (`POS` registers, doors, **16 CRAVED product categories** stacked across shelf heights, or custom painted priority zones).
- The optimizer automatically searches thousands of valid wall, ceiling, and aisle camera poses — either for a fixed budget `K` (`1–100+`, up to `999`) or to find the **minimum number of cameras** needed (`Min-K`) — while checking **both `1.6 m` faces and `1.0 m` hands** against 3D shelves, walls, columns, and ceilings.
- You immediately inspect results via live **IEC 62676-4 DORI heatmaps**, **amber diagonal blind-spot hatches**, **first-person 3D Walk / Freecam / Camera POV** with animated `.glb` shoppers/cashiers, before-vs-after KPI scorecards, and an exportable **Technical Camera Installation Schedule (CSV / XLSX / JSON)**.

---

## 2. Core Concepts Explained Simply

| Concept | Plain-English Explanation | How OptiCam Uses It |
|---|---|---|
| **PPM (Pixels Per Meter)** | How many horizontal camera pixels hit `1 meter` of a target at distance $r$. Higher PPM = sharper video. | Formula: $\text{PPM} = \frac{\text{res}}{2\,r \tan(\text{fov}/2)}$. A 4 MP camera (`2560 px`, `85°`) delivers `279.4 PPM` at `5 m`. |
| **IEC 62676-4 DORI** | International CCTV clarity tiers based on PPM:<br>• **Identification (`I`)**: `>= 250 PPM` (identify a face)<br>• **Recognition (`R`)**: `>= 125 PPM` (confirm a familiar person / read item handling)<br>• **Observation (`O`)**: `>= 62.5 PPM` (track movement & posture)<br>• **Detection (`D`)**: `>= 25 PPM` (notice someone is there)<br>• **Blind**: `< 25 PPM` or blocked | Mapped onto utility weights $F(p) \in \{1.00, 0.75, 0.40, 0.20, 0.00\}$ on every walkable floor grid cell and visualized as colored heatmaps in 2.5D and 3D. |
| **CRAVED Risk Weight ($W$)** | Criminology score (`C`oncealable, `R`emovable, `A`vailable, `V`aluable, `E`njoyable, `D`isposable) across **16 product categories**. Small expensive items (`Wmax ≈ 4.5–4.8`) get higher priority than bulky water packs (`1.8`). | POS counters & main storefronts default to `Wmax = 5` (Red). Each cell takes its highest priority weight $W \in [1, 5]$ over a plateau radius $r_0$ fading linearly to `1` at $R$. |
| **Color Bands (Red / Yellow / Green)** | Floor cells are grouped for human readability:<br>• **Red ($W \ge 4.0$)**: cashiers, entrances, high-CRAVED shelves<br>• **Yellow ($2.0 \le W < 4.0$)**: standard retail shelves<br>• **Green ($W < 2.0$)**: general aisles & walkways | **Compulsory KPI Targets:**<br>• **Red (`1.6 m`)**: `>= 95%` at `>= 250 PPM` (Identification)<br>• **Yellow (`1.6 m`)**: `>= 80%` at `>= 125 PPM` (Recognition)<br>• **Hand (`1.0 m`)**: `>= 80%` at `>= 62.5 PPM` on `W >= 3.0` |
| **Dual-Height (`1.6 m + 1.0 m`) & Head-Only** | Checks line-of-sight at **both** face height (`1.6 m`) and hand/reach height (`1.0 m`). If a camera sees a person's face (`>= 25 PPM`) while shelves block their hands (`< 25 PPM`), that tile is a **Head-Only blind spot**. | Shown as **amber diagonal stripes** on the 2.5D DORI heatmap and minimized during optimization using graded 4-tier partial credit (`0.65 / 0.65` face retention, `λ_Hand = 0.85`, `λ_HO = 0.35`). |
| **3D Ray-AABB Occlusion** | An **AABB** (*Axis-Aligned Bounding Box*, or rotated rectangle box) represents a 3D shelf/cooler/wall of height `elev`. A ray from camera to floor point is blocked if it crosses the fixture below its top height `elev`. | Ensures wall cameras (`2.4–3.0 m`) can see over `1.1 m` POS counters or low `1.5 m` aisles while being blocked by tall `2.1 m` coolers or `2.4 m+` partitions. |
| **`kpi_hybrid` & Min-K** | **Two-stage KPI-aware Greedy + Hinge Local Search**: first locks Red Face-ID choke points, then maximizes score while penalizing any missing `%` below the Red/Yellow/Hand gates, and polishes with 1-camera swaps. | Can optimize a fixed `K` (`1–100+`) or run **`minimumCamerasForTargets`** (`Min-K`) solving `K = 1, 2, 3, ...` independently on one shared raycast cache until all 3 KPI gates pass. |
| **Technical Camera Schedule** | Actionable installer BOM showing each camera's ID, model, Wall/Ceiling mount, `(X, Y, Z)` coordinates, `Pan°`, `Tilt°`, `FOV°`, resolution, range, and DORI KPI summary. | Viewable in-app (`BomModal`, shortcut `B`) and exportable as **CSV** (frontend/backend) or formatted **XLSX** (`OptiCam_Camera_Schedule.xlsx`, backend). |

---

## 3. System Architecture & End-to-End Data Flow

OptiCam runs **two mathematically identical optimization stacks in parallel** (`0.00e+00` numerical parity verified between TypeScript and Python):
- **Primary Online Path:** React Studio (`frontend/`) prepares the layout + risk/blocked matrices (`buildZones()`) and sends `POST /api/v1/optimize` through Vite's `/api` proxy (`:3000 -> :8000`) to FastAPI (`backend/main.py` -> `greedy_optimizer.py`), with a **15-second timeout**.
- **Automatic Offline / Timeout Fallback:** If the backend is stopped or busy (`> 15 s`), `frontend/src/core/api.ts` seamlessly drops into the browser's own Web Worker (`optimizer.worker.ts` running TypeScript `Float32Array` `optimizer.ts`), keeping the UI responsive at 60fps.

```mermaid
flowchart LR
    subgraph Client["Frontend Studio (React 18 + Vite 8)"]
      UI["App.tsx (2-Step Flow: Mat bang -> Ket qua)"]
      C25["2.5D Konva Canvas (OptiCamCanvas + HoverBus + HeatmapLayer)"]
      C3D["3D Simulator (Store3D + StoreScene + GLB Models + DataTexture Shader)"]
      EVW["eval.worker.ts (Off-thread DORI & Score Evaluation)"]
      OPW["optimizer.worker.ts (Float32Array kpi_hybrid Fallback)"]
    end

    subgraph Server["Backend Microservice (FastAPI :8000)"]
      API["backend/main.py (Pydantic Validation + Routes)"]
      OPT["backend/greedy_optimizer.py (Sparse Matrix Solver)"]
      IMP["backend/importers/ (DXF/PDF/Image Blueprints + Multi-Photo 3D)"]
    end

    UI <--> C25
    UI <--> C3D
    UI -->|"buildZones + eval"| EVW
    UI -->|"POST /api/v1/optimize (15s timeout)"| API
    API --> OPT
    OPT -->|"0.00e+00 parity poses + diagnostics"| UI
    UI -.->|"Backend offline / timeout"| OPW
    OPW -->|"Identical poses + diagnostics"| UI
    UI -.->|"CAD/PDF/Photos upload"| IMP
    IMP -->|"Normalized Layout JSON"| UI
```

### Tech Stack Overview

| Layer | Technologies | Responsibilities |
|---|---|---|
| **Frontend Core** | React 18, TypeScript 5.5, Vite 8 | Two-step layout/result workflow, undo/redo history, localStorage autosave (`opticam.draft.v1`), multi-floor state (`1–10` floors), JSON/PNG/CSV export |
| **2.5D CAD Canvas** | Konva (`react-konva`) | Multi-layer blueprint drawing, DORI/risk heatmaps with Head-Only hatches, ghost fixture placement, live OBB collision checks, custom polygon wall drawing, ruler & tooltip |
| **3D Engine** | Three.js `0.170`, `@react-three/fiber`, `@react-three/postprocessing`, `n8ao` | Orbit / 1.65 m Walk / 6-DoF Freecam / Camera POV, `<= 256`-cam `DataTexture` observation depth shading, CC0 `.glb` rigged shoppers & furniture, floor-batched instanced shelves & price tags |
| **Workers & Optics** | Pure TypeScript (`Float32Array`, Web Workers) | Shared-XY dual-height DORI evaluation, spatial dispersion & adaptive swap search up to `K = 100+` (`999` UI cap) |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v1, Uvicorn, OpenPyXL | High-speed sparse matrix optimization, server-side XLSX/CSV BOM generation, project file save/load, blueprint & photo reconstruction |
| **Blueprint / CV Pipeline** | OpenCV, `ezdxf`, PyMuPDF (`fitz`), `shapely`, `RapidOCR`, optional PyTorch (`Mask2Former` + `RT-DETRv2`) | Converts DXF CAD, vector/scanned PDFs, or 1–20 store photos into editable OptiCam `Layout` JSON |
| **Validation Suite** | Vitest (`frontend`), Pytest (`backend`), SciPy/HiGHS (`paper_evaluation_2026-11-26/`) | Automated unit/integration tests + 51 exact MILP optimality proofs, 250 unseen stores, Kneedle/TOST threshold validations |

---

## 4. Data Model, Coordinate System & Validation Limits

### 4.1 Coordinate Convention (`frontend/src/types.ts` & `PRESET_JSON_SPEC.md`)
- **All sizes and coordinates are in meters (`m`).**
- **2D Top-Down Plan Origin `(0, 0)`:** North-West (top-left) corner of the bounding box `[0..widthM, 0..heightM]`:
  - `+X` goes **East (Right)**; `+Y` goes **South (Down)**.
  - Camera `pan`: `0°` = East (`+X`), `90°` = South (`+Y`), `180°` = West (`-X`), `270°` = North (`-Y`).
  - Obstacle `(x, y)` is the **top-left corner before rotation** (`w` along X, `h` along Y, vertical height `elev`, clockwise rotation `angle` in `15°` steps around center `(x + w/2, y + h/2)`).
- **3D Scene Mapping (`Three.js`):** `(x_2d, y_2d)` becomes ground plane `(x, z)`, and elevation `elev` / camera `height` maps to `+Y` (up). Multi-floor buildings stack along `+Y` with a slab gap of `0.154 m` between floors (`ceilingHeight + SLAB_GAP`).

### 4.2 Core Data Entities (`types.ts`)
- **`Layout`:** Stores `version`, `name`, dimensions (`widthM`, `heightM`, `gridM`, `pixelsPerMeter`), `ceilingHeight`, `targetHeight` (`1.6 | 1.2 | 0.9`), optional `floorPolygon`, `rooms`, `obstacles`, `cameras`, `walkways`, `people`, `riskStrokes`, `optimization` settings, plus multi-floor fields `floorCount` and `floors?: Layout[]`.
- **`RoomZone`:** Named polygon zone with `kind` (`retail`, `cashier`, `lobby`, `corridor`, `storage`, `backroom`, `office`, `restroom`, `changing_room`, `other`), `monitor: boolean` (`false` excludes backrooms/WC/offices from coverage KPIs & gradients), `riskWeight`, and `doriTarget`.
- **`Obstacle` & `ShelfTier`:** `type` is `'shelf' | 'pos' | 'entrance'`. When `type === 'shelf'`, `fixture` selects one of **19 specialized subtypes** (21 catalog entries total including `pos` and `entrance`):
  - **Display (`5`):** `gondola` (double-sided), `wall-shelf`, `endcap`, `promo-island`, `checkout-rack`.
  - **Cold / Locked (`3`):** `fridge` (plus automatic wall header on walk-in coolers matching `/8\s*door\s*cooler|walk-in/i`), `freezer`, `locked-cabinet`.
  - **Service (`7` + `pos`):** `food-counter` (including WC `Toilet` & `Bồn rửa WC` subtypes), `snack-bar`, `bakery-case`, `seating` (table/waiting bench), `chair` (chair/bar stool), `atm`, `basket-stand` (baskets or trolley cart bay).
  - **Architecture (`4` + `entrance`):** `locker`, `partition`, `column`, `stairs` (auto-connects floors & cuts upper floor slab openings). Privacy doors (WC/storage/office/staff) render solid opaque leaves with automatic overhead wall headers and low default risk (`riskWmax = 1`).
  - Merchandisable fixtures support up to `8` vertical `tiers` (`zMin–zMax`) assigned to **16 CRAVED goods IDs**.
- **`Camera`:** Stores `(x, y)`, `pan`, `tilt`, `fov`, `vfov` (16:9 default), `res` (`1920` / `2560` / `3840` or custom), `range`, `mount` (`'wall' | 'ceiling'`), `height`, `ceilingDrop`, `model`, `target`.
- **`Person`:** Stores `id`, `(x, y)`, optional `posture` (`'standing' | 'sitting'`), and optional `role` (`'shopper' | 'cashier'`) preserved cleanly by `core/io.ts`.

### 4.3 Enforced Validation Limits (`io.ts`, `main.py`, `person.ts`)

| Limit / Rule | Value | Where Enforced |
|---|---|---|
| Floor width & height (`widthM`, `heightM`) | `3–150 m` (UI & `io.ts`); `0 < x <= 150` (backend) | `PlanningSettings.tsx`, `io.ts`, `backend/main.py` |
| Grid resolution (`gridM`) | `0.1–2.0 m` (presets `0.25 / 0.5 / 1.0 m`) | `io.ts`, `PlanningSettings.tsx` |
| Max grid cells per floor | `<= 12,000` (`Math.ceil(w/gridM) * Math.ceil(h/gridM)`) | `io.ts`, `backend/main.py` |
| Max obstacles / risk strokes | `<= 1,000` obstacles · `<= 50,000` strokes | `io.ts`, `backend/main.py` |
| Max floors | `1–10` floors (`floorCount` / `floors`) | `io.ts`, `App.tsx` |
| Max people per floor | **`250`** (`MAX_PEOPLE = 250`), clearance `0.28 m` (chairs & benches seatable via `isSeatableFixture`) | `core/person.ts`, `core/io.ts`, `App.tsx` |
| Ceiling & camera bounds | `ceilingHeight` `2.4–6.0 m`; `fov` `30–140°`; `res` `640–7680 px`; `range` `1–30 m`; ceiling cams `>= 0.12 m` inside walls and away from tall obstacles | `core/camera.ts`, `core/io.ts`, `backend/main.py` |
| Camera optimization budget (`K`) | Unbounded integer `K >= 1` (`1–999` in UI) | `CameraCountOptimizer.tsx`, `optimizer.ts`, `backend/main.py` |

---

## 5. Optical Physics, CRAVED Risk & Dual-Height Scoring (`v2`)

### 5.1 Grid Zones & Risk Weights (`core/optics.ts`, `core/craved.ts`)
1. `buildZones(layout)` divides the floor into square cells of size `gridM` inside `floorPolygon`.
2. **Walkable Space Filtering:** Cells inside `monitor: false` rooms (`restroom`, `storage`, `office`, `changing_room`), solid fixture footprints, unwalkable `< 0.56 m` wall/furniture crevices, and `< 4 m²` trapped pockets are marked `solid` so cameras never waste budget aiming inside dead gaps.
3. **Priority Weight Calculation (`1.0 .. 5.0`):**
   - Each obstacle generates a plateau weight $W_{\max}$ inside radius $r_0$, decaying linearly back to `1.0` at outer radius $R$:
     - `pos` & storefront `entrance`: `(Wmax = 5, r0 = 1.0 m, R = 2.5 m)` (`atm` uses `wmax = 5`).
     - Privacy `entrance` doors (WC/Kho/Office/Staff): `(Wmax = 1, r0 = 0.4 m, R = 0.8 m)`.
     - Standard retail shelves: `(Wmax = 3, r0 = 1.0 m, R = 2.0 m)` — or automatically upgraded up to `4.8` when high-risk **CRAVED** goods (`cosmetics`, `alcohol-tobacco`, `accessories`, `pharma-otc`, `razors-personal`, `milk-formula`, etc.) are placed on any shelf tier (`analyzeObstacleCraved()`).
   - Manual priority brush strokes (`riskStrokes`, `W = 5 / 3 / 1`) override underlying obstacle weights cleanly by physical radius.

### 5.2 3D Pinhole Projection & Shared-XY Raycasting (`ppmAt` / `dualPpmAt`)
For every active camera pose $(x_c, y_c, H_c)$ with horizontal/vertical aim $(\text{pan}, \text{tilt})$ and target cell $(x, y, Z)$:
1. **3D Distance:** $r = \sqrt{\Delta x^2 + \Delta y^2 + (Z - H_c)^2}$ must lie inside $[0.03\text{ m}, \text{range}]$.
2. **Camera Frustum:** Dot products along the tilted optical axis verify $|\text{right}| \le \text{depth} \tan(\text{fov}/2)$ and $|\text{up}| \le \text{depth} \tan(\text{vfov}/2)$.
3. **Boundary & 3D Ray-AABB Occlusion:** `dualPpmAt()` runs **one** 2D line-of-sight traversal across `floorPolygon` and obstacle segments, checking **both** $Z_{\text{face}} = 1.6\text{ m}$ and $Z_{\text{hand}} = 1.0\text{ m}$ in the same XY pass (`< 5%` extra cost instead of `+100%`). A ray is blocked if the segment exits the floor polygon or enters/exits an obstacle footprint below `o.elev`.

### 5.3 Graded Dual-Height Scoring (`DUAL_HEIGHT_SCORING`, `v2`)
- **Walkway cells ($W < 3.0$):** Scored strictly by face DORI utility $F(p_{\text{face}})$.
- **Priority cells ($W \ge 3.0$):** Scored by blending `65%` face visibility with `35%` graded `1.0 m` hand visibility (symmetric `redFaceShare = 0.65`, `yellowFaceShare = 0.65`):
  $$M(p_{\text{hand}}) = \begin{cases} 1.00 & p_{\text{hand}} \ge 125\text{ PPM} \\ 0.85 & 62.5 \le p_{\text{hand}} < 125\text{ PPM} \\ 0.50 & 25.0 \le p_{\text{hand}} < 62.5\text{ PPM} \\ 0.00 & p_{\text{hand}} < 25.0\text{ PPM} \end{cases}, \qquad F_{\text{dual}} = F_{\text{face}} \cdot \big(0.65 + 0.35 \cdot M(p_{\text{hand}})\big)$$
- **Head-Only Diagnostic:** Any cell with `p_face >= 25 PPM` and `p_hand < 25 PPM` increments `headOnlyPct` and draws **amber diagonal hatch stripes** in 2.5D.

---

## 6. Camera Optimization Engine (`kpi_hybrid` & Min-K)

How does OptiCam find optimal camera placements in milliseconds without a massive brute-force explosion?

```mermaid
flowchart TD
    In["Layout + Zones + Mount Scope + Budget K"] --> Pool["Build & Cache Pose Pools (Wall / Ceiling / Aisle Anchors)"]
    Pool --> Scale{"Budget K >= 4?"}
    Scale -->|"Yes (4..100+)"| BigPool["Budget 2.4M Pose-Cells + Profile Bucketing + Checkerboard Stagger + Crowd Radius Dispersion"]
    Scale -->|"No (1..3)"| SmallPool["Budget 1.5M Pose-Cells (Fine Wall & Ceiling Grid)"]
    BigPool --> S1
    SmallPool --> S1
    S1["Stage 1 (first ~67% slots while Red < 95%): Lock Red Face-ID Choke Points"] --> S2["Stage 2: Greedy Marginal Gain + Hinges (Red >= 95%, Yellow >= 80%, Hand >= 80%, -HO)"]
    S2 --> Swap["Adaptive 1-Swap Local Search Polish (3 passes K<=20 -> 0 passes K>48)"]
    Swap --> Out["Final Camera Poses + Metrics + Min-K Check"]
```

### Key Mechanics in `optimizer.ts` & `greedy_optimizer.py`
1. **Candidate Pool Construction (`prepareCandidateGroups`):**
   - Groups camera profiles by optical similarity (`fov`, `res`, `range`) so multi-camera mixed presets don't fragment the pool when scaling up to `K = 100+`.
   - Generates **Wall anchors** (spaced along walls, pointing inward in `30°` steps), **Ceiling anchors** (on an interior grid obeying clearance rules), and **`aisleAnchors`** (placed directly along shelf corridors `0.6–2.4 m` wide when `dualHeight` is on, so ceiling/aisle cameras look straight down between shelves at `1.0 m` hands).
   - Evaluates and caches sparse float arrays (`Float32Array` in TS, `nz_dual` tuples in Python) inside a bounded candidate–cell memory budget (`1.5M` for `K < 4`, expanding to `2.4M` with `minPerPool = min(2000, max(240, 5K))` and checkerboard angle offsets for `K >= 4`).
2. **Spatial Dispersion (`K >= 4`):** Enforces a minimum pairwise spacing `crowdRadius` and applies a quadratic proximity penalty so large supermarkets (`500–10,000 m²`, `K = 20–100`) spread cameras cleanly instead of stacking duplicates in one high-weight corner.
3. **Two-Stage `kpi_hybrid` + Hinge Penalties:**
   - **Stage 1:** Until `slot >= ceil(0.67 * K)` or `Red >= 95%`, boosts poses covering uncovered Red (`W >= 4`) face-ID cells around POS & doors.
   - **Stage 2 + Swap Polish:** Balances total weighted DORI against **hinge shortfall penalties** ($\lambda_{\text{Red}} = 2.0$, $\lambda_{\text{Yel}} = 1.0$, $\lambda_{\text{Hand}} = 0.85$ toward `80%`, plus Head-Only suppression $\lambda_{\text{HO}} = 0.35$). Accepted 1-camera swaps strictly improve the KPI-augmented objective.
4. **Minimum-Camera Sizing (`minimumCamerasForTargets`):** Reuses the precomputed raycast pool to solve `K = 1, 2, 3, ...` from scratch until **all three gates pass simultaneously** (`Red >= 95%`, `Yellow >= 80%`, and `Hand >= 80%` when `dualHeight` is enabled), plus top-up probing if edge cases require extra coverage.

---

## 7. Interactive Studio Workflow (`Mặt bằng` → `Kết quả`)

1. **Step 1 — `Mặt bằng` (Floor Plan & Constraints Setup):**
   - **Onboarding & Presets:** Launches a 6-step **`SpotlightOverlay` + `TutorialModal`** (`?` button) highlighting every panel. Click **`DỰ ÁN HIỆN TẠI`** (`PresetPickerModal`) to search/filter **34 presets (`28–10,000 m²`)** grouped into `Nhỏ (≤80 m²)`, `Vừa (81–999 m²)`, and `Đại siêu thị (≥1.000 m²)` with floor badges (`N tầng`), or build custom shapes in **`CustomLayoutModal`** (`Chữ nhật`, `Chữ L`, `Vát góc`, `Hình thang`, freehand `polygon` vertex drawing, and `Xoay 90°`).
   - **Dimensions, Multi-Floor & Walls:** Set room size `3–150 m`, grid `0.1–2.0 m`, ceiling height `2.4–6.0 m`, switch/add floors (`1–10` floors), or draw custom angled partition walls (`W`).
   - **Fixtures, CRAVED Tiers & People:** Choose from **21 obstacle catalog entries** (`Tất cả`, `Kệ trưng bày`, `Tủ lạnh & Tủ khóa`, `Quầy & Dịch vụ`, `Kiến trúc & Kho`), place with ghost cursor preview (`R` rotates `15°`, **Đặt tự động** auto-places cleanly), resize via **S/M/L presets**, sliders, or 2.5D corner handles, stack product categories on **`ShelfTierFolders`**, paint manual priority zones (`W = 5 / 3 / 1`), and place up to **`250` people/floor** (including seated shoppers on chairs/benches).
   - **Camera Setup & Optimization:** Adjust default resolution/FOV/range (`BatchCameraSettings`), place manual wall/ceiling cams, pick mounts (`Tường + trần`, `Chỉ tường`, `Chỉ trần`), toggle **`Chống khuất tầm tay (1.0 m)`**, set budget `K` (`1–999`), or click **`Tối ưu phương án`** (`O`) / **`Giảm cam theo KPI`**.
2. **Step 2 — `Kết quả` (Evaluation, Comparison & Exports):**
   - Toggle **`Trước tối ưu` / `Sau tối ưu`** cleanly, inspect the **3-tile KPI Scorecard** (`Đỏ ≥ 95%`, `Vàng ≥ 80%`, `Tầm tay 1.0 m ≥ 80%`) and 4-column baseline table (`Trước tối ưu`, `Thủ công 4 góc`, `Hiện tại`, `Không trọng số`).
   - Click **`Xem vùng chưa phủ`** to jump straight to uncovered high-priority grid cells, click any camera to inspect its live **3D POV**, or open **`Bảng thông số lắp đặt` (`B`)** / **`Xuất dự án`** (JSON project bundle, `.png` snapshot, `.csv`/`.xlsx` schedule).

### Keyboard Shortcuts & Autosave
- `O`: Optimize | `W`: Toggle Wall Drawing | `G`: Toggle Grid | `A`: Toggle Wall Anchors | `C`: Add Wall Camera | `B`: Camera Schedule (`BomModal`) | `R` / `Alt+Wheel`: Rotate `15°` | `Ctrl+Z` / `Ctrl+Y`: Undo/Redo | `Delete`/`Backspace`: Delete Selected | `WASD` + `E`/`Q`: 3D Walk & Freecam movement | `Esc`: Cancel tool / Exit Lock.
- **Autosave:** Every edit automatically saves to browser `localStorage` (`opticam.draft.v1`).

---

## 8. 2.5D & 3D Rendering Engines and Performance Architecture

Large retail stores (like the `10,000 m²` hypermarket with `292` obstacles, `81` cameras, and `200` people, or 5-floor stores) stay smooth thanks to deliberate rendering optimizations across both viewports:

### 8.1 2.5D Konva Engine (`frontend/src/components/canvas/`)
- **Layered Canvas Architecture:** Separates static grid/floorplan (`BaseGridLayer` cached), `rooms`, DORI/risk map (`HeatmapLayer` cached with radial sweep reveal `rAF`), obstacles (`ObstacleNode` cached per obstacle with `FixtureArt`), cameras (`CameraNode` + `FovCone`), `PlanAnnotationsLayer` (rulers/aisle widths/walkways), and `PersonNode`.
- **Zero Re-Render Hover (`createHoverBus` in `OptiCamCanvas.tsx`):** Pointer hover state is stored outside React in an external pub-sub store (`useSyncExternalStore`) feeding **only** `HoverCanvasLayer` (enabled only in `risk` view or brush mode) and `HoverTooltipOverlay` (skipping redundant `< 3 px` moves within the same cell). Moving the mouse across the canvas never triggers React re-renders of `<Stage>` or any heavy Konva layers.
- **Bounded Overscan Buffers:** CSS-transform pan/zoom overscan buffers (`bufX`, `bufY`) are capped at `min(220, 0.25*w)` and `min(180, 0.25*h)`, cutting GPU backing-canvas pixel count across stacked Konva layers.
- **Stable Polygon Memoization & Precomputed Boundary Sub-Cells:** `CameraNode.tsx` caches pixel `floorPolygon` arrays via `polyCacheRef` so `FovCone` doesn't re-raycast on zoom; `HeatmapLayer.tsx` memoizes `cellsByPosition` and precomputes 3×3 boundary sub-cell fills (`boundarySubCells`, AABB-pruned before `distToObs`) outside `sceneFunc`.

### 8.2 3D Three.js Engine (`frontend/src/components/three/`)
- **4 Camera & Navigation Modes (`firstPersonNav.ts`):** `Tổng thể` (Orbit), `Đi bộ` (eye height `1.65 m` with smooth wall/fixture sliding + stairwell floor climbing), `Tự do` (6-DoF Freecam), and `Camera POV` (live lens preview from `Camera 01..N` with automatic roof/ceiling restoration).
- **Real-Time Observation Depth Shader (`CameraImageEffect.tsx`, `ObservationMaterials.ts`):** Builds a `10 × N` `RGBAFloatType` GPU depth atlas (`<= 256` cameras) to shade exact 3D visible surfaces (lit by DORI/priority color or crisp camera feed) vs occluded shadows in real time.
- **Animated `.glb` Characters & Furniture (`PersonGlbModel3D.tsx`, `PersonProps3D.tsx`, `StaticGlbModel3D.tsx`):**
  - Shoppers and cashiers use CC0 Quaternius rigged `.glb` meshes (`cashier.glb`, `shopper-1..3.glb`) driven by rig-agnostic quaternion poses, natural curled fingers, supinated smartphone holds, gravity-aligned baskets/bags, coffee cups, cashier scanners, plus state-machine browsing, grabbing, shoplifting-tucking, walking, or chair-sitting behaviors (falling back to lightweight procedural meshes in headless tests).
  - Cafe chairs (`chair.glb`), waiting benches (`couch.glb`), and round tables (`table-round.glb`) render via `StaticGlbModel3D.tsx` with automatic footprint/baseplate alignment.
- **3D Performance Architecture (`ShelfProducts3D.tsx`, `Fixtures3D.tsx`, `renderPool.ts`, `visibilityEngine.ts`, `StoreScene.tsx`):**
  - **Floor-Level Merchandise Batching (`FloorShelfProducts3D`):** All non-selected shelf stock on each floor (`cartons`, `bottles`, `caps`, `labels`, `accents`) merges into **5 shared instanced draw calls**, culls back-row caps/labels/accents, reuses pooled geometries (including a shared 6×7 lathe bottle) and shared materials from `renderPool.ts`, and disables `receiveShadow` on tiny sub-parts.
  - **Floor-Level Price Tag Batching & Shadow Tightening (`FloorShelfPriceTags3D`):** All non-selected shelving price tags on a floor batch into **1 shadowless `<instancedMesh>`**, while `Block`/`Cyl` skip casting shadows on thin trim strips, rails, and door handles.
  - **Per-Character `useFrame` Optimization:** `PersonGlbModel3D.tsx` caches hand/finger bone states in `handCacheRef` (skipping ~38 finger/thumb bone math unless grip changes), reuses a scratch `Euler`, and throttles bone updates to every 2nd frame for seated, selected-idle, or distant (`> 14 m`) people.
  - **LOD/Occlusion Culling & Postprocessing:** `visibilityEngine.ts` dynamically performs frustum, distance (`Tầm nhìn kệ`), and 2D wall-occluder culling with `Thấp / Vừa / Cao` quality profiles (`high.maxAisleLights = 2`); `StoreEffects` runs `<N8AO halfRes aoSamples={4} denoiseSamples={2} />` and `<Bloom levels={3} />`.

---

## 9. Blueprint & Multi-Photo Importers (`backend/importers/`)

In addition to built-in templates and manual drawing, `backend/` provides computer-vision & CAD import pipelines converting real architectural files directly into OptiCam `Layout` JSON:
- **CAD & Blueprint Converter (`blueprint.py`, `dl_models.py`, `wall_graph.py`):** Accepts **DXF** (`ezdxf`), **vector/scanned PDFs** (PyMuPDF `fitz`), or **floor-plan images** (`PNG`/`JPG`). Uses OpenCV + optional `RapidOCR` dimension text calibration + optional local PyTorch `Mask2Former` (CubiCasa5k walls) & `RT-DETRv2` (doors) models, followed by `shapely.ops.polygonize` planar wall-graph extraction and commercial room classification (`ROOM_PROFILES`). Streams live NDJSON progress over `/api/v1/import/blueprint/stream`.
- **Multi-Photo Store Reconstruction (`photos.py`):** Accepts up to `20` store photos (`<= 20 MB` each) via `/api/v1/import/photos`, routing to an optional cloud 3D/VGGT (`OPTICAM_3D_ENDPOINT`) or Gemini multi-view Vision service with an automatic CPU OpenCV fallback.

---

## 10. Complete File-by-File Codebase Map

### 10.1 Core Logic & Data (`frontend/src/`)
| File | Responsibility |
|---|---|
| [`types.ts`](frontend/src/types.ts) | All shared TypeScript interfaces (`Layout`, `RoomZone`, `Obstacle`, `Fixture`, `ShelfTier`, `Camera`, `Person`, `RiskStroke`, `Score`, `Dori`) |
| [`data/presets.ts`](frontend/src/data/presets.ts) | Imports & normalizes all **34** JSON templates from `data_samples/`; provides `withManualCams` 4-corner fallback |
| [`core/geometry.ts`](frontend/src/core/geometry.ts) | Exact rotated OBB/SAT collision checks (`satCollide`, `obsPoly`), point-to-obstacle distance (`distToObs`), snapping/clamping |
| [`core/footprint.ts`](frontend/src/core/footprint.ts) | Non-rectangular `floorPolygon` point containment (`pointInFloor`), boundary projection (`projectToSegment`), fixture fit tests |
| [`core/fixtures.ts`](frontend/src/core/fixtures.ts) | Catalog of **19 `Fixture` subtypes / 21 catalog entries** (`FIXTURE_SPECS`, `FURNITURE_CATALOG`), S/M/L presets, `isMerchandisable` |
| [`core/craved.ts`](frontend/src/core/craved.ts) | **16 CRAVED goods categories** (`GOODS_CATALOG`), 6-axis scores (`craved`), tier aggregation (`analyzeObstacleCraved`) |
| [`core/person.ts`](frontend/src/core/person.ts) | Person validation (`canPlacePerson`, `0.28 m` clearance, `MAX_PEOPLE = 250`), `findCashierSpot`, `isCashierPerson`, `isSeatableFixture` |
| [`core/camera.ts`](frontend/src/core/camera.ts) | `2MP/4MP/8MP` presets, ceiling drop & wall height clamping, 16:9 `verticalFovFor`, `cameraProjection` |
| [`core/cameraEditing.ts`](frontend/src/core/cameraEditing.ts) | Snapping wall-mounted cameras to footprint edges and constraining ceiling cameras away from walls/tall shelves |
| [`core/cameraFootprint.ts`](frontend/src/core/cameraFootprint.ts) | Projects exact 2D floor FOV trapezoid polygons clipped against `floorPolygon` for 2.5D `FovCone` |
| [`core/optics.ts`](frontend/src/core/optics.ts) | `buildZones` walkable grid + obstacle risk halos, `ppmAt`, `dualPpmAt` shared-XY ray-AABB occlusion, `DUAL_HEIGHT_SCORING`, `evaluate` & `assessPersonAt` |
| [`core/optimizer.ts`](frontend/src/core/optimizer.ts) | `prepareCandidateGroups`, `aisleAnchors`, `K >= 4` pool scaling & spatial dispersion, Two-Stage `kpi_hybrid`, adaptive 1-Swap polish, `minimumCamerasForTargets`, `manualFourCorners` |
| [`core/localSolver.ts`](frontend/src/core/localSolver.ts) | Async client solver coordinator wrapping Web Worker + progressive animation hooks |
| [`core/optimizer.worker.ts`](frontend/src/core/optimizer.worker.ts) | Background Web Worker executing `solvePrepared` / `minimumCamerasForTargets` off the main UI thread |
| [`core/asyncEval.ts`](frontend/src/core/asyncEval.ts) & [`core/eval.worker.ts`](frontend/src/core/eval.worker.ts) | Off-thread `buildZones` + `evaluate` worker wrapper for smooth editing on huge (`10,000 m²`) stores |
| [`core/editor.ts`](frontend/src/core/editor.ts) | CRUD edits, OBB collision-checked drag/resize (`placeMovedObstacle`, `resizeObstacle`), `rotateLayout90`, `buildWallObstacle`, `buildCustomLayout` |
| [`core/floors.ts`](frontend/src/core/floors.ts) | Multi-floor (`1–10`) stacking, 2.5D grid layout offsets (`computeFloorOffsets`), synchronized stairs/column alignment |
| [`core/rooms.ts`](frontend/src/core/rooms.ts) | Semantic room presets & DORI/risk defaults (`ROOM_KIND_SPECS`) |
| [`core/io.ts`](frontend/src/core/io.ts) | Strict validation & alias normalization (`normalizeLayout`, `normalizeCameras`), project bundle export/import (preserves `person.role`, `floors`, `tiers`) |
| [`core/bom.ts`](frontend/src/core/bom.ts) | Generates Technical Camera Installation Schedule rows & CSV export with formula-injection neutralization |
| [`core/api.ts`](frontend/src/core/api.ts) | HTTP client for `/api/v1/optimize` (`15 s` timeout + Web Worker fallback) and blueprint/photo endpoints |
| [`core/kpiColor.ts`](frontend/src/core/kpiColor.ts) | Smooth Red KPI color ramp (`90%–95%+`) and localized status labels |

### 10.2 UI & 2.5D Components (`frontend/src/components/` & `canvas/`)
| File | Responsibility |
|---|---|
| [`App.tsx`](frontend/src/App.tsx) & [`main.tsx`](frontend/src/main.tsx) | Root application state, undo/redo stacks, autosave, multi-floor sync, keyboard shortcuts, and 2-step studio layout |
| [`PresetPickerModal.tsx`](frontend/src/components/PresetPickerModal.tsx) | Searchable, area-grouped modal showcasing all 34 templates with color-coded SVG thumbnails & floor badges |
| [`CustomLayoutModal.tsx`](frontend/src/components/CustomLayoutModal.tsx) | Custom store wizard (Rectangle/L/Chamfer/Trapezoid/Freehand Polygon) with room zone editor & starter fixture generation |
| [`PlanningSettings.tsx`](frontend/src/components/PlanningSettings.tsx) | Room dimension steppers (`3–150 m`), quick presets, `Xoay 90°`, ceiling height, grid resolution, and cell-count warning |
| [`Inspector.tsx`](frontend/src/components/Inspector.tsx) & [`ShelfTierFolders.tsx`](frontend/src/components/ShelfTierFolders.tsx) | Selected obstacle/camera/room inspector, S/M/L presets, CRAVED stacked shelf tier UI, and 21-item catalog |
| [`CameraCountOptimizer.tsx`](frontend/src/components/CameraCountOptimizer.tsx) & [`BatchCameraSettings.tsx`](frontend/src/components/BatchCameraSettings.tsx) | Mount-scope pills, `Chống khuất tầm tay (1.0 m)` switch, camera budget `K` (`1–999`), default camera spec, and `Opt` commands |
| [`CameraSchedule.tsx`](frontend/src/components/CameraSchedule.tsx) & [`BomModal.tsx`](frontend/src/components/BomModal.tsx) | Floating collapsible camera quick-jump rail (`190 px <-> 46 px`) and Technical Camera Schedule CSV export modal |
| [`Scorecard.tsx`](frontend/src/components/Scorecard.tsx) & [`OptVisualizerHud.tsx`](frontend/src/components/OptVisualizerHud.tsx) | 3-tile KPI Scorecard (`Đỏ`, `Vàng`, `Tầm tay`), Head-Only metric, 4-column baseline table, and step-by-step optimization HUD |
| [`SmoothLoadingOverlay.tsx`](frontend/src/components/SmoothLoadingOverlay.tsx), [`TutorialModal.tsx`](frontend/src/components/TutorialModal.tsx), [`SpotlightOverlay.tsx`](frontend/src/components/SpotlightOverlay.tsx), [`StudioSelect.tsx`](frontend/src/components/StudioSelect.tsx), [`NumberField.tsx`](frontend/src/components/NumberField.tsx) | Shared UI controls: decoupled 60fps `rAF` progress bar, 6-step spotlight onboarding, custom popover dropdowns, live-commit steppers |
| [`OptiCamCanvas.tsx`](frontend/src/components/canvas/OptiCamCanvas.tsx) | 2.5D Konva `<Stage>`, pan/zoom CSS transforms, minimap, multi-floor rendering, and `createHoverBus` (`HoverCanvasLayer` + `HoverTooltipOverlay`) |
| [`BaseGridLayer.tsx`](frontend/src/components/canvas/BaseGridLayer.tsx) & [`PlanAnnotationsLayer.tsx`](frontend/src/components/canvas/PlanAnnotationsLayer.tsx) | Static cached metric floor/grid/underlay layer, aisle width indicators, walkways, and wall anchor markers |
| [`HeatmapLayer.tsx`](frontend/src/components/canvas/HeatmapLayer.tsx) & [`RiskLegend.tsx`](frontend/src/components/canvas/RiskLegend.tsx) | Cached DORI/Risk heatmap, precomputed 3×3 boundary sub-cell fills, Head-Only amber diagonal stripes, and animated wave sweep |
| [`ObstacleNode.tsx`](frontend/src/components/canvas/ObstacleNode.tsx), [`FixtureArt.tsx`](frontend/src/components/canvas/FixtureArt.tsx), [`CameraNode.tsx`](frontend/src/components/canvas/CameraNode.tsx), [`FovCone.tsx`](frontend/src/components/canvas/FovCone.tsx), [`PersonNode.tsx`](frontend/src/components/canvas/PersonNode.tsx), [`PersonInfo.tsx`](frontend/src/components/canvas/PersonInfo.tsx), [`planDrawing.ts`](frontend/src/components/canvas/planDrawing.ts), [`shared.ts`](frontend/src/components/canvas/shared.ts) | Interactive 2.5D nodes with `rAF`-throttled collision checks, top-down architectural fixture vector art, memoized `FovCone` polygons, upright camera/person badges, and 4-region person DORI popup |

### 10.3 3D Engine & Assets (`frontend/src/components/three/` & `frontend/public/models/`)
| File | Responsibility |
|---|---|
| [`Store3D.tsx`](frontend/src/components/three/Store3D.tsx) & [`SceneBoundary.tsx`](frontend/src/components/three/SceneBoundary.tsx) | 3D toolbar, Orbit/Walk/Freecam/POV switches, quality selector, shelf draw-distance slider, and WebGL ErrorBoundary |
| [`StoreScene.tsx`](frontend/src/components/three/StoreScene.tsx) | Multi-floor 3D scene root, lighting, `<EffectComposer>` (`N8AO halfRes` + `Bloom`), camera controller, and floor batching host |
| [`Fixtures3D.tsx`](frontend/src/components/three/Fixtures3D.tsx) & [`StaticGlbModel3D.tsx`](frontend/src/components/three/StaticGlbModel3D.tsx) | All 19+3D fixture geometries, privacy door headers, stairwell slab holes, `FloorShelfPriceTags3D`, and `.glb` furniture loader (`chair.glb`, `couch.glb`, `table-round.glb`) |
| [`ShelfProducts3D.tsx`](frontend/src/components/three/ShelfProducts3D.tsx) & [`renderPool.ts`](frontend/src/components/three/renderPool.ts) | Shared-unit geometry & material pools (`LatheGeometry` bottles, `UNIT_BOX`, `UNIT_CYL_8`) + floor-level 5-draw-call `FloorShelfProducts3D` batcher |
| [`PersonGlbModel3D.tsx`](frontend/src/components/three/PersonGlbModel3D.tsx), [`PersonProps3D.tsx`](frontend/src/components/three/PersonProps3D.tsx), [`PersonModel3D.tsx`](frontend/src/components/three/PersonModel3D.tsx) | Rigged `.glb` characters (`cashier.glb`, `shopper-1..3.glb`), procedural fallback, palm-aligned props (baskets/bags/phone/coffee/scanner), and `useFrame` throttling |
| [`CameraImageEffect.tsx`](frontend/src/components/three/CameraImageEffect.tsx), [`ObservationMaterials.ts`](frontend/src/components/three/ObservationMaterials.ts), [`cameraVisibility.ts`](frontend/src/components/three/cameraVisibility.ts) | Real-time `10 × N` RGBAFloat GPU depth atlas (`<= 256` cameras) shading exact illuminated vs. blind 3D surfaces |
| [`firstPersonNav.ts`](frontend/src/components/three/firstPersonNav.ts), [`DraggableObject3D.tsx`](frontend/src/components/three/DraggableObject3D.tsx), [`CameraModel3D.tsx`](frontend/src/components/three/CameraModel3D.tsx), [`SceneInspector.tsx`](frontend/src/components/three/SceneInspector.tsx), [`sceneGeometry.ts`](frontend/src/components/three/sceneGeometry.ts), [`proceduralTextures.ts`](frontend/src/components/three/proceduralTextures.ts), [`visibilityEngine.ts`](frontend/src/components/three/visibilityEngine.ts) | Collision-resolved Walk/Freecam navigation, 3D drag handles, wall/ceiling camera mounts, canvas textures (floor tiles, wood, plaster, labels), and LOD/frustum/2D wall occlusion culling |
| `frontend/public/models/*.glb` | 7 CC0 Quaternius models: `cashier.glb` (~772 KB), `shopper-1.glb` (~785 KB), `shopper-2.glb` (~805 KB), `shopper-3.glb` (~759 KB), `chair.glb` (~18 KB), `couch.glb` (~23 KB), `table-round.glb` (~19 KB) |

### 10.4 Backend & Other Folders
| Path | Responsibility |
|---|---|
| [`backend/main.py`](backend/main.py) | FastAPI app (`v1`), Pydantic validation (`0 < w,h <= 150`, `cameraBudgetK >= 1`), CORS, all 10 HTTP endpoints |
| [`backend/greedy_optimizer.py`](backend/greedy_optimizer.py) | Compiled obstacle trigonometry + sparse `nz_dual` evaluator achieving `0.00e+00` parity with TypeScript |
| [`backend/footprint.py`](backend/footprint.py) | Exact polygon containment, boundary snapping, and line-segment clearance helpers mirroring TypeScript |
| `backend/importers/` | `blueprint.py` (DXF/PDF/IMG -> Layout), `dl_models.py` (CubiCasa5k/RT-DETRv2), `wall_graph.py` (`shapely`), `photos.py` (multi-photo reconstruction) |
| `frontend/experiments/` & `paper_evaluation_2026-11-26/` | Reproducible benchmark scripts (`run.ts`, Phase 1–5 datasets, HiGHS MILP validation, DORI curve & weight 5-3-1 checks) |
| `scripts/` & `legacy_pygame/` | Offline sample layout generators (`gen_samples.py`) and original historical Pygame prototype |

---

## 11. Complete Inventory of All 34 Built-In Store Presets

All `34` templates live in `data_samples/`, load cleanly via `frontend/src/data/presets.ts`, and include ground-floor fixtures, cameras, and populated people (`hypermarket_10000m2_hm25.json` includes **200 rush-hour people**: `31` cashiers + `169` shoppers):

| # | File | Display Name | Size / Bounds | Floors | Obstacles | People | Preset Cams |
|---:|---|---|---|---:|---:|---:|---:|
| 1 | [`store_60m2.json`](data_samples/store_60m2.json) | Chữ nhật 60 m² | `10 × 6 m` Rect | 1 | 19 | 0 | 0 |
| 2 | [`circle_k_75m2.json`](data_samples/circle_k_75m2.json) | Chữ nhật 75 m² | `12.5 × 6 m` Rect | 1 | 25 | 7 | 0 |
| 3 | [`ministop_50m2.json`](data_samples/ministop_50m2.json) | Chữ nhật 50 m² | `8.5 × 6 m` Rect | 1 | 17 | 5 | 0 |
| 4 | [`vn_nha_ong_72m2.json`](data_samples/vn_nha_ong_72m2.json) | Nhà ống 72 m² | `4.8 × 15 m` Tube | 1 | 22 | 7 | 4 |
| 5 | [`vn_goc_pho_78m2.json`](data_samples/vn_goc_pho_78m2.json) | Góc phố vát góc 78 m² | `10 × 8 m` Chamfer | 1 | 22 | 7 | 5 |
| 6 | [`vn_chu_l_70m2.json`](data_samples/vn_chu_l_70m2.json) | Chữ L 70 m² | `10 × 9 m` L-Shape | 1 | 23 | 7 | 5 |
| 7 | [`vn_hinh_thang_67m2.json`](data_samples/vn_hinh_thang_67m2.json) | Hình thang 67,5 m² | `9 × 9 m` Trapezoid | 1 | 21 | 6 | 4 |
| 8 | [`vn_co_nguoi_78m2.json`](data_samples/vn_co_nguoi_78m2.json) | Chữ nhật 78 m² | `10 × 8 m` Rect | 1 | 25 | 7 | 5 |
| 9 | [`vn_sieuthi_mini_96m2.json`](data_samples/vn_sieuthi_mini_96m2.json) | Nhà ống 60 m² | `5 × 12 m` Tube | 1 | 16 | 7 | 4 |
| 10 | [`vn_24h_cafe_84m2.json`](data_samples/vn_24h_cafe_84m2.json) | Chữ nhật 2 tầng 80 m² | `10 × 8 m` Rect | 1 | 30 | 9 | 4 |
| 11 | [`vn_nha_thuoc_66m2.json`](data_samples/vn_nha_thuoc_66m2.json) | Chữ nhật hẹp 64 m² | `8 × 8 m` Rect | 1 | 18 | 8 | 4 |
| 12 | [`vn_chu_l_ngatu_88m2.json`](data_samples/vn_chu_l_ngatu_88m2.json) | Nhà ống dài 75 m² | `5 × 15 m` Tube | 1 | 21 | 8 | 5 |
| 13 | [`vn_tram_xang_90m2.json`](data_samples/vn_tram_xang_90m2.json) | Chữ nhật 3 dãy 96 m² | `12 × 8 m` Rect | 1 | 24 | 10 | 4 |
| 14 | [`vn_goc_vat_2cot_102m2.json`](data_samples/vn_goc_vat_2cot_102m2.json) | Chữ L 2 cửa 88 m² | `11 × 9 m` L-Shape | 1 | 25 | 9 | 4 |
| 15 | [`vn_thuc_pham_sach_77m2.json`](data_samples/vn_thuc_pham_sach_77m2.json) | Chữ nhật 15×6 m 90 m² | `15 × 6 m` Wide | 1 | 24 | 10 | 4 |
| 16 | [`vn_van_phong_pham_80m2.json`](data_samples/vn_van_phong_pham_80m2.json) | Góc vát 2 cột 105 m² | `12 × 9 m` Chamfer | 1 | 29 | 11 | 4 |
| 17 | [`vn_mat_tien_xeo_85m2.json`](data_samples/vn_mat_tien_xeo_85m2.json) | Mặt tiền xéo 85 m² | `11 × 8.5 m` Trapezoid | 1 | 25 | 8 | 4 |
| 18 | [`vn_sieu_thi_chu_u_108m2.json`](data_samples/vn_sieu_thi_chu_u_108m2.json) | Chữ U có kho 108 m² | `12 × 9 m` Rect | 1 | 28 | 12 | 4 |
| 19 | [`vn_vinatech_mart_91m2.json`](data_samples/vn_vinatech_mart_91m2.json) | Chữ nhật 95 m² | `11.9 × 8.5 m` Poly | 1 | 28 | 7 | 5 |
| 20 | [`cstore_60x40_223m2.json`](data_samples/cstore_60x40_223m2.json) | Chữ nhật có kho lạnh 223 m² | `18.3 × 12.2 m` Rect | 1 | 43 | 9 | 6 |
| 21 | [`cstore_lshape_40x33_108m2.json`](data_samples/cstore_lshape_40x33_108m2.json) | Chữ L 106 m² | `12.2 × 10.1 m` L-Shape | 1 | 35 | 8 | 5 |
| 22 | [`mini_mart_58m2_sea.json`](data_samples/mini_mart_58m2_sea.json) | Chữ nhật 58 m² | `9 × 6.5 m` Rect | 1 | 29 | 6 | 4 |
| 23 | [`cstore_tube_28m2.json`](data_samples/cstore_tube_28m2.json) | Nhà ống 28 m² | `4 × 7 m` Tube | 1 | 19 | 4 | 4 |
| 24 | [`cstore_lshape_36m2.json`](data_samples/cstore_lshape_36m2.json) | Chữ L nhỏ 36 m² | `7 × 6 m` L-Shape | 1 | 26 | 5 | 5 |
| 25 | [`cstore_corner_40m2.json`](data_samples/cstore_corner_40m2.json) | Góc phố vát góc 40 m² | `8 × 5.5 m` Chamfer | 1 | 31 | 6 | 5 |
| 26 | [`konbini_lshape_chamfer_150m2.json`](data_samples/konbini_lshape_chamfer_150m2.json) | Chữ L vát góc 150 m² | `16 × 11 m` L-Chamfer | 1 | 57 | 6 | 7 |
| 27 | [`cstore_lshape_chamfer_350m2.json`](data_samples/cstore_lshape_chamfer_350m2.json) | Chữ L vát góc 350 m² | `24 × 18 m` L-Chamfer | 1 | 88 | 10 | 14 |
| 28 | [`cstore_25x20_500m2.json`](data_samples/cstore_25x20_500m2.json) | Chữ nhật 500 m² | `25 × 20 m` Rect | 1 | 117 | 12 | 16 |
| 29 | [`cstore_polygon_600m2.json`](data_samples/cstore_polygon_600m2.json) | Đa giác dị hình vát góc 600 m² | `34 × 24 m` Poly | 1 | 149 | 12 | 16 |
| 30 | [`cstore_tshape_chamfer_780m2.json`](data_samples/cstore_tshape_chamfer_780m2.json) | Chữ T vát 2 góc 780 m² | `34 × 26 m` T-Chamfer | 1 | 173 | 16 | 24 |
| 31 | [`supermarket_2000m2_exp.json`](data_samples/supermarket_2000m2_exp.json) | Đa giác vát 2.000 m² | `56 × 40 m` Chamfer | 1 | 133 | 22 | 20 |
| 32 | [`hypermarket_10000m2_hm25.json`](data_samples/hypermarket_10000m2_hm25.json) | Chữ L vát góc 10.000 m² | `120 × 100 m` L-Chamfer | 1 | 292 | **200** *(31 cashier, 169 shopper)* | 81 |
| 33 | [`cstore_chamfer2_182m2_2floors.json`](data_samples/cstore_chamfer2_182m2_2floors.json) | Đa giác vát 2 góc 182 m² | `18 × 13 m` Chamfer | **2** | 72 *(ground)* | 26 *(ground)* | 9 *(ground)* |
| 34 | [`cstore_polygon12_360m2_5floors.json`](data_samples/cstore_polygon12_360m2_5floors.json) | Đa giác 12 cạnh 360 m² | `24 × 18 m` 12-gon | **5** | 96 *(ground)* | 30 *(ground)* | 12 *(ground)* |

---

## 12. Scientific Validation & Benchmark Highlights (`v1`–`v2`)

Every major design choice in OptiCam (`(5, 3, 1)` weights, `95%/80%/80%` KPI gates, `kpi_hybrid` greedy+swap heuristic, and `v2` dual-height parameters) is backed by quantitative experiments documented in [paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md):
- **Close to Exact Global Optimum (`51` HiGHS MILP Cases):** `kpi_hybrid` achieves **`99.19%` (`Dev 7`)** and **`98.82%` (`Held-Out 15`)** of exact global MILP / LP-dual upper bounds while running **`399x–672x` faster** (`~0.1 s` vs `4.5–40.3 s`).
- **Sweeps Published Literature Baselines (`N = 50` Unseen Stores):** Beats `Erdem-06`, `Kim-19`, `Aziz-24`, and `Wang-13` **`50 wins – 0 losses`** ($p_{\text{Holm}} < 10^{-6}$, rank-biserial $r = 1.000$) on identical 4 MP cameras.
- **Statistically Proven Thresholds:** `Kneedle` elbow + `TOST` equivalence tests prove `τ_Red = 95%`, `τ_Yellow = 80%`, and locked **`τ_Hand = 80%`** (beyond `95%`/`80%`, pushing to `99–100%` triggers the "Last-Cell Curse" requiring extra cameras for tiny edge triangles).
- **`v2` Multi-Scale Generalization (`120` perturbed + `250` unseen `50–2,240 m²` stores):** Reaches **`91.3% (21/23)`** All-3-KPI pass (`95.7%` Red/Yellow), cuts Head-Only blind spots by **`35.7%–65.1%`**, achieves **`100% (30/30)`** All-KPI on unseen `600–2,240 m²` stores, and scales smoothly to **`K = 100` on `2,000 m²` (`1,059 ms`, `98.8%` Red / `99.7%` Yellow)**.

---

## 13. Quick Start, REST API Summary & Testing Commands

### Launching Locally
- **One-click:** Double-click `start-web.bat` (Windows) or `start-web.command` (macOS) to start both Backend (`:8000`) and Frontend (`:3000`).
- **Manual:**
  ```powershell
  # Terminal 1 — FastAPI Backend (:8000)
  Set-Location .\backend
  .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000

  # Terminal 2 — Vite + React Frontend (:3000)
  Set-Location .\frontend
  npm.cmd run dev
  ```

### Backend REST Endpoints (`http://localhost:8000`, Swagger at `/docs`)
| Method & Path | Purpose |
|---|---|
| `GET /api/v1/health` | Health check (`{"status":"ok"}`) |
| `POST /api/v1/optimize` | Runs Python `kpi_hybrid` / `hybrid` / `greedy` (`Dual-Height` supported) and returns camera poses + diagnostics |
| `POST /api/v1/layouts/save` & `GET /api/v1/layouts/load` | Persists and retrieves validated layout JSONs in `backend/storage/layouts/` |
| `POST /api/v1/bom/export?format=json\|csv\|xlsx` | Generates Technical Camera Installation Schedule (`OptiCam_Camera_Schedule.csv` / `.xlsx`) |
| `POST /api/v1/project/export` & `POST /api/v1/project/import` | Exports/validates `opticam-bundle` JSON packages (<= `5 MiB`) |
| `POST /api/v1/import/blueprint` & `/stream` | Converts DXF/PDF/PNG/JPG floor plans to OptiCam Layout JSON (with live NDJSON progress streaming) |
| `POST /api/v1/import/photos` | Reconstructs store layouts from up to `20` store photographs |

### Build & Automated Test Suites
```powershell
# Frontend TypeScript check + production bundle
npm.cmd --prefix frontend run build

# Frontend Vitest suite
npm.cmd --prefix frontend exec -- vitest run

# Backend Pytest suite
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```
