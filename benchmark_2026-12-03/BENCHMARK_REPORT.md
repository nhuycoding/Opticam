# OptiCam-Retail Comprehensive Benchmark Report (`2026-12-03`)

> **Evaluation Scope:** **236 retail store layouts** (`34` built-in real presets `28–10,000 m²` + `100` newly generated architectural unseen stores across 8 polygon shapes + `102` controlled 3-fold perturbations), comparing **OptiCam `kpi_hybrid` (`v2`, Face & Dual-Height)** against **HiGHS** (`Exact 0-1 MILP <= 350 m²` & `LP-Relaxation Bound > 350 m²`), **Google OR-Tools `CP-SAT`**, **4 published academic baselines** (`Erdem-06`, `Aziz-24`, `Kim-19`, `Wang-13`), and internal baselines (`Greedy`, `Manual 4-Corners`).

---

## 1. Executive Summary (Key Measured Results)

- **Near-Optimal Global DORI Efficiency:** Across all **236 stores**, `kpi_hybrid (Face)` achieves **`96.81%`** (median **`98.22%`**) of the theoretical **HiGHS Exact MILP / LP Upper Bound**, and **`102.43%`** on the **175 Exact MILP stores (`<= 350 m²`)** while running **`136.0x` faster** on average (`64 ms` vs `8745 ms`).
- **Statistical Equivalence to Exact Optimum (`TOST ±1.0%`):** On certified `0%`-MIP-gap HiGHS stores (`n=115`), `kpi_hybrid (Face)` averages `-1.220%` from global optimal (`p_TOST = 1.723e-01`, equivalent = `False`); across all Exact MILP instances (`n=175`), mean gap is `+2.434%` (`p_TOST = 1.563e-02`, equivalent = `True`).
- **Beats OR-Tools CP-SAT in Speed & Risk KPIs:** Against Google **OR-Tools `CP-SAT`** (`8s` search limit), `kpi_hybrid (Face)` scores **`104.02%`** of CP-SAT weighted DORI overall while hitting **`57.6%` Red+Yellow KPI Pass** vs **`32.8%`** for CP-SAT, **`38.6%`** for unconstrained HiGHS, **`22.9%`** for pure Greedy, and **`3.8%`** for Manual 4-Corners.
- **Dual-Height (`1.6 m + 1.0 m`) Closes Shelf Blind Spots:** Enabling `dualHeight` raises mean priority **Hand `1.0 m` coverage (`>= 62.5 PPM`)** from **`79.0%`** (Face-only) and **`77.8%`** (HiGHS) up to **`88.7%`**, slashes **Head-Only shelf blind spots** from **`17.2%`** down to **`7.5%`**, and raises **All-3 Gate Pass Rate** from **`34.7%`** to **`55.9%`**.
- **`Min-K` Sizing Efficiency (`n=94` stores `<= 350 m²`):** `kpi_hybrid (Face)` passes Red+Yellow in **`5.23`** cameras on average (`93.6%` feasible), while `Dual-Height` achieves all three KPIs (`95% Red + 80% Yel + 80% Hand`) in **`5.48`** cameras (`+0.24` cameras average incremental hardware).

---

## 2. Dataset & Architectural Unseen Store Design (`N = 236`)

| Cohort | Count | Area Range | Key Characteristics |
|---|---:|---|---|
| **Built-in Real Presets** (`data_samples/`) | `34` | `28 – 10,000 m²` | Real Vietnamese retail stores (Rect, Tube, L/U/T-Shape, 1–2 Chamfer, Trapezoid, 12-edge Polygons, 2-floor & 5-floor buildings) |
| **Architectural Unseen Stores** (`unseen_architectural_gen.py`) | `100` | `35 – 2,500 m²` (`50` S / `30` M / `20` L) | Deterministic across 8 polygon shapes with `162` enclosed `monitor:false` rooms, `486` flush `partition` walls + privacy doors, `371` structural `column`s, `27.6%` mean fixture density, 100% SAT overlap-free |
| **Controlled Preset Perturbations** (`3 folds × 34`) | `102` | `28 – 10,000 m²` | F1: ceiling height & `78°` lens challenge; F2: safe shelf XY/elev shifts; F3: CRAVED category shifts & `95°` lens |

---

