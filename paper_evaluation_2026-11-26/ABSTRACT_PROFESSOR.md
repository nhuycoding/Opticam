# OptiCam-Retail: Technical Reference, Mathematical Formulation & Empirical Proofs (`v2`, 2026-11-30)

> **Summary**
> **OptiCam-Retail (`v2`)** solves multi-camera 3D retail placement (`50–2,000 m²`, `K = 1..100+`) using 3D frustum/AABB visibility at dual target planes (`1.6 m` face, `1.0 m` hand), IEC 62676-4 DORI utility `[1.0, 0.75, 0.40, 0.20, 0.0]`, continuous CRAVED risk weights $W_j \in [1, 5]$, aisle-aligned candidate pools with optical-class bucketing, Two-Stage `kpi_hybrid` with compulsory `1.0 m` (`80%`) KPI gating, and $K \ge 4$ spatial dispersion.
> - **Literature Baseline (`N=50` small unseen, `K=3–4`):** Reaches `98.8%–99.2%` of exact HiGHS MILP (`400–672×` faster), beats `Erdem-06`, `Aziz-24`, `Kim-19`, and `Wang-13` **`50–0–0`** ($p_{\text{Holm}} < 10^{-6}$), achieving `98%` (`K=3`) and `100%` (`K=4`) KPI pass (`2.48` avg Min-$K$).
> - **Extended `v2` Suite (`23` unique present layouts, `5×24=120` perturbed folds, `5×50=250` unseen `50–2,240 m²`):** Achieves **`95.7%` (`22/23`)** Red/Yellow pass and **`91.3%` (`21/23`)** 3-KPI pass (`HeadOnly 12.50% -> 4.36%`), and **`94.0%` (`235/250`)** 3-KPI pass across unseen cohorts (**`100%` = `30/30` on `600–2,240 m²` supermarkets**, $p_{\text{Holm}} < 10^{-6}$ hand gain). *(Glossary: [`GLOSSARY.md`](../GLOSSARY.md); Audit: [`COMPREHENSIVE_EVALUATION_OVERVIEW.md`](./COMPREHENSIVE_EVALUATION_OVERVIEW.md).)*

---

## 1. System Pipeline

Both the browser Web Worker ([`optimizer.ts`](../frontend/src/core/optimizer.ts)) and Python API ([`greedy_optimizer.py`](../backend/greedy_optimizer.py), [`main.py`](../backend/main.py)) execute the shared deterministic formulation (`0.00e+00` parity on baseline small/mid layouts):

```mermaid
flowchart LR
    A["1. Grid & Risk<br/>g in [0.1,2.0]m, W_j in [1,5], CRAVED"] --> B["2. Candidate Pool (K>=4 Scaled)<br/>Wall + Ceiling + Aisle Midpoints, Bucketed"]
    B --> C["3. Dual-Height 3D Raycast<br/>1.6m Face + 1.0m Hand (shared XY AABB)"]
    C --> D["4. kpi_hybrid + Dispersion<br/>Stage 1 Red -> Stage 2 + Swaps + hardSep"]
    D --> E["5. Compulsory Min-K & Schedule<br/>Red>=95%, Yel>=80%, Hand>=80% + K Cams"]
```

---

## 2. Core Equations & Geometric Definitions

### 2.1 Grid, Floor Polygon & 90° Rotation
- Room bounds: $W, H \in [3, 80]\text{ m}$, ceiling height $H_{\text{ceil}} \in [2.4, 6.0]\text{ m}$ (default `3.2 m`), grid step $g \in [0.1, 2.0]\text{ m}$ (cap `12,000` cells), center $(x_c, y_r) = ((c + 0.5)g,\, (r + 0.5)g)$. Unmonitored rooms (`monitor = false`) and exterior floor polygon regions are excluded from $J_{\text{free}}$.
- Sub-grid $3 \times 3$ refinement marks tight $< 0.44\text{ m}$ crevices as solid. Clockwise $90^\circ$ rotation transforms $(x', y') = (H_{\text{old}} - y, x)$, $(w', h') = (h, w)$, $\text{pan}' = (\text{pan} + 90^\circ) \bmod 360^\circ$.
- Grid discretization (`0.50 m` vs `0.25 m` vs `0.10 m` reference) validated via Roache GCI refinement ([`phase3_proof_results.json`](./data/phase3_proof_results.json), `<= 0.53 pp` gap `0.25 m` vs `0.10 m`).

