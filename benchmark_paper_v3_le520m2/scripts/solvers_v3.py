"""Fair-timed, non-sectored Paper v3 (<= 520 m2) benchmark solvers & Exp 1/2/3 engines.

Guarantees:
  1. Zero modifications to backend/, frontend/, or benchmark_2026-12-03/.
  2. Strict 3-column timing on every solver:
       pool_raycast_ms, solver_only_ms, end_to_end_ms (= pool_raycast_ms + solver_only_ms).
  3. Identical unstrided Face candidate pool (cands_face, ppm_face) shared across
     kpi_hybrid_face, greedy, highs, highs_kpi_constrained, and ortools_cpsat,
     guaranteeing weighted_raw <= highs_ub (opt_vs_highs_ub_pct <= 100.00%).
  4. Non-sectored mode strictly enforced ("solver_mode": "standard") across all 200 stores.
"""
from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import numpy as np
import scipy.sparse as sp
from ortools.sat.python import cp_model
from scipy.optimize import Bounds, LinearConstraint, milp

ROOT = Path(__file__).resolve().parents[2]
OLD_BENCH_SCRIPTS = ROOT / "benchmark_2026-12-03" / "scripts"
PAPER_SCRIPTS = ROOT / "paper_evaluation_2026-11-26" / "scripts"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(OLD_BENCH_SCRIPTS))
sys.path.insert(0, str(PAPER_SCRIPTS))
venv_pkgs = ROOT / "backend" / ".venv" / "Lib" / "site-packages"
if venv_pkgs.is_dir() and str(venv_pkgs) not in sys.path:
    sys.path.append(str(venv_pkgs))

from backend.footprint import point_in_floor  # noqa: E402
from backend.greedy_optimizer import (  # noqa: E402
    DET_PPM,
    DUAL_HEIGHT_SCORING,
    ID_PPM,
    OBS_PPM,
    REC_PPM,
    _distance_to_obstacle,
)
from backend.main import LayoutData, _wall_anchors  # noqa: E402
from benchmark_solvers import (  # noqa: E402
    DELTA_F,
    DORI_TIERS,
    _build_dori_milp_matrices,
    _paper_anchor_pool,
    _solve_opticam_vec,
    build_candidate_pool,
    build_store_context,
    compute_ppm_chunked,
    evaluate_cameras,
)
from opticam_fast import compute_vis2d_matrix, compute_wang_q_matrix, dori_factor_vec  # noqa: E402
from paper_algorithms import _solve_wang_socp  # noqa: E402


# ---------------------------------------------------------------------------
# Unified Evaluation + Spacing Metric
# ---------------------------------------------------------------------------
def evaluate_cameras_v3(cameras: list[dict[str, Any]], ctx: dict[str, Any]) -> dict[str, Any]:
    """Canonical 3D Face (1.6 m) + Hand (1.0 m) evaluator with minimum inter-camera spacing."""
    ev = evaluate_cameras(cameras, ctx)
    if len(cameras) >= 2:
        min_sp = min(
            math.hypot(float(cameras[i]["x"]) - float(cameras[j]["x"]), float(cameras[i]["y"]) - float(cameras[j]["y"]))
            for i in range(len(cameras))
            for j in range(i + 1, len(cameras))
        )
        ev["min_cam_spacing_m"] = round(min_sp, 3)
    else:
        ev["min_cam_spacing_m"] = None
    return ev


def _attach_timing(ev: dict[str, Any], pool_ms: float, solve_ms: float, solver_mode: str = "standard") -> dict[str, Any]:
    pool_r = round(float(pool_ms), 2)
    solve_r = round(float(solve_ms), 2)
    ev["pool_raycast_ms"] = pool_r
    ev["solver_only_ms"] = solve_r
    ev["end_to_end_ms"] = round(pool_r + solve_r, 2)
    ev["runtime_ms"] = ev["solver_only_ms"]  # backward compat field; explicit cols are used everywhere
    ev["solver_mode"] = solver_mode
    return ev


# ---------------------------------------------------------------------------
# Independent Clean-Cache Raycast Builders (Fair Cold-Start Timing)
# ---------------------------------------------------------------------------
def build_face_cache(ctx: dict[str, Any], k: int) -> tuple[list[dict[str, Any]], np.ndarray, float]:
    """Build standard Face (1.6 m) candidate pool + PPM matrix, measuring exact pool_raycast_ms."""
    t0 = time.perf_counter()
    cands_raw = build_candidate_pool(ctx, k, dual_height=False, max_pairs=1_800_000, max_cands_hard=2000)
    pf_raw = compute_ppm_chunked(cands_raw, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.6, ctx["layout"].floorPolygon)
    keep = np.any(pf_raw >= DET_PPM, axis=1)
    if not np.any(keep):
        keep = np.any(pf_raw > 0, axis=1)
    cands_face = [c for c, ok in zip(cands_raw, keep) if ok]
    ppm_face = pf_raw[keep]
    pool_ms = (time.perf_counter() - t0) * 1000.0
    return cands_face, ppm_face, pool_ms


def build_dual_cache(ctx: dict[str, Any], k: int) -> tuple[list[dict[str, Any]], np.ndarray, np.ndarray, float]:
    """Build Dual-Height (1.6 m + 1.0 m) candidate pool + PPM matrices completely independently."""
    t0 = time.perf_counter()
    cands_raw = build_candidate_pool(ctx, k, dual_height=True, max_pairs=1_800_000, max_cands_hard=2000)
    pf_raw = compute_ppm_chunked(cands_raw, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.6, ctx["layout"].floorPolygon)
    keep = np.any(pf_raw >= DET_PPM, axis=1)
    if not np.any(keep):
        keep = np.any(pf_raw > 0, axis=1)
    cands_dual = [c for c, ok in zip(cands_raw, keep) if ok]
    ppm_face_d = pf_raw[keep]
    ppm_hand_d = compute_ppm_chunked(cands_dual, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.0, ctx["layout"].floorPolygon)
    pool_ms = (time.perf_counter() - t0) * 1000.0
    return cands_dual, ppm_face_d, ppm_hand_d, pool_ms