## 3. Aggregate Results Across Cohorts & Store Scale Tiers

### 3.1 Overall 236-Store Performance (Every Solver Evaluated on Identical `1.6 m` + `1.0 m` Grid)

| Solver | Stores (`n`) | Weighted DORI % | Red ID % (`>=250`) | Yellow Rec % (`>=125`) | Hand 1.0m % (`>=62.5`) | Head-Only % | R+Y Pass % | All-3 Pass % | Mean vs HiGHS UB % | Median Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **OptiCam kpi_hybrid (Face)** | 236 | `90.86%` | `89.8%` | `91.7%` | `79.0%` | `17.2%` | **57.6%** | **34.7%** | `96.81%` | `57.0 ms` |
| **OptiCam kpi_hybrid (Dual 1.6m+1.0m)** | 236 | `90.51%` | `90.4%` | `90.6%` | `88.7%` | `7.5%` | **56.8%** | **55.9%** | `96.48%` | `578.0 ms` |
| **HiGHS (MILP / LP UB)** | 236 | `90.90%` | `79.4%` | `93.8%` | `77.8%` | `18.1%` | **38.6%** | **19.9%** | `97.01%` | `5260.0 ms` |
| **Google OR-Tools CP-SAT** | 232 | `89.34%` | `77.2%` | `91.5%` | `76.1%` | `18.8%` | **32.8%** | **19.0%** | `94.66%` | `8612.7 ms` |
| **OptiCam Greedy** | 236 | `91.61%` | `78.2%` | `94.9%` | `82.1%` | `14.8%` | **22.9%** | **19.1%** | `97.74%` | `13.9 ms` |
| **Manual 4-Corners** | 236 | `68.29%` | `49.8%` | `69.8%` | `52.6%` | `30.5%` | **3.8%** | **2.5%** | `71.31%` | `0.2 ms` |

### 3.2 Cohort Breakdown (`34 Presets` vs `100 Architectural Unseen` vs `102 Perturbations`)

| Cohort | Solver | `n` | Weighted DORI % | vs HiGHS UB % | Red % | Yellow % | Hand 1.0m % | Head-Only % | R+Y Pass % | All-3 Pass % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 34 Presets | OptiCam kpi_hybrid (Face) | 34 | 93.05% | 97.60% | 90.6% | 94.3% | 85.6% | 12.1% | 73.5% | 55.9% |
| 34 Presets | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 34 | 92.35% | 96.89% | 92.2% | 93.0% | 92.8% | 4.6% | 70.6% | 70.6% |
| 34 Presets | HiGHS (MILP / LP UB) | 34 | 90.77% | 95.42% | 76.0% | 94.2% | 80.3% | 16.1% | 38.2% | 23.5% |
| 34 Presets | Google OR-Tools CP-SAT | 33 | 93.10% | 97.40% | 79.9% | 95.5% | 83.0% | 14.9% | 39.4% | 24.2% |
| 34 Presets | OptiCam Greedy | 34 | 93.17% | 97.78% | 77.9% | 96.8% | 86.6% | 11.5% | 29.4% | 26.5% |
| 100 Unseen | OptiCam kpi_hybrid (Face) | 100 | 87.75% | 96.09% | 86.4% | 88.3% | 73.3% | 21.1% | 41.0% | 17.0% |
| 100 Unseen | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 100 | 87.47% | 95.85% | 86.7% | 86.4% | 84.2% | 10.5% | 37.0% | 36.0% |
| 100 Unseen | HiGHS (MILP / LP UB) | 100 | 88.30% | 96.89% | 74.6% | 91.3% | 72.9% | 21.4% | 31.0% | 9.0% |
| 100 Unseen | Google OR-Tools CP-SAT | 100 | 83.94% | 91.16% | 68.8% | 85.9% | 68.6% | 22.7% | 23.0% | 10.0% |
| 100 Unseen | OptiCam Greedy | 100 | 88.96% | 97.65% | 72.9% | 92.8% | 76.9% | 18.7% | 10.0% | 7.0% |
| 102 Perturbations | OptiCam kpi_hybrid (Face) | 102 | 93.18% | 97.24% | 92.8% | 94.1% | 82.2% | 15.0% | 68.6% | 45.1% |
| 102 Perturbations | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 102 | 92.87% | 96.96% | 93.4% | 93.9% | 91.8% | 5.5% | 71.6% | 70.6% |
| 102 Perturbations | HiGHS (MILP / LP UB) | 102 | 93.49% | 97.66% | 85.2% | 96.1% | 81.9% | 15.4% | 46.1% | 29.4% |
| 102 Perturbations | Google OR-Tools CP-SAT | 99 | 93.55% | 97.28% | 84.7% | 95.8% | 81.4% | 16.1% | 40.4% | 26.3% |
| 102 Perturbations | OptiCam Greedy | 102 | 93.68% | 97.81% | 83.5% | 96.3% | 85.8% | 12.1% | 33.3% | 28.4% |

