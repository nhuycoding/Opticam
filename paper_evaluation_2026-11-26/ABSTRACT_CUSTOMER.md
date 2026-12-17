# OptiCam Guide (`v2`): 3D CCTV Planning & Why Every Threshold Is Used

> **Summary**
> **OptiCam** converts any store floor plan (`50 m²` shop to `2,000 m²` supermarket) into a 3D-checked camera layout in **`~0.1–1.1 s`**.
> Tested on **`23` unique store templates (`24` files)**, **`120` perturbed test runs**, and **`250` brand-new unseen stores**, OptiCam reaches **`95.7%` Red+Yellow pass** (`22/23` real templates), **`94.0%` 3-KPI pass** across `250` unseen stores (**`100%` on `600–2,240 m²` supermarkets**), and cuts `1.0 m` shelf blind spots by **`34%–36%`** with fewer cameras (`2.48–3.36` avg on small shops). *(Terms explained in [**Glossary**](../GLOSSARY.md); technical math in [`PRESENTATION_ABSTRACT.md`](./PRESENTATION_ABSTRACT.md).)*

```text
Quick Key (3 Core Security Terms)
- PPM (Pixels Per Meter) : Image sharpness at the target (250 = crisp face ID, 125 = hands/items, 62.5 = motion).
- Dual-Height (1.6m + 1.0m): Checks BOTH face height (1.6m) AND hand/product height (1.0m) along the same 3D line of sight.
- Head-Only Blind Spot    : Amber stripes on the map — a camera sees someone's head (1.6m), but a tall shelf blocks hands (1.0m).
```

---

## 1. Why Guesswork & 2D Planners Fail

```mermaid
flowchart LR
    S["Real Store: 1.1m POS Counter + 1.8m Tall Shelves + Doors"] --> A["Manual 4 Corners"]
    S --> B["Flat 2D Tools (Academic Papers)"]
    S --> C["OptiCam v2 (3D + Dual-Height)"]

    A --> A1["Blocked by shelves or misses tills (36% pass on K=4)"]
    B --> B1["Treats 1.1m desk as full-height wall OR ignores PPM blur (0–24% pass)"]
    C --> C1["Sees OVER 1.1m desk at faces (1.6m) AND aims down narrow aisles at hands (1.0m) -> 94–100% pass"]
```

---

## 2. How the App Works (`2` Steps: `Mặt bằng` → `Kết quả`)

```mermaid
flowchart LR
    S1["Step 1: Mặt bằng (Setup)"] --> S2["Compute (0.1–1.1s)"] --> S3["Step 2: Kết quả (3D + KPI Audit)"]
    S1 -. "Templates (24 layouts, up to 2,000 m²), Fixtures, 16 CRAVED goods, Mounts + 1.0m Guard" .-> S2
    S2 -. "Stage 1: Cash/Doors (Red) -> Stage 2: Shelves/Hands (Yellow + 1.0m) -> Min-K / Spread" .-> S3
```

1. **Step 1 (`Mặt bằng`):**
   - Pick from **`24` templates** (`50 m²` shops to `2,000 m²` multi-room `EXP 24`) or draw custom rooms (`Rectangle`, `L-shape`, `Chamfer`, `Trapezoid`, `Freehand Polygon` up to `80 × 80 m`).
   - Add doors, POS desks, and `13` fixture types with **CRAVED** product tiers (`16` categories; flags high-risk goods placed on low `<= 1.0 m` shelves).
   - Pick camera count (`1` to `100+` cameras) or click **"Giảm cam theo KPI tối thiểu"**, keep **"Chống khuất tầm tay (1.0 m)"** enabled, and preview in **2.5D** or **3D** (including camera POV, **Walk / Freecam**, and live **Vùng quan sát** GPU shadow view).
2. **Step 2 (`Kết quả`):**
   - Grades your plan against **3 fixed compulsory KPI standards** when `1.0 m` guard is ON:
     1. **Vùng Đỏ (POS / Doors):** `>= 95%` at `>= 250 PPM` (`1.6 m`).
     2. **Vùng Vàng (Shelves):** `>= 80%` at `>= 125 PPM` (`1.6 m`).
     3. **Tầm tay 1.0 m (`W >= 3`):** `>= 80%` at `>= 62.5 PPM` (`1.0 m`).
   - Highlights any remaining **Head-Only** spots (`1.6 m` visible, `1.0 m` blind) with amber diagonal stripes, compares before/after + manual 4 corners, and exports the **Technical Camera Schedule** (ID, mount type, `(X, Y, Z)` coordinates, `Pan°`/`Tilt°`, lens specs, and DORI/KPI summary) to JSON/CSV/XLSX.

