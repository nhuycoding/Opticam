# OptiCam-Retail: Comprehensive Project Overview (`v2`)

**OptiCam-Retail** is a full-stack web application and 3D optimization engine that helps retail owners, security engineers, and researchers design **minimum-cost, blind-spot-aware CCTV layouts** for retail environments ranging from **`28 m²` mini-marts and Vietnamese *nhà ống* stores up to `10,000 m²` single- and multi-floor hypermarkets**.

It pairs an interactive **2.5D CAD floor planner + real-time 3D/POV/Walk/Freecam multi-floor simulator (with rigged `.glb` shoppers/cashiers and instanced shelf merchandise)** with a deterministic **Two-Stage KPI-Aware Greedy + Hinge Local Search (`kpi_hybrid`)** optimizer running with `0.00e+00` cross-stack parity in both the browser (TypeScript `Float32Array` Web Worker) and the backend API (FastAPI + pure Python), backed by an auditable applied-engineering validation suite across the benchmark dataset (**24 store files / 23 unique geometries**), **250 multi-scale unseen stores (`50–2,240 m²`)**, and **51 exact HiGHS MILP bounds**.

> **New to any term (`PPM`, `DORI`, `CRAVED`, `Ray-AABB`, `kpi_hybrid`, `MILP`, `TOST`, `Kneedle`)?** See the plain-English [**Glossary of Technical Terms**](GLOSSARY.md) or the [**Comprehensive Evaluation Overview**](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md).

---

## 1. End-to-End Architecture & Tech Stack

```mermaid
flowchart LR
    UI["Web Studio (React 18 + Konva 2.5D + Three.js 3D: Orbit / Walk / Freecam / POV)"] -->|"POST /api/v1/optimize (15s timeout)"| API["FastAPI Backend (:8000, Pure Python Sparse Optimizer)"]
    UI -->|"Offline / Timeout Fallback"| WW["Browser Web Worker (TypeScript Float32Array)"]
    API --> Sol["Camera Poses + Diagnostics (0.00e+00 parity, K = 1..100+)"]
    WW --> Sol
    Sol --> Eval["Live Evaluator (1.6m Face + Graded 1.0m Hand Shared-XY Pass)"]
    Eval --> Out["DORI Heatmap + 256-Cam DataTexture 3D Overlay + Amber Hatches + Compulsory 3-Gate KPI + Technical Camera Schedule"]
```