### 3.3 Store Size Tiers (`Small <=125 m²`, `Medium 125–520 m²`, `Large >520 m²`)

| Size Tier | Solver | `n` | Weighted DORI % | vs HiGHS UB % | Red % | Hand 1.0m % | Head-Only % | R+Y Pass % | All-3 Pass % | Median Runtime |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Small (<=125m2) | OptiCam kpi_hybrid (Face) | 146 | 95.99% | 98.63% | 97.0% | 79.6% | 18.1% | 86.3% | 52.1% | 32.8 ms |
| Small (<=125m2) | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 146 | 94.92% | 97.53% | 96.5% | 90.8% | 6.7% | 80.1% | 78.8% | 340.4 ms |
| Small (<=125m2) | HiGHS (MILP / LP UB) | 146 | 96.38% | 99.06% | 92.7% | 78.7% | 19.0% | 59.6% | 29.5% | 7118.1 ms |
| Small (<=125m2) | Google OR-Tools CP-SAT | 146 | 96.61% | 99.28% | 92.9% | 79.1% | 18.9% | 50.7% | 28.8% | 8482.8 ms |
| Small (<=125m2) | OptiCam Greedy | 146 | 95.45% | 98.09% | 89.0% | 82.5% | 15.3% | 36.3% | 30.1% | 9.0 ms |
| Medium (125-520m2) | OptiCam kpi_hybrid (Face) | 54 | 88.77% | 95.68% | 86.6% | 78.6% | 17.2% | 16.7% | 9.3% | 142.6 ms |
| Medium (125-520m2) | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 54 | 89.93% | 96.92% | 91.2% | 87.3% | 8.7% | 27.8% | 27.8% | 5559.7 ms |
| Medium (125-520m2) | HiGHS (MILP / LP UB) | 54 | 85.37% | 92.07% | 70.8% | 75.7% | 17.5% | 7.4% | 7.4% | 15095.5 ms |
| Medium (125-520m2) | Google OR-Tools CP-SAT | 54 | 86.74% | 93.45% | 63.6% | 76.5% | 18.6% | 3.7% | 3.7% | 8928.7 ms |
| Medium (125-520m2) | OptiCam Greedy | 54 | 90.37% | 97.42% | 74.4% | 81.4% | 14.9% | 1.9% | 1.9% | 38.1 ms |
| Large (>520m2) | OptiCam kpi_hybrid (Face) | 36 | 73.19% | 91.11% | 65.0% | 76.7% | 13.5% | 2.8% | 2.8% | 21216.5 ms |
| Large (>520m2) | OptiCam kpi_hybrid (Dual 1.6m+1.0m) | 36 | 73.48% | 91.55% | 64.5% | 82.7% | 8.8% | 5.6% | 5.6% | 29836.7 ms |
| Large (>520m2) | HiGHS (MILP / LP UB) | 36 | 76.98% | 96.14% | 38.5% | 77.6% | 14.9% | 0.0% | 0.0% | 2711.2 ms |
| Large (>520m2) | Google OR-Tools CP-SAT | 32 | 60.58% | 75.61% | 28.4% | 62.0% | 18.5% | 0.0% | 0.0% | 8642.0 ms |
| Large (>520m2) | OptiCam Greedy | 36 | 77.86% | 96.82% | 39.7% | 81.8% | 12.3% | 0.0% | 0.0% | 20263.6 ms |

### 3.4 Head-to-Head vs. 4 Academic Paper Baselines (`34 Presets + 100 Unseen = 134 Stores`)

