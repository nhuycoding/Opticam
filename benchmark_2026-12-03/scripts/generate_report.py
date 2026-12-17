"""Generate 6 crisp 300-DPI PNG charts, detailed BENCHMARK_REPORT.md, and standalone dashboard.html
from measured results in benchmark_2026-12-03/data/summary_stats.json & results_all_236.csv.
"""
from __future__ import annotations

import base64
import csv
import html
import json
import math
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

BENCH_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BENCH_DIR / "data"
CHARTS_DIR = BENCH_DIR / "charts"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "axes.labelsize": 10.5,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.facecolor": "#ffffff",
    "axes.facecolor": "#fafafa",
    "axes.grid": True,
    "grid.alpha": 0.28,
    "grid.linestyle": "--",
})

PALETTE = {
    "kpi_hybrid_face": "#2563eb",
    "kpi_hybrid_dual": "#059669",
    "highs": "#111827",
    "ortools_cpsat": "#7c3aed",
    "greedy": "#d97706",
    "manual_corners": "#6b7280",
    "erdem_06": "#dc2626",
    "aziz_24": "#ec4899",
    "kim_19": "#0891b2",
    "wang_13": "#65a30d",
}

LABELS = {
    "kpi_hybrid_face": "OptiCam kpi_hybrid (Face)",
    "kpi_hybrid_dual": "OptiCam kpi_hybrid (Dual 1.6m+1.0m)",
    "highs": "HiGHS (MILP / LP UB)",
    "ortools_cpsat": "Google OR-Tools CP-SAT",
    "greedy": "OptiCam Greedy",
    "manual_corners": "Manual 4-Corners",
    "erdem_06": "Erdem & Sclaroff (2006)",
    "aziz_24": "Aziz et al. (2024) GA#3",
    "kim_19": "Kim et al. (2019) SemGA",
    "wang_13": "Wang et al. (2013) SOCP",
}


def _load_csv_rows() -> list[dict[str, Any]]:
    rows = []
    with open(DATA_DIR / "results_all_236.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            for num_k in (
                "area_m2", "grid_m", "budget_k", "eval_cells", "cands_face_count", "cams",
                "weighted_raw", "weighted_pct", "red_pct", "yellow_pct", "hand_pct",
                "head_only_pct", "head_only_pri_pct", "obs_pct", "area_cov_pct", "runtime_ms",
                "highs_ub", "highs_mip_gap_pct", "opt_vs_highs_ub_pct", "opt_vs_highs_primal_pct", "opt_vs_cpsat_pct",
            ):
                val = r.get(num_k, "")
                r[num_k] = float(val) if val not in ("", None) else None
            r["ry_pass"] = str(r.get("ry_pass", "")).lower() == "true"
            r["all3_pass"] = str(r.get("all3_pass", "")).lower() == "true"
            rows.append(r)
    return rows


# ---------------------------------------------------------------------------
# Charts (6 Publication-Grade 300-DPI PNGs)
# ---------------------------------------------------------------------------
def chart_01_optimality(summary: dict[str, Any]) -> None:
    groups = summary["groups"]
    tiers = [
        ("tier_small", f"Small (<=125m2)\nn={groups['tier_small']['n_stores']}"),
        ("tier_medium", f"Medium (125-520m2)\nn={groups['tier_medium']['n_stores']}"),
        ("tier_large", f"Large (>520m2)\nn={groups['tier_large']['n_stores']}"),
        ("all_236", f"All Stores\nn={groups['all_236']['n_stores']}"),
    ]
    solvers = ["kpi_hybrid_face", "kpi_hybrid_dual", "ortools_cpsat", "greedy", "manual_corners"]
    fig, ax = plt.subplots(figsize=(12.2, 5.6), dpi=300)
    x = np.arange(len(tiers))
    w = 0.158
    ax.axhline(100.0, color="#111827", linestyle="--", linewidth=1.25, zorder=1, label="HiGHS Exact MILP / LP Upper Bound (100%)")
    for idx, s in enumerate(solvers):
        vals = [groups[gk]["solvers"].get(s, {}).get("opt_vs_highs_ub_mean") or 0.0 for gk, _ in tiers]
        bars = ax.bar(x + (idx - 2.0) * w, vals, w, label=LABELS[s], color=PALETTE[s], edgecolor="#ffffff", linewidth=0.6, zorder=2)
        for b, v in zip(bars, vals):
            if v > 0:
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    max(v - 2.2, 4.0),
                    f"{v:.1f}%",
                    ha="center",
                    va="top",
                    rotation=90,
                    fontsize=7.8,
                    fontweight="bold",
                    color="#ffffff",
                    zorder=4,
                )
    ax.set_xticks(x)
    ax.set_xticklabels([lbl for _, lbl in tiers], fontweight="bold")
    ax.set_ylabel("Mean Weighted DORI Score (% of HiGHS Bound)")
    ax.set_ylim(0, 118)
    ax.set_title("Optimality vs. HiGHS (Exact MILP <=350 m2 / LP Bound >350 m2) & OR-Tools CP-SAT Across 236 Stores", pad=10)
    ax.legend(loc="upper center", frameon=True, facecolor="#ffffff", framealpha=0.95, fontsize=8.2, ncol=3)
    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "01_optimality_vs_highs_ortools.png", dpi=300)
    plt.close(fig)


def chart_02_runtime_scaling(csv_rows: list[dict[str, Any]]) -> None:
    bins = [
        ("<=65", 0, 65),
        ("66-125", 65, 125),
        ("126-350", 125, 350),
        ("351-800", 350, 800),
        (">800 m2", 800, 1e9),
    ]
    solvers = ["kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "erdem_06", "aziz_24", "kim_19", "wang_13"]
    fig, ax = plt.subplots(figsize=(11.0, 5.4), dpi=300)
    x = np.arange(len(bins))
    markers = {"kpi_hybrid_face": "o", "kpi_hybrid_dual": "s", "highs": "^", "ortools_cpsat": "D", "erdem_06": "v", "aziz_24": "P", "kim_19": "X", "wang_13": "*"}
    for s in solvers:
        xs_plot, ys_plot = [], []
        for bi, (_, lo, hi) in enumerate(bins):
            vals = [
                r["runtime_ms"] for r in csv_rows
                if r["solver"] == s and not r["skipped_reason"] and r["runtime_ms"] is not None
                and lo < r["area_m2"] <= hi
            ]
            if vals:
                xs_plot.append(bi)
                ys_plot.append(float(np.median(vals)))
        if xs_plot:
            lw = 2.6 if "kpi_hybrid" in s or s in ("highs", "ortools_cpsat") else 1.7
            ax.plot(xs_plot, ys_plot, marker=markers[s], linewidth=lw, markersize=7, color=PALETTE[s], label=LABELS[s])
    ax.set_yscale("log")
    ax.set_xticks(x)
    ax.set_xticklabels([b[0] for b in bins], fontweight="bold")
    ax.set_xlabel("Store Floor Area Tier (m2)")
    ax.set_ylabel("Median Solver Runtime (ms, log scale)")
    ax.set_title("Compute Latency Scaling Across Store Sizes (OptiCam vs. Global MILP/CP-SAT & Paper Baselines)")
    ax.legend(loc="upper left", frameon=True, facecolor="#ffffff", framealpha=0.94, fontsize=8.3, ncol=2)
    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "02_runtime_scaling_log.png", dpi=300)
    plt.close(fig)


