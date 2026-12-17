"""Parallel benchmark runner & statistical engine for Paper v3 (<= 520 m2, N = 200 stores).

Executes 3 strictly separated experiments with checkpoint/resume:
  Exp 1: Fixed-K Optimality & KPI Compliance (N=200 + 30 HiGHS-KPI-Constrained + 110 Academic Papers)
  Exp 2: Feasible Capex Sizing Min-K (N=200, independent solves per K from provable k_lb)
  Exp 3: Anytime / Time-Limit Sensitivity (n=20 Medium stores: CP-SAT 8/30/60s, HiGHS 15/60s)

Usage:
  python run_paper_v3.py --smoke --workers 6
  python run_paper_v3.py --workers 7
  python run_paper_v3.py --stats-only
"""
from __future__ import annotations

import argparse
import csv
import json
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
V3_DIR = ROOT / "benchmark_paper_v3_le520m2"
V3_DATA = V3_DIR / "data"
V3_SCRIPTS = V3_DIR / "scripts"
sys.path.insert(0, str(V3_SCRIPTS))

from solvers_v3 import (  # noqa: E402
    build_dual_cache,
    build_face_cache,
    build_store_context,
    run_aziz_24_v3,
    run_erdem_06_v3,
    run_exp2_min_k_store,
    run_exp3_anytime_store,
    run_highs_kpi_constrained,
    run_highs_v3,
    run_kim_19_v3,
    run_manual_corners_v3,
    run_opticam_on_cache,
    run_ortools_cpsat_v3,
    run_wang_13_v3,
)

CORE_SOLVERS = [
    "kpi_hybrid_face",
    "kpi_hybrid_dual",
    "greedy",
    "manual_corners",
    "highs",
    "ortools_cpsat",
]
ABLATION_SOLVERS = ["highs_kpi_constrained"]
PAPER_SOLVERS = ["erdem_06", "aziz_24", "kim_19", "wang_13"]
ALL_EXP1_SOLVERS = CORE_SOLVERS + ABLATION_SOLVERS + PAPER_SOLVERS
FACE_POOL_SOLVERS = {"kpi_hybrid_face", "greedy", "highs", "ortools_cpsat"}


# ---------------------------------------------------------------------------
# Per-Store Worker Execution
# ---------------------------------------------------------------------------
def _worker_run_store_v3(
    store_item: dict[str, Any],
    do_exp1: bool = True,
    do_exp2: bool = True,
    do_exp3: bool = False,
    smoke_mode: bool = False,
) -> dict[str, Any]:
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["NUMEXPR_NUM_THREADS"] = "1"

    t0 = time.perf_counter()
    raw = store_item["raw"]
    meta = store_item["meta"]
    sid = meta["store_id"]
    ctx = build_store_context(raw, meta)
    k = int(meta["budget_k"])
    m_cells = len(ctx["cells"])

    out: dict[str, Any] = {"store_id": sid, "exp1": None, "exp2": None, "exp3": None}

    if do_exp1 or do_exp3:
        # Build clean, independent caches for Face and Dual-Height
        cands_face, ppm_face, pool_face_ms = build_face_cache(ctx, k)
        cands_dual, ppm_face_d, ppm_hand_d, pool_dual_ms = build_dual_cache(ctx, k)

        _, ev_face = run_opticam_on_cache(ctx, cands_face, ppm_face, None, pool_face_ms, k, "kpi_hybrid", dual_height=False)
        _, ev_dual = run_opticam_on_cache(ctx, cands_dual, ppm_face_d, ppm_hand_d, pool_dual_ms, k, "kpi_hybrid", dual_height=True)

        if do_exp1:
            solvers_out: dict[str, dict[str, Any]] = {
                "kpi_hybrid_face": ev_face,
                "kpi_hybrid_dual": ev_dual,
            }
            _, ev_greedy = run_opticam_on_cache(ctx, cands_face, ppm_face, None, pool_face_ms, k, "greedy", dual_height=False)
            solvers_out["greedy"] = ev_greedy

            _, ev_manual = run_manual_corners_v3(ctx)
            solvers_out["manual_corners"] = ev_manual

            _, ev_highs = run_highs_v3(ctx, cands_face, ppm_face, pool_face_ms, k, time_limit_s=15.0)
            solvers_out["highs"] = ev_highs

            if meta.get("run_highs_kpi_constrained", False):
                _, ev_kpic = run_highs_kpi_constrained(ctx, cands_face, ppm_face, pool_face_ms, k, time_limit_s=15.0)
                solvers_out["highs_kpi_constrained"] = ev_kpic

            _, ev_cpsat = run_ortools_cpsat_v3(ctx, cands_face, ppm_face, pool_face_ms, k, time_limit_s=8.0)
            solvers_out["ortools_cpsat"] = ev_cpsat

            if meta.get("run_papers", False):
                _, solvers_out["erdem_06"] = run_erdem_06_v3(ctx, k, min_ppm=25.0, time_limit_s=10.0)
                _, solvers_out["aziz_24"] = run_aziz_24_v3(ctx, k, seed=2026)
                _, solvers_out["kim_19"] = run_kim_19_v3(ctx, k, seed=2026)
                _, solvers_out["wang_13"] = run_wang_13_v3(ctx, k)

            highs_ub = float(ev_highs.get("highs_ub", 0.0) or 0.0)
            highs_primal = float(ev_highs.get("weighted_raw", 0.0) or 0.0)
            cpsat_primal = float(ev_cpsat.get("weighted_raw", 0.0) or 0.0)
            cpsat_empty = ev_cpsat.get("cpsat_status") in ("MODEL_INVALID", "INFEASIBLE", "UNKNOWN", "EMPTY") and cpsat_primal <= 0.0

            for s_name, sev in solvers_out.items():
                if sev.get("skipped_reason") or (s_name == "highs_kpi_constrained" and not sev.get("kpi_feasible", False)):
                    sev["opt_vs_highs_ub_pct"] = None
                    sev["opt_vs_highs_primal_pct"] = None
                    sev["opt_vs_cpsat_pct"] = None
                    continue
                w_val = float(sev.get("weighted_raw", 0.0))
                sev["opt_vs_highs_ub_pct"] = round(w_val / highs_ub * 100.0, 2) if highs_ub > 1e-9 else None
                sev["opt_vs_highs_primal_pct"] = round(w_val / highs_primal * 100.0, 2) if highs_primal > 1e-9 else None
                sev["opt_vs_cpsat_pct"] = round(w_val / cpsat_primal * 100.0, 2) if (not cpsat_empty and cpsat_primal > 1e-9) else None

            out["exp1"] = {
                "store_id": sid,
                "meta": {
                    **meta,
                    "eval_cells": m_cells,
                    "cands_face_count": len(cands_face),
                    "cands_dual_count": len(cands_dual),
                },
                "solvers": solvers_out,
            }

        if do_exp3:
            cp_limits = (8.0, 30.0, 60.0)
            hi_limits = (15.0, 60.0)
            if smoke_mode and meta["size_tier"] == "small":
                cp_limits = (8.0,)
                hi_limits = (15.0,)
            out["exp3"] = run_exp3_anytime_store(
                ctx,
                cands_face,
                ppm_face,
                pool_face_ms,
                k,
                ev_face,
                ev_dual,
                cpsat_limits=cp_limits,
                highs_limits=hi_limits,
            )

    if do_exp2:
        out["exp2"] = run_exp2_min_k_store(ctx, k_budget=k, k_max=int(meta["min_k_max"]))

    out["worker_elapsed_s"] = round(time.perf_counter() - t0, 2)
    return out