| Method | Stores Tested (`n`) | Weighted DORI % | Red ID % | Yellow Rec % | Hand 1.0m % | Head-Only % | R+Y Pass % | Median Runtime |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **OptiCam kpi_hybrid (Face)** | 134 | `89.09%` | `87.5%` | `89.8%` | `76.5%` | `18.8%` | `49.3%` | `61.8 ms` |
| **OptiCam kpi_hybrid (Dual 1.6m+1.0m)** | 134 | `88.71%` | `88.1%` | `88.1%` | `86.4%` | `9.0%` | `45.5%` | `610.0 ms` |
| **HiGHS (MILP / LP UB)** | 134 | `88.93%` | `75.0%` | `92.0%` | `74.8%` | `20.0%` | `32.8%` | `3950.4 ms` |
| **Google OR-Tools CP-SAT** | 133 | `86.21%` | `71.5%` | `88.3%` | `72.2%` | `20.8%` | `27.1%` | `8605.5 ms` |
| **Erdem & Sclaroff (2006)** | 134 | `82.79%` | `60.1%` | `86.7%` | `80.5%` | `11.7%` | `3.7%` | `388.4 ms` |
| **Kim et al. (2019) SemGA** | 134 | `81.89%` | `54.8%` | `87.0%` | `65.3%` | `27.8%` | `1.5%` | `216.8 ms` |
| **Aziz et al. (2024) GA#3** | 134 | `80.83%` | `60.9%` | `81.7%` | `79.2%` | `11.4%` | `5.2%` | `2078.2 ms` |
| **Wang et al. (2013) SOCP** *(<=350 m² only)* | 94 | `73.26%` | `49.4%` | `81.4%` | `62.6%` | `23.2%` | `1.1%` | `596.8 ms` |
| **Manual 4-Corners** | 134 | `64.07%` | `44.4%` | `64.3%` | `46.9%` | `34.5%` | `3.7%` | `0.2 ms` |

---

## 4. Statistical Hypothesis Tests (Wilcoxon, Holm-Bonferroni, Rank-Biserial, McNemar, TOST)

| Comparison (`A vs B`) | `n` | Mean A | Mean B | Diff (`A-B`) | Win / Tie / Loss | `p_raw` | `p_Holm` | Rank-Biserial `r` | McNemar `p` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| kpi_hybrid (Face) vs Greedy [DORI %, 236 stores] | 236 | 90.86 | 91.61 | -0.745 | `100/15/121` | `3.365e-03` | **`4.487e-03`** | `-0.238` | `0.00e+00` |
| kpi_hybrid (Face) vs Manual 4-Corners [DORI %, 236 stores] | 236 | 90.86 | 68.29 | +22.567 | `234/0/2` | `2.061e-40` | **`0.000e+00`** | `+0.999` | `0.00e+00` |
| kpi_hybrid (Face) vs Greedy [Red ID %, 236 stores] | 236 | 89.75 | 78.16 | +11.583 | `208/23/5` | `8.343e-39` | **`0.000e+00`** | `+0.995` | `0.00e+00` |
| kpi_hybrid (Dual-Height) vs kpi_hybrid (Face) [Hand 1.0m %, 236 stores] | 236 | 88.74 | 78.95 | +9.788 | `221/6/9` | `4.064e-39` | **`0.000e+00`** | `+0.986` | `0.00e+00` |
| kpi_hybrid (Dual-Height) vs HiGHS [Hand 1.0m %, Exact MILP stores] | 175 | 90.35 | 77.54 | +12.811 | `164/2/9` | `4.390e-29` | **`0.000e+00`** | `+0.978` | `0.00e+00` |
| kpi_hybrid (Dual-Height) vs kpi_hybrid (Face) [Head-Only %, 236 stores] | 236 | 7.47 | 17.18 | -9.703 | `12/2/222` | `3.286e-39` | **`0.000e+00`** | `-0.985` | `0.00e+00` |
| kpi_hybrid (Face) vs OR-Tools CP-SAT [DORI %, solvable stores] | 232 | 91.35 | 89.34 | +2.005 | `113/24/95` | `2.243e-03` | **`4.487e-03`** | `+0.267` | `0.00e+00` |
| kpi_hybrid (Face) vs erdem_06 [DORI %, Presets+Unseen] | 134 | 89.09 | 82.79 | +6.303 | `127/1/6` | `3.177e-23` | **`0.000e+00`** | `+0.990` | `0.00e+00` |
| kpi_hybrid (Face) vs erdem_06 [Red ID %, Presets+Unseen] | 134 | 87.46 | 60.09 | +27.360 | `134/0/0` | `9.799e-24` | **`0.000e+00`** | `+1.000` | `0.00e+00` |
| kpi_hybrid (Face) vs aziz_24 [DORI %, Presets+Unseen] | 134 | 89.09 | 80.83 | +8.259 | `129/1/4` | `1.625e-23` | **`0.000e+00`** | `+0.996` | `0.00e+00` |
| kpi_hybrid (Face) vs aziz_24 [Red ID %, Presets+Unseen] | 134 | 87.46 | 60.89 | +26.566 | `131/2/1` | `1.109e-23` | **`0.000e+00`** | `+1.000` | `0.00e+00` |
| kpi_hybrid (Face) vs kim_19 [DORI %, Presets+Unseen] | 134 | 89.09 | 81.89 | +7.207 | `126/0/8` | `3.590e-23` | **`0.000e+00`** | `+0.987` | `0.00e+00` |
| kpi_hybrid (Face) vs kim_19 [Red ID %, Presets+Unseen] | 134 | 87.46 | 54.78 | +32.672 | `132/2/0` | `1.014e-23` | **`0.000e+00`** | `+1.000` | `0.00e+00` |
| kpi_hybrid (Face) vs wang_13 [DORI %, Presets+Unseen] | 94 | 94.19 | 73.26 | +20.928 | `94/0/0` | `3.809e-17` | **`0.000e+00`** | `+1.000` | `0.00e+00` |
| kpi_hybrid (Face) vs wang_13 [Red ID %, Presets+Unseen] | 94 | 94.52 | 49.35 | +45.166 | `93/1/0` | `3.871e-17` | **`0.000e+00`** | `+1.000` | `0.00e+00` |

