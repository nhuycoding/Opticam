# OptiCam Studio — Complete Preset JSON Specification

This document contains **everything** an AI or engineer with zero prior context needs to generate a 100% valid, realistic, 2D+3D-ready OptiCam Studio store layout preset JSON file.

---

## 1. Coordinate System, Units & Global Limits

- **Units:** All coordinates, dimensions, and heights are in **meters (`m`)**.
- **2D Origin `(0, 0)`:** Top-left (North-West) corner of the bounding rectangle.
  - `+X` goes **right (East)**.
  - `+Y` goes **down (South)**.
  - In 3D (`Three.js`), `(x, y)` maps to `(x, z)` with `+Y` pointing **up** (height `elev`).
- **Obstacle Box Convention:**
  - `(x, y)` is the **top-left corner BEFORE rotation**.
  - `w` = width along X (m), `h` = depth along Y (m), `elev` = vertical height from floor (m).
  - `angle` (degrees, multiple of `15`, default `0`) rotates clockwise in 2D around the center `(x + w / 2, y + h / 2)`.
- **Camera `pan` Convention (degrees, `0..360`, step `15`):**
  - `0°` = East (`+X`)
  - `90°` = South (`+Y`)
  - `180°` = West (`-X`)
  - `270°` = North (`-Y`)
- **Hard Validation Limits (enforced by `normalizeLayout` in `io.ts`):**
  - `widthM`, `heightM`: `3 <= value <= 150` (meters).
  - `gridM`: `0.1 <= value <= 2` (meters). Typical: `0.5` for stores `< 1000 m²`, `1.0` for `>= 1000 m²`.
  - **Max grid cells:** `Math.ceil(widthM / gridM) * Math.ceil(heightM / gridM) <= 12000`.
  - **Max obstacles:** `<= 1000`.
  - **Max `riskStrokes`:** `<= 50000`.
  - **Every `obstacle.id` and `person.id` must be unique.**
  - **Every obstacle** must fit completely inside `[0..widthM, 0..heightM]` AND inside `floorPolygon`.

---

## 2. Top-Level JSON Schema (`Layout`)

```json
{
  "version": "1.1",
  "name": "Chữ L vát góc 150 m²",
  "widthM": 16,
  "heightM": 11,
  "gridM": 0.5,
  "pixelsPerMeter": 56,
  "targetHeight": 1.6,
  "ceilingHeight": 3.6,
  "floorCount": 1,
  "description": "Concise description of the layout, rooms, and key fixtures.",
  "designNotes": ["Dãy kệ chính song song rộng 1.2 m, quầy POS sát cửa chính."],
  "optimization": {
    "algorithm": "kpi_hybrid",
    "mounts": "mixed",
    "dualHeight": true,
    "handTarget": 80
  },
  "floorPolygon": [[0, 0], [12, 0], [12, 6], [16, 6], [16, 9], [14, 11], [0, 11]],
  "rooms": [],
  "obstacles": [],
  "cameras": [],
  "walkways": [],
  "people": [],
  "risk": {},
  "riskStrokes": []
}
```

