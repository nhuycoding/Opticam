# OptiCam Studio — Complete Feature & Button Reference

OptiCam Studio is a retail CCTV camera placement and optical coverage planning application built around the **IEC 62676-4 DORI** standard, **CRAVED** merchandise theft-risk weighting, and **Dual-Height (`1.6 m` face / `1.0 m` hand)** anti-occlusion evaluation.

The workspace follows a synchronized two-step workflow (**`Mặt bằng`** → **`Kết quả`**) with live **2.5D** (Konva) and **3D** (Three.js / React Three Fiber) editing.

---

## 1. Top Header & Project Management

| Control / Button | Usage & Behavior |
|---|---|
| **`DỰ ÁN HIỆN TẠI` (`PresetPickerModal`)** | Opens **`PresetPickerModal`** featuring **34 built-in retail presets** (`28–10,000 m²`, including 2-floor and 5-floor stores) with size filters, keyword search, and color-coded SVG thumbnails. Selecting a preset loads its layout, floors, and initial cameras. |
| **`Tạo layout`** | Opens **`CustomLayoutModal`** to build a new rectangular or custom polygon store perimeter (`3–150 m`, `1–10` floors), define room zones (`retail`, `cashier`, `storage`, etc.), and auto-generate starter fixtures. |
| **`Mặt bằng` / `Kết quả` (Workflow Tabs)** | Switches between **Step 1 (`Mặt bằng`)** for editing geometry, fixtures, risk, and cameras, and **Step 2 (`Kết quả`)** for reviewing KPI scorecards, before/after comparisons, and uncovered high-risk zones. |
| **`Hoàn tác` (`Ctrl+Z`) / `Làm lại` (`Ctrl+Y`)** | Multi-step undo and redo across layout resizing, fixture placement/rotation, wall drawing, priority brush strokes, camera edits, and optimization runs. |
| **`Hướng dẫn nhanh` (`?`)** | Opens **`TutorialModal`** and launches the 6-step interactive **`SpotlightOverlay`** guided tour. |
| **`Xuất dự án` (Export Menu)** | Opens a popover with 4 project export/import actions: |
| ↳ **`Lưu dự án JSON`** | Downloads `opticam_layout.json` containing the full layout, placed people, live KPI score, and `cameraSchedule`. |
| ↳ **`Xuất bản vẽ PNG`** | Captures and downloads the current 2.5D/3D canvas view as a `.png` image. |
| ↳ **`Bảng thông số lắp đặt (CSV)`** *(Shortcut: `B`)* | Opens **`BomModal`** displaying the **Technical Camera Installation Schedule** (`ID`, `Name/Model`, `Tường`/`Trần`, `(X, Y, Z)` coordinates, `Pan°`, `Tilt°`, `FOV°`, `Resolution`, `Range`, `Target`, and DORI/KPI coverage summary) with **`Tải CSV`** (`opticam_camera_schedule.csv`) and **`Đóng`** buttons. |
| ↳ **`Mở dự án JSON`** | Opens a file picker to load a saved `.json` layout or `opticam-bundle` project file. |
| **`Hủy`** *(visible during optimization)* | Aborts the active optimization Web Worker or backend API request. |

---

## 2. Workspace Top Controls

