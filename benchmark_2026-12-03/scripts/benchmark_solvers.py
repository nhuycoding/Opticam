"""Core benchmark solvers and unified 3D dual-height DORI evaluator for benchmark_2026-12-03.

All solvers output standard camera dicts evaluated identically at both:
  - Face plane Z = 1.6 m (Weighted DORI, Red >= 250 PPM, Yellow >= 125 PPM, Obs >= 62.5 PPM, Det >= 25 PPM)
  - Hand plane Z = 1.0 m (Hand Priority >= 62.5 PPM on W >= 3.0, Head-Only blind spots)
"""
from __future__ import annotations

import copy
import math
import os
import re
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
PAPER_SCRIPTS = ROOT / "paper_evaluation_2026-11-26" / "scripts"
sys.path.insert(0, str(ROOT))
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
    OptiCamGreedy,
    REC_PPM,
    _distance_to_obstacle,
)
from backend.main import (  # noqa: E402
    CameraProfile,
    LayoutData,
    _camera_configurations,
    _wall_anchors,
)
from opticam_fast import compute_ppm_matrix, compute_vis2d_matrix, compute_wang_q_matrix, dori_factor_vec  # noqa: E402
from paper_algorithms import _solve_wang_socp  # noqa: E402

DORI_TIERS = (25.0, 62.5, 125.0, 250.0)
DELTA_F = (0.20, 0.20, 0.35, 0.25)
PRIVACY_DOOR_RE = re.compile(
    r"wc|toilet|vệ sinh|restroom|kho|cold|office|văn phòng|nhân viên|staff|break|kỹ thuật|rửa|hậu cần|utility|wash|backroom",
    re.IGNORECASE,
)


def normalize_obstacles_for_grid(raw: dict[str, Any]) -> dict[str, Any]:
    """Ensure partition/column/privacy-door risk defaults match frontend optics.ts cleanly."""
    d = copy.deepcopy(raw)
    d.pop("floors", None)
    for o in d.get("obstacles", []):
        fix = o.get("fixture")
        if fix in ("partition", "column") and o.get("riskWmax") is None:
            o["riskWmax"] = 1.0
            o.setdefault("riskR0", 0.2)
            o.setdefault("riskR", 0.5)
        elif o.get("type") == "entrance" and PRIVACY_DOOR_RE.search(str(o.get("label", ""))) and o.get("riskWmax") is None:
            o["riskWmax"] = 1.0
            o.setdefault("riskR0", 0.4)
            o.setdefault("riskR", 0.8)
    return d