### Field Reference
| Field | Type | Required | Notes / Defaults |
|---|---|---|---|
| `version` | `string` | Yes | `"1.1"` |
| `name` | `string` | Yes | **Naming convention:** `<Shape/Structure> <Area> m²` (e.g., `"Chữ nhật 75 m²"`, `"Chữ L vát góc 150 m²"`, `"Nhà ống 72 m²"`). Do NOT include brand names or `VN XX` prefixes. |
| `widthM` | `number` | Yes | Bounding box width (`3..150` m). |
| `heightM` | `number` | Yes | Bounding box height (`3..150` m). |
| `gridM` | `number` | Yes | Evaluation grid cell size (`0.5` typical, `1.0` for hypermarkets). |
| `pixelsPerMeter` | `number` | Yes | Canvas scale hint (`30..120`, clamped by `io.ts`; `56`–`72` for small/medium stores, `30`–`40` for large supermarkets). |
| `targetHeight` | `1.6 \| 1.2 \| 0.9` | Yes | `1.6` = Face (`Mặt`), `1.2` = Chest (`Ngực`), `0.9` = Waist (`Thắt lưng`). Usually `1.6`. |
| `ceilingHeight` | `number` | No | Ceiling height in meters (typical `3.0`–`3.8`; supermarkets `4.5`–`6.0`). |
| `floorCount` | `number` | No | Total floor count (`1..10`, defaults to `1`). Shown as a badge (`N tầng`) on preset previews; if `> 1` without `floors`, the UI auto-generates connected upper floors. |
| `floors` | `Layout[]` | No | Explicit per-floor `Layout` array (`[Floor 1, Floor 2, ...]`, max `10`) for multi-floor presets with custom upper-floor plans. Do not nest `floors` inside child floors. |
| `optimization` | `object` | No | `{ algorithm?: "kpi_hybrid" \| "hybrid" \| "greedy", mounts?: "mixed" \| "wall" \| "ceiling", dualHeight?: boolean, handTarget?: number }`. |
| `description` | `string` | No | Short summary shown in UI. |
| `designNotes` | `string[]` | No | Up to 12 concise architectural/placement notes. |
| `floorPolygon` | `[number, number][]` | No | Non-self-intersecting polygon vertices `[x, y]` inside `[0..widthM, 0..heightM]`. Omit for a plain `widthM × heightM` rectangle. |
| `rooms` | `RoomZone[]` | No | Semantic zones for DORI grading & exclusions. |
| `obstacles` | `Obstacle[]` | Yes | All furniture, walls, columns, stairs, POS counters, and doors. |
| `cameras` | `Camera[]` | Yes | Pre-placed cameras (can be `[]`, recommended 4–12+ depending on area). |
| `walkways` | `{ label: string, points: [number, number][] }[]` | No | Customer circulation path(s), max 12 routes, 2–32 points each. |
| `people` | `Person[]` | No | Optional shoppers/staff (`{ "id": "PERSON-001", "x": 4.5, "y": 3.2, "role": "shopper" }`; optional `role` is `"cashier" \| "shopper"`, max `250` people per floor). |
| `risk` | `Record<string, number>` | Yes | Legacy per-cell overrides; set `{}`. |
| `riskStrokes` | `RiskStroke[]` | Yes | Custom painted risk strokes; set `[]`. |

---

## 3. `rooms` (`RoomZone[]`) — Zones & Coverage Grading

```json
{
  "id": "ROOM-WC",
  "name": "Restroom",
  "kind": "restroom",
  "polygon": [[3.6, 0], [5.6, 0], [5.6, 3], [3.6, 3]],
  "monitor": false,
  "riskWeight": 1,
  "doriTarget": "none"
}
```

- **`kind` (`RoomKind`):**
  `"retail" | "cashier" | "lobby" | "corridor" | "storage" | "backroom" | "office" | "restroom" | "changing_room" | "other"`
- **`monitor` (`boolean`):**
  - `true`: Monitored floor area (sales floor, cashier zone, cafe seating, lobby). Graded in coverage heatmaps and KPIs.
  - `false`: **Excluded from camera coverage grading** (restrooms, cold storage, backroom, office, changing room).
    - **CRITICAL:** Every `monitor: false` room MUST be enclosed by `partition` walls and a privacy `entrance` door aligned flush with its `polygon` edges—including any back-of-house corridor leading to storage—so no unmonitored cells leak into the store or vice versa.
- **`doriTarget` (`RoomDoriTarget`):**
  `"identify"` (≥250 PPM, e.g. cashier/high-value) | `"recognize"` (≥125 PPM, e.g. retail) | `"observe"` (≥62.5 PPM, e.g. lobby/cafe) | `"detect"` (≥25 PPM) | `"none"` (for `monitor: false`).
- **`riskWeight`:** Set **`1`** for all rooms (priority weight `W` is driven by the furniture/obstacles inside the store, not the room zone).

---

## 4. `obstacles` (`Obstacle[]`) — Complete Furniture & Structure Catalog

```json
{
  "id": "aisle-1",
  "type": "shelf",
  "fixture": "gondola",
  "label": "Kệ khô 1",
  "x": 5.2,
  "y": 4.0,
  "w": 2.4,
  "h": 0.8,
  "elev": 1.5,
  "angle": 0,
  "riskCategory": "standard"
}
```

### 4.1 `type` (`ObsType`) — Critical Distinctions
1. **`"pos"`** — **ONLY for Checkout / Cash Register counters.**
   - Renders a 3D checkout counter with monitor, scanner, cash drawer, and customer queue floor stripes.
   - **NEVER** use `type: "pos"` for coffee bars, hot food counters, or prep counters! Use `type: "shelf"` with `fixture: "snack-bar"` or `"food-counter"` instead.
   - Leave `0.8–1.0 m` clear space behind `"pos"` for the cashier, and orient `"pos"` facing into the store (not facing into a wall) and NOT blocking the main entrance.