| Control / Button | Usage & Behavior |
|---|---|
| **`Mặt bằng` (Layer)** | Displays the clean architectural floor plan without coverage or risk heatmaps. |
| **`Chất lượng DORI` (Layer)** | Overlays **IEC 62676-4** pixel-density tiers across walkable/priority cells: **Nhận dạng ≥ 250 PPM**, **Nhận biết ≥ 125 PPM**, **Quan sát ≥ 62.5 PPM**, **Phát hiện ≥ 25 PPM**, and **Dưới 25 PPM** (blind). Also renders amber diagonal hatches over **Head-Only** spots (`1.6 m` visible, `1.0 m` blind). |
| **`Vùng ưu tiên` (Layer)** | Displays CRAVED shelf risk weights and manual priority brush zones (`W = 5 / 3 / 1`). |
| **`2.5D` / `3D` (Dimension Switch)** | Toggles between the 2.5D top-down plan editor and the interactive 3D store scene. Shows a background warm-up indicator dot while Three.js assets are preloading; disabled while optimizing or transitioning 3D shaders. |
| **`Bật / tắt lưới` (`G`)** | Toggles the evaluation grid overlay (`0.25 m`, `0.5 m`, or `1.0 m`) or priority band boundaries in `Vùng ưu tiên` mode. |
| **`Điểm neo` (Crosshair)** | Shows or hides valid wall-mounting camera anchor points along the perimeter and interior walls. |
| **`Hiện / ẩn bản vẽ nền`** *(when underlay exists)* | Toggles visibility of an imported background reference floor plan image. |

---

## 3. 2.5D Left Tool Rail & Canvas (`OptiCamCanvas`)

Available in **2.5D** mode during **Step 1 (`Mặt bằng`)**:

| Button | Shortcut | Usage & Behavior |
|---|---|---|
| **`Chọn`** | `Esc` | Default pointer tool to select, drag, resize, and inspect fixtures, cameras, rooms, or people. |
| **`Kệ`** | — | Enters placement mode for a standard retail shelf (`15°` rotation supported while placing). |
| **`POS`** | — | Enters placement mode for a Point-of-Sale / checkout counter. |
| **`Cửa`** | — | Enters placement mode for an entrance/exit door (snaps to walls). |
| **`Dựng vách`** | `W` | Draws custom interior walls or partitions at any angle by clicking point-to-point (or closing a polygon). |
| **`Đo`** | — | Interactive distance ruler for measuring point-to-point spans in meters on the floor plan. |
| **`Tường`** | `C` | Adds a wall-mounted camera at an available wall anchor. |
| **`Trần`** | — | Adds a ceiling-mounted camera inside the store footprint. |
| **`Kiểm tra`** | — | Places a test person (`1.6 m` head / `1.0 m` hand height) on the floor to verify line-of-sight occlusion. |

- **Collapsible `CameraSchedule` Overlay**: Floating quick-reference list on the 2.5D canvas to click and jump between placed cameras.

---

## 4. 3D Store Visualization, Navigation & Editing (`Store3D`)

### Navigation & Inspection Toolbar
| Control / Button | Usage & Behavior |
|---|---|
| **`Tổng thể`** | Orbit, pan, and zoom camera around the entire 3D store. |
| **`Đi bộ`** | First-person walkthrough at **`1.65 m`** eye height with wall and fixture collision + smooth sliding (`WASD` + mouse look). |
| **`Tự do`** | 6-DoF freecam flying freely through the store (`WASD` + `E`/`Q` vertical + smooth exponential mouse look). |
| **Walk / Freecam HUD (`Khóa chuột` / `Thoát`)** | Appears in `Đi bộ` or `Tự do`: **`Khóa chuột`** toggles Pointer Lock for continuous look without holding the mouse button; **`Thoát` (`Esc`)** returns to `Tổng thể`. |
| **Camera POV Selector** | Switches the 3D viewport directly to any individual camera's lens perspective (`Camera 01..N`), with a button to return to **`Tổng thể`**. |
| **`Vùng quan sát`** | Projects live multi-camera DORI or priority coverage onto 3D floors, walls, and fixtures using a `DataTexture` shader supporting up to **256 cameras**. |
| **`Lưới trần`** | Toggles the ceiling mounting grid for inspecting or placing ceiling cameras. |
| **`Tường tự ẩn`** | Automatically hides front-facing walls relative to the 3D camera angle so interior aisles remain unobstructed. |
| **`Sáng đều`** | Toggles flat, shadow-free ambient lighting for clear inspection of dark corners and textures. |
| **`Đặt lại góc nhìn 3D`** | Resets the 3D camera back to the default overview pose. |

