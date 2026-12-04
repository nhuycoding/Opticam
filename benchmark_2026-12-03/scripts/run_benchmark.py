"""Parallel 236-store benchmark runner & statistical engine for benchmark_2026-12-03.

Usage:
  python run_benchmark.py --limit 5 --workers 4        # smoke test on diverse subset
  python run_benchmark.py --workers 7                  # full 236-store run with resume
  python run_benchmark.py --stats-only                 # recompute CSV + summary_stats.json
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import numpy as np
from scipy.stats import binomtest, wilcoxon

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmark_2026-12-03"
DATA_DIR = BENCH_DIR / "data"
SCRIPTS_DIR = BENCH_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from benchmark_solvers import (  # noqa: E402
    build_candidate_pool,
    build_store_context,
    compute_ppm_chunked,
    evaluate_cameras,
    run_aziz_24,
    run_erdem_06,
    run_highs_solver,
    run_kim_19,
    run_manual_corners,
    run_min_k_pair,
    run_opticam_variant,
    run_ortools_cpsat,
    run_wang_13,
)

CORE_SOLVERS = [
    "kpi_hybrid_face",
    "kpi_hybrid_dual",
    "greedy",
    "manual_corners",
    "highs",
    "ortools_cpsat",
]
PAPER_SOLVERS = ["erdem_06", "aziz_24", "kim_19", "wang_13"]
ALL_SOLVERS = CORE_SOLVERS + PAPER_SOLVERS


def _worker_run_store(store_item: dict[str, Any]) -> dict[str, Any]:
    """Execute all applicable solvers & Min-K checks on a single store."""
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    t_store0 = time.perf_counter()
    raw = store_item["raw"]
    meta = store_item["meta"]
    ctx = build_store_context(raw, meta)
    k = int(meta["budget_k"])
    area = float(meta["area_m2"])
    m_cells = len(ctx["cells"])

    # Shared Face candidate pool for apples-to-apples comparisons
    max_pairs_global = 1_100_000 if area <= 355.0 else 2_400_000
    max_cands_global = 1600 if area <= 355.0 else 900
    shared_cands_face = build_candidate_pool(ctx, k, dual_height=False, max_pairs=max_pairs_global, max_cands_hard=max_cands_global)
    ppm_face_pool = compute_ppm_chunked(
        shared_cands_face, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.6, ctx["layout"].floorPolygon
    )

    solvers_out: dict[str, dict[str, Any]] = {}

    # 1-2. OptiCam kpi_hybrid v2 (Face & Dual-Height)
    _, ev_face = run_opticam_variant(
        ctx, k, "kpi_hybrid", dual_height=False, shared_cands_face=shared_cands_face, shared_ppm_face=ppm_face_pool
    )
    solvers_out["kpi_hybrid_face"] = ev_face

    _, ev_dual = run_opticam_variant(ctx, k, "kpi_hybrid", dual_height=True)
    solvers_out["kpi_hybrid_dual"] = ev_dual

    # 3. OptiCam Greedy
    _, ev_greedy = run_opticam_variant(
        ctx, k, "greedy", dual_height=False, shared_cands_face=shared_cands_face, shared_ppm_face=ppm_face_pool
    )
    solvers_out["greedy"] = ev_greedy

    # 4. Manual 4-Corners
    _, ev_manual = run_manual_corners(ctx)
    solvers_out["manual_corners"] = ev_manual

    # 5. HiGHS (Exact MILP <= 350 m2; LP Relaxation upper bound > 350 m2)
    _, ev_highs = run_highs_solver(ctx, shared_cands_face, ppm_face_pool, k, time_limit_s=15.0)
    solvers_out["highs"] = ev_highs

    # 6. Google OR-Tools CP-SAT
    _, ev_cpsat = run_ortools_cpsat(ctx, shared_cands_face, ppm_face_pool, k, time_limit_s=8.0)
    solvers_out["ortools_cpsat"] = ev_cpsat

    # 7-10. 4 Academic Paper Baselines (on 34 presets + 100 unseen = 134 stores)
    if meta.get("run_papers", False):
        _, ev_erdem = run_erdem_06(ctx, k, min_ppm=25.0, time_limit_s=10.0)
        solvers_out["erdem_06"] = ev_erdem

        _, ev_aziz = run_aziz_24(ctx, k, seed=2026)
        solvers_out["aziz_24"] = ev_aziz

        _, ev_kim = run_kim_19(ctx, k, seed=2026)
        solvers_out["kim_19"] = ev_kim

        _, ev_wang = run_wang_13(ctx, k)
        solvers_out["wang_13"] = ev_wang

    # Derived optimality ratios vs HiGHS (exact optimal / LP upper bound) and vs OR-Tools CP-SAT
    highs_ub = float(ev_highs.get("highs_ub", 0.0) or 0.0)
    highs_primal = float(ev_highs.get("weighted_raw", 0.0) or 0.0)
    cpsat_primal = float(ev_cpsat.get("weighted_raw", 0.0) or 0.0)
    cpsat_skipped = ev_cpsat.get("cpsat_status") == "skipped_scale"

    for s_name, sev in solvers_out.items():
        if sev.get("skipped_reason") or (s_name == "ortools_cpsat" and cpsat_skipped):
            sev["opt_vs_highs_ub_pct"] = None
            sev["opt_vs_highs_primal_pct"] = None
            sev["opt_vs_cpsat_pct"] = None
            continue
        w_val = float(sev.get("weighted_raw", 0.0))
        sev["opt_vs_highs_ub_pct"] = round(min(100.5, w_val / highs_ub * 100.0), 2) if highs_ub > 1e-9 else None
        sev["opt_vs_highs_primal_pct"] = round(w_val / highs_primal * 100.0, 2) if highs_primal > 1e-9 else None
        sev["opt_vs_cpsat_pct"] = round(w_val / cpsat_primal * 100.0, 2) if (not cpsat_skipped and cpsat_primal > 1e-9) else None

    # Min-K sizing on <= 350 m2 (Presets + Unseen)
    min_k_res = None
    if meta.get("run_min_k", False):
        min_k_res = run_min_k_pair(ctx, k_max=int(meta.get("min_k_max", k + 3)))

    elapsed_s = round(time.perf_counter() - t_store0, 2)
    return {
        "store_id": meta["store_id"],
        "meta": {**meta, "eval_cells": m_cells, "cands_face_count": len(shared_cands_face)},
        "solvers": solvers_out,
        "min_k": min_k_res,
        "store_elapsed_s": elapsed_s,
    }


# ---------------------------------------------------------------------------
# Statistical Helper Functions
# ---------------------------------------------------------------------------
def _holm_adjust(pvals: list[float]) -> list[float]:
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [1.0] * m
    run_max = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, float(pvals[idx]) * (m - rank))
        run_max = max(run_max, val)
        adj[idx] = round(run_max, 6)
    return adj


def _paired_wilcoxon(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    """Paired Wilcoxon test of a - b (positive => a > b)."""
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    n = len(d)
    if n < 3:
        return {"n": n, "mean_diff": float(np.mean(d)) if n else 0.0, "median_diff": float(np.median(d)) if n else 0.0, "p_raw": 1.0, "rank_biserial": 0.0, "win_tie_loss": "0/0/0"}
    n_pos = int(np.sum(d > 1e-9))
    n_neg = int(np.sum(d < -1e-9))
    n_tie = int(n - n_pos - n_neg)
    try:
        p_raw = 1.0 if (n_pos == 0 and n_neg == 0) else float(wilcoxon(d, zero_method="zsplit").pvalue)
    except Exception:
        p_raw = 1.0
    nz_mask = np.abs(d) > 1e-9
    if np.any(nz_mask):
        abs_nz = np.abs(d[nz_mask])
        ranks = np.argsort(np.argsort(abs_nz)) + 1.0
        r_plus = float(np.sum(ranks[d[nz_mask] > 0]))
        r_minus = float(np.sum(ranks[d[nz_mask] < 0]))
        r_bis = (r_plus - r_minus) / max(1.0, r_plus + r_minus)
    else:
        r_bis = 0.0
    return {
        "n": n,
        "mean_diff": round(float(np.mean(d)), 3),
        "median_diff": round(float(np.median(d)), 3),
        "p_raw": p_raw,
        "rank_biserial": round(float(r_bis), 4),
        "win_tie_loss": f"{n_pos}/{n_tie}/{n_neg}",
    }


def _tost_equiv(diffs: np.ndarray, margin: float = 1.0) -> dict[str, Any]:
    d = np.asarray(diffs, dtype=np.float64)
    if len(d) < 3:
        return {"n": len(d), "mean_diff": 0.0, "margin": margin, "p_tost": 1.0, "equivalent": False}
    try:
        p1 = 1.0 if np.all(np.abs(d + margin) < 1e-12) else float(wilcoxon(d + margin, alternative="greater", zero_method="zsplit").pvalue)
    except Exception:
        p1 = 1.0
    try:
        p2 = 1.0 if np.all(np.abs(d - margin) < 1e-12) else float(wilcoxon(d - margin, alternative="less", zero_method="zsplit").pvalue)
    except Exception:
        p2 = 1.0
    p_tost = max(p1, p2)
    return {
        "n": len(d),
        "mean_diff": round(float(np.mean(d)), 3),
        "std_diff": round(float(np.std(d, ddof=1)), 3),
        "margin": margin,
        "p_tost": round(float(p_tost), 6),
        "equivalent": bool(p_tost < 0.05),
    }


def _mcnemar(a_pass: np.ndarray, b_pass: np.ndarray) -> dict[str, Any]:
    a_b = np.asarray(a_pass, dtype=bool)
    b_b = np.asarray(b_pass, dtype=bool)
    only_a = int(np.sum(a_b & (~b_b)))
    only_b = int(np.sum((~a_b) & b_b))
    disc = only_a + only_b
    p_val = float(binomtest(min(only_a, only_b), disc, 0.5).pvalue) if disc > 0 else 1.0
    return {
        "n": len(a_b),
        "a_pass_pct": round(float(np.mean(a_b) * 100.0), 1) if len(a_b) else 0.0,
        "b_pass_pct": round(float(np.mean(b_b) * 100.0), 1) if len(b_b) else 0.0,
        "a_only": only_a,
        "b_only": only_b,
        "p_value": round(p_val, 6),
    }


def _summarize_group(records: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"n_stores": len(records), "solvers": {}}
    if not records:
        return out
    for s_name in ALL_SOLVERS:
        evs = []
        for rec in records:
            sev = rec["solvers"].get(s_name)
            if not sev or sev.get("skipped_reason"):
                continue
            if s_name == "ortools_cpsat" and sev.get("cpsat_status") == "skipped_scale":
                continue
            evs.append(sev)
        if not evs:
            continue
        def arr(key: str) -> np.ndarray:
            return np.array([float(e[key]) for e in evs if e.get(key) is not None], dtype=np.float64)

        w_pct = arr("weighted_pct")
        red = arr("red_pct")
        yel = arr("yellow_pct")
        hand = arr("hand_pct")
        ho = arr("head_only_pct")
        cov = arr("area_cov_pct")
        rt = arr("runtime_ms")
        opt_ub = arr("opt_vs_highs_ub_pct")
        opt_pr = arr("opt_vs_highs_primal_pct")
        opt_cp = arr("opt_vs_cpsat_pct")

        ry_rate = round(float(np.mean([bool(e["ry_pass"]) for e in evs]) * 100.0), 1)
        all3_rate = round(float(np.mean([bool(e["all3_pass"]) for e in evs]) * 100.0), 1)

        out["solvers"][s_name] = {
            "n": len(evs),
            "weighted_pct_mean": round(float(np.mean(w_pct)), 2),
            "weighted_pct_median": round(float(np.median(w_pct)), 2),
            "weighted_pct_iqr": round(float(np.percentile(w_pct, 75) - np.percentile(w_pct, 25)), 2),
            "red_pct_mean": round(float(np.mean(red)), 2),
            "yellow_pct_mean": round(float(np.mean(yel)), 2),
            "hand_pct_mean": round(float(np.mean(hand)), 2),
            "head_only_pct_mean": round(float(np.mean(ho)), 2),
            "area_cov_pct_mean": round(float(np.mean(cov)), 2),
            "ry_pass_pct": ry_rate,
            "all3_pass_pct": all3_rate,
            "runtime_ms_mean": round(float(np.mean(rt)), 1),
            "runtime_ms_median": round(float(np.median(rt)), 1),
            "opt_vs_highs_ub_mean": round(float(np.mean(opt_ub)), 2) if opt_ub.size else None,
            "opt_vs_highs_ub_median": round(float(np.median(opt_ub)), 2) if opt_ub.size else None,
            "opt_vs_highs_primal_mean": round(float(np.mean(opt_pr)), 2) if opt_pr.size else None,
            "opt_vs_cpsat_mean": round(float(np.mean(opt_cp)), 2) if opt_cp.size else None,
        }
    return out


def compute_and_save_outputs(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Generate flat CSV + comprehensive statistical JSON summary across all cohorts and tiers."""
    # Sort deterministically: preset, unseen, perturbation, then store_id
    cohort_rank = {"preset": 0, "unseen": 1, "perturbation": 2}
    records = sorted(records, key=lambda r: (cohort_rank.get(r["meta"]["cohort_group"], 9), r["meta"]["area_m2"], r["store_id"]))

    csv_path = DATA_DIR / "results_all_236.csv"
    fieldnames = [
        "store_id", "name", "cohort_group", "cohort", "size_tier", "shape", "area_m2",
        "grid_m", "budget_k", "eval_cells", "cands_face_count", "solver", "highs_mode", "cpsat_status",
        "skipped_reason", "cams", "weighted_raw", "weighted_pct", "red_pct", "yellow_pct",
        "hand_pct", "head_only_pct", "head_only_pri_pct", "obs_pct", "area_cov_pct",
        "ry_pass", "all3_pass", "runtime_ms", "highs_ub", "highs_mip_gap_pct",
        "opt_vs_highs_ub_pct", "opt_vs_highs_primal_pct", "opt_vs_cpsat_pct",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            m = rec["meta"]
            highs_ev = rec["solvers"].get("highs", {})
            cp_ev = rec["solvers"].get("ortools_cpsat", {})
            for s_name in ALL_SOLVERS:
                sev = rec["solvers"].get(s_name)
                if not sev:
                    continue
                writer.writerow({
                    "store_id": rec["store_id"],
                    "name": m.get("name", rec["store_id"]),
                    "cohort_group": m["cohort_group"],
                    "cohort": m["cohort"],
                    "size_tier": m["size_tier"],
                    "shape": m["shape"],
                    "area_m2": m["area_m2"],
                    "grid_m": m["grid_m"],
                    "budget_k": m["budget_k"],
                    "eval_cells": m["eval_cells"],
                    "cands_face_count": m["cands_face_count"],
                    "solver": s_name,
                    "highs_mode": highs_ev.get("highs_mode", ""),
                    "cpsat_status": cp_ev.get("cpsat_status", ""),
                    "skipped_reason": sev.get("skipped_reason", "skipped_scale" if s_name == "ortools_cpsat" and cp_ev.get("cpsat_status") == "skipped_scale" else ""),
                    "cams": sev.get("cams", 0),
                    "weighted_raw": sev.get("weighted_raw", ""),
                    "weighted_pct": sev.get("weighted_pct", ""),
                    "red_pct": sev.get("red_pct", ""),
                    "yellow_pct": sev.get("yellow_pct", ""),
                    "hand_pct": sev.get("hand_pct", ""),
                    "head_only_pct": sev.get("head_only_pct", ""),
                    "head_only_pri_pct": sev.get("head_only_pri_pct", ""),
                    "obs_pct": sev.get("obs_pct", ""),
                    "area_cov_pct": sev.get("area_cov_pct", ""),
                    "ry_pass": sev.get("ry_pass", False),
                    "all3_pass": sev.get("all3_pass", False),
                    "runtime_ms": sev.get("runtime_ms", ""),
                    "highs_ub": highs_ev.get("highs_ub", ""),
                    "highs_mip_gap_pct": highs_ev.get("highs_mip_gap_pct", ""),
                    "opt_vs_highs_ub_pct": sev.get("opt_vs_highs_ub_pct", ""),
                    "opt_vs_highs_primal_pct": sev.get("opt_vs_highs_primal_pct", ""),
                    "opt_vs_cpsat_pct": sev.get("opt_vs_cpsat_pct", ""),
                })

    # Cohorts & Size Tiers Breakdowns
    groups: dict[str, list[dict[str, Any]]] = {
        "all_236": records,
        "preset": [r for r in records if r["meta"]["cohort_group"] == "preset"],
        "unseen": [r for r in records if r["meta"]["cohort_group"] == "unseen"],
        "perturbation": [r for r in records if r["meta"]["cohort_group"] == "perturbation"],
        "tier_small": [r for r in records if r["meta"]["size_tier"] == "small"],
        "tier_medium": [r for r in records if r["meta"]["size_tier"] == "medium"],
        "tier_large": [r for r in records if r["meta"]["size_tier"] == "large"],
        "highs_exact_milp": [r for r in records if r["solvers"].get("highs", {}).get("highs_mode") == "exact_milp"],
        "highs_exact_zero_gap": [
            r for r in records
            if r["solvers"].get("highs", {}).get("highs_mode") == "exact_milp"
            and float(r["solvers"]["highs"].get("highs_mip_gap_pct", 99.0)) < 0.05
        ],
        "highs_lp_bound": [r for r in records if "lp_relaxation" in str(r["solvers"].get("highs", {}).get("highs_mode", ""))],
        "papers_134": [r for r in records if r["meta"].get("run_papers", False)],
    }

    summary_groups = {g_key: _summarize_group(g_recs) for g_key, g_recs in groups.items()}

    # Paired Statistical Hypothesis Tests (with Holm-Bonferroni correction across core comparisons)
    tests: list[dict[str, Any]] = []

    def add_pair_test(label: str, subset_recs: list[dict[str, Any]], solver_a: str, solver_b: str, metric: str, pass_key: str | None = None):
        valid = [
            r for r in subset_recs
            if solver_a in r["solvers"] and solver_b in r["solvers"]
            and not r["solvers"][solver_a].get("skipped_reason")
            and not r["solvers"][solver_b].get("skipped_reason")
            and not (solver_a == "ortools_cpsat" and r["solvers"][solver_a].get("cpsat_status") == "skipped_scale")
            and not (solver_b == "ortools_cpsat" and r["solvers"][solver_b].get("cpsat_status") == "skipped_scale")
            and r["solvers"][solver_a].get(metric) is not None
            and r["solvers"][solver_b].get(metric) is not None
        ]
        a_arr = np.array([float(r["solvers"][solver_a][metric]) for r in valid], dtype=np.float64)
        b_arr = np.array([float(r["solvers"][solver_b][metric]) for r in valid], dtype=np.float64)
        w = _paired_wilcoxon(a_arr, b_arr)
        entry = {
            "comparison": label,
            "solver_a": solver_a,
            "solver_b": solver_b,
            "metric": metric,
            **w,
            "a_mean": round(float(np.mean(a_arr)), 2) if len(a_arr) else None,
            "b_mean": round(float(np.mean(b_arr)), 2) if len(b_arr) else None,
        }
        if pass_key:
            entry["mcnemar"] = _mcnemar(
                np.array([bool(r["solvers"][solver_a][pass_key]) for r in valid]),
                np.array([bool(r["solvers"][solver_b][pass_key]) for r in valid]),
            )
        tests.append(entry)

    add_pair_test("kpi_hybrid (Face) vs Greedy [DORI %, 236 stores]", records, "kpi_hybrid_face", "greedy", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs Manual 4-Corners [DORI %, 236 stores]", records, "kpi_hybrid_face", "manual_corners", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs Greedy [Red ID %, 236 stores]", records, "kpi_hybrid_face", "greedy", "red_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs kpi_hybrid (Face) [Hand 1.0m %, 236 stores]", records, "kpi_hybrid_dual", "kpi_hybrid_face", "hand_pct", "all3_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs HiGHS [Hand 1.0m %, Exact MILP stores]", groups["highs_exact_milp"], "kpi_hybrid_dual", "highs", "hand_pct", "all3_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs kpi_hybrid (Face) [Head-Only %, 236 stores]", records, "kpi_hybrid_dual", "kpi_hybrid_face", "head_only_pct", "all3_pass")
    add_pair_test("kpi_hybrid (Face) vs OR-Tools CP-SAT [DORI %, solvable stores]", records, "kpi_hybrid_face", "ortools_cpsat", "weighted_pct", "ry_pass")
    for p_solver in ("erdem_06", "aziz_24", "kim_19", "wang_13"):
        add_pair_test(f"kpi_hybrid (Face) vs {p_solver} [DORI %, Presets+Unseen]", groups["papers_134"], "kpi_hybrid_face", p_solver, "weighted_pct", "ry_pass")
        add_pair_test(f"kpi_hybrid (Face) vs {p_solver} [Red ID %, Presets+Unseen]", groups["papers_134"], "kpi_hybrid_face", p_solver, "red_pct", "ry_pass")

    holm_ps = _holm_adjust([t["p_raw"] for t in tests])
    for t, ph in zip(tests, holm_ps):
        t["p_holm"] = ph
        t["p_raw_sci"] = f"{t['p_raw']:.3e}"
        t["p_holm_sci"] = f"{ph:.3e}"

    # TOST equivalence tests of kpi_hybrid (Face) Optimality Gap within +-1.0% vs HiGHS Exact 0%-gap & OR-Tools
    zero_gap_recs = groups["highs_exact_zero_gap"]
    face_vs_highs_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_highs_ub_pct"]) - 100.0
        for r in zero_gap_recs
        if r["solvers"]["kpi_hybrid_face"].get("opt_vs_highs_ub_pct") is not None
    ], dtype=np.float64)
    all_milp_recs = groups["highs_exact_milp"]
    face_vs_allmilp_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_highs_primal_pct"]) - 100.0
        for r in all_milp_recs
        if r["solvers"]["kpi_hybrid_face"].get("opt_vs_highs_primal_pct") is not None
    ], dtype=np.float64)
    cpsat_recs = [
        r for r in records
        if r["solvers"]["kpi_hybrid_face"].get("opt_vs_cpsat_pct") is not None
        and r["solvers"]["ortools_cpsat"].get("cpsat_status") == "OPTIMAL"
    ]
    face_vs_cpsat_opt_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_cpsat_pct"]) - 100.0 for r in cpsat_recs
    ], dtype=np.float64)

    tost_tests = {
        "kpi_hybrid_face_vs_highs_zero_gap_pm1pct": _tost_equiv(face_vs_highs_diff, margin=1.0),
        "kpi_hybrid_face_vs_highs_exact_primal_pm1pct": _tost_equiv(face_vs_allmilp_diff, margin=1.0),
        "kpi_hybrid_face_vs_ortools_optimal_pm1pct": _tost_equiv(face_vs_cpsat_opt_diff, margin=1.0),
    }

    # Min-K summary
    min_k_recs = [r for r in records if r.get("min_k") is not None]
    min_k_summary: dict[str, Any] = {"n_stores": len(min_k_recs)}
    if min_k_recs:
        f_ks = np.array([r["min_k"]["face"]["min_k"] for r in min_k_recs], dtype=np.float64)
        d_ks = np.array([r["min_k"]["dual"]["min_k"] for r in min_k_recs], dtype=np.float64)
        min_k_summary.update({
            "face_mean_min_k": round(float(np.mean(f_ks)), 2),
            "face_met_pct": round(float(np.mean([r["min_k"]["face"]["met_targets"] for r in min_k_recs]) * 100.0), 1),
            "dual_mean_min_k": round(float(np.mean(d_ks)), 2),
            "dual_met_pct": round(float(np.mean([r["min_k"]["dual"]["met_targets"] for r in min_k_recs]) * 100.0), 1),
            "extra_cams_mean": round(float(np.mean(d_ks - f_ks)), 2),
            "dual_hand_mean_pct": round(float(np.mean([r["min_k"]["dual"]["hand_pct"] for r in min_k_recs])), 1),
            "face_hand_mean_pct": round(float(np.mean([r["min_k"]["face"]["hand_pct"] for r in min_k_recs])), 1),
            "dual_ho_mean_pct": round(float(np.mean([r["min_k"]["dual"]["head_only_pct"] for r in min_k_recs])), 1),
            "face_ho_mean_pct": round(float(np.mean([r["min_k"]["face"]["head_only_pct"] for r in min_k_recs])), 1),
        })

    # Per-34-Preset Detailed Rows
    preset_rows = [
        {
            "store_id": r["store_id"],
            "filename": r["meta"].get("filename"),
            "name": r["meta"].get("name"),
            "area_m2": r["meta"]["area_m2"],
            "floor_count": r["meta"].get("floor_count", 1),
            "budget_k": r["meta"]["budget_k"],
            "highs_mode": r["solvers"]["highs"].get("highs_mode"),
            "highs_mip_gap_pct": r["solvers"]["highs"].get("highs_mip_gap_pct"),
            "cpsat_status": r["solvers"]["ortools_cpsat"].get("cpsat_status"),
            "kpi_hybrid_face": r["solvers"]["kpi_hybrid_face"],
            "kpi_hybrid_dual": r["solvers"]["kpi_hybrid_dual"],
            "greedy": r["solvers"]["greedy"],
            "manual_corners": r["solvers"]["manual_corners"],
            "highs": r["solvers"]["highs"],
            "ortools_cpsat": r["solvers"]["ortools_cpsat"],
            "erdem_06": r["solvers"].get("erdem_06"),
            "aziz_24": r["solvers"].get("aziz_24"),
            "kim_19": r["solvers"].get("kim_19"),
            "wang_13": r["solvers"].get("wang_13"),
            "min_k": r.get("min_k"),
        }
        for r in groups["preset"]
    ]

    summary = {
        "total_stores": len(records),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "groups": summary_groups,
        "paired_tests": tests,
        "tost_tests": tost_tests,
        "min_k_summary": min_k_summary,
        "preset_34_details": preset_rows,
    }
    (DATA_DIR / "summary_stats.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--limit", type=int, default=0, help="If > 0, run a stratified smoke-test sample of N stores")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--stats-only", action="store_true")
    args = parser.parse_args()

    raw_jsonl = DATA_DIR / "results_raw.jsonl"
    if args.stats_only:
        records = [json.loads(line) for line in raw_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
        summary = compute_and_save_outputs(records)
        print(f"Recomputed stats for {summary['total_stores']} stores.", flush=True)
        return

    all_stores = json.loads((DATA_DIR / "layouts_all_236.json").read_text(encoding="utf-8"))
    if args.limit > 0:
        # Stratified sample covering small preset, medium/large preset, unseen small, unseen large, perturbation
        picks: list[dict[str, Any]] = []
        for sid in (
            "preset_store_60m2",
            "preset_cstore_tshape_chamfer_780m2",
            "preset_hypermarket_10000m2_hm25",
            "unseen_000",
            "unseen_050",
            "unseen_085",
            "perturb_f2_vn_goc_pho_78m2",
        ):
            m = next((s for s in all_stores if s["meta"]["store_id"] == sid), None)
            if m:
                picks.append(m)
        todo_all = picks[: args.limit]
    else:
        todo_all = all_stores

    done_map: dict[str, dict[str, Any]] = {}
    if not args.no_resume and args.limit == 0 and raw_jsonl.is_file():
        for line in raw_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done_map[rec["store_id"]] = rec
        print(f"Resuming: {len(done_map)}/{len(todo_all)} stores already completed.", flush=True)

    pending = [s for s in todo_all if s["meta"]["store_id"] not in done_map]
    t0 = time.perf_counter()

    if pending:
        mode = "a" if (not args.no_resume and args.limit == 0 and raw_jsonl.is_file()) else "w"
        out_path = raw_jsonl if args.limit == 0 else (DATA_DIR / "smoke_results.jsonl")
        with open(out_path, mode, encoding="utf-8") as fout:
            with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(pending)))) as pool:
                fut_map = {pool.submit(_worker_run_store, s): s["meta"]["store_id"] for s in pending}
                completed_now = 0
                for fut in as_completed(fut_map):
                    sid = fut_map[fut]
                    rec = fut.result()
                    completed_now += 1
                    fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fout.flush()
                    done_map[sid] = rec

                    hf = rec["solvers"]["kpi_hybrid_face"]
                    hd = rec["solvers"]["kpi_hybrid_dual"]
                    hi = rec["solvers"]["highs"]
                    cp = rec["solvers"]["ortools_cpsat"]
                    elapsed_total = time.perf_counter() - t0
                    rate = completed_now / max(1e-3, elapsed_total)
                    eta_min = (len(pending) - completed_now) / max(1e-5, rate) / 60.0
                    print(
                        f"[{len(done_map):3d}/{len(todo_all):3d} | {rec['store_elapsed_s']:5.1f}s | ETA {eta_min:4.1f}m] "
                        f"{sid:38s} | {rec['meta']['area_m2']:7.1f}m2 K={rec['meta']['budget_k']:2d} | "
                        f"HybF/HiUB={str(hf.get('opt_vs_highs_ub_pct')):>6s}% R={hf['red_pct']:5.1f}% "
                        f"| Dual Hand={hd['hand_pct']:5.1f}% HO={hd['head_only_pct']:4.1f}% "
                        f"| HiGHS={hi['highs_mode']} CPSAT={cp['cpsat_status']}",
                        flush=True,
                    )

    if args.limit == 0:
        all_recs = [done_map[s["meta"]["store_id"]] for s in todo_all if s["meta"]["store_id"] in done_map]
        summary = compute_and_save_outputs(all_recs)
        print(f"\nDONE! Completed {summary['total_stores']}/236 stores in {(time.perf_counter() - t0)/60.0:.2f} min.", flush=True)
    else:
        print(f"\nSmoke test finished {len(done_map)}/{len(todo_all)} stores in {time.perf_counter() - t0:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