2. **`"entrance"`** — **Storefront Doors & Interior Privacy Doors.**
   - **Storefront Glass Sliding Door** (e.g. `"Main Entrance"`, `"Cửa chính"`): renders automatic glass doors (`opacity: 0.22`), overhead motion sensor, and welcome mat. Outer perimeter walls (`floorPolygon`) automatically split to create an opening where an `entrance` sits within `0.22 m` of a boundary edge.
   - **Non-Glass Privacy Door & Risk Weight** (Restroom, Storage, Office, Break/Utility/Wash Room): If `label` matches `/wc|toilet|vệ sinh|restroom|kho|cold|office|văn phòng|nhân viên|staff|break|kỹ thuật|rửa|hậu cần|utility|wash|backroom/i` (e.g. `"Cửa WC"`, `"Cửa kho"`, `"Cửa văn phòng"`, `"Cửa phòng nhân viên"`, `"Cửa phòng kỹ thuật"`, `"Cửa phòng rửa khay"`):
     - **3D Rendering:** solid opaque door leaf (wood-beige, or cool-steel gray if `/kho|cold/i`), door frame, stainless kickplate, and lever handles on both sides (NO glass, NO welcome mat), plus an **automatic wall header** from `elev` (`2.2 m`) up to `ceilingHeight` matching `partition` walls (`#d5d1c5`).
     - **Risk Weight (`W`):** automatically defaults to **`riskWmax: 1, riskR0: 0.4, riskR: 0.8`** (you may also set these explicitly). Only storefront/main entrances default to `riskWmax: 5, riskR0: 1, riskR: 2.5`.
   - Match the door's thickness (`h` or `w`) to the partition thickness (`0.16` m) so it sits 100% flush.
3. **`"shelf"`** — **All other furniture, coolers, counters, seating, partitions, and columns** (distinguished by `fixture`).

### 4.2 Complete `fixture` Catalog (`Fixture` — all 19 types + `pos` & `entrance`)