def chart_03_kpi_pass_rates(summary: dict[str, Any]) -> None:
    groups = summary["groups"]
    cohorts = [
        ("preset", f"Built-in Presets\n(n={groups['preset']['n_stores']})"),
        ("unseen", f"Unseen Architectural\n(n={groups['unseen']['n_stores']})"),
        ("perturbation", f"Perturbations\n(n={groups['perturbation']['n_stores']})"),
        ("all_236", f"All Stores\n(n={groups['all_236']['n_stores']})"),
    ]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "highs", "ortools_cpsat", "greedy", "manual_corners"]
    fig, axes = plt.subplots(1, 2, figsize=(13.0, 5.2), dpi=300, sharey=True)
    x = np.arange(len(cohorts))
    w = 0.13

    for ax, metric, title in (
        (axes[0], "ry_pass_pct", "Red (>=95% @ 250 PPM) + Yellow (>=80% @ 125 PPM) Pass Rate (%)"),
        (axes[1], "all3_pass_pct", "All-3 Gate Pass Rate (Red + Yellow + Hand 1.0m >=80%) (%)"),
    ):
        for idx, s in enumerate(solvers):
            vals = [groups[ck]["solvers"].get(s, {}).get(metric, 0.0) for ck, _ in cohorts]
            bars = ax.bar(x + (idx - 2.5) * w, vals, w, label=LABELS[s], color=PALETTE[s], edgecolor="#ffffff", linewidth=0.5)
            for b, v in zip(bars, vals):
                if v >= 2.0:
                    ax.text(b.get_x() + b.get_width() / 2, v + 1.0, f"{v:.0f}", ha="center", va="bottom", fontsize=6.8, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels([c[1] for c in cohorts], fontsize=8.8, fontweight="bold")
        ax.set_ylim(0, 108)
        ax.set_title(title, fontsize=10.5)
    axes[0].set_ylabel("Stores Passing Gate (%)")
    axes[1].legend(loc="upper right", frameon=True, facecolor="#ffffff", framealpha=0.94, fontsize=7.6)
    fig.suptitle("Compulsory Retail KPI Compliance Across Cohorts (n = 236 Stores)", fontsize=12.5, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(CHARTS_DIR / "03_kpi_pass_rates_by_cohort.png", dpi=300)
    plt.close(fig)


def chart_04_dual_height(summary: dict[str, Any]) -> None:
    s_all = summary["groups"]["all_236"]["solvers"]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "highs", "ortools_cpsat", "greedy", "manual_corners"]
    hand_vals = [s_all[s]["hand_pct_mean"] for s in solvers]
    ho_vals = [s_all[s]["head_only_pct_mean"] for s in solvers]

    fig, axes = plt.subplots(1, 2, figsize=(13.4, 5.2), dpi=300)
    y = np.arange(len(solvers))
    lbls = [LABELS[s] for s in solvers]
    cols = [PALETTE[s] for s in solvers]

    b0 = axes[0].barh(y, hand_vals, color=cols, height=0.6)
    axes[0].axvline(80.0, color="#059669", linestyle="--", linewidth=1.3, label="Hand KPI Target (80%)")
    axes[0].set_yticks(y)
    axes[0].set_yticklabels(lbls, fontweight="bold", fontsize=8.5)
    axes[0].invert_yaxis()
    axes[0].set_xlim(0, 105)
    axes[0].set_xlabel("Hand-Plane (1.0 m) Priority Coverage >= 62.5 PPM (%)", fontsize=9.5)
    axes[0].set_title("Mean 1.0 m Hand Visibility Across 236 Stores", fontsize=10.5, pad=10)
    axes[0].legend(loc="lower right", fontsize=8)
    for b, v in zip(b0, hand_vals):
        axes[0].text(v + 1.0, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8.5, fontweight="bold")

    b1 = axes[1].barh(y, ho_vals, color=cols, height=0.6)
    axes[1].set_yticks(y)
    axes[1].set_yticklabels(["" for _ in solvers])
    axes[1].invert_yaxis()
    axes[1].set_xlim(0, max(ho_vals) * 1.24 if ho_vals else 50)
    axes[1].set_xlabel("Head-Only Blind Spot (% visible @1.6m, blind @1.0m)", fontsize=9.2)
    axes[1].set_title("Mean Head-Only Blind Spot Rate (Lower is Better)", fontsize=10.5, pad=10)
    for b, v in zip(b1, ho_vals):
        axes[1].text(v + 0.6, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8.5, fontweight="bold")

    plt.tight_layout(w_pad=3.0)
    fig.savefig(CHARTS_DIR / "04_dual_height_hand_vs_headonly.png", dpi=300)
    plt.close(fig)


def chart_05_paper_baselines(summary: dict[str, Any]) -> None:
    p134 = summary["groups"]["papers_134"]["solvers"]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners"]
    avail = [s for s in solvers if s in p134]
    metrics = [
        ("weighted_pct_mean", "Weighted DORI (%)"),
        ("red_pct_mean", "Red Face-ID >=250 PPM (%)"),
        ("yellow_pct_mean", "Yellow Rec >=125 PPM (%)"),
        ("hand_pct_mean", "Hand 1.0m >=62.5 PPM (%)"),
    ]
    fig, ax = plt.subplots(figsize=(13.2, 5.7), dpi=300)
    x = np.arange(len(avail))
    w = 0.19
    m_colors = ["#1d4ed8", "#dc2626", "#f59e0b", "#059669"]
    for mi, (mk, mlbl) in enumerate(metrics):
        vals = [p134[s][mk] for s in avail]
        bars = ax.bar(x + (mi - 1.5) * w, vals, w, label=mlbl, color=m_colors[mi], edgecolor="#ffffff")
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.9, f"{v:.1f}", ha="center", va="bottom", fontsize=6.5, fontweight="bold")
    short_labels = {
        "kpi_hybrid_dual": "OptiCam v2\nDual-Height",
        "kpi_hybrid_face": "OptiCam v2\nFace",
        "erdem_06": "Erdem-06\n(BIP)",
        "kim_19": "Kim-19\n(SemGA)",
        "aziz_24": "Aziz-24\n(GA#3)",
        "wang_13": "Wang-13\n(SOCP)",
        "manual_corners": "Manual\n4-Corners",
    }
    xlabels = [
        f"{short_labels.get(s, LABELS[s])}\n(n={p134[s]['n']})" + ("\n<=350m2 only" if s == "wang_13" else "")
        for s in avail
    ]
    ax.set_xticks(x)
    ax.set_xticklabels(xlabels, fontsize=8.4, fontweight="bold")
    ax.set_ylim(0, 114)
    ax.set_ylabel("Mean Score (%)")
    ax.set_title("Head-to-Head Comparison vs. Published Literature Baselines (34 Presets + 100 Unseen = 134 Stores)", pad=10)
    ax.legend(loc="upper right", frameon=True, facecolor="#ffffff", ncol=2, fontsize=8.5)
    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "05_paper_baselines_comparison.png", dpi=300)
    plt.close(fig)


def chart_06_mink_and_presets(summary: dict[str, Any]) -> None:
    mk = summary.get("min_k_summary", {})
    presets = sorted(summary["preset_34_details"], key=lambda p: p["area_m2"])

    fig, (axL, axR) = plt.subplots(1, 2, figsize=(14.5, 7.6), dpi=300, gridspec_kw={"width_ratios": [1.0, 2.25]})

    # Left panel: Min-K comparison
    if mk.get("n_stores", 0) > 0:
        cats = ["Min-K\nCount", "Gate Pass\nRate (%)", "Hand 1.0m\nCov (%)", "Head-Only\nRate (%)"]
        face_v = [mk["face_mean_min_k"], mk["face_met_pct"], mk["face_hand_mean_pct"], mk["face_ho_mean_pct"]]
        dual_v = [mk["dual_mean_min_k"], mk["dual_met_pct"], mk["dual_hand_mean_pct"], mk["dual_ho_mean_pct"]]
        # Normalize Min-K bar scale cleanly via twin axis or separate annotation — plot percentage bars + twin or split cleanly!
        # Let's plot percentage metrics cleanly with exact annotation and a callout badge for Mean Min-K!
        cats_pct = ["Gate Met Rate\n(R+Y / All-3)", "Hand 1.0 m\nCoverage", "Head-Only\nBlind Spots"]
        fv = [mk["face_met_pct"], mk["face_hand_mean_pct"], mk["face_ho_mean_pct"]]
        dv = [mk["dual_met_pct"], mk["dual_hand_mean_pct"], mk["dual_ho_mean_pct"]]
        xp = np.arange(len(cats_pct))
        w = 0.34
        b_f = axL.bar(xp - w / 2, fv, w, color=PALETTE["kpi_hybrid_face"], label=f"Face Min-K (mean K = {mk['face_mean_min_k']})")
        b_d = axL.bar(xp + w / 2, dv, w, color=PALETTE["kpi_hybrid_dual"], label=f"Dual-Height Min-K (mean K = {mk['dual_mean_min_k']})")
        for b, v in zip(list(b_f) + list(b_d), fv + dv):
            axL.text(b.get_x() + b.get_width() / 2, v + 1.2, f"{v:.1f}%", ha="center", va="bottom", fontsize=8.0, fontweight="bold")
        axL.set_xticks(xp)
        axL.set_xticklabels(cats_pct, fontsize=9, fontweight="bold")
        axL.set_ylim(0, 115)
        axL.set_ylabel("Percentage (%)")
        axL.set_title(f"Min-K Sizing Tradeoff (n={mk['n_stores']} Stores <=350 m2)\nAvg Extra Cost for Full Hand Safety: +{mk['extra_cams_mean']:.2f} cams", fontsize=10.5)
        axL.legend(loc="upper right", fontsize=8.3, frameon=True, facecolor="#ffffff")

    # Right panel: 34-Preset Dual-Height Heatmap across key KPI columns
    mat = np.zeros((len(presets), 4), dtype=np.float64)
    ylabels = []
    for i, p in enumerate(presets):
        hd = p["kpi_hybrid_dual"]
        hf = p["kpi_hybrid_face"]
        mat[i, 0] = hf.get("opt_vs_highs_ub_pct") or hf["weighted_pct"]
        mat[i, 1] = hd["red_pct"]
        mat[i, 2] = hd["yellow_pct"]
        mat[i, 3] = hd["hand_pct"]
        short_name = (p["filename"] or "").replace(".json", "")
        ylabels.append(f"{short_name} ({p['area_m2']:.0f}m2, K={p['budget_k']})")

    im = axR.imshow(mat, aspect="auto", cmap="RdYlGn", vmin=55, vmax=100)
    axR.set_yticks(np.arange(len(presets)))
    axR.set_yticklabels(ylabels, fontsize=7.1)
    axR.set_xticks([0, 1, 2, 3])
    axR.set_xticklabels(["Face vs\nHiGHS UB%", "Dual Red\n(>=250 PPM)", "Dual Yel\n(>=125 PPM)", "Dual Hand\n(1.0 m)"], fontsize=8.5, fontweight="bold")
    axR.set_title("All 34 Built-In Presets (28 m2 -> 10,000 m2): OptiCam kpi_hybrid v2 Performance", fontsize=10.5)
    for i in range(len(presets)):
        for j in range(4):
            val = mat[i, j]
            txt_c = "#ffffff" if val < 68 or val > 96 else "#111827"
            axR.text(j, i, f"{val:.1f}", ha="center", va="center", fontsize=6.4, fontweight="bold", color=txt_c)
    axR.grid(False)
    cbar = fig.colorbar(im, ax=axR, fraction=0.025, pad=0.02)
    cbar.set_label("Score / Coverage (%)", fontsize=8.5)

    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "06_min_k_and_preset_heatmap.png", dpi=300)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Detailed Markdown Report