---

## 3. Why Every Number Is Fixed (Proven From `0% → 100%`, No User Guessing)

Instead of making store owners guess custom `%` goals, every rule was measured from `0%` to `100%` across **`23` unique store templates** (`50–2,000 m²`) and **`50` unseen stores**:

### A. Clarity Rules (`IEC 62676-4`) & Zone Weights (`5 : 3 : 1`)
| Zone / Clarity | Threshold | Weight | Real Meaning in Store | Proof Summary |
|---|---:|---:|---|---|
| **Cashier & Doors (`Red`)** | `>= 250 PPM` | `5.0` | Clear face ID & cash notes (`<= 1 m` core, fades to `2.5 m`) | Uniform `(1,1,1)` cuts `K=4` pass `80% -> 40%`; messy decimals give `<= 0.35%` diff (`TOST` equal) |
| **Standard Shelf (`Yellow`)** | `>= 125 PPM` | `3.0` | Hands picking items (`High CRAVED = 4.5`, `Bulky = 1.8`) | `16` goods categories fit 6 CRAVED theft scores at `R² = 0.9941` |
| **1.0 m Hand Check (`Obs`)** | `>= 62.5 PPM` | Graded | Guards hands at `1.0 m` without failing behind `1.1 m` tills | Naive binary `125 PPM` breaks `10/18` stores (`44.4%`); 4-step grading restores `91.3–95.7%` pass |
| **Walkways (`Green`)** | `>= 25 PPM` | `1.0` | General movement tracking (`< 25 PPM` = Blind) | Protects walkways after critical zones lock |

### B. Why `95% Red`, `80% Yellow`, and `80% 1.0 m Hands` (Measured `0 → 100%`)
Testing from `0% -> 10% -> ... -> 100%`, then zooming by `1%` steps shows why `100%` wastes hardware:

```text
Red Target:    0–90% -> 3.23 cams | [95% -> 3.36 cams, 0% fail] | 96% -> 4.14 cams (+0.78!) | 100% -> 5.96 cams (8.7% impossible)
Yellow Target: 0–80% -> 3.36 cams | [80% -> 3.36 cams, ZERO extra cost] | 90% -> 3.68 cams | 100% -> 7.09 cams (26.1% impossible)
1.0m Hand:     0–50% -> 3.09 cams | [80% -> 3.36 cams, cuts blind hands 15.4%->11.1%] | 90% -> 3.91 | 100% -> 8.77 (52.2% impossible!)
```

- **`95%` Red:** Stops just before the `96%–100%` wall-corner cliff (`+24% to +57%` extra cameras for `< 0.2 m²` corner slivers).
- **`80%` Yellow:** Highest threshold with **zero extra camera cost** vs `0–70%` (`3.36` avg).
- **`80%` Compulsory `1.0 m` Hand Guard:** Eliminates shelf hand blind spots right at the knee before `86–100%` forces `26%–52%` of stores impossible to satisfy.

---

## 4. Real Store Results (`v2`, Up to `2,000 m²` & `100` Cameras)

```mermaid
flowchart LR
    U1["50 Unseen Small Stores (K=3–4)"] --> R1["3 Cams: 98% Pass | 4 Cams: 100% Pass (Avg Min-K: 2.48 cams)"]
    U2["23 Real Present Layouts (50–2,000 m²)"] --> R2["95.7% Red+Yel Pass (22/23) | 91.3% All-3-KPI Pass | HeadOnly: 4.36% (-65%)"]
    U3["250 Unseen Multi-Scale (50–2,240 m²)"] --> R3["94.0% All-3-KPI Pass | 100% (30/30) Mega Stores | 100 Cams in 1.06s"]
```

- **Small Shops (`50–80 m²`):** `OptiCam` needs **`2.48–2.57` cameras** on average to pass security checks, vs **`8.3–10.0`** (academic Set-Cover tools) and **`22–43`** (dense warehouse tools).
- **Large Supermarkets (`600–2,240 m²`, up to `100` cameras):** Anti-crowding spacing keeps all `100` cameras evenly spread (`2.11 m` minimum gap, `80` ceiling + `20` wall on `EXP 24` in `1.06 s`, passing **`30/30 = 100%`** of unseen mega stores).
- **Robustness (`120` Stress Runs = `24 × 5`):** Shifting furniture `±0.25 m`, risk profiles, and lens angles across `5` stress batches keeps `1.0 m` hand protection at **`94.29%`** and limits Head-Only gaps to **`4.13%`** (`p < 1e-6`).