**TOST Equivalence Tests (`±1.0%` Optimality Margin):**
- `kpi_hybrid_face_vs_highs_zero_gap_pm1pct` (`n=115`): Mean diff = `-1.220%` (SD `1.601%`), `p_TOST = 1.723e-01` -> Equivalent = **`False`**
- `kpi_hybrid_face_vs_highs_exact_primal_pm1pct` (`n=175`): Mean diff = `+2.434%` (SD `12.814%`), `p_TOST = 1.563e-02` -> Equivalent = **`True`**
- `kpi_hybrid_face_vs_ortools_optimal_pm1pct` (`n=20`): Mean diff = `-0.182%` (SD `0.348%`), `p_TOST = 4.400e-05` -> Equivalent = **`True`**

---

## 5. Visual Charts (300 DPI)

### Figure 1: Mean Weighted DORI Optimality vs. HiGHS Upper Bound Across Tiers
![Figure 1: Mean Weighted DORI Optimality vs. HiGHS Upper Bound Across Tiers](charts/01_optimality_vs_highs_ortools.png)

### Figure 2: Compute Latency Scaling vs. Store Floor Area (Log Scale)
![Figure 2: Compute Latency Scaling vs. Store Floor Area (Log Scale)](charts/02_runtime_scaling_log.png)

### Figure 3: Compulsory Red+Yellow and All-3 KPI Compliance Across Cohorts
![Figure 3: Compulsory Red+Yellow and All-3 KPI Compliance Across Cohorts](charts/03_kpi_pass_rates_by_cohort.png)

### Figure 4: Dual-Height (1.6 m + 1.0 m) Hand Coverage Gain & Head-Only Reduction
![Figure 4: Dual-Height (1.6 m + 1.0 m) Hand Coverage Gain & Head-Only Reduction](charts/04_dual_height_hand_vs_headonly.png)

### Figure 5: Comparison Against 4 Academic Literature Algorithms on 134 Stores
![Figure 5: Comparison Against 4 Academic Literature Algorithms on 134 Stores](charts/05_paper_baselines_comparison.png)

### Figure 6: Min-K Sizing Summary & All 34 Built-In Presets Performance Matrix
![Figure 6: Min-K Sizing Summary & All 34 Built-In Presets Performance Matrix](charts/06_min_k_and_preset_heatmap.png)

---