| `type` | `fixture` | Vietnamese Name / Role | Default `w × h × elev` (m) | S / M / L Presets (`w × h × elev`) | Default Risk |
|---|---|---|---|---|---|
| `shelf` | `gondola` | Double-sided aisle shelf | `2.4 × 0.8 × 1.5` | S: `1.4×0.7×1.4`, M: `2.4×0.8×1.5`, L: `3.6×0.9×1.8` | `standard` |
| `shelf` | `wall-shelf` | Single-sided perimeter shelf | `2.4 × 0.45 × 1.8` | S: `1.2×0.4×1.6`, M: `2.4×0.45×1.8`, L: `3.6×0.5×2.1` | `standard` |
| `shelf` | `endcap` | Aisle end-cap display | `0.9 × 0.45 × 1.5` | S: `0.7×0.4×1.35`, M: `0.9×0.45×1.5`, L: `1.2×0.5×1.65` | `high` |
| `shelf` | `promo-island` | Promotional island table | `1.2 × 1.2 × 1.15` | S: `0.9×0.9×1.0`, M: `1.2×1.2×1.15`, L: `1.6×1.2×1.25` | `standard` |
| `shelf` | `checkout-rack` | Impulse rack in front of POS | `1.4 × 0.35 × 1.15` | S: `1.0×0.35×1.05`, M: `1.4×0.35×1.15`, L: `2.0×0.4×1.25` | `high` |
| `shelf` | `fridge` | Upright glass-door cooler* | `2.0 × 0.7 × 2.1` | S: `1.2×0.65×2.0`, M: `2.0×0.7×2.1`, L: `2.8×0.75×2.15` | `standard` |
| `shelf` | `freezer` | Chest / island freezer | `1.6 × 0.8 × 0.9` | S: `1.1×0.7×0.85`, M: `1.6×0.8×0.9`, L: `2.2×0.9×0.95` | `standard` |
| `shelf` | `locked-cabinet` | Locked glass cabinet (liquor, cosmetics, tobacco) | `1.5 × 0.5 × 2.0` | S: `1.0×0.45×1.85`, M: `1.5×0.5×2.0`, L: `2.2×0.55×2.1` | `high` |
| `pos` | *(omit)* | Checkout / Cash register | `2.0 × 1.0 × 1.1` | S: `1.5×0.85×1.05`, M: `2.0×1.0×1.1`, L: `2.8×1.05×1.15` | `5` (`wmax`) |
| `shelf` | `food-counter` | Prep / food / sink counter | `2.0 × 0.75 × 1.05` | S: `1.4×0.7×1.0`, M: `2.0×0.75×1.05`, L: `2.8×0.85×1.1` | `standard` |
| `shelf` | `snack-bar` | Hot food / noodle / coffee bar | `1.8 × 0.65 × 1.05` | S: `1.2×0.6×1.0`, M: `1.8×0.65×1.05`, L: `2.5×0.75×1.1` | `standard` |
| `shelf` | `bakery-case` | Bakery / warm display case | `1.2 × 0.6 × 1.35` | S: `0.8×0.55×1.25`, M: `1.2×0.6×1.35`, L: `1.6×0.65×1.45` | `standard` |
| `shelf` | `seating` | Dining / cafe table (or bench if `h <= 0.56` or `bench` in label) | `1.8 × 0.65 × 0.8` | S: `1.2×0.6×0.75`, M: `1.8×0.65×0.8`, L: `2.4×0.75×0.8` | `bulky` |
| `shelf` | `chair` | Stool / cafe chair | `0.5 × 0.5 × 0.55` | S: `0.4×0.4×0.45`, M: `0.5×0.5×0.55`, L: `0.75×0.7×0.75` | `bulky` |
| `shelf` | `atm` | ATM / self-service kiosk | `0.7 × 0.65 × 1.55` | S: `0.55×0.55×1.45`, M: `0.7×0.65×1.55`, L: `1.2×0.7×1.65` | `high` (`wmax: 5`) |
| `shelf` | `basket-stand` | Basket stand / shopping carts | `0.65 × 0.55 × 0.85` | S: `0.5×0.45×0.75`, M: `0.65×0.55×0.85`, L: `1.1×0.65×0.95` | `bulky` |
| `shelf` | `locker` | Customer lockers / mini storage | `1.4 × 0.45 × 1.8` | S: `0.9×0.45×1.6`, M: `1.4×0.45×1.8`, L: `2.0×0.5×1.9` | `standard` |
| `shelf` | `partition` | Interior partition wall | `2.0 × 0.2 × 2.4` | S: `1.2×0.15×2.2`, M: `2.0×0.2×2.4`, L: `3.0×0.2×3.0` | `bulky` (`wmax: 1.2`) |
| `shelf` | `column` | Structural column | `0.4 × 0.4 × 3.0` | S: `0.3×0.3×3.0`, M: `0.4×0.4×3.0`, L: `0.6×0.6×3.0` | `bulky` (`wmax: 1.0`) |
| `shelf` | `stairs` | Connecting multi-floor staircase | `2.4 × 1.4 × 2.4` | S: `1.8×1.1×2.2`, M: `2.4×1.4×2.4`, L: `3.2×1.8×2.6` | `standard` (`wmax: 2.6`) |
| `entrance` | *(omit)* | Storefront glass door or privacy door | `1.5 × 0.2 × 2.2` | S: `1.0×0.2×2.2`, M: `1.5×0.2×2.2`, L: `2.2×0.2×2.4` | `5` (`wmax`) |

\* **Built-in Walk-in Cooler Header:** Any `fridge` whose `label` matches `/8\s*door\s*cooler|walk-in/i` automatically renders a `0.16 m` thick wall bulkhead from `elev` up to `ceilingHeight` flush with its front face.

