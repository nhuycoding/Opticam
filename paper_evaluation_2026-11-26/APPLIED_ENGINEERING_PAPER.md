# OptiCam-Retail: Multi-Height Risk-Weighted CCTV Placement Across Small Convenience Stores to Multi-Aisle Supermarkets

**Document Type:** Full Applied-Engineering Technical Manuscript  
**Manuscript Date:** `2026-11-30`  
**Companion Artifacts:** [`COMPREHENSIVE_EVALUATION_OVERVIEW.md`](./COMPREHENSIVE_EVALUATION_OVERVIEW.md) | [`PAPER_COMPARISON_REPORT.md`](./PAPER_COMPARISON_REPORT.md) | [`PRESENTATION_ABSTRACT.md`](./PRESENTATION_ABSTRACT.md) | [Glossary](../GLOSSARY.md) | [References](../REFERENCES.md)

---

## Abstract

Retail CCTV design under tight capital budgets suffers from a structural modeling mismatch in prior visual sensor network literature. Existing methods either project obstacles as `2D` full-height voids [2, 6], collapsing sightlines over waist-high (`1.1 m`) point-of-sale (**POS**) counters; optimize binary visibility without pixel-density grading [5], misclassifying blurry corner views as surveillance coverage; or deploy continuous convex relaxations requiring `22–43` cameras per small store [4]. At the other extreme, enforcing naive binary `1.0 m` low-plane clarity pulls cameras downward behind `1.1 m` counters and collapses `1.6 m` face-identification (**KPI**) compliance from `94.4%` (`17/18`) to `44.4%` (`8/18`).

This paper presents **OptiCam-Retail**, an interactive 2.5D/3D studio and deterministic combinatorial solver uniting: (i) **Shared-XY Dual-Height 3D Ray-AABB projection** checking both `1.6 m` facial identification and `1.0 m` merchandise reachability in a single horizontal geometric pass; (ii) continuous spatial theft-risk fields calibrated via **Saaty's AHP** (`CR = 0.0066`) [14] and **16-category CRAVED OLS regression** ($R^2 = 0.9941$, Spearman $\rho = 0.9859$) [13]; (iii) **Two-Stage KPI-Aware Greedy + Hinge Local Search (`kpi_hybrid`)** over graded dual-height **IEC 62676-4 DORI** utility [1]; and (iv) **optical-class bucketing, aisle-midpoint anchors, and adaptive `K >= 4` spatial dispersion** scaling seamlessly up to `2,000 m²` supermarkets and `K = 100` cameras.

Across `51` exact **HiGHS MILP** instances, `OptiCam` achieves **`99.19%` (`Dev-7`)** and **`98.82%` (`Held-Out-15`)** of exact global / LP-dual upper bounds while running **`399–672x` faster**. Against four peer-reviewed baselines (`Erdem-06`, `Wang-13`, `Kim-19`, `Aziz-24`) on `N = 50` unseen stores, `OptiCam` sweeps **`50–0–0`** ($p_{\text{Holm}} < 10^{-6}$, rank-biserial $r = 1.000$) and reduces hardware demand to **`2.48–2.57` cameras/store** (vs. `8.29–43.00`). Coarse `0–100%` and fine `1%` **Kneedle** + **TOST** threshold proofs [9, 11] on all `23` unique built-in templates and `50` unseen stores validate fixed standards **`95%` Red**, **`80%` Yellow**, and compulsory **`80%` `1.0 m` Hand coverage**. Across `5 × 24 = 120` perturbed preset folds and `5 × 50 = 250` unseen multi-scale stores (`50–2,240 m²`), the **Proposed Multi-Scale OptiCam-Retail** formulation improves `1.0 m` hand coverage by `+2.28 pp` / `+1.79 pp` ($p_{\text{Holm}} < 10^{-6}$) over the Single-Stage Dual-Height Baseline, cuts head-only blind gaps by `21%–36%` (`TOST`-equivalent weighted score, $p = 0.000$), attains **`100%` (`30/30`)** 3-gate KPI compliance on `600–2,240 m²` mega-stores, and places `100` distributed ceiling/wall cameras on `EXP 24` (`2,000 m²`) in **`1,059 ms`**.

**Keywords:** Retail CCTV Optimization; IEC 62676-4 DORI; Dual-Height Ray-AABB Occlusion; Submodular Maximization; CRAVED Theft Risk; MILP Optimality Gap; Multi-Scale Facility Surveillance.

---

## 1. Introduction & Gap Analysis

A 40-year systematic review and meta-analysis by `Piza et al. (2019)` [17] demonstrates that CCTV's crime-prevention effectiveness hinges on targeted, high-utility deployment rather than passive coverage alone. In retail settings, loss-prevention engineering therefore requires reconciling two competing optical planes under constrained hardware budgets:
1. **Facial Identification Plane (`Z_face = 1.6 m`):** Chokepoints (POS counters, entry portals) must reach `>= 250 PPM` (**Identification** [1]) **above** waist-high counters (`elev ≈ 1.1 m`) and **over** `1.45 m` central gondolas where geometry permits.
2. **Merchandise & Hand Plane (`Z_hand = 1.0 m`):** Narrow supermarket corridors (`0.6–2.4 m` gaps between `1.45–1.80 m` shelves) create severe **"Head-Only"** blind zones—locations where `1.6 m` human heads remain visible (`>= 25 PPM`), yet `1.0 m` hands concealing stock are occluded by neighboring shelving.

```mermaid
flowchart LR
    Store["Retail Geometry<br/>1.1m POS Desk + 1.45-1.8m Gondolas<br/>(50 m2 Kiosk to 2,000 m2 Supermarket)"]
    Store --> Lit2D["2D Visibility Polygons<br/>Erdem-06 [2], Aziz-24 [6]"]
    Store --> LitBin["Binary 25 PPM WVCR<br/>Kim-19 SemGA [5]"]
    Store --> LitDense["l1-Relaxed SOCP<br/>Wang-13 [4]"]
    Store --> LegacyCliff["Naive 1.0m Binary Cutoff<br/>min(face, hand) at <125 PPM"]
    Store --> OptiCam["Proposed Multi-Scale OptiCam-Retail<br/>Shared-XY Dual-Height + kpi_hybrid"]

    Lit2D --> F1["Treats 1.1m desk as infinite wall<br/>Fails POS Face-ID (6-24% KPI pass)"]
    LitBin --> F2["No PPM gradation<br/>140-180 PPM corners score 100% (0% pass)"]
    LitDense --> F3["Truncating weights fails at K=3-4<br/>Needs 22-43 cameras for target"]
    LegacyCliff --> F4["Pulls cameras downward behind desks<br/>Preset KPI drops 94.4% -> 44.4%"]
    OptiCam --> Success["99.19% of Exact MILP | 50-0-0 vs Papers<br/>91.3-100% 3-Gate KPI | K=1..100+ in ~1.06s"]
```