def build_store_context(raw: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """Parse layout and precompute canonical evaluation grid & baseline optical profile."""
    prof_raw = raw.get("_benchmarkCameraProfile") or {
        "fov": 85.0,
        "res": 2560.0,
        "range": 10.0,
        "height": 2.4,
        "tilt": 20.0,
        "ceilingDrop": 0.15,
        "model": "Dome IP 4MP (2560px)",
    }
    clean_raw = normalize_obstacles_for_grid(raw)
    clean_raw.pop("_benchmarkCameraProfile", None)
    layout = LayoutData.parse_obj(clean_raw)
    opt = OptiCamGreedy(
        layout.widthM,
        layout.heightM,
        layout.obstacles,
        1.6,
        layout.riskStrokes,
        layout.risk,
        layout.floorPolygon,
        layout.rooms or (),
    )
    cells = opt.generate_grid(layout.gridM)
    xs = np.array([c[0] for c in cells], dtype=np.float64)
    ys = np.array([c[1] for c in cells], dtype=np.float64)
    ws = np.array([c[2] for c in cells], dtype=np.float64)
    obstacles = [o.dict() for o in layout.obstacles]

    return {
        "meta": meta,
        "layout": layout,
        "opt": opt,
        "cells": cells,
        "xs": xs,
        "ys": ys,
        "ws": ws,
        "obstacles": obstacles,
        "profile": prof_raw,
    }


def compute_ppm_chunked(
    cameras: list[dict[str, Any]],
    xs: np.ndarray,
    ys: np.ndarray,
    obstacles: list[dict[str, Any]],
    target_h: float,
    floor_poly: list[tuple[float, float]] | None,
    chunk_size: int = 256,
) -> np.ndarray:
    """Compute PPM matrix in bounded memory chunks (float32)."""
    n_cam = len(cameras)
    m_cells = xs.shape[0]
    if n_cam == 0 or m_cells == 0:
        return np.zeros((n_cam, m_cells), dtype=np.float32)
    if n_cam <= chunk_size:
        return compute_ppm_matrix(cameras, xs, ys, obstacles, target_h, floor_poly).astype(np.float32)
    out = np.zeros((n_cam, m_cells), dtype=np.float32)
    for start in range(0, n_cam, chunk_size):
        end = min(n_cam, start + chunk_size)
        out[start:end] = compute_ppm_matrix(cameras[start:end], xs, ys, obstacles, target_h, floor_poly).astype(np.float32)
    return out


def evaluate_cameras(cameras: list[dict[str, Any]], ctx: dict[str, Any]) -> dict[str, Any]:
    """Canonical OptiCam 3D Face (1.6 m) + Hand (1.0 m) evaluator across full store grid."""
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    layout: LayoutData = ctx["layout"]
    obstacles = ctx["obstacles"]
    m_cells = xs.shape[0]
    total_w = float(np.sum(ws)) or 1.0

    if cameras and m_cells > 0:
        face_mat = compute_ppm_chunked(cameras, xs, ys, obstacles, 1.6, layout.floorPolygon)
        hand_mat = compute_ppm_chunked(cameras, xs, ys, obstacles, 1.0, layout.floorPolygon)
        face_best = face_mat.max(axis=0).astype(np.float64)
        hand_best = hand_mat.max(axis=0).astype(np.float64)
        overlap_cnt = (face_mat >= DET_PPM).sum(axis=0)
    else:
        face_best = np.zeros(m_cells, dtype=np.float64)
        hand_best = np.zeros(m_cells, dtype=np.float64)
        overlap_cnt = np.zeros(m_cells, dtype=np.int32)

    face_f = dori_factor_vec(face_best)
    weighted_raw = float(np.dot(ws, face_f))
    weighted_pct = weighted_raw / total_w * 100.0

    red_mask = ws >= 4.0
    yel_mask = (ws >= 2.0) & (ws < 4.0)
    pri_mask = ws >= DUAL_HEIGHT_SCORING["min_weight_for_hand_check"]

    red_pct = (100.0 * float(np.sum(face_best[red_mask] >= ID_PPM)) / int(red_mask.sum())) if red_mask.any() else 100.0
    yel_pct = (100.0 * float(np.sum(face_best[yel_mask] >= REC_PPM)) / int(yel_mask.sum())) if yel_mask.any() else 100.0
    hand_pct = (100.0 * float(np.sum(hand_best[pri_mask] >= OBS_PPM)) / int(pri_mask.sum())) if pri_mask.any() else 100.0

    vis_mask = face_best >= DET_PPM
    n_vis = int(vis_mask.sum())
    ho_vis = vis_mask & (hand_best < DET_PPM)
    ho_pri = pri_mask & (face_best >= DET_PPM) & (hand_best < DET_PPM)
    head_only_vis_pct = (100.0 * int(ho_vis.sum()) / n_vis) if n_vis > 0 else 0.0
    head_only_pri_pct = (100.0 * int(ho_pri.sum()) / int(pri_mask.sum())) if pri_mask.any() else 0.0

    obs_pct = (100.0 * float(np.sum(face_best >= OBS_PPM)) / m_cells) if m_cells else 100.0
    overall_det_pct = (100.0 * float(n_vis) / m_cells) if m_cells else 100.0
    red_min_ppm = float(np.min(face_best[red_mask])) if red_mask.any() else 0.0
    wvcr_pct = (100.0 * float(np.sum(ws * (face_best >= DET_PPM))) / total_w) if m_cells else 100.0
    overlap_pct = (100.0 * float(np.sum(overlap_cnt >= 2)) / m_cells) if m_cells else 0.0

    red_r = round(red_pct, 1)
    yel_r = round(yel_pct, 1)
    hand_r = round(hand_pct, 1)
    ry_pass = (red_r >= 95.0) and (yel_r >= 80.0)
    all3_pass = ry_pass and (hand_r >= 80.0)

    return {
        "cams": len(cameras),
        "weighted_raw": round(weighted_raw, 4),
        "weighted_pct": round(weighted_pct, 2),
        "total_weight": round(total_w, 2),
        "red_pct": red_r,
        "yellow_pct": yel_r,
        "hand_pct": hand_r,
        "head_only_pct": round(head_only_vis_pct, 1),
        "head_only_pri_pct": round(head_only_pri_pct, 1),
        "obs_pct": round(obs_pct, 1),
        "area_cov_pct": round(overall_det_pct, 1),
        "red_min_ppm": round(red_min_ppm, 1),
        "wvcr_pct": round(wvcr_pct, 1),
        "overlap_pct": round(overlap_pct, 1),
        "ry_pass": ry_pass,
        "all3_pass": all3_pass,
    }


def build_candidate_pool(
    ctx: dict[str, Any],
    k: int,
    dual_height: bool = False,
    max_pairs: int = 2_400_000,
    max_cands_hard: int = 3_200,
    bounds: tuple[float, float, float, float] | None = None,
    n_cells_override: int | None = None,
) -> list[dict[str, Any]]:
    """Mirror backend/main.py candidate pool generation with fast initial step estimation."""
    layout: LayoutData = ctx["layout"].copy(deep=True)
    layout.optimization.dualHeight = dual_height
    layout.optimization.mounts = "mixed"
    prof = dict(ctx["profile"])
    prof_obj = CameraProfile(**prof).dict(exclude_none=True)

    m_cells = max(1, n_cells_override if n_cells_override is not None else len(ctx["cells"]))
    min_per_pool = min(1500, max(240, k * 8)) if k >= 4 else 1
    cap = max(min_per_pool, min(max_cands_hard, math.floor(max_pairs / m_cells)))
    area = max(1.0, layout.widthM * layout.heightM)
    min_anchors = math.ceil(k * 1.35) if k >= 4 else 0

    box_area = (
        max(1.0, (bounds[1] - bounds[0]) * (bounds[3] - bounds[2]))
        if bounds is not None
        else area
    )
    anchor_max_step = max(max(layout.gridM, 0.5), math.sqrt(area / min_anchors)) if min_anchors > 0 else max(layout.gridM, 0.5)
    spatial_max = max(max(layout.gridM, 0.5), min(8.0 if area > 2500.0 else 4.0, math.sqrt(area / 16.0)), anchor_max_step)
    grid_max_step = max(spatial_max, math.sqrt(area / max(8.0, k * 1.25))) if k >= 4 else max(layout.widthM, layout.heightM) * 2.0

    # Pre-estimate starting step ONLY for huge bounding boxes (>900 m2) so <=900m2 sectors keep 0.5m precision
    if box_area > 900.0:
        est_step = math.sqrt(max(1.0, box_area * 12.0 / max(24.0, cap)))
        step = min(spatial_max, max(layout.gridM, 0.5, math.floor(est_step * 2.0) / 2.0))
    else:
        step = max(layout.gridM, 0.5)

    cands = _camera_configurations(layout, prof_obj, step, target_k=k, bounds=bounds)
    if len(cands) > cap:
        while len(cands) > cap and step < spatial_max:
            step = min(spatial_max, step * 2.0)
            cands = _camera_configurations(layout, prof_obj, step, target_k=k, bounds=bounds)
        cur_a, cur_t = 30, 99
        for a_step, t_cap in ((45, 2), (60, 2), (90, 1)):
            if len(cands) <= cap:
                break
            cur_a, cur_t = a_step, t_cap
            cands = _camera_configurations(layout, prof_obj, step, a_step, t_cap, target_k=k, bounds=bounds)
        while len(cands) > cap and step < grid_max_step:
            step = min(grid_max_step, step * 1.25)
            cands = _camera_configurations(layout, prof_obj, step, cur_a, cur_t, target_k=k, bounds=bounds)
    if len(cands) > cap:
        cands = [cands[math.floor(i * len(cands) / cap)] for i in range(cap)]
    return cands


# ---------------------------------------------------------------------------
# Fast Vectorized OptiCam Solver (used for Min-K reuse & large sectored stores)
# ---------------------------------------------------------------------------
def _hand_mult_vec(ppm: np.ndarray) -> np.ndarray:
    out = np.zeros_like(ppm, dtype=np.float32)
    out = np.where(ppm >= 25.0, np.float32(0.50), out)
    out = np.where(ppm >= 62.5, np.float32(0.85), out)
    out = np.where(ppm >= 125.0, np.float32(1.00), out)
    return out


def _coarsen_cells(cell_list: list[tuple[float, float, float]], grid_m: float, max_cells: int = 1000) -> list[tuple[float, float, float]]:
    if len(cell_list) <= max_cells:
        return cell_list
    stride = max(2, math.ceil(math.sqrt(len(cell_list) / max(400.0, max_cells * 0.8))))
    step_m = grid_m * stride
    buckets: dict[tuple[int, int], list[float]] = {}
    for cx, cy, w in cell_list:
        key = (math.floor(cx / step_m), math.floor(cy / step_m))
        cur = buckets.get(key)
        if cur is None:
            buckets[key] = [cx, cy, 1.0, w]
        else:
            cur[0] += cx
            cur[1] += cy
            cur[2] += 1.0
            if w > cur[3]:
                cur[3] = w
    return [(b[0] / b[2], b[1] / b[2], b[3]) for b in buckets.values()]


def _solve_opticam_vec(
    cands: list[dict[str, Any]],
    ppm_face: np.ndarray,
    ppm_hand: np.ndarray | None,
    xs: np.ndarray,
    ys: np.ndarray,
    ws: np.ndarray,
    budget_k: int,
    algorithm: str = "kpi_hybrid",
    dual_height: bool = False,
    red_target: float = 95.0,
    yellow_target: float = 80.0,
    hand_target: float = 80.0,
) -> list[dict[str, Any]]:
    """Vectorized NumPy implementation of OptiCamGreedy (exact DUAL_HEIGHT_SCORING & kpi_hybrid)."""
    n_cands, m_cells = ppm_face.shape
    if n_cands == 0 or budget_k <= 0 or m_cells == 0:
        return []

    is_kpi = algorithm == "kpi_hybrid"
    ws_f64 = ws.astype(np.float64)
    total_w = float(np.sum(ws_f64)) or 1.0

    red_mask = ws_f64 >= 4.0
    yel_mask = (ws_f64 >= 2.0) & (ws_f64 < 4.0)
    hand_mask = ws_f64 >= DUAL_HEIGHT_SCORING["min_weight_for_hand_check"]
    red_n = int(red_mask.sum())
    yel_n = int(yel_mask.sum())
    hand_n = int(hand_mask.sum())

    lambda_red = 2.0
    lambda_yel = 1.0
    lambda_hand = float(DUAL_HEIGHT_SCORING["lambda_hand"])
    lambda_ho = float(DUAL_HEIGHT_SCORING["lambda_head_only"])
    face_share = np.where(red_mask, np.float32(0.65), np.float32(0.65))

    f_mat = dori_factor_vec(ppm_face).astype(np.float32)
    tie_mat = np.minimum(ppm_face, np.float32(250.0))
    if dual_height and ppm_hand is not None:
        hm_mat = _hand_mult_vec(ppm_hand)
        hand_ok_mat = (ppm_hand >= OBS_PPM) & hand_mask[None, :]
        det_f_mat = (ppm_face >= DET_PPM) & hand_mask[None, :]
        det_h_mat = (ppm_hand >= DET_PPM) & hand_mask[None, :]
    else:
        hm_mat = None
        hand_ok_mat = None
        det_f_mat = None
        det_h_mat = None

    red_ok_mat = (ppm_face >= ID_PPM) & red_mask[None, :]
    yel_ok_mat = (ppm_face >= REC_PPM) & yel_mask[None, :]

    poses = [(c.get("mount", "wall"), c["x"], c["y"], c["pan"], c.get("tilt", 20.0), c["height"]) for c in cands]
    cx_arr = np.array([float(c["x"]) for c in cands], dtype=np.float64)
    cy_arr = np.array([float(c["y"]) for c in cands], dtype=np.float64)

    use_spread = budget_k >= 4 and m_cells > 0
    if use_spread:
        span_area = max(1.0, (float(xs.max()) - float(xs.min()) + 1.0) * (float(ys.max()) - float(ys.min()) + 1.0))
        avg_weight = total_w / m_cells
        crowd_radius = max(1.1, min(3.6, 0.45 * math.sqrt(span_area / budget_k)))
        hard_sep_cap = 2.2 if span_area >= 300.0 else 1.0
        hard_sep = min(hard_sep_cap, crowd_radius * 0.58)
    else:
        avg_weight = 1.0
        crowd_radius = 0.0
        hard_sep = 0.0

    def _state_from_indices(idxs: list[int]):
        if not idxs:
            bf = np.zeros(m_cells, dtype=np.float32)
            bt = np.zeros(m_cells, dtype=np.float32)
            bhm = np.zeros(m_cells, dtype=np.float32) if dual_height else None
            beff = np.zeros(m_cells, dtype=np.float32)
            br = np.zeros(m_cells, dtype=bool)
            by = np.zeros(m_cells, dtype=bool)
            bh = np.zeros(m_cells, dtype=bool) if dual_height else None
            bdf = np.zeros(m_cells, dtype=bool) if dual_height else None
            bdh = np.zeros(m_cells, dtype=bool) if dual_height else None
            return bf, bt, bhm, beff, br, by, bh, bdf, bdh
        bf = f_mat[idxs].max(axis=0)
        bt = tie_mat[idxs].max(axis=0)
        br = red_ok_mat[idxs].any(axis=0)
        by = yel_ok_mat[idxs].any(axis=0)
        if dual_height and hm_mat is not None:
            bhm = hm_mat[idxs].max(axis=0)
            beff = np.where(hand_mask, bf * (face_share + (np.float32(1.0) - face_share) * bhm), bf)
            bh = hand_ok_mat[idxs].any(axis=0)
            bdf = det_f_mat[idxs].any(axis=0)
            bdh = det_h_mat[idxs].any(axis=0)
            return bf, bt, bhm, beff, br, by, bh, bdf, bdh
        return bf, bt, None, bf, br, by, None, None, None

    def _score_all(state, stage1_red: bool = False):
        bf, bt, bhm, beff, br, by, bh, bdf, bdh = state
        f_new = np.maximum(bf[None, :], f_mat)
        if dual_height and hm_mat is not None and bhm is not None:
            hm_new = np.maximum(bhm[None, :], hm_mat)
            eff_new = np.where(hand_mask[None, :], f_new * (face_share[None, :] + (np.float32(1.0) - face_share[None, :]) * hm_new), f_new)
        else:
            eff_new = f_new
        delta_w = ((eff_new - beff[None, :]) @ ws_f64)
        tie = (np.maximum(bt[None, :], tie_mat) - bt[None, :]) @ ws_f64

        if not is_kpi:
            return delta_w, tie

        add_r = (red_ok_mat & (~br[None, :])).sum(axis=1)
        if stage1_red:
            return add_r.astype(np.float64) * (total_w / max(1, red_n)) + 0.1 * delta_w, tie

        r_ok = int(br.sum())
        y_ok = int(by.sum())
        base_r_pct = (100.0 * r_ok / red_n) if red_n else 100.0
        base_y_pct = (100.0 * y_ok / yel_n) if yel_n else 100.0

        add_y = (yel_ok_mat & (~by[None, :])).sum(axis=1)
        new_r_pct = (100.0 * (r_ok + add_r) / red_n) if red_n else np.full(n_cands, 100.0)
        new_y_pct = (100.0 * (y_ok + add_y) / yel_n) if yel_n else np.full(n_cands, 100.0)

        if dual_height and bh is not None and bdf is not None and bdh is not None:
            h_ok = int(bh.sum())
            ho_ok = int((bdf & (~bdh)).sum())
            base_h_pct = (100.0 * h_ok / hand_n) if hand_n else 100.0
            base_ho_pct = (100.0 * ho_ok / hand_n) if hand_n else 0.0
            add_h = (hand_ok_mat & (~bh[None, :])).sum(axis=1)
            new_ho_cnt = ((bdf[None, :] | det_f_mat) & (~(bdh[None, :] | det_h_mat))).sum(axis=1)
            new_h_pct = (100.0 * (h_ok + add_h) / hand_n) if hand_n else np.full(n_cands, 100.0)
            new_ho_pct = (100.0 * new_ho_cnt / hand_n) if hand_n else np.zeros(n_cands)
        else:
            base_h_pct, base_ho_pct = 100.0, 0.0
            new_h_pct, new_ho_pct = 100.0, 0.0

        base_hinge = total_w * 0.01 * (
            lambda_red * max(0.0, red_target - base_r_pct)
            + lambda_yel * max(0.0, yellow_target - base_y_pct)
            + ((lambda_hand * max(0.0, hand_target - base_h_pct) + lambda_ho * base_ho_pct) if dual_height else 0.0)
        )
        new_hinge = total_w * 0.01 * (
            lambda_red * np.maximum(0.0, red_target - new_r_pct)
            + lambda_yel * np.maximum(0.0, yellow_target - new_y_pct)
            + ((lambda_hand * np.maximum(0.0, hand_target - new_h_pct) + lambda_ho * new_ho_pct) if dual_height else 0.0)
        )
        return delta_w + (base_hinge - new_hinge), tie

    def _apply_spread(raw_s: np.ndarray, raw_t: np.ndarray, other_indices: list[int]):
        if not use_spread or not other_indices:
            return raw_s, raw_t, np.zeros(n_cands, dtype=bool)
        ox = cx_arr[other_indices][None, :]
        oy = cy_arr[other_indices][None, :]
        d2 = (cx_arr[:, None] - ox) ** 2 + (cy_arr[:, None] - oy) ** 2
        min_d = np.sqrt(d2.min(axis=1))
        crowded = min_d < hard_sep
        prox = np.where(min_d < crowd_radius, (crowd_radius - min_d) / crowd_radius, 0.0)
        pen = np.where(prox > 0.0, 0.35 * avg_weight * prox * prox, 0.0)
        bonus = np.minimum(min_d, crowd_radius * 2.5) * avg_weight * 0.25
        return raw_s - pen, raw_t + bonus, crowded

    selected_idx: list[int] = []
    max_red_slots = max(1, math.ceil(0.67 * budget_k))
    for slot in range(budget_k):
        st = _state_from_indices(selected_idx)
        cur_red_pct = (100.0 * int(st[4].sum()) / red_n) if red_n else 100.0
        stage1_red = bool(is_kpi and red_n > 0 and slot < max_red_slots and cur_red_pct < red_target)
        raw_s, raw_t = _score_all(st, stage1_red=stage1_red)
        adj_s, adj_t, crowded = _apply_spread(raw_s, raw_t, selected_idx)

        used = {poses[idx] for idx in selected_idx}
        avail = np.array([poses[i] not in used for i in range(n_cands)], dtype=bool)
        ok_nc = avail & (~crowded)
        mask = ok_nc if np.any(ok_nc) else avail
        if not np.any(mask):
            break
        cand_scores = np.where(mask, adj_s, -1e30)
        max_sc = float(np.max(cand_scores))
        front = np.flatnonzero(mask & (adj_s >= max_sc - 1e-9))
        best_i = int(front[int(np.argmax(adj_t[front]))])
        selected_idx.append(best_i)

    swap_passes = 0 if budget_k > 48 else (1 if budget_k > 28 else (2 if budget_k > 20 else 3))
    if algorithm in ("hybrid", "kpi_hybrid"):
        for _ in range(swap_passes):
            improved = False
            for slot_pos in range(len(selected_idx)):
                old_i = selected_idx[slot_pos]
                others = [idx for p, idx in enumerate(selected_idx) if p != slot_pos]
                st = _state_from_indices(others)
                raw_s, raw_t = _score_all(st, stage1_red=False)
                adj_s, adj_t, crowded = _apply_spread(raw_s, raw_t, others)
                used = {poses[idx] for idx in others}
                avail = np.array([poses[i] not in used for i in range(n_cands)], dtype=bool)

                old_crowded = bool(crowded[old_i])
                old_raw = float(raw_s[old_i])
                old_gain = float(adj_s[old_i])
                old_tie = float(adj_t[old_i])

                if old_crowded:
                    # Prefer uncrowded replacement that keeps almost all gain
                    un_mask = avail & (~crowded) & (raw_s >= old_raw - 0.15 * avg_weight)
                    mask = un_mask if np.any(un_mask) else avail
                else:
                    mask = avail & (~crowded)
                if not np.any(mask):
                    continue
                cand_scores = np.where(mask, adj_s, -1e30)
                max_sc = float(np.max(cand_scores))
                front = np.flatnonzero(mask & (adj_s >= max_sc - 1e-9))
                best_i = int(front[int(np.argmax(adj_t[front]))])
                if best_i != old_i and (float(adj_s[best_i]) > old_gain + 1e-9 or (old_crowded and not bool(crowded[best_i]))):
                    if float(adj_s[best_i]) > old_gain + 1e-9 or float(adj_t[best_i]) > old_tie + 1e-9 or old_crowded:
                        selected_idx[slot_pos] = best_i
                        improved = True
            if not improved:
                break

    return [cands[i] for i in selected_idx]


def _split_and_solve_vec(ctx: dict[str, Any], budget_k: int, algorithm: str, dual_height: bool) -> list[dict[str, Any]]:
    """Fast NumPy mirror of frontend/src/core/optimizer.ts splitAndSolve + global residual mop-up."""
    layout: LayoutData = ctx["layout"]
    raw_cells = ctx["cells"]
    min_x = min(c[0] for c in raw_cells)
    max_x = max(c[0] for c in raw_cells)
    min_y = min(c[1] for c in raw_cells)
    max_y = max(c[1] for c in raw_cells)
    sx = 3 if (layout.widthM >= layout.heightM and budget_k >= 48) else 2
    sy = 2
    dx = max(1e-6, max_x - min_x)
    dy = max(1e-6, max_y - min_y)

    sectors = []
    for iy in range(sy):
        for ix in range(sx):
            sectors.append({
                "cells": [],
                "wsum": 0.0,
                "bounds": (
                    min_x + (ix / sx) * dx + (0.55 if ix > 0 else 0.0),
                    min_x + ((ix + 1) / sx) * dx - (0.55 if ix < sx - 1 else 0.0),
                    min_y + (iy / sy) * dy + (0.55 if iy > 0 else 0.0),
                    min_y + ((iy + 1) / sy) * dy - (0.55 if iy < sy - 1 else 0.0),
                ),
            })

    for c in raw_cells:
        ix = min(sx - 1, max(0, math.floor(((c[0] - min_x) / dx) * sx)))
        iy = min(sy - 1, max(0, math.floor(((c[1] - min_y) / dy) * sy)))
        sec = sectors[iy * sx + ix]
        sec["cells"].append(c)
        sec["wsum"] += c[2]

    active = [s for s in sectors if s["cells"]]
    total_w = sum(s["wsum"] for s in active) or 1.0
    k_reserve = 0  # Matches backend/main.py optimize_layout() sector allocation cleanly
    k_main = budget_k - k_reserve

    counts = [1 if k_main >= len(active) else 0 for _ in active]
    rem = max(0, k_main - sum(counts))
    quotas = [(s["wsum"] / total_w) * rem for s in active]
    floors = [math.floor(q) for q in quotas]
    for i, fl in enumerate(floors):
        counts[i] += fl
    left = rem - sum(floors)
    order = sorted(range(len(active)), key=lambda i: quotas[i] - floors[i], reverse=True)
    for t in range(left):
        counts[order[t % len(order)]] += 1

    all_cams: list[dict[str, Any]] = []
    for sec, ks in zip(active, counts):
        if ks <= 0:
            continue
        sec_cells = sec["cells"] if (layout.gridM >= 0.5 and len(sec["cells"]) <= 1200) else _coarsen_cells(sec["cells"], layout.gridM, max_cells=1000)
        s_xs = np.array([c[0] for c in sec_cells], dtype=np.float64)
        s_ys = np.array([c[1] for c in sec_cells], dtype=np.float64)
        s_ws = np.array([c[2] for c in sec_cells], dtype=np.float64)
        cands = build_candidate_pool(ctx, ks, dual_height=dual_height, max_pairs=2_400_000, max_cands_hard=5000, bounds=sec["bounds"], n_cells_override=len(sec_cells))
        if not cands:
            cands = build_candidate_pool(ctx, ks, dual_height=dual_height, max_pairs=2_400_000, max_cands_hard=5000, n_cells_override=len(sec_cells))
        pf = compute_ppm_chunked(cands, s_xs, s_ys, ctx["obstacles"], 1.6, layout.floorPolygon)
        keep = np.any(pf > 0, axis=1)
        cands = [c for c, ok in zip(cands, keep) if ok]
        pf = pf[keep]
        ph = compute_ppm_chunked(cands, s_xs, s_ys, ctx["obstacles"], 1.0, layout.floorPolygon) if dual_height else None
        all_cams.extend(_solve_opticam_vec(cands, pf, ph, s_xs, s_ys, s_ws, ks, algorithm=algorithm, dual_height=dual_height))

    if k_reserve > 0:
        # Global residual mop-up pass on uncovered priority cells
        f_best = compute_ppm_chunked(all_cams, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.6, layout.floorPolygon).max(axis=0) if all_cams else np.zeros(len(raw_cells))
        h_best = compute_ppm_chunked(all_cams, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.0, layout.floorPolygon).max(axis=0) if (dual_height and all_cams) else np.zeros(len(raw_cells))
        deficit = []
        for idx_c, (cx, cy, cw) in enumerate(raw_cells):
            r_miss = cw >= 4.0 and f_best[idx_c] < ID_PPM
            y_miss = cw >= 2.0 and f_best[idx_c] < REC_PPM
            h_miss = dual_height and cw >= 2.0 and h_best[idx_c] < OBS_PPM
            if r_miss or y_miss or h_miss:
                boost = 2.5 if r_miss else (1.8 if h_miss else 1.3)
                deficit.append((cx, cy, cw * boost))
        res_cells = _coarsen_cells(deficit if len(deficit) >= 8 else raw_cells, layout.gridM, max_cells=800)
        r_xs = np.array([c[0] for c in res_cells], dtype=np.float64)
        r_ys = np.array([c[1] for c in res_cells], dtype=np.float64)
        r_ws = np.array([c[2] for c in res_cells], dtype=np.float64)
        r_cands = build_candidate_pool(ctx, k_reserve, dual_height=dual_height, max_pairs=1_200_000, max_cands_hard=1400, n_cells_override=len(res_cells))
        spaced = [c for c in r_cands if all(math.hypot(c["x"] - oc["x"], c["y"] - oc["y"]) >= 1.25 for oc in all_cams)]
        if len(spaced) >= k_reserve:
            r_cands = spaced
        pf_r = compute_ppm_chunked(r_cands, r_xs, r_ys, ctx["obstacles"], 1.6, layout.floorPolygon)
        keep_r = np.any(pf_r > 0, axis=1)
        r_cands = [c for c, ok in zip(r_cands, keep_r) if ok]
        pf_r = pf_r[keep_r]
        ph_r = compute_ppm_chunked(r_cands, r_xs, r_ys, ctx["obstacles"], 1.0, layout.floorPolygon) if dual_height else None
        all_cams.extend(_solve_opticam_vec(r_cands, pf_r, ph_r, r_xs, r_ys, r_ws, k_reserve, algorithm=algorithm, dual_height=dual_height))

    return all_cams


# ---------------------------------------------------------------------------
# OptiCam Production Solvers + Manual Baseline
# ---------------------------------------------------------------------------
def run_opticam_variant(
    ctx: dict[str, Any],
    k: int,
    algorithm: str,
    dual_height: bool,
    shared_cands_face: list[dict[str, Any]] | None = None,
    shared_ppm_face: np.ndarray | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run OptiCam greedy / kpi_hybrid (Face or Dual-Height)."""
    t0 = time.perf_counter()
    layout: LayoutData = ctx["layout"]
    use_split = k >= 16 and (len(ctx["cells"]) > 2500 or layout.widthM * layout.heightM >= 600.0)

    if use_split:
        cams = _split_and_solve_vec(ctx, k, algorithm=algorithm, dual_height=dual_height)
        mode = "sectored"
    else:
        cands = (
            shared_cands_face
            if (not dual_height and shared_cands_face is not None)
            else build_candidate_pool(ctx, k, dual_height=dual_height, max_pairs=1_800_000, max_cands_hard=2000)
        )
        pf = (
            shared_ppm_face
            if (not dual_height and shared_ppm_face is not None and shared_cands_face is cands)
            else compute_ppm_chunked(cands, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.6, layout.floorPolygon)
        )
        keep = np.any(pf > 0, axis=1)
        cands_k = [c for c, ok in zip(cands, keep) if ok]
        pf_k = pf[keep]
        ph_k = compute_ppm_chunked(cands_k, ctx["xs"], ctx["ys"], ctx["obstacles"], 1.0, layout.floorPolygon) if dual_height else None
        cams = _solve_opticam_vec(cands_k, pf_k, ph_k, ctx["xs"], ctx["ys"], ctx["ws"], k, algorithm=algorithm, dual_height=dual_height)
        mode = "global_vec"

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    ev = evaluate_cameras(cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    ev["solver_mode"] = mode
    return cams, ev


def run_manual_corners(ctx: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Traditional installer heuristic: 4 wall corner cameras pointing toward center."""
    layout: LayoutData = ctx["layout"]
    W, H = layout.widthM, layout.heightM
    prof = dict(ctx["profile"])
    ceil_h = layout.ceilingHeight
    wall_h = min(float(prof.get("height", 2.4)), ceil_h - 0.3)
    tilt = float(prof.get("tilt", 20.0))

    raw_corners = [(0.0, 0.0, 45.0), (W, 0.0, 135.0), (W, H, 225.0), (0.0, H, 315.0)]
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
    ev = evaluate_cameras(cams, ctx)
    ev["runtime_ms"] = 0.2
    return cams, ev


# ---------------------------------------------------------------------------
# HiGHS Global Solver (Exact 0-1 MILP for <= 350 m2, Exact LP Bound for > 350 m2)
# ---------------------------------------------------------------------------
def _build_dori_milp_matrices(ppm_sub: np.ndarray, weights: np.ndarray, k: int):
    n_cands, m_cells = ppm_sub.shape
    n_y = 4 * m_cells
    n_vars = n_cands + n_y
    w_y_flat = np.concatenate([weights * df for df in DELTA_F])
    c_obj = np.concatenate([np.full(n_cands, 1e-6), -w_y_flat])
    lb = np.zeros(n_vars)
    ub = np.ones(n_vars)

    rows_sp = [np.zeros(n_cands, dtype=np.int32)]
    cols_sp = [np.arange(n_cands, dtype=np.int32)]
    vals_sp = [np.ones(n_cands, dtype=np.float64)]

    rows_sp.append(np.arange(1, 1 + n_y, dtype=np.int32))
    cols_sp.append(np.arange(n_cands, n_cands + n_y, dtype=np.int32))
    vals_sp.append(np.ones(n_y, dtype=np.float64))

    for m_idx, t_ppm in enumerate(DORI_TIERS):
        ci, cj = np.where(ppm_sub >= t_ppm)
        rows_sp.append((1 + m_idx * m_cells + cj).astype(np.int32))
        cols_sp.append(ci.astype(np.int32))
        vals_sp.append(np.full(ci.size, -1.0, dtype=np.float64))

    A = sp.csc_matrix(
        (np.concatenate(vals_sp), (np.concatenate(rows_sp), np.concatenate(cols_sp))),
        shape=(1 + n_y, n_vars),
    )
    row_ub = np.concatenate([np.array([float(k)]), np.zeros(n_y)])
    row_lb = np.full(1 + n_y, -np.inf)
    return c_obj, lb, ub, A, row_lb, row_ub, n_cands, m_cells


def run_highs_solver(
    ctx: dict[str, Any],
    cands: list[dict[str, Any]],
    ppm_mat: np.ndarray,
    k: int,
    time_limit_s: float = 15.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Solve Exact 0-1 MILP for area <= 350 m2 (guaranteed LP fallback if incumbent times out) or Exact LP-Relaxation Bound for > 350 m2."""
    t0 = time.perf_counter()
    area = float(ctx["meta"]["area_m2"])
    ws = ctx["ws"]

    keep = np.any(ppm_mat >= DET_PPM, axis=1)
    idx_map = np.where(keep)[0]
    ppm_sub = ppm_mat[idx_map]
    n_cands, m_cells = ppm_sub.shape
    if n_cands == 0:
        ev = evaluate_cameras([], ctx)
        ev.update({"runtime_ms": 0.1, "highs_mode": "empty", "highs_ub": 0.0, "highs_mip_gap_pct": 0.0})
        return [], ev

    exact_mode = (area <= 355.0) and (m_cells <= 1200)

    # Cap HiGHS matrix dimensions cleanly so Exact MILP finds incumbent fast (<12s) and LP solves in <2s
    if exact_mode and n_cands * m_cells > 720_000:
        target_c = max(min(n_cands, max(k * 8, 300)), 720_000 // max(1, m_cells))
        if target_c < n_cands:
            stride = np.linspace(0, n_cands - 1, target_c, dtype=int)
            idx_map = idx_map[stride]
            ppm_sub = ppm_sub[stride]
            n_cands = len(idx_map)

    if (not exact_mode) and n_cands > 450:
        stride = np.linspace(0, n_cands - 1, 450, dtype=int)
        idx_map = idx_map[stride]
        ppm_sub = ppm_sub[stride]
        n_cands = len(idx_map)

    use_agg_lp = (not exact_mode) and (m_cells > 2200)
    if use_agg_lp:
        stride_m = max(2, math.ceil(math.sqrt(m_cells / 1600.0)))
        gm = ctx["layout"].gridM
        xs, ys = ctx["xs"], ctx["ys"]
        buckets: dict[tuple[int, int], list[int]] = {}
        for j in range(m_cells):
            key = (int(ys[j] // (gm * stride_m)), int(xs[j] // (gm * stride_m)))
            buckets.setdefault(key, []).append(j)
        b_keys = list(buckets.keys())
        m_lp = len(b_keys)
        ws_lp = np.array([sum(ws[j] for j in buckets[bk]) for bk in b_keys], dtype=np.float64)
        ppm_lp = np.zeros((n_cands, m_lp), dtype=np.float32)
        for bi, bk in enumerate(b_keys):
            ppm_lp[:, bi] = ppm_sub[:, buckets[bk]].max(axis=1)
    else:
        ws_lp = ws
        ppm_lp = ppm_sub

    c_obj, lb, ub, A, row_lb, row_ub, _, _ = _build_dori_milp_matrices(ppm_lp, ws_lp, k)

    def _round_lp_primal(x_frac: np.ndarray) -> list[dict[str, Any]]:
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
        return [cands[int(idx_map[i])] for i in sel_local]

    if exact_mode:
        integrality = np.concatenate([np.ones(n_cands), np.zeros(4 * len(ws_lp))])
        rel_gap = 0.0 if area <= 90.0 else 0.0005
        res = milp(
            c=c_obj,
            integrality=integrality,
            bounds=Bounds(lb, ub),
            constraints=LinearConstraint(A, row_lb, row_ub),
            options={"time_limit": time_limit_s, "mip_rel_gap": rel_gap, "presolve": True},
        )
        if res.x is not None and np.any(res.x[:n_cands] > 0.5):
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            sel_local = [int(i) for i in np.where(res.x[:n_cands] > 0.5)[0]]
            sel_cams = [cands[int(idx_map[i])] for i in sel_local]
            ev = evaluate_cameras(sel_cams, ctx)
            db = getattr(res, "mip_dual_bound", None)
            ub_val = max(float(ev["weighted_raw"]), float(-db) + k * 1e-6) if (db is not None and math.isfinite(float(db))) else float(ev["weighted_raw"])
            gap_pct = round(float(res.mip_gap) * 100.0, 3) if getattr(res, "mip_gap", None) is not None else 0.0
            ev.update({"highs_mode": "exact_milp", "highs_ub": round(ub_val, 4), "highs_mip_gap_pct": gap_pct, "highs_status": int(res.status), "runtime_ms": round(elapsed_ms, 1)})
            return sel_cams, ev

    # LP Relaxation solve (for >350 m2 OR exact_milp fallback if B&B failed to find integer incumbent in time)
    res_lp = milp(
        c=c_obj,
        integrality=np.zeros(len(c_obj)),
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(A, row_lb, row_ub),
        options={"time_limit": max(20.0, time_limit_s), "presolve": True},
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if res_lp.x is not None and res_lp.fun is not None:
        lp_ub = max(0.0, float(-res_lp.fun) + k * 1e-6)
        sel_cams = _round_lp_primal(res_lp.x[:n_cands])
    else:
        lp_ub = float("nan")
        sel_cams = []

    ev = evaluate_cameras(sel_cams, ctx)
    if not math.isfinite(lp_ub) or lp_ub < ev["weighted_raw"]:
        lp_ub = float(ev["weighted_raw"])
    ev["highs_mode"] = "lp_fallback" if exact_mode else ("lp_relaxation_agg" if use_agg_lp else "lp_relaxation")
    ev["highs_ub"] = round(lp_ub, 4)
    ev["highs_mip_gap_pct"] = 0.0
    ev["highs_status"] = int(res_lp.status)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    return sel_cams, ev


# ---------------------------------------------------------------------------
# Google OR-Tools CP-SAT Solver
# ---------------------------------------------------------------------------
def run_ortools_cpsat(
    ctx: dict[str, Any],
    cands: list[dict[str, Any]],
    ppm_mat: np.ndarray,
    k: int,
    time_limit_s: float = 8.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Solve DORI weighted max-coverage using Google OR-Tools CP-SAT."""
    t0 = time.perf_counter()
    ws = ctx["ws"]
    keep = np.any(ppm_mat >= DET_PPM, axis=1)
    idx_map = np.where(keep)[0]
    ppm_sub = ppm_mat[idx_map]
    n_cands, m_cells = ppm_sub.shape

    if n_cands == 0:
        ev = evaluate_cameras([], ctx)
        ev.update({"runtime_ms": 0.1, "cpsat_status": "EMPTY", "cpsat_ub": 0.0})
        return [], ev

    if m_cells > 3200:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        ev = evaluate_cameras([], ctx)
        ev.update({"runtime_ms": round(elapsed_ms, 1), "cpsat_status": "skipped_scale", "cpsat_ub": float("nan")})
        return [], ev

    if n_cands * m_cells > 750_000:
        target_c = max(min(n_cands, max(k * 4, 180)), 700_000 // max(1, m_cells))
        if target_c < n_cands:
            stride_idx = np.linspace(0, n_cands - 1, target_c, dtype=int)
            idx_map = idx_map[stride_idx]
            ppm_sub = ppm_sub[stride_idx]
            n_cands = len(idx_map)

    model = cp_model.CpModel()
    x_vars = [model.NewBoolVar(f"x{i}") for i in range(n_cands)]
    model.Add(sum(x_vars) <= int(k))

    scale = 100
    obj_terms = []
    for m_idx, t_ppm in enumerate(DORI_TIERS):
        vis = ppm_sub >= t_ppm
        df = DELTA_F[m_idx]
        vis_T = vis.T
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
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    sel_cams: list[dict[str, Any]] = []
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        sel_local = [i for i in range(n_cands) if solver.BooleanValue(x_vars[i])]
        sel_cams = [cands[int(idx_map[i])] for i in sel_local]

    ev = evaluate_cameras(sel_cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    ev["cpsat_status"] = solver.StatusName(status)
    try:
        ev["cpsat_ub"] = round(float(solver.BestObjectiveBound()) / scale, 4)
    except Exception:
        ev["cpsat_ub"] = float("nan")
    return sel_cams, ev


# ---------------------------------------------------------------------------
# 4 Academic Reference Baselines (Scaled Cleanly Across All Store Sizes)
# ---------------------------------------------------------------------------
def _paper_anchor_pool(ctx: dict[str, Any], mounts: str = "mixed", max_cands: int = 450) -> list[dict[str, Any]]:
    layout: LayoutData = ctx["layout"]
    prof = dict(ctx["profile"])
    step = max(layout.gridM, 0.5)
    area = max(1.0, layout.widthM * layout.heightM)
    if area > 400.0:
        step = max(step, math.sqrt(area / 45.0))
    drop = min(0.15, layout.ceilingHeight - 1.8)
    ceil_h = layout.ceilingHeight - drop
    wall_h = min(float(prof.get("height", 2.4)), layout.ceilingHeight - 0.3)

    def build(st: float, pan_step: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if mounts != "ceiling":
            for x, y in _wall_anchors(layout.widthM, layout.heightM, st, layout.floorPolygon):
                if layout.rooms and any((not rm.monitor) and point_in_floor((x, y), rm.polygon) for rm in layout.rooms):
                    continue
                if any(o.type != "entrance" and o.elev >= wall_h - 0.08 and _distance_to_obstacle((x, y), o) < 0.12 for o in layout.obstacles):
                    continue
                for pan in range(0, 360, pan_step):
                    out.append({**prof, "x": float(x), "y": float(y), "pan": float(pan), "tilt": 20.0, "height": wall_h, "mount": "wall"})
        if mounts != "wall":
            nx = max(1, math.ceil(layout.widthM / max(1.0, st)))
            ny = max(1, math.ceil(layout.heightM / max(1.0, st)))
            poly = layout.floorPolygon or [(0.0, 0.0), (layout.widthM, 0.0), (layout.widthM, layout.heightM), (0.0, layout.heightM)]
            for ix in range(nx):
                for iy in range(ny):
                    x = layout.widthM * (ix + 0.5) / nx
                    y = layout.heightM * (iy + 0.5) / ny
                    if layout.rooms and any((not rm.monitor) and point_in_floor((x, y), rm.polygon) for rm in layout.rooms):
                        continue
                    if not all(point_in_floor((x + dx, y + dy), poly) for dx, dy in ((0, 0), (0.12, 0), (-0.12, 0), (0, 0.12), (0, -0.12))):
                        continue
                    if any(o.type != "entrance" and o.elev >= ceil_h - 0.08 and _distance_to_obstacle((x, y), o) < 0.12 for o in layout.obstacles):
                        continue
                    for pan in range(0, 360, pan_step):
                        out.append({**prof, "x": float(x), "y": float(y), "pan": float(pan), "tilt": 35.0, "height": ceil_h, "mount": "ceiling", "ceilingDrop": drop})
        return out

    cands = build(step, 30)
    if len(cands) > max_cands:
        cands = build(step * 1.4, 45)
    if len(cands) > max_cands:
        cands = [cands[math.floor(i * len(cands) / max_cands)] for i in range(max_cands)]
    return cands


def run_erdem_06(ctx: dict[str, Any], k: int, min_ppm: float = 25.0, time_limit_s: float = 10.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    t0 = time.perf_counter()
    cands = _paper_anchor_pool(ctx, mounts="mixed", max_cands=max(300, min(600, k * 14)))
    xs, ys = ctx["xs"], ctx["ys"]
    layout: LayoutData = ctx["layout"]
    vis = compute_vis2d_matrix(cands, xs, ys, ctx["obstacles"], layout.floorPolygon, min_ppm=min_ppm)
    keep = np.any(vis > 0, axis=1)
    cands = [c for c, ok in zip(cands, keep) if ok]
    vis = vis[keep]
    n_cands, m_cells = vis.shape
    if n_cands == 0:
        ev = evaluate_cameras([], ctx)
        ev["runtime_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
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
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if res.x is None:
        ev = evaluate_cameras([], ctx)
        ev["runtime_ms"] = round(elapsed_ms, 1)
        return [], ev
    x_sol = np.round(res.x[:n_cands]).astype(int)
    sel_cams = [cands[i] for i in np.where(x_sol > 0)[0]]
    ev = evaluate_cameras(sel_cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    return sel_cams, ev


def run_aziz_24(ctx: dict[str, Any], k: int, seed: int = 2026) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Aziz et al. (2024) 2D GA #3 with ROI & overlap penalty, cleanly bounded on huge stores."""
    t0 = time.perf_counter()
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
        ev = evaluate_cameras([], ctx)
        ev["runtime_ms"] = 0.1
        return [], ev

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
        flat = pop_arr.reshape(-1, 3)
        cams = [
            {**prof, "x": float(r[0]), "y": float(r[1]), "pan": float(r[2] % 360.0), "tilt": 35.0, "height": ceil_h, "mount": "ceiling", "ceilingDrop": drop}
            for r in flat
        ]
        vis = compute_vis2d_matrix(cams, g_xs, g_ys, ctx["obstacles"], layout.floorPolygon, min_ppm=None).reshape(pop_size, k, gm_cells)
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
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    ev = evaluate_cameras(sel_cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    return sel_cams, ev


def run_kim_19(ctx: dict[str, Any], k: int, seed: int = 2026) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Kim et al. (2019) Semantic-Cost GA maximizing WVCR along perimeter wall anchors."""
    t0 = time.perf_counter()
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

    sel_cams = [
        {**prof, "id": f"KIM-{j + 1:02d}", "x": anchors[int(best_chrom[j, 0])][0], "y": anchors[int(best_chrom[j, 0])][1], "pan": angles[int(best_chrom[j, 1])], "tilt": 20.0, "height": wall_h, "mount": "wall"}
        for j in range(k)
    ]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    ev = evaluate_cameras(sel_cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    return sel_cams, ev


def run_wang_13(ctx: dict[str, Any], k: int, Q0: float = 0.1, E0: float = 1.8) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Wang et al. (Sensors 2013) Anisotropic Sensing + Clarabel l1-SOCP (<= 350 m2 only)."""
    t0 = time.perf_counter()
    area = float(ctx["meta"]["area_m2"])
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]
    if area > 355.0 or len(xs) > 1500:
        ev = evaluate_cameras([], ctx)
        ev["runtime_ms"] = 0.0
        ev["skipped_reason"] = "SOCP_OOM_limit"
        return [], ev

    cands = _paper_anchor_pool(ctx, mounts="mixed", max_cands=550)
    layout: LayoutData = ctx["layout"]
    B_full = compute_wang_q_matrix(cands, xs, ys, ctx["obstacles"], layout.floorPolygon, occlusion_mode="2d", target_height=layout.targetHeight)
    keep = np.any(B_full >= Q0, axis=1)
    cands = [c for c, ok in zip(cands, keep) if ok]
    B = B_full[keep].T
    if B.shape[1] == 0:
        ev = evaluate_cameras([], ctx)
        ev["runtime_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        return [], ev

    z_star = _solve_wang_socp(B, ws, Q0=Q0, E0=E0)
    ranked = np.argsort(-z_star)
    sel_idx = [int(i) for i in ranked[:k]]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    sel_cams = [{**cands[i], "id": f"WANG-{j + 1:02d}"} for j, i in enumerate(sel_idx)]
    ev = evaluate_cameras(sel_cams, ctx)
    ev["runtime_ms"] = round(elapsed_ms, 1)
    return sel_cams, ev


# ---------------------------------------------------------------------------
# Cached Min-K Sizing Comparison (25x faster using shared precomputed PPM!)
# ---------------------------------------------------------------------------
def run_min_k_pair(ctx: dict[str, Any], k_max: int) -> dict[str, Any]:
    """Find minimum K meeting Red >= 95% & Yellow >= 80% (and Hand >= 80% for dual-height)."""
    out: dict[str, Any] = {}
    layout: LayoutData = ctx["layout"]
    xs, ys, ws = ctx["xs"], ctx["ys"], ctx["ws"]

    for dual in (False, True):
        key = "dual" if dual else "face"
        t0 = time.perf_counter()
        cands = build_candidate_pool(ctx, k_max, dual_height=dual, max_pairs=1_500_000, max_cands_hard=2200)
        pf = compute_ppm_chunked(cands, xs, ys, ctx["obstacles"], 1.6, layout.floorPolygon)
        keep = np.any(pf > 0, axis=1)
        cands = [c for c, ok in zip(cands, keep) if ok]
        pf = pf[keep]
        ph = compute_ppm_chunked(cands, xs, ys, ctx["obstacles"], 1.0, layout.floorPolygon) if dual else None

        win_k = k_max
        win_ev: dict[str, Any] = {}
        met = False
        for k_try in range(1, k_max + 1):
            cams = _solve_opticam_vec(cands, pf, ph, xs, ys, ws, k_try, algorithm="kpi_hybrid", dual_height=dual)
            ev = evaluate_cameras(cams, ctx)
            ok = ev["all3_pass"] if dual else ev["ry_pass"]
            win_k = k_try
            win_ev = ev
            if ok:
                met = True
                break
        out[key] = {
            "min_k": win_k,
            "k_max": k_max,
            "met_targets": met,
            "red_pct": win_ev.get("red_pct", 0.0),
            "yellow_pct": win_ev.get("yellow_pct", 0.0),
            "hand_pct": win_ev.get("hand_pct", 0.0),
            "head_only_pct": win_ev.get("head_only_pct", 0.0),
            "weighted_pct": win_ev.get("weighted_pct", 0.0),
            "runtime_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }
    return out