\* **Tables (`seating`) & Real Chairs (`chair`) — NO Built-in Stools:**
- `seating` tables (both rectangular and round) render **only the table** in 2D and 3D (no built-in stools). Only waiting benches (`h <= 0.56` or `/ghế chờ|waiting|bench/i` in label) are standalone.
- Always add separate `fixture: "chair"` obstacles (`0.46 × 0.46 × 0.55 m` — `max(w, h) >= 0.45` renders a chair with backrest; `<= 0.44` renders a bar stool) placed `0.06–0.10 m` from the table and rotated via `angle` to face **into** the table:
  - Chair **North** of table: `angle: 0` (faces South `+Y`)
  - Chair **South** of table: `angle: 180` (faces North `-Y`)
  - Chair **East** of table: `angle: 90` (faces West `-X`)
  - Chair **West** of table: `angle: 270` (faces East `+X`)
  - *(For angled tables, add the table's `angle`.)*

\* **Restroom Fixtures (`Toilet` & `Sink`):**
- Never use `chair` or `seating` for toilets or sinks. Use `type: "shelf", fixture: "food-counter"` with `"Toilet"` in `label` (renders a 3D toilet) and `"Bồn rửa WC"` / `"sink"` in `label` (renders a 3D sink vanity).

\* **Clean Merchandise-Only Shelf Naming:**
- Name retail shelves cleanly by their merchandise/category (e.g., `"Mì gói & phở"`, `"Snack & khoai tây chiên"`, `"Chăm sóc cá nhân"`), **not** redundant numbered prefixes like `"Kệ 5 Bắc (Mì gói & phở)"` or `"Đảo khuyến mãi 1 (Combo đồ ăn)"`.

### 4.3 Optional Obstacle Properties
- `riskCategory`: `"high"` (`wmax=5`) | `"standard"` (`wmax=3`) | `"bulky"` (`wmax=1`) | `"custom"`.
- `riskWmax` (`1..5`), `riskR0` (`>= 0`), `riskR` (`>= riskR0 + 0.1`): custom risk halo parameters around the fixture.
- `tiers` (`ShelfTier[]`, max 8): optional vertical shelf tiers with CRAVED merchandise `goodsIds` (`{ id, name, zMin, zMax, goodsIds }`) for stacked goods risk & hand-height evaluation.

---

## 5. `cameras` (`Camera[]`)

```json
{
  "id": "CAM-01",
  "x": 0.2,
  "y": 10.8,
  "pan": 315,
  "fov": 92,
  "res": 2560,
  "range": 14,
  "height": 2.8,
  "tilt": 22,
  "mount": "wall",
  "model": "Dome IP 4MP (2560px)",
  "target": "Cửa chính & Thu ngân"
}
```

- **`mount`:**
  - `"wall"`: Place `0.15`–`0.25 m` inside a wall, `height` typically `2.4`–`3.0 m`, `tilt` `18°`–`28°`.
  - `"ceiling"`: **HARD RULES (throws validation error if violated):**
    1. Must be `>= 0.12 m` inside all `floorPolygon` walls.
    2. Must be `>= 0.12 m` away from any non-entrance obstacle whose `elev >= camera.height - 0.08`.
    3. `height` is typically `ceilingHeight - 0.15` (or `ceilingHeight - ceilingDrop`), `tilt` `35°`–`55°`.
- **`res`:** `1920` (2MP), `2560` (4MP), `3840` (8MP).
- **`fov`:** `60`–`115` degrees; **`range`:** `8`–`25` m.

---

## 6. Store & Shelf Density Requirements (Thiết kế cửa hàng & Mật độ xếp kệ)

A valid store preset must look like a **real, stocked, walkable retail space** — neither an empty warehouse with sparse scattered islands nor a cluttered maze with blocked aisles.

### 6.1 Fixture Coverage Ratio (Sales Floor Footprint Density)
Compute **Fixture Coverage Ratio** as:
`sum(w * h of non-partition, non-entrance fixtures on the monitored sales floor) / (monitored sales floor area in m²)`

| Store Scale | Monitored Area | Target Fixture Density | Acceptable Fixture Count | Warning Flags |
|---|---|---|---|---|
| **Small / Mini-mart** | `<= 80 m²` | **28% – 42%** | `14 – 28` obstacles | `< 22%` looks empty · `> 48%` congested |
| **Convenience / Medium** | `81 – 999 m²` | **30% – 45%** | `25 – 120` obstacles | `< 24%` sparse voids · `> 50%` tight circulation |
| **Supermarket / Hypermarket** | `>= 1,000 m²` | **35% – 48%** | `100 – 450+` obstacles (max `1,000`) | `< 28%` under-stocked · `> 52%` bottlenecked |

- Exclude `monitor: false` rooms (backrooms, restrooms, offices) when measuring retail display density.

### 6.2 Perimeter Wall Utilization
- **Target Coverage:** Stock **65% – 85%** of available non-glass, non-doorway interior perimeter wall segments (`wall-shelf`, `fridge`, `locked-cabinet`, `food-counter`, `snack-bar`).
- **Wall Offset:** Align perimeter shelves flush `0.03 – 0.05 m` off the wall line; avoid arbitrary random gaps or rotated corner steps.
- **Anti-Bare-Wall Rule:** Do not leave continuous solid sales-floor wall stretches `> 2.5 m` bare unless intentionally reserved for storefront glazing, dining/seating (`seating`), queue zones, or doorway swing clearance.

### 6.3 Aisle Widths, Cross-Aisles & Anti-Void / Anti-Clutter Rules
| Passage Type | Small / Medium (`< 1,000 m²`) | Supermarket / Hypermarket (`>= 1,000 m²`) | Hard Rules |
|---|---|---|---|
| **Main / Perimeter Trunk Aisle** | `1.2 – 1.8 m` | `2.2 – 3.5 m` | Must connect entrance, main gondola banks, cold wall, and POS smoothly. |
| **Secondary Gondola Aisle** | `1.0 – 1.4 m` | `1.6 – 2.4 m` | Clear edge-to-edge gap **never `< 0.9 m`** (only `0.85 m` max in tiny alcoves). |
| **Entrance Decompression Zone** | `>= 1.5 m` clear depth | `>= 2.2 m` clear depth | Never place gondolas, promos, or POS directly blocking the entrance path. |
| **POS Checkout & Queue** | Front `>= 1.2 m` · Behind `0.8 – 1.0 m` | Front `>= 1.6 m` · Behind `0.9 – 1.2 m` | Include `checkout-rack` in front/alongside POS queue when space permits. |
| **Cross-Aisle Breaks** | Every `6 – 8 m` of bay run | Every `10 – 12 m` of bay run | Break long gondola runs with `1.2 – 2.0 m` cross-aisles capped by flush `endcap`s. |

- **Anti-Void Rule:** Avoid unexplained empty central floor patches wider than **`3.5 × 3.5 m`** (small/medium) or **`5.0 × 5.0 m`** (supermarkets) outside lobby/decompression/dining zones. Populate open middle floor consistently with modular parallel `gondola` runs, `freezer` chests, or `promo-island` tables.

### 6.4 Shelf Arrangement Rhythm, Sightlines & Zoning
- **Modular Pitch Alignment:** Place parallel center `gondola` bays along the dominant building axis (`angle: 0` or `90`, or rotated cleanly to match angled wings) with **consistent row pitch** (`shelf depth + uniform aisle width`, e.g., `0.8 + 1.2 = 2.0 m`) and **flush end-caps (`endcap`)** (`0.02 – 0.05 m` gap). Avoid unaligned diagonal islands or scattered boxes.
- **Vertical Sightlines (`elev`):**
  - In stores with `ceilingHeight <= 3.8 m`, keep central `gondola`, `freezer`, and `promo-island` heights at **`elev <= 1.5 – 1.6 m`** so wall/corner cameras see over the tops into adjacent aisles.
  - Keep tall **`1.8 – 2.1 m`** fixtures (`wall-shelf`, `fridge`, `locked-cabinet`) on outer walls and partitions rather than in the center of small stores.
- **Logical Retail Zoning:**
  - **Front / Near Exit:** `pos` + `checkout-rack`, `basket-stand`, `atm`, `locked-cabinet` (tobacco/alcohol/high-value), and `seating` / `snack-bar` near windows.
  - **Center Grid:** Modular `gondola` runs + `endcap` promotions + `promo-island` / `freezer` chests.
  - **Rear / Side Perimeter:** `fridge` / walk-in coolers and enclosed `monitor: false` backroom/storage/WC with `partition` + privacy `entrance`.

### 6.5 Multi-Floor Store Layout & Density (`floorCount >= 2` or `floors`)
- **Unified Multi-Floor Building & Alignment:** Multi-floor presets load all floors simultaneously into a unified 3D building (`y` spacing = `ceilingHeight + 0.154 m` slab gap). Mirror `floors[0]` with the root floor's dimensions, polygon, rooms, obstacles, and cameras. Keep `stairs` and vertical structural `column`s aligned at **identical `(x, y, w, h, angle)`** across connected floors.
- **Staircase Continuity & Auto-Openings:** Include at least one `fixture: "stairs"` per connected floor with **`>= 1.2 m`** unobstructed landing clearance at entry/exit ends and `wall`/`ceiling` camera coverage over the stairwell. Ascending flights automatically span `ceilingHeight + 0.154 m`, and upper floors (`Tầng 2+`) automatically punch stairwell floor/ceiling openings at those coordinates.
- **Upper Floor Role & Density:** Omit street-level `entrance` doors on `Tầng 2+` (keep only interior privacy doors for closed BOH/restroom rooms). Target **`25% – 40%`** fixture coverage with upper-floor merchandise (`gondola`, `wall-shelf`, `promo-island`, `locked-cabinet`, `seating`/`chair`, `locker`, or partition-enclosed storage).

---

## 7. Spatial Design Checklist & Anti-Patterns (Read Carefully!)

1. **Store Domain Only:** OptiCam Studio is strictly for **convenience stores, mini-marts, pharmacies, supermarkets, and hypermarkets**. Do **not** generate unrelated venues (milk-tea shops, cafes-only, restaurants, gyms, etc.).
2. **Zero Rotated (OBB/SAT) Overlaps:** Never overlap two `obstacles` (even by `0.01 m`). Always compute **true rotated bounding boxes** around center `(x + w/2, y + h/2)` for `angle != 0` (especially `90°`/`270°` rotated counters/shelves near `seating` & `chair`s), not just axis-aligned AABB.
3. **Strict Polygon & Chamfer Bounds:**
   - Every rotated corner of every obstacle must lie **strictly inside** `[0..widthM, 0..heightM]` AND inside `floorPolygon`.
   - On **chamfered / angled boundary edges** (e.g. `45°` or `135°` storefront doors/windows), nudge the obstacle `0.02–0.05 m` inward from the sloped edge so rotated corners never poke `1 cm` outside the polygon (while keeping `entrance` within `0.22 m` of the edge so 3D splits the outer wall).
4. **Flush Partition Alignment (Zero Crooked Steps or Gaps):**
   - All wall segments, privacy doors, and built-in walk-in coolers (`8 Door Cooler`) along a room boundary must share the exact same thickness (e.g. `0.16 m`) and exact edge coordinates (`0 cm` notches, steps, or gaps).
5. **Enclosed Backrooms & Restrooms — NO Doorless Rooms:**
   - **Never** create a `partition`-enclosed room (`ROOM-WC`, `ROOM-STORAGE`, `ROOM-OFFICE`, `ROOM-COLD`, `ROOM-BRK`) without an `entrance` door! Either give it a proper non-glass privacy `entrance` door (`riskWmax: 1`) or remove the sealed room entirely.
   - Any back-of-house corridor leading to storage/office must also be covered by a `monitor: false` room polygon and closed off by a partition + privacy door so DORI grading cells never leak behind the door.
   - Inside a restroom, place the `Toilet` and `Bồn rửa WC` (`fixture: "food-counter"`, NEVER `chair`/`seating`) against the **back/side wall**, never blocking the doorway!
6. **Tables (`seating`), Chairs (`chair`), & No Orphan Stools:**
   - `seating` tables render **only the table** in 2D and 3D. Always add separate `chair` obstacles (`0.46×0.46×0.55 m` for chairs with backrest; `<= 0.44 m` for bar stools) `0.06–0.10 m` from the table, rotated (`0/90/180/270`) to face **into** the table.
   - Never leave orphan/floating `chair` stools with no table or counter next to them.
7. **POS Counter Ergonomics:**
   - Never place `type: "pos"` directly blocking the main entrance, and never use `type: "pos"` for hot-food/coffee bars.
   - Leave `0.8–1.0 m` behind the counter for the cashier, and orient the counter facing the store floor (not into a wall).
8. **Clean Merchandise-Only Shelf Labels:**
   - Name retail shelves cleanly by merchandise/category (`"Mì gói & phở"`, `"Snack & khoai tây chiên"`, `"Chăm sóc cá nhân"`), without redundant numbered prefixes (`"Kệ 5 Bắc (Mì gói & phở)"`).
9. **People & Walkways Clearance:**
   - `canPlacePerson` enforces **`0.28 m`** clearance (`PERSON_FOOTPRINT_RADIUS = 0.28 m`, **`MAX_PEOPLE = 250`** per floor) against walls/fixtures, while allowing shoppers to sit on seatable `chair` or waiting bench `seating` fixtures (`isSeatableFixture`). Keep standing `people` outside `monitor: false` rooms and keep every point along `walkways` at least `>= 0.28 m` clear of obstacles.
10. **Preset Picker Grouping:** Presets (`34` built-in stores, `28 m²` to `10,000 m²`) are sorted ascending by floor area and grouped into `Nhỏ (≤80 m²)`, `Vừa (81–999 m²)`, and `Đại siêu thị (≥1.000 m²)`, with a corner badge showing floor count (`N tầng`).

---

## 8. Pre-Flight Self-Validation Checklist (Verify Before Outputting JSON)

Before returning a preset JSON, verify all of the following:
- [ ] Valid strict JSON (complete file, no trailing commas, no truncation) and `pixelsPerMeter` within `30..120`.
- [ ] `name` follows `<Shape/Structure> <Area> m²` (matches actual `floorPolygon` area).
- [ ] Every `rooms[*].riskWeight` is `1`; all `monitor: false` rooms are enclosed with partitions + privacy doors (`riskWmax: 1`).
- [ ] **Density & Aisle Check:** Fixture coverage ratio falls inside target band (**28–42%** small, **30–45%** medium, **35–48%** supermarket); perimeter solid walls **65–85%** utilized; all aisles `>= 0.9 m` (main `>= 1.2 m`); no central dead voids `> 3.5 × 3.5 m`.
- [ ] **Shelf Arrangement Check:** Parallel `gondola` banks share uniform pitch and flush `endcap`s; center shelves keep `elev <= 1.5–1.6 m` below ceiling sightlines; zero long unbroken runs (`> 8 m` medium / `> 12 m` supermarket).
- [ ] **Multi-Floor Check (if `floorCount >= 2` or `floors` present):** Connected floors share identical `stairs` coordinates with `>= 1.2 m` landing clearance; upper floors omit street-level entrances.
- [ ] Zero rotated OBB/SAT overlaps across all `obstacles`.
- [ ] All 4 rotated corners of every obstacle fit inside `[0..widthM, 0..heightM]` and `floorPolygon`.
- [ ] Every `ceiling` camera is `>= 0.12 m` inside `floorPolygon` and `>= 0.12 m` away from tall obstacles (`elev >= camera.height - 0.08`).
- [ ] Zero `people` (`<= 250` per floor) collide with non-seatable obstacles, and zero `walkways` points collide with any obstacle.

---

## 9. Minimal Valid Example

```json
{
  "version": "1.1",
  "name": "Chữ nhật 60 m²",
  "widthM": 10,
  "heightM": 6,
  "gridM": 0.5,
  "pixelsPerMeter": 68,
  "targetHeight": 1.6,
  "ceilingHeight": 3.2,
  "description": "Cửa hàng tiện lợi 10×6 m chuẩn với 2 dãy kệ, quầy thu ngân và tủ mát.",
  "rooms": [
    {
      "id": "ROOM-MAIN",
      "name": "Khu bán hàng",
      "kind": "retail",
      "polygon": [[0, 0], [10, 0], [10, 6], [0, 6]],
      "monitor": true,
      "riskWeight": 1,
      "doriTarget": "recognize"
    }
  ],
  "obstacles": [
    { "id": "entry", "type": "entrance", "label": "Main Entrance", "x": 4.2, "y": 5.82, "w": 1.6, "h": 0.18, "elev": 2.4, "angle": 0 },
    { "id": "pos-1", "type": "pos", "label": "Quầy thu ngân", "x": 1.2, "y": 4.2, "w": 2.0, "h": 0.9, "elev": 1.1, "angle": 0 },
    { "id": "ws-n1", "type": "shelf", "fixture": "wall-shelf", "label": "Đồ khô & gia vị", "x": 0.5, "y": 0.04, "w": 2.4, "h": 0.45, "elev": 1.8, "angle": 0, "riskCategory": "standard" },
    { "id": "gondola-1", "type": "shelf", "fixture": "gondola", "label": "Bánh kẹo & snack", "x": 4.5, "y": 2.2, "w": 2.4, "h": 0.8, "elev": 1.5, "angle": 0, "riskCategory": "standard" },
    { "id": "fridge-1", "type": "shelf", "fixture": "fridge", "label": "Nước giải khát", "x": 7.8, "y": 0.04, "w": 2.0, "h": 0.7, "elev": 2.1, "angle": 0, "riskCategory": "standard" }
  ],
  "cameras": [
    { "id": "CAM-01", "x": 0.2, "y": 5.8, "pan": 315, "fov": 90, "res": 2560, "range": 12, "height": 2.6, "tilt": 22, "mount": "wall", "model": "Dome IP 4MP (2560px)", "target": "Thu ngân & Cửa chính" },
    { "id": "CAM-02", "x": 9.8, "y": 0.2, "pan": 135, "fov": 90, "res": 2560, "range": 12, "height": 2.6, "tilt": 22, "mount": "wall", "model": "Dome IP 4MP (2560px)", "target": "Tủ mát & Kệ giữa" }
  ],
  "walkways": [
    { "label": "Lối đi chính", "points": [[5.0, 5.5], [5.0, 3.6], [8.5, 3.6]] }
  ],
  "people": [
    { "id": "PERSON-01", "x": 5.0, "y": 4.0 }
  ],
  "risk": {},
  "riskStrokes": []
}
```