| Layer | Technologies | Key Modules & Responsibilities |
|---|---|---|
| **Frontend UI** | React 18, TypeScript, Konva (`react-konva`), Three.js / React Three Fiber, Vite 8 | Two-step flow (`Mặt bằng` → `Kết quả`), 2.5D/3D synchronized multi-floor editing (`1–10` floors), `PresetPickerModal` (`34` stores `28–10,000 m²`), `OptiCamCanvas` (`createHoverBus` decoupled tooltip/hover layers, capped overscan buffer, memoized `HeatmapLayer` & `CameraNode`), 6-step `SpotlightOverlay` + `TutorialModal` (`?`), `SmoothLoadingOverlay` (`rAF` progress), `OptVisualizerHud`, `CustomLayoutModal` (+ 3-step guide), polygon perimeter & `wall` builder (`W`), `rotateLayout90()`, custom `StudioSelect` popovers + segmented pills, `PlanningSettings` (`3–150 m`), `CameraCountOptimizer` (`K = 1..999` + locked `Tầm tay ≥ 80%` gate), collapsible `CameraSchedule`, `ShelfTierFolders` CRAVED tier UI, `Inspector.tsx`, `Scorecard.tsx`, `BomModal.tsx` |
| **3D & Fixtures** | Three.js, `@react-three/fiber`, `@react-three/postprocessing` (`N8AO halfRes` + `Bloom`), `10 × N` RGBAFloat `DataTexture` depth-atlas shaders (`<= 256` cams) | [`Store3D.tsx`](frontend/src/components/three/Store3D.tsx), [`StoreScene.tsx`](frontend/src/components/three/StoreScene.tsx), [`firstPersonNav.ts`](frontend/src/components/three/firstPersonNav.ts) (`orbit` / `walk` `1.65 m` collision / `freecam`), [`Fixtures3D.tsx`](frontend/src/components/three/Fixtures3D.tsx) (`FloorShelfPriceTags3D`), [`ShelfProducts3D.tsx`](frontend/src/components/three/ShelfProducts3D.tsx) (`FloorShelfProducts3D`), [`PersonGlbModel3D.tsx`](frontend/src/components/three/PersonGlbModel3D.tsx), [`PersonProps3D.tsx`](frontend/src/components/three/PersonProps3D.tsx), [`PersonModel3D.tsx`](frontend/src/components/three/PersonModel3D.tsx), [`StaticGlbModel3D.tsx`](frontend/src/components/three/StaticGlbModel3D.tsx), [`renderPool.ts`](frontend/src/components/three/renderPool.ts), [`visibilityEngine.ts`](frontend/src/components/three/visibilityEngine.ts), [`CameraImageEffect.tsx`](frontend/src/components/three/CameraImageEffect.tsx), [`ObservationMaterials.ts`](frontend/src/components/three/ObservationMaterials.ts) |
| **Core Optics & Catalogs** | Pure TypeScript (`Float32Array`) | [`optics.ts`](frontend/src/core/optics.ts) (`DUAL_HEIGHT_SCORING`), [`optimizer.ts`](frontend/src/core/optimizer.ts) (`K >= 4` bucketing + spatial spread + `aisleAnchors`), [`fixtures.ts`](frontend/src/core/fixtures.ts) (`19` interior subtypes / `21` catalog items + S/M/L), [`craved.ts`](frontend/src/core/craved.ts) (`16` goods categories + tier aggregation), [`person.ts`](frontend/src/core/person.ts) (`MAX_PEOPLE = 250`), [`floors.ts`](frontend/src/core/floors.ts), [`geometry.ts`](frontend/src/core/geometry.ts), [`footprint.ts`](frontend/src/core/footprint.ts), [`camera.ts`](frontend/src/core/camera.ts), [`bom.ts`](frontend/src/core/bom.ts), [`asyncEval.ts`](frontend/src/core/asyncEval.ts) + [`eval.worker.ts`](frontend/src/core/eval.worker.ts) |
| **Backend Microservice** | Python 3.11+, FastAPI, Pydantic v1, Uvicorn, OpenPyXL | [`main.py`](backend/main.py) (`0 < widthM, heightM <= 150`, unbounded `cameraBudgetK >= 1`), [`greedy_optimizer.py`](backend/greedy_optimizer.py), [`footprint.py`](backend/footprint.py) |
| **Validation & Paper Suite** | Pytest, Vitest, SciPy/HiGHS, NumPy, Clarabel | [`COMPREHENSIVE_EVALUATION_OVERVIEW.md`](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md), [`frontend/experiments/`](frontend/experiments/run.ts) |

---

## 2. Two-Step Interactive Studio Workflow

1. **Step 1 — `Mặt bằng` (Floor Plan & Constraints Setup):**
   - Onboard via the **6-step interactive Spotlight Tutorial (`SpotlightOverlay` + `TutorialModal`)** (`?`, `ArrowLeft`/`ArrowRight`/`Escape`, clickable `01`–`06` pills) and dedicated **3-step guide** inside `CustomLayoutModal`; destructive actions use in-app confirmation modals (`pendingLayout`, `pendingConfirm`).
   - Browse **34 built-in store templates (`28–10,000 m²`, including 2-floor and 5-floor stores)** in **`PresetPickerModal`** (`Nhỏ ≤80 m²`, `Vừa 81–999 m²`, `Đại siêu thị ≥1.000 m²`), import/export JSON bundles, or create a custom plan in **`CustomLayoutModal`** (`Chữ nhật`, `Chữ L`, `Vát góc`, `Hình thang`, or point-to-point **polygon drawing**), rotate cleanly via `rotateLayout90()`, and sketch partition walls via **`Dựng vách` (`W`)** (`buildWallObstacle()`).
   - Configure room dimensions **`3–150 m`** (`widthM`, `heightM`, `5×12 / 8×8 / 10×6 / 12×8` quick chips, `MAX_CELLS = 12,000` warning guard), `floorCount = 1–10`, grid `gridM = 0.1–2.0 m` (`0.25 / 0.5 / 1.0 m` presets), `ceilingHeight = 2.4–6.0 m`, and collapsible **Camera Schedule** (`190 px` ↔ `46 px`).
   - Place entrances, checkouts (`pos`), and **19 interior fixture subtypes** (`wall-shelf`, `gondola`, `endcap`, `promo-island`, `checkout-rack`, `locked-cabinet`, `fridge`, `freezer`, `food-counter`, `snack-bar`, `bakery-case`, `seating`, `chair`, `atm`, `basket-stand`, `locker`, `partition`, `column`, `stairs`) via **ghost preview** (`R` rotates, `Esc` cancels, **Đặt tự động**), resize with **S / M / L presets**, sliders, or 2.5D corner handles.
   - Configure **stacked folder shelf tiers (`ShelfTierFolders`)** across **16 CRAVED goods categories** (`craved.ts`, `R² = 0.9941` OLS fit against 6 CRAVED axes), view low-tier `<= 1.0 m` occlusion cautions, paint manual `W = 5 / 3 / 1` priority strokes, place up to **`250` people per floor** (`PERSON-001..N` with optional `role: 'cashier' | 'shopper'`, rendered with CC0 Quaternius rigged `.glb` shoppers/cashiers and seat-aware poses), and switch between **Orbit / Walk (`1.65 m` collision-resolved first-person) / Freecam / Camera POV** in 3D (`DataTexture` observation shading supporting up to `256` cameras, `FloorShelfProducts3D`, `FloorShelfPriceTags3D`, and LOD/occlusion culling).
   - Configure mount constraints (`Tường + trần`, `Chỉ tường`, `Chỉ trần`), toggle **"Chống khuất tầm tay (1.0 m)"** (`dualHeight`, default ON, enforcing a **compulsory Kneedle-validated `Tầm tay ≥ 80%`** gate alongside `Đỏ ≥ 95%` and `Vàng ≥ 80%`), and enter **any integer camera count `K >= 1`** (`1–100+`, up to `999` in UI, no artificial `20`-camera ceiling).