### 3D Editing Bar *(active in `Mặt bằng` step)*
| Control / Button | Usage & Behavior |
|---|---|
| **`Xoay góc nhìn`** | Sets 3D mouse drag to orbit the viewport. |
| **`Di chuyển vật thể`** | Enables dragging selected fixtures, cameras, or people directly in 3D space. |
| **Ceiling Placement Toggle** | When `Lưới trần` / ceiling placement is active, clicking the ceiling grid inserts a ceiling-mounted camera at that exact coordinate. |
| **Furniture Dropdown + `Thêm nội thất`** | Selects a fixture type from the catalog and inserts it into the 3D scene. |
| **`Thêm người`** | Inserts a test person into free floor space in 3D. |

---

## 5. Right Sidebar — Step 1: `Thiết lập mặt bằng`

### A. `Kích thước` (`PlanningSettings`)
| Control / Button | Usage & Behavior |
|---|---|
| **`Xoay 90° (R↔D)`** | Swaps store width and length and rotates all fixtures, doors, and cameras by 90°. |
| **`Tạo mới`** | Opens `CustomLayoutModal`. |
| **Room Preset Chips (`5×12 m`, `8×8 m`, `10×6 m`, `12×8 m`)** | One-click presets for common retail footprints. |
| **`Rộng (m)` / `Dài (m)`** | Numeric steppers (`3–150 m`, step `0.5 m`) for room dimensions. |
| **`Chiều cao trần (m)` + Presets (`2.8 m`, `3.2 m`, `4.0 m`)** | Sets ceiling height (`2.4–6.0 m`, step `0.1 m`). |
| **Grid Presets (`Chi tiết 0.25 m`, `Chuẩn 0.5 m`, `Nhanh 1.0 m`)** | Adjusts analysis grid resolution (displays total cell count warning above `9,000` / `12,000` cells). |

### B. `Nội thất` (`Inspector` + `Thư viện nội thất`)
| Control / Button | Usage & Behavior |
|---|---|
| **Selection `Inspector`** | Edits selected fixture/room name, `(X, Y)` position, width/depth, rotation, elevation, and **CRAVED shelf tiers (`ShelfTierFolders`)** across **16 goods categories** (highlighting `≤ 1.0 m` low-tier occlusion cautions). |
| **`Vẽ tường / Vách phòng (mọi góc)`** | Activates the `W` arbitrary-angle wall-drawing tool. |
| **Catalog Filter Tabs (`Tất cả`, `Kệ trưng bày`, `Tủ lạnh & Tủ khóa`, `Quầy & Dịch vụ`, `Kiến trúc & Kho`)** | Filters the **21-item** obstacle catalog (`pos`, `entrance`, plus all **19** `Fixture` subtypes: `gondola`, `wall-shelf`, `endcap`, `promo-island`, `checkout-rack`, `fridge`, `freezer`, `locked-cabinet`, `food-counter`, `snack-bar`, `bakery-case`, `seating`, `chair`, `atm`, `basket-stand`, `locker`, `partition`, `column`, `stairs`). |
| **Fixture Catalog Cards** | Click any card to enter placement mode with its default dimensions and CRAVED risk badge. |

### C. `Vùng ưu tiên` (`Cọ vùng ưu tiên`)
| Control / Button | Usage & Behavior |
|---|---|
| **Brush Weight Buttons (`Cao` W=5, `Vừa` W=3, `Thấp` W=1)** | Activates the priority brush on the 2.5D canvas and switches to the `Vùng ưu tiên` layer. |
| **`Xóa vùng đã tô`** | Clears all manually painted priority strokes (guarded by a confirmation modal). |

