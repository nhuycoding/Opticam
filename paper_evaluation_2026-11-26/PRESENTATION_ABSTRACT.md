# OptiCam-Retail: Executive Summary & Presentation Reference (`v2`, 2026-11-30)

> **Document Versions**
> - **Store Owners / Practical Guide:** [`ABSTRACT_CUSTOMER.md`](./ABSTRACT_CUSTOMER.md) — Plain explanation of 2-step workflow (`50–2,000 m²`), fixed standards (`5:3:1`, `95% / 80% / 80%`), and 3D blind-spot checks.
> - **Technical / Professor Defense:** [`ABSTRACT_PROFESSOR.md`](./ABSTRACT_PROFESSOR.md) — Exact 3D math, `kpi_hybrid` equations, CRAVED OLS (`R² = 0.9941`), MILP bounds, Roache GCI, and non-parametric proofs.
> - **Complete Audit & Data Tables:** [`COMPREHENSIVE_EVALUATION_OVERVIEW.md`](./COMPREHENSIVE_EVALUATION_OVERVIEW.md) | [`PAPER_COMPARISON_REPORT.md`](./PAPER_COMPARISON_REPORT.md) | [**Glossary**](../GLOSSARY.md)

> **Core Quantitative Summary (NCKH)**
> **OptiCam v2** solves 3D CCTV placement in **`~0.1–0.23 s`** (small/mid stores) and **`~1.06 s`** (`2,000 m²`, `100` cameras) using shared 3D raycasting at **face height (`1.6 m`)** and **hand height (`1.0 m`)**, IEC 62676-4 DORI clarity tiers, CRAVED risk weighting, and Two-Stage `kpi_hybrid` + spatial anti-crowding.
> - **vs. Literature (`50` small unseen stores, `K=4`):** Wins **`50–0–0`** (`p < 1e-6`), passing **`100%` (`50/50`)** at `K=4` and **`98%` (`49/50`)** at `K=3` (`2.48–2.57` avg cameras vs. `8.3–43.0` in baselines), reaching **`98.8%–99.2%`** of exact HiGHS MILP optimality (`400–670×` faster).
> - **Full `v2` Benchmark (`23` unique present layouts up to `2,000 m²`, `5×24 = 120` perturbed folds, `5×50 = 250` unseen multi-scale stores):** Compulsory `1.0 m` (`>= 80%`) + aisle anchors + tuned hinges achieve **`95.7%` (`22/23`)** Red/Yellow pass and **`91.3%` (`21/23`)** 3-KPI pass on present layouts (cutting head-only blind spots `12.50% -> 4.36%`), and **`94.0%` (`235/250`)** 3-KPI pass across unseen cohorts (**`100%` = `30/30` on `600–2,240 m²` stores**, `p_holm < 1e-6` on hand protection).

---

## 1. Problem Formulation: Why Standard CCTV Tools Fail

Most published algorithms fail retail security requirements for three structural reasons:

```mermaid
flowchart LR
    P["Retail Store: 1.1m POS Counter + 1.8m Tall Shelves + Entrances"] --> E1["Erdem-06 & Aziz-24 (2D Only)"]
    P --> E2["Kim-19 (Binary Coverage, No PPM)"]
    P --> E3["Wang-13 (Dense Sensor Relaxation)"]
    P --> OC["OptiCam v2 (3D Dual-Height + Risk + DORI)"]

    E1 --> F1["Treats 1.1m counter as full-height wall -> Blind POS placement (6–24% pass)"]
    E2 --> F2["Treats blurry 10m corners (>=25 PPM) as covered -> Fails Face-ID (0% pass)"]
    E3 --> F3["Requires 22–43 cameras -> Impractical cost for retail"]
    OC --> F4["Looks OVER 1.1m desk at 1.6m faces AND down narrow aisles at 1.0m hands -> 94–100% pass"]
```

---

## 2. Benchmark vs. Literature Baselines *(Unseen `N = 50`, `50–80 m²`, 4 MP Dome Camera)*

*(Pass criterion: `Red >= 95%` at `>= 250 PPM` and `Yellow >= 80%` at `>= 125 PPM`.)*