# ---------------------------------------------------------------------------
# Statistical Helpers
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
        adj[idx] = round(run_max, 8)
    return adj


def _paired_wilcoxon(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    n = len(d)
    if n < 3:
        return {"n": n, "mean_diff": 0.0, "median_diff": 0.0, "p_raw": 1.0, "rank_biserial": 0.0, "win_tie_loss": "0/0/0"}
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
        return {"n": len(d), "mean_diff": 0.0, "median_diff": 0.0, "std_diff": 0.0, "margin": margin, "p_tost": 1.0, "equivalent": False}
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
        "median_diff": round(float(np.median(d)), 3),
        "std_diff": round(float(np.std(d, ddof=1)), 3),
        "margin": margin,
        "p_tost": round(float(p_tost), 8),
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
        "p_value": p_val,
    }


def _summarize_exp1_group(records: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"n_stores": len(records), "solvers": {}}
    if not records:
        return out
    for s_name in ALL_EXP1_SOLVERS:
        all_evs = [r["solvers"][s_name] for r in records if s_name in r["solvers"]]
        if not all_evs:
            continue
        valid_evs = [e for e in all_evs if not e.get("skipped_reason")]
        if s_name == "highs_kpi_constrained":
            feas_evs = [e for e in valid_evs if e.get("kpi_feasible")]
            # Report summary metrics over feasible instances + explicit feasibility stats over all evaluated
            evs = feas_evs
            if not evs:
                out["solvers"][s_name] = {
                    "n": 0,
                    "n_evaluated": len(all_evs),
                    "feasible_pct": 0.0,
                    "pool_raycast_ms_median": round(float(np.median([e["pool_raycast_ms"] for e in all_evs])), 1),
                    "solver_only_ms_median": round(float(np.median([e["solver_only_ms"] for e in all_evs])), 1),
                    "end_to_end_ms_median": round(float(np.median([e["end_to_end_ms"] for e in all_evs])), 1),
                }
                continue
        else:
            evs = valid_evs
        if not evs:
            continue

        def arr(key: str, src: list[dict[str, Any]] | None = None) -> np.ndarray:
            pool = evs if src is None else src
            return np.array([float(e[key]) for e in pool if e.get(key) is not None], dtype=np.float64)

        w_pct = arr("weighted_pct")
        red = arr("red_pct")
        yel = arr("yellow_pct")
        hand = arr("hand_pct")
        ho = arr("head_only_pct")
        ho_pri = arr("head_only_pri_pct")
        obs = arr("obs_pct")
        cov = arr("area_cov_pct")
        wvcr = arr("wvcr_pct")
        ovl = arr("overlap_pct")
        spacing = arr("min_cam_spacing_m")
        t_pool = arr("pool_raycast_ms")
        t_solve = arr("solver_only_ms")
        t_e2e = arr("end_to_end_ms")
        opt_ub = arr("opt_vs_highs_ub_pct")
        opt_pr = arr("opt_vs_highs_primal_pct")
        opt_cp = arr("opt_vs_cpsat_pct")

        ry_rate = round(float(np.mean([bool(e["ry_pass"]) for e in evs]) * 100.0), 1)
        all3_rate = round(float(np.mean([bool(e["all3_pass"]) for e in evs]) * 100.0), 1)

        entry: dict[str, Any] = {
            "n": len(evs),
            "n_evaluated": len(all_evs),
            "weighted_pct_mean": round(float(np.mean(w_pct)), 2),
            "weighted_pct_median": round(float(np.median(w_pct)), 2),
            "weighted_pct_iqr": round(float(np.percentile(w_pct, 75) - np.percentile(w_pct, 25)), 2),
            "red_pct_mean": round(float(np.mean(red)), 2),
            "yellow_pct_mean": round(float(np.mean(yel)), 2),
            "hand_pct_mean": round(float(np.mean(hand)), 2),
            "head_only_pct_mean": round(float(np.mean(ho)), 2),
            "head_only_pri_pct_mean": round(float(np.mean(ho_pri)), 2),
            "obs_pct_mean": round(float(np.mean(obs)), 2),
            "area_cov_pct_mean": round(float(np.mean(cov)), 2),
            "wvcr_pct_mean": round(float(np.mean(wvcr)), 2),
            "overlap_pct_mean": round(float(np.mean(ovl)), 2),
            "min_cam_spacing_m_mean": round(float(np.mean(spacing)), 2) if spacing.size else None,
            "ry_pass_pct": ry_rate,
            "all3_pass_pct": all3_rate,
            "pool_raycast_ms_mean": round(float(np.mean(t_pool)), 1),
            "pool_raycast_ms_median": round(float(np.median(t_pool)), 1),
            "solver_only_ms_mean": round(float(np.mean(t_solve)), 1),
            "solver_only_ms_median": round(float(np.median(t_solve)), 1),
            "end_to_end_ms_mean": round(float(np.mean(t_e2e)), 1),
            "end_to_end_ms_median": round(float(np.median(t_e2e)), 1),
            "opt_vs_highs_ub_mean": round(float(np.mean(opt_ub)), 2) if opt_ub.size else None,
            "opt_vs_highs_ub_median": round(float(np.median(opt_ub)), 2) if opt_ub.size else None,
            "opt_vs_highs_ub_max": round(float(np.max(opt_ub)), 2) if opt_ub.size else None,
            "opt_vs_highs_primal_mean": round(float(np.mean(opt_pr)), 2) if opt_pr.size else None,
            "opt_vs_cpsat_mean": round(float(np.mean(opt_cp)), 2) if opt_cp.size else None,
        }
        if s_name == "highs_kpi_constrained":
            entry["feasible_pct"] = round(len(evs) / max(1, len(all_evs)) * 100.0, 1)
            entry["unconditional_ry_pass_pct"] = round(sum(1 for e in evs if e["ry_pass"]) / max(1, len(all_evs)) * 100.0, 1)
        out["solvers"][s_name] = entry
    return out