2. **Step 2 — `Kết quả` (Live Coverage, Comparison & Technical Camera Schedule):**
   - Inspect **IEC 62676-4 DORI** heatmaps (`>= 250 / >= 125 / >= 62.5 / >= 25 PPM`) and Risk heatmaps.
   - Spot **"Head-Only" blind spots (`1.6 m` visible `>= 25 PPM`, `1.0 m < 25 PPM`)** via amber diagonal hatches plus the **3-tile KPI Scorecard** (`Đỏ ≥ 95%`, `Vàng ≥ 80%`, wide `Tầm tay 1.0 m ≥ 80%` tile when `dualHeight` is enabled) and `headOnlyPct`.
   - Toggle **"Trước tối ưu" / "Sau tối ưu"**, compare against manual 4-corners and unweighted baselines, inspect individual camera POVs in 3D, and export **Technical Camera Schedule CSV / Excel** or project JSON.

---

## 3. Optical Model, Graded Dual-Height (`v2`) & High-`K` Engine

### 3.1 3D Pinhole Projection & Occlusion ([`optics.ts`](frontend/src/core/optics.ts))
- For a camera at $(x_c, y_c, H_c)$ aimed at $(\text{pan}, \text{tilt})$ with horizontal resolution `res`, horizontal `fov`, 16:9 vertical `vfov`, and `range`, a target cell at $(x, y, Z)$ satisfies:
  - Range: $0.03\text{ m} \le r = \sqrt{\Delta x^2 + \Delta y^2 + (Z - H_c)^2} \le \text{range}$.
  - Frustum: $\text{depth} > 0$, $|\text{right}| \le \text{depth} \tan(\text{fov}/2)$, $|\text{up}| \le \text{depth} \tan(\text{vfov}/2)$.
  - Polygon & 3D Ray-AABB: verifies segment $(x_c, y_c) \to (x, y)$ remains inside `floorPolygon` and passes **above** every blocker obstacle's top elevation `o.elev` (`min(z_enter, z_exit) > o.elev`; `entrance` fixtures do not block sightlines).
- Pixel density: $\text{PPM} = \frac{\text{res}}{2\,r \tan(\text{fov}/2)}$, mapped onto **IEC 62676-4 DORI** utility $F(p) \in \{1.00, 0.75, 0.40, 0.20, 0.00\}$ at `{250, 125, 62.5, 25} PPM`.

### 3.2 Graded Dual-Height Occlusion Check (`v2` Tuned `DUAL_HEIGHT_SCORING`)
- **Shared-XY Optimization (`dualPpmAt()`):** Evaluates `FACE_Z = 1.6 m` and `HAND_Z = min(targetHeight, 1.0 m)` inside the **exact same 2D floor-polygon and XY ray-AABB intersection pass**.
- **Hand Multiplier (`handVisibilityMultiplier`):** `>= 125 PPM -> 1.00`, `>= 62.5 PPM` (`DORI_MIN.observation`) `-> 0.85`, `>= 25 PPM -> 0.50`, `< 25 PPM -> 0.00`.
- **Symmetric Priority Blending (`v2`, `minWeightForHandCheck = 3.0`):** Walkways (`W < 3.0`) use pure face score $F_{\text{face}}$. Priority cells (`W >= 3.0`) use **`redFaceShare = 0.65`** (Red `W >= 4.0`) and **`yellowFaceShare = 0.65`** (Yellow shelves `3.0 <= W < 4.0`):
  $$F_{\text{dual}}(w, p_{\text{face}}, p_{\text{hand}}) = F_{\text{face}} \cdot \big(s + (1 - s)\, M(p_{\text{hand}})\big), \quad s = 0.65.$$