### 2.2 Continuous Distance-Decay Risk ($W_j$) & CRAVED Shelf Tiers
$$W_o(j) = 1 + (W_{\max} - 1)\left(1 - \operatorname{clamp}\!\left(\frac{d_o(j) - r_0}{R - r_0},\; 0,\; 1\right)\right), \qquad W_{\text{auto}}(j) = \max\!\big(1,\, \max_o W_o(j)\big)$$
- $r_0 = 1.0\text{ m}$; $R = 2.5\text{ m}$ (POS/Entrance, $W_{\max}=5.0$) and $R = 2.0\text{ m}$ (Shelves: High `4.5`, Standard `3.0`, Bulky `1.8`). KPI bands: Red ($W \ge 4.0$), Yellow ($2.0 \le W < 4.0$).
- **CRAVED OLS Validation (`16` categories, [`craved.ts`](../frontend/src/core/craved.ts)):** Regressing shelf $w_{\max} \in [1.6, 4.8]$ onto `(C, R, A, V, E, D) in {1..5}^6` gives **`R² = 0.9941` (`RMSE = 0.0842`, Spearman `ρ = 0.9859`, `p = 2.81e-12`)**:
  $$\hat{w}_{\max} = -0.380 + 0.140 C + 0.102 R + 0.201 A + 0.368 V + 0.122 E + 0.155 D$$

### 2.3 3D Pinhole Projection & Dual-Height Ray-AABB Occlusion
$$\alpha_V = 2\arctan\!\left(\frac{\tan(\alpha_H/2)}{16/9}\right), \qquad r = \sqrt{\Delta x^2 + \Delta y^2 + \Delta z^2}, \qquad p_{c,j}(Z) = \frac{\text{Res}_H}{2\,r\,\tan(\alpha_H/2)}$$
$$\text{depth} = \text{along}\cos\theta - \Delta z\sin\theta > 0, \qquad |\text{right}| \le \text{depth}\tan(\alpha_H/2), \qquad |\text{up}| \le \text{depth}\tan(\alpha_V/2)$$
- Ray segment $[t_{\text{enter}}, t_{\text{exit}}]$ clears solid obstacle $o$ (`type !== 'entrance'`) iff $\min(H_c + t_{\text{enter}}\Delta z,\, H_c + t_{\text{exit}}\Delta z) > o.\text{elev}$.
- `dualPpmAt` shares the 2D polygon and XY box pass for $Z_{\text{face}} = 1.6\text{ m}$ and $Z_{\text{hand}} = 1.0\text{ m}$.

### 2.4 DORI Utility & `v2` Tuned Graded Dual-Height Scoring
- IEC 62676-4 ladder: `[>=250 -> 1.00, >=125 -> 0.75, >=62.5 -> 0.40, >=25 -> 0.20, <25 -> 0.00]`.
- For $W_j < 3.0$ or `dualHeight = false`, $F_{\text{eff}} = F(p_F)$. For priority zones $W_j \ge 3.0$ with `dualHeight = true`:
  $$F_{\text{eff}}(W_j, p_F, p_H) = F(p_F)\Big(\alpha(W_j) + \big(1 - \alpha(W_j)\big)\,M_{\text{hand}}(p_H)\Big)$$
  with $\alpha(W_j) = \mathbf{0.65}$ for both Red ($W_j \ge 4.0$) and high-priority shelves ($3.0 \le W_j < 4.0$, tightened from `0.80` in `v1` to suppress aisle hand-occlusion), and $M_{\text{hand}}(p_H) \in \{1.00_{\ge 125},\; 0.85_{\ge 62.5},\; 0.50_{\ge 25},\; 0.00_{<25}\}$.