### Contributions Relative to Prior Literature & Baseline Formulations
- **Gap 1 — 2D Full-Height Assumption (`[2, 6]`):** `Erdem & Sclaroff (2006)` [2] (extended by `Yao et al. (2010)` [3]) and `Aziz et al. (2024)` [6] treat obstacles as infinite vertical extrusions, preventing overhead ceiling mounts from shooting over `1.1 m` cashiers. **OptiCam** checks true 3D entry/exit ray elevation against exact rotated-box/polygon heights (`o.elev`).
- **Gap 2 — Single-Threshold Spatial Coverage (`[5]`):** `Kim et al. (2019)` [5] uses contextual risk weights without separating DORI resolution tiers, placing cameras too far from cashiers to achieve `250 PPM`. **OptiCam** maps continuous distance into IEC 62676-4 piecewise DORI utility [1].
- **Gap 3 — Soft vs. Compulsory Dual-Height Protection & Coarse-to-Fine Threshold Proof:** Prior thresholds (`95%` Red, `80%` Yellow) lacked unified `0 → 100% -> 1%` proofs on Yellow/Hand targets and left `1.0 m` un-gated in `Min-K`. The proposed formulation establishes `0 → 100% -> 1%` proofs for all three thresholds (`95% / 80% / 80%`) and elevates **`Tầm tay >= 80%`** to a compulsory KPI gate.
- **Gap 4 — Combinatorial Collapse at `K = 20..100`:** Homogeneous pool budgets and un-bucketed profiles previously starved ceiling candidates at `K = 100` (`55` stacked corner cameras). Optical-class bucketing, `K >= 4` pool floors (`min(2000, max(240, 5K))`), checkerboard orientation phase staggering, and quadratic crowding repulsion distribute all `100` cameras cleanly across `2,000 m²`.

More broadly, while survey work frames Optimal Camera Placement (OCP) through NP-complete Set Cover (`Kritter et al., 2019` [18]), and recent 3D formulations deploy voxel-grid MILP for overlapped retail ceilings (`Malhotra et al., 2022` [19]) or OpenBIM bi-level genetic algorithms (`Chen et al., 2023` [20]), none combine interactive sub-second budget-constrained submodular optimization with continuous CRAVED risk fields and compulsory dual-height (`1.6 m` face + `1.0 m` hand) DORI grading.

---

## 2. System Architecture & Cross-Stack Engineering

OptiCam-Retail enforces deterministic numerical equivalence between its interactive client and microservice backend:

```mermaid
flowchart TB
    subgraph Client["Frontend Studio (React 18 + Konva 2.5D + R3F WebGL)"]
        CAD["2.5D Plan Editor (3-80 m)<br/>Polygon Draw + Wall Builder (W) + 13 Fixtures"]
        CRAVED_UI["ShelfTierFolders<br/>16 CRAVED Goods Categories"]
        T3D["3D Simulator (Store3D)<br/>Orbit / Walk (1.65m) / Freecam / POV"]
        GLSL["ObservationMaterials Shader<br/>10xN RGBAFloat DataTexture (<= 256 Cams)"]
        Worker["Web Worker<br/>Float32Array Solver Fallback"]
    end

    subgraph SharedParity["Deterministic Parity Core (0.00e+00 Diff)"]
        Optics["optics.ts / greedy_optimizer.py<br/>3D Pinhole + Shared-XY DualHeight"]
        Solver["optimizer.ts / greedy_optimizer.py<br/>kpi_hybrid + K>=4 Dispersion + Min-K"]
    end

    subgraph Backend["FastAPI Microservice (:8000)"]
        API["POST /api/v1/optimize (15s Timeout)"]
    end

    CAD --> Worker
    CRAVED_UI --> Worker
    CAD -->|"HTTP JSON"| API
    API -->|"0.00e+00 Mirror"| SharedParity
    Worker --> SharedParity
    SharedParity --> T3D
    T3D --> GLSL
```

1. **Cross-Stack Bit-Exact Determinism:** Pre-compiled obstacle AABBs, convex polygon fast-paths, trig caching, sparse `activeIdx` arrays (`Float32Array` in TypeScript [`optimizer.ts`](../frontend/src/core/optimizer.ts), tuple arrays in Python [`greedy_optimizer.py`](../backend/greedy_optimizer.py)) reproduce identical poses and objective scores (`0.00e+00` difference on verified parity fixtures).
2. **Real-Time 3D WebGL Verification ([`ObservationMaterials.ts`](../frontend/src/components/three/ObservationMaterials.ts), [`firstPersonNav.ts`](../frontend/src/components/three/firstPersonNav.ts)):** Packs up to `256` camera projection matrices, poses, and atlas rectangles into a `10 × N` RGBAFloat `DataTexture`, evaluating per-pixel CCTV depth-atlas texels from the surface plane independently of viewer orbit/walk (`1.65 m` eye height, `0.22 m` collision radius) or `freecam` position.
3. **Interactive Operational Constraints:** Dimensions span `3–80 m` (grid `0.1–2.0 m`, `MAX_CELLS = 12,000` density guard), ceiling `2.4–6.0 m`, mount modes (`mixed`, `wall`, `ceiling`), **unbounded integer camera budgets `K >= 1`** (`1–100+`), and compulsory 3-gate `Min-K` sizing (`CameraCountOptimizer.tsx`, `Scorecard.tsx`).

---

## 3. Mathematical & Algorithmic Formulation

### 3.1 Store Discretization & Continuous CRAVED Theft-Risk Field
Free floor space is discretized at centers $(c_{x,j}, c_{y,j})$ spaced by step $h = \text{gridM}$ inside outer boundary polygon $\mathcal{P}_{\text{floor}}$, excluding grid points lying strictly inside solid fixture footprints (with rotated AABB / polygon containment checks).

Each obstacle $o$ induces a distance-decaying priority weight around its perimeter [13, 14]:
$$w_o(d) = \begin{cases} W_{\max, o}, & d \le r_{0,o}, \\ 1 + (W_{\max, o} - 1)\left(1 - \dfrac{d - r_{0,o}}{R_o - r_{0,o}}\right), & r_{0,o} < d < R_o, \\ 1, & d \ge R_o, \end{cases}$$
where baseline parameters are POS/entrance $(W_{\max} = 5.0,\, r_0 = 1.0\text{ m},\, R = 2.5\text{ m})$, shelves $(W_{\max} \in \{4.5, 3.0, 1.8\},\, r_0 = 1.0\text{ m},\, R = 2.0\text{ m})$, and partitions/columns $(W_{\max} = 1.0)$. For multi-tier shelves (`ShelfTierFolders` in [`craved.ts`](../frontend/src/core/craved.ts)), category risk derives from **16 goods profiles** rated on **Clarke's 6 CRAVED dimensions** `(C, R, A, V, E, D) ∈ {1..5}^6` [13]—consistent with empirical FMCG supermarket shoplifting validation of CRAVED risk tiers (`Smith, 2018` [21], highlighting cosmetics and small high-value goods)—aggregating across occupied shelf tiers ($z_{\min}$–$z_{\max}$). Point weight $W_j$ equals $\max_o w_o(d(j, o))$ overridden by any manual priority brush strokes ($W \in \{5, 3, 1\}$), partitioning valid floor zones by **`RISK_RED_THRESHOLD = 4.0`** (Red) and **`RISK_YELLOW_THRESHOLD = 2.0`** (Yellow).