# ---------------------------------------------------------------------------
# OptiCam & Heuristic Baselines (Exp 1)
# ---------------------------------------------------------------------------
def run_opticam_on_cache(
    ctx: dict[str, Any],
    cands: list[dict[str, Any]],
    ppm_face: np.ndarray,
    ppm_hand: np.ndarray | None,
    pool_ms: float,
    k: int,
    algorithm: str,
    dual_height: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t0 = time.perf_counter()
    cams = _solve_opticam_vec(
        cands,
        ppm_face,
        ppm_hand,
        ctx["xs"],
        ctx["ys"],
        ctx["ws"],
        k,
        algorithm=algorithm,
        dual_height=dual_height,
    )
    solve_ms = (time.perf_counter() - t0) * 1000.0
    ev = evaluate_cameras_v3(cams, ctx)
    _attach_timing(ev, pool_ms, solve_ms, solver_mode="standard")
    return cams, ev


def run_manual_corners_v3(ctx: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t0 = time.perf_counter()
    layout: LayoutData = ctx["layout"]
    prof = dict(ctx["profile"])
    W, H = layout.widthM, layout.heightM
    wall_h = min(float(prof.get("height", 2.4)), max(1.8, layout.ceilingHeight - 0.3))
    tilt = float(prof.get("tilt", 20.0))
    margin = 0.25
    raw_corners = [
        (margin, margin, 45.0),
        (max(margin, W - margin), margin, 135.0),
        (margin, max(margin, H - margin), 315.0),
        (max(margin, W - margin), max(margin, H - margin), 225.0),
    ]
    poly = layout.floorPolygon
    if poly:
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        anchors = _wall_anchors(W, H, max(layout.gridM, 0.5), poly) or [(x, y) for x, y, _ in raw_corners]
        cams = []
        for idx, (x0, y0, _) in enumerate(raw_corners):
            ax, ay = min(anchors, key=lambda p: (p[0] - x0) ** 2 + (p[1] - y0) ** 2)
            pan = (math.degrees(math.atan2(cy - ay, cx - ax)) + 360.0) % 360.0
            cams.append(
                {**prof, "id": f"MAN-{idx + 1:02d}", "x": float(ax), "y": float(ay), "pan": pan, "tilt": tilt, "height": wall_h, "mount": "wall"}
            )
    else:
        cams = [
            {**prof, "id": f"MAN-{idx + 1:02d}", "x": float(x0), "y": float(y0), "pan": float(pan), "tilt": tilt, "height": wall_h, "mount": "wall"}
            for idx, (x0, y0, pan) in enumerate(raw_corners)
        ]
    solve_ms = (time.perf_counter() - t0) * 1000.0
    ev = evaluate_cameras_v3(cams, ctx)
    _attach_timing(ev, 0.0, solve_ms, solver_mode="standard")
    return cams, ev


# ---------------------------------------------------------------------------
# HiGHS Exact 0-1 MILP (Unstrided Same Candidate Pool) + KPI-Constrained Ablation
# ---------------------------------------------------------------------------
def _round_lp_primal_exact(
    cands: list[dict[str, Any]],
    ppm_sub: np.ndarray,
    ws: np.ndarray,
    x_frac: np.ndarray,
    k: int,
) -> list[dict[str, Any]]:
    n_cands, m_cells = ppm_sub.shape
    order = np.argsort(-x_frac)
    support_pool = [int(i) for i in order[: min(n_cands, max(k * 4, 80))] if x_frac[i] > 1e-4]
    if len(support_pool) < k:
        support_pool = [int(i) for i in order[: min(n_cands, k)]]
    sel_local: list[int] = []
    base_f = np.zeros(m_cells, dtype=np.float64)
    f_sub = dori_factor_vec(ppm_sub[support_pool])
    used = set()
    for _ in range(min(k, len(support_pool))):
        gains = np.maximum(0.0, f_sub - base_f[None, :]) @ ws
        best_pos, best_g = -1, -1.0
        for pos, gi in enumerate(support_pool):
            if gi in used:
                continue
            sc = float(gains[pos]) * (0.85 + 0.15 * float(x_frac[gi]))
            if sc > best_g:
                best_g, best_pos = sc, pos
        if best_pos < 0:
            break
        chosen = support_pool[best_pos]
        used.add(chosen)
        sel_local.append(chosen)
        base_f = np.maximum(base_f, f_sub[best_pos])
    return [cands[i] for i in sel_local]


def run_highs_v3(
    ctx: dict[str, Any],
    cands_face: list[dict[str, Any]],
    ppm_face: np.ndarray,
    pool_ms: float,
    k: int,
    time_limit_s: float = 15.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run Exact 0-1 MILP on ALL stores <= 520 m2 using IDENTICAL unstrided cands_face & ppm_face."""
    t0 = time.perf_counter()
    ws = ctx["ws"]
    area = float(ctx["meta"]["area_m2"])
    n_cands, m_cells = ppm_face.shape
    if n_cands == 0 or m_cells == 0:
        ev = evaluate_cameras_v3([], ctx)
        ev.update({"highs_mode": "empty", "highs_ub": 0.0, "highs_mip_gap_pct": 0.0, "highs_status": 0})
        _attach_timing(ev, pool_ms, (time.perf_counter() - t0) * 1000.0)
        return [], ev

    c_obj, lb, ub, A, row_lb, row_ub, _, _ = _build_dori_milp_matrices(ppm_face, ws, k)
    integrality = np.concatenate([np.ones(n_cands), np.zeros(4 * m_cells)])

    res = milp(
        c=c_obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, row_lb, row_ub),
        options={"time_limit": float(time_limit_s), "mip_rel_gap": 0.0, "presolve": True},
    )

    if res.x is not None and np.any(res.x[:n_cands] > 0.5):
        solve_ms = (time.perf_counter() - t0) * 1000.0
        sel_idx = [int(i) for i in np.where(res.x[:n_cands] > 0.5)[0]]
        sel_cams = [cands_face[i] for i in sel_idx]
        ev = evaluate_cameras_v3(sel_cams, ctx)
        db = getattr(res, "mip_dual_bound", None)
        ub_val = max(float(ev["weighted_raw"]), float(-db) + k * 1e-6) if (db is not None and math.isfinite(float(db))) else float(ev["weighted_raw"])
        raw_gap = getattr(res, "mip_gap", None)
        if raw_gap is not None and math.isfinite(float(raw_gap)):
            gap_pct = round(max(0.0, float(raw_gap) * 100.0), 4)
        else:
            gap_pct = round(max(0.0, (ub_val - float(ev["weighted_raw"])) / max(1e-9, ub_val) * 100.0), 4)
        ev.update({
            "highs_mode": "exact_milp",
            "highs_ub": round(ub_val, 4),
            "highs_mip_gap_pct": gap_pct,
            "highs_status": int(res.status),
        })
        _attach_timing(ev, pool_ms, solve_ms)
        return sel_cams, ev

    # LP Relaxation fallback ONLY if Exact MILP returned no integer incumbent before time limit
    res_lp = milp(
        c=c_obj,
        integrality=np.zeros(len(c_obj)),
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, row_lb, row_ub),
        options={"time_limit": max(20.0, float(time_limit_s)), "presolve": True},
    )
    solve_ms = (time.perf_counter() - t0) * 1000.0
    if res_lp.x is not None and res_lp.fun is not None:
        lp_ub = max(0.0, float(-res_lp.fun) + k * 1e-6)
        sel_cams = _round_lp_primal_exact(cands_face, ppm_face, ws, res_lp.x[:n_cands], k)
    else:
        lp_ub = float("nan")
        sel_cams = []

    ev = evaluate_cameras_v3(sel_cams, ctx)
    if not math.isfinite(lp_ub) or lp_ub < ev["weighted_raw"]:
        lp_ub = float(ev["weighted_raw"])
    ev["highs_mode"] = "lp_fallback"
    ev["highs_ub"] = round(lp_ub, 4)
    ev["highs_mip_gap_pct"] = round(max(0.0, (lp_ub - float(ev["weighted_raw"])) / max(1e-9, lp_ub) * 100.0), 4)
    ev["highs_status"] = int(res_lp.status)
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


def run_highs_kpi_constrained(
    ctx: dict[str, Any],
    cands_face: list[dict[str, Any]],
    ppm_face: np.ndarray,
    pool_ms: float,
    k: int,
    time_limit_s: float = 15.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ablation: Exact DORI MILP with hard linear KPI constraints Red >= 95% & Yellow >= 80%."""
    t0 = time.perf_counter()
    ws = ctx["ws"]
    n_cands, m_cells = ppm_face.shape
    if n_cands == 0 or m_cells == 0:
        ev = evaluate_cameras_v3([], ctx)
        ev.update({"kpi_milp_status": "EMPTY", "kpi_feasible": False, "highs_ub": 0.0, "highs_mip_gap_pct": 0.0})
        _attach_timing(ev, pool_ms, (time.perf_counter() - t0) * 1000.0)
        return [], ev

    c_obj, lb, ub, A_base, row_lb_base, row_ub_base, _, _ = _build_dori_milp_matrices(ppm_face, ws, k)
    extra_rows = []
    extra_lb = []
    extra_ub = []

    red_idx = np.flatnonzero(ws >= 4.0)
    yel_idx = np.flatnonzero((ws >= 2.0) & (ws < 4.0))
    n_vars = n_cands + 4 * m_cells

    if red_idx.size > 0:
        req_red = math.ceil(0.95 * int(red_idx.size) - 1e-9)
        r_cols = (n_cands + 3 * m_cells + red_idx).astype(np.int32)
        extra_rows.append(
            sp.csc_matrix((np.ones(red_idx.size), (np.zeros(red_idx.size, dtype=np.int32), r_cols)), shape=(1, n_vars))
        )
        extra_lb.append(float(req_red))
        extra_ub.append(float(red_idx.size))

    if yel_idx.size > 0:
        req_yel = math.ceil(0.80 * int(yel_idx.size) - 1e-9)
        y_cols = (n_cands + 2 * m_cells + yel_idx).astype(np.int32)
        extra_rows.append(
            sp.csc_matrix((np.ones(yel_idx.size), (np.zeros(yel_idx.size, dtype=np.int32), y_cols)), shape=(1, n_vars))
        )
        extra_lb.append(float(req_yel))
        extra_ub.append(float(yel_idx.size))

    if extra_rows:
        A_full = sp.vstack([A_base] + extra_rows, format="csc")
        row_lb = np.concatenate([row_lb_base, np.array(extra_lb, dtype=np.float64)])
        row_ub = np.concatenate([row_ub_base, np.array(extra_ub, dtype=np.float64)])
    else:
        A_full, row_lb, row_ub = A_base, row_lb_base, row_ub_base

    integrality = np.concatenate([np.ones(n_cands), np.zeros(4 * m_cells)])
    res = milp(
        c=c_obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A_full, row_lb, row_ub),
        options={"time_limit": float(time_limit_s), "mip_rel_gap": 1e-4, "presolve": True},
    )
    solve_ms = (time.perf_counter() - t0) * 1000.0

    has_inc = res.x is not None and bool(np.any(res.x[:n_cands] > 0.5))
    if has_inc:
        sel_cams = [cands_face[int(i)] for i in np.where(res.x[:n_cands] > 0.5)[0]]
        ev = evaluate_cameras_v3(sel_cams, ctx)
        status_str = "OPTIMAL" if int(res.status) == 0 else "FEASIBLE_TIME_LIMIT"
        db = getattr(res, "mip_dual_bound", None)
        ub_val = max(float(ev["weighted_raw"]), float(-db) + k * 1e-6) if (db is not None and math.isfinite(float(db))) else float(ev["weighted_raw"])
        raw_gap = getattr(res, "mip_gap", None)
        gap_pct = round(max(0.0, float(raw_gap) * 100.0), 4) if (raw_gap is not None and math.isfinite(float(raw_gap))) else 0.0
    else:
        sel_cams = []
        ev = evaluate_cameras_v3([], ctx)
        status_str = "INFEASIBLE" if int(res.status) == 2 else f"NO_INCUMBENT_st{int(res.status)}"
        ub_val = None
        gap_pct = None

    ev.update({
        "kpi_milp_status": status_str,
        "kpi_feasible": bool(has_inc),
        "highs_mode": "kpi_constrained_milp",
        "highs_ub": round(ub_val, 4) if ub_val is not None else None,
        "highs_mip_gap_pct": gap_pct,
        "highs_status": int(res.status),
    })
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


# ---------------------------------------------------------------------------
# Google OR-Tools CP-SAT Solver (Identical Unstrided cands_face / ppm_face)
# ---------------------------------------------------------------------------
def run_ortools_cpsat_v3(
    ctx: dict[str, Any],
    cands_face: list[dict[str, Any]],
    ppm_face: np.ndarray,
    pool_ms: float,
    k: int,
    time_limit_s: float = 8.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t0 = time.perf_counter()
    ws = ctx["ws"]
    n_cands, m_cells = ppm_face.shape
    if n_cands == 0 or m_cells == 0:
        ev = evaluate_cameras_v3([], ctx)
        ev.update({"cpsat_status": "EMPTY", "cpsat_ub": 0.0, "cpsat_mip_gap_pct": 0.0})
        _attach_timing(ev, pool_ms, (time.perf_counter() - t0) * 1000.0)
        return [], ev

    model = cp_model.CpModel()
    x_vars = [model.NewBoolVar(f"x{i}") for i in range(n_cands)]
    model.Add(sum(x_vars) <= int(k))

    scale = 100
    obj_terms = []
    for m_idx, t_ppm in enumerate(DORI_TIERS):
        vis_T = (ppm_face >= t_ppm).T
        df = DELTA_F[m_idx]
        for j in range(m_cells):
            covering = np.flatnonzero(vis_T[j])
            if covering.size == 0:
                continue
            w_int = int(round(float(ws[j]) * df * scale))
            if w_int <= 0:
                continue
            y_jm = model.NewBoolVar(f"y_{j}_{m_idx}")
            model.Add(y_jm <= sum(x_vars[int(ci)] for ci in covering))
            obj_terms.append(y_jm * w_int)

    model.Maximize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_s)
    solver.parameters.num_search_workers = 1
    status = solver.Solve(model)
    solve_ms = (time.perf_counter() - t0) * 1000.0

    sel_cams: list[dict[str, Any]] = []
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        sel_cams = [cands_face[i] for i in range(n_cands) if solver.BooleanValue(x_vars[i])]

    ev = evaluate_cameras_v3(sel_cams, ctx)
    ev["cpsat_status"] = solver.StatusName(status)
    try:
        ub_val = float(solver.BestObjectiveBound()) / scale
        ub_val = max(float(ev["weighted_raw"]), ub_val)
        ev["cpsat_ub"] = round(ub_val, 4)
        ev["cpsat_mip_gap_pct"] = round(max(0.0, (ub_val - float(ev["weighted_raw"])) / max(1e-9, ub_val) * 100.0), 4)
    except Exception:
        ev["cpsat_ub"] = float("nan")
        ev["cpsat_mip_gap_pct"] = None
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


# ---------------------------------------------------------------------------
# 4 Academic Baselines With Clean pool_raycast_ms / solver_only_ms Split
# ---------------------------------------------------------------------------
def run_erdem_06_v3(ctx: dict[str, Any], k: int, min_ppm: float = 25.0, time_limit_s: float = 10.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t_ray0 = time.perf_counter()
    cands = _paper_anchor_pool(ctx, mounts="mixed", max_cands=max(300, min(600, k * 14)))
    xs, ys = ctx["xs"], ctx["ys"]
    layout: LayoutData = ctx["layout"]
    vis = compute_vis2d_matrix(cands, xs, ys, ctx["obstacles"], layout.floorPolygon, min_ppm=min_ppm)
    keep = np.any(vis > 0, axis=1)
    cands = [c for c, ok in zip(cands, keep) if ok]
    vis = vis[keep]
    pool_ms = (time.perf_counter() - t_ray0) * 1000.0

    t_sol0 = time.perf_counter()
    n_cands, m_cells = vis.shape
    if n_cands == 0:
        ev = evaluate_cameras_v3([], ctx)
        _attach_timing(ev, pool_ms, (time.perf_counter() - t_sol0) * 1000.0)
        return [], ev

    c_obj = np.concatenate([np.full(n_cands, 1e-4), -np.ones(m_cells)])
    integrality = np.concatenate([np.ones(n_cands), np.zeros(m_cells)])
    lb = np.zeros(n_cands + m_cells)
    ub = np.ones(n_cands + m_cells)

    rows_sp = [np.zeros(n_cands, dtype=np.int32)]
    cols_sp = [np.arange(n_cands, dtype=np.int32)]
    vals_sp = [np.ones(n_cands, dtype=np.float64)]

    ii, jj = np.where(vis)
    rows_sp.append((jj + 1).astype(np.int32))
    cols_sp.append(ii.astype(np.int32))
    vals_sp.append(np.full(ii.size, -1.0, dtype=np.float64))

    rows_sp.append(np.arange(1, 1 + m_cells, dtype=np.int32))
    cols_sp.append(np.arange(n_cands, n_cands + m_cells, dtype=np.int32))
    vals_sp.append(np.ones(m_cells, dtype=np.float64))

    A = sp.csc_matrix((np.concatenate(vals_sp), (np.concatenate(rows_sp), np.concatenate(cols_sp))), shape=(1 + m_cells, n_cands + m_cells))
    row_lb = np.full(1 + m_cells, -np.inf)
    row_ub = np.concatenate([[float(k)], np.zeros(m_cells)])

    res = milp(
        c=c_obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, row_lb, row_ub),
        options={"time_limit": time_limit_s, "mip_rel_gap": 1e-4},
    )
    solve_ms = (time.perf_counter() - t_sol0) * 1000.0
    if res.x is None:
        ev = evaluate_cameras_v3([], ctx)
        _attach_timing(ev, pool_ms, solve_ms)
        return [], ev
    x_sol = np.round(res.x[:n_cands]).astype(int)
    sel_cams = [cands[i] for i in np.where(x_sol > 0)[0]]
    ev = evaluate_cameras_v3(sel_cams, ctx)
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


def run_aziz_24_v3(ctx: dict[str, Any], k: int, seed: int = 2026) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t_total0 = time.perf_counter()
    rng = np.random.default_rng(seed)
    layout: LayoutData = ctx["layout"]
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    m_cells = len(xs)
    roi_mask = ws >= 4.0
    prof = dict(ctx["profile"])
    drop = min(0.15, layout.ceilingHeight - 1.8)
    ceil_h = layout.ceilingHeight - drop
    area = float(ctx["meta"]["area_m2"])

    pop_size = 40 if area <= 355.0 else 20
    max_gens = 40 if area <= 355.0 else 18
    patience = 15 if area <= 355.0 else 7
    elite_n = 2
    mut_rate = 0.5
    tourn_size = 3
    step_xy = max(layout.widthM, layout.heightM) * 0.15
    step_ang = 45.0

    if m_cells == 0:
        ev = evaluate_cameras_v3([], ctx)
        _attach_timing(ev, 0.0, 0.1)
        return [], ev

    t_ray_acc = 0.0
    t_p0 = time.perf_counter()
    poly = layout.floorPolygon
    valid_pts: list[tuple[float, float]] = []
    for px, py in zip(xs, ys):
        if poly and not all(point_in_floor((px + dx, py + dy), poly) for dx, dy in ((0.12, 0), (-0.12, 0), (0, 0.12), (0, -0.12))):
            continue
        if any(o.type != "entrance" and o.elev >= ceil_h - 0.08 and _distance_to_obstacle((float(px), float(py)), o) < 0.12 for o in layout.obstacles):
            continue
        valid_pts.append((float(px), float(py)))
    if not valid_pts:
        valid_pts = [(float(px), float(py)) for px, py in zip(xs, ys)]
    vp_arr = np.array(valid_pts, dtype=np.float64)
    t_ray_acc += time.perf_counter() - t_p0

    init_idx = rng.integers(0, len(vp_arr), size=pop_size * k)
    init_xy = vp_arr[init_idx]
    init_ang = rng.uniform(0.0, 360.0, size=pop_size * k)
    pop = np.concatenate([init_xy, init_ang[:, None]], axis=1).reshape(pop_size, k, 3)

    max_eval_pts = 550 if area > 520.0 else 800
    if m_cells > max_eval_pts:
        g_idx = np.linspace(0, m_cells - 1, max_eval_pts, dtype=int)
        g_xs, g_ys, g_roi = xs[g_idx], ys[g_idx], roi_mask[g_idx]
    else:
        g_xs, g_ys, g_roi = xs, ys, roi_mask
    gm_cells = len(g_xs)

    def eval_pop(pop_arr: np.ndarray) -> np.ndarray:
        nonlocal t_ray_acc
        flat = pop_arr.reshape(-1, 3)
        cams = [
            {**prof, "x": float(r[0]), "y": float(r[1]), "pan": float(r[2] % 360.0), "tilt": 35.0, "height": ceil_h, "mount": "ceiling", "ceilingDrop": drop}
            for r in flat
        ]
        tr0 = time.perf_counter()
        vis = compute_vis2d_matrix(cams, g_xs, g_ys, ctx["obstacles"], layout.floorPolygon, min_ppm=None).reshape(pop_size, k, gm_cells)
        t_ray_acc += time.perf_counter() - tr0
        cov_cnt = vis.sum(axis=1)
        cov = (cov_cnt >= 1).sum(axis=1)
        roi_cov = ((cov_cnt[:, g_roi] >= 1).sum(axis=1)) if np.any(g_roi) else np.zeros(pop_size)
        overlap = (cov_cnt >= 2).sum(axis=1)
        return (cov + roi_cov - 0.5 * overlap) / float(gm_cells)

    best_fit = -1e9
    best_chrom = pop[0].copy()
    stagnant = 0

    for _ in range(max_gens):
        fit = eval_pop(pop)
        order = np.argsort(-fit)
        if fit[order[0]] > best_fit + 1e-9:
            best_fit = float(fit[order[0]])
            best_chrom = pop[order[0]].copy()
            stagnant = 0
        else:
            stagnant += 1
            if stagnant >= patience:
                break

        new_pop = [pop[idx].copy() for idx in order[:elite_n]]
        flat_len = k * 3
        while len(new_pop) < pop_size:
            cand1 = rng.integers(0, pop_size, size=tourn_size)
            p1 = pop[cand1[int(np.argmax(fit[cand1]))]].reshape(flat_len)
            cand2 = rng.integers(0, pop_size, size=tourn_size)
            p2 = pop[cand2[int(np.argmax(fit[cand2]))]].reshape(flat_len)
            cp = int(rng.integers(1, flat_len)) if flat_len > 1 else 1
            c1 = np.concatenate([p1[:cp], p2[cp:]]).reshape(k, 3)
            c2 = np.concatenate([p2[:cp], p1[cp:]]).reshape(k, 3)
            for child in (c1, c2):
                for j in range(k):
                    if rng.random() < mut_rate:
                        if rng.random() < 0.20:
                            ri = int(rng.integers(0, len(vp_arr)))
                            child[j, 0], child[j, 1] = vp_arr[ri, 0], vp_arr[ri, 1]
                            child[j, 2] = float(rng.uniform(0.0, 360.0))
                        else:
                            nx = float(child[j, 0] + rng.uniform(-step_xy, step_xy))
                            ny = float(child[j, 1] + rng.uniform(-step_xy, step_xy))
                            if 0.15 <= nx <= layout.widthM - 0.15 and 0.15 <= ny <= layout.heightM - 0.15:
                                if (not poly or point_in_floor((nx, ny), poly)) and not (
                                    layout.rooms and any((not rm.monitor) and point_in_floor((nx, ny), rm.polygon) for rm in layout.rooms)
                                ):
                                    if not any(o.type != "entrance" and o.elev >= ceil_h - 0.08 and _distance_to_obstacle((nx, ny), o) < 0.12 for o in layout.obstacles):
                                        child[j, 0], child[j, 1] = nx, ny
                            child[j, 2] = float((child[j, 2] + rng.uniform(-step_ang, step_ang)) % 360.0)
                new_pop.append(child)
                if len(new_pop) >= pop_size:
                    break
        pop = np.stack(new_pop[:pop_size], axis=0)

    sel_cams = [
        {**prof, "id": f"AZIZ-{j + 1:02d}", "x": round(float(best_chrom[j, 0]), 3), "y": round(float(best_chrom[j, 1]), 3), "pan": round(float(best_chrom[j, 2] % 360.0), 1), "tilt": 35.0, "height": ceil_h, "mount": "ceiling", "ceilingDrop": drop}
        for j in range(k)
    ]
    total_s = time.perf_counter() - t_total0
    pool_ms = t_ray_acc * 1000.0
    solve_ms = max(0.0, total_s - t_ray_acc) * 1000.0
    ev = evaluate_cameras_v3(sel_cams, ctx)
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


def run_kim_19_v3(ctx: dict[str, Any], k: int, seed: int = 2026) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t_ray0 = time.perf_counter()
    rng = np.random.default_rng(seed)
    layout: LayoutData = ctx["layout"]
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    total_w = float(np.sum(ws)) or 1.0
    prof = dict(ctx["profile"])
    area = float(ctx["meta"]["area_m2"])
    step = max(layout.gridM, 0.5 if area <= 400 else math.sqrt(area / 45.0))
    wall_h = min(float(prof.get("height", 2.4)), layout.ceilingHeight - 0.3)

    anchors = [
        (float(x), float(y))
        for x, y in _wall_anchors(layout.widthM, layout.heightM, step, layout.floorPolygon)
        if not (layout.rooms and any((not rm.monitor) and point_in_floor((x, y), rm.polygon) for rm in layout.rooms))
        and not any(o.type != "entrance" and o.elev >= wall_h - 0.08 and _distance_to_obstacle((x, y), o) < 0.12 for o in layout.obstacles)
    ]
    if not anchors:
        anchors = [(0.5, 0.5)]
    if len(anchors) > 80:
        anchors = [anchors[math.floor(i * len(anchors) / 80)] for i in range(80)]
    n_anc = len(anchors)
    n_angles = 16 if area <= 355.0 else 12
    angles = [i * (360.0 / n_angles) for i in range(n_angles)]

    cands = [
        {**prof, "x": ax, "y": ay, "pan": pan, "tilt": 20.0, "height": wall_h, "mount": "wall"}
        for (ax, ay) in anchors
        for pan in angles
    ]
    ppm_all = compute_ppm_chunked(cands, xs, ys, ctx["obstacles"], layout.targetHeight, layout.floorPolygon)
    cov_bin = (ppm_all >= DET_PPM).reshape(n_anc, n_angles, len(xs))
    pool_ms = (time.perf_counter() - t_ray0) * 1000.0

    t_sol0 = time.perf_counter()
    pop_size = 56 if area <= 355.0 else 36
    max_gens = 65 if area <= 355.0 else 36
    patience = 25 if area <= 355.0 else 12
    elite_n = 3
    rem_n = pop_size - elite_n
    cross_n = round(0.80 * rem_n)

    pop = np.zeros((pop_size, k, 2), dtype=int)
    for p in range(pop_size):
        pop[p, :, 0] = rng.choice(n_anc, size=k, replace=(n_anc < k))
        pop[p, :, 1] = rng.integers(0, n_angles, size=k)

    def eval_pop(pop_arr: np.ndarray) -> np.ndarray:
        cov = np.any(cov_bin[pop_arr[:, :, 0], pop_arr[:, :, 1]], axis=1)
        return (cov @ ws) / total_w

    best_fit = -1.0
    best_chrom = pop[0].copy()
    stagnant = 0
    mut_step_anc = max(1, n_anc // 10)
    for _ in range(max_gens):
        fit = eval_pop(pop)
        order = np.argsort(-fit)
        if fit[order[0]] > best_fit + 1e-9:
            best_fit = float(fit[order[0]])
            best_chrom = pop[order[0]].copy()
            stagnant = 0
        else:
            stagnant += 1
            if stagnant >= patience:
                break

        probs = np.maximum(fit, 1e-9)
        probs = probs / probs.sum()
        cdf = np.cumsum(probs)
        pointers = rng.uniform(0.0, 1.0 / rem_n) + np.arange(rem_n) / rem_n
        pool_idx = np.searchsorted(cdf, pointers)
        rng.shuffle(pool_idx)

        new_pop = [pop[idx].copy() for idx in order[:elite_n]]
        for idx_p in range(0, cross_n, 2):
            p1 = pop[pool_idx[idx_p % rem_n]].copy()
            p2 = pop[pool_idx[(idx_p + 1) % rem_n]].copy()
            c1, c2 = p1.copy(), p2.copy()
            for j in range(k):
                if rng.random() < 0.5:
                    c1[j, 0], c2[j, 0] = p2[j, 0], p1[j, 0]
                if rng.random() < 0.5:
                    c1[j, 1], c2[j, 1] = p2[j, 1], p1[j, 1]
            for child in (c1, c2):
                seen = set()
                for j in range(k):
                    while int(child[j, 0]) in seen and n_anc >= k:
                        child[j, 0] = int(rng.integers(0, n_anc))
                    seen.add(int(child[j, 0]))
            new_pop.append(c1)
            if len(new_pop) < elite_n + cross_n:
                new_pop.append(c2)

        while len(new_pop) < pop_size:
            parent = pop[pool_idx[len(new_pop) % rem_n]].copy()
            j = int(rng.integers(0, k))
            if rng.random() < 0.5:
                parent[j, 0] = (parent[j, 0] + int(rng.integers(-mut_step_anc, mut_step_anc + 1))) % n_anc
                parent[j, 1] = (parent[j, 1] + int(rng.integers(-2, 3))) % n_angles
            else:
                parent[j, 0] = int(rng.integers(0, n_anc))
                parent[j, 1] = int(rng.integers(0, n_angles))
            others = {int(parent[q, 0]) for q in range(k) if q != j}
            while int(parent[j, 0]) in others and n_anc >= k:
                parent[j, 0] = int(rng.integers(0, n_anc))
            new_pop.append(parent)
        pop = np.stack(new_pop[:pop_size], axis=0)

    solve_ms = (time.perf_counter() - t_sol0) * 1000.0
    sel_cams = [
        {**prof, "id": f"KIM-{j + 1:02d}", "x": anchors[int(best_chrom[j, 0])][0], "y": anchors[int(best_chrom[j, 0])][1], "pan": angles[int(best_chrom[j, 1])], "tilt": 20.0, "height": wall_h, "mount": "wall"}
        for j in range(k)
    ]
    ev = evaluate_cameras_v3(sel_cams, ctx)
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


def run_wang_13_v3(ctx: dict[str, Any], k: int, Q0: float = 0.1, E0: float = 1.8) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    area = float(ctx["meta"]["area_m2"])
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    if area > 355.0 or len(xs) > 1500:
        ev = evaluate_cameras_v3([], ctx)
        _attach_timing(ev, 0.0, 0.0)
        ev["skipped_reason"] = f"skipped_oom_gt350m2 (area={area:.1f}m2, cells={len(xs)})"
        return [], ev

    t_ray0 = time.perf_counter()
    cands = _paper_anchor_pool(ctx, mounts="mixed", max_cands=550)
    layout: LayoutData = ctx["layout"]
    B_full = compute_wang_q_matrix(cands, xs, ys, ctx["obstacles"], layout.floorPolygon, occlusion_mode="2d", target_height=layout.targetHeight)
    keep = np.any(B_full >= Q0, axis=1)
    cands = [c for c, ok in zip(cands, keep) if ok]
    B = B_full[keep].T
    pool_ms = (time.perf_counter() - t_ray0) * 1000.0

    t_sol0 = time.perf_counter()
    if B.shape[1] == 0:
        ev = evaluate_cameras_v3([], ctx)
        _attach_timing(ev, pool_ms, (time.perf_counter() - t_sol0) * 1000.0)
        return [], ev

    z_star = _solve_wang_socp(B, ws, Q0=Q0, E0=E0)
    ranked = np.argsort(-z_star)
    sel_idx = [int(i) for i in ranked[:k]]
    solve_ms = (time.perf_counter() - t_sol0) * 1000.0
    sel_cams = [{**cands[i], "id": f"WANG-{j + 1:02d}"} for j, i in enumerate(sel_idx)]
    ev = evaluate_cameras_v3(sel_cams, ctx)
    _attach_timing(ev, pool_ms, solve_ms)
    return sel_cams, ev


# ---------------------------------------------------------------------------
# Exp 2: Independent Min-K Search With Mathematically Safe Lower Bound
# ---------------------------------------------------------------------------
def _min_k_lower_bound(
    pf: np.ndarray,
    ph: np.ndarray | None,
    ws: np.ndarray,
    dual: bool,
) -> int:
    """Guaranteed union-bound lower bound on minimum feasible K from single-camera max coverages."""
    red_mask = ws >= 4.0
    yel_mask = (ws >= 2.0) & (ws < 4.0)
    hand_mask = ws >= DUAL_HEIGHT_SCORING["min_weight_for_hand_check"]

    def lb_for(mask: np.ndarray, ppm_mat: np.ndarray, thresh_ppm: float, target_pct_safe: float) -> int:
        n_cells = int(mask.sum())
        if n_cells == 0 or ppm_mat.shape[0] == 0:
            return 1
        req = math.ceil((target_pct_safe / 100.0) * n_cells - 1e-9)
        if req <= 0:
            return 1
        counts = np.sort((ppm_mat[:, mask] >= thresh_ppm).sum(axis=1))[::-1]
        csum = np.cumsum(counts)
        pos = int(np.searchsorted(csum, req, side="left"))
        return min(len(counts) + 1, pos + 1)

    lb_r = lb_for(red_mask, pf, ID_PPM, 94.95)
    lb_y = lb_for(yel_mask, pf, REC_PPM, 79.95)
    lb_h = lb_for(hand_mask, ph, OBS_PPM, 79.95) if (dual and ph is not None) else 1
    return max(1, lb_r, lb_y, lb_h)


def run_exp2_min_k_store(ctx: dict[str, Any], k_budget: int, k_max: int) -> dict[str, Any]:
    """Run Exp 2 Feasible Capex Sizing (Min-K) across Face & Dual-Height independently per K."""
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    layout: LayoutData = ctx["layout"]

    mode_res: dict[str, dict[str, Any]] = {}
    for dual in (False, True):
        key = "dual" if dual else "face"
        t_ray0 = time.perf_counter()
        cands_raw = build_candidate_pool(ctx, k_max, dual_height=dual, max_pairs=1_800_000, max_cands_hard=2200)
        pf_raw = compute_ppm_chunked(cands_raw, xs, ys, ctx["obstacles"], 1.6, layout.floorPolygon)
        keep = np.any(pf_raw >= DET_PPM, axis=1)
        if not np.any(keep):
            keep = np.any(pf_raw > 0, axis=1)
        cands = [c for c, ok in zip(cands_raw, keep) if ok]
        pf = pf_raw[keep]
        ph = compute_ppm_chunked(cands, xs, ys, ctx["obstacles"], 1.0, layout.floorPolygon) if dual else None
        pool_ms = (time.perf_counter() - t_ray0) * 1000.0

        k_lb = min(k_max, _min_k_lower_bound(pf, ph, ws, dual=dual))

        t_search0 = time.perf_counter()
        win_k = k_max
        win_ev: dict[str, Any] = {}
        feasible = False
        evals_count = 0

        for k_try in range(k_lb, k_max + 1):
            evals_count += 1
            cams = _solve_opticam_vec(cands, pf, ph, xs, ys, ws, k_try, algorithm="kpi_hybrid", dual_height=dual)
            ev = evaluate_cameras_v3(cams, ctx)
            ok = bool(ev["all3_pass"] if dual else ev["ry_pass"])
            win_k = k_try
            win_ev = ev
            if ok:
                feasible = True
                break

        search_ms = (time.perf_counter() - t_search0) * 1000.0
        mode_res[key] = {
            "min_k": int(win_k),
            "feasible": bool(feasible),
            "k_lb": int(k_lb),
            "k_max_cap": int(k_max),
            "k_evals": int(evals_count),
            "cands_count": int(len(cands)),
            "weighted_pct": float(win_ev.get("weighted_pct", 0.0)),
            "red_pct": float(win_ev.get("red_pct", 0.0)),
            "yellow_pct": float(win_ev.get("yellow_pct", 0.0)),
            "hand_pct": float(win_ev.get("hand_pct", 0.0)),
            "head_only_pct": float(win_ev.get("head_only_pct", 0.0)),
            "min_cam_spacing_m": win_ev.get("min_cam_spacing_m"),
            "ry_pass": bool(win_ev.get("ry_pass", False)),
            "all3_pass": bool(win_ev.get("all3_pass", False)),
            "pool_raycast_ms": round(pool_ms, 2),
            "min_k_search_ms": round(search_ms, 2),
            "end_to_end_ms": round(pool_ms + search_ms, 2),
        }

    f = mode_res["face"]
    d = mode_res["dual"]
    return {
        "store_id": ctx["meta"]["store_id"],
        "meta": ctx["meta"],
        "budget_k": int(k_budget),
        "k_max_cap": int(k_max),
        "face": f,
        "dual": d,
        "delta_k_dual_minus_face": int(d["min_k"] - f["min_k"]) if (f["feasible"] and d["feasible"]) else None,
        "delta_k_face_vs_budget": int(f["min_k"] - k_budget) if f["feasible"] else None,
        "delta_k_dual_vs_budget": int(d["min_k"] - k_budget) if d["feasible"] else None,
    }


# ---------------------------------------------------------------------------
# Exp 3: Anytime Time-Limit Sensitivity (CP-SAT 8s/30s/60s + HiGHS 15s/60s)
# ---------------------------------------------------------------------------
def run_exp3_anytime_store(
    ctx: dict[str, Any],
    cands_face: list[dict[str, Any]],
    ppm_face: np.ndarray,
    pool_raycast_face_ms: float,
    k: int,
    ev_hybrid_face: dict[str, Any],
    ev_hybrid_dual: dict[str, Any],
    cpsat_limits: tuple[float, ...] = (8.0, 30.0, 60.0),
    highs_limits: tuple[float, ...] = (15.0, 60.0),
) -> dict[str, Any]:
    """Run Anytime time-limit sensitivity on identical unstrided (cands_face, ppm_face)."""
    runs: dict[str, dict[str, Any]] = {
        "kpi_hybrid_face": {
            "weighted_pct": ev_hybrid_face["weighted_pct"],
            "weighted_raw": ev_hybrid_face["weighted_raw"],
            "red_pct": ev_hybrid_face["red_pct"],
            "yellow_pct": ev_hybrid_face["yellow_pct"],
            "hand_pct": ev_hybrid_face["hand_pct"],
            "ry_pass": ev_hybrid_face["ry_pass"],
            "all3_pass": ev_hybrid_face["all3_pass"],
            "best_bound": None,
            "mip_gap_pct": None,
            "status": "HEURISTIC",
            "pool_raycast_ms": ev_hybrid_face["pool_raycast_ms"],
            "solver_only_ms": ev_hybrid_face["solver_only_ms"],
            "end_to_end_ms": ev_hybrid_face["end_to_end_ms"],
        },
        "kpi_hybrid_dual": {
            "weighted_pct": ev_hybrid_dual["weighted_pct"],
            "weighted_raw": ev_hybrid_dual["weighted_raw"],
            "red_pct": ev_hybrid_dual["red_pct"],
            "yellow_pct": ev_hybrid_dual["yellow_pct"],
            "hand_pct": ev_hybrid_dual["hand_pct"],
            "ry_pass": ev_hybrid_dual["ry_pass"],
            "all3_pass": ev_hybrid_dual["all3_pass"],
            "best_bound": None,
            "mip_gap_pct": None,
            "status": "HEURISTIC",
            "pool_raycast_ms": ev_hybrid_dual["pool_raycast_ms"],
            "solver_only_ms": ev_hybrid_dual["solver_only_ms"],
            "end_to_end_ms": ev_hybrid_dual["end_to_end_ms"],
        },
    }

    for tl in cpsat_limits:
        key = f"cpsat_{int(tl)}s"
        _, ev = run_ortools_cpsat_v3(ctx, cands_face, ppm_face, pool_raycast_face_ms, k, time_limit_s=tl)
        runs[key] = {
            "weighted_pct": ev["weighted_pct"],
            "weighted_raw": ev["weighted_raw"],
            "red_pct": ev["red_pct"],
            "yellow_pct": ev["yellow_pct"],
            "hand_pct": ev["hand_pct"],
            "ry_pass": ev["ry_pass"],
            "all3_pass": ev["all3_pass"],
            "best_bound": ev.get("cpsat_ub"),
            "mip_gap_pct": ev.get("cpsat_mip_gap_pct"),
            "status": ev.get("cpsat_status"),
            "pool_raycast_ms": ev["pool_raycast_ms"],
            "solver_only_ms": ev["solver_only_ms"],
            "end_to_end_ms": ev["end_to_end_ms"],
        }

    for tl in highs_limits:
        key = f"highs_{int(tl)}s"
        _, ev = run_highs_v3(ctx, cands_face, ppm_face, pool_raycast_face_ms, k, time_limit_s=tl)
        st_name = "OPTIMAL" if (ev["highs_mode"] == "exact_milp" and ev["highs_status"] == 0) else ev["highs_mode"].upper()
        runs[key] = {
            "weighted_pct": ev["weighted_pct"],
            "weighted_raw": ev["weighted_raw"],
            "red_pct": ev["red_pct"],
            "yellow_pct": ev["yellow_pct"],
            "hand_pct": ev["hand_pct"],
            "ry_pass": ev["ry_pass"],
            "all3_pass": ev["all3_pass"],
            "best_bound": ev.get("highs_ub"),
            "mip_gap_pct": ev.get("highs_mip_gap_pct"),
            "status": st_name,
            "pool_raycast_ms": ev["pool_raycast_ms"],
            "solver_only_ms": ev["solver_only_ms"],
            "end_to_end_ms": ev["end_to_end_ms"],
        }

    return {
        "store_id": ctx["meta"]["store_id"],
        "meta": ctx["meta"],
        "runs": runs,
    }