- **`headOnly` Diagnostic:** Priority fraction / visible cells with $p_F \ge 25\text{ PPM}$ and $p_H < 25\text{ PPM}$. **`handCoverage`:** `%` of cells with $W_j \ge 3.0$ reaching $p_H \ge 62.5\text{ PPM}$ (compulsory KPI target **`80%`**).

### 2.5 High-`K` Candidate Scaling, Aisle Anchors, `kpi_hybrid` & Spatial Dispersion
1. **Optical-Class Bucketing & `K >= 4` Pool Scaling:** When raw distinct camera profiles $> 3$, pools bucket by `(round(fov/30)*30, res, round(range/5)*5)`. For $K \ge 4$, per-pool caps enforce $\ge \min(2000, \max(240, 5K))$ poses and a `2.4M` cell budget; spacing steps widen azimuth (`45°/2t -> 60°/2t -> 90°/1t`, checkerboard pan offset `(round(x+y)&1)*(aStep/2)`) while bounding grid step to retain $\ge \max(1.25 K, 8)$ anchors.
2. **Aisle-Midpoint Anchors (`dualHeight = true`):** Extracts wall & ceiling anchors at midpoints of `0.6–2.4 m` corridors between parallel tall fixtures ($o.\text{elev} \ge 1.2\text{ m}$).
3. **`v2` Two-Stage Objective & Hinges:**
   - Stage 1 ($t < \lceil 0.67 K \rceil \land \text{Red}\% < 95$): $\text{Gain}_1(c) = \Delta_{\text{Red}}(c)\frac{\sum_j W_j}{\max(1, |\text{Red}|)} + 0.1\,\Delta\Phi(c)$.
   - Stage 2 & 1-Swap Polish (`swapPasses` = `3` if $K \le 20$, `2` if $K \le 28$, `1` if $K \le 48$, `0` if $K > 48$):
     $$H(S) = \frac{\sum_j W_j}{100}\Big(2.00\max(0, 95-\text{Red}\%) + 1.00\max(0, 80-\text{Yel}\%) + \mathbb{I}_{\text{dual}}\big(0.85\max(0, 80-\text{Hand}\%) + 0.35\,\text{HeadOnly}_{\text{pri}}\%\big)\Big)$$
4. **Spatial Anti-Crowding ($K \ge 4$):** $R_c = \operatorname{clamp}(0.45\sqrt{A_{\text{span}}/K}, 1.1, 3.6)$, $d_{\text{hard}} = \min(1.0, 0.58 R_c)$. Candidates within $d < R_c$ incur quadratic penalty $0.35\,\bar{W}\,((R_c - d)/R_c)^2$, and tie-breaks add $0.25\,\bar{W}\min(d, 2.5 R_c)$.
5. **Compulsory Min-$K$ & Technical Camera Schedule:** `minimumCamerasForTargets` solves $K = 1..K_{\max}$ independently and requires $\text{Red}\% \ge 95\% \land \text{Yel}\% \ge 80\% \land (\neg\text{dual} \lor \text{Hand}\% \ge 80\%)$. Hardware efficiency is evaluated strictly by camera count $K$, with [`bom.ts`](../frontend/src/core/bom.ts) exporting actionable installation parameters (`id`, `mount`, `(X, Y, Z)`, `Pan°`/`Tilt°`, `FOV°`, resolution, range, and KPI summary).

---

## 3. Coarse-to-Fine Parameter Justification Summary (`0–100%` -> `1%` Zoom)