### 3.2 3D Pinhole Projection & Shared-XY Dual-Height Ray-AABB Check
Given candidate camera $c$ at $(x_c, y_c, H_c)$ with pan $\psi$, tilt $\theta$, horizontal resolution $\text{res}$, horizontal FOV $\phi_h$, $16:9$ vertical FOV $\phi_v = 2\arctan(\tan(\phi_h/2)/(16/9))$, and range $r_{\max}$, target point $(x_j, y_j, Z)$ at plane height $Z \in \{Z_{\text{face}} = 1.6\text{ m},\, Z_{\text{hand}} = 1.0\text{ m}\}$ satisfies:
1. **3D Distance Bound:** $0.03\text{ m} \le r_j(Z) = \sqrt{\Delta x^2 + \Delta y^2 + (Z - H_c)^2} \le r_{\max}$.
2. **Rotated Frustum Containment:** Using $\text{along} = \Delta x \cos\psi + \Delta y \sin\psi$, $\text{right} = -\Delta x \sin\psi + \Delta y \cos\psi$, $\text{depth}(Z) = \text{along}\cos\theta - (Z - H_c)\sin\theta$, and $\text{up}(Z) = \text{along}\sin\theta + (Z - H_c)\cos\theta$:
   $$\text{depth}(Z) > 0, \quad |\text{right}| \le \text{depth}(Z)\tan(\phi_h / 2), \quad |\text{up}(Z)| \le \text{depth}(Z)\tan(\phi_v / 2).$$
3. **Shared-XY Floor Polygon & 3D Ray-AABB Occlusion:** Ray $(x_c, y_c) \to (x_j, y_j)$ is tested once in 2D for concave floor containment and slab intersection intervals $[t_0, t_1] \subseteq [0, 1]$ against every non-entrance blocker $o$ within local bounding radius $r_{\max}$. Visibility holds at plane $Z$ iff no intersected obstacle satisfies $\min(H_c + t_0(Z - H_c),\, H_c + t_1(Z - H_c)) \le \text{elev}_o$, keeping incremental `1.0 m` overhead under `5%`.
4. **Pixel Density:**
   $$\text{PPM}_c(j, Z) = \frac{\text{res}}{2\, r_j(Z)\, \tan(\phi_h / 2)}.$$

### 3.3 IEC 62676-4 DORI Utility & Graded Dual-Height Blending
Single-height DORI utility maps horizontal PPM onto stepped tiers [1]:
$$F(p) = \begin{cases} 1.00, & p \ge 250 \text{ (Identification)}, \\ 0.75, & 125 \le p < 250 \text{ (Recognition)}, \\ 0.40, & 62.5 \le p < 125 \text{ (Observation)}, \\ 0.20, & 25 \le p < 62.5 \text{ (Detection)}, \\ 0.00, & p < 25 \text{ (Blind)}. \end{cases}$$

Under `dualHeight = true`, let $p_f = \max_{c \in S} \text{PPM}_c(j, 1.6)$ and $p_h = \max_{c \in S} \text{PPM}_c(j, 1.0)$. A stepped hand multiplier guards low-tier reachability (`handVisibilityMultiplier`):
$$M(p_h) = \begin{cases} 1.00, & p_h \ge 125, \\ 0.85, & 62.5 \le p_h < 125, \\ 0.50, & 25 \le p_h < 62.5, \\ 0.00, & p_h < 25. \end{cases}$$
Low-weight aisles ($W_j < W_{\min} = 3.0$) retain pure $F(p_f)$, whereas priority cells ($W_j \ge 3.0$, covering Red chokepoints and standard/high shelves) blend symmetrically with **`redFaceShare = yellowFaceShare = 0.65`** (tightened from the uncalibrated `0.80` Yellow baseline):
$$F_{\text{dual}}(W_j, p_f, p_h) = \begin{cases} F(p_f), & W_j < 3.0 \text{ or dualHeight OFF}, \\ F(p_f)\cdot\big(0.65 + 0.35\,M(p_h)\big), & W_j \ge 3.0. \end{cases}$$
Any cell with $p_f \ge 25$ and $p_h < 25$ is flagged **`headOnly`**, triggering amber diagonal hatching and continuous suppression inside the solver.

### 3.4 High-`K` Candidate Pool Construction (`K = 1..100+`)
In [`prepareCandidateGroups`](../frontend/src/core/optimizer.ts) and [`buildCandidates`](../frontend/src/core/optimizer.ts), per-slot profiles are bucketed whenever `rawUnique > 3` by optical class $(\text{round}(\phi_h/30)\cdot 30,\; \text{res},\; \text{round}(r_{\max}/5)\cdot 5)$, guaranteeing shared geometric exploration pools across heterogeneous multi-camera supermarkets. Memory and spatial resolution follow explicit scaling laws:
$$\text{minPerPool} = \begin{cases} 1, & K < 4, \\ \min(2000,\, \max(240,\, 5K)), & K \ge 4, \end{cases} \qquad B_{\text{cells}} = \begin{cases} 1.5\times 10^6, & K < 4, \\ 2.4\times 10^6, & K \ge 4. \end{cases}$$
When `dualHeight = true`, **`aisleAnchors`** detects parallel `>= 1.2 m` shelf corridors with `0.6–2.4 m` aisle width and injects wall-end + `{0.15, 0.50, 0.85}` ceiling-corridor anchors directly above occluded merchandising lanes. If pose count exceeds per-pool capacity, angular density coarsens (`45°/2 tilts -> 60°/2 -> 90°/1`) with **checkerboard azimuth phase staggering** (`(round(x+y) & 1) * (aStep / 2)` for `aStep >= 60°`) before widening anchor grid spacing up to $g_{\max} = \max(s_{\text{spatial}}, \sqrt{A / \max(8, 1.25 K)})$, preserving spatial cover for `K = 100`.

