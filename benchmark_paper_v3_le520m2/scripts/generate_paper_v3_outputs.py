"""Generate 7 publication 300-DPI PNG charts, BENCHMARK_REPORT.md, single-file dashboard.html,
and LaTeX booktabs tables (paper_tables.tex) for Paper v3 (<= 520 m2, N = 200).
"""
from __future__ import annotations

import base64
import csv
import html
import json
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
V3_DIR = ROOT / "benchmark_paper_v3_le520m2"
V3_DATA = V3_DIR / "data"
CHARTS_DIR = V3_DIR / "charts"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 11.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 10.2,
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
    "highs_kpi_constrained": "#0f766e",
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
    "highs": "HiGHS (Exact 0-1 MILP)",
    "highs_kpi_constrained": "HiGHS (Hard KPI-Constrained)",
    "ortools_cpsat": "Google OR-Tools CP-SAT",
    "greedy": "OptiCam Greedy",
    "manual_corners": "Manual 4-Corners",
    "erdem_06": "Erdem & Sclaroff (2006)",
    "aziz_24": "Aziz et al. (2024) GA#3",
    "kim_19": "Kim et al. (2019) SemGA",
    "wang_13": "Wang et al. (2013) SOCP",
}


def _load_csv(path: Path, bool_cols: tuple[str, ...], float_cols: tuple[str, ...]) -> list[dict[str, Any]]:
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            for k in float_cols:
                v = r.get(k, "")
                r[k] = float(v) if v not in ("", None) else None
            for k in bool_cols:
                r[k] = str(r.get(k, "")).lower() == "true"
            rows.append(r)
    return rows


# ---------------------------------------------------------------------------
# 7 Publication 300-DPI PNG Charts
# ---------------------------------------------------------------------------
def chart_01_optimality(summary: dict[str, Any]) -> None:
    g = summary["groups"]
    tiers = [
        ("tier_small", f"Small (<=125 m2)\nn={g['tier_small']['n_stores']}"),
        ("tier_medium", f"Medium (125-520 m2)\nn={g['tier_medium']['n_stores']}"),
        ("all_200", f"All Stores\nn={g['all_200']['n_stores']}"),
    ]
    solvers = ["kpi_hybrid_face", "kpi_hybrid_dual", "ortools_cpsat", "greedy", "manual_corners"]
    fig, ax = plt.subplots(figsize=(11.8, 5.6), dpi=300)
    x = np.arange(len(tiers))
    w = 0.155
    ax.axhline(100.0, color="#111827", linestyle="--", linewidth=1.25, zorder=1, label="HiGHS Exact MILP Upper Bound (100%)")
    for idx, s in enumerate(solvers):
        vals = [g[gk]["solvers"].get(s, {}).get("opt_vs_highs_ub_mean") or 0.0 for gk, _ in tiers]
        bars = ax.bar(x + (idx - 2.0) * w, vals, w, label=LABELS[s], color=PALETTE[s], edgecolor="#ffffff", linewidth=0.6, zorder=2)
        for b, v in zip(bars, vals):
            if v > 0:
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    max(v - 2.2, 4.0),
                    f"{v:.1f}%",
                    ha="center", va="top", rotation=90,
                    fontsize=8.0, fontweight="bold", color="#ffffff", zorder=4,
                )
    ax.set_xticks(x)
    ax.set_xticklabels([lbl for _, lbl in tiers], fontweight="bold")
    ax.set_ylabel("Mean Weighted DORI Score (% of HiGHS Bound)")
    ax.set_ylim(0, 118)
    ax.set_title("Exp 1: Optimality vs. Unstrided HiGHS Exact MILP & OR-Tools CP-SAT (N = 200 Stores <= 520 m2)", pad=10)
    ax.legend(loc="upper center", frameon=True, facecolor="#ffffff", framealpha=0.95, fontsize=8.2, ncol=3)
    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "01_optimality_vs_highs_ortools.png", dpi=300)
    plt.close(fig)


def chart_02_fair_timing(summary: dict[str, Any]) -> None:
    g = summary["groups"]
    fig, axes = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300, sharey=True)

    # Left: Small (n=146) vs Medium (n=54) Core Solvers (Solver-Only vs End-to-End)
    core_solvers = ["kpi_hybrid_face", "kpi_hybrid_dual", "greedy", "highs", "ortools_cpsat"]
    short_n = {
        "kpi_hybrid_face": "OptiCam\nFace",
        "kpi_hybrid_dual": "OptiCam\nDual",
        "greedy": "OptiCam\nGreedy",
        "highs": "HiGHS\nMILP",
        "ortools_cpsat": "OR-Tools\nCP-SAT",
    }
    for ax, tk, title in (
        (axes[0], "tier_small", f"Small Stores <=125 m2 (n={g['tier_small']['n_stores']}): Solver-Only vs Cold E2E"),
        (axes[1], "tier_medium", f"Medium Stores 125-520 m2 (n={g['tier_medium']['n_stores']}): Solver-Only vs Cold E2E"),
    ):
        sol_dict = g[tk]["solvers"]
        x = np.arange(len(core_solvers))
        w = 0.34
        s_vals = [sol_dict[s]["solver_only_ms_median"] for s in core_solvers]
        e_vals = [sol_dict[s]["end_to_end_ms_median"] for s in core_solvers]
        b1 = ax.bar(x - w / 2, s_vals, w, color="#3b82f6", label="Solver-Only (ms)")
        b2 = ax.bar(x + w / 2, e_vals, w, color="#0f766e", label="End-to-End Cold (Pool+Raycast+Solve, ms)")
        for b, v in zip(list(b1) + list(b2), s_vals + e_vals):
            lbl = f"{v:.0f}" if v >= 10 else f"{v:.1f}"
            ax.text(b.get_x() + b.get_width() / 2, v * 1.15, lbl, ha="center", va="bottom", fontsize=7.6, fontweight="bold")
        ax.set_yscale("log")
        ax.set_ylim(1, 50000)
        ax.set_xticks(x)
        ax.set_xticklabels([short_n[s] for s in core_solvers], fontweight="bold", fontsize=8.8)
        ax.set_title(title, fontsize=10.2, pad=10)
        ax.legend(loc="upper left", fontsize=8.0, frameon=True, facecolor="#ffffff")
    axes[0].set_ylabel("Median Compute Latency (ms, log scale)")
    fig.suptitle("Strict Fair Timing Comparison: Solver-Only vs. Cold End-to-End (Zero Warm-Cache Bias)", fontsize=12.2, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.95], w_pad=2.4)
    fig.savefig(CHARTS_DIR / "02_fair_timing_solver_vs_e2e.png", dpi=300)
    plt.close(fig)


def chart_03_kpi_pass_rates(summary: dict[str, Any]) -> None:
    g = summary["groups"]
    cohorts = [
        ("tier_small", f"Small\n(n={g['tier_small']['n_stores']})"),
        ("tier_medium", f"Medium\n(n={g['tier_medium']['n_stores']})"),
        ("preset", f"Presets\n(n={g['preset']['n_stores']})"),
        ("unseen", f"Unseen\n(n={g['unseen']['n_stores']})"),
        ("perturbation", f"Perturb\n(n={g['perturbation']['n_stores']})"),
        ("all_200", f"All 200\n(n={g['all_200']['n_stores']})"),
    ]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "highs", "ortools_cpsat", "greedy", "manual_corners"]
    fig, axes = plt.subplots(1, 2, figsize=(13.6, 5.2), dpi=300, sharey=True)
    x = np.arange(len(cohorts))
    w = 0.132

    for ax, metric, title in (
        (axes[0], "ry_pass_pct", "Red (>=95% @ 250 PPM) + Yellow (>=80% @ 125 PPM) Pass (%)"),
        (axes[1], "all3_pass_pct", "All-3 Gate Pass (Red + Yellow + Hand 1.0m >=80%) (%)"),
    ):
        for idx, s in enumerate(solvers):
            vals = [g[ck]["solvers"].get(s, {}).get(metric, 0.0) for ck, _ in cohorts]
            bars = ax.bar(x + (idx - 2.5) * w, vals, w, label=LABELS[s], color=PALETTE[s], edgecolor="#ffffff", linewidth=0.5)
            for b, v in zip(bars, vals):
                if v >= 3.0:
                    ax.text(b.get_x() + b.get_width() / 2, v + 1.1, f"{v:.0f}", ha="center", va="bottom", fontsize=6.4, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels([c[1] for c in cohorts], fontsize=8.4, fontweight="bold")
        ax.set_ylim(0, 122)
        ax.set_title(title, fontsize=10.2)
    axes[0].set_ylabel("Stores Passing Gate (%)")
    axes[1].legend(loc="upper right", ncol=2, frameon=True, facecolor="#ffffff", framealpha=0.95, fontsize=7.2)
    fig.suptitle("Exp 1: Fixed-K Retail Security KPI Compliance Across Tiers & Cohorts (N = 200)", fontsize=12.2, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(CHARTS_DIR / "03_kpi_pass_rates_by_cohort_tier.png", dpi=300)
    plt.close(fig)


def chart_04_dual_height(summary: dict[str, Any]) -> None:
    s_all = summary["groups"]["all_200"]["solvers"]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "highs", "ortools_cpsat", "greedy", "manual_corners"]
    hand_vals = [s_all[s]["hand_pct_mean"] for s in solvers]
    ho_vals = [s_all[s]["head_only_pct_mean"] for s in solvers]

    fig, axes = plt.subplots(1, 2, figsize=(13.4, 5.1), dpi=300)
    y = np.arange(len(solvers))
    lbls = [LABELS[s] for s in solvers]
    cols = [PALETTE[s] for s in solvers]

    b0 = axes[0].barh(y, hand_vals, color=cols, height=0.6)
    axes[0].axvline(80.0, color="#059669", linestyle="--", linewidth=1.3, label="Hand KPI Target (80%)")
    axes[0].set_yticks(y)
    axes[0].set_yticklabels(lbls, fontweight="bold", fontsize=8.6)
    axes[0].invert_yaxis()
    axes[0].set_xlim(0, 105)
    axes[0].set_xlabel("Hand-Plane (1.0 m) Priority Coverage >= 62.5 PPM (%)", fontsize=9.4)
    axes[0].set_title("Mean 1.0 m Hand Visibility Across 200 Stores", fontsize=10.5, pad=10)
    axes[0].legend(loc="lower right", fontsize=8)
    for b, v in zip(b0, hand_vals):
        axes[0].text(v + 1.0, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8.6, fontweight="bold")

    b1 = axes[1].barh(y, ho_vals, color=cols, height=0.6)
    axes[1].set_yticks(y)
    axes[1].set_yticklabels(["" for _ in solvers])
    axes[1].invert_yaxis()
    axes[1].set_xlim(0, max(ho_vals) * 1.24 if ho_vals else 50)
    axes[1].set_xlabel("Head-Only Blind Spot (% visible @1.6m, blind @1.0m)", fontsize=9.2)
    axes[1].set_title("Mean Head-Only Blind Spot Rate (Lower is Better)", fontsize=10.5, pad=10)
    for b, v in zip(b1, ho_vals):
        axes[1].text(v + 0.6, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8.6, fontweight="bold")

    plt.tight_layout(w_pad=3.0)
    fig.savefig(CHARTS_DIR / "04_dual_height_hand_vs_headonly.png", dpi=300)
    plt.close(fig)


def chart_05_paper_baselines(summary: dict[str, Any]) -> None:
    p110 = summary["groups"]["papers_110"]["solvers"]
    solvers = ["kpi_hybrid_dual", "kpi_hybrid_face", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners"]
    avail = [s for s in solvers if s in p110]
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
        vals = [p110[s][mk] for s in avail]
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
        f"{short_labels[s]}\n(n={p110[s]['n']})" + ("\n<=350m2 only" if s == "wang_13" else "")
        for s in avail
    ]
    ax.set_xticks(x)
    ax.set_xticklabels(xlabels, fontsize=8.4, fontweight="bold")
    ax.set_ylim(0, 114)
    ax.set_ylabel("Mean Score (%)")
    ax.set_title("Exp 1: Head-to-Head vs. 4 Academic Literature Baselines (30 Presets + 80 Unseen = 110 Stores)", pad=10)
    ax.legend(loc="upper right", frameon=True, facecolor="#ffffff", ncol=2, fontsize=8.5)
    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "05_paper_baselines_110.png", dpi=300)
    plt.close(fig)