### A. Fixed Budget: `K = 4` Cameras (`50` Unseen Stores)
```text
OptiCam kpi_hybrid (Live)   [████████████████████] 100% (50/50)  |  115 ms   <-- Zero failures
OptiCam Hybrid (Previous)   [████████████████░░░░]  80% (40/50)  |   74 ms
OptiCam Wall-Only           [█████████████░░░░░░░]  66% (33/50)  |   67 ms
Manual 4-Corners            [███████░░░░░░░░░░░░░]  36% (18/50)  |   manual
Aziz et al. (2024 GA)       [█████░░░░░░░░░░░░░░░]  24% (12/50)  | 1508 ms
Wang et al. (2013 SOCP-U)   [██░░░░░░░░░░░░░░░░░░]   8%  (4/50)  | 1119 ms
Erdem & Sclaroff (2006)     [█░░░░░░░░░░░░░░░░░░░]   6%  (3/50)  | 2370 ms
Kim et al. (2019 GA)        [░░░░░░░░░░░░░░░░░░░░]   0%  (0/50)  |   96 ms
```

### B. Tight Budget: `K = 3` Cameras (`50` Unseen Stores)
```text
OptiCam kpi_hybrid (Live)   [███████████████████░]  98% (49/50)  |  98.0% Red Face-ID
OptiCam Hybrid (Previous)   [████████░░░░░░░░░░░░]  38% (19/50)  |  89.2% Red Face-ID
OptiCam Wall-Only           [████░░░░░░░░░░░░░░░░]  22% (11/50)  |  84.3% Red Face-ID
All 4 Reference Papers      [█░░░░░░░░░░░░░░░░░░░]  0–6% (0-3)   |  56–69% Red Face-ID
```

### C. Minimum Hardware to Satisfy Security KPIs (`Min-K`)
```text
OptiCam Live (T2 + T3)      [██▌]     2.48–2.57 cams avg  (Smallest hardware cost)
OptiCam Previous (Ded-K)    [███▊]    3.72–4.00 cams avg
Erdem-06 Set Cover          [█████████]  8.29–10.00 cams
Wang-13 Sparse SOCP         [█████████████████████████]  22.14–43.00 cams
```

---

## 3. Empirical Justification of Risk Weights `(5, 3, 1)` & CRAVED Catalog

Every weight follows an explicit decision structure grounded against over-fitting and uniform weighting:

```text
+-------------------------------------------------------------------+
|  RED ZONE   (W = 5.0) : POS Counters & Entrances                  | -> Face ID   (>= 250 PPM, F=1.00)
|  YELLOW     (W = 3.0) : Merchandise Shelves (High=4.5, Bulky=1.8) | -> Recognition (>= 125 PPM, F=0.75)
|  FLOOR      (W = 1.0) : Open Walkways                             | -> Detection  (>= 25 PPM,  F=0.20)
+-------------------------------------------------------------------+
```

```mermaid
flowchart LR
    U["Uniform (1, 1, 1): Ignores POS"] --> M["OptiCam (5, 3, 1): Balanced"] --> T["Extreme (12, 3, 1): Starves Aisles"]
    U -. "K=4 Pass drops 80% -> 40% (K=3: 4%)" .-> M
    M -. "Equivalent to Nelder-Mead (6.78, 3.46) within +-0.35% (TOST p=0.0007)" .-> T
```

- **Saaty AHP Consistency:** Mapping `[5, 5, 4.5, 3, 1.8, 1]` yields `CR = 0.0066 < 0.10`.
- **CRAVED OLS Fit (`16` Product Categories, `v2` Audit):** Regressing shelf `wmax ∈ [1.6, 4.8]` onto the 6 CRAVED scores `(C, R, A, V, E, D) ∈ {1..5}^6` yields **`R² = 0.9941` (`RMSE = 0.0842`, Spearman `ρ = 0.9859, p = 2.81e-12`)**.
- **Shelf & Cutoff Bounds:** `w_high = 4.5` ranked `#1` across all grid candidates; `RISK_RED_THRESHOLD = 4.0` preserves `100.0%` recall of choke-point zones.

---

## 4. Coarse-to-Fine Threshold Proofs (`0 → 10 → … → 100%`, then `1%` Zoom)

Why fixed targets **`95% Red`**, **`80% Yellow`**, and **`80% Compulsory 1.0 m Hands`** — instead of guessing or asking users to input `%`? Every threshold is proven on **all `23` distinct present layouts (`data_samples/`) + `50` unseen multi-scale stores** via a two-stage sweep:
1. **Stage A (Coarse `0–100%`, step `10%`)** locates the transition zone where Capex stops being flat and begins spiking.
2. **Stage B (Fine `1%` Zoom)** pinpoints the **Kneedle elbow** and checks **TOST equivalence** (`margin = ±0.08` budget ratio).