### 3.5 Two-Stage `kpi_hybrid` Solver, Spatial Spread & Compulsory `Min-K`
Given selected camera subset $S \subset C$ ($|S| = K$), let $W_{\text{tot}} = \sum_{j} W_j$, headline face rates be $\rho_{\text{Red}}(S)$ ($\ge 250$ PPM at `1.6 m` on $W_j \ge 4$) and $\rho_{\text{Yel}}(S)$ ($\ge 125$ PPM at `1.6 m` on $2 \le W_j < 4$), and priority hand/blind rates on $W_j \ge 3$ at `1.0 m` be $\rho_{\text{Hand}}(S)$ ($\ge 62.5$ PPM) and $\rho_{\text{HO}}(S)$ (`face >= 25`, `hand < 25`). Define the continuous KPI deficit hinge:
$$H(S) = \frac{W_{\text{tot}}}{100}\Big[\lambda_R \max(0, 95 - \rho_{\text{Red}}(S)) + \lambda_Y \max(0, 80 - \rho_{\text{Yel}}(S)) + \mathbf{1}_{\text{dual}}\big(\lambda_H \max(0, 80 - \rho_{\text{Hand}}(S)) + \lambda_{\text{HO}}\,\rho_{\text{HO}}(S)\big)\Big],$$
with tuned hinge weights **`(\lambda_R, \lambda_Y, \lambda_H, \lambda_{HO}) = (2.0, 1.0, 0.85, 0.35)`**.

1. **Stage 1 (`slot < ceil(0.67 * K)` while $\rho_{\text{Red}} < 95\%$):** Selects candidates maximizing $\Delta_{\text{Red}} \cdot \frac{W_{\text{tot}}}{\max(1, |\text{Red}|)} + 0.1\,\Delta W_{\text{obj}}$ to secure choke-point identification before diffuse walkway gains dominate myopic greedy ordering.
2. **Stage 2 + Adaptive 1-Swap Polish ([7, 8]):** Maximizes marginal score plus hinge deficit reduction $\Delta W_{\text{obj}} + (H(S) - H(S \cup \{c\}))$, breaking ties lexicographically via capped nominal PPM ($\min(p_f, 250)$). Adaptive pass budget runs `3 / 2 / 1 / 0` passes over `[<=20, <=28, <=48, >48]` cameras to keep `K = 100` latency interactive (`~1 s`).
3. **`K >= 4` Spatial Anti-Crowding:** Let $\bar{w} = W_{\text{tot}} / |F|$, $r_{\text{crowd}} = \text{clamp}(0.45\sqrt{A_{\text{span}} / K},\, 1.1,\, 3.6)\text{ m}$, $r_{\text{hard}} = \min(1.0,\, 0.58\, r_{\text{crowd}})$, and nearest existing neighbor distance $d_{\min}(c, S)$. Uncrowded candidates ($d_{\min} \ge r_{\text{hard}}$) take precedence over crowded poses unless zero valid uncrowded candidates exist, penalized by quadratic proximity $0.35\,\bar{w}\,\max(0, (r_{\text{crowd}} - d_{\min})/r_{\text{crowd}})^2$ with tie-break reward $0.25\,\bar{w}\,\min(d_{\min}, 2.5\,r_{\text{crowd}})$.
4. **Dedicated Per-`K` Sizing (`minimumCamerasForTargets`):** Reuses one shared raycast pass across `k = 1..maxK` (eliminating prefix-slice suboptimality) and returns the smallest $k$ satisfying **all three compulsory KPIs** ($\rho_{\text{Red}} \ge 95\%$, $\rho_{\text{Yel}} \ge 80\%$, and $\rho_{\text{Hand}} \ge 80\%$ when `dualHeight = true`).

---

## 4. Experimental Design, Constants Audit & Benchmark Cohorts

All experiments use deterministic seeds, exact cross-stack parity (`0.00e+00` diff on canonical layouts), and standard `4 MP` dome optics (`2560 px`, `85°` H-FOV, `16:9` V-FOV, `10.0 m` range) plus heterogeneous multi-profile presets for `24`-layout sweeps.