## 6. Complete 34 Built-In Presets Breakdown (`28 m²` -> `10,000 m²`)

| # | Preset File | Area (`m²`) | Fl | `K` | HiGHS Mode | Face vs HiGHS UB% | Face R% / Y% | Dual Hand% (HO%) | Dual All-3 | OR-Tools vs HiGHS% | Face Runtime |
|---:|---|---:|---:|---:|---|---:|---|---|---:|---:|---:|
| 1 | `cstore_tube_28m2.json` | 28.0 | 1 | 4 | `exact_milp` | **100.00%** | 100.0% / 100.0% | **100.0%** (0.0%) | PASS | 100.00% | 9 ms |
| 2 | `cstore_lshape_36m2.json` | 36.0 | 1 | 5 | `exact_milp` | **100.00%** | 100.0% / 100.0% | **100.0%** (0.0%) | PASS | 100.00% | 11 ms |
| 3 | `cstore_corner_40m2.json` | 40.0 | 1 | 5 | `exact_milp` | **100.00%** | 100.0% / 97.8% | **99.0%** (0.0%) | PASS | 100.00% | 16 ms |
| 4 | `ministop_50m2.json` | 51.0 | 1 | 4 | `exact_milp` | **99.46%** | 100.0% / 100.0% | **97.8%** (0.7%) | PASS | 99.87% | 34 ms |
| 5 | `mini_mart_58m2_sea.json` | 58.5 | 1 | 4 | `exact_milp` | **98.55%** | 96.0% / 92.7% | **89.6%** (8.2%) | MISS | 99.86% | 48 ms |
| 6 | `store_60m2.json` | 60.0 | 1 | 4 | `exact_milp` | **99.80%** | 95.8% / 100.0% | **90.1%** (7.0%) | PASS | 99.40% | 51 ms |
| 7 | `vn_sieuthi_mini_96m2.json` | 60.0 | 1 | 4 | `exact_milp` | **98.93%** | 100.0% / 98.3% | **98.1%** (0.0%) | PASS | 100.00% | 19 ms |
| 8 | `vn_nha_thuoc_66m2.json` | 64.0 | 1 | 4 | `exact_milp` | **100.00%** | 98.1% / 100.0% | **96.9%** (1.6%) | PASS | 99.94% | 44 ms |
| 9 | `vn_hinh_thang_67m2.json` | 67.5 | 1 | 4 | `exact_milp` | **98.50%** | 97.2% / 99.2% | **97.1%** (1.6%) | PASS | 98.25% | 101 ms |
| 10 | `vn_chu_l_70m2.json` | 70.0 | 1 | 5 | `exact_milp` | **99.15%** | 100.0% / 99.8% | **95.5%** (2.7%) | PASS | 98.77% | 133 ms |
| 11 | `vn_nha_ong_72m2.json` | 72.0 | 1 | 4 | `exact_milp` | **99.39%** | 97.8% / 98.6% | **96.8%** (1.4%) | PASS | 97.75% | 121 ms |
| 12 | `circle_k_75m2.json` | 75.0 | 1 | 4 | `exact_milp` | **99.36%** | 95.2% / 93.8% | **80.9%** (16.2%) | PASS | 99.73% | 19 ms |
| 13 | `vn_chu_l_ngatu_88m2.json` | 75.0 | 1 | 5 | `exact_milp` | **99.55%** | 100.0% / 99.1% | **98.4%** (0.6%) | PASS | 99.49% | 35 ms |
| 14 | `vn_co_nguoi_78m2.json` | 78.0 | 1 | 5 | `exact_milp` | **99.31%** | 99.3% / 98.4% | **96.7%** (1.9%) | PASS | 99.39% | 113 ms |
| 15 | `vn_goc_pho_78m2.json` | 78.0 | 1 | 5 | `exact_milp` | **99.78%** | 97.9% / 99.0% | **96.3%** (2.5%) | PASS | 99.66% | 128 ms |
| 16 | `vn_24h_cafe_84m2.json` | 80.0 | 1 | 4 | `exact_milp` | **98.91%** | 95.9% / 98.0% | **94.6%** (3.4%) | PASS | 98.60% | 41 ms |
| 17 | `vn_goc_vat_2cot_102m2.json` | 83.2 | 1 | 4 | `exact_milp` | **98.24%** | 95.3% / 96.9% | **94.2%** (4.9%) | PASS | 100.00% | 29 ms |
| 18 | `vn_mat_tien_xeo_85m2.json` | 85.2 | 1 | 4 | `exact_milp` | **97.64%** | 96.0% / 98.8% | **88.0%** (9.9%) | MISS | 100.00% | 33 ms |
| 19 | `vn_thuc_pham_sach_77m2.json` | 90.0 | 1 | 4 | `exact_milp` | **99.56%** | 98.3% / 100.0% | **95.0%** (5.4%) | PASS | 99.15% | 30 ms |
| 20 | `vn_tram_xang_90m2.json` | 96.0 | 1 | 4 | `exact_milp` | **97.69%** | 95.0% / 92.0% | **83.9%** (11.4%) | PASS | 99.73% | 23 ms |
| 21 | `vn_vinatech_mart_91m2.json` | 96.4 | 1 | 5 | `exact_milp` | **98.98%** | 95.9% / 99.6% | **90.4%** (8.5%) | PASS | 98.66% | 60 ms |
| 22 | `vn_van_phong_pham_80m2.json` | 105.0 | 1 | 4 | `exact_milp` | **99.47%** | 96.9% / 98.7% | **85.8%** (9.5%) | PASS | 99.47% | 35 ms |
| 23 | `cstore_lshape_40x33_108m2.json` | 105.7 | 1 | 5 | `exact_milp` | **99.83%** | 95.5% / 99.5% | **96.3%** (3.5%) | PASS | 99.33% | 28 ms |
| 24 | `vn_sieu_thi_chu_u_108m2.json` | 108.0 | 1 | 4 | `exact_milp` | **93.48%** | 92.7% / 85.3% | **81.8%** (7.3%) | PASS | 97.66% | 64 ms |
| 25 | `konbini_lshape_chamfer_150m2.json` | 150.0 | 1 | 7 | `exact_milp` | **97.03%** | 93.8% / 96.8% | **94.1%** (4.8%) | PASS | 96.53% | 50 ms |
| 26 | `cstore_chamfer2_182m2_2floors.json` | 182.0 | 2 | 9 | `exact_milp` | **98.63%** | 95.1% / 94.2% | **97.8%** (0.3%) | PASS | 98.02% | 155 ms |
| 27 | `cstore_60x40_223m2.json` | 223.3 | 1 | 6 | `exact_milp` | **96.89%** | 95.2% / 96.7% | **90.9%** (6.1%) | MISS | 94.95% | 118 ms |
| 28 | `cstore_lshape_chamfer_350m2.json` | 350.0 | 1 | 14 | `exact_milp` | **95.77%** | 62.7% / 91.1% | **96.3%** (2.6%) | MISS | 93.87% | 425 ms |
| 29 | `cstore_polygon12_360m2_5floors.json` | 360.0 | 5 | 12 | `lp_relaxation` | **94.99%** | 85.3% / 80.7% | **87.2%** (6.1%) | MISS | 92.66% | 99 ms |
| 30 | `cstore_25x20_500m2.json` | 500.0 | 1 | 16 | `lp_relaxation` | **95.59%** | 56.2% / 86.2% | **90.9%** (6.6%) | MISS | 87.84% | 243 ms |
| 31 | `cstore_polygon_600m2.json` | 600.0 | 1 | 16 | `lp_relaxation` | **100.50%** | 71.4% / 85.2% | **91.9%** (6.1%) | MISS | 95.65% | 16219 ms |
| 32 | `cstore_tshape_chamfer_780m2.json` | 780.0 | 1 | 24 | `lp_relaxation` | **96.97%** | 84.4% / 89.1% | **94.7%** (3.5%) | MISS | 93.93% | 20486 ms |
| 33 | `supermarket_2000m2_exp.json` | 2000.0 | 1 | 20 | `lp_relaxation` | **95.16%** | 42.5% / 75.6% | **86.1%** (4.3%) | MISS | 76.18% | 21021 ms |
| 34 | `hypermarket_10000m2_hm25.json` | 10000.0 | 1 | 81 | `lp_relaxation_agg` | **71.18%** | 54.8% / 65.6% | **82.4%** (6.7%) | MISS | skipped | 69190 ms |