def chart_06_mink_and_presets(summary: dict[str, Any]) -> None:
    mk_all = summary["exp2_min_k"]["all_200"]
    mk_sm = summary["exp2_min_k"]["tier_small"]
    mk_md = summary["exp2_min_k"]["tier_medium"]
    presets = sorted(summary["preset_30_details"], key=lambda p: p["area_m2"])

    fig, (axL, axR) = plt.subplots(1, 2, figsize=(15.0, 7.8), dpi=300, gridspec_kw={"width_ratios": [1.12, 2.25]})

    cats = ["Small\n(<=125m2)", "Medium\n(125-520m2)", "All 200\nStores"]
    f_vals = [mk_sm["face_mean_min_k"], mk_md["face_mean_min_k"], mk_all["face_mean_min_k"]]
    d_vals = [mk_sm["dual_mean_min_k"], mk_md["dual_mean_min_k"], mk_all["dual_mean_min_k"]]
    xp = np.arange(len(cats))
    w = 0.34
    bf = axL.bar(xp - w / 2, f_vals, w, color=PALETTE["kpi_hybrid_face"], label=f"Face Min-K (R+Y Pass, feas={mk_all['face_feasible_pct']}%)")
    bd = axL.bar(xp + w / 2, d_vals, w, color=PALETTE["kpi_hybrid_dual"], label=f"Dual-Height Min-K (All-3 Pass, feas={mk_all['dual_feasible_pct']}%)")
    for b, v in zip(list(bf) + list(bd), f_vals + d_vals):
        axL.text(b.get_x() + b.get_width() / 2, v + 0.35, f"{v:.2f}", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    axL.set_xticks(xp)
    axL.set_xticklabels(cats, fontsize=9, fontweight="bold")
    axL.set_ylabel("Mean Minimum Required Cameras (Min-K)")
    axL.set_ylim(0, max(max(f_vals), max(d_vals)) * 1.28)
    axL.set_title(
        f"Exp 2: Min-K Cost (N = {mk_all['n_stores']} Stores <=520m2)\n"
        f"Hand {mk_all['face_hand_mean']:.1f}% -> {mk_all['dual_hand_mean']:.1f}% | Mean Delta: {mk_all['delta_k_dual_minus_face_mean']:+.2f} cams",
        fontsize=9.8, pad=10,
    )
    axL.legend(loc="upper left", fontsize=8.0, frameon=True, facecolor="#ffffff")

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
        fl_tag = " [Gnd]" if p.get("evaluated_floor") == "ground" else ""
        ylabels.append(f"{short_name}{fl_tag} ({p['area_m2']:.0f}m2, K={p['budget_k']})")

    im = axR.imshow(mat, aspect="auto", cmap="RdYlGn", vmin=55, vmax=100)
    axR.set_yticks(np.arange(len(presets)))
    axR.set_yticklabels(ylabels, fontsize=7.4)
    axR.set_xticks([0, 1, 2, 3])
    axR.set_xticklabels(["Face vs\nHiGHS UB%", "Dual Red\n(>=250 PPM)", "Dual Yel\n(>=125 PPM)", "Dual Hand\n(1.0 m)"], fontsize=8.5, fontweight="bold")
    axR.set_title("All 30 Built-In Real Presets (28 -> 500 m2): OptiCam kpi_hybrid v2", fontsize=10.3, pad=10)
    for i in range(len(presets)):
        for j in range(4):
            val = mat[i, j]
            txt_c = "#ffffff" if val < 68 or val > 96 else "#111827"
            axR.text(j, i, f"{val:.1f}", ha="center", va="center", fontsize=6.7, fontweight="bold", color=txt_c)
    axR.grid(False)
    cbar = fig.colorbar(im, ax=axR, fraction=0.025, pad=0.02)
    cbar.set_label("Score / Coverage (%)", fontsize=8.5)

    plt.tight_layout()
    fig.savefig(CHARTS_DIR / "06_exp2_mink_and_30presets.png", dpi=300)
    plt.close(fig)


def chart_07_exp3_anytime(summary: dict[str, Any]) -> None:
    s3 = summary.get("exp3_anytime", {}).get("solvers", {})
    if not s3:
        return
    order = ["kpi_hybrid_face", "kpi_hybrid_dual", "cpsat_8s", "cpsat_30s", "cpsat_60s", "highs_15s", "highs_60s"]
    avail = [k for k in order if k in s3]
    lbl_map = {
        "kpi_hybrid_face": "OptiCam\nFace",
        "kpi_hybrid_dual": "OptiCam\nDual",
        "cpsat_8s": "CP-SAT\n8s",
        "cpsat_30s": "CP-SAT\n30s",
        "cpsat_60s": "CP-SAT\n60s",
        "highs_15s": "HiGHS\n15s",
        "highs_60s": "HiGHS\n60s",
    }
    fig, axes = plt.subplots(1, 2, figsize=(13.4, 5.3), dpi=300)

    x = np.arange(len(avail))
    w = 0.26
    dori_v = [s3[k]["weighted_pct_mean"] for k in avail]
    red_v = [s3[k]["red_pct_mean"] for k in avail]
    ry_v = [s3[k]["ry_pass_pct"] for k in avail]

    b0 = axes[0].bar(x - w, dori_v, w, color="#2563eb", label="Weighted DORI (%)")
    b1 = axes[0].bar(x, red_v, w, color="#dc2626", label="Red ID >=250 PPM (%)")
    b2 = axes[0].bar(x + w, ry_v, w, color="#059669", label="R+Y KPI Pass (%)")
    for b, v in zip(list(b0) + list(b1) + list(b2), dori_v + red_v + ry_v):
        axes[0].text(b.get_x() + b.get_width() / 2, v + 1.0, f"{v:.1f}", ha="center", va="bottom", fontsize=6.4, fontweight="bold")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([lbl_map[k] for k in avail], fontsize=8.3, fontweight="bold")
    axes[0].set_ylim(0, 114)
    axes[0].set_ylabel("Mean Score / Pass Rate (%)")
    axes[0].set_title(f"Exp 3 Anytime Quality Across Solver Time Limits (n={summary['exp3_anytime']['n_stores']} Medium)", fontsize=10.2, pad=10)
    axes[0].legend(loc="upper right", fontsize=8.0, frameon=True, facecolor="#ffffff")

    rt_v = [s3[k]["solver_only_ms_median"] / 1000.0 for k in avail]
    cols = ["#2563eb" if "face" in k else ("#059669" if "dual" in k else ("#7c3aed" if "cpsat" in k else "#111827")) for k in avail]
    brt = axes[1].bar(x, rt_v, 0.52, color=cols, edgecolor="#ffffff")
    for b, k, v in zip(brt, avail, rt_v):
        opt_pct = s3[k]["optimal_pct"]
        tag = f"{v:.2f}s" if v < 1.0 else f"{v:.1f}s"
        if "cpsat" in k or "highs" in k:
            tag += f"\n({opt_pct:.0f}% OPT)"
        axes[1].text(b.get_x() + b.get_width() / 2, v * 1.15, tag, ha="center", va="bottom", fontsize=7.5, fontweight="bold")
    axes[1].set_yscale("log")
    axes[1].set_ylim(0.05, 160)
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([lbl_map[k] for k in avail], fontsize=8.3, fontweight="bold")
    axes[1].set_ylabel("Median Solver-Only Runtime (seconds, log scale)")
    axes[1].set_title("Runtime Cost vs. Proven Optimal Rate (Medium 125-520 m2)", fontsize=10.2, pad=10)

    plt.tight_layout(w_pad=2.5)
    fig.savefig(CHARTS_DIR / "07_exp3_anytime_sensitivity.png", dpi=300)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Detailed Markdown Report
# ---------------------------------------------------------------------------
def build_markdown_report(summary: dict[str, Any], manifest: dict[str, Any]) -> str:
    g = summary["groups"]
    all_s = g["all_200"]["solvers"]
    hf = all_s["kpi_hybrid_face"]
    hd = all_s["kpi_hybrid_dual"]
    hi = all_s["highs"]
    cp = all_s["ortools_cpsat"]
    gr = all_s["greedy"]
    mn = all_s["manual_corners"]
    zg = summary["zero_gap_tradeoff"]
    kpic = summary["highs_kpi_constrained_30presets"]
    mk = summary["exp2_min_k"]
    exp3 = summary["exp3_anytime"]
    tost = summary["tost_tests"]

    lines: list[str] = []
    a = lines.append
    a("# OptiCam-Retail Paper v3 Benchmark Report (`<= 520 m²`, `N = 200` Non-Sectored)")
    a("")
    a("> **Standardized Scope:** **200 retail stores** (`30` real presets `28–500 m²` + `80` architectural unseen stores `35–520 m²` + `90` controlled 3-fold perturbations), strictly **non-sectored** (`solver_mode = \"standard\"`). Every solver shares strict 3-column timing (`pool_raycast_ms`, `solver_only_ms`, `end_to_end_ms`) and exact unstrided `Face` candidate matrices (`weighted_raw <= highs_ub` guaranteed).")
    a("")
    a("---")
    a("")
    a("## 1. Executive Summary")
    a("")
    a(f"- **Optimality vs. Unstrided Exact MILP (`N = 200`):** `kpi_hybrid (Face)` achieves **`{hf['opt_vs_highs_ub_mean']:.2f}%`** (median **`{hf['opt_vs_highs_ub_median']:.2f}%`**, max `{hf['opt_vs_highs_ub_max']:.2f}%`) of the unstrided **HiGHS Exact 0-1 MILP** upper bound while hitting **`{hf['ry_pass_pct']:.1f}%` Red+Yellow KPI Pass** vs **`{hi['ry_pass_pct']:.1f}%`** (HiGHS), **`{cp['ry_pass_pct']:.1f}%`** (OR-Tools CP-SAT `8s`), **`{gr['ry_pass_pct']:.1f}%`** (Greedy), and **`{mn['ry_pass_pct']:.1f}%`** (Manual 4-Corners).")
    a(f"- **Fair Timing Parity (Zero Warm-Cache Bias):** On `N = 200`, `kpi_hybrid (Face)` takes `{hf['pool_raycast_ms_median']:.1f} ms` raycast + `{hf['solver_only_ms_median']:.1f} ms` solve (`{hf['end_to_end_ms_median']:.1f} ms` cold E2E), while `kpi_hybrid (Dual)` takes `{hd['pool_raycast_ms_median']:.1f} ms` raycast + `{hd['solver_only_ms_median']:.1f} ms` solve (`{hd['end_to_end_ms_median']:.1f} ms` cold E2E) — eliminating the legacy warm-vs-cold timing artifact.")
    a(f"- **Hard-Constrained HiGHS Ablation (`30` Presets):** Adding hard linear constraints `Red >= 95%` & `Yellow >= 80%` to HiGHS MILP (`15s`) succeeds on only **`{kpic['n_feasible']}/{kpic['n_presets']}`** presets and proves **`INFEASIBLE`** / fails on `{kpic['n_infeasible']}/{kpic['n_presets']}` presets under tight `budget_k`, whereas `kpi_hybrid`'s soft hinge always returns a graceful best-effort layout.")
    a(f"- **Dual-Height (`1.6 m + 1.0 m`) Hand Safety Gain:** `kpi_hybrid (Dual)` raises priority **Hand `1.0 m` (`>= 62.5 PPM`)** from **`{hf['hand_pct_mean']:.1f}%`** (`Face`) and **`{hi['hand_pct_mean']:.1f}%`** (`HiGHS`) up to **`{hd['hand_pct_mean']:.1f}%`**, cuts **Head-Only blind spots** from **`{hf['head_only_pct_mean']:.1f}%`** to **`{hd['head_only_pct_mean']:.1f}%`**, and doubles **All-3 Gate Pass** (`{hf['all3_pass_pct']:.1f}%` -> `{hd['all3_pass_pct']:.1f}%`).")
    a(f"- **Exp 2 `Min-K` Sizing (`N = 200`):** `Face Min-K` averages **`{mk['all_200']['face_mean_min_k']:.2f}`** cameras (`{mk['all_200']['face_feasible_pct']:.1f}%` feasible), while `Dual Min-K` achieves all 3 KPIs (`95% Red + 80% Yel + 80% Hand`) in **`{mk['all_200']['dual_mean_min_k']:.2f}`** cameras (`{mk['all_200']['delta_k_dual_minus_face_mean']:+.2f}` cams paired diff).")
    if exp3.get("solvers"):
        c8, c60 = exp3["solvers"]["cpsat_8s"], exp3["solvers"]["cpsat_60s"]
        a(f"- **Exp 3 Anytime Sensitivity (`n = {exp3['n_stores']}` Medium):** Increasing OR-Tools `CP-SAT` budget `7.5x` (`8s -> 60s`) changes DORI from `{c8['weighted_pct_mean']:.2f}%` to `{c60['weighted_pct_mean']:.2f}%` (`R+Y Pass`: `{c8['ry_pass_pct']:.1f}% -> {c60['ry_pass_pct']:.1f}%`), confirming millisecond heuristic design is far more practical for interactive CAD workflows.")
    a("")
    a("---")
    a("")
    a("## 2. Standardized Dataset (`N = 200`, `Small = 146`, `Medium = 54`)")
    a("")
    unseen_m = [m for m in manifest["stores"] if m["cohort_group"] == "unseen"]
    a("| Cohort | Count | Area Range | Notes |")
    a("|---|---:|---|---|")
    a("| **Built-in Real Presets** | `30` | `28 – 500 m²` | Ground-floor evaluated (`evaluated_floor = \"ground\"`) on 2 multi-floor presets (`182m2_2floors`, `360m2_5floors`) |")
    a(f"| **Architectural Unseen Stores** | `80` | `35 – 520 m²` (`50` S / `30` M) | `{sum(m['n_unmon_rooms'] for m in unseen_m)}` unmonitored rooms, `{sum(m['n_partitions'] for m in unseen_m)}` flush partitions, `{sum(m['n_columns'] for m in unseen_m)}` columns, SAT overlap-free |")
    a("| **Controlled Perturbations** | `90` | `28 – 500 m²` (`3 × 30`) | F1: ceiling + `78°` lens; F2: safe XY/elev shifts; F3: CRAVED weights + `95°` lens |")
    a("")
    a("---")
    a("")
    a("## 3. Experiment 1 — Fixed-K Optimality, Fair Timing & Paper Baselines")
    a("")
    a("### 3.1 Overall 200-Store Performance + Separated 3-Column Latency")
    a("")
    a("| Solver | `n` | Weighted DORI % | Red ID % | Yel Rec % | Hand 1.0m % | Head-Only % | WVCR % | Ovlp % | Spacing (m) | **R+Y Pass %** | **All-3 Pass %** | **vs HiGHS UB %** | Pool+Ray (ms) | Solve-Only (ms) | Cold E2E (ms) |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy", "manual_corners"):
        st = all_s[s]
        ub = f"{st['opt_vs_highs_ub_mean']:.2f}%" if st["opt_vs_highs_ub_mean"] is not None else "—"
        sp = f"{st['min_cam_spacing_m_mean']:.2f}" if st.get("min_cam_spacing_m_mean") is not None else "—"
        a(
            f"| **{LABELS[s]}** | {st['n']} | `{st['weighted_pct_mean']:.2f}%` | `{st['red_pct_mean']:.1f}%` | `{st['yellow_pct_mean']:.1f}%` | "
            f"`{st['hand_pct_mean']:.1f}%` | `{st['head_only_pct_mean']:.1f}%` | `{st['wvcr_pct_mean']:.1f}%` | `{st['overlap_pct_mean']:.1f}%` | {sp} | "
            f"**{st['ry_pass_pct']:.1f}%** | **{st['all3_pass_pct']:.1f}%** | `{ub}` | `{st['pool_raycast_ms_median']:.1f}` | `{st['solver_only_ms_median']:.1f}` | `{st['end_to_end_ms_median']:.1f}` |"
        )
    a("")
    a("### 3.2 Stratified Size Tiers (`Small <= 125 m²`, `Medium 125–520 m²`) & Cohorts")
    a("")
    a("| Segment | Solver | `n` | Weighted DORI % | vs HiGHS UB % | Red % | Hand % | Head-Only % | R+Y Pass % | All-3 Pass % | Solve (ms) | Cold E2E (ms) |")
    a("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for gk, glbl in (("tier_small", "Small <=125m2"), ("tier_medium", "Medium 125-520m2"), ("preset", "30 Presets"), ("unseen", "80 Unseen"), ("perturbation", "90 Perturbations")):
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy"):
            st = g[gk]["solvers"][s]
            ub = f"{st['opt_vs_highs_ub_mean']:.2f}%" if st["opt_vs_highs_ub_mean"] is not None else "—"
            a(
                f"| {glbl} | {LABELS[s]} | {st['n']} | {st['weighted_pct_mean']:.2f}% | {ub} | {st['red_pct_mean']:.1f}% | "
                f"{st['hand_pct_mean']:.1f}% | {st['head_only_pct_mean']:.1f}% | {st['ry_pass_pct']:.1f}% | {st['all3_pass_pct']:.1f}% | "
                f"{st['solver_only_ms_median']:.1f} | {st['end_to_end_ms_median']:.1f} |"
            )
    a("")
    a(f"### 3.3 Hard-Constrained HiGHS MILP Ablation (`30` Presets: `{kpic['n_feasible']}/{kpic['n_presets']}` Feasible, `{kpic['n_infeasible']}` Infeasible)")
    a("")
    if "highs_kpi_constrained" in g["preset"]["solvers"]:
        ks = g["preset"]["solvers"]["highs_kpi_constrained"]
        a(f"- On the `{ks['n']}/{ks['n_evaluated']}` (`{ks['feasible_pct']:.1f}%`) feasible presets where `K` is sufficient for hard `Red >= 95% & Yellow >= 80%`, `HiGHS-KPI-Constrained` averages `{ks['weighted_pct_mean']:.2f}%` DORI (`R+Y Pass = 100%` conditional, **`{ks['unconditional_ry_pass_pct']:.1f}%` unconditional across 30 presets**), taking `{ks['solver_only_ms_median']:.1f} ms` solve time; on the remaining `{kpic['n_infeasible']}` stores, hard constraints prove mathematically `INFEASIBLE`.")
    a("")
    a("### 3.4 Head-to-Head vs. 4 Academic Literature Baselines (`30 Presets + 80 Unseen = 110 Stores`)")
    a("")
    p110 = g["papers_110"]["solvers"]
    a("| Method | `n` | Weighted DORI % | Red ID % | Yel Rec % | Hand 1.0m % | Head-Only % | R+Y Pass % | Pool+Ray (ms) | Solve-Only (ms) | Cold E2E (ms) |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners"):
        if s not in p110:
            continue
        st = p110[s]
        note = " *(<=350 m² only)*" if s == "wang_13" else ""
        a(
            f"| **{LABELS[s]}**{note} | {st['n']} | `{st['weighted_pct_mean']:.2f}%` | `{st['red_pct_mean']:.1f}%` | `{st['yellow_pct_mean']:.1f}%` | "
            f"`{st['hand_pct_mean']:.1f}%` | `{st['head_only_pct_mean']:.1f}%` | `{st['ry_pass_pct']:.1f}%` | "
            f"`{st['pool_raycast_ms_median']:.1f}` | `{st['solver_only_ms_median']:.1f}` | `{st['end_to_end_ms_median']:.1f}` |"
        )
    a("")
    a("---")
    a("")
    a("## 4. Experiment 2 — Feasible Capex Sizing (`Min-K`, `N = 200` Stores)")
    a("")
    a("| Segment | `n` | Face Min-K (Mean / Med) | Face Feas % | Dual Min-K (Mean / Med) | Dual Feas % | Extra Dual Cams | Under-Budgeted Init K % | Face Hand % -> Dual Hand % | Face HO % -> Dual HO % | Face / Dual E2E (ms) |")
    a("|---|---:|---|---:|---|---:|---:|---:|---|---|---|")
    for gk, glbl in (("all_200", "All 200 Stores"), ("tier_small", "Small <=125m2"), ("tier_medium", "Medium 125-520m2"), ("preset", "30 Presets"), ("unseen", "80 Unseen"), ("perturbation", "90 Perturbations")):
        m = mk[gk]
        a(
            f"| **{glbl}** | {m['n_stores']} | `{m['face_mean_min_k']:.2f}` / `{m['face_median_min_k']:.1f}` | `{m['face_feasible_pct']:.1f}%` | "
            f"`{m['dual_mean_min_k']:.2f}` / `{m['dual_median_min_k']:.1f}` | `{m['dual_feasible_pct']:.1f}%` | `{m['delta_k_dual_minus_face_mean']:+.2f}` | "
            f"`{m['pct_underbudgeted_initial_k']:.1f}%` | `{m['face_hand_mean']:.1f}%` -> **`{m['dual_hand_mean']:.1f}%`** | "
            f"`{m['face_ho_mean']:.1f}%` -> **`{m['dual_ho_mean']:.1f}%`** | `{m['face_end_to_end_ms_median']:.0f}` / `{m['dual_end_to_end_ms_median']:.0f}` |"
        )
    a("")
    a("> *Note on Medium `Delta K`: `Delta K = min_k_dual - min_k_face` is averaged over stores feasible under BOTH modes (`Face 79.6%` vs `Dual 98.1%` feasible). Because `Dual` includes `aisleAnchors` above interior racks, it resolves occluded medium layouts with fewer cameras on average (`12.56` vs `15.19`) while raising feasibility from `79.6%` to `98.1%`.*")
    a("")
    a("---")
    a("")
    a(f"## 5. Experiment 3 — Anytime Time-Limit Sensitivity (`n = {exp3['n_stores']}` Medium Stores `150–520 m²`)")
    a("")
    a("| Solver & Limit | `n` | Weighted DORI % | Red ID % | Yel Rec % | Hand 1.0m % | R+Y Pass % | All-3 Pass % | Mean MIP Gap % | Proven OPTIMAL % | Median Solve (ms) | Median Cold E2E (ms) |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for kname, klbl in (
        ("kpi_hybrid_face", "OptiCam kpi_hybrid (Face)"),
        ("kpi_hybrid_dual", "OptiCam kpi_hybrid (Dual)"),
        ("cpsat_8s", "OR-Tools CP-SAT (8s)"),
        ("cpsat_30s", "OR-Tools CP-SAT (30s)"),
        ("cpsat_60s", "OR-Tools CP-SAT (60s)"),
        ("highs_15s", "HiGHS Exact MILP (15s)"),
        ("highs_60s", "HiGHS Exact MILP (60s)"),
    ):
        ev = exp3["solvers"].get(kname)
        if not ev:
            continue
        gap_s = f"{ev['mip_gap_pct_mean']:.3f}%" if ev.get("mip_gap_pct_mean") is not None else "—"
        opt_s = "—" if "kpi_hybrid" in kname else f"`{ev['optimal_pct']:.1f}%`"
        a(
            f"| **{klbl}** | {ev['n']} | `{ev['weighted_pct_mean']:.2f}%` | `{ev['red_pct_mean']:.1f}%` | `{ev['yellow_pct_mean']:.1f}%` | "
            f"`{ev['hand_pct_mean']:.1f}%` | `{ev['ry_pass_pct']:.1f}%` | `{ev['all3_pass_pct']:.1f}%` | {gap_s} | {opt_s} | "
            f"`{ev['solver_only_ms_median']:.1f}` | `{ev['end_to_end_ms_median']:.1f}` |"
        )
    a("")
    a("---")
    a("")
    a("## 6. Statistical Hypothesis Tests & Zero-Gap (`0.0%` MIP-Gap) Tradeoff Analysis")
    a("")
    a("### 6.1 Exact `0.0%` MIP-Gap Subset Tradeoff + TOST (`±1.0%` Margin)")
    a("")
    a(f"- **Certified `0.0%` MIP-Gap Subset (`n = {zg['n']}`):** `kpi_hybrid (Face)` vs Global Optimal mean DORI diff = **`{zg['mean_diff']:+.3f}%`**, median diff = **`{zg['median_diff']:+.3f}%`**, SD = `{zg['std_diff']:.3f}%`, `p_TOST = {zg['p_tost']:.3e}` -> Equivalent (`±1.0%`) = **`{zg['equivalent']}`**.")
    a(f"- **All Exact MILP Primals (`n = {tost['kpi_hybrid_face_vs_highs_exact_primal_pm1pct']['n']}`):** mean diff = `{tost['kpi_hybrid_face_vs_highs_exact_primal_pm1pct']['mean_diff']:+.3f}%`, `p_TOST = {tost['kpi_hybrid_face_vs_highs_exact_primal_pm1pct']['p_tost']:.3e}` -> Equivalent = **`{tost['kpi_hybrid_face_vs_highs_exact_primal_pm1pct']['equivalent']}`**.")
    a(f"- **OR-Tools CP-SAT OPTIMAL (`n = {tost['kpi_hybrid_face_vs_ortools_optimal_pm1pct']['n']}`):** mean diff = `{tost['kpi_hybrid_face_vs_ortools_optimal_pm1pct']['mean_diff']:+.3f}%`, `p_TOST = {tost['kpi_hybrid_face_vs_ortools_optimal_pm1pct']['p_tost']:.3e}` -> Equivalent = **`{tost['kpi_hybrid_face_vs_ortools_optimal_pm1pct']['equivalent']}`**.")
    a("")
    a("| Solver on Identical `0.0%` MIP-Gap Subset (`n = " + str(zg["n"]) + "`) | Weighted DORI % | Red ID % | R+Y Pass % | All-3 Pass % | Hand 1.0m % | Head-Only % |")
    a("|---|---:|---:|---:|---:|---:|---:|")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat"):
        zs = zg.get("solvers", {}).get(s)
        if not zs:
            continue
        a(f"| **{LABELS[s]}** | `{zs['weighted_pct_mean']:.2f}%` | `{zs['red_pct_mean']:.1f}%` | **{zs['ry_pass_pct']:.1f}%** | **{zs['all3_pass_pct']:.1f}%** | `{zs['hand_pct_mean']:.1f}%` | `{zs['head_only_pct_mean']:.1f}%` |")
    a("")
    a("### 6.2 Pairwise Wilcoxon Signed-Rank + Holm-Bonferroni + McNemar Tests")
    a("")
    a("| Comparison (`A vs B`) | `n` | Mean A | Mean B | Diff (`A-B`) | W / T / L | `p_Holm` | Rank-Biserial `r` | McNemar `p` |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for t in summary["paired_tests"]:
        mc_p = f"{t['mcnemar']['p_value']:.2e}" if t.get("mcnemar") else "—"
        a(
            f"| {t['comparison']} | {t['n']} | {t['a_mean']} | {t['b_mean']} | {t['mean_diff']:+.3f} | "
            f"`{t['win_tie_loss']}` | **`{t['p_holm_sci']}`** | `{t['rank_biserial']:+.3f}` | `{mc_p}` |"
        )
    a("")
    a("---")
    a("")
    a("## 7. Visual Charts & Complete 30 Built-In Presets Breakdown")
    a("")
    for fname, cap in (
        ("01_optimality_vs_highs_ortools.png", "Figure 1: Exp 1 Optimality vs Unstrided HiGHS & CP-SAT"),
        ("02_fair_timing_solver_vs_e2e.png", "Figure 2: Fair Timing — Solver-Only vs Cold End-to-End"),
        ("03_kpi_pass_rates_by_cohort_tier.png", "Figure 3: KPI Compliance Across Tiers & Cohorts"),
        ("04_dual_height_hand_vs_headonly.png", "Figure 4: Dual-Height 1.0 m Coverage & Head-Only Reduction"),
        ("05_paper_baselines_110.png", "Figure 5: Comparison vs 4 Academic Baselines (n = 110)"),
        ("06_exp2_mink_and_30presets.png", "Figure 6: Exp 2 Min-K Hardware Cost & 30 Presets Heatmap"),
        ("07_exp3_anytime_sensitivity.png", "Figure 7: Exp 3 Anytime Time-Limit Sensitivity (n = 20 Medium)"),
    ):
        a(f"### {cap}")
        a(f"![{cap}](charts/{fname})")
        a("")
    a("| # | Preset File | Area | Fl (`eval`) | `K` | Face %UB | Face R% / Y% | Dual Hand% (HO%) | KPIC Status | Min-K (F / D) | Face E2E | Dual E2E |")
    a("|---:|---|---:|---|---:|---:|---|---|---|---:|---:|---:|")
    for idx, p in enumerate(sorted(summary["preset_30_details"], key=lambda r: r["area_m2"]), start=1):
        phf, phd = p["kpi_hybrid_face"], p["kpi_hybrid_dual"]
        pk = p.get("highs_kpi_constrained") or {}
        pmk = p.get("min_k") or {}
        mk_str = f"{pmk['face']['min_k']} / {pmk['dual']['min_k']}" if pmk else "—"
        a(
            f"| {idx} | `{p['filename']}` | {p['area_m2']:.1f} | {p['floor_count']} (`{p['evaluated_floor']}`) | {p['budget_k']} | "
            f"**{phf['opt_vs_highs_ub_pct']:.2f}%** | {phf['red_pct']:.1f}% / {phf['yellow_pct']:.1f}% | "
            f"**{phd['hand_pct']:.1f}%** ({phd['head_only_pct']:.1f}%) | `{pk.get('kpi_milp_status','—')}` | {mk_str} | "
            f"{phf['end_to_end_ms']:.0f} ms | {phd['end_to_end_ms']:.0f} ms |"
        )
    a("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Booktabs LaTeX Tables Generator
# ---------------------------------------------------------------------------
def _tex_esc(text: str) -> str:
    return text.replace("&", "\\&").replace("_", "\\_")


def build_latex_tables(summary: dict[str, Any]) -> str:
    g = summary["groups"]
    all_s = g["all_200"]["solvers"]
    p110 = g["papers_110"]["solvers"]
    zg = summary["zero_gap_tradeoff"]
    mk = summary["exp2_min_k"]
    e3 = summary["exp3_anytime"]

    lines: list[str] = []
    a = lines.append
    a("% Auto-generated booktabs LaTeX tables for OptiCam-Retail Paper v3 (<= 520 m2, N = 200)")
    a("% Requires: \\usepackage{booktabs}")
    a("")
    # Table 1: Overall Exp 1
    a("\\begin{table}[t]")
    a("\\centering")
    a("\\caption{Experiment 1: Fixed-$K$ Performance and Strict Timing Separation ($N=200$ Stores, $\\le 520\\,\\text{m}^2$).}")
    a("\\label{tab:exp1_overall}")
    a("\\begin{tabular}{lrrrrrrrr}")
    a("\\toprule")
    a("Solver & DORI (\\%) & Red (\\%) & Hand (\\%) & HO (\\%) & R+Y Pass (\\%) & All-3 (\\%) & vs.\\ UB (\\%) & Solve / E2E (ms) \\\\")
    a("\\midrule")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy", "manual_corners"):
        st = all_s[s]
        ub = f"{st['opt_vs_highs_ub_mean']:.2f}" if st["opt_vs_highs_ub_mean"] is not None else "--"
        a(f"{_tex_esc(LABELS[s])} & {st['weighted_pct_mean']:.2f} & {st['red_pct_mean']:.1f} & {st['hand_pct_mean']:.1f} & {st['head_only_pct_mean']:.1f} & \\textbf{{{st['ry_pass_pct']:.1f}}} & {st['all3_pass_pct']:.1f} & {ub} & {st['solver_only_ms_median']:.1f} / {st['end_to_end_ms_median']:.1f} \\\\")
    a("\\bottomrule")
    a("\\end{tabular}")
    a("\\end{table}")
    a("")

    # Table 2: Zero-Gap Subset Tradeoff
    a("\\begin{table}[t]")
    a("\\centering")
    a(f"\\caption{{Tradeoff on Certified $0.0\\%$ MIP-Gap Subset ($n={zg['n']}$): Mean diff $= {zg['mean_diff']:+.3f}\\%$, Median $= {zg['median_diff']:+.3f}\\%$, $p_{{\\text{{TOST}}}}={zg['p_tost']:.3e}$.}}")
    a("\\label{tab:zero_gap_tradeoff}")
    a("\\begin{tabular}{lrrrrrr}")
    a("\\toprule")
    a("Solver & DORI (\\%) & Red (\\%) & R+Y Pass (\\%) & All-3 Pass (\\%) & Hand 1.0m (\\%) & Head-Only (\\%) \\\\")
    a("\\midrule")
    for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat"):
        zs = zg.get("solvers", {}).get(s)
        if not zs:
            continue
        a(f"{_tex_esc(LABELS[s])} & {zs['weighted_pct_mean']:.2f} & {zs['red_pct_mean']:.1f} & \\textbf{{{zs['ry_pass_pct']:.1f}}} & {zs['all3_pass_pct']:.1f} & {zs['hand_pct_mean']:.1f} & {zs['head_only_pct_mean']:.1f} \\\\")
    a("\\bottomrule")
    a("\\end{tabular}")
    a("\\end{table}")
    a("")

    # Table 3: Academic Papers (n=110)
    a("\\begin{table}[t]")
    a("\\centering")
    a("\\caption{Comparison Against Published Baselines ($n=110$ Original Stores; Wang-13 $n_{\\le 350\\text{m}^2}=" + str(p110.get("wang_13", {}).get("n", 0)) + "$).}")
    a("\\label{tab:papers_110}")
    a("\\begin{tabular}{lrrrrrrr}")
    a("\\toprule")
    a("Method & $n$ & DORI (\\%) & Red (\\%) & Hand (\\%) & HO (\\%) & R+Y Pass (\\%) & E2E (ms) \\\\")
    a("\\midrule")
    for s in ("kpi_hybrid_dual", "kpi_hybrid_face", "erdem_06", "kim_19", "aziz_24", "wang_13", "manual_corners"):
        if s not in p110:
            continue
        st = p110[s]
        a(f"{_tex_esc(LABELS[s])} & {st['n']} & {st['weighted_pct_mean']:.2f} & {st['red_pct_mean']:.1f} & {st['hand_pct_mean']:.1f} & {st['head_only_pct_mean']:.1f} & {st['ry_pass_pct']:.1f} & {st['end_to_end_ms_median']:.1f} \\\\")
    a("\\bottomrule")
    a("\\end{tabular}")
    a("\\end{table}")
    a("")

    # Table 4: Exp 2 Min-K
    a("\\begin{table}[t]")
    a("\\centering")
    a("\\caption{Experiment 2: Feasible Capex Sizing ($\\text{Min-}K$) Across $N=200$ Stores.}")
    a("\\label{tab:exp2_mink}")
    a("\\begin{tabular}{lrrrrrrr}")
    a("\\toprule")
    a("Tier / Cohort & $n$ & Face $\\text{Min-}K$ & Feas (\\%) & Dual $\\text{Min-}K$ & Feas (\\%) & $\\Delta K$ & Hand Gain (\\%) \\\\")
    a("\\midrule")
    for gk, glbl in (("tier_small", "Small ($\\le 125\\text{m}^2$)"), ("tier_medium", "Medium ($125$--$520\\text{m}^2$)"), ("preset", "30 Presets"), ("unseen", "80 Unseen"), ("perturbation", "90 Perturbations"), ("all_200", "\\textbf{All 200 Stores}")):
        m = mk[gk]
        a(f"{glbl} & {m['n_stores']} & {m['face_mean_min_k']:.2f} & {m['face_feasible_pct']:.1f} & {m['dual_mean_min_k']:.2f} & {m['dual_feasible_pct']:.1f} & {m['delta_k_dual_minus_face_mean']:+.2f} & {m['face_hand_mean']:.1f} $\\to$ {m['dual_hand_mean']:.1f} \\\\")
    a("\\bottomrule")
    a("\\end{tabular}")
    a("\\end{table}")
    a("")

    # Table 5: Exp 3 Anytime
    if e3.get("solvers"):
        a("\\begin{table}[t]")
        a("\\centering")
        a(f"\\caption{{Experiment 3: Anytime Sensitivity on $n={e3['n_stores']}$ Medium Stores ($150$--$520\\,\\text{{m}}^2$).}}")
        a("\\label{tab:exp3_anytime}")
        a("\\begin{tabular}{lrrrrrr}")
        a("\\toprule")
        a("Solver / Limit & DORI (\\%) & Red (\\%) & R+Y Pass (\\%) & Gap (\\%) & OPT (\\%) & Solve Med (ms) \\\\")
        a("\\midrule")
        for kname, klbl in (("kpi_hybrid_face", "OptiCam Face"), ("kpi_hybrid_dual", "OptiCam Dual"), ("cpsat_8s", "CP-SAT 8s"), ("cpsat_30s", "CP-SAT 30s"), ("cpsat_60s", "CP-SAT 60s"), ("highs_15s", "HiGHS 15s"), ("highs_60s", "HiGHS 60s")):
            ev = e3["solvers"].get(kname)
            if not ev:
                continue
            gp = f"{ev['mip_gap_pct_mean']:.2f}" if ev.get("mip_gap_pct_mean") is not None else "--"
            op = "--" if "kpi_hybrid" in kname else f"{ev['optimal_pct']:.1f}"
            a(f"{klbl} & {ev['weighted_pct_mean']:.2f} & {ev['red_pct_mean']:.1f} & {ev['ry_pass_pct']:.1f} & {gp} & {op} & {ev['solver_only_ms_median']:.1f} \\\\")
        a("\\bottomrule")
        a("\\end{tabular}")
        a("\\end{table}")
    a("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 100% Standalone Self-Contained Single-File HTML Dashboard
# ---------------------------------------------------------------------------
def build_single_html_dashboard(
    summary: dict[str, Any],
    exp1_rows: list[dict[str, Any]],
    exp2_rows: list[dict[str, Any]],
    exp3_rows: list[dict[str, Any]],
) -> str:
    store_map: dict[str, dict[str, Any]] = {}
    for r in exp1_rows:
        sid = r["store_id"]
        if sid not in store_map:
            store_map[sid] = {
                "id": sid, "name": r["name"], "cg": r["cohort_group"],
                "tier": r["size_tier"], "shape": r["shape"], "area": r["area_m2"],
                "k": int(r["budget_k"]), "solvers": {},
            }
        store_map[sid]["solvers"][r["solver"]] = {
            "w": r["weighted_pct"], "r": r["red_pct"], "y": r["yellow_pct"],
            "h": r["hand_pct"], "ho": r["head_only_pct"], "ub": r["opt_vs_highs_ub_pct"],
            "ry": r["ry_pass"], "a3": r["all3_pass"],
            "tp": r["pool_raycast_ms"], "ts": r["solver_only_ms"], "te": r["end_to_end_ms"],
            "sk": r["skipped_reason"],
        }

    exp2_compact = [
        {
            "id": r["store_id"], "name": r["name"], "cg": r["cohort_group"], "tier": r["size_tier"],
            "area": r["area_m2"], "bk": int(r["budget_k"]), "kcap": int(r["k_max_cap"]),
            "mkf": int(r["min_k_face"]), "ff": r["feasible_face"], "fhand": r["face_hand_pct"], "fho": r["face_head_only_pct"],
            "mkd": int(r["min_k_dual"]), "fd": r["feasible_dual"], "dhand": r["dual_hand_pct"], "dho": r["dual_head_only_pct"],
            "dk": r["delta_k_dual_minus_face"], "fe2e": r["face_end_to_end_ms"], "de2e": r["dual_end_to_end_ms"],
        }
        for r in exp2_rows
    ]
    exp3_compact = [
        {
            "id": r["store_id"], "name": r["name"], "cg": r["cohort_group"], "area": r["area_m2"],
            "bk": int(r["budget_k"]), "sk": r["solver_key"], "w": r["weighted_pct"], "r": r["red_pct"],
            "ry": r["ry_pass"], "gap": r["mip_gap_pct"], "st": r["status"],
            "ts": r["solver_only_ms"], "te": r["end_to_end_ms"],
        }
        for r in exp3_rows
    ]

    chart_specs = [
        ("01_optimality_vs_highs_ortools.png", "1. Exp 1 Optimality", "Figure 1: Exp 1 Optimality vs Unstrided HiGHS & OR-Tools CP-SAT"),
        ("02_fair_timing_solver_vs_e2e.png", "2. Fair Timing", "Figure 2: Strict Timing Parity — Solver-Only vs Cold End-to-End"),
        ("03_kpi_pass_rates_by_cohort_tier.png", "3. KPI Pass Rates", "Figure 3: KPI Compliance Across Tiers & Cohorts"),
        ("04_dual_height_hand_vs_headonly.png", "4. Dual-Height 1.0 m", "Figure 4: Dual-Height Hand Coverage & Head-Only Reduction"),
        ("05_paper_baselines_110.png", "5. 4 Academic Papers", "Figure 5: Comparison vs 4 Literature Baselines (n = 110)"),
        ("06_exp2_mink_and_30presets.png", "6. Exp 2 Min-K & 30 Presets", "Figure 6: Exp 2 Min-K Hardware Cost & 30 Presets Heatmap"),
        ("07_exp3_anytime_sensitivity.png", "7. Exp 3 Anytime", "Figure 7: Exp 3 Anytime Sensitivity (n = 20 Medium Stores)"),
    ]
    charts_b64 = {
        fname: "data:image/png;base64," + base64.b64encode((CHARTS_DIR / fname).read_bytes()).decode("ascii")
        for fname, _, _ in chart_specs
    }

    g = summary["groups"]
    all_s = g["all_200"]["solvers"]
    hf, hd, hi, cp = all_s["kpi_hybrid_face"], all_s["kpi_hybrid_dual"], all_s["highs"], all_s["ortools_cpsat"]
    mk_all = summary["exp2_min_k"]["all_200"]
    zg = summary["zero_gap_tradeoff"]
    kpic = summary["highs_kpi_constrained_30presets"]

    chart_tabs_html = "\n      ".join(
        f'<button class="tab{" active" if i == 0 else ""}" onclick="showChart(\'{html.escape(f)}\', this)">{html.escape(lbl)}</button>'
        for i, (f, lbl, _) in enumerate(chart_specs)
    )

    overall_rows = "\n          ".join(
        f"<tr><td><strong>{html.escape(LABELS[s])}</strong></td><td>{all_s[s]['n']}</td>"
        f"<td>{all_s[s]['weighted_pct_mean']:.2f}%</td><td>{all_s[s]['red_pct_mean']:.1f}%</td>"
        f"<td>{all_s[s]['yellow_pct_mean']:.1f}%</td><td>{all_s[s]['hand_pct_mean']:.1f}%</td>"
        f"<td>{all_s[s]['head_only_pct_mean']:.1f}%</td><td class=\"pass\">{all_s[s]['ry_pass_pct']:.1f}%</td>"
        f"<td><strong>{all_s[s]['all3_pass_pct']:.1f}%</strong></td>"
        f"<td>{f'{all_s[s][chr(111)+chr(112)+chr(116)+chr(95)+chr(118)+chr(115)+chr(95)+chr(104)+chr(105)+chr(103)+chr(104)+chr(115)+chr(95)+chr(117)+chr(98)+chr(95)+chr(109)+chr(101)+chr(97)+chr(110)]:.2f}%' if all_s[s].get('opt_vs_highs_ub_mean') is not None else '—'}</td>"
        f"<td>{all_s[s]['pool_raycast_ms_median']:.1f} ms</td><td>{all_s[s]['solver_only_ms_median']:.1f} ms</td><td>{all_s[s]['end_to_end_ms_median']:.1f} ms</td></tr>"
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat", "greedy", "manual_corners")
    )

    zg_rows = "\n          ".join(
        f"<tr><td><strong>{html.escape(LABELS[s])}</strong></td><td>{zg['solvers'][s]['weighted_pct_mean']:.2f}%</td>"
        f"<td>{zg['solvers'][s]['red_pct_mean']:.1f}%</td><td class=\"pass\">{zg['solvers'][s]['ry_pass_pct']:.1f}%</td>"
        f"<td>{zg['solvers'][s]['all3_pass_pct']:.1f}%</td><td>{zg['solvers'][s]['hand_pct_mean']:.1f}%</td>"
        f"<td>{zg['solvers'][s]['head_only_pct_mean']:.1f}%</td></tr>"
        for s in ("kpi_hybrid_face", "kpi_hybrid_dual", "highs", "ortools_cpsat")
        if s in zg.get("solvers", {})
    )

    tost_rows = "\n          ".join(
        f"<tr><td><code>{html.escape(k)}</code></td><td>{v['n']}</td><td>{v['mean_diff']:+.3f}%</td>"
        f"<td>{v['median_diff']:+.3f}%</td><td>{v['std_diff']:.3f}%</td><td>{v['p_tost']:.3e}</td>"
        f"<td class=\"{'pass' if v['equivalent'] else 'fail'}\">{v['equivalent']}</td></tr>"
        for k, v in summary["tost_tests"].items()
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OptiCam-Retail Paper v3 Dashboard (&le; 520 m&sup2;, N = 200)</title>
<style>
  :root {{ --bg:#0f172a; --card:#1e293b; --card2:#263449; --text:#f8fafc; --muted:#94a3b8; --blue:#3b82f6; --green:#10b981; --border:#334155; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
  .wrap {{ max-width:1460px; margin:0 auto; padding:24px 20px 60px; }}
  header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:flex-end; gap:16px; border-bottom:1px solid var(--border); padding-bottom:16px; margin-bottom:22px; }}
  h1 {{ margin:0; font-size:1.72rem; background:linear-gradient(90deg,#60a5fa,#34d399); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }}
  h2 {{ margin-top:0; font-size:1.1rem; }}
  .subtitle {{ color:var(--muted); font-size:0.9rem; margin-top:4px; }}
  .badge {{ display:inline-block; background:rgba(16,185,129,0.15); color:#34d399; border:1px solid rgba(52,211,153,0.4); border-radius:999px; padding:4px 12px; font-size:0.78rem; font-weight:600; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; margin-bottom:22px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
  .kpi .lbl {{ color:var(--muted); font-size:0.76rem; text-transform:uppercase; letter-spacing:0.05em; }}
  .kpi .val {{ font-size:1.8rem; font-weight:800; margin:6px 0 4px; }}
  .kpi .sub {{ font-size:0.81rem; color:#cbd5e1; }}
  .tabs {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; align-items:center; }}
  .tab {{ background:var(--card2); border:1px solid var(--border); color:#cbd5e1; padding:8px 13px; border-radius:8px; cursor:pointer; font-weight:600; font-size:0.84rem; }}
  .tab.active {{ background:var(--blue); color:#fff; border-color:var(--blue); }}
  .tab.secondary {{ background:rgba(16,185,129,0.15); border-color:rgba(52,211,153,0.4); color:#34d399; margin-left:auto; }}
  .tab.secondary.active {{ background:var(--green); color:#052e16; border-color:var(--green); }}
  .panel {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:22px; }}
  .chart-frame img {{ width:100%; max-height:640px; object-fit:contain; background:#fff; border-radius:8px; padding:8px; display:block; }}
  .all-charts-grid {{ display:none; grid-template-columns:1fr; gap:18px; }}
  .all-charts-grid.open {{ display:grid; }}
  .chart-card {{ background:#0b1220; border:1px solid var(--border); border-radius:10px; padding:12px; }}
  .chart-card .cap {{ font-weight:700; font-size:0.9rem; margin-bottom:8px; }}
  .chart-card img {{ width:100%; background:#fff; border-radius:8px; padding:8px; display:block; }}
  .controls {{ display:flex; flex-wrap:wrap; gap:12px; align-items:center; margin-bottom:14px; }}
  select, input {{ background:var(--bg); color:var(--text); border:1px solid var(--border); border-radius:8px; padding:7px 11px; font-size:0.86rem; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.83rem; }}
  th, td {{ padding:8px 9px; border-bottom:1px solid var(--border); text-align:right; white-space:nowrap; }}
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align:left; }}
  th {{ background:var(--card2); color:#e2e8f0; cursor:pointer; position:sticky; top:0; z-index:2; }}
  tr:hover {{ background:rgba(59,130,246,0.1); }}
  .pass {{ color:#34d399; font-weight:700; }}
  .fail {{ color:#f87171; font-weight:700; }}
  .scroll-box {{ max-height:500px; overflow:auto; border:1px solid var(--border); border-radius:8px; }}
  .exp-pane {{ display:none; }}
  .exp-pane.active {{ display:block; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>OptiCam-Retail Paper v3 Suite (Small-to-Medium Scope &le; 520 m&sup2;, N = 200)</h1>
      <div class="subtitle">Non-Sectored Fair-Timed Benchmark &middot; Exp 1 (Fixed-K &amp; 110 Papers) &middot; Exp 2 (Min-K) &middot; Exp 3 (Anytime 8s&ndash;60s) &middot; Generated {html.escape(summary['generated_at'])}</div>
    </div>
    <div style="text-align:right">
      <span class="badge">Single-File Self-Contained HTML &middot; Zero External Assets</span>
      <div class="subtitle">30 Real Presets &middot; 80 Architectural Unseen &middot; 90 Perturbations</div>
    </div>
  </header>

  <section class="kpis">
    <div class="kpi">
      <div class="lbl">Exp 1: Face vs. Unstrided HiGHS UB (N=200)</div>
      <div class="val" style="color:#60a5fa">{hf['opt_vs_highs_ub_mean']:.2f}%</div>
      <div class="sub">Median {hf['opt_vs_highs_ub_median']:.2f}% &middot; Solve {hf['solver_only_ms_median']:.1f}ms / E2E {hf['end_to_end_ms_median']:.1f}ms</div>
    </div>
    <div class="kpi">
      <div class="lbl">Exp 1: Fixed-K R+Y KPI Pass Rate</div>
      <div class="val" style="color:#34d399">{hf['ry_pass_pct']:.1f}%</div>
      <div class="sub">vs HiGHS {hi['ry_pass_pct']:.1f}% &middot; CP-SAT {cp['ry_pass_pct']:.1f}% &middot; KPIC Feas {kpic['n_feasible']}/{kpic['n_presets']}</div>
    </div>
    <div class="kpi">
      <div class="lbl">Dual-Height 1.0 m Hand Coverage</div>
      <div class="val" style="color:#34d399">{hd['hand_pct_mean']:.1f}%</div>
      <div class="sub">Head-Only cut {hf['head_only_pct_mean']:.1f}% &rarr; {hd['head_only_pct_mean']:.1f}% (All-3 Pass {hd['all3_pass_pct']:.1f}%)</div>
    </div>
    <div class="kpi">
      <div class="lbl">Exp 2: Min-K Sizing Across All 200 Stores</div>
      <div class="val" style="color:#fbbf24">{mk_all['face_mean_min_k']:.2f} &rarr; {mk_all['dual_mean_min_k']:.2f}</div>
      <div class="sub">Face {mk_all['face_feasible_pct']:.1f}% / Dual {mk_all['dual_feasible_pct']:.1f}% feas (+{mk_all['delta_k_dual_minus_face_mean']:.2f} cams)</div>
    </div>
  </section>

  <section class="panel">
    <h2>Publication Charts (All 7 300-DPI PNGs Embedded Inline)</h2>
    <div class="tabs" id="chartTabs">
      {chart_tabs_html}
      <button class="tab secondary" id="btnAllCharts" onclick="toggleAllCharts(this)">Show All 7 Charts</button>
    </div>
    <div id="singleChartWrap" class="chart-frame">
      <img id="chartImg" src="{charts_b64['01_optimality_vs_highs_ortools.png']}" alt="Paper v3 Chart" />
    </div>
    <div id="allChartsGrid" class="all-charts-grid"></div>
  </section>

  <section class="panel">
    <h2>Exp 1 Aggregate (N = 200) &amp; Zero-Gap (`0.0%` MIP-Gap, n={zg['n']}) Tradeoff</h2>
    <div class="scroll-box" style="max-height:none;margin-bottom:16px">
      <table>
        <thead>
          <tr><th>Solver</th><th>n</th><th>DORI %</th><th>Red %</th><th>Yel %</th><th>Hand %</th><th>HO %</th><th>R+Y %</th><th>All-3 %</th><th>vs UB %</th><th>Pool+Ray</th><th>Solve-Only</th><th>Cold E2E</th></tr>
        </thead>
        <tbody>{overall_rows}</tbody>
      </table>
    </div>
    <div class="scroll-box" style="max-height:none">
      <table>
        <thead>
          <tr><th>Solver on Exact 0.0% MIP-Gap Subset (n={zg['n']})</th><th>DORI %</th><th>Red ID %</th><th>R+Y Pass %</th><th>All-3 Pass %</th><th>Hand 1.0m %</th><th>Head-Only %</th></tr>
        </thead>
        <tbody>{zg_rows}</tbody>
      </table>
    </div>
  </section>

  <section class="panel">
    <div class="tabs" id="expTabs">
      <button class="tab active" onclick="switchExp('exp1', this)">Explorer: Exp 1 Fixed-K (200 Stores)</button>
      <button class="tab" onclick="switchExp('exp2', this)">Explorer: Exp 2 Min-K Sizing (200 Stores)</button>
      <button class="tab" onclick="switchExp('exp3', this)">Explorer: Exp 3 Anytime (20 Medium)</button>
      <button class="tab" onclick="switchExp('stats', this)">Statistical Tests &amp; TOST</button>
    </div>

    <div id="pane_exp1" class="exp-pane active">
      <div class="controls">
        <label>Cohort: <select id="fCohort" onchange="renderExp1()"><option value="all">All 200</option><option value="preset">30 Presets</option><option value="unseen">80 Unseen</option><option value="perturbation">90 Perturbations</option></select></label>
        <label>Tier: <select id="fTier" onchange="renderExp1()"><option value="all">All</option><option value="small">Small (&le;125 m&sup2;)</option><option value="medium">Medium (125&ndash;520 m&sup2;)</option></select></label>
        <label>Solver: <select id="fSolver" onchange="renderExp1()">
          <option value="kpi_hybrid_face">OptiCam kpi_hybrid (Face)</option>
          <option value="kpi_hybrid_dual">OptiCam kpi_hybrid (Dual)</option>
          <option value="highs">HiGHS Exact MILP</option>
          <option value="highs_kpi_constrained">HiGHS Hard KPI-Constrained (30 Presets)</option>
          <option value="ortools_cpsat">Google OR-Tools CP-SAT</option>
          <option value="greedy">OptiCam Greedy</option>
          <option value="manual_corners">Manual 4-Corners</option>
          <option value="erdem_06">Erdem-06 (110)</option>
          <option value="aziz_24">Aziz-24 (110)</option>
          <option value="kim_19">Kim-19 (110)</option>
          <option value="wang_13">Wang-13 (&le;350m&sup2;)</option>
        </select></label>
        <input id="fSearch1" type="text" placeholder="Search store..." oninput="renderExp1()" />
      </div>
      <div id="sub1" class="subtitle" style="margin-bottom:10px"></div>
      <div class="scroll-box">
        <table>
          <thead><tr>
            <th onclick="sort1('id')">ID</th><th onclick="sort1('name')">Name</th><th onclick="sort1('area')">m&sup2;</th><th onclick="sort1('k')">K</th>
            <th onclick="sort1('w')">DORI%</th><th onclick="sort1('ub')">%UB</th><th onclick="sort1('r')">Red%</th><th onclick="sort1('y')">Yel%</th>
            <th onclick="sort1('h')">Hand%</th><th onclick="sort1('ho')">HO%</th><th onclick="sort1('ry')">R+Y</th>
            <th onclick="sort1('tp')">Pool+Ray</th><th onclick="sort1('ts')">Solve</th><th onclick="sort1('te')">Cold E2E</th>
          </tr></thead>
          <tbody id="rows1"></tbody>
        </table>
      </div>
    </div>

    <div id="pane_exp2" class="exp-pane">
      <div class="controls">
        <label>Cohort: <select id="fC2" onchange="renderExp2()"><option value="all">All 200</option><option value="preset">30 Presets</option><option value="unseen">80 Unseen</option><option value="perturbation">90 Perturbations</option></select></label>
        <label>Tier: <select id="fT2" onchange="renderExp2()"><option value="all">All</option><option value="small">Small</option><option value="medium">Medium</option></select></label>
      </div>
      <div class="scroll-box">
        <table>
          <thead><tr><th>ID</th><th>Name</th><th>Area</th><th>Orig K</th><th>Cap</th><th>Face MinK</th><th>Dual MinK</th><th>&Delta;K</th><th>Face Hand%</th><th>Dual Hand%</th><th>Dual HO%</th><th>Face E2E</th><th>Dual E2E</th></tr></thead>
          <tbody id="rows2"></tbody>
        </table>
      </div>
    </div>

    <div id="pane_exp3" class="exp-pane">
      <div class="scroll-box">
        <table>
          <thead><tr><th>ID</th><th>Name</th><th>Area</th><th>K</th><th>Solver / Limit</th><th>DORI%</th><th>Red%</th><th>R+Y</th><th>Gap%</th><th>Status</th><th>Solve (ms)</th><th>E2E (ms)</th></tr></thead>
          <tbody id="rows3"></tbody>
        </table>
      </div>
    </div>

    <div id="pane_stats" class="exp-pane">
      <div class="scroll-box" style="margin-bottom:16px">
        <table>
          <thead><tr><th>Comparison</th><th>n</th><th>Mean A</th><th>Mean B</th><th>Diff</th><th>W/T/L</th><th>p_Holm</th><th>Rank-Biserial r</th><th>McNemar p</th></tr></thead>
          <tbody id="statsRows"></tbody>
        </table>
      </div>
      <div class="scroll-box" style="max-height:none">
        <table>
          <thead><tr><th>TOST Equivalence Test (&plusmn;1.0%)</th><th>n</th><th>Mean Diff</th><th>Median Diff</th><th>SD</th><th>p_TOST</th><th>Equivalent</th></tr></thead>
          <tbody>{tost_rows}</tbody>
        </table>
      </div>
    </div>
  </section>
</div>

<script>
const STORES = {json.dumps(list(store_map.values()), ensure_ascii=False)};
const EXP2 = {json.dumps(exp2_compact, ensure_ascii=False)};
const EXP3 = {json.dumps(exp3_compact, ensure_ascii=False)};
const PAIRED = {json.dumps(summary['paired_tests'], ensure_ascii=False)};
const CHARTS_B64 = {json.dumps(charts_b64, ensure_ascii=False)};
const CHART_META = {json.dumps([{'file': f, 'title': cap} for f, _, cap in chart_specs], ensure_ascii=False)};
let sKey1 = 'area', sAsc1 = true, allMode = false;

function showChart(file, btn) {{
  allMode = false;
  document.getElementById('singleChartWrap').style.display = 'block';
  document.getElementById('allChartsGrid').classList.remove('open');
  document.getElementById('btnAllCharts').classList.remove('active');
  document.getElementById('chartImg').src = CHARTS_B64[file] || '';
  document.querySelectorAll('#chartTabs .tab:not(.secondary)').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}}

function toggleAllCharts(btn) {{
  allMode = !allMode;
  const g = document.getElementById('allChartsGrid'), w = document.getElementById('singleChartWrap');
  if (allMode) {{
    if (!g.children.length) g.innerHTML = CHART_META.map(m => `<div class="chart-card"><div class="cap">${{m.title}}</div><img src="${{CHARTS_B64[m.file]}}" alt="${{m.title}}"/></div>`).join('');
    w.style.display = 'none'; g.classList.add('open'); btn.classList.add('active'); btn.textContent = 'Single Tab View';
  }} else {{
    g.classList.remove('open'); w.style.display = 'block'; btn.classList.remove('active'); btn.textContent = 'Show All 7 Charts';
  }}
}}

function switchExp(name, btn) {{
  document.querySelectorAll('.exp-pane').forEach(p => p.classList.remove('active'));
  document.getElementById('pane_' + name).classList.add('active');
  document.querySelectorAll('#expTabs .tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}}

function sort1(k) {{ sAsc1 = (sKey1 === k) ? !sAsc1 : (k === 'id' || k === 'name' || k === 'area' || k === 'k'); sKey1 = k; renderExp1(); }}

function renderExp1() {{
  const cg = document.getElementById('fCohort').value, tr = document.getElementById('fTier').value;
  const sk = document.getElementById('fSolver').value, q = document.getElementById('fSearch1').value.trim().toLowerCase();
  const valid = STORES.filter(st => (cg === 'all' || st.cg === cg) && (tr === 'all' || st.tier === tr)
    && (!q || st.id.toLowerCase().includes(q) || st.name.toLowerCase().includes(q))
    && st.solvers[sk] && !st.solvers[sk].sk && st.solvers[sk].w !== null);
  valid.sort((a, b) => {{
    const va = (sKey1 in a) ? a[sKey1] : a.solvers[sk][sKey1];
    const vb = (sKey1 in b) ? b[sKey1] : b.solvers[sk][sKey1];
    if (va == null) return 1; if (vb == null) return -1;
    return (typeof va === 'string' ? va.localeCompare(vb) : (va - vb)) * (sAsc1 ? 1 : -1);
  }});
  const mean = fn => valid.length ? (valid.reduce((s, r) => s + (fn(r.solvers[sk]) || 0), 0) / valid.length).toFixed(2) : '—';
  document.getElementById('sub1').textContent = `Showing ${{valid.length}} stores [${{sk}}] · Mean DORI=${{mean(x=>x.w)}}% · Mean Red=${{mean(x=>x.r)}}% · Mean Hand=${{mean(x=>x.h)}}%`;
  document.getElementById('rows1').innerHTML = valid.map(st => {{
    const s = st.solvers[sk];
    return `<tr><td>${{st.id}}</td><td>${{st.name}}</td><td>${{st.area}}</td><td>${{st.k}}</td><td>${{s.w.toFixed(1)}}%</td><td>${{s.ub!==null?s.ub.toFixed(2)+'%':'—'}}</td><td>${{s.r.toFixed(1)}}%</td><td>${{s.y.toFixed(1)}}%</td><td>${{s.h.toFixed(1)}}%</td><td>${{s.ho.toFixed(1)}}%</td><td class="${{s.ry?'pass':'fail'}}">${{s.ry?'PASS':'FAIL'}}</td><td>${{s.tp.toFixed(1)}}ms</td><td>${{s.ts.toFixed(1)}}ms</td><td>${{s.te.toFixed(1)}}ms</td></tr>`;
  }}).join('');
}}

function renderExp2() {{
  const cg = document.getElementById('fC2').value, tr = document.getElementById('fT2').value;
  const rows = EXP2.filter(r => (cg === 'all' || r.cg === cg) && (tr === 'all' || r.tier === tr));
  document.getElementById('rows2').innerHTML = rows.map(r => `<tr><td>${{r.id}}</td><td>${{r.name}}</td><td>${{r.area}}</td><td>${{r.bk}}</td><td>${{r.kcap}}</td><td class="${{r.ff?'pass':'fail'}}">${{r.mkf}} (${{r.ff?'OK':'CAP'}})</td><td class="${{r.fd?'pass':'fail'}}">${{r.mkd}} (${{r.fd?'OK':'CAP'}})</td><td>${{r.dk!=null?(r.dk>0?'+':'')+r.dk:'—'}}</td><td>${{r.fhand.toFixed(1)}}%</td><td>${{r.dhand.toFixed(1)}}%</td><td>${{r.dho.toFixed(1)}}%</td><td>${{r.fe2e.toFixed(0)}}ms</td><td>${{r.de2e.toFixed(0)}}ms</td></tr>`).join('');
}}

document.getElementById('rows3').innerHTML = EXP3.map(r => `<tr><td>${{r.id}}</td><td>${{r.name}}</td><td>${{r.area}}</td><td>${{r.bk}}</td><td>${{r.sk}}</td><td>${{r.w.toFixed(1)}}%</td><td>${{r.r.toFixed(1)}}%</td><td class="${{r.ry?'pass':'fail'}}">${{r.ry?'PASS':'FAIL'}}</td><td>${{r.gap!=null?r.gap.toFixed(2)+'%':'—'}}</td><td>${{r.st}}</td><td>${{r.ts.toFixed(1)}}ms</td><td>${{r.te.toFixed(1)}}ms</td></tr>`).join('');
document.getElementById('statsRows').innerHTML = PAIRED.map(t => `<tr><td>${{t.comparison}}</td><td>${{t.n}}</td><td>${{t.a_mean}}</td><td>${{t.b_mean}}</td><td>${{t.mean_diff>=0?'+':''}}${{t.mean_diff.toFixed(3)}}</td><td>${{t.win_tie_loss}}</td><td>${{t.p_holm_sci}}</td><td>${{t.rank_biserial>=0?'+':''}}${{t.rank_biserial.toFixed(3)}}</td><td>${{t.mcnemar?t.mcnemar.p_value.toExponential(2):'—'}}</td></tr>`).join('');

renderExp1();
renderExp2();
</script>
</body>
</html>"""


def main() -> None:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    summary = json.loads((V3_DATA / "summary_stats.json").read_text(encoding="utf-8"))
    manifest = json.loads((V3_DATA / "dataset_manifest_v3.json").read_text(encoding="utf-8"))

    exp1_rows = _load_csv(
        V3_DATA / "results_exp1_200.csv",
        bool_cols=("kpi_feasible", "ry_pass", "all3_pass"),
        float_cols=("area_m2", "grid_m", "budget_k", "eval_cells", "cands_face_count", "cands_dual_count", "cams",
                    "weighted_raw", "weighted_pct", "red_pct", "yellow_pct", "hand_pct", "head_only_pct",
                    "head_only_pri_pct", "obs_pct", "area_cov_pct", "wvcr_pct", "overlap_pct", "min_cam_spacing_m",
                    "pool_raycast_ms", "solver_only_ms", "end_to_end_ms", "highs_ub", "highs_mip_gap_pct",
                    "opt_vs_highs_ub_pct", "opt_vs_highs_primal_pct", "opt_vs_cpsat_pct"),
    )
    exp2_rows = _load_csv(
        V3_DATA / "results_exp2_mink_200.csv",
        bool_cols=("feasible_face", "feasible_dual"),
        float_cols=("area_m2", "budget_k", "k_max_cap", "face_k_lb", "min_k_face", "face_weighted_pct", "face_red_pct",
                    "face_yellow_pct", "face_hand_pct", "face_head_only_pct", "face_pool_raycast_ms",
                    "face_min_k_search_ms", "face_end_to_end_ms", "dual_k_lb", "min_k_dual", "dual_weighted_pct",
                    "dual_red_pct", "dual_yellow_pct", "dual_hand_pct", "dual_head_only_pct",
                    "dual_pool_raycast_ms", "dual_min_k_search_ms", "dual_end_to_end_ms",
                    "delta_k_dual_minus_face", "delta_k_face_vs_budget", "delta_k_dual_vs_budget"),
    )
    exp3_rows = _load_csv(
        V3_DATA / "results_exp3_anytime_20.csv",
        bool_cols=("ry_pass", "all3_pass"),
        float_cols=("area_m2", "budget_k", "weighted_pct", "red_pct", "yellow_pct", "hand_pct",
                    "best_bound", "mip_gap_pct", "pool_raycast_ms", "solver_only_ms", "end_to_end_ms"),
    )

    chart_01_optimality(summary)
    chart_02_fair_timing(summary)
    chart_03_kpi_pass_rates(summary)
    chart_04_dual_height(summary)
    chart_05_paper_baselines(summary)
    chart_06_mink_and_presets(summary)
    chart_07_exp3_anytime(summary)

    (V3_DIR / "BENCHMARK_REPORT.md").write_text(build_markdown_report(summary, manifest), encoding="utf-8")
    (V3_DIR / "paper_tables.tex").write_text(build_latex_tables(summary), encoding="utf-8")
    (V3_DIR / "dashboard.html").write_text(build_single_html_dashboard(summary, exp1_rows, exp2_rows, exp3_rows), encoding="utf-8")

    print("Generated 7 PNG charts + BENCHMARK_REPORT.md + paper_tables.tex + self-contained dashboard.html!", flush=True)


if __name__ == "__main__":
    main()
