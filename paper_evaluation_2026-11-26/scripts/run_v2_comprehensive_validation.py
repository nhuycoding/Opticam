"""Phase 5 (v2): Full constant audit, 1% Yellow/Hand threshold proofs, parameter fine-tuning, 5x24 & 5x50 validation."""
from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import binomtest, spearmanr, wilcoxon

SCRIPTS_DIR = Path(__file__).resolve().parent
EVAL_DIR = SCRIPTS_DIR.parent
DATA_DIR = EVAL_DIR / "data"
ROOT = EVAL_DIR.parents[1]
SCRATCH_RUNNER = Path(
    r"C:\Users\ADMIN\.gemini\antigravity\brain\52259b16-8460-40b2-a68e-f9114b9687cd\scratch\v2_ts_runner.cjs"
)
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from v2_multiscale_generator import (
    all_preset_files,
    default_eval_ks,
    default_preset_k,
    generate_large_supermarket,
    generate_mid_minimart,
    generate_small_variant,
    generate_unseen_cohort,
    load_all_24_presets,
    perturb_preset_layout,
)


def _call_ts_runner(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        in_p = td_p / "input.json"
        out_p = td_p / "output.json"
        in_p.write_text(json.dumps(items), encoding="utf-8")
        proc = subprocess.run(
            ["node", str(SCRATCH_RUNNER), "run", str(in_p), str(out_p)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        if proc.stderr.strip():
            print(f"  [node stderr] {proc.stderr.strip()[:200]}", flush=True)
        return json.loads(out_p.read_text(encoding="utf-8"))


def _tost_paired(diffs: np.ndarray, margin: float) -> dict[str, Any]:
    mean_d = float(np.mean(diffs))
    std_d = float(np.std(diffs, ddof=1)) if len(diffs) > 1 else 0.0
    try:
        p1 = 1.0 if np.all(np.abs(diffs + margin) < 1e-12) else float(wilcoxon(diffs + margin, alternative="greater", zero_method="zsplit").pvalue)
    except Exception:
        p1 = 1.0
    try:
        p2 = 1.0 if np.all(np.abs(diffs - margin) < 1e-12) else float(wilcoxon(diffs - margin, alternative="less", zero_method="zsplit").pvalue)
    except Exception:
        p2 = 1.0
    p_tost = max(p1, p2)
    return {
        "mean_diff": round(mean_d, 4),
        "std_diff": round(std_d, 4),
        "margin": margin,
        "p_tost": round(p_tost, 5),
        "equivalent_p05": bool(p_tost < 0.05),
    }


def _bootstrap_ci(vals: np.ndarray, n_boot: int = 2000, seed: int = 42) -> tuple[float, float]:
    if len(vals) == 0:
        return (0.0, 0.0)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n_boot, len(vals)))
    means = vals[idx].mean(axis=1)
    return (round(float(np.percentile(means, 2.5)), 3), round(float(np.percentile(means, 97.5)), 3))


def _paired_wilcoxon_stats(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    """Paired stats of b vs a (diff = b - a)."""
    d = b - a
    n_pos = int(np.sum(d > 1e-9))
    n_neg = int(np.sum(d < -1e-9))
    n_tie = int(len(d) - n_pos - n_neg)
    mean_d = float(np.mean(d))
    try:
        res = wilcoxon(d, zero_method="zsplit")
        p_val = float(res.pvalue)
    except Exception:
        p_val = 1.0
    nz = np.abs(d[np.abs(d) > 1e-9])
    if len(nz) > 0:
        ranks = np.argsort(np.argsort(nz)) + 1.0
        r_plus = float(np.sum(ranks[d[np.abs(d) > 1e-9] > 0]))
        r_minus = float(np.sum(ranks[d[np.abs(d) > 1e-9] < 0]))
        rank_bis = (r_plus - r_minus) / max(1.0, r_plus + r_minus)
    else:
        rank_bis = 0.0
    return {
        "mean_diff": round(mean_d, 4),
        "win_tie_loss": f"{n_pos}/{n_tie}/{n_neg}",
        "p_value": float(p_val),
        "rank_biserial": round(rank_bis, 4),
        "ci95_diff": _bootstrap_ci(d),
    }


def _holm_adjust(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [1.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, pvals[idx] * (m - rank))
        running = max(running, val)
        adj[idx] = running
    return adj


def run_part_a_audit() -> dict[str, Any]:
    print("[Part A] Running Static Constant Audit (CRAVED OLS + BOM cable + DORI/Solver inventory)...", flush=True)
    proc = subprocess.run(["node", str(SCRATCH_RUNNER), "audit"], cwd=str(ROOT), capture_output=True, text=True, check=True)
    audit_raw = json.loads(proc.stdout)
    goods = audit_raw["goodsCatalog"]

    # OLS fit of CRAVED (C, R, A, V, E, D) -> wmax across 16 goods items
    X = np.array([[g["craved"][ax] for ax in ("c", "r", "a", "v", "e", "d")] for g in goods], dtype=np.float64)
    y = np.array([g["wmax"] for g in goods], dtype=np.float64)
    X_aug = np.column_stack([np.ones(len(goods)), X])
    beta, *_ = np.linalg.lstsq(X_aug, y, rcond=None)
    y_hat = X_aug @ beta
    ss_res = float(np.sum((y - y_hat) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / max(1e-12, ss_tot)
    rmse = math.sqrt(ss_res / len(goods))
    max_abs_err = float(np.max(np.abs(y - y_hat)))
    rho, rho_p = spearmanr(X.mean(axis=1), y)

    # Also test simple equal-weight linear scaling: w_est = 1.0 + 0.78 * mean(CRAVED - 1)
    cr_mean = X.mean(axis=1)
    beta_mean, *_ = np.linalg.lstsq(np.column_stack([np.ones(len(goods)), cr_mean]), y, rcond=None)
    yhat_mean = beta_mean[0] + beta_mean[1] * cr_mean
    r2_mean = 1.0 - float(np.sum((y - yhat_mean) ** 2)) / max(1e-12, ss_tot)
    rmse_mean = math.sqrt(float(np.mean((y - yhat_mean) ** 2)))

    # BOM audit across 24 presets
    p24 = load_all_24_presets()
    bom_items = []
    for fname, raw in p24:
        pk = default_preset_k(fname, raw)
        bom_items.append({
            "name": fname,
            "raw": raw,
            "presetK": pk,
            "minKMax": pk,
            "ks": [pk],
            "configs": [{"id": "base", "dualHeight": True, "ks": [pk]}],
        })
    bom_res = _call_ts_runner(bom_items)
    bom_summary = []
    for r in bom_res:
        ev = r["configs"]["base"]["byK"][str(r["presetK"])]
        area = r["widthM"] * r["heightM"]
        perim = 2 * (r["widthM"] + r["heightM"])
        bom_summary.append({
            "name": r["name"],
            "areaM2": round(area, 1),
            "perimM": round(perim, 1),
            "k": ev["k"],
            "totalCableM": ev["totalCableM"],
            "cablePerCamM": round(ev["totalCableM"] / max(1, ev["k"]), 2),
            "totalCostM_Vnd": round(ev["totalCostVnd"] / 1e6, 2),
        })

    res = {
        "craved_ols": {
            "n_items": len(goods),
            "intercept": round(float(beta[0]), 4),
            "axis_weights_craved": {ax: round(float(w), 4) for ax, w in zip(("C", "R", "A", "V", "E", "D"), beta[1:])},
            "r2_6axis": round(r2, 4),
            "rmse_6axis": round(rmse, 4),
            "max_abs_err": round(max_abs_err, 4),
            "r2_mean_craved": round(r2_mean, 4),
            "rmse_mean_craved": round(rmse_mean, 4),
            "mean_craved_slope": round(float(beta_mean[1]), 4),
            "spearman_rho": round(float(rho), 4),
            "spearman_p": float(rho_p),
            "residuals": [
                {"id": g["id"], "category": g["category"], "wmax": g["wmax"], "pred": round(float(yh), 3), "err": round(float(g["wmax"] - yh), 3)}
                for g, yh in zip(goods, y_hat)
            ],
        },
        "bom_24_presets": {
            "mean_cable_per_cam_m": round(float(np.mean([b["cablePerCamM"] for b in bom_summary])), 2),
            "min_cable_per_cam_m": round(float(np.min([b["cablePerCamM"] for b in bom_summary])), 2),
            "max_cable_per_cam_m": round(float(np.max([b["cablePerCamM"] for b in bom_summary])), 2),
            "slack_m": 3.0,
            "margin_mult": 1.10,
            "items": bom_summary,
        },
        "dualHeightDefaults": audit_raw["dualHeightDefaults"],
    }
    (DATA_DIR / "v2_constants_audit.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"  CRAVED OLS R^2={res['craved_ols']['r2_6axis']} (RMSE={res['craved_ols']['rmse_6axis']}), mean slope={res['craved_ols']['mean_craved_slope']}", flush=True)
    print(f"  BOM 24 presets: cable/cam = {res['bom_24_presets']['mean_cable_per_cam_m']} m (range {res['bom_24_presets']['min_cable_per_cam_m']}-{res['bom_24_presets']['max_cable_per_cam_m']} m)", flush=True)
    return res


def _kneedle_elbow(xs: np.ndarray, ys: np.ndarray) -> float:
    x0, x1 = float(xs[0]), float(xs[-1])
    y_min, y_max = float(np.min(ys)), float(np.max(ys))
    if y_max - y_min < 1e-9 or x1 - x0 < 1e-9:
        return float(xs[len(xs) // 2])
    xn = (xs - x0) / (x1 - x0)
    yn = (ys - y_min) / (y_max - y_min)
    p0 = np.array([xn[0], yn[0]])
    p1 = np.array([xn[-1], yn[-1]])
    v = p1 - p0
    v_len = float(np.linalg.norm(v)) + 1e-12
    best_i, best_d = 0, -1e9
    for i in range(len(xs)):
        pt = np.array([xn[i], yn[i]])
        # Lower convex curve: distance below diagonal secant
        d = -float((v[0] * (pt[1] - p0[1]) - v[1] * (pt[0] - p0[0])) / v_len)
        if d > best_d:
            best_d = d
            best_i = i
    return float(xs[best_i])


def _kneedle_curve_values(xs: np.ndarray, ys: np.ndarray) -> list[float]:
    x0, x1 = float(xs[0]), float(xs[-1])
    y_min, y_max = float(np.min(ys)), float(np.max(ys))
    if y_max - y_min < 1e-9 or x1 - x0 < 1e-9:
        return [0.0] * len(xs)
    xn = (xs - x0) / (x1 - x0)
    yn = (ys - y_min) / (y_max - y_min)
    p0 = np.array([xn[0], yn[0]])
    p1 = np.array([xn[-1], yn[-1]])
    v = p1 - p0
    v_len = float(np.linalg.norm(v)) + 1e-12
    return [round(-float((v[0] * (yn[i] - p0[1]) - v[1] * (xn[i] - p0[0])) / v_len), 4) for i in range(len(xs))]


def run_part_b_thresholds() -> dict[str, Any]:
    print("[Part B] Proving tau_Yellow (70-95%) & tau_Hand (65-95%) 1% curves across Presets + Unseen cohort...", flush=True)
    p24 = load_all_24_presets()
    small_mid_24 = [(fn, raw) for fn, raw in p24 if raw["widthM"] * raw["heightM"] <= 400]
    tune_unseen = generate_unseen_cohort(0, seed0=9001, n_stores=30)
    unseen_sm = [(fn, raw, pk, ks, cmin, mmax) for fn, raw, pk, ks, cmin, mmax in tune_unseen if raw["widthM"] * raw["heightM"] <= 400]

    items_24 = []
    for fn, raw in small_mid_24:
        pk = default_preset_k(fn, raw)
        mmax = max(9, pk + 4)
        items_24.append({
            "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax, "ks": list(range(1, mmax + 1)),
            "configs": [{"id": "base", "dualHeight": True, "handTarget": 80, "computeMinK": True, "minKMax": mmax}],
        })

    items_un = []
    for fn, raw, pk, ks, cmin, mmax in unseen_sm:
        mmax2 = max(9, pk + 4)
        items_un.append({
            "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax2, "ks": list(range(1, mmax2 + 1)),
            "configs": [{"id": "base", "dualHeight": True, "handTarget": 80, "computeMinK": True, "minKMax": mmax2}],
        })

    res_24 = _call_ts_runner(items_24)
    res_un = _call_ts_runner(items_un)

    def analyze_yellow(res_list: list[dict[str, Any]]) -> dict[str, Any]:
        tys = list(range(70, 96))
        rows = []
        raw_mk: dict[int, np.ndarray] = {}
        for ty in tys:
            mks, uncovs, infeas = [], [], []
            for item in res_list:
                byk = item["configs"]["base"]["byK"]
                sorted_ks = sorted(int(k) for k in byk.keys())
                hit = next((k for k in sorted_ks if byk[str(k)]["red"] >= 95.0 and byk[str(k)]["yellow"] >= ty), None)
                mmax = sorted_ks[-1]
                mk = hit if hit is not None else (mmax + 1)
                ev = byk[str(hit if hit is not None else mmax)]
                mks.append(mk)
                uncovs.append(ev["yelUncovM2"])
                infeas.append(100.0 if hit is None else 0.0)
            raw_mk[ty] = np.array(mks, dtype=np.float64)
            rows.append({
                "tau_yellow": ty,
                "mean_min_k": round(float(np.mean(mks)), 3),
                "mean_uncov_yellow_m2": round(float(np.mean(uncovs)), 3),
                "max_uncov_yellow_m2": round(float(np.max(uncovs)), 3),
                "pct_infeasible": round(float(np.mean(infeas)), 1),
            })
        xs = np.array(tys, dtype=np.float64)
        mk_arr = np.array([r["mean_min_k"] for r in rows])
        uv_arr = np.array([r["mean_uncov_yellow_m2"] for r in rows])
        knees = _kneedle_curve_values(xs, mk_arr)
        jcost = 0.5 * (mk_arr - mk_arr.min()) / max(1e-9, mk_arr.max() - mk_arr.min()) + 0.5 * (uv_arr - uv_arr.min()) / max(1e-9, uv_arr.max() - uv_arr.min())
        for i, r in enumerate(rows):
            r["kneedle_elbow"] = knees[i]
            r["joint_cost_risk"] = round(float(jcost[i]), 4)
        elbow_ty = rows[int(np.argmax(knees))]["tau_yellow"]
        joint_ty = rows[int(np.argmin(jcost))]["tau_yellow"]
        tost_80_vs_joint = _tost_paired(raw_mk[80] - raw_mk[joint_ty], margin=0.25)
        tost_80_vs_elbow = _tost_paired(raw_mk[80] - raw_mk[elbow_ty], margin=0.25)
        return {
            "curve": rows,
            "kneedle_elbow_tau_yellow": elbow_ty,
            "joint_cost_min_tau_yellow": joint_ty,
            "tost_80_vs_joint": tost_80_vs_joint,
            "tost_80_vs_elbow": tost_80_vs_elbow,
        }

    def analyze_hand(res_list: list[dict[str, Any]]) -> dict[str, Any]:
        ths = list(range(65, 96))
        rows = []
        raw_mk: dict[int, np.ndarray] = {}
        for th in ths:
            mks, hos, hcovs, infeas = [], [], [], []
            for item in res_list:
                byk = item["configs"]["base"]["byK"]
                sorted_ks = sorted(int(k) for k in byk.keys())
                hit = next((k for k in sorted_ks if byk[str(k)]["red"] >= 95.0 and byk[str(k)]["yellow"] >= 80.0 and byk[str(k)]["hand"] >= th), None)
                mmax = sorted_ks[-1]
                mk = hit if hit is not None else (mmax + 1)
                ev = byk[str(hit if hit is not None else mmax)]
                mks.append(mk)
                hos.append(ev["headOnlyPct"])
                hcovs.append(ev["hand"])
                infeas.append(100.0 if hit is None else 0.0)
            raw_mk[th] = np.array(mks, dtype=np.float64)
            rows.append({
                "tau_hand": th,
                "mean_min_k": round(float(np.mean(mks)), 3),
                "mean_hand_pct": round(float(np.mean(hcovs)), 2),
                "mean_head_only_pct": round(float(np.mean(hos)), 2),
                "pct_infeasible": round(float(np.mean(infeas)), 1),
            })
        xs = np.array(ths, dtype=np.float64)
        mk_arr = np.array([r["mean_min_k"] for r in rows])
        ho_arr = np.array([r["mean_head_only_pct"] for r in rows])
        knees = _kneedle_curve_values(xs, mk_arr)
        jcost = 0.5 * (mk_arr - mk_arr.min()) / max(1e-9, mk_arr.max() - mk_arr.min()) + 0.5 * (ho_arr - ho_arr.min()) / max(1e-9, ho_arr.max() - ho_arr.min())
        for i, r in enumerate(rows):
            r["kneedle_elbow"] = knees[i]
            r["joint_cost_risk"] = round(float(jcost[i]), 4)
        elbow_th = rows[int(np.argmax(knees))]["tau_hand"]
        joint_th = rows[int(np.argmin(jcost))]["tau_hand"]
        tost_80_vs_joint = _tost_paired(raw_mk[80] - raw_mk[joint_th], margin=0.25)
        tost_80_vs_elbow = _tost_paired(raw_mk[80] - raw_mk[elbow_th], margin=0.25)
        return {
            "curve": rows,
            "kneedle_elbow_tau_hand": elbow_th,
            "joint_cost_min_tau_hand": joint_th,
            "tost_80_vs_joint": tost_80_vs_joint,
            "tost_80_vs_elbow": tost_80_vs_elbow,
        }

    out = {
        "yellow_23_presets": analyze_yellow(res_24),
        "yellow_tune_unseen": analyze_yellow(res_un),
        "hand_23_presets": analyze_hand(res_24),
        "hand_tune_unseen": analyze_hand(res_un),
    }
    (DATA_DIR / "v2_tkpi_yellow_hand.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    with open(DATA_DIR / "v2_tkpi_yellow_1pct.csv", "w", newline="", encoding="utf-8") as f:
        rows = out["yellow_tune_unseen"]["curve"]
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(DATA_DIR / "v2_tkpi_hand_1pct.csv", "w", newline="", encoding="utf-8") as f:
        rows = out["hand_tune_unseen"]["curve"]
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"  Yellow: presets elbow={out['yellow_23_presets']['kneedle_elbow_tau_yellow']}% joint={out['yellow_23_presets']['joint_cost_min_tau_yellow']}%, unseen elbow={out['yellow_tune_unseen']['kneedle_elbow_tau_yellow']}% joint={out['yellow_tune_unseen']['joint_cost_min_tau_yellow']}%", flush=True)
    print(f"  Hand:   presets elbow={out['hand_23_presets']['kneedle_elbow_tau_hand']}% joint={out['hand_23_presets']['joint_cost_min_tau_hand']}%, unseen elbow={out['hand_tune_unseen']['kneedle_elbow_tau_hand']}% joint={out['hand_tune_unseen']['joint_cost_min_tau_hand']}%", flush=True)
    return out


def _summarize_config_run(res_list: list[dict[str, Any]], cfg_id: str, hand_target: float = 80.0) -> dict[str, Any]:
    reds, yels, hands, hos, wps, mks, kpi_ry, kpi_all, min_dists, ms_list = [], [], [], [], [], [], [], [], [], []
    for item in res_list:
        pk = item["presetK"]
        byk = item["configs"][cfg_id]["byK"]
        ev_pk = byk[str(pk)]
        reds.append(ev_pk["red"])
        yels.append(ev_pk["yellow"])
        hands.append(ev_pk["hand"])
        hos.append(ev_pk["headOnlyPct"])
        wps.append(ev_pk["weightedPct"])
        kpi_ry.append(100.0 if ev_pk["kpiPassRY"] else 0.0)
        kpi_all.append(100.0 if (ev_pk["red"] >= 95.0 and ev_pk["yellow"] >= 80.0 and ev_pk["hand"] >= hand_target) else 0.0)
        min_dists.append(ev_pk["minPairDist"])
        ms_list.append(ev_pk["ms"])
        sorted_ks = sorted(int(k) for k in byk.keys())
        if len(sorted_ks) >= 4 and sorted_ks[0] == 1:
            hit = next((k for k in sorted_ks if byk[str(k)]["red"] >= 95.0 and byk[str(k)]["yellow"] >= 80.0 and byk[str(k)]["hand"] >= hand_target), None)
            mks.append(hit if hit is not None else (sorted_ks[-1] + 1))
    return {
        "cfg_id": cfg_id,
        "mean_red": round(float(np.mean(reds)), 2),
        "mean_yellow": round(float(np.mean(yels)), 2),
        "mean_hand": round(float(np.mean(hands)), 2),
        "mean_head_only": round(float(np.mean(hos)), 2),
        "mean_weighted_pct": round(float(np.mean(wps)), 2),
        "kpi_ry_pass_pct": round(float(np.mean(kpi_ry)), 1),
        "kpi_all_pass_pct": round(float(np.mean(kpi_all)), 1),
        "mean_min_k": round(float(np.mean(mks)), 3) if mks else None,
        "min_pair_dist": round(float(np.mean([d for d in min_dists if d < 900])), 2),
        "mean_ms": round(float(np.mean(ms_list)), 1),
    }


def run_part_c_sweep() -> dict[str, Any]:
    print("[Part C] Running coordinated fine-tuning sweeps on 24 Presets + Tune Unseen (30)...", flush=True)
    p24 = load_all_24_presets()
    tune_unseen = generate_unseen_cohort(0, seed0=9001, n_stores=30)

    # Candidate configs for Stage 1 (DualHeight + AisleAnchors + HeadOnly) and Stage 2 (KPI Hinges)
    sweep_cfgs: list[dict[str, Any]] = [
        {"id": "00_base_cur", "aisleAnchors": False, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.80, "lambdaHand": 0.50, "lambdaHeadOnly": 0.0, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "01_aisle_only", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.80, "lambdaHand": 0.50, "lambdaHeadOnly": 0.0, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "02_ho035", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.80, "lambdaHand": 0.50, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "03_ho070", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.80, "lambdaHand": 0.50, "lambdaHeadOnly": 0.70, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "04_yfs65_lam75_ho35", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.65, "lambdaHand": 0.75, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "05_yfs60_lam85_ho50", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.60, "yellowFaceShare": 0.60, "lambdaHand": 0.85, "lambdaHeadOnly": 0.50, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "06_yfs70_lam85_ho35", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.70, "lambdaHand": 0.85, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "07_yfs70_lam100_ho50", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.70, "lambdaHand": 1.00, "lambdaHeadOnly": 0.50, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "08_yfs55_lam100_ho70", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.55, "yellowFaceShare": 0.55, "lambdaHand": 1.00, "lambdaHeadOnly": 0.70, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "09_minW35_yfs65_ho50", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.65, "lambdaHand": 0.85, "lambdaHeadOnly": 0.50, "minWeightForHandCheck": 3.5}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.67}},
        {"id": "10_hinge_10_05_50", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.65, "lambdaHand": 0.85, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.0, "lambdaYel": 0.50, "stage1Frac": 0.50}},
        {"id": "11_hinge_20_10_67", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.65, "lambdaHand": 0.85, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 2.0, "lambdaYel": 1.00, "stage1Frac": 0.67}},
        {"id": "12_hinge_15_075_50", "aisleAnchors": True, "dualConfig": {"redFaceShare": 0.65, "yellowFaceShare": 0.65, "lambdaHand": 0.85, "lambdaHeadOnly": 0.35, "minWeightForHandCheck": 3.0}, "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75, "stage1Frac": 0.50}},
    ]

    def build_items(dataset: list[tuple[str, dict[str, Any], int, list[int], bool, int]]) -> list[dict[str, Any]]:
        out = []
        for fn, raw, pk, ks, cmin, mmax in dataset:
            out.append({
                "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax, "ks": ks,
                "configs": [{**c, "dualHeight": True, "handTarget": 80, "computeMinK": cmin, "minKMax": mmax} for c in sweep_cfgs],
            })
        return out

    p24_tups = [(fn, raw, default_preset_k(fn, raw), *default_eval_ks(fn, raw)) for fn, raw in p24]
    res_p24 = _call_ts_runner(build_items(p24_tups))
    res_tu = _call_ts_runner(build_items(tune_unseen))

    rows_stage1 = []
    for c in sweep_cfgs:
        cid = c["id"]
        s_p24 = _summarize_config_run(res_p24, cid, 80.0)
        s_tu = _summarize_config_run(res_tu, cid, 80.0)
        rows_stage1.append({
            "cfg_id": cid,
            "p24_red": s_p24["mean_red"], "p24_yel": s_p24["mean_yellow"], "p24_hand": s_p24["mean_hand"],
            "p24_headOnly": s_p24["mean_head_only"], "p24_W": s_p24["mean_weighted_pct"],
            "p24_kpiRY": s_p24["kpi_ry_pass_pct"], "p24_kpiAll": s_p24["kpi_all_pass_pct"], "p24_minK": s_p24["mean_min_k"],
            "tu_red": s_tu["mean_red"], "tu_yel": s_tu["mean_yellow"], "tu_hand": s_tu["mean_hand"],
            "tu_headOnly": s_tu["mean_head_only"], "tu_W": s_tu["mean_weighted_pct"],
            "tu_kpiRY": s_tu["kpi_ry_pass_pct"], "tu_kpiAll": s_tu["kpi_all_pass_pct"], "tu_minK": s_tu["mean_min_k"],
        })

    # Stage 3: High-K dispersion sweep on large presets + large tune stores (K >= 16..100)
    large_tups = [t for t in p24_tups if t[1]["widthM"] * t[1]["heightM"] >= 200] + [t for t in tune_unseen if t[1]["widthM"] * t[1]["heightM"] >= 200]
    spread_cfgs = [
        {"id": "sp0_cur_045_058_035", "solverParams": {"crowdRadiusK": 0.45, "hardSepFactor": 0.58, "crowdWeight": 0.35, "distBonusW": 0.25}},
        {"id": "sp1_loose_035_040_015", "solverParams": {"crowdRadiusK": 0.35, "hardSepFactor": 0.40, "crowdWeight": 0.15, "distBonusW": 0.10}},
        {"id": "sp2_tight_055_070_055", "solverParams": {"crowdRadiusK": 0.55, "hardSepFactor": 0.70, "crowdWeight": 0.55, "distBonusW": 0.35}},
        {"id": "sp3_mod_045_058_020", "solverParams": {"crowdRadiusK": 0.45, "hardSepFactor": 0.58, "crowdWeight": 0.20, "distBonusW": 0.20}},
        {"id": "sp4_no_spread_0_0_0", "solverParams": {"crowdRadiusK": 0.001, "hardSepFactor": 0.0, "crowdWeight": 0.0, "distBonusW": 0.0}},
    ]
    large_items = [
        {
            "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax, "ks": ks,
            "configs": [{**scfg, "aisleAnchors": True, "dualHeight": True, "handTarget": 80, "ks": ks, "computeMinK": False} for scfg in spread_cfgs],
        }
        for fn, raw, pk, ks, cmin, mmax in large_tups
    ]
    res_large = _call_ts_runner(large_items)
    rows_spread = []
    for scfg in spread_cfgs:
        cid = scfg["id"]
        min_ps, uniq_ratios, wps, reds, hands, hos, mss = [], [], [], [], [], [], []
        for item in res_large:
            pk = item["presetK"]
            ev = item["configs"][cid]["byK"][str(pk)]
            min_ps.append(ev["minPairDist"])
            uniq_ratios.append(ev["uniqueXY"] / max(1, ev["k"]))
            wps.append(ev["weightedPct"])
            reds.append(ev["red"])
            hands.append(ev["hand"])
            hos.append(ev["headOnlyPct"])
            mss.append(ev["ms"])
        rows_spread.append({
            "cfg_id": cid,
            "mean_W": round(float(np.mean(wps)), 2),
            "mean_red": round(float(np.mean(reds)), 2),
            "mean_hand": round(float(np.mean(hands)), 2),
            "mean_headOnly": round(float(np.mean(hos)), 2),
            "mean_minPairM": round(float(np.mean(min_ps)), 2),
            "worst_minPairM": round(float(np.min(min_ps)), 2),
            "unique_xy_pct": round(float(np.mean(uniq_ratios)) * 100.0, 1),
            "mean_ms": round(float(np.mean(mss)), 1),
        })

    out = {"stage1_2_sweep": rows_stage1, "stage3_highk_spread": rows_spread, "configs_meta": sweep_cfgs}
    (DATA_DIR / "v2_tuning_sweep.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    with open(DATA_DIR / "v2_tuning_sweep.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_stage1[0].keys()))
        w.writeheader()
        w.writerows(rows_stage1)

    print("  Stage 1-2 Top Sweep Summary:", flush=True)
    for r in rows_stage1:
        print(f"    {r['cfg_id']:22s} | P24: AllKPI={r['p24_kpiAll']:5.1f}% RY={r['p24_kpiRY']:5.1f}% Hand={r['p24_hand']:5.1f}% HO={r['p24_headOnly']:4.1f}% W={r['p24_W']:5.2f}% minK={r['p24_minK']} | TU: AllKPI={r['tu_kpiAll']:5.1f}% Hand={r['tu_hand']:5.1f}% HO={r['tu_headOnly']:4.1f}% minK={r['tu_minK']}", flush=True)
    print("  Stage 3 High-K Spread Summary:", flush=True)
    for r in rows_spread:
        print(f"    {r['cfg_id']:22s} | W={r['mean_W']:5.2f}% Red={r['mean_red']:5.1f}% Hand={r['mean_hand']:5.1f}% minPair={r['mean_minPairM']:4.2f}m (worst {r['worst_minPairM']:4.2f}m) uniq={r['unique_xy_pct']:5.1f}% ms={r['mean_ms']}", flush=True)
    return out


def run_part_d_validate(winner_id: str | None = None) -> dict[str, Any]:
    sweep_data = json.loads((DATA_DIR / "v2_tuning_sweep.json").read_text(encoding="utf-8"))
    meta_by_id = {c["id"]: c for c in sweep_data["configs_meta"]}
    if winner_id is None:
        # Auto-select under Zero-KPI-Regression Pareto rule
        base_row = next(r for r in sweep_data["stage1_2_sweep"] if r["cfg_id"] == "00_base_cur")
        eligible = [
            r for r in sweep_data["stage1_2_sweep"]
            if r["p24_kpiRY"] >= base_row["p24_kpiRY"] - 0.1
            and r["tu_kpiRY"] >= base_row["tu_kpiRY"] - 0.1
            and (r["p24_minK"] - base_row["p24_minK"]) <= 0.25
            and (r["tu_minK"] - base_row["tu_minK"]) <= 0.25
        ]
        if not eligible:
            eligible = sweep_data["stage1_2_sweep"]
        winner_row = max(
            eligible,
            key=lambda r: (
                round(r["tu_kpiAll"] + r["p24_kpiAll"], 1),
                round(-(r["tu_headOnly"] + r["p24_headOnly"]), 2),
                round(r["tu_hand"] + r["p24_hand"], 2),
                round(r["tu_W"] + r["p24_W"], 2),
            ),
        )
        winner_id = winner_row["cfg_id"]

    winner_cfg = meta_by_id[winner_id]
    base_cfg = meta_by_id["00_base_cur"]
    print(f"[Part D] Validating Base ('00_base_cur') vs Tuned ('{winner_id}') on 5x24 Preset Folds & 5x50 Multi-Scale Unseen Cohorts...", flush=True)
    print(f"  Winner params: {winner_cfg}", flush=True)

    p24 = load_all_24_presets()

    def build_eval_pair(dataset: list[tuple[str, dict[str, Any], int, list[int], bool, int]]) -> list[dict[str, Any]]:
        out = []
        for fn, raw, pk, ks, cmin, mmax in dataset:
            out.append({
                "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax, "ks": ks,
                "configs": [
                    {**base_cfg, "id": "base", "dualHeight": True, "handTarget": 80, "computeMinK": cmin, "minKMax": mmax},
                    {**winner_cfg, "id": "tuned", "dualHeight": True, "handTarget": 80, "computeMinK": cmin, "minKMax": mmax},
                ],
            })
        return out

    # 0. Clean 24 presets
    p24_tups = [(fn, raw, default_preset_k(fn, raw), *default_eval_ks(fn, raw)) for fn, raw in p24]
    clean_24_res = _call_ts_runner(build_eval_pair(p24_tups))

    # 1. 5 folds x 24 presets = 120 runs
    folds_summary = []
    pooled_folds_items = []
    for fold in range(1, 6):
        fold_tups = []
        for idx, (fn, raw) in enumerate(p24):
            praw = perturb_preset_layout(fn, raw, fold=fold, seed=5000 + fold * 100 + idx)
            pk = default_preset_k(fn, praw)
            ks, cmin, mmax = default_eval_ks(fn, praw)
            fold_tups.append((f"fold{fold}_{fn}", praw, pk, ks, cmin, mmax))
        f_res = _call_ts_runner(build_eval_pair(fold_tups))
        pooled_folds_items.extend(f_res)
        sb = _summarize_config_run(f_res, "base", 80.0)
        st = _summarize_config_run(f_res, "tuned", 80.0)
        folds_summary.append({"fold": fold, "base": sb, "tuned": st})
        print(f"  Fold {fold}/5 (24 stores): Base[AllKPI={sb['kpi_all_pass_pct']}% Hand={sb['mean_hand']}% HO={sb['mean_head_only']}% W={sb['mean_weighted_pct']}%] -> Tuned[AllKPI={st['kpi_all_pass_pct']}% Hand={st['mean_hand']}% HO={st['mean_head_only']}% W={st['mean_weighted_pct']}%]", flush=True)

    # 2. 5 cohorts x 50 multi-scale unseen stores = 250 stores
    cohorts_summary = []
    pooled_unseen_items = []
    cohort_seeds = [3001, 3101, 3201, 3301, 3401]
    for cidx, s0 in enumerate(cohort_seeds, start=1):
        c_tups = generate_unseen_cohort(cidx, seed0=s0, n_stores=50)
        c_res = _call_ts_runner(build_eval_pair(c_tups))
        pooled_unseen_items.extend(c_res)
        sb = _summarize_config_run(c_res, "base", 80.0)
        st = _summarize_config_run(c_res, "tuned", 80.0)
        cohorts_summary.append({"cohort": cidx, "seed0": s0, "n": len(c_res), "base": sb, "tuned": st})
        print(f"  Unseen Cohort {cidx}/5 (50 stores): Base[AllKPI={sb['kpi_all_pass_pct']}% Hand={sb['mean_hand']}% HO={sb['mean_head_only']}% W={sb['mean_weighted_pct']}%] -> Tuned[AllKPI={st['kpi_all_pass_pct']}% Hand={st['mean_hand']}% HO={st['mean_head_only']}% W={st['mean_weighted_pct']}%]", flush=True)

    def pooled_stats(res_list: list[dict[str, Any]]) -> dict[str, Any]:
        metrics = ("red", "yellow", "hand", "headOnlyPct", "weightedPct")
        b_vals: dict[str, list[float]] = {m: [] for m in metrics}
        t_vals: dict[str, list[float]] = {m: [] for m in metrics}
        b_pass, t_pass = [], []
        b_ry, t_ry = [], []
        for item in res_list:
            pk = str(item["presetK"])
            eb = item["configs"]["base"]["byK"][pk]
            et = item["configs"]["tuned"]["byK"][pk]
            for m in metrics:
                b_vals[m].append(float(eb[m]))
                t_vals[m].append(float(et[m]))
            b_pass.append(eb["red"] >= 95.0 and eb["yellow"] >= 80.0 and eb["hand"] >= 80.0)
            t_pass.append(et["red"] >= 95.0 and et["yellow"] >= 80.0 and et["hand"] >= 80.0)
            b_ry.append(eb["kpiPassRY"])
            t_ry.append(et["kpiPassRY"])

        stat_rows = {}
        raw_ps = []
        keys_order = []
        for m in metrics:
            a, b = np.array(b_vals[m]), np.array(t_vals[m])
            s = _paired_wilcoxon_stats(a, b)
            s["base_mean"] = round(float(np.mean(a)), 3)
            s["tuned_mean"] = round(float(np.mean(b)), 3)
            s["base_ci95"] = _bootstrap_ci(a)
            s["tuned_ci95"] = _bootstrap_ci(b)
            stat_rows[m] = s
            raw_ps.append(s["p_value"])
            keys_order.append(m)
        for idx, p_adj in enumerate(_holm_adjust(raw_ps)):
            stat_rows[keys_order[idx]]["p_holm"] = round(p_adj, 6)

        b10 = sum(1 for bp, tp in zip(b_pass, t_pass) if (not bp) and tp)
        b01 = sum(1 for bp, tp in zip(b_pass, t_pass) if bp and (not tp))
        p_mcnemar = float(binomtest(b10, b10 + b01, 0.5).pvalue) if (b10 + b01) > 0 else 1.0
        tost_w = _tost_paired(np.array(t_vals["weightedPct"]) - np.array(b_vals["weightedPct"]), margin=1.0)
        return {
            "n": len(res_list),
            "metrics": stat_rows,
            "kpi_all": {
                "base_pct": round(100.0 * sum(b_pass) / len(res_list), 2),
                "tuned_pct": round(100.0 * sum(t_pass) / len(res_list), 2),
                "discordant_tuned_vs_base": f"{b10}/{b01}",
                "mcnemar_p": round(p_mcnemar, 6),
            },
            "kpi_ry": {
                "base_pct": round(100.0 * sum(b_ry) / len(res_list), 2),
                "tuned_pct": round(100.0 * sum(t_ry) / len(res_list), 2),
            },
            "tost_weighted_pm1pp": tost_w,
        }

    # Per-preset table on clean 24
    per_preset_24 = []
    for item in clean_24_res:
        pk = str(item["presetK"])
        eb = item["configs"]["base"]["byK"][pk]
        et = item["configs"]["tuned"]["byK"][pk]
        per_preset_24.append({
            "name": item["name"], "areaM2": round(item["widthM"] * item["heightM"], 1), "k": int(pk),
            "base_red": eb["red"], "base_yel": eb["yellow"], "base_hand": eb["hand"], "base_ho": eb["headOnlyPct"], "base_W": eb["weightedPct"],
            "tuned_red": et["red"], "tuned_yel": et["yellow"], "tuned_hand": et["hand"], "tuned_ho": et["headOnlyPct"], "tuned_W": et["weightedPct"],
        })

    # Tier breakdown for 250 unseen stores
    def tier_breakdown(items: list[dict[str, Any]]) -> dict[str, Any]:
        tiers = {
            "small_50_120m2": [it for it in items if it["widthM"] * it["heightM"] < 140],
            "mid_140_380m2": [it for it in items if 140 <= it["widthM"] * it["heightM"] < 500],
            "large_600_2240m2": [it for it in items if it["widthM"] * it["heightM"] >= 500],
        }
        return {k: pooled_stats(v) for k, v in tiers.items() if v}

    out_5x24 = {
        "winner_id": winner_id,
        "winner_params": winner_cfg,
        "clean_24_base": _summarize_config_run(clean_24_res, "base", 80.0),
        "clean_24_tuned": _summarize_config_run(clean_24_res, "tuned", 80.0),
        "clean_24_per_preset": per_preset_24,
        "folds_5": folds_summary,
        "pooled_120_stats": pooled_stats(pooled_folds_items),
    }
    out_5x50 = {
        "winner_id": winner_id,
        "winner_params": winner_cfg,
        "cohorts_5": cohorts_summary,
        "pooled_250_stats": pooled_stats(pooled_unseen_items),
        "tier_breakdown": tier_breakdown(pooled_unseen_items),
    }
    (DATA_DIR / "v2_5x24_results.json").write_text(json.dumps(out_5x24, indent=2), encoding="utf-8")
    (DATA_DIR / "v2_5x50_unseen_results.json").write_text(json.dumps(out_5x50, indent=2), encoding="utf-8")
    print("  Saved v2_5x24_results.json and v2_5x50_unseen_results.json!", flush=True)
    return {"x24": out_5x24, "x50": out_5x50}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["all", "audit", "thresholds", "sweep", "validate"], default="all")
    parser.add_argument("--winner", default=None)
    args = parser.parse_args()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    if args.phase in ("all", "audit"):
        run_part_a_audit()
    if args.phase in ("all", "thresholds"):
        run_part_b_thresholds()
    if args.phase in ("all", "sweep"):
        run_part_c_sweep()
    if args.phase in ("all", "validate"):
        run_part_d_validate(winner_id=args.winner)

    print(f"\nCOMPLETED in {time.perf_counter() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