### A. Red Zone Target `τ_Red` (`>= 250 PPM`, `τ_Yel=80%, τ_Hand=80%`)
*Stage A Coarse (`0 -> 100%`, `23` Present Layouts / `50` Unseen):*
```text
τ_Red (%)    0    10   20   30   40   50   60   70   80    90    100
Min-K (22) 3.23 3.23 3.23 3.23 3.23 3.23 3.23 3.23 3.23  3.23  5.96  (8.7% Infeasible!)
Ratio (23) 0.77 0.77 0.77 0.77 0.77 0.77 0.77 0.77 0.77  0.79  1.55  <-- Cliff sits in [90..100%]
Ratio (50) 0.64 0.64 0.64 0.64 0.64 0.64 0.64 0.65 0.65  0.69  1.31  (16.0% Infeasible!)
```
*Stage B Fine `1%` Zoom (`88% -> 100%`):*
```text
τ_Red (%)    88    90    92    93    94    [95]    96     97     98     99    100
Min-K (22)  3.23  3.23  3.23  3.23  3.27  [3.36]  4.14   4.46   4.96   5.59   5.96
Ratio (23)  0.78  0.79  0.79  0.79  0.81  [0.83]  1.04   1.12   1.28   1.42   1.55
Unseen (50) 4.13  4.17  4.21  4.23  4.38  [4.69]  6.19   6.85   7.50   8.08   8.60  (Infeas: 0% -> 16%)
                                            ^
                   EXACT Kneedle 1% Elbow on BOTH Present-23 (0.364) & Unseen-50 (0.306), TOST p = 0.000
```
- **Finding:** **`95%`** sits exactly on the Kneedle peak (`0.0%` infeasible). Stepping from `95% -> 96%` spikes camera demand by **`+0.77` cams** (`Present-22`) and **`+1.50` cams** (`Unseen-50`).

### B. Yellow Shelf Target `τ_Yellow` (`>= 125 PPM`, `τ_Red=95%, τ_Hand=80%`)
*Stage A Coarse (`0 -> 100%`):*
```text
τ_Yel (%)    0    10   20   30   40   50   60   70   [80]   90    100
Min-K (22) 3.36 3.36 3.36 3.36 3.36 3.36 3.36 3.36 [3.36] 3.68  7.09  (26.1% Infeasible!)
Ratio (23) 0.83 0.83 0.83 0.83 0.83 0.83 0.83 0.83 [0.83] 0.90  1.81  <-- Bend in [80..95%]
Min-K (50) 4.67 4.67 4.67 4.67 4.67 4.67 4.67 4.67 [4.69] 5.02  6.38
```
*Stage B Fine `1%` Zoom (`70% -> 95%`):*
- `70% -> 81%`: **zero marginal hardware cost** on Present-23 (`3.364` cams, `0.8319` ratio, `0.0%` infeasible); `80%` is **`TOST`-equivalent** to the fine Kneedle elbow (`84%`, `Δratio = -0.011, p = 0.00004` on Present-23; `p = 0.0000` on Unseen-50).
- Above `85% -> 95% -> 100%`, Capex climbs steadily (`3.46 -> 4.00 -> 7.09` cams, `26.1%` infeasible). **`80%`** is the highest zero-penalty shelf standard.

### C. Compulsory 1.0 m Hand Target `τ_Hand` (`>= 62.5 PPM` on `W >= 3`, `τ_Red=95%, τ_Yel=80%`)
*Stage A Coarse (`0 -> 100%`):*
```text
τ_Hand (%)   0    10   20   30   40   50   60   70   [80]   90    100
Min-K (22) 3.09 3.09 3.09 3.09 3.09 3.09 3.14 3.18 [3.36] 3.91  8.77  (52.2% Infeasible!)
HeadOnly%  15.4 15.4 15.4 15.4 15.4 15.4 14.5 13.6 [11.1]  5.9   0.4  <-- Blind-zone drop per cam
Min-K (50) 4.58 4.58 4.58 4.58 4.58 4.58 4.58 4.63 [4.69] 4.96  7.04
```
*Stage B Fine `1%` Zoom (`65% -> 95%`):*
- Under `v1` baseline solver, Kneedle peaks at **`80%` (Presets) / `81%` (Unseen)** directly before the `+0.50`–`+0.52` extra-camera jump at `86–90%`.
- Under `v2` tuned solver, `0% -> 80%` reduces Head-Only occlusion from `15.4% -> 11.1%` (`Min-K`) with `0.0%` infeasibility and remains **`TOST`-equivalent** to the local elbow (`85–86%`, `p = 0.0447` Present-23, `p = 0.0000` Unseen-50), whereas `90–100%` drives `Min-K` to `3.91–8.77` and `52.2%` infeasibility. Therefore **`80%` is fixed as the standard compulsory 1.0 m KPI gate** (removing arbitrary manual `%` guessing).