### D. `Camera và tối ưu` (`CameraCountOptimizer` + `Inspector` + `Tùy chọn tối ưu`)
| Control / Button | Usage & Behavior |
|---|---|
| **`Giảm cam theo KPI tối thiểu`** | Runs `minimumCamerasForTargets` to find the smallest camera count `K` satisfying all compulsory KPIs (`Đỏ ≥ 95%`, `Vàng ≥ 80%`, and `Tầm tay ≥ 80%` when Dual-Height is enabled). |
| **Mount Constraint Pills (`Tường + trần`, `Chỉ tường`, `Chỉ trần`)** | Restricts candidate camera poses during optimization. |
| **`Chống khuất tầm tay (1.0 m)` Toggle** | Enables/disables Dual-Height evaluation (`1.6 m` face + `1.0 m` hand) and enforces the compulsory `Tầm tay ≥ 80%` KPI gate. |
| **`Số camera muốn bố trí` Input** | Sets any integer camera count `K >= 1` (`1–100+`). |
| **Camera `Inspector`** | Edits selected camera `(X, Y, Z)` coordinates, `Pan°`, `Tilt°`, `FOV°`, `Range (m)`, mount type (`Tường` / `Trần`), resolution (`2 MP · 1080p`, `4 MP · 1440p`, `8 MP · 4K`, or custom), and **`Xem POV 3D`** (jumps straight into that camera's 3D view). |
| **`Tùy chọn tối ưu` (4-command Accordion)** | |
| ↳ **`Tối ưu N camera hiện có`** | Optimizes placement while keeping the current number of cameras fixed. |
| ↳ **`Giảm số camera theo KPI`** | Finds the minimum KPI-compliant camera count `K`. |
| ↳ **`Đặt 4 camera ở góc tường`** | Places a 4-corner manual baseline for quick comparison. |
| ↳ **`Đo hiệu năng · 20 camera`** | Runs a 20-camera FPS and heatmap rendering benchmark. |

### E. Selection Bar & Sidebar Footer (Step 1)
| Control / Button | Usage & Behavior |
|---|---|
| **`Xoay 15°`** *(when an item is selected)* | Rotates the selected fixture or camera clockwise by `15°`. |
| **`Xóa`** *(when an item is selected)* | Deletes the selected fixture, camera, or person. |
| **`Giảm cam KPI`** *(Footer)* | Primary CTA to compute the minimum KPI-compliant camera layout. |
| **`Tối ưu phương án`** *(Footer, Shortcut: `O`)* | Runs optimization for the configured `K` cameras. |

---

## 6. Right Sidebar & Canvas — Step 2: `Kết quả`

| Control / Button | Usage & Behavior |
|---|---|
| **`Trước tối ưu` / `Sau tối ưu` Switch** | Floating canvas toggle (shown after optimization) to preview the layout and scores before vs. after optimization. |
| **`Hoàn tác`** *(on comparison switch)* | Reverts the last optimization run. |
| **`Scorecard` (3-Tile KPI + Comparison Table)** | Displays **Vùng đỏ (`≥ 250 PPM`, target `95%`)**, **Vùng vàng (`≥ 125 PPM`, target `80%`)**, wide **Tầm tay 1.0 m (`≥ 62.5 PPM`, target `80%`)** when Dual-Height is on, `Head-Only` blind-spot diagnostics, and a 4-column comparison table (**`Trước tối ưu`**, **`Thủ công 4 góc`**, **`Hiện tại`**, **`Không trọng số`**). |
| **`Xem vùng chưa phủ`** | Switches to the `Vùng ưu tiên` layer and focuses the viewport on the first uncovered high-priority cell. |
| **`So sánh không trọng số`** | Runs an unweighted greedy baseline for side-by-side comparison in the Scorecard. |
| **`Chỉnh sửa mặt bằng`** *(Footer)* | Returns to Step 1 (`Mặt bằng`) for further editing. |

---

## 7. Technical Camera Schedule & Backend Export Endpoints

- **Frontend (`bom.ts` / `BomModal.tsx`)**: Exports **`opticam_camera_schedule.csv`** with UTF-8 BOM and spreadsheet formula-injection protection, listing `Mã camera`, `Tên / Model`, `Kiểu lắp` (`Tường` / `Trần`), `X (m)`, `Y (m)`, `Z (m)`, `Pan (°)`, `Tilt (°)`, `FOV (°)`, `Độ phân giải (px)`, `Tầm xa (m)`, and a `TỔNG HỢP` row with wall/ceiling counts and DORI/KPI percentages (`BomModal` table omits the redundant `Mục tiêu` column).
- **Backend (`POST /api/v1/bom/export?format=json|csv|xlsx`)**: Generates the same Technical Camera Schedule as JSON, `OptiCam_Camera_Schedule.csv`, or `OptiCam_Camera_Schedule.xlsx` (sheet `Thong_So_Lap_Dat`).

---

## 8. Keyboard Shortcuts & Autosave

| Shortcut | Action |
|---|---|
| `O` | Run **Tối ưu phương án** (in Step 1) |
| `G` | Toggle evaluation grid |
| `B` | Open / close **Bảng thông số lắp đặt camera** |
| `W` | Toggle **Dựng vách** (wall drawing tool) |
| `C` | Add a wall-mounted camera |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo |
| `Esc` | Deselect current item, close modal, or exit Walk/Freecam |
| `WASD` + `E` / `Q` | Move in 3D **Đi bộ** (`WASD`) and **Tự do** (`WASD` + `E`/`Q` up/down) modes |

- **Autosave**: Layout, placed people, and score are automatically persisted in browser `localStorage` (`opticam.draft.v1`) so work survives page reloads.

---

## 9. Recent Studio, 2.5D/3D Performance, Multi-Floor & Preset Upgrades

### 9.1 Dedicated Preset Picker & Large/Multi-Floor Stores (`PresetPickerModal.tsx`, `floors.ts`)
- **34 Built-In Retail Presets (`28 m²` to `10,000 m²`)**: Sorted ascending by floor area across `Nhỏ (≤80 m²)`, `Vừa (81–999 m²)`, and `Đại siêu thị (≥1.000 m²)`, including multi-floor templates (**2 floors** `182 m²`, **5 floors** `360 m²`; badge `N tầng`) and a **10,000 m² rush-hour hypermarket** (`hypermarket_10000m2_hm25.json`: `292` obstacles, `81` cameras, **`200` people** across `31` cashiers + `169` shoppers).
- **Color-Coded SVG Previews & Rush-Hour People Limit (`person.ts`, `io.ts`)**: Visualizes `floorPolygon` and color-coded fixtures; supports up to **`250` people per floor (`MAX_PEOPLE = 250`)** with optional explicit `role: 'cashier' | 'shopper'` preserved across normalize/export/import and chair-seating placement (`isSeatableFixture`).

### 9.2 2.5D Canvas & UI Responsiveness (`OptiCamCanvas.tsx`, `HeatmapLayer.tsx`, `CameraNode.tsx`, `SmoothLoadingOverlay.tsx`)
- **Zero Full-Stage Hover Re-Renders (`createHoverBus`)**: Pointer hover updates route through an external `HoverBus` (`useSyncExternalStore`) to `HoverCanvasLayer` and `HoverTooltipOverlay`, eliminating full-`<Stage>` React re-renders during mouse movement across all Konva layers.
- **Reduced Canvas Backing Memory & Memoized Geometry**: Capped `<Stage>` overscan buffers (`bufX <= 220`, `bufY <= 180`), cached `floorPolygon` pixel coordinates in `CameraNode.tsx` (`polyCacheRef`) to preserve `FovCone` memoization, and pre-computed `boundarySubCells` (with AABB pruning) in `HeatmapLayer.tsx` outside `sceneFunc`.
- **Decoupled 60fps Loading Overlay & Web Workers**: External pub-sub progress (`SmoothLoadingOverlay.tsx` with `rAF` + GPU `scaleX`), plus off-thread DORI & KPI computation (`eval.worker.ts`, `optimizer.worker.ts`, `asyncEval.ts`).

### 9.3 Optimization & Risk Scoring (`optimizer.ts`, `optics.ts`, `io.ts`)
- **KPI Bottom-Up Search (`minimumCamerasForTargets`) & `v2` Dual-Height**: Primary CTA **`Tối ưu phương án`** with always-on `dualHeight` (`1.6 m` face + `1.0 m` hand, `0.65 / 0.65` face shares, `λ_Hand = 0.85`, `λ_HO = 0.35`, `aisleAnchors`, `K >= 4` pool scaling up to `100+` cameras) and expanded top-up probing to satisfy Red `≥ 95%`, Yellow `≥ 80%`, and Hand `≥ 80%`.
- **Walkable Space & Furniture-Driven Weights**: Excludes `< 0.56 m` unwalkable crevices and `< 4 m²` trapped pockets; room zones use `riskWeight: 1`, privacy doors (`WC`, `kho`, `văn phòng`, `nhân viên`) default to `riskWmax = 1`, and shelves derive `W` from **CRAVED** (`ShelfTierFolders`).

### 9.4 3D Models, Floor-Level Instanced Batching & Postprocessing (`Store3D.tsx`, `StoreScene.tsx`, `Fixtures3D.tsx`, `ShelfProducts3D.tsx`, `PersonGlbModel3D.tsx`, `StaticGlbModel3D.tsx`, `visibilityEngine.ts`)
- **CC0 Quaternius `.glb` Characters & Furniture**: Rigged animated characters (`cashier.glb`, `shopper-1..3.glb` in `frontend/public/models/`) with quaternion skeletal poses, finger curling, palm-aligned stylized props (`PersonProps3D.tsx`), and procedural fallbacks; cafe chairs, waiting benches, and round tables load lightweight static `.glb` models (`chair.glb`, `couch.glb`, `table-round.glb`).
- **Person Animation & Scene Optimization**: Reuses `tmpEuler`, caches hand/finger grip state (`handCacheRef`), and throttles seated/selected/far (`> 14 m`) character bone updates to every 2nd frame.
- **Instanced Shelf Products & Price Tags**: `FloorShelfProducts3D` merges an entire floor's non-selected shelf stock into **5 shared instanced draw calls** (with back-row detail culling and shared 6×7 lathe bottle geometry via `renderPool.ts`), while `FloorShelfPriceTags3D` batches an entire floor's shelving price tags into **1 shadowless instanced draw call** alongside tightened `castShadow` thresholds on `Block`/`Cyl`.
- **Lighting, Shadows & Quality Profiles**: `visibilityEngine.ts` handles frustum/distance/occlusion culling (`high.maxAisleLights = 2`); `StoreEffects` runs `<N8AO halfRes aoSamples={4} denoiseSamples={2} />` and `<Bloom levels={3} />`; multi-floor presets load as a unified 3D building with aligned `stairs` and slab openings, privacy doors with wall headers, and configurable `Tầm nhìn kệ`.

### 9.5 Streamlined Inspector, Tutorial & AI Preset Spec
- **UI Cleanup (`Inspector.tsx`, `CameraCountOptimizer.tsx`, `BatchCameraSettings.tsx`, `BomModal.tsx`)**: Inline **`Tối ưu theo số cam`** (`K = 1..999`), **`Cài đặt camera`**, editable **`Tên nội thất`**, and cleaner **`BomModal`** schedule without the `Mục tiêu` column.
- **Updated 6-Step Tutorial (`TutorialModal.tsx`)** & **AI Preset Spec (`PRESET_JSON_SPEC.md`)**: Documented across all `34` presets, `21` obstacle catalog entries (`19` `Fixture` subtypes), `250` max people per floor, multi-floor schema, and OBB/SAT + polygon validation checklist.