| Dataset / Benchmark Suite | $N$ | Area Range (`m²`) | Purpose & Statistical Tests | Data Source |
|---|---:|---:|---|---|
| **Architectural Dev (`Dev-7`)** | `7` (`8` files) | `50–78` | Literature baselines, HiGHS MILP, Sobol `W2`, Nelder–Mead `W3` | [`data_samples/`](../data_samples) |
| **Built-In Full Suite (`Present-23`)** | `23` (`24` files) | `50–2,000` | Coarse-to-fine `0–100% -> 1%` threshold proofs, `23`-layout ablation, camera-count $K$ audit | [`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json) |
| **Perturbed Presets (`5 × 24`)** | `120` | `50–2,000` | Jittered fixtures/dimensions (`5` folds); paired Wilcoxon + Holm + TOST | [`v2_5x24_results.json`](./data/v2_5x24_results.json) |
| **Held-Out Convenience (`N = 50`)** | `50` | `50–80` | Exact `50–0–0` paper comparison (`Erdem-06`, `Kim-19`, `Aziz-24`, `Wang-13`) + McNemar | [`phase3_heldout_n50_summary.csv`](./data/phase3_heldout_n50_summary.csv) |
| **Multi-Scale Unseen (`5 × 50`)** | `250` | `50–2,240` | `5` cohorts (`36` small, `8` mid, `6` mega `600–2,240 m²` each); `TOST` + cohort sign | [`v2_5x50_unseen_results.json`](./data/v2_5x50_unseen_results.json) |
| **Exact MILP Bounds (`HiGHS`)** | `51` | `50–80` | `21` Dev + `30` Held-Out exact `0–1` MILP / LP-dual gap & speedup | [`phase3_milp_gaps.csv`](./data/phase3_milp_gaps.csv) |

### Audit of CRAVED & Hardware Constants ([`v2_constants_audit.json`](./data/v2_constants_audit.json))
- **CRAVED OLS Fit (`16` Categories):** Regressing assigned $W_{\max} \in [1.6, 4.8]$ onto $(C, R, A, V, E, D)$ yields:
  $$\hat{w} = -0.3802 + 0.1400\,C + 0.1020\,R + 0.2013\,A + 0.3684\,V + 0.1224\,E + 0.1551\,D,$$
  achieving **$R^2 = 0.9941$**, $\text{RMSE} = 0.0842$, $\max |\text{err}| = 0.2133$ (`home-care-small`), and **Spearman $\rho = 0.9859$ ($p = 2.81 \times 10^{-12}$)**. Even an unweighted axis average fits at $R^2 = 0.9660$ (`RMSE = 0.2027`, slope `1.0647`).
- **AHP Weight Hierarchy [14]:** Quantizing `[5, 5, 4.5, 3, 1.8, 1]` onto Saaty's `{1..9}` odd scale gives **`CR = 0.0066 < 0.10`** and eigenvector `[5.11, 5.11, 4.65, 2.79, 1.81, 1.0]`.
- **Hardware Efficiency & Schedule Output:** Evaluated strictly by required camera count $K$, with [`bom.ts`](../frontend/src/core/bom.ts) exporting the actionable Technical Camera Installation Schedule (ID, model, mount type, 3D coordinates `(X, Y, Z)`, `Pan°`/`Tilt°`, `FOV°`, resolution, range, and DORI/KPI summary).

---

## 5. Empirical Results & Statistical Proofs

### 5.1 Exact Global Optimality (`51` HiGHS MILP Cases) & Submodular Bounds [7, 8]
Formulated as an exact `0–1` MILP over discrete candidate pool $C$ using totally unimodular continuous tier indicators $y_{j,m} \in [0, 1]$ ($\Delta F = [0.20, 0.20, 0.35, 0.25]$) and verified to `0.00e+00` against exhaustive brute force on reduced $K = 2$ cases:
- **`Dev-7` (`21/21` cases, $K \in \{2,3,4\}$):** `12/21` solved to `0.00%` MIP gap (`max_gap = 0.82%`). `Greedy / MILP = 98.33%` mean (`min 96.68%`); **`OptiCam-Hybrid / MILP = 99.19%` mean (`min 96.68%`, `4` exact `100.00%` global optima)**, running **`671.7x` faster** (`15–136 ms` vs. `4.5–40.3 s`).
- **`Held-Out-15` (`30/30` cases, $K \in \{3,4\}$):** `Greedy / Ref = 97.00%`; **`OptiCam-Hybrid / Ref = 98.82%` mean (`min 95.51%`, `max 100.00%`)**, running **`398.9x` faster** (`max LP-dual gap = 3.07%`)—surpassing the `(1 - 1/e) = 63.21%` worst-case bound [7] by `+35 pp`.

### 5.2 Dominance Over Peer-Reviewed Literature (`N = 50`, `50–80 m²`)
Under identical `1.6 m` `4 MP` evaluation and `Red >= 95%, Yellow >= 80%` KPI criteria:

| Method (`Held-Out N = 50`) | `K=3` W% | `K=3` Red% | `K=3` KPI | `K=4` W% `[95% CI]` | `K=4` Red% | `K=4` KPI | Avg `ms` (`K=4`) | `K=4` vs. Tuned (`W-T-L`, $r$, $p_{\text{Holm}}$) |
|---|---:|---:|---:|---|---:|---:|---:|---|
| **`OptiCam-Tuned` (`T2`)** | 94.40% | **98.04%** | **49/50 (98%)** | **98.13%** `[97.66, 98.57]` | **99.60%** | **50/50 (100%)** | 115.2 | Reference Anchor |
| **`OptiCam-Hybrid` (Baseline)** | **94.46%** | 89.21% | 19/50 (38%) | 98.08% `[97.61, 98.52]` | 97.41% | 40/50 (80%) | 74.0 | `r=0.087, p=0.609` *(Red `+2.19 pp, p=6e-4`)* |
| `OptiCam-Wall` | 92.72% | 84.28% | 11/50 (22%) | 96.93% `[96.32, 97.50]` | 95.36% | 33/50 (66%) | **66.8** | `+1.19 pp`, `r=0.933, p<1e-6` |
| `Erdem-06` MaxCov [2] | 89.32% | 67.55% | 3/50 (6%) | 93.37% `[92.55, 94.17]` | 74.59% | 3/50 (6%) | 2,369.6 | **`+4.76 pp` (`50-0-0`, $r=1.000, p<10^{-6}$)** |
| `Kim-19` SemGA [5] | 90.71% | 64.71% | 1/50 (2%) | 92.89% `[92.21, 93.56]` | 68.64% | 0/50 (0%) | 95.7 | **`+5.24 pp` (`50-0-0`, $r=1.000, p<10^{-6}$)** |
| `Aziz-24` GA#3 [6] | 88.83% | 69.08% | 2/50 (4%) | 91.79% `[90.87, 92.69]` | 79.69% | 12/50 (24%) | 1,508.3 | **`+6.34 pp` (`50-0-0`, $r=1.000, p<10^{-6}$)** |
| `Wang-13-Crit` [4] | 79.11% | 59.72% | 0/50 (0%) | 84.96% `[82.54, 87.23]` | 67.96% | 1/50 (2%) | 990.9 | **`+13.17 pp` (`50-0-0`, $r=1.000, p<10^{-6}$)** |
| `Wang-13-Unif` [4] | 76.81% | 56.30% | 0/50 (0%) | 83.26% `[80.62, 85.85]` | 65.20% | 4/50 (8%) | 1,118.9 | **`+14.87 pp` (`50-0-0`, $r=1.000, p<10^{-6}$)** |

In dedicated minimum-camera sizing on `Dev-7`, **`OptiCam` averages `4.00` (`Baseline`) / `2.57` (`T2+T3`) cameras**, vs. **`8.29–10.00`** for `Erdem-06` Set Cover [2] and **`22.14–43.00`** for `Wang-13` $\ell_1$-SOCP [4]. On `Held-Out-50`, `T2+T3` averages **`2.48` cameras/store**. McNemar discordant KPI tests confirm `OptiCam-Tuned` beats all baselines `38–0` to `50–0` ($p < 10^{-6}$).

### 5.3 Risk Weight Proof (`W1–W4`, Sobol & Nelder–Mead `TOST`)
- **Pareto Front (`W1`):** Measured on model-free `<= 0.65 m` masks, uniform `(1, 1, 1)` is Pareto-dominated across all splits (`K=3` KPI `0%–4%`; `K=4` KPI `40%`, vs. `80%` under `(5, 3, 1)`).
- **Saltelli/Sobol Sensitivity (`W2` [12]):** At $K = 3$, recognition factor $F_{\text{recog}}$ accounts for **`ST_ChokeID = 0.788` (`ST_Red = 0.768`)**, whereas decay radii $r_0$ (`ST = 0.037`) and $R_{\text{pos}}$ (`ST = 0.046`) sit on flat plateaus (`81.2%–93.8%` KPI stability under `±20%` perturbations).
- **Nelder–Mead Out-of-Sample `TOST` (`W3–W4` [11]):** Inverse continuous tuning on `Dev-7` (`w_pos=6.784, w_shelf=3.456, r0=1.207, R_pos=3.019`) fails to beat `(5, 3, 1)` on `Held-Out-50` (`meta_comb = 94.203` vs `94.246`) and passes **formal `TOST` equivalence (`±1.0 pp`)** across all 6 physical metrics ($p_{\text{tost}} = 0.0007$ `phys_meta`, `0.0056` `Red%`). High-risk shelf profile `w_high = 4.5` ranked `#1` across all 25 `(w_high × w_bulky)` combinations, while `RISK_RED_THRESHOLD = 4.0` preserves `100.0%` physical POS recall.

### 5.4 Coarse-to-Fine Threshold Proofs (`0 → 10 → … → 100%` -> `1%` Zoom)
Tested across **all `23` unique present layouts (`<= 223 m²` over `K=1..12` plus `EXP 24` up to `K=100`) and `50` multi-scale unseen stores**:

1. **Coarse Scan (`0 → 10 → … → 100%`) across `23` Present Layouts (`Min-K` / `Budget Ratio`):**

| Target | `0–50%` | `60%` | `70%` | `80%` | `90%` | `100%` | Critical Finding |
|---|---:|---:|---:|---:|---:|---:|---|
| **`τ_Red`** (`>=250 PPM`) | `3.23` (`0.77`) | `3.23` (`0.77`) | `3.23` (`0.77`) | `3.23` (`0.77`) | **`3.23` (`0.79`)** | `5.96` (`1.55`, `8.7%` inf) | Flat `0–90%`; "Last-Cell Curse" cliff inside `[90..100%]` |
| **`τ_Yellow`** (`>=125 PPM`) | `3.36` (`0.83`) | `3.36` (`0.83`) | `3.36` (`0.83`) | **`3.36` (`0.83`)** | `3.68` (`0.90`) | `7.09` (`1.81`, `26.1%` inf) | Zero hardware cost across `0–80%`; climbs `82–100%` |
| **`τ_Hand`** (`1.0 m`, `W>=3`) | `3.09` (`0.77`) | `3.14` (`0.78`) | `3.18` (`0.79`) | **`3.36` (`0.83`)** | `3.91` (`0.96`) | `8.77` (`2.19`, `52.2%` inf) | Cuts `HeadOnly` `15.4% -> 11.1%`; `90–100%` causes `52.2%` infeasibility |

2. **Fine `1%` Zoom + Kneedle Curvature [9] + `TOST` Equivalence (`±0.08` Ratio [11]):**
   - **`τ_Red = 95%`:** In `[88%..100%]`, **Kneedle peaks strictly at `95%` on both `Present-23` (`0.3643`, `3.364` cams) and `Unseen-50` (`0.3064`, `4.688` cams)** (`p_tost = 0.0000`). Advancing `95% -> 96%` immediately spikes mean cameras by **`+0.77` (`Present`)** and **`+1.50` (`Unseen`)**.
   - **`τ_Yellow = 80%`:** Completely flat from `70% -> 81%` (`3.364` cams, `0.0%` extra cost) and statistically `TOST`-equivalent to the fine elbows at `84%` (`Present`, $p = 4 \times 10^{-5}$) and `89%` (`Unseen`, $p = 0.000$).
   - **Compulsory `τ_Hand = 80%`:** Under the Single-Stage Dual-Height Baseline, Kneedle peaks at **`80%` (`Presets`) / `81%` (`Unseen`)** directly ahead of a `+0.50–0.52` camera jump at `86–90%`. Under the Proposed Multi-Scale Formulation, `80%` cuts Head-Only zones `15.4% -> 11.1%` with `0.0%` infeasibility and remains `TOST`-equivalent to `85%`/`86%` ($p = 0.0447$ `Present`, $p = 0.000$ `Unseen`). Fixing `handTarget = 80%` in UI prevents arbitrary loosening (`< 70%`) or infeasible over-specification (`90–100%`).

### 5.5 Spatial Grid Convergence (Roache GCI [10])
Evaluating fixed camera placements at **`1.00 m`, `0.50 m`, `0.25 m`, and `0.10 m` (`4,913` continuous cells)**:
- `0.25 m` (`91.77%` W%, `81.10%` Red) and `0.10 m` (`92.30%` W%, `81.18%` Red) agree within **`0.53 pp` total / `0.08 pp` Red**.
- `h = 0.50 m` shows `0.88%–8.17%` Roache GCI uncertainty near grazing shelf edges; when re-optimizing on `0.50 m` vs `0.25 m` and evaluating both on `0.10 m` ground truth, `0.50 m` matches or beats `0.25 m` pools (`0.0` to `+4.2 pp`) at fractionally sub-second runtime (`114–359 ms` for `50–200 m²`).

---

## 6. Multi-Scale Formulation Refinement, Ablation & High-Budget Scaling (`K = 100`)

### 6.1 Component Ablation Across All `23` Distinct Present Layouts (`presetK`)

| Variant (`Present-23`, Compulsory `Red+Yel+Hand`) | `RY` Pass | **`All-3-KPI` Pass** | `Red` (`1.6 m`) | `Yellow` (`1.6 m`) | `Hand` (`1.0 m`) | **`Head-Only` ↓** | Mean `ms` |
|---|---:|---:|---:|---:|---:|---:|---:|
| Face-Only Hybrid Baseline (`dualHeight=false`) | 14/23 (60.9%) | 12/23 (52.2%) | 91.40% | **98.87%** | 85.71% | 12.50% | **124.2** |
| Single-Stage Dual-Height Baseline (`yfs=0.80, λ_H=0.50, λ_HO=0, no aisle`) | 21/23 (91.3%) | 20/23 (87.0%) | 96.76% | 97.31% | 91.89% | 6.60% | 194.2 |
| **Proposed Multi-Scale OptiCam-Retail (`0.65/0.65, λ_H=0.85, λ_HO=0.35, λ_R=2.0, aisleAnchors`)** | **22/23 (95.7%)** | **21/23 (91.3%)** | **97.15%** | 96.21% | **93.84%** | **4.36%** | 226.8 |

The **Proposed Multi-Scale OptiCam-Retail** eliminates **`65.1%` of Head-Only blind spots** vs. the Face-Only Hybrid Baseline (`12.50% -> 4.36%`) and **`33.9%`** vs. the Single-Stage Dual-Height Baseline, with `2.74 m` mean minimum pairwise camera spacing.

### 6.2 `5 × 24 = 120` Perturbed Presets & `5 × 50 = 250` Unseen Multi-Scale Validation (`50–2,240 m²`)

| Cohort (Baseline Dual-Height -> Proposed Multi-Scale) | Metric | Baseline `[95% CI]` | Proposed `[95% CI]` | Delta | Effect `r` / `W-T-L` | `p_holm` / Equivalence |
|---|---|---:|---:|---:|---|---|
| **5×24 Perturbed (`N=120`)** | **1.0 m Hand %** | `92.01% [90.77, 93.11]` | **`94.29% [93.06, 95.32]`** | **`+2.28 pp`** | `r = +0.851` (`88/20/12`) | **`< 1e-6`** *(Sig ↑)* |
| **5×24 Perturbed (`N=120`)** | **Head-Only %** ↓ | `6.42% [5.65, 7.27]` | **`4.13% [3.56, 4.75]`** | **`-2.29 pp` (`-35.7%`)** | `r = -0.820` (`91` reduced) | **`< 1e-6`** *(Sig ↓)* |
| **5×24 Perturbed (`N=120`)** | Weighted DORI % | `94.35% [93.27, 95.30]` | `94.01% [92.92, 94.98]` | `-0.34 pp` | `p_tost = 0.0000` | **`TOST` Equiv (`±1 pp`)** |
| **5×50 Unseen (`N=250`)** | **All-3-KPI Pass** | `90.80%` (`227/250`) | **`94.00%` (`235/250`)** | **`+3.20 pp`** | `12–4` Discordant | `mcnemar p = 0.077` (`5/5` ↓ `Min-K`) |
| **5×50 Unseen (`N=250`)** | **1.0 m Hand %** | `96.34% [95.76, 96.86]` | **`98.13% [97.68, 98.54]`** | **`+1.79 pp`** | **`r = +0.804` (`167/57/26`)** | **`< 1e-6`** *(Sig ↑)* |
| **5×50 Unseen (`N=250`)** | **Head-Only %** ↓ | `5.46% [4.81, 6.11]` | **`4.31%`** | **`-1.14 pp` (`-21.0%`)** | `r = -0.408` (`142` reduced) | **`< 1e-6`** *(Sig ↓)* |
| **5×50 Unseen (`N=250`)** | Weighted DORI % | `96.17% [95.78, 96.55]` | `95.94% [95.55, 96.32]` | `-0.23 pp` | `p_tost = 0.0000` | **`TOST` Equiv (`±1 pp`)** |
| **Unseen Mega `600–2,240 m²` (`N=30`)** | **All-3-KPI Pass** | `90.00%` (`27/30`) | **`100.00%` (`30/30`)** | **`+10.0 pp`** | `3–0`, Hand **`+1.72 pp`** (`r=1.0`) | **`p_holm = 1.8e-5`**, Red `+0.61 pp` |

Across **5 independent cohorts** (`50` stores each), the **Proposed Multi-Scale Formulation** improved or tied `All-3-KPI` on **5/5 cohorts**, improved `Hand` on **5/5 cohorts**, reduced `Head-Only` on **5/5 cohorts**, and lowered mean `Min-K` hardware Capex on **5/5 cohorts** (`3.93/4.00/4.09/4.00/3.82` vs `3.96/4.14/4.14/4.07/3.84` cams).

### 6.3 High-`K` Dispersion & `EXP 24` (`2,000 m²`, `K = 100`) Stress Benchmark
- **Spatial Spread (`>= 200 m²`, `K = 4..100`):** Removing `K >= 4` dispersion (`sp4_no_spread`) drops worst-case camera separation to **`0.00 m`** (`0.38 m` mean min spacing, `87.8%` hand coverage); enabling `crowdRadiusK = 0.45`, `hardSepFactor = 0.58`, `crowdWeight = 0.35` raises worst-case spacing to **`1.52 m`** (`2.58 m` mean, `100.0%` unique XY, `89.3%` hand coverage).
- **`EXP 24` (`56 × 40 m`, `2,000 m²`, `133` Obstacles, Heterogeneous `K = 100`):** Resolves prior `55`-camera corner collapse (`1` ceiling camera) into **`100` spatially distributed unique cameras (`80` ceiling + `20` wall, `min pair = 2.11 m`, `Red = 98.8%`, `Yellow = 99.7%`, weighted score `4,734`) in `1,059 ms`** in the pure TypeScript solver.

---

## 7. Engineering Limitations & Threats to Validity

1. **Optical & Photometric Simplifications:** Horizontal PPM follows rectilinear pinhole geometry (`2 * d * tan(fov/2)`) without radial lens barrel distortion (`fisheye`), motion blur, IR night reflection, backlight dynamic range, or H.264/H.265 compression artifacts. Additionally, OptiCam targets the widely deployed **IEC 62676-4:2014** DORI baseline (`250 PPM` Identification) [1], whereas **IEC 62676-4:2025 (Ed. 2.0)** [15] introduces a 7-tier OODPCVS scale elevating positive validation to `500 PPM`—a drop-in threshold preset for future releases. Finally, nominal horizontal PPM does not yet penalize severe downward mount tilt, which future work can model via **ISO/IEC 29794-5:2025 (OFIQ)** [16] head-pose (pitch/yaw/roll) face-image quality degradation.
2. **Static Occupant Modeling:** Human figures (`PERSON-01..N`) participate as occluders inside the 3D WebGL depth-atlas overlay (`ObservationMaterials.ts`) and 4-region inspection, but do not act as dynamic walking blockers inside the 2D `kpi_hybrid` placement objective; future multi-view ($k$-coverage) extensions can incorporate probabilistic dynamic/self-occlusion metrics (`Chen & Davis, 2008` [23]) to guard high-traffic aisles against shopper-to-shopper occlusion.
3. **Synthetic Multi-Scale Generation vs. Field Theft Logs:** Unseen cohorts (`50` + `250` stores) are synthetic multi-scale benchmark layouts parameterized from typical Vietnamese/SEA convenience-store and supermarket dimensions, while CRAVED theft weights [13]—empirically corroborated on supermarket FMCG shrinkage by Smith (2018) [21]—follow AHP expert elicitation (`CR = 0.0066`) [14] rather than store-specific POS shrinkage ledgers; a clean AHP field survey kit (`ahp_survey_template.csv`) is bundled for empirical site calibration.
4. **Hypermarket Scalability Beyond `K = 100`:** While `kpi_hybrid` solves `K = 100` on `2,000 m²` in `1,059 ms`, scaling to larger multi-floor hypermarkets can adopt Lazy Greedy (CELF) acceleration (`Minoux, 1978` [22]) to cut marginal-gain evaluations by an order of magnitude without altering the greedy selection.

---

## 8. Reproducibility & Artifact Inventory

All scripts, datasets, statistical logs, and production modules are versioned in-repo (`paper_evaluation_2026-11-26/`):
- **Core Solvers & Catalogs:** [`frontend/src/core/optics.ts`](../frontend/src/core/optics.ts), [`frontend/src/core/optimizer.ts`](../frontend/src/core/optimizer.ts), [`frontend/src/core/craved.ts`](../frontend/src/core/craved.ts), [`frontend/src/core/bom.ts`](../frontend/src/core/bom.ts), [`backend/greedy_optimizer.py`](../backend/greedy_optimizer.py).
- **Phase 1–3 Baseline & MILP Scripts:** [`opticam_fast.py`](./scripts/opticam_fast.py), [`paper_algorithms.py`](./scripts/paper_algorithms.py), [`synthetic_layouts.py`](./scripts/synthetic_layouts.py), [`milp_exact_solver.py`](./scripts/milp_exact_solver.py), [`prove_weights_and_thresholds.py`](./scripts/prove_weights_and_thresholds.py), [`run_tuning_suite.py`](./scripts/run_tuning_suite.py), [`run_proof_suite.py`](./scripts/run_proof_suite.py).
- **Multi-Scale & Coarse-to-Fine Benchmark Scripts/Data:** [`v2_ts_runner.ts`](./scripts/v2_ts_runner.ts), [`v2_multiscale_generator.py`](./scripts/v2_multiscale_generator.py), [`run_v2_comprehensive_validation.py`](./scripts/run_v2_comprehensive_validation.py), [`run_v2_coarse_to_fine_thresholds.py`](./scripts/run_v2_coarse_to_fine_thresholds.py), [`v2_constants_audit.json`](./data/v2_constants_audit.json), [`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json), [`v2_tuning_sweep.csv`](./data/v2_tuning_sweep.csv), [`v2_5x24_results.json`](./data/v2_5x24_results.json), [`v2_5x50_unseen_results.json`](./data/v2_5x50_unseen_results.json).

---

## References

All external standards, algorithms, statistical proofs, and supporting literature match [`REFERENCES.md`](../REFERENCES.md) exactly:

1. **IEC 62676-4:2014.** *Video surveillance systems for use in security applications — Part 4: Application guidelines.* International Electrotechnical Commission (2014) *(superseded by IEC 62676-4:2025 Ed. 2.0; 2014 DORI baseline retained)*.
2. **Erdem, U. M., & Sclaroff, S. (2006).** *Automated camera layout to satisfy task-specific and floor plan-specific coverage requirements.* Computer Vision and Image Understanding, 103(3), 156–169.
3. **Yao, Y., Chen, C.-H., Abidi, B., Page, D., Koschan, A., & Abidi, M. (2010).** *Can You See Me Now? Sensor Positioning for Automated and Persistent Surveillance.* IEEE Trans. Systems, Man, and Cybernetics—Part B, 40(1), 101–115.
4. **Wang, C., Qi, F., Shi, G., & Wang, X. (2013).** *A Sparse Representation-Based Deployment Method for Optimizing the Observation Quality of Camera Networks.* Sensors, 13(9), 11453–11475.
5. **Kim, J., Ham, Y., Chung, Y., & Chi, S. (2019).** *Systematic Camera Placement Framework for Operation-Level Visual Monitoring on Construction Jobsites.* ASCE Journal of Construction Engineering and Management, 145(4), 04019019.
6. **Aziz, T., et al. (2024).** *BIM-Based Framework for Optimization of CCTV Surveillance in Buildings.* Journal of Information Technology in Construction (ITcon), Vol. 29, 894–913.
7. **Nemhauser, G. L., Wolsey, L. A., & Fisher, M. L. (1978).** *An analysis of approximations for maximizing submodular set functions—I.* Mathematical Programming, 14(1), 265–294.
8. **Filmus, Y., & Ward, J. (2014).** *Monotone Submodular Maximization over a Matroid via Non-Oblivious Local Search.* SIAM Journal on Computing, 43(2), 514–542.
9. **Satopää, V., Albrecht, J., Irwin, D., & Raghavan, B. (2011).** *Finding a "Kneedle" in a Haystack: Detecting Knee Points in System Behavior.* IEEE ICDCSW, 166–171.
10. **Roache, P. J. (1994 / 1997).** *Perspective: A Method for Uniform Reporting of Grid Refinement Studies.* J. Fluids Engineering, 116(3), 405–413; and *Annual Review of Fluid Mechanics*, 29, 123–160.
11. **Lakens, D. (2017).** *Equivalence Tests: A Practical Primer for t Tests, Correlations, and Meta-Analyses.* Social Psychological and Personality Science, 8(4), 355–362.
12. **Saltelli, A., et al. (2010).** *Variance based sensitivity analysis of model output. Design and estimator for the total sensitivity index.* Computer Physics Communications, 181(2), 259–270.
13. **Clarke, R. V. (1999).** *Hot Products: Understanding, Anticipating and Reducing Demand for Stolen Goods.* Police Research Series Paper 112, Home Office, London.
14. **Saaty, T. L. (1980 / 2008).** *The Analytic Hierarchy Process.* McGraw-Hill (1980); Int. J. Services Sciences, 1(1), 83–98 (2008).
15. **IEC 62676-4:2025 (Ed. 2.0).** *Video surveillance systems for use in security applications — Part 4: Application guidelines.* International Electrotechnical Commission (Oct 2025).
16. **ISO/IEC 29794-5:2025.** *Information technology — Biometric sample quality — Part 5: Face image data* (with OFIQ reference implementation). International Organization for Standardization / IEC (Apr 2025).
17. **Piza, E. L., Welsh, B. C., Farrington, D. P., & Thomas, A. L. (2019).** *CCTV surveillance for crime prevention: A 40-year systematic review with meta-analysis.* Criminology & Public Policy, 18(1), 135–159. DOI: `10.1111/1745-9133.12419`.
18. **Kritter, J., Brévilliers, M., Lepagnot, J., & Idoumghar, L. (2019).** *On the optimal placement of cameras for surveillance and the underlying set cover problem.* Applied Soft Computing, 74, 133–153. DOI: `10.1016/j.asoc.2018.10.025`.
19. **Malhotra, A., Singh, D., Dadlani, T., & Morales, L. Y. (2022).** *Optimizing Camera Placements for Overlapped Coverage with 3D Camera Projections.* Proc. IEEE International Conference on Robotics and Automation (ICRA 2022). DOI: `10.48550/arXiv.2203.10479`.
20. **Chen, Z., Lai, Z., Song, C., Zhang, X., & Cheng, J. C. P. (2023).** *Smart camera placement for building surveillance using OpenBIM and an efficient Bi-level optimization approach.* Journal of Building Engineering, 77, 107257. DOI: `10.1016/j.jobe.2023.107257`.
21. **Smith, B. T. (2018).** *Understanding shoplifting of fast-moving consumer goods: An application of the CRAVED model.* Security Journal, 31(2), 428–450. DOI: `10.1057/s41284-017-0108-z`.
22. **Minoux, M. (1978).** *Accelerated greedy algorithms for maximizing submodular set functions.* In J. Stoer (Ed.), Optimization Techniques, Lecture Notes in Control and Information Sciences (LNCIS), Vol. 7, pp. 234–243, Springer. DOI: `10.1007/BFb0006528`.
23. **Chen, X., & Davis, J. (2008).** *An Occlusion Metric for Selecting Robust Camera Configurations.* Machine Vision and Applications, 19(4), 217–222. DOI: `10.1007/s00138-007-0094-y`.