---

## 5. System Architecture Contribution Breakdown & Exact MILP Optimality (`HiGHS`)

### A. Cumulative Gain Across `50` Unseen Small Stores (`K = 4`, Literature Protocol)
```text
1. Random Placement              [░░░░░░░░░░░░░░░░░░░░]   0% KPI pass
2. Manual 4 Corners              [███████░░░░░░░░░░░░░]  36% KPI pass
3. + Uniform Grid Search         [████████░░░░░░░░░░░░]  40% KPI pass
4. + Risk Weights (5,3,1) Greedy [██████████▍░░░░░░░░░]  52% KPI pass
5. + Wall + Ceiling Hybrid Pool  [█████████████░░░░░░░]  66% -> 80% (+28% from 3-pass local swaps)
6. + Two-Stage kpi_hybrid        [████████████████████] 100% KPI pass
```

### B. Cumulative Upgrade Across All `23` Distinct Present Layouts (`50–2,000 m²`, Compulsory `Red+Yel+Hand`)
```text
hybrid_prev (DualHeight OFF)     [██████████▍░░░░░░░░░]  52.2% (12/23) | HeadOnly: 12.50% | Hand: 85.7%
kpi_prev_v1 (DualHeight v1)      [█████████████████▍░░]  87.0% (20/23) | HeadOnly:  6.60% | Hand: 91.9%
kpi_v2_tuned (Current Prod v2)   [██████████████████▎░]  91.3% (21/23) | HeadOnly:  4.36% | Hand: 93.8% (RY: 95.7%)
```

### C. Optimality Gap & Grid Convergence (`Phase 3`)
- **HiGHS Exact Global MILP (`51` cases):** `OptiCam` achieves **`99.19%`** of exact global MILP optimum on Dev (`min 96.68%`) and **`98.82%`** on Held-Out (`min 95.51%`), running **`400×–672×` faster** (`15–148 ms` vs `4.5–40.3 s`).
- **Roache Grid Convergence (`1.00 / 0.50 / 0.25 / 0.10 m`):** Continuous `0.10 m` audit (`~4,913` pts) confirms `0.50 m` solutions match or beat finer `0.25 m` pools (`0.0` to `+4.2 pp`).

---

## 6. Evolution From `v1` to `v2` (`2026-11-26` → `2026-11-30`)

```mermaid
flowchart LR
    B["v1 Solver (<= 20 cams, <= 108 m2, Soft 1.0m)"] --> U1["Phase 4: Graded Dual-Height (8/18 -> 17/18 Preset Pass)"]
    U1 --> U2["v2 Scale Fix: Optical Bucketing + K>=4 Pool Floor + Spread (2,000 m2, K=100 in 1.06s)"]
    U2 --> U3["v2 Hand Optimization: Aisle-Midpoint Anchors + yfs=0.65, lamH=0.85, lamHO=0.35, lamR=2.0"]
    U3 --> U4["v2 Compulsory Gate: Fixed Tầm tay >= 80% in Scorecard & Min-K"]
    U4 --> R["v2 Verified: 91.3% 3-KPI on 23 Layouts, 94.0% on 250 Unseen (100% Mega Stores)"]
```