- **Compulsory 3-Gate KPI (`minimumCamerasForTargets` & Stage-2 Hinges):** Red `1.6 m >= 95%` ($\lambda_{\text{Red}} = 2.0$), Yellow `1.6 m >= 80%` ($\lambda_{\text{Yel}} = 1.0$), and locked **Hand `1.0 m >= 80%`** ($\lambda_{\text{Hand}} = 0.85$) plus continuous Head-Only suppression ($\lambda_{\text{HO}} = 0.35$) on priority cells (`W >= 3.0`), reducing Head-Only blind spots by **`35.7%`** (`6.42% -> 4.13%` on `5×24`) and lifting All-3-KPI pass rate on unseen mega-stores (`600–2,240 m²`) from `90%` to **`100% (30/30)`**.

### 3.3 High-`K` (`K = 1..100+`) Candidate Scaling & `kpi_hybrid`
1. **Optical-Class Bucketing & `K >= 4` Floor (`prepareCandidateGroups`, `buildCandidates`):**
   - Heterogeneous preset profiles (when `rawUnique > 3`) are bucketed by `(round(fov/30)*30, res, round(range/5)*5)` so each pool preserves spatial diversity instead of starving `K = 20..100` heterogeneous layouts.
   - For `K >= 4`: **`minPerPool = min(2000, max(240, K * 5))`**, budget **`2,400,000`** (`maxCandCellsBudget`, vs `1,500,000` for `K < 4`), **`aisleAnchors`** added along shelf corridors (`gap ∈ [0.6, 2.4] m`) when `dualHeight` is enabled, **checkerboard orientation phase offset** `(round(x+y) & 1) * (aStep / 2)` when `aStep >= 60°`, and `gridMaxStep` preserving at least `max(8, 1.25 * K)` ceiling anchors.
2. **Spatial Dispersion (`K >= 4`, `solvePrepared`):** Applies adaptive crowding radius `crowdRadius = clamp(0.45 * sqrt(spanArea / K), 1.1, 3.6) m`, hard separation `min(1.0, 0.58 * crowdRadius) m`, quadratic penalty `0.35 * avgW * prox^2`, and tie-break distance bonus (`0.25 * avgW`), eliminating corner stacking (`0.00 m -> 1.52–2.11 m` min pairwise distance even at `K = 100`).
3. **Two-Stage KPI Construction & Adaptive Swap Polish:**
   - **Stage 1 (`slot < max(1, ceil(0.67 * K))` while `Red% < 95%`):** Prioritizes Red Face-ID choke points (`addRed * (totalW / redN) + 0.1 * deltaW`).
   - **Stage 2 + Adaptive 1-Swap Polish (`swapPasses = 3` for `K <= 20`, `2` for `K <= 28`, `1` for `K <= 48`, `0` for `K > 48`):** Optimizes marginal gain + hinge deficit reduction over `(\lambda_Red=2.0, \lambda_Yel=1.0, \lambda_Hand=0.85, \lambda_HO=0.35)`, delivering **`EXP 24` (`2,000 m²`, `K = 100`) in `1,059 ms`** (`100` unique cameras: `80` ceiling + `20` wall, `minP = 2.11 m`, `98.8%` Red / `99.7%` Yellow).
4. **Dedicated Per-`K` Sizing (`minimumCamerasForTargets`):** Reuses a single raycast pool across `count = 1..maxK` and enforces **all three gates** (`Red >= 95%`, `Yellow >= 80%`, and `Hand >= 80%` when `dualHeight = true`).

### 3.4 Technical Camera Installation Schedule ([`bom.ts`](frontend/src/core/bom.ts))
- Exports actionable installation specifications for every camera (`id`, `name`/`model`, `mountLabel` `Tường`/`Trần`, 3D coordinates `(X, Y, Z)` in meters, aiming angles `Pan°`/`Tilt°`, lens specs `FOV°`, `Resolution`, `Range`, and target zone) alongside summary DORI / KPI coverage (`Red%`, `Yellow%`, `Hand%`, weighted score). Hardware efficiency is evaluated strictly by camera count $K$.

---