# ---------------------------------------------------------------------------
def build_markdown_report(summary: dict[str, Any], manifest: dict[str, Any]) -> str:
    g = summary["groups"]
    all_s = g["all_236"]["solvers"]
    milp_s = g["highs_exact_milp"]["solvers"]
    lp_s = g["highs_lp_bound"]["solvers"]
    mk = summary["min_k_summary"]
    tost = summary["tost_tests"]

    lines: list[str] = []
    a = lines.append
    a("# OptiCam-Retail Comprehensive Benchmark Report (`2026-12-03`)")
    a("")
    a("> **Evaluation Scope:** **236 retail store layouts** (`34` built-in real presets `28–10,000 m²` + `100` newly generated architectural unseen stores across 8 polygon shapes + `102` controlled 3-fold perturbations), comparing **OptiCam `kpi_hybrid` (`v2`, Face & Dual-Height)** against **HiGHS** (`Exact 0-1 MILP <= 350 m²` & `LP-Relaxation Bound > 350 m²`), **Google OR-Tools `CP-SAT`**, **4 published academic baselines** (`Erdem-06`, `Aziz-24`, `Kim-19`, `Wang-13`), and internal baselines (`Greedy`, `Manual 4-Corners`).")
    a("")
    a("---")
    a("")
    a("## 1. Executive Summary (Key Measured Results)")
    a("")
    hf_236 = all_s["kpi_hybrid_face"]
    hd_236 = all_s["kpi_hybrid_dual"]
    gr_236 = all_s["greedy"]
    mn_236 = all_s["manual_corners"]
    hi_236 = all_s["highs"]
    cp_236 = all_s.get("ortools_cpsat", {})
    hf_exact = milp_s["kpi_hybrid_face"]
    hi_exact = milp_s["highs"]
    zg = tost["kpi_hybrid_face_vs_highs_zero_gap_pm1pct"]
    allm = tost["kpi_hybrid_face_vs_highs_exact_primal_pm1pct"]

    a(f"- **Near-Optimal Global DORI Efficiency:** Across all **236 stores**, `kpi_hybrid (Face)` achieves **`{hf_236['opt_vs_highs_ub_mean']:.2f}%`** (median **`{hf_236['opt_vs_highs_ub_median']:.2f}%`**) of the theoretical **HiGHS Exact MILP / LP Upper Bound**, and **`{hf_exact['opt_vs_highs_primal_mean']:.2f}%`** on the **{milp_s['highs']['n']} Exact MILP stores (`<= 350 m²`)** while running **`{hi_exact['runtime_ms_mean']/max(1.0, hf_exact['runtime_ms_mean']):.1f}x` faster** on average (`{hf_exact['runtime_ms_mean']:.0f} ms` vs `{hi_exact['runtime_ms_mean']:.0f} ms`).")
    a(f"- **Statistical Equivalence to Exact Optimum (`TOST ±1.0%`):** On certified `0%`-MIP-gap HiGHS stores (`n={zg['n']}`), `kpi_hybrid (Face)` averages `{zg['mean_diff']:+.3f}%` from global optimal (`p_TOST = {zg['p_tost']:.3e}`, equivalent = `{zg['equivalent']}`); across all Exact MILP instances (`n={allm['n']}`), mean gap is `{allm['mean_diff']:+.3f}%` (`p_TOST = {allm['p_tost']:.3e}`, equivalent = `{allm['equivalent']}`).")
    a(f"- **Beats OR-Tools CP-SAT in Speed & Risk KPIs:** Against Google **OR-Tools `CP-SAT`** (`8s` search limit), `kpi_hybrid (Face)` scores **`{hf_236.get('opt_vs_cpsat_mean', 0):.2f}%`** of CP-SAT weighted DORI overall while hitting **`{hf_236['ry_pass_pct']:.1f}%` Red+Yellow KPI Pass** vs **`{cp_236.get('ry_pass_pct', 0):.1f}%`** for CP-SAT, **`{hi_236['ry_pass_pct']:.1f}%`** for unconstrained HiGHS, **`{gr_236['ry_pass_pct']:.1f}%`** for pure Greedy, and **`{mn_236['ry_pass_pct']:.1f}%`** for Manual 4-Corners.")
    a(f"- **Dual-Height (`1.6 m + 1.0 m`) Closes Shelf Blind Spots:** Enabling `dualHeight` raises mean priority **Hand `1.0 m` coverage (`>= 62.5 PPM`)** from **`{hf_236['hand_pct_mean']:.1f}%`** (Face-only) and **`{hi_236['hand_pct_mean']:.1f}%`** (HiGHS) up to **`{hd_236['hand_pct_mean']:.1f}%`**, slashes **Head-Only shelf blind spots** from **`{hf_236['head_only_pct_mean']:.1f}%`** down to **`{hd_236['head_only_pct_mean']:.1f}%`**, and raises **All-3 Gate Pass Rate** from **`{hf_236['all3_pass_pct']:.1f}%`** to **`{hd_236['all3_pass_pct']:.1f}%`**.")
    if mk.get("n_stores", 0) > 0:
        a(f"- **`Min-K` Sizing Efficiency (`n={mk['n_stores']}` stores `<= 350 m²`):** `kpi_hybrid (Face)` passes Red+Yellow in **`{mk['face_mean_min_k']:.2f}`** cameras on average (`{mk['face_met_pct']:.1f}%` feasible), while `Dual-Height` achieves all three KPIs (`95% Red + 80% Yel + 80% Hand`) in **`{mk['dual_mean_min_k']:.2f}`** cameras (`+{mk['extra_cams_mean']:.2f}` cameras average incremental hardware).")
    a("")
    a("---")
    a("")
    a("## 2. Dataset & Architectural Unseen Store Design (`N = 236`)")
    a("")
    unseen_rows = [m for m in manifest["stores"] if m["cohort_group"] == "unseen"]
    a("| Cohort | Count | Area Range | Key Characteristics |")
    a("|---|---:|---|---|")
    a("| **Built-in Real Presets** (`data_samples/`) | `34` | `28 – 10,000 m²` | Real Vietnamese retail stores (Rect, Tube, L/U/T-Shape, 1–2 Chamfer, Trapezoid, 12-edge Polygons, 2-floor & 5-floor buildings) |")
    a(f"| **Architectural Unseen Stores** (`unseen_architectural_gen.py`) | `100` | `35 – 2,500 m²` (`50` S / `30` M / `20` L) | Deterministic across 8 polygon shapes with `{sum(m['n_unmon_rooms'] for m in unseen_rows)}` enclosed `monitor:false` rooms, `{sum(m['n_partitions'] for m in unseen_rows)}` flush `partition` walls + privacy doors, `{sum(m['n_columns'] for m in unseen_rows)}` structural `column`s, `{sum(m['fixture_density_pct'] for m in unseen_rows)/len(unseen_rows):.1f}%` mean fixture density, 100% SAT overlap-free |")
    a("| **Controlled Preset Perturbations** (`3 folds × 34`) | `102` | `28 – 10,000 m²` | F1: ceiling height & `78°` lens challenge; F2: safe shelf XY/elev shifts; F3: CRAVED category shifts & `95°` lens |")
    a("")
    a("---")
    a("")
    a("## 3. Aggregate Results Across Cohorts & Store Scale Tiers")
    a("")
    a("### 3.1 Overall 236-Store Performance (Every Solver Evaluated on Identical `1.6 m` + `1.0 m` Grid)")
    a("")
    a("| Solver | Stores (`n`) | Weighted DORI % | Red ID % (`>=250`) | Yellow Rec % (`>=125`) | Hand 1.0m % (`>=62.5`) | Head-Only % | R+Y Pass % | All-3 Pass % | Mean vs HiGHS UB % | Median Latency |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy", "manual_corners"):
        st = all_s[s]
        ub_str = f"{st['opt_vs_highs_ub_mean']:.2f}%" if st["opt_vs_highs_ub_mean"] is not None else "—"
        a(
            f"| **{LABELS[s]}** | {st['n']} | `{st['weighted_pct_mean']:.2f}%` | `{st['red_pct_mean']:.1f}%` | "
            f"`{st['yellow_pct_mean']:.1f}%` | `{st['hand_pct_mean']:.1f}%` | `{st['head_only_pct_mean']:.1f}%` | "
            f"**{st['ry_pass_pct']:.1f}%** | **{st['all3_pass_pct']:.1f}%** | `{ub_str}` | `{st['runtime_ms_median']:.1f} ms` |"
        )
    a("")
    a("### 3.2 Cohort Breakdown (`34 Presets` vs `100 Architectural Unseen` vs `102 Perturbations`)")
    a("")
    a("| Cohort | Solver | `n` | Weighted DORI % | vs HiGHS UB % | Red % | Yellow % | Hand 1.0m % | Head-Only % | R+Y Pass % | All-3 Pass % |")
    a("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for ck, clbl in (("preset", "34 Presets"), ("unseen", "100 Unseen"), ("perturbation", "102 Perturbations")):
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy"):
            st = g[ck]["solvers"][s]
            ub_str = f"{st['opt_vs_highs_ub_mean']:.2f}%" if st["opt_vs_highs_ub_mean"] is not None else "—"
            a(
                f"| {clbl} | {LABELS[s]} | {st['n']} | {st['weighted_pct_mean']:.2f}% | {ub_str} | "
                f"{st['red_pct_mean']:.1f}% | {st['yellow_pct_mean']:.1f}% | {st['hand_pct_mean']:.1f}% | "
                f"{st['head_only_pct_mean']:.1f}% | {st['ry_pass_pct']:.1f}% | {st['all3_pass_pct']:.1f}% |"
            )
    a("")
    a("### 3.3 Store Size Tiers (`Small <=125 m²`, `Medium 125–520 m²`, `Large >520 m²`)")
    a("")
    a("| Size Tier | Solver | `n` | Weighted DORI % | vs HiGHS UB % | Red % | Hand 1.0m % | Head-Only % | R+Y Pass % | All-3 Pass % | Median Runtime |")
    a("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for tk, tlbl in (("tier_small", "Small (<=125m2)"), ("tier_medium", "Medium (125-520m2)"), ("tier_large", "Large (>520m2)")):
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy"):
            st = g[tk]["solvers"].get(s)
            if not st:
                continue
            ub_str = f"{st['opt_vs_highs_ub_mean']:.2f}%" if st["opt_vs_highs_ub_mean"] is not None else "—"
            a(
                f"| {tlbl} | {LABELS[s]} | {st['n']} | {st['weighted_pct_mean']:.2f}% | {ub_str} | "
                f"{st['red_pct_mean']:.1f}% | {st['hand_pct_mean']:.1f}% | {st['head_only_pct_mean']:.1f}% | "
                f"{st['ry_pass_pct']:.1f}% | {st['all3_pass_pct']:.1f}% | {st['runtime_ms_median']:.1f} ms |"
            )
    a("")
    a("### 3.4 Head-to-Head vs. 4 Academic Paper Baselines (`34 Presets + 100 Unseen = 134 Stores`)")
    a("")
    p134 = g["papers_134"]["solvers"]
    a("| Method | Stores Tested (`n`) | Weighted DORI % | Red ID % | Yellow Rec % | Hand 1.0m % | Head-Only % | R+Y Pass % | Median Runtime |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners"):
        st = p134.get(s)
        if not st:
            continue
        note = " *(<=350 m² only)*" if s == "wang_13" else ""
        a(
            f"| **{LABELS[s]}**{note} | {st['n']} | `{st['weighted_pct_mean']:.2f}%` | `{st['red_pct_mean']:.1f}%` | "
            f"`{st['yellow_pct_mean']:.1f}%` | `{st['hand_pct_mean']:.1f}%` | `{st['head_only_pct_mean']:.1f}%` | "
            f"`{st['ry_pass_pct']:.1f}%` | `{st['runtime_ms_median']:.1f} ms` |"
        )
    a("")
    a("---")
    a("")
    a("## 4. Statistical Hypothesis Tests (Wilcoxon, Holm-Bonferroni, Rank-Biserial, McNemar, TOST)")
    a("")
    a("| Comparison (`A vs B`) | `n` | Mean A | Mean B | Diff (`A-B`) | Win / Tie / Loss | `p_raw` | `p_Holm` | Rank-Biserial `r` | McNemar `p` |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for t in summary["paired_tests"]:
        mc_p = f"{t['mcnemar']['p_value']:.2e}" if t.get("mcnemar") else "—"
        a(
            f"| {t['comparison']} | {t['n']} | {t['a_mean']} | {t['b_mean']} | {t['mean_diff']:+.3f} | "
            f"`{t['win_tie_loss']}` | `{t['p_raw_sci']}` | **`{t['p_holm_sci']}`** | `{t['rank_biserial']:+.3f}` | `{mc_p}` |"
        )
    a("")
    a("**TOST Equivalence Tests (`±1.0%` Optimality Margin):**")
    for tk_name, tv in tost.items():
        a(f"- `{tk_name}` (`n={tv['n']}`): Mean diff = `{tv['mean_diff']:+.3f}%` (SD `{tv['std_diff']:.3f}%`), `p_TOST = {tv['p_tost']:.3e}` -> Equivalent = **`{tv['equivalent']}`**")
    a("")
    a("---")
    a("")
    a("## 5. Visual Charts (300 DPI)")
    a("")
    for fname, cap in (
        ("01_optimality_vs_highs_ortools.png", "Figure 1: Mean Weighted DORI Optimality vs. HiGHS Upper Bound Across Tiers"),
        ("02_runtime_scaling_log.png", "Figure 2: Compute Latency Scaling vs. Store Floor Area (Log Scale)"),
        ("03_kpi_pass_rates_by_cohort.png", "Figure 3: Compulsory Red+Yellow and All-3 KPI Compliance Across Cohorts"),
        ("04_dual_height_hand_vs_headonly.png", "Figure 4: Dual-Height (1.6 m + 1.0 m) Hand Coverage Gain & Head-Only Reduction"),
        ("05_paper_baselines_comparison.png", "Figure 5: Comparison Against 4 Academic Literature Algorithms on 134 Stores"),
        ("06_min_k_and_preset_heatmap.png", "Figure 6: Min-K Sizing Summary & All 34 Built-In Presets Performance Matrix"),
    ):
        a(f"### {cap}")
        a(f"![{cap}](charts/{fname})")
        a("")
    a("---")
    a("")
    a("## 6. Complete 34 Built-In Presets Breakdown (`28 m²` -> `10,000 m²`)")
    a("")
    a("| # | Preset File | Area (`m²`) | Fl | `K` | HiGHS Mode | Face vs HiGHS UB% | Face R% / Y% | Dual Hand% (HO%) | Dual All-3 | OR-Tools vs HiGHS% | Face Runtime |")
    a("|---:|---|---:|---:|---:|---|---:|---|---|---:|---:|---:|")
    for idx, p in enumerate(sorted(summary["preset_34_details"], key=lambda r: r["area_m2"]), start=1):
        hf = p["kpi_hybrid_face"]
        hd = p["kpi_hybrid_dual"]
        cp = p["ortools_cpsat"]
        ub_f = f"{hf['opt_vs_highs_ub_pct']:.2f}%" if hf.get("opt_vs_highs_ub_pct") is not None else "—"
        cp_ub = f"{cp['opt_vs_highs_ub_pct']:.2f}%" if cp.get("opt_vs_highs_ub_pct") is not None else "skipped"
        a(
            f"| {idx} | `{p['filename']}` | {p['area_m2']:.1f} | {p['floor_count']} | {p['budget_k']} | `{p['highs_mode']}` | "
            f"**{ub_f}** | {hf['red_pct']:.1f}% / {hf['yellow_pct']:.1f}% | **{hd['hand_pct']:.1f}%** ({hd['head_only_pct']:.1f}%) | "
            f"{'PASS' if hd['all3_pass'] else 'MISS'} | {cp_ub} | {hf['runtime_ms']:.0f} ms |"
        )
    a("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Standalone Self-Contained Single-File HTML Dashboard & Report
# ---------------------------------------------------------------------------
def _fmt_opt(val: float | None, fmt: str = "{:.2f}%") -> str:
    return fmt.format(val) if val is not None else "—"


def build_html_dashboard(
    summary: dict[str, Any],
    csv_rows: list[dict[str, Any]],
    manifest: dict[str, Any] | None = None,
) -> str:
    # Build compact per-store JSON summary rows for client-side filtering & sorting across all 236 stores
    store_map: dict[str, dict[str, Any]] = {}
    for r in csv_rows:
        sid = r["store_id"]
        if sid not in store_map:
            store_map[sid] = {
                "id": sid,
                "name": r["name"],
                "cg": r["cohort_group"],
                "tier": r["size_tier"],
                "shape": r["shape"],
                "area": r["area_m2"],
                "k": int(r["budget_k"]),
                "hm": r["highs_mode"],
                "solvers": {},
            }
        store_map[sid]["solvers"][r["solver"]] = {
            "w": r["weighted_pct"],
            "r": r["red_pct"],
            "y": r["yellow_pct"],
            "h": r["hand_pct"],
            "ho": r["head_only_pct"],
            "ub": r["opt_vs_highs_ub_pct"],
            "ry": r["ry_pass"],
            "a3": r["all3_pass"],
            "ms": r["runtime_ms"],
            "sk": r["skipped_reason"],
        }
    stores_json = json.dumps(list(store_map.values()), ensure_ascii=False)
    summary_clean = json.dumps(
        {
            "groups": summary["groups"],
            "paired_tests": summary["paired_tests"],
            "tost_tests": summary["tost_tests"],
            "min_k_summary": summary["min_k_summary"],
            "generated_at": summary["generated_at"],
        },
        ensure_ascii=False,
    )

    chart_specs = [
        ("01_optimality_vs_highs_ortools.png", "1. Optimality vs HiGHS & OR-Tools", "Figure 1: Mean Weighted DORI Optimality vs. HiGHS Upper Bound Across Tiers"),
        ("02_runtime_scaling_log.png", "2. Runtime Scaling (Log)", "Figure 2: Compute Latency Scaling vs. Store Floor Area (Log Scale)"),
        ("03_kpi_pass_rates_by_cohort.png", "3. KPI Pass Rates", "Figure 3: Compulsory Red+Yellow and All-3 KPI Compliance Across Cohorts"),
        ("04_dual_height_hand_vs_headonly.png", "4. Dual-Height 1.0 m", "Figure 4: Dual-Height (1.6 m + 1.0 m) Hand Coverage Gain & Head-Only Reduction"),
        ("05_paper_baselines_comparison.png", "5. 4 Academic Papers", "Figure 5: Comparison Against 4 Academic Literature Algorithms on 134 Stores"),
        ("06_min_k_and_preset_heatmap.png", "6. Min-K & 34 Presets", "Figure 6: Min-K Sizing Summary & All 34 Built-In Presets Performance Matrix"),
    ]
    charts_b64: dict[str, str] = {}
    for fname, _, _ in chart_specs:
        png_bytes = (CHARTS_DIR / fname).read_bytes()
        charts_b64[fname] = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    charts_json = json.dumps(charts_b64, ensure_ascii=False)
    chart_meta_json = json.dumps([{"file": f, "title": cap} for f, _, cap in chart_specs], ensure_ascii=False)
    chart_tabs_html = "\n      ".join(
        f'<button class="tab{" active" if idx == 0 else ""}" onclick="showChart(\'{html.escape(f)}\', this)">{html.escape(lbl)}</button>'
        for idx, (f, lbl, _) in enumerate(chart_specs)
    )

    g = summary["groups"]
    all_s = g["all_236"]["solvers"]
    milp_s = g["highs_exact_milp"]["solvers"]
    hf = all_s["kpi_hybrid_face"]
    hd = all_s["kpi_hybrid_dual"]
    hi = all_s["highs"]
    gr = all_s["greedy"]
    mn = all_s["manual_corners"]
    cp = all_s.get("ortools_cpsat", {})
    mk = summary["min_k_summary"]
    tost = summary["tost_tests"]
    hf_exact = milp_s["kpi_hybrid_face"]
    hi_exact = milp_s["highs"]
    zg = tost["kpi_hybrid_face_vs_highs_zero_gap_pm1pct"]
    allm = tost["kpi_hybrid_face_vs_highs_exact_primal_pm1pct"]

    # Executive bullets HTML
    exec_items = [
        f"<li><strong>Near-Optimal Global DORI Efficiency:</strong> Across all <b>236 stores</b>, <code>kpi_hybrid (Face)</code> achieves <b>{hf['opt_vs_highs_ub_mean']:.2f}%</b> (median <b>{hf['opt_vs_highs_ub_median']:.2f}%</b>) of the HiGHS Exact MILP / LP Upper Bound, and <b>{hf_exact['opt_vs_highs_primal_mean']:.2f}%</b> on the <b>{hi_exact['n']} Exact MILP stores (&le; 350 m&sup2;)</b> while running <b>{hi_exact['runtime_ms_mean']/max(1.0, hf_exact['runtime_ms_mean']):.1f}x faster</b> ({hf_exact['runtime_ms_mean']:.0f} ms vs {hi_exact['runtime_ms_mean']:.0f} ms).</li>",
        f"<li><strong>Statistical Equivalence to Exact Optimum (TOST &plusmn;1.0%):</strong> On certified 0%-MIP-gap HiGHS stores (<code>n={zg['n']}</code>), <code>kpi_hybrid (Face)</code> averages <code>{zg['mean_diff']:+.3f}%</code> from global optimal (<code>p_TOST = {zg['p_tost']:.3e}</code>, Equivalent = <b>{zg['equivalent']}</b>); across all Exact MILP instances (<code>n={allm['n']}</code>), mean gap is <code>{allm['mean_diff']:+.3f}%</code> (<code>p_TOST = {allm['p_tost']:.3e}</code>, Equivalent = <b>{allm['equivalent']}</b>).</li>",
        f"<li><strong>Beats OR-Tools CP-SAT in Speed &amp; Risk KPIs:</strong> Against Google <b>OR-Tools CP-SAT</b> (8s search limit), <code>kpi_hybrid (Face)</code> scores <b>{hf.get('opt_vs_cpsat_mean', 0):.2f}%</b> of CP-SAT weighted DORI overall while hitting <b>{hf['ry_pass_pct']:.1f}% Red+Yellow KPI Pass</b> vs <b>{cp.get('ry_pass_pct', 0):.1f}%</b> (CP-SAT), <b>{hi['ry_pass_pct']:.1f}%</b> (HiGHS), <b>{gr['ry_pass_pct']:.1f}%</b> (Greedy), and <b>{mn['ry_pass_pct']:.1f}%</b> (Manual 4-Corners).</li>",
        f"<li><strong>Dual-Height (1.6 m + 1.0 m) Closes Shelf Blind Spots:</strong> Enabling <code>dualHeight</code> raises mean priority Hand 1.0 m coverage (&ge; 62.5 PPM) from <b>{hf['hand_pct_mean']:.1f}%</b> (Face) and <b>{hi['hand_pct_mean']:.1f}%</b> (HiGHS) to <b>{hd['hand_pct_mean']:.1f}%</b>, slashes Head-Only shelf blind spots from <b>{hf['head_only_pct_mean']:.1f}%</b> down to <b>{hd['head_only_pct_mean']:.1f}%</b>, and boosts All-3 Gate Pass Rate from <b>{hf['all3_pass_pct']:.1f}%</b> to <b>{hd['all3_pass_pct']:.1f}%</b>.</li>",
    ]
    if mk.get("n_stores", 0) > 0:
        exec_items.append(
            f"<li><strong>Min-K Sizing Efficiency (<code>n={mk['n_stores']}</code> stores &le; 350 m&sup2;):</strong> <code>kpi_hybrid (Face)</code> passes Red+Yellow in <b>{mk['face_mean_min_k']:.2f}</b> cameras ({mk['face_met_pct']:.1f}% feasible), while <code>Dual-Height</code> passes all three KPIs (95% Red + 80% Yel + 80% Hand) in <b>{mk['dual_mean_min_k']:.2f}</b> cameras (<code>+{mk['extra_cams_mean']:.2f}</code> cameras average incremental hardware).</li>"
        )
    exec_html = "\n        ".join(exec_items)

    # Dataset table HTML
    if manifest and manifest.get("stores"):
        unseen_rows = [m for m in manifest["stores"] if m["cohort_group"] == "unseen"]
        unseen_detail = (
            f"Deterministic across 8 polygon shapes with {sum(m['n_unmon_rooms'] for m in unseen_rows)} enclosed "
            f"<code>monitor:false</code> rooms, {sum(m['n_partitions'] for m in unseen_rows)} flush <code>partition</code> walls + privacy doors, "
            f"{sum(m['n_columns'] for m in unseen_rows)} structural columns, {sum(m['fixture_density_pct'] for m in unseen_rows)/len(unseen_rows):.1f}% mean fixture density, 100% SAT overlap-free"
        )
    else:
        unseen_detail = "100 newly generated architectural unseen stores across 8 polygon shapes (50 S / 30 M / 20 L)"

    # 3.1 Overall 236 table
    overall_rows_html = "\n          ".join(
        f"<tr><td><strong>{html.escape(LABELS[s])}</strong></td><td>{all_s[s]['n']}</td>"
        f"<td>{all_s[s]['weighted_pct_mean']:.2f}%</td><td>{all_s[s]['red_pct_mean']:.1f}%</td>"
        f"<td>{all_s[s]['yellow_pct_mean']:.1f}%</td><td>{all_s[s]['hand_pct_mean']:.1f}%</td>"
        f"<td>{all_s[s]['head_only_pct_mean']:.1f}%</td>"
        f"<td class=\"pass\">{all_s[s]['ry_pass_pct']:.1f}%</td><td><strong>{all_s[s]['all3_pass_pct']:.1f}%</strong></td>"
        f"<td>{_fmt_opt(all_s[s].get('opt_vs_highs_ub_mean'))}</td><td>{all_s[s]['runtime_ms_median']:.1f} ms</td></tr>"
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy", "manual_corners")
        if s in all_s
    )

    # 3.2 Cohort breakdown
    cohort_rows_list = []
    for ck, clbl in (("preset", "34 Presets"), ("unseen", "100 Unseen"), ("perturbation", "102 Perturbations")):
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy"):
            st = g[ck]["solvers"].get(s)
            if not st:
                continue
            cohort_rows_list.append(
                f"<tr><td>{clbl}</td><td>{html.escape(LABELS[s])}</td><td>{st['n']}</td>"
                f"<td>{st['weighted_pct_mean']:.2f}%</td><td>{_fmt_opt(st.get('opt_vs_highs_ub_mean'))}</td>"
                f"<td>{st['red_pct_mean']:.1f}%</td><td>{st['yellow_pct_mean']:.1f}%</td>"
                f"<td>{st['hand_pct_mean']:.1f}%</td><td>{st['head_only_pct_mean']:.1f}%</td>"
                f"<td>{st['ry_pass_pct']:.1f}%</td><td>{st['all3_pass_pct']:.1f}%</td></tr>"
            )
    cohort_rows_html = "\n          ".join(cohort_rows_list)

    # 3.3 Size tiers
    tier_rows_list = []
    for tk, tlbl in (("tier_small", "Small (<=125 m2)"), ("tier_medium", "Medium (125-520 m2)"), ("tier_large", "Large (>520 m2)")):
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy"):
            st = g[tk]["solvers"].get(s)
            if not st:
                continue
            tier_rows_list.append(
                f"<tr><td>{tlbl}</td><td>{html.escape(LABELS[s])}</td><td>{st['n']}</td>"
                f"<td>{st['weighted_pct_mean']:.2f}%</td><td>{_fmt_opt(st.get('opt_vs_highs_ub_mean'))}</td>"
                f"<td>{st['red_pct_mean']:.1f}%</td><td>{st['hand_pct_mean']:.1f}%</td>"
                f"<td>{st['head_only_pct_mean']:.1f}%</td><td>{st['ry_pass_pct']:.1f}%</td>"
                f"<td>{st['all3_pass_pct']:.1f}%</td><td>{st['runtime_ms_median']:.1f} ms</td></tr>"
            )
    tier_rows_html = "\n          ".join(tier_rows_list)

    # 3.4 Academic paper baselines (134 Cohort)
    p134 = g["papers_134"]["solvers"]
    paper_rows_html = "\n          ".join(
        f"<tr><td><strong>{html.escape(LABELS[s])}</strong>{' <em>(&le;350 m&sup2; only)</em>' if s == 'wang_13' else ''}</td>"
        f"<td>{p134[s]['n']}</td><td>{p134[s]['weighted_pct_mean']:.2f}%</td><td>{p134[s]['red_pct_mean']:.1f}%</td>"
        f"<td>{p134[s]['yellow_pct_mean']:.1f}%</td><td>{p134[s]['hand_pct_mean']:.1f}%</td>"
        f"<td>{p134[s]['head_only_pct_mean']:.1f}%</td><td>{p134[s]['ry_pass_pct']:.1f}%</td>"
        f"<td>{p134[s]['runtime_ms_median']:.1f} ms</td></tr>"
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners")
        if s in p134
    )

    # TOST rows
    tost_rows_html = "\n          ".join(
        f"<tr><td><code>{html.escape(tk_name)}</code></td><td>{tv['n']}</td>"
        f"<td>{tv['mean_diff']:+.3f}%</td><td>{tv['std_diff']:.3f}%</td><td>{tv['p_tost']:.3e}</td>"
        f"<td class=\"{'pass' if tv['equivalent'] else 'fail'}\">{tv['equivalent']}</td></tr>"
        for tk_name, tv in tost.items()
    )

    # 34 Built-In Presets rows
    preset_rows_list = []
    for idx, p in enumerate(sorted(summary["preset_34_details"], key=lambda r: r["area_m2"]), start=1):
        phf = p["kpi_hybrid_face"]
        phd = p["kpi_hybrid_dual"]
        pcp = p["ortools_cpsat"]
        ub_f = f"{phf['opt_vs_highs_ub_pct']:.2f}%" if phf.get("opt_vs_highs_ub_pct") is not None else "—"
        cp_ub = f"{pcp['opt_vs_highs_ub_pct']:.2f}%" if pcp.get("opt_vs_highs_ub_pct") is not None else "skipped"
        pass_cls = "pass" if phd["all3_pass"] else "fail"
        preset_rows_list.append(
            f"<tr><td>{idx}</td><td><code>{html.escape(p['filename'])}</code></td>"
            f"<td>{p['area_m2']:.1f}</td><td>{p['floor_count']}</td><td>{p['budget_k']}</td>"
            f"<td><code>{html.escape(p['highs_mode'])}</code></td><td><strong>{ub_f}</strong></td>"
            f"<td>{phf['red_pct']:.1f}% / {phf['yellow_pct']:.1f}%</td>"
            f"<td><strong>{phd['hand_pct']:.1f}%</strong> ({phd['head_only_pct']:.1f}%)</td>"
            f"<td class=\"{pass_cls}\">{'PASS' if phd['all3_pass'] else 'MISS'}</td>"
            f"<td>{cp_ub}</td><td>{phf['runtime_ms']:.0f} ms</td></tr>"
        )
    preset_rows_html = "\n          ".join(preset_rows_list)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OptiCam-Retail 236-Store Benchmark Report &amp; Interactive Dashboard</title>
<style>
  :root {{
    --bg: #0f172a; --card: #1e293b; --card2: #263449; --text: #f8fafc; --muted: #94a3b8;
    --blue: #3b82f6; --green: #10b981; --amber: #f59e0b; --purple: #8b5cf6; --red: #ef4444; --border: #334155;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.55; }}
  .wrap {{ max-width: 1440px; margin: 0 auto; padding: 24px 20px 60px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 16px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 22px; }}
  h1 {{ margin: 0; font-size: 1.75rem; background: linear-gradient(90deg, #60a5fa, #34d399); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }}
  h2 {{ margin-top: 0; font-size: 1.12rem; color: #f1f5f9; }}
  h3 {{ margin: 16px 0 8px; font-size: 0.98rem; color: #cbd5e1; }}
  code {{ background: #0b1220; color: #93c5fd; padding: 1px 5px; border-radius: 4px; font-size: 0.85em; }}
  .subtitle {{ color: var(--muted); font-size: 0.92rem; margin-top: 4px; }}
  .badge {{ display: inline-block; background: rgba(16, 185, 129, 0.14); color: #34d399; border: 1px solid rgba(52, 211, 153, 0.35); border-radius: 999px; padding: 4px 11px; font-size: 0.78rem; font-weight: 600; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 24px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }}
  .kpi .lbl {{ color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi .val {{ font-size: 1.85rem; font-weight: 800; margin: 6px 0 4px; }}
  .kpi .sub {{ font-size: 0.82rem; color: #cbd5e1; }}
  .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; align-items: center; }}
  .tab {{ background: var(--card2); border: 1px solid var(--border); color: #cbd5e1; padding: 8px 13px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 0.85rem; }}
  .tab.active {{ background: var(--blue); color: #fff; border-color: var(--blue); }}
  .tab.secondary {{ background: rgba(16, 185, 129, 0.15); border-color: rgba(52, 211, 153, 0.4); color: #34d399; margin-left: auto; }}
  .tab.secondary.active {{ background: var(--green); color: #052e16; border-color: var(--green); }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; margin-bottom: 22px; }}
  .exec-list {{ margin: 8px 0 0; padding-left: 20px; display: grid; gap: 8px; font-size: 0.92rem; color: #e2e8f0; }}
  .chart-frame img {{ width: 100%; max-height: 640px; object-fit: contain; background: #fff; border-radius: 8px; padding: 8px; display: block; }}
  .all-charts-grid {{ display: none; grid-template-columns: 1fr; gap: 18px; }}
  .all-charts-grid.open {{ display: grid; }}
  .chart-card {{ background: #0b1220; border: 1px solid var(--border); border-radius: 10px; padding: 12px; }}
  .chart-card .cap {{ font-weight: 700; font-size: 0.9rem; color: #e2e8f0; margin-bottom: 8px; }}
  .chart-card img {{ width: 100%; background: #fff; border-radius: 8px; padding: 8px; display: block; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-bottom: 14px; }}
  select, input {{ background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 7px 11px; font-size: 0.88rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: right; white-space: nowrap; }}
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
  th {{ background: var(--card2); color: #e2e8f0; cursor: pointer; position: sticky; top: 0; z-index: 2; }}
  tr:hover {{ background: rgba(59, 130, 246, 0.1); }}
  .pass {{ color: #34d399; font-weight: 700; }}
  .fail {{ color: #f87171; font-weight: 700; }}
  .scroll-box {{ max-height: 540px; overflow: auto; border: 1px solid var(--border); border-radius: 8px; }}
  canvas {{ width: 100%; height: 290px; background: #0b1220; border-radius: 8px; border: 1px solid var(--border); }}
  details {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; margin-bottom: 18px; }}
  summary {{ cursor: pointer; font-weight: 700; font-size: 1.05rem; color: #f1f5f9; list-style: none; display: flex; justify-content: space-between; align-items: center; }}
  summary::after {{ content: '▼'; font-size: 0.8rem; color: var(--muted); transition: transform 0.15s; }}
  details[open] summary::after {{ transform: rotate(180deg); }}
  .details-body {{ margin-top: 14px; }}
  @media print {{
    body {{ background: #fff; color: #111827; }}
    .panel, .kpi, details {{ background: #fff; border-color: #d1d5db; color: #111827; break-inside: avoid; }}
    .scroll-box {{ max-height: none; overflow: visible; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>OptiCam-Retail Thesis Benchmark Suite (N = 236 Stores)</h1>
      <div class="subtitle">OptiCam kpi_hybrid v2 (Face &amp; Dual-Height) vs. HiGHS Exact MILP/LP, Google OR-Tools CP-SAT, 4 Academic Papers &amp; Baselines &middot; Generated {html.escape(summary['generated_at'])}</div>
    </div>
    <div style="text-align:right">
      <span class="badge">Single-File Self-Contained Report (Zero External Assets)</span>
      <div class="subtitle">34 Built-in Presets &middot; 100 Architectural Unseen &middot; 102 Perturbations</div>
    </div>
  </header>

  <section class="kpis">
    <div class="kpi">
      <div class="lbl">Face vs. HiGHS Upper Bound (236 Stores)</div>
      <div class="val" style="color:#60a5fa">{hf['opt_vs_highs_ub_mean']:.2f}%</div>
      <div class="sub">Median {hf['opt_vs_highs_ub_median']:.2f}% &middot; {hf['runtime_ms_median']:.0f} ms median</div>
    </div>
    <div class="kpi">
      <div class="lbl">Red+Yellow KPI Compliance Rate</div>
      <div class="val" style="color:#34d399">{hf['ry_pass_pct']:.1f}%</div>
      <div class="sub">vs HiGHS {hi['ry_pass_pct']:.1f}% &middot; OR-Tools {cp.get('ry_pass_pct', 0):.1f}% &middot; Manual {mn['ry_pass_pct']:.1f}%</div>
    </div>
    <div class="kpi">
      <div class="lbl">Dual-Height Hand 1.0 m Coverage</div>
      <div class="val" style="color:#34d399">{hd['hand_pct_mean']:.1f}%</div>
      <div class="sub">Head-Only cut {hf['head_only_pct_mean']:.1f}% &rarr; {hd['head_only_pct_mean']:.1f}% (All-3 Pass {hd['all3_pass_pct']:.1f}%)</div>
    </div>
    <div class="kpi">
      <div class="lbl">Min-K Camera Sizing (&le; 350 m&sup2;, n={mk.get('n_stores',0)})</div>
      <div class="val" style="color:#fbbf24">{mk.get('face_mean_min_k', 0):.2f} &rarr; {mk.get('dual_mean_min_k', 0):.2f}</div>
      <div class="sub">Face &rarr; Dual-Height (+{mk.get('extra_cams_mean', 0):.2f} cams for 80%+ Hand safety)</div>
    </div>
  </section>

  <section class="panel">
    <h2>1. Executive Summary &amp; Dataset Scope (236 Stores)</h2>
    <ul class="exec-list">
      {exec_html}
    </ul>
    <h3>Dataset &amp; Architectural Unseen Store Design</h3>
    <div class="scroll-box" style="max-height:none">
      <table>
        <thead>
          <tr><th>Cohort</th><th>Count</th><th>Area Range</th><th style="text-align:left">Key Characteristics</th></tr>
        </thead>
        <tbody>
          <tr><td><strong>Built-in Real Presets</strong> (<code>data_samples/</code>)</td><td>34</td><td>28 &ndash; 10,000 m&sup2;</td><td style="text-align:left;white-space:normal">Real Vietnamese retail stores (Rect, Tube, L/U/T-Shape, 1&ndash;2 Chamfer, Trapezoid, 12-edge Polygons, 2-floor &amp; 5-floor buildings)</td></tr>
          <tr><td><strong>Architectural Unseen Stores</strong></td><td>100</td><td>35 &ndash; 2,500 m&sup2; (50 S / 30 M / 20 L)</td><td style="text-align:left;white-space:normal">{unseen_detail}</td></tr>
          <tr><td><strong>Controlled Preset Perturbations</strong> (3 folds &times; 34)</td><td>102</td><td>28 &ndash; 10,000 m&sup2;</td><td style="text-align:left;white-space:normal">F1: ceiling height &amp; 78&deg; lens challenge; F2: safe shelf XY/elev shifts; F3: CRAVED category shifts &amp; 95&deg; lens</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <section class="panel">
    <h2>2. Publication Charts (300 DPI PNG &mdash; Embedded Inline)</h2>
    <div class="tabs" id="chartTabs">
      {chart_tabs_html}
      <button class="tab secondary" id="btnAllCharts" onclick="toggleAllCharts(this)">Show All 6 Charts</button>
    </div>
    <div id="singleChartWrap" class="chart-frame">
      <img id="chartImg" src="{charts_b64['01_optimality_vs_highs_ortools.png']}" alt="Benchmark Chart" />
    </div>
    <div id="allChartsGrid" class="all-charts-grid"></div>
  </section>

  <details open>
    <summary>3. Aggregate Results Across Overall 236 Stores, Cohorts, Tiers &amp; 4 Academic Paper Baselines</summary>
    <div class="details-body">
      <h3>3.1 Overall 236-Store Performance (Identical 1.6 m + 1.0 m Evaluation Grid)</h3>
      <div class="scroll-box" style="max-height:none">
        <table>
          <thead>
            <tr><th>Solver</th><th>n</th><th>Weighted DORI %</th><th>Red ID % (&ge;250)</th><th>Yellow Rec % (&ge;125)</th><th>Hand 1.0m % (&ge;62.5)</th><th>Head-Only %</th><th>R+Y Pass %</th><th>All-3 Pass %</th><th>vs HiGHS UB %</th><th>Median Latency</th></tr>
          </thead>
          <tbody>
          {overall_rows_html}
          </tbody>
        </table>
      </div>

      <h3>3.2 Cohort Breakdown (34 Presets vs 100 Unseen vs 102 Perturbations)</h3>
      <div class="scroll-box" style="max-height:420px">
        <table>
          <thead>
            <tr><th>Cohort</th><th>Solver</th><th>n</th><th>Weighted DORI %</th><th>vs HiGHS UB %</th><th>Red %</th><th>Yellow %</th><th>Hand 1.0m %</th><th>Head-Only %</th><th>R+Y Pass %</th><th>All-3 Pass %</th></tr>
          </thead>
          <tbody>
          {cohort_rows_html}
          </tbody>
        </table>
      </div>

      <h3>3.3 Store Size Tiers (Small &le;125 m&sup2;, Medium 125&ndash;520 m&sup2;, Large &gt;520 m&sup2;)</h3>
      <div class="scroll-box" style="max-height:420px">
        <table>
          <thead>
            <tr><th>Size Tier</th><th>Solver</th><th>n</th><th>Weighted DORI %</th><th>vs HiGHS UB %</th><th>Red %</th><th>Hand 1.0m %</th><th>Head-Only %</th><th>R+Y Pass %</th><th>All-3 Pass %</th><th>Median Runtime</th></tr>
          </thead>
          <tbody>
          {tier_rows_html}
          </tbody>
        </table>
      </div>

      <h3>3.4 Head-to-Head vs. 4 Academic Paper Baselines (34 Presets + 100 Unseen = 134 Stores)</h3>
      <div class="scroll-box" style="max-height:none">
        <table>
          <thead>
            <tr><th>Method</th><th>n</th><th>Weighted DORI %</th><th>Red ID %</th><th>Yellow Rec %</th><th>Hand 1.0m %</th><th>Head-Only %</th><th>R+Y Pass %</th><th>Median Runtime</th></tr>
          </thead>
          <tbody>
          {paper_rows_html}
          </tbody>
        </table>
      </div>
    </div>
  </details>

  <section class="panel">
    <h2>4. Interactive Cohort &amp; Solver Explorer (Live Aggregated Bar Chart + 236-Store Explorer)</h2>
    <div class="controls">
      <label>Cohort:
        <select id="fCohort" onchange="renderExplorer()">
          <option value="all">All 236 Stores</option>
          <option value="preset">34 Built-in Presets</option>
          <option value="unseen">100 Architectural Unseen</option>
          <option value="perturbation">102 Perturbations</option>
        </select>
      </label>
      <label>Size Tier:
        <select id="fTier" onchange="renderExplorer()">
          <option value="all">All Sizes</option>
          <option value="small">Small (&le;125 m&sup2;)</option>
          <option value="medium">Medium (125&ndash;520 m&sup2;)</option>
          <option value="large">Large (&gt;520 m&sup2;)</option>
        </select>
      </label>
      <label>Primary Table Solver:
        <select id="fSolver" onchange="renderExplorer()">
          <option value="kpi_hybrid_face">OptiCam kpi_hybrid (Face)</option>
          <option value="kpi_hybrid_dual">OptiCam kpi_hybrid (Dual-Height)</option>
          <option value="highs">HiGHS (Exact MILP / LP UB)</option>
          <option value="ortools_cpsat">Google OR-Tools CP-SAT</option>
          <option value="greedy">OptiCam Greedy</option>
          <option value="manual_corners">Manual 4-Corners</option>
          <option value="erdem_06">Erdem-06 (134 Cohort)</option>
          <option value="aziz_24">Aziz-24 (134 Cohort)</option>
          <option value="kim_19">Kim-19 (134 Cohort)</option>
          <option value="wang_13">Wang-13 (&le;350m&sup2;)</option>
        </select>
      </label>
      <input id="fSearch" type="text" placeholder="Search store name or ID..." oninput="renderExplorer()" style="min-width:220px" />
    </div>
    <canvas id="liveCanvas" width="1360" height="290"></canvas>
    <div id="subsetSummary" class="subtitle" style="margin: 10px 0 12px;"></div>
    <div class="scroll-box">
      <table>
        <thead>
          <tr>
            <th onclick="sortBy('id')">Store ID</th>
            <th onclick="sortBy('name')">Layout Name</th>
            <th onclick="sortBy('area')">Area m&sup2;</th>
            <th onclick="sortBy('k')">K</th>
            <th onclick="sortBy('w')">Weighted %</th>
            <th onclick="sortBy('ub')">vs HiGHS UB%</th>
            <th onclick="sortBy('r')">Red %</th>
            <th onclick="sortBy('y')">Yellow %</th>
            <th onclick="sortBy('h')">Hand 1.0m %</th>
            <th onclick="sortBy('ho')">Head-Only %</th>
            <th onclick="sortBy('ry')">R+Y KPI</th>
            <th onclick="sortBy('ms')">Time (ms)</th>
          </tr>
        </thead>
        <tbody id="storeRows"></tbody>
      </table>
    </div>
  </section>

  <section class="panel">
    <h2>5. Statistical Hypothesis Tests (Wilcoxon, Holm-Bonferroni, Rank-Biserial r, McNemar &amp; TOST)</h2>
    <div class="scroll-box">
      <table>
        <thead>
          <tr><th>Comparison</th><th>n</th><th>Mean A</th><th>Mean B</th><th>Diff</th><th>W / T / L</th><th>p_Holm</th><th>Rank-Biserial r</th><th>McNemar p</th></tr>
        </thead>
        <tbody id="statsRows"></tbody>
      </table>
    </div>
    <h3>TOST Equivalence Tests (&plusmn;1.0% Optimality Margin)</h3>
    <div class="scroll-box" style="max-height:none">
      <table>
        <thead>
          <tr><th>Test Name</th><th>n</th><th>Mean Diff</th><th>SD Diff</th><th>p_TOST</th><th>Equivalent</th></tr>
        </thead>
        <tbody>
          {tost_rows_html}
        </tbody>
      </table>
    </div>
  </section>

  <details open>
    <summary>6. Complete 34 Built-In Presets Breakdown (28 m&sup2; &rarr; 10,000 m&sup2;)</summary>
    <div class="details-body">
      <div class="scroll-box">
        <table>
          <thead>
            <tr><th>#</th><th>Preset File</th><th>Area (m&sup2;)</th><th>Fl</th><th>K</th><th>HiGHS Mode</th><th>Face vs HiGHS UB%</th><th>Face R% / Y%</th><th>Dual Hand% (HO%)</th><th>Dual All-3</th><th>OR-Tools vs HiGHS%</th><th>Face Runtime</th></tr>
          </thead>
          <tbody>
          {preset_rows_html}
          </tbody>
        </table>
      </div>
    </div>
  </details>
</div>

<script>
const STORES = {stores_json};
const SUMMARY = {summary_clean};
const CHARTS_B64 = {charts_json};
const CHART_META = {chart_meta_json};
let sortKey = 'area', sortAsc = true;
let showAllMode = false;

function showChart(file, btn) {{
  showAllMode = false;
  document.getElementById('singleChartWrap').style.display = 'block';
  document.getElementById('allChartsGrid').classList.remove('open');
  document.getElementById('btnAllCharts').classList.remove('active');
  document.getElementById('chartImg').src = CHARTS_B64[file] || '';
  document.querySelectorAll('#chartTabs .tab:not(.secondary)').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}}

function toggleAllCharts(btn) {{
  showAllMode = !showAllMode;
  const grid = document.getElementById('allChartsGrid');
  const single = document.getElementById('singleChartWrap');
  if (showAllMode) {{
    if (!grid.children.length) {{
      grid.innerHTML = CHART_META.map(m =>
        `<div class="chart-card"><div class="cap">${{m.title}}</div><img src="${{CHARTS_B64[m.file]}}" alt="${{m.title}}" /></div>`
      ).join('');
    }}
    single.style.display = 'none';
    grid.classList.add('open');
    btn.classList.add('active');
    btn.textContent = 'Single Tab View';
  }} else {{
    grid.classList.remove('open');
    single.style.display = 'block';
    btn.classList.remove('active');
    btn.textContent = 'Show All 6 Charts';
  }}
}}

function sortBy(key) {{
  if (sortKey === key) sortAsc = !sortAsc;
  else {{ sortKey = key; sortAsc = key === 'id' || key === 'name' || key === 'area' || key === 'k' || key === 'ms' || key === 'ho'; }}
  renderExplorer();
}}

function renderExplorer() {{
  const cg = document.getElementById('fCohort').value;
  const tier = document.getElementById('fTier').value;
  const sk = document.getElementById('fSolver').value;
  const q = document.getElementById('fSearch').value.trim().toLowerCase();

  let list = STORES.filter(st =>
    (cg === 'all' || st.cg === cg) &&
    (tier === 'all' || st.tier === tier) &&
    (!q || st.id.toLowerCase().includes(q) || st.name.toLowerCase().includes(q))
  );

  // Draw live bar summary across core solvers for currently filtered subset
  drawCohortBars(list);

  let valid = list.filter(st => st.solvers[sk] && !st.solvers[sk].sk && st.solvers[sk].w !== null);
  valid.sort((a, b) => {{
    const va = (sortKey in a) ? a[sortKey] : a.solvers[sk][sortKey];
    const vb = (sortKey in b) ? b[sortKey] : b.solvers[sk][sortKey];
    if (va == null) return 1;
    if (vb == null) return -1;
    return (typeof va === 'string' ? va.localeCompare(vb) : (va - vb)) * (sortAsc ? 1 : -1);
  }});

  const mean = (fn) => valid.length ? (valid.reduce((s, st) => s + (fn(st.solvers[sk]) || 0), 0) / valid.length).toFixed(2) : '—';
  const passRate = valid.length ? (100 * valid.filter(st => st.solvers[sk].ry).length / valid.length).toFixed(1) : '—';
  document.getElementById('subsetSummary').textContent =
    `Filtered ${{valid.length}} / ${{list.length}} stores for [${{sk}}] · Mean Weighted DORI=${{mean(x=>x.w)}}% · Mean Red=${{mean(x=>x.r)}}% · Mean Hand=${{mean(x=>x.h)}}% · R+Y Pass=${{passRate}}%`;

  const tbody = document.getElementById('storeRows');
  tbody.innerHTML = valid.map(st => {{
    const s = st.solvers[sk];
    return `<tr>
      <td>${{st.id}}</td><td>${{st.name}}</td><td>${{st.area}}</td><td>${{st.k}}</td>
      <td>${{s.w.toFixed(1)}}%</td><td>${{s.ub !== null ? s.ub.toFixed(2)+'%' : '—'}}</td>
      <td>${{s.r.toFixed(1)}}%</td><td>${{s.y.toFixed(1)}}%</td>
      <td>${{s.h.toFixed(1)}}%</td><td>${{s.ho.toFixed(1)}}%</td>
      <td class="${{s.ry ? 'pass' : 'fail'}}">${{s.ry ? 'PASS' : 'FAIL'}}</td>
      <td>${{s.ms !== null ? s.ms.toFixed(0) : '—'}}</td>
    </tr>`;
  }}).join('');
}}

function drawCohortBars(list) {{
  const canvas = document.getElementById('liveCanvas');
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = '#0b1220'; ctx.fillRect(0, 0, W, H);

  const keys = ['kpi_hybrid_face', 'kpi_hybrid_dual', 'highs', 'ortools_cpsat', 'greedy', 'manual_corners'];
  const names = ['OptiCam Face', 'OptiCam Dual', 'HiGHS', 'OR-Tools', 'Greedy', 'Manual 4C'];
  const colors = ['#3b82f6', '#10b981', '#cbd5e1', '#8b5cf6', '#f59e0b', '#64748b'];
  const padL = 60, padR = 24, padT = 36, padB = 46;
  const chartW = W - padL - padR, chartH = H - padT - padB;

  ctx.strokeStyle = '#1e293b'; ctx.fillStyle = '#94a3b8'; ctx.font = '11px sans-serif';
  [0, 25, 50, 75, 100].forEach(pct => {{
    const y = padT + chartH * (1 - pct / 100);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(pct + '%', 14, y + 4);
  }});

  const grpW = chartW / keys.length;
  keys.forEach((sk, gi) => {{
    const rows = list.filter(st => st.solvers[sk] && !st.solvers[sk].sk && st.solvers[sk].w !== null).map(st => st.solvers[sk]);
    if (!rows.length) return;
    const avgW = rows.reduce((s, r) => s + r.w, 0) / rows.length;
    const avgR = rows.reduce((s, r) => s + r.r, 0) / rows.length;
    const avgH = rows.reduce((s, r) => s + r.h, 0) / rows.length;
    const ryPct = 100 * rows.filter(r => r.ry).length / rows.length;
    const vals = [avgW, avgR, avgH, ryPct];
    const subC = [colors[gi], '#f87171', '#34d399', '#fbbf24'];
    const subL = ['DORI', 'Red', 'Hand', 'R+Y'];
    const bw = grpW * 0.17;
    const baseX = padL + gi * grpW + grpW * 0.16;
    vals.forEach((v, bi) => {{
      const x = baseX + bi * (bw + 3);
      const h = (v / 100) * chartH;
      const y = padT + chartH - h;
      ctx.fillStyle = subC[bi];
      ctx.fillRect(x, y, bw, h);
      ctx.fillStyle = '#e2e8f0'; ctx.font = 'bold 10px sans-serif';
      ctx.fillText(v.toFixed(0), x + 2, y - 4);
      ctx.fillStyle = '#64748b'; ctx.font = '9px sans-serif';
      ctx.fillText(subL[bi], x + 1, padT + chartH + 13);
    }});
    ctx.fillStyle = '#f8fafc'; ctx.font = 'bold 12px sans-serif';
    ctx.fillText(names[gi] + ` (n=${{rows.length}})`, padL + gi * grpW + grpW * 0.18, padT + chartH + 34);
  }});
}}

document.getElementById('statsRows').innerHTML = SUMMARY.paired_tests.map(t => `
  <tr>
    <td>${{t.comparison}}</td><td>${{t.n}}</td><td>${{t.a_mean}}</td><td>${{t.b_mean}}</td>
    <td>${{t.mean_diff >= 0 ? '+' : ''}}${{t.mean_diff.toFixed(3)}}</td><td>${{t.win_tie_loss}}</td>
    <td>${{t.p_holm_sci}}</td><td>${{t.rank_biserial >= 0 ? '+' : ''}}${{t.rank_biserial.toFixed(3)}}</td>
    <td>${{t.mcnemar ? t.mcnemar.p_value.toExponential(2) : '—'}}</td>
  </tr>`).join('');

renderExplorer();
</script>
</body>
</html>"""


def main() -> None:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    summary = json.loads((DATA_DIR / "summary_stats.json").read_text(encoding="utf-8"))
    manifest = json.loads((DATA_DIR / "dataset_manifest.json").read_text(encoding="utf-8"))
    csv_rows = _load_csv_rows()

    chart_01_optimality(summary)
    chart_02_runtime_scaling(csv_rows)
    chart_03_kpi_pass_rates(summary)
    chart_04_dual_height(summary)
    chart_05_paper_baselines(summary)
    chart_06_mink_and_presets(summary)

    md_text = build_markdown_report(summary, manifest)
    (BENCH_DIR / "BENCHMARK_REPORT.md").write_text(md_text, encoding="utf-8")

    html_text = build_html_dashboard(summary, csv_rows, manifest)
    (BENCH_DIR / "dashboard.html").write_text(html_text, encoding="utf-8")

    print("Generated 6 PNG charts + BENCHMARK_REPORT.md + self-contained single-file dashboard.html successfully!", flush=True)


if __name__ == "__main__":
    main()