1. **Graded 1.0 m Hand Check vs Binary Cliff:** Naive `125 PPM` floor cutoff collapsed Preset pass rate from `17/18` (`94.4%`) to `8/18` (`44.4%`) behind `1.1 m` counters. 4-tier partial credit (`>=125 -> 1.0`, `>=62.5 -> 0.85`, `>=25 -> 0.50`, `<25 -> 0.00`) restored KPI pass rates while isolating head-only aisle blind spots.
2. **High-`K` (`K = 4..100`) Anti-Crowding & Pool Fix (`EXP 24 · 2,000 m²`):** Multi-profile preset splitting + `gridMaxStep` collapse previously trapped `K=100` at `55` corner cameras (`1` ceiling). Optical-class bucketing (`fov/30°`, `range/5 m`), `minPerPool = max(240, K*5)` for `K >= 4`, anchor-preserving grid spacing, and quadratic spatial spread (`crowdRadius`, `hardSep`) distribute all **`100` cameras** (`80` ceiling + `20` wall, `2.11 m` min spacing, `98.8%` Red, `99.7%` Yellow) in **`1.06 s`** (`TS`).
3. **Aisle-Midpoint Anchors + Head-Only Hinge (`v2` Tuning):** Injecting `0.6–2.4 m` corridor midpoints + tuning `(redShare=0.65, yelShare=0.65, λ_Hand=0.85, λ_HeadOnly=0.35, λ_Red=2.0, λ_Yel=1.0)` cut head-only occlusion by **`34%–36%`** across presets and stress folds.

---

## 7. `v2` Multi-Scale Validation (`5 × 24 = 120` Stress Folds & `5 × 50 = 250` Unseen Stores)

| Benchmark Cohort (`Base v2` -> `Tuned v2`) | Metric | `Base v2` | `Tuned v2` | Delta & Statistical Proof |
|---|---|---:|---:|---|
| **23 Unique Present Layouts (`N=23`)** | All-3-KPI Pass (`RY` Pass) | `87.0%` (`91.3%`) | **`91.3%` (`95.7%`)** | `+4.3 pp`, HeadOnly `6.60% -> 4.36%` (`-33.9%`) |
| **`5 × 24` Perturbed Presets (`N=120`)** | `1.0 m` Hand / Head-Only ↓ | `92.01%` / `6.42%` | **`94.29%` / `4.13%`** | `+2.28 pp` (`r=+0.85`), `-35.7%` HeadOnly (`p_holm < 1e-6`), Weighted `TOST p=0` |
| **`5 × 50` Unseen Multi-Scale (`N=250`)** | All-3-KPI Pass (`Red+Yel+Hand`) | `90.80%` (`227/250`) | **`94.00%` (`235/250`)** | `12–4` discordant; **5/5** unseen cohorts ↓ `Min-K` |
| **`5 × 50` Unseen Multi-Scale (`N=250`)** | `1.0 m` Hand / Head-Only ↓ | `96.34%` / `5.46%` | **`98.13%` / `4.31%`** | `+1.79 pp` (`167/57/26`, `r=+0.80`, `p_holm < 1e-6`), Weighted `TOST p=0` |
| **Unseen Mega Stores `600–2,240 m²` (`N=30`)** | All-3-KPI Pass (`K=24..100`) | `90.0%` (`27/30`) | **`100.0%` (`30/30`)** | `+10.0 pp`, Hand `99.63%` (`25/5/0`, `r=1.0, p=1.8e-5`), Red `+0.61 pp` |

---

## 8. Defense Q&A Summary

- **"Why `(5, 3, 1)` and CRAVED weights instead of equal weights?"**  
  Equal weights `(1, 1, 1)` halve `K=4` KPI pass (`80% -> 40%`); `(5, 3, 1)` aligns with AHP (`CR = 0.0066`), CRAVED shelf profiles correlate with 6 theft dimensions at `R² = 0.9941`, and continuous Nelder–Mead tuning (`6.78, 3.46`) is statistically equivalent (`TOST p = 0.0007`).
- **"Why `95%` Red, `80%` Yellow, and fixed `80%` 1.0 m Hands instead of `100%` or user-editable `%`?"**  
  Two-stage `0–100%` (`10%` step) + `1%` zoom sweeps across all `23` present layouts and `50` unseen stores prove `95%` Red is the exact Kneedle elbow (`p = 0.000`, avoiding `+0.77–1.50` cam spike at `96%`), while `80%` Yellow and `80%` Hands sit at the zero-penalty / Kneedle bend before `86–100%` forces `26%–52%` of stores infeasible. Locking `80%` preserves a uniform, evidence-backed standard.
- **"Does OptiCam beat academic baselines and scale to large stores?"**  
  Yes: `50–0–0` (`p < 1e-6`) against `Erdem-06`, `Aziz-24`, `Kim-19`, and `Wang-13` (`98.8%–99.2%` of HiGHS MILP at `400–670×` speedup), scaling smoothly to `100` distributed cameras (`2,000 m²`, `1.06 s`) with `100%` (`30/30`) pass rate on `600–2,240 m²` unseen supermarkets.