def _summarize_exp2_subset(recs: list[dict[str, Any]]) -> dict[str, Any]:
    if not recs:
        return {"n_stores": 0}
    f_ks = np.array([r["face"]["min_k"] for r in recs], dtype=np.float64)
    d_ks = np.array([r["dual"]["min_k"] for r in recs], dtype=np.float64)
    deltas_df = [r["delta_k_dual_minus_face"] for r in recs if r.get("delta_k_dual_minus_face") is not None]
    deltas_fb = [r["delta_k_face_vs_budget"] for r in recs if r.get("delta_k_face_vs_budget") is not None]
    under_budget = [1 if d > 0 else 0 for d in deltas_fb]

    def m(mode: str, k: str) -> float:
        return round(float(np.mean([float(r[mode][k]) for r in recs])), 2)

    def med(mode: str, k: str) -> float:
        return round(float(np.median([float(r[mode][k]) for r in recs])), 1)

    return {
        "n_stores": len(recs),
        "face_mean_min_k": round(float(np.mean(f_ks)), 2),
        "face_median_min_k": round(float(np.median(f_ks)), 1),
        "face_feasible_pct": round(float(np.mean([bool(r["face"]["feasible"]) for r in recs]) * 100.0), 1),
        "dual_mean_min_k": round(float(np.mean(d_ks)), 2),
        "dual_median_min_k": round(float(np.median(d_ks)), 1),
        "dual_feasible_pct": round(float(np.mean([bool(r["dual"]["feasible"]) for r in recs]) * 100.0), 1),
        "delta_k_dual_minus_face_mean": round(float(np.mean(deltas_df)), 2) if deltas_df else None,
        "delta_k_face_vs_budget_mean": round(float(np.mean(deltas_fb)), 2) if deltas_fb else None,
        "pct_underbudgeted_initial_k": round(float(np.mean(under_budget) * 100.0), 1) if under_budget else 0.0,
        "face_weighted_mean": m("face", "weighted_pct"),
        "dual_weighted_mean": m("dual", "weighted_pct"),
        "face_red_mean": m("face", "red_pct"),
        "dual_red_mean": m("dual", "red_pct"),
        "face_hand_mean": m("face", "hand_pct"),
        "dual_hand_mean": m("dual", "hand_pct"),
        "face_ho_mean": m("face", "head_only_pct"),
        "dual_ho_mean": m("dual", "head_only_pct"),
        "face_pool_raycast_ms_median": med("face", "pool_raycast_ms"),
        "face_min_k_search_ms_median": med("face", "min_k_search_ms"),
        "face_end_to_end_ms_median": med("face", "end_to_end_ms"),
        "dual_pool_raycast_ms_median": med("dual", "pool_raycast_ms"),
        "dual_min_k_search_ms_median": med("dual", "min_k_search_ms"),
        "dual_end_to_end_ms_median": med("dual", "end_to_end_ms"),
    }


def _summarize_exp3(exp3_recs: list[dict[str, Any]]) -> dict[str, Any]:
    if not exp3_recs:
        return {"n_stores": 0, "solvers": {}}
    keys = ["kpi_hybrid_face", "kpi_hybrid_dual", "cpsat_8s", "cpsat_30s", "cpsat_60s", "highs_15s", "highs_60s"]
    out: dict[str, Any] = {"n_stores": len(exp3_recs), "solvers": {}}
    for kname in keys:
        evs = [r["runs"][kname] for r in exp3_recs if kname in r.get("runs", {})]
        if not evs:
            continue
        gaps = [float(e["mip_gap_pct"]) for e in evs if e.get("mip_gap_pct") is not None]
        out["solvers"][kname] = {
            "n": len(evs),
            "weighted_pct_mean": round(float(np.mean([e["weighted_pct"] for e in evs])), 2),
            "red_pct_mean": round(float(np.mean([e["red_pct"] for e in evs])), 2),
            "yellow_pct_mean": round(float(np.mean([e["yellow_pct"] for e in evs])), 2),
            "hand_pct_mean": round(float(np.mean([e["hand_pct"] for e in evs])), 2),
            "ry_pass_pct": round(float(np.mean([bool(e["ry_pass"]) for e in evs]) * 100.0), 1),
            "all3_pass_pct": round(float(np.mean([bool(e["all3_pass"]) for e in evs]) * 100.0), 1),
            "mip_gap_pct_mean": round(float(np.mean(gaps)), 3) if gaps else None,
            "optimal_pct": round(float(np.mean([e.get("status") == "OPTIMAL" for e in evs]) * 100.0), 1),
            "solver_only_ms_median": round(float(np.median([e["solver_only_ms"] for e in evs])), 1),
            "solver_only_ms_mean": round(float(np.mean([e["solver_only_ms"] for e in evs])), 1),
            "end_to_end_ms_median": round(float(np.median([e["end_to_end_ms"] for e in evs])), 1),
        }
    return out