## 4. Complete Inventory of All 34 Built-In Store Presets (`frontend/src/data/presets.ts`, `data_samples/`)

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
| 32 | [`hypermarket_10000m2_hm25.json`](data_samples/hypermarket_10000m2_hm25.json) | Chữ L vát góc 10.000 m² | `120 × 100 m` L-Chamfer | 1 | 292 | **200** *(31 cashier + 169 shopper)* | 81 |
| 33 | [`cstore_chamfer2_182m2_2floors.json`](data_samples/cstore_chamfer2_182m2_2floors.json) | Đa giác vát 2 góc 182 m² | `18 × 13 m` Chamfer | **2** | 72 *(ground)* | 26 *(ground)* | 9 *(ground)* |
| 34 | [`cstore_polygon12_360m2_5floors.json`](data_samples/cstore_polygon12_360m2_5floors.json) | Đa giác 12 cạnh 360 m² | `24 × 18 m` 12-gon | **5** | 96 *(ground)* | 30 *(ground)* | 12 *(ground)* |

*(Note: Ground-floor counts reflect normalized JSON layouts loaded via `PRESETS`; obstacle totals include interior fixtures, partition walls, entrances, chairs, and POS counters.)*

---

## 5. Testing, Commands & Summary of Scientific Validation (`v1`–`v2`)

```powershell
# Run Backend API (port 8000) & Frontend Dev Server (port 3000)
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
cd frontend; npm.cmd run dev

# Build & Core Verification
cd frontend; npm.cmd run build                                       # tsc --noEmit && vite build (✓ 1.05s)
cd frontend; .\node_modules\.bin\vitest.cmd run src/core/retail-layouts.test.ts src/core/optics.test.ts src/core/robustness.test.ts src/App.test.tsx src/core/optimizer.test.ts
```

### Empirical Validation Highlights ([Phase 1–5 Data Overview](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md))
- **Exact Global MILP Optimality (`51` HiGHS cases):** `OptiCam-Hybrid` achieves **`99.19%` (`Dev 7`)** and **`98.82%` (`Held-Out 15`)** of exact MILP / LP-dual upper bounds (`671.7x` / `398.9x` faster than HiGHS, far above the `(1 - 1/e) = 63.21%` bound).
- **Cross-Paper Dominance (`N = 50` unseen stores):** Sweeps `Erdem-06`, `Kim-19`, `Aziz-24`, and `Wang-13` **`50 wins – 0 losses`** ($p_{\text{Holm}} < 10^{-6}$, rank-biserial $r = 1.000$).
- **Coarse `0–100%` → Fine `1%` Threshold Proofs (`23` Unique Present + `50` Unseen):** Confirms **`τ_Red = 95%`** (Kneedle elbow `95%`, `TOST p = 0.0` vs cliff at `96%`), **`τ_Yellow = 80%`** (flat Capex `0–80%`, `TOST p <= 4e-5`), and **locked compulsory `τ_Hand = 80%`** (`1.0 m >= 62.5 PPM`, `TOST p <= 0.045`, `0.0%` infeasibility vs `52.2%` cliff at `100%`).
- **`v2` Multi-Scale Generalization (`5×24 = 120` perturbed + `5×50 = 250` unseen `50–2,240 m²`):** Tuned `v2` (`0.65 / 0.65 / λ_H=0.85 / λ_HO=0.35 / λ_R=2.0 / λ_Y=1.0 / aisleAnchors + K>=4 pool`) achieves **`91.3% (21/23)`** All-3-KPI pass on present layouts (`95.7%` RY, `-65.1%` Head-Only vs face-only), improves `1.0 m` Hand coverage across **`5×24` (`+2.28 pp`, `r = +0.851, p < 1e-6`)** and **`5×50` (`+1.79 pp`, `r = +0.804, p < 1e-6`)**, reduces Head-Only blind spots by **`35.7%` (`5×24`) / `21.0%` (`5×50`)** at `TOST`-equivalent Weighted DORI (`p = 0.0`), hits **`100% (30/30)`** All-KPI on unseen `600–2,240 m²` supermarkets, and cleanly scales to **`K = 100` on `EXP 24` (`100` unique distributed cameras in `1,059 ms`)**.
- **Further Reading:** [Comprehensive Evaluation Overview](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md) | [Presentation Abstract](paper_evaluation_2026-11-26/PRESENTATION_ABSTRACT.md) | [Customer Guide](paper_evaluation_2026-11-26/ABSTRACT_CUSTOMER.md) | [Professor Defense Guide](paper_evaluation_2026-11-26/ABSTRACT_PROFESSOR.md) | [References & Citations](REFERENCES.md)