Across **all `23` unique present layouts (`50–2,000 m²`)** and **`50` unseen Cohort-1 stores** ([`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json)):

| Parameter | Empirical Value | Coarse (`0→10→…→100%`) & Fine (`1%`) Justification | Evidence File |
|---|---|---|---|
| **Priority Weights & CRAVED** | `(5, 3, 1)`, `[4.5, 3.0, 1.8]` | Saaty AHP `CR = 0.0066`; uniform `(1,1,1)` halves $K=4$ pass (`80%->40%`); Nelder–Mead `TOST p = 0.0007`; 16-goods CRAVED OLS `R² = 0.9941` | [`phase1_w1_pareto.csv`](./data/phase1_w1_pareto.csv), [`v2_constants_audit.json`](./data/v2_constants_audit.json) |
| **Red Target `τ_Red`** | **`95%`** | `0–90%` flat (`3.23` cams, `5.02 m²` uncov); `1%` zoom Kneedle peaks at **`95%`** on BOTH `Present-23` (`3.36` cams, `0.364`) & `Unseen-50` (`4.69` cams, `0.306`, `TOST p=0`); `96–100%` spikes `+0.77–2.60` cams (`8.7–16%` infeasible) | [`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json) |
| **Yellow Target `τ_Yellow`** | **`80%`** | `0–81%` completely flat on `Present-23` (`3.36` cams, `TOST` vs `84%` elbow `p = 4e-5`) & `Unseen-50` (`TOST p = 0`); `90–100%` spikes to `7.09` cams (`26.1%` infeasible) | [`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json) |
| **Compulsory `1.0 m` `τ_Hand`** | **`80%`** (Fixed) | Coarse `0–50%` leaves `15.4%` Head-Only; `v1` 1% Kneedle peaks at `80–81%`; `v2` remains `TOST`-equiv to local `85–86%` elbow (`p = 0.045` / `p = 0`), while `90–100%` causes `52.2%` infeasibility | [`v2_tkpi_yellow_hand.json`](./data/v2_tkpi_yellow_hand.json), [`v2_23layouts_proofs.json`](./data/v2_23layouts_proofs.json) |
| **`v2` Hinges & Dual-Height** | `yfs=0.65, λ_H=0.85, λ_HO=0.35, λ_R/Y=2.0/1.0` | Selected from `13`-config Pareto sweep (`P24 + TU30`); lifts `All-KPI` `87.0%->91.3%` (`23` layouts) & `90.8%->94.0%` (`250` unseen) while cutting Head-Only `34–36%` | [`v2_tuning_sweep.csv`](./data/v2_tuning_sweep.csv) |
| **High-`K` Dispersion** | `R_c=0.45√(A/K)`, `hardSep=0.58`, `w=0.35` | Eliminates `0.00 m` stacking (`minPair 0.38->2.58 m`, worst `1.52 m`, `100%` unique XY); invariant across `[0.35..0.55]` (`82.94%` flat plateau) | [`v2_tuning_sweep.json`](./data/v2_tuning_sweep.json) |

---

## 4. Controlled Literature & Multi-Scale Validation (`v1` + `v2`)

1. **vs. Published Baselines (`N=50`, `K=4`):** `OptiCam kpi_hybrid` (`100%` KPI, `98.13% W%`) beats `OptiCam-Hybrid` (`80%`, McNemar `10–0, p=0.00195`; `30–0` at $K=3$), `Erdem-06` (`6%`), `Aziz-24` (`24%`), `Kim-19` (`0%`), and `Wang-13` (`2–8%`) with **`50–0–0` (`r = 1.000, p_Holm < 10^{-6}`)** and **`98.8%–99.2%` of HiGHS MILP (`51` cases, `400–672×` faster)**.
2. **`v2` Cross-Fold (`5×24 = 120`) & Unseen Multi-Scale (`5×50 = 250`, `50–2,240 m²`):**
   - `5×24` Perturbed Presets: Hand `92.01% -> 94.29%` (`+2.28 pp`, `88/20/12`, `r=0.851, p_Holm < 1e-6`), Head-Only `6.42% -> 4.13%` (`-35.7%`, `p_Holm < 1e-6`), Weighted DORI `TOST p = 0.0000` (`±1 pp`).
   - `5×50` Unseen Cohorts (`N=250`): All-3-KPI `90.80% -> 94.00%` (`12–4`), Hand `96.34% -> 98.13%` (`+1.79 pp`, `r=0.804, p_Holm < 1e-6`), Head-Only `-21.0%` (`p_Holm < 1e-6`), **fewer `Min-K` cameras on `5/5` cohorts**, and **`30/30 (100.0%)` pass on `600–2,240 m²` mega stores** (`25/5/0` Hand wins, `+0.61 pp` Red).