# ---------------------------------------------------------------------------
# Write CSVs & Full Statistical Summary JSON
# ---------------------------------------------------------------------------
def compute_and_save_all_outputs(
    exp1_recs: list[dict[str, Any]],
    exp2_recs: list[dict[str, Any]],
    exp3_recs: list[dict[str, Any]],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    cohort_rank = {"preset": 0, "unseen": 1, "perturbation": 2}
    exp1_recs = sorted(exp1_recs, key=lambda r: (cohort_rank.get(r["meta"]["cohort_group"], 9), r["meta"]["area_m2"], r["store_id"]))
    exp2_recs = sorted(exp2_recs, key=lambda r: (cohort_rank.get(r["meta"]["cohort_group"], 9), r["meta"]["area_m2"], r["store_id"]))
    exp3_recs = sorted(exp3_recs, key=lambda r: (r["meta"]["area_m2"], r["store_id"]))

    # 1. Exp 1 CSV
    csv1_path = V3_DATA / "results_exp1_200.csv"
    f1 = [
        "store_id", "name", "cohort_group", "cohort", "size_tier", "shape", "area_m2",
        "evaluated_floor", "grid_m", "budget_k", "eval_cells", "cands_face_count", "cands_dual_count",
        "solver", "solver_mode", "highs_mode", "cpsat_status", "kpi_milp_status", "kpi_feasible",
        "skipped_reason", "cams", "weighted_raw", "weighted_pct", "red_pct", "yellow_pct",
        "hand_pct", "head_only_pct", "head_only_pri_pct", "obs_pct", "area_cov_pct",
        "wvcr_pct", "overlap_pct", "min_cam_spacing_m", "ry_pass", "all3_pass",
        "pool_raycast_ms", "solver_only_ms", "end_to_end_ms",
        "highs_ub", "highs_mip_gap_pct", "opt_vs_highs_ub_pct", "opt_vs_highs_primal_pct", "opt_vs_cpsat_pct",
    ]
    with open(csv1_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=f1)
        w.writeheader()
        for rec in exp1_recs:
            m = rec["meta"]
            hev = rec["solvers"].get("highs", {})
            cev = rec["solvers"].get("ortools_cpsat", {})
            for s_name in ALL_EXP1_SOLVERS:
                sev = rec["solvers"].get(s_name)
                if not sev:
                    continue
                w.writerow({
                    "store_id": rec["store_id"],
                    "name": m.get("name", rec["store_id"]),
                    "cohort_group": m["cohort_group"],
                    "cohort": m["cohort"],
                    "size_tier": m["size_tier"],
                    "shape": m["shape"],
                    "area_m2": m["area_m2"],
                    "evaluated_floor": m.get("evaluated_floor", "single"),
                    "grid_m": m["grid_m"],
                    "budget_k": m["budget_k"],
                    "eval_cells": m["eval_cells"],
                    "cands_face_count": m["cands_face_count"],
                    "cands_dual_count": m["cands_dual_count"],
                    "solver": s_name,
                    "solver_mode": sev.get("solver_mode", "standard"),
                    "highs_mode": hev.get("highs_mode", ""),
                    "cpsat_status": cev.get("cpsat_status", ""),
                    "kpi_milp_status": sev.get("kpi_milp_status", ""),
                    "kpi_feasible": sev.get("kpi_feasible", ""),
                    "skipped_reason": sev.get("skipped_reason", ""),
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
                    "wvcr_pct": sev.get("wvcr_pct", ""),
                    "overlap_pct": sev.get("overlap_pct", ""),
                    "min_cam_spacing_m": sev.get("min_cam_spacing_m", ""),
                    "ry_pass": sev.get("ry_pass", False),
                    "all3_pass": sev.get("all3_pass", False),
                    "pool_raycast_ms": sev.get("pool_raycast_ms", ""),
                    "solver_only_ms": sev.get("solver_only_ms", ""),
                    "end_to_end_ms": sev.get("end_to_end_ms", ""),
                    "highs_ub": hev.get("highs_ub", ""),
                    "highs_mip_gap_pct": hev.get("highs_mip_gap_pct", ""),
                    "opt_vs_highs_ub_pct": sev.get("opt_vs_highs_ub_pct", ""),
                    "opt_vs_highs_primal_pct": sev.get("opt_vs_highs_primal_pct", ""),
                    "opt_vs_cpsat_pct": sev.get("opt_vs_cpsat_pct", ""),
                })

    # 2. Exp 2 Min-K CSV
    csv2_path = V3_DATA / "results_exp2_mink_200.csv"
    f2 = [
        "store_id", "name", "cohort_group", "size_tier", "shape", "area_m2", "budget_k", "k_max_cap",
        "face_k_lb", "min_k_face", "feasible_face", "face_weighted_pct", "face_red_pct", "face_yellow_pct",
        "face_hand_pct", "face_head_only_pct", "face_pool_raycast_ms", "face_min_k_search_ms", "face_end_to_end_ms",
        "dual_k_lb", "min_k_dual", "feasible_dual", "dual_weighted_pct", "dual_red_pct", "dual_yellow_pct",
        "dual_hand_pct", "dual_head_only_pct", "dual_pool_raycast_ms", "dual_min_k_search_ms", "dual_end_to_end_ms",
        "delta_k_dual_minus_face", "delta_k_face_vs_budget", "delta_k_dual_vs_budget",
    ]
    with open(csv2_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=f2)
        w.writeheader()
        for r in exp2_recs:
            m = r["meta"]
            fa, du = r["face"], r["dual"]
            w.writerow({
                "store_id": r["store_id"], "name": m.get("name", r["store_id"]),
                "cohort_group": m["cohort_group"], "size_tier": m["size_tier"],
                "shape": m["shape"], "area_m2": m["area_m2"],
                "budget_k": r["budget_k"], "k_max_cap": r["k_max_cap"],
                "face_k_lb": fa["k_lb"], "min_k_face": fa["min_k"], "feasible_face": fa["feasible"],
                "face_weighted_pct": fa["weighted_pct"], "face_red_pct": fa["red_pct"], "face_yellow_pct": fa["yellow_pct"],
                "face_hand_pct": fa["hand_pct"], "face_head_only_pct": fa["head_only_pct"],
                "face_pool_raycast_ms": fa["pool_raycast_ms"], "face_min_k_search_ms": fa["min_k_search_ms"], "face_end_to_end_ms": fa["end_to_end_ms"],
                "dual_k_lb": du["k_lb"], "min_k_dual": du["min_k"], "feasible_dual": du["feasible"],
                "dual_weighted_pct": du["weighted_pct"], "dual_red_pct": du["red_pct"], "dual_yellow_pct": du["yellow_pct"],
                "dual_hand_pct": du["hand_pct"], "dual_head_only_pct": du["head_only_pct"],
                "dual_pool_raycast_ms": du["pool_raycast_ms"], "dual_min_k_search_ms": du["min_k_search_ms"], "dual_end_to_end_ms": du["end_to_end_ms"],
                "delta_k_dual_minus_face": r.get("delta_k_dual_minus_face", ""),
                "delta_k_face_vs_budget": r.get("delta_k_face_vs_budget", ""),
                "delta_k_dual_vs_budget": r.get("delta_k_dual_vs_budget", ""),
            })

    # 3. Exp 3 Anytime CSV
    csv3_path = V3_DATA / "results_exp3_anytime_20.csv"
    f3 = [
        "store_id", "name", "cohort_group", "area_m2", "budget_k", "solver_key",
        "weighted_pct", "red_pct", "yellow_pct", "hand_pct", "ry_pass", "all3_pass",
        "best_bound", "mip_gap_pct", "status", "pool_raycast_ms", "solver_only_ms", "end_to_end_ms",
    ]
    with open(csv3_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=f3)
        w.writeheader()
        for r in exp3_recs:
            m = r["meta"]
            for skey, rev in r["runs"].items():
                w.writerow({
                    "store_id": r["store_id"], "name": m.get("name", r["store_id"]),
                    "cohort_group": m["cohort_group"], "area_m2": m["area_m2"], "budget_k": m["budget_k"],
                    "solver_key": skey,
                    "weighted_pct": rev["weighted_pct"], "red_pct": rev["red_pct"],
                    "yellow_pct": rev["yellow_pct"], "hand_pct": rev["hand_pct"],
                    "ry_pass": rev["ry_pass"], "all3_pass": rev["all3_pass"],
                    "best_bound": rev.get("best_bound", ""), "mip_gap_pct": rev.get("mip_gap_pct", ""),
                    "status": rev.get("status", ""),
                    "pool_raycast_ms": rev["pool_raycast_ms"],
                    "solver_only_ms": rev["solver_only_ms"],
                    "end_to_end_ms": rev["end_to_end_ms"],
                })

    # 4. Stratified Groups & Subsets
    groups: dict[str, list[dict[str, Any]]] = {
        "all_200": exp1_recs,
        "tier_small": [r for r in exp1_recs if r["meta"]["size_tier"] == "small"],
        "tier_medium": [r for r in exp1_recs if r["meta"]["size_tier"] == "medium"],
        "preset": [r for r in exp1_recs if r["meta"]["cohort_group"] == "preset"],
        "unseen": [r for r in exp1_recs if r["meta"]["cohort_group"] == "unseen"],
        "perturbation": [r for r in exp1_recs if r["meta"]["cohort_group"] == "perturbation"],
        "papers_110": [r for r in exp1_recs if r["meta"].get("run_papers", False)],
        "highs_exact_milp": [r for r in exp1_recs if r["solvers"].get("highs", {}).get("highs_mode") == "exact_milp"],
        "highs_exact_zero_gap": [
            r for r in exp1_recs
            if r["solvers"].get("highs", {}).get("highs_mode") == "exact_milp"
            and float(r["solvers"]["highs"].get("highs_mip_gap_pct", 99.0)) <= 1e-6
        ],
        "highs_lp_fallback": [r for r in exp1_recs if "lp_" in str(r["solvers"].get("highs", {}).get("highs_mode", ""))],
    }
    summary_groups = {gk: _summarize_exp1_group(grecs) for gk, grecs in groups.items()}

    # 5. Pairwise Statistical Tests + Holm + McNemar
    tests: list[dict[str, Any]] = []

    def add_pair_test(label: str, subset_recs: list[dict[str, Any]], sa: str, sb: str, metric: str, pass_key: str | None = None):
        valid = [
            r for r in subset_recs
            if sa in r["solvers"] and sb in r["solvers"]
            and not r["solvers"][sa].get("skipped_reason")
            and not r["solvers"][sb].get("skipped_reason")
            and r["solvers"][sa].get(metric) is not None
            and r["solvers"][sb].get(metric) is not None
        ]
        a_arr = np.array([float(r["solvers"][sa][metric]) for r in valid], dtype=np.float64)
        b_arr = np.array([float(r["solvers"][sb][metric]) for r in valid], dtype=np.float64)
        w = _paired_wilcoxon(a_arr, b_arr)
        entry = {
            "comparison": label, "solver_a": sa, "solver_b": sb, "metric": metric, **w,
            "a_mean": round(float(np.mean(a_arr)), 2) if len(a_arr) else None,
            "b_mean": round(float(np.mean(b_arr)), 2) if len(b_arr) else None,
        }
        if pass_key:
            entry["mcnemar"] = _mcnemar(
                np.array([bool(r["solvers"][sa][pass_key]) for r in valid]),
                np.array([bool(r["solvers"][sb][pass_key]) for r in valid]),
            )
        tests.append(entry)

    add_pair_test("kpi_hybrid (Face) vs Greedy [DORI %, N=200]", exp1_recs, "kpi_hybrid_face", "greedy", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs Manual 4-Corners [DORI %, N=200]", exp1_recs, "kpi_hybrid_face", "manual_corners", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs Greedy [Red ID %, N=200]", exp1_recs, "kpi_hybrid_face", "greedy", "red_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs HiGHS [DORI %, N=200]", exp1_recs, "kpi_hybrid_face", "highs", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs HiGHS [Red ID %, N=200]", exp1_recs, "kpi_hybrid_face", "highs", "red_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs OR-Tools CP-SAT [DORI %, N=200]", exp1_recs, "kpi_hybrid_face", "ortools_cpsat", "weighted_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Face) vs OR-Tools CP-SAT [Red ID %, N=200]", exp1_recs, "kpi_hybrid_face", "ortools_cpsat", "red_pct", "ry_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs Face [Hand 1.0m %, N=200]", exp1_recs, "kpi_hybrid_dual", "kpi_hybrid_face", "hand_pct", "all3_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs HiGHS [Hand 1.0m %, N=200]", exp1_recs, "kpi_hybrid_dual", "highs", "hand_pct", "all3_pass")
    add_pair_test("kpi_hybrid (Dual-Height) vs Face [Head-Only %, N=200]", exp1_recs, "kpi_hybrid_dual", "kpi_hybrid_face", "head_only_pct", "all3_pass")
    for p_solver in PAPER_SOLVERS:
        add_pair_test(f"kpi_hybrid (Face) vs {p_solver} [DORI %, n<=110]", groups["papers_110"], "kpi_hybrid_face", p_solver, "weighted_pct", "ry_pass")
        add_pair_test(f"kpi_hybrid (Face) vs {p_solver} [Red ID %, n<=110]", groups["papers_110"], "kpi_hybrid_face", p_solver, "red_pct", "ry_pass")

    for t, ph in zip(tests, _holm_adjust([x["p_raw"] for x in tests])):
        t["p_holm"] = ph
        t["p_raw_sci"] = f"{t['p_raw']:.3e}"
        t["p_holm_sci"] = f"{ph:.3e}"

    # 6. TOST & Dedicated 0% MIP-Gap Subset Tradeoff Analysis
    zg_recs = groups["highs_exact_zero_gap"]
    zg_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_highs_ub_pct"]) - 100.0
        for r in zg_recs
        if r["solvers"]["kpi_hybrid_face"].get("opt_vs_highs_ub_pct") is not None
    ], dtype=np.float64)
    allmilp_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_highs_primal_pct"]) - 100.0
        for r in groups["highs_exact_milp"]
        if r["solvers"]["kpi_hybrid_face"].get("opt_vs_highs_primal_pct") is not None
    ], dtype=np.float64)
    cp_opt_recs = [
        r for r in exp1_recs
        if r["solvers"]["ortools_cpsat"].get("cpsat_status") == "OPTIMAL"
        and r["solvers"]["kpi_hybrid_face"].get("opt_vs_cpsat_pct") is not None
    ]
    cp_opt_diff = np.array([
        float(r["solvers"]["kpi_hybrid_face"]["opt_vs_cpsat_pct"]) - 100.0 for r in cp_opt_recs
    ], dtype=np.float64)

    tost_tests = {
        "kpi_hybrid_face_vs_highs_zero_gap_pm1pct": _tost_equiv(zg_diff, margin=1.0),
        "kpi_hybrid_face_vs_highs_exact_primal_pm1pct": _tost_equiv(allmilp_diff, margin=1.0),
        "kpi_hybrid_face_vs_ortools_optimal_pm1pct": _tost_equiv(cp_opt_diff, margin=1.0),
    }

    zero_gap_tradeoff = {
        **tost_tests["kpi_hybrid_face_vs_highs_zero_gap_pm1pct"],
        "solvers": summary_groups["highs_exact_zero_gap"]["solvers"] if zg_recs else {},
    }

    # 7. Hard-Constrained HiGHS Ablation Summary (30 Presets)
    kpic_recs = [r for r in groups["preset"] if "highs_kpi_constrained" in r["solvers"]]
    kpic_summary = {
        "n_presets": len(kpic_recs),
        "n_feasible": sum(1 for r in kpic_recs if r["solvers"]["highs_kpi_constrained"].get("kpi_feasible")),
        "n_infeasible": sum(1 for r in kpic_recs if not r["solvers"]["highs_kpi_constrained"].get("kpi_feasible")),
        "details": [
            {
                "filename": r["meta"].get("filename"),
                "area_m2": r["meta"]["area_m2"],
                "budget_k": r["meta"]["budget_k"],
                "status": r["solvers"]["highs_kpi_constrained"]["kpi_milp_status"],
                "feasible": r["solvers"]["highs_kpi_constrained"]["kpi_feasible"],
                "kpic_weighted_pct": r["solvers"]["highs_kpi_constrained"]["weighted_pct"] if r["solvers"]["highs_kpi_constrained"]["kpi_feasible"] else None,
                "kpic_red_pct": r["solvers"]["highs_kpi_constrained"]["red_pct"] if r["solvers"]["highs_kpi_constrained"]["kpi_feasible"] else None,
                "face_weighted_pct": r["solvers"]["kpi_hybrid_face"]["weighted_pct"],
                "face_ry_pass": r["solvers"]["kpi_hybrid_face"]["ry_pass"],
                "kpic_solver_ms": r["solvers"]["highs_kpi_constrained"]["solver_only_ms"],
            }
            for r in kpic_recs
        ],
    }

    # 8. Exp 2 Min-K Stratified Summary
    exp2_summary = {
        "all_200": _summarize_exp2_subset(exp2_recs),
        "tier_small": _summarize_exp2_subset([r for r in exp2_recs if r["meta"]["size_tier"] == "small"]),
        "tier_medium": _summarize_exp2_subset([r for r in exp2_recs if r["meta"]["size_tier"] == "medium"]),
        "preset": _summarize_exp2_subset([r for r in exp2_recs if r["meta"]["cohort_group"] == "preset"]),
        "unseen": _summarize_exp2_subset([r for r in exp2_recs if r["meta"]["cohort_group"] == "unseen"]),
        "perturbation": _summarize_exp2_subset([r for r in exp2_recs if r["meta"]["cohort_group"] == "perturbation"]),
    }

    # 9. Exp 3 Anytime Summary
    exp3_summary = _summarize_exp3(exp3_recs)

    # 10. Per-30-Preset Combined Details
    exp2_by_id = {r["store_id"]: r for r in exp2_recs}
    preset_details = []
    for r in groups["preset"]:
        sid = r["store_id"]
        preset_details.append({
            "store_id": sid,
            "filename": r["meta"].get("filename"),
            "name": r["meta"].get("name"),
            "area_m2": r["meta"]["area_m2"],
            "floor_count": r["meta"].get("floor_count", 1),
            "evaluated_floor": r["meta"].get("evaluated_floor", "single"),
            "budget_k": r["meta"]["budget_k"],
            "highs_mode": r["solvers"]["highs"].get("highs_mode"),
            "highs_mip_gap_pct": r["solvers"]["highs"].get("highs_mip_gap_pct"),
            "cpsat_status": r["solvers"]["ortools_cpsat"].get("cpsat_status"),
            "kpi_hybrid_face": r["solvers"]["kpi_hybrid_face"],
            "kpi_hybrid_dual": r["solvers"]["kpi_hybrid_dual"],
            "greedy": r["solvers"]["greedy"],
            "manual_corners": r["solvers"]["manual_corners"],
            "highs": r["solvers"]["highs"],
            "highs_kpi_constrained": r["solvers"].get("highs_kpi_constrained"),
            "ortools_cpsat": r["solvers"]["ortools_cpsat"],
            "min_k": exp2_by_id.get(sid),
        })

    summary = {
        "paper_scope": manifest["paper_scope"],
        "total_stores": len(exp1_recs),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "groups": summary_groups,
        "paired_tests": tests,
        "tost_tests": tost_tests,
        "zero_gap_tradeoff": zero_gap_tradeoff,
        "highs_kpi_constrained_30presets": kpic_summary,
        "exp2_min_k": exp2_summary,
        "exp3_anytime": exp3_summary,
        "preset_30_details": preset_details,
    }
    (V3_DATA / "summary_stats.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


# ---------------------------------------------------------------------------
# Smoke Test & Main Parallel Loop
# ---------------------------------------------------------------------------
def _run_smoke_test(all_stores: list[dict[str, Any]], manifest: dict[str, Any], workers: int) -> None:
    smoke_ids = manifest["smoke_store_ids"]
    smoke_items = [next(s for s in all_stores if s["meta"]["store_id"] == sid) for sid in smoke_ids]
    print(f"=== SMOKE TEST (6 REPRESENTATIVE STORES, workers={workers}) ===", flush=True)
    t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=min(workers, len(smoke_items))) as ex:
        futs = [ex.submit(_worker_run_store_v3, item, True, True, item["meta"]["run_exp3_anytime"], True) for item in smoke_items]
        for fut in as_completed(futs):
            results.append(fut.result())
    smoke_wall_s = time.perf_counter() - t0
    results.sort(key=lambda r: float(r["exp1"]["meta"]["area_m2"]))

    print(
        f"{'Preset':34s} | {'Area':>5s} | {'Face Pool/Solve/E2E (ms)':>25s} | {'Dual Pool/Solve/E2E (ms)':>25s} | {'D/F':>4s} | {'Face%UB':>7s} | {'KPIC':>10s} | {'MinK F/D':>8s}",
        flush=True,
    )
    print("-" * 138, flush=True)
    for res in results:
        e1 = res["exp1"]
        e2 = res["exp2"]
        m = e1["meta"]
        sv = e1["solvers"]
        hf, hd = sv["kpi_hybrid_face"], sv["kpi_hybrid_dual"]
        hi = sv["highs"]
        kpic = sv.get("highs_kpi_constrained", {})
        ratio = hd["end_to_end_ms"] / max(0.1, hf["end_to_end_ms"])
        f_str = f"{hf['pool_raycast_ms']:>6.1f}/{hf['solver_only_ms']:>6.1f}/{hf['end_to_end_ms']:>7.1f}"
        d_str = f"{hd['pool_raycast_ms']:>6.1f}/{hd['solver_only_ms']:>6.1f}/{hd['end_to_end_ms']:>7.1f}"
        mk_str = f"{e2['face']['min_k']}/{e2['dual']['min_k']}"
        print(
            f"{m.get('filename', res['store_id'])[:34]:34s} | {m['area_m2']:5.1f} | {f_str:>25s} | {d_str:>25s} | {ratio:3.1f}x | "
            f"{hf['opt_vs_highs_ub_pct']:6.2f}% | {kpic.get('kpi_milp_status','?')[:10]:10s} | {mk_str:>8s} (Hi={hi['highs_mode'][:6]}, gap={hi['highs_mip_gap_pct']}%)",
            flush=True,
        )
        for fsolver in FACE_POOL_SOLVERS:
            ub_pct = sv[fsolver]["opt_vs_highs_ub_pct"]
            assert ub_pct is not None and ub_pct <= 100.01, f"UB violation on {res['store_id']} {fsolver}: {ub_pct}%"

    # Estimate full 200-store runtime conservatively:
    # Mean small & medium worker time from smoke stores (extrapolated to 146 Small + 54 Medium + 20 Exp3)
    sm_times = [r["worker_elapsed_s"] for r in results if r["exp1"]["meta"]["size_tier"] == "small"]
    md_times = [r["worker_elapsed_s"] for r in results if r["exp1"]["meta"]["size_tier"] == "medium"]
    mean_sm = float(np.mean(sm_times)) if sm_times else 3.0
    mean_md = float(np.mean(md_times)) if md_times else 15.0
    exp3_extra_s = 20.0 * 110.0  # worst-case sequential seconds across 20 Exp3 stores (8+30+60+15+60 cap) / actual ~60-90s
    est_cpu_s = 146.0 * mean_sm + 54.0 * mean_md + exp3_extra_s
    est_wall_min = est_cpu_s / max(1, workers) / 60.0
    print(
        f"Smoke test PASSED in {smoke_wall_s:.2f}s! All Face-pool solvers <= 100.00% HiGHS UB. "
        f"Estimated full 7-worker wall-clock (worst-case upper bound): ~{est_wall_min:.1f} min.",
        flush=True,
    )
    (V3_DATA / "smoke_report.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["store_id"]] = rec
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--stats-only", action="store_true")
    args = parser.parse_args()

    manifest = json.loads((V3_DATA / "dataset_manifest_v3.json").read_text(encoding="utf-8"))
    all_stores = json.loads((V3_DATA / "layouts_v3_200.json").read_text(encoding="utf-8"))

    p1 = V3_DATA / "exp1_fixed_k.jsonl"
    p2 = V3_DATA / "exp2_min_k.jsonl"
    p3 = V3_DATA / "exp3_anytime.jsonl"

    if args.stats_only:
        e1 = list(_load_jsonl(p1).values())
        e2 = list(_load_jsonl(p2).values())
        e3 = list(_load_jsonl(p3).values())
        summary = compute_and_save_all_outputs(e1, e2, e3, manifest)
        print(f"Recomputed summary stats: Exp1={len(e1)}, Exp2={len(e2)}, Exp3={len(e3)}", flush=True)
        return

    if args.smoke:
        _run_smoke_test(all_stores, manifest, args.workers)
        return

    d1 = _load_jsonl(p1)
    d2 = _load_jsonl(p2)
    d3 = _load_jsonl(p3)
    print(f"Resuming Paper v3: Exp1={len(d1)}/200, Exp2={len(d2)}/200, Exp3={len(d3)}/20", flush=True)

    tasks: list[tuple[dict[str, Any], bool, bool, bool]] = []
    for item in all_stores:
        sid = item["meta"]["store_id"]
        need1 = sid not in d1
        need2 = sid not in d2
        need3 = bool(item["meta"].get("run_exp3_anytime", False)) and (sid not in d3)
        if need1 or need2 or need3:
            tasks.append((item, need1, need2, need3))

    # Schedule largest / Exp3 stores first so 7 workers never end on a slow tail
    tasks.sort(key=lambda t: (not t[3], -float(t[0]["meta"]["area_m2"])))
    t0 = time.perf_counter()

    if tasks:
        with ProcessPoolExecutor(max_workers=args.workers) as ex, \
                open(p1, "a", encoding="utf-8") as f1, \
                open(p2, "a", encoding="utf-8") as f2, \
                open(p3, "a", encoding="utf-8") as f3:
            fut_map = {
                ex.submit(_worker_run_store_v3, item, n1, n2, n3, False): item["meta"]["store_id"]
                for item, n1, n2, n3 in tasks
            }
            done_cnt = 0
            for fut in as_completed(fut_map):
                res = fut.result()
                sid = res["store_id"]
                if res["exp1"] is not None:
                    f1.write(json.dumps(res["exp1"], ensure_ascii=False) + "\n")
                    f1.flush()
                    d1[sid] = res["exp1"]
                if res["exp2"] is not None:
                    f2.write(json.dumps(res["exp2"], ensure_ascii=False) + "\n")
                    f2.flush()
                    d2[sid] = res["exp2"]
                if res["exp3"] is not None:
                    f3.write(json.dumps(res["exp3"], ensure_ascii=False) + "\n")
                    f3.flush()
                    d3[sid] = res["exp3"]
                done_cnt += 1
                if done_cnt % 10 == 0 or done_cnt == len(tasks):
                    el_m = (time.perf_counter() - t0) / 60.0
                    print(
                        f"[{done_cnt}/{len(tasks)}] {sid} ({res['worker_elapsed_s']:.1f}s) | Exp1={len(d1)}/200 Exp2={len(d2)}/200 Exp3={len(d3)}/20 | elapsed={el_m:.2f}m",
                        flush=True,
                    )

    summary = compute_and_save_all_outputs(list(d1.values()), list(d2.values()), list(d3.values()), manifest)
    print(f"DONE! Paper v3 completed Exp1={len(d1)}, Exp2={len(d2)}, Exp3={len(d3)} in {(time.perf_counter()-t0)/60.0:.2f} min.", flush=True)


if __name__ == "__main__":
    main()
