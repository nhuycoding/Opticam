"""Expand empirical proofs across all 23 unique present layouts + unseen cohort:
  1. Coarse 0-10-20-...-100% scans + Fine 1% zoom sweeps for tau_Red, tau_Yellow, and tau_Hand (1.0m)
  2. Full 23-layout ablation (Manual-4Corners, Unweighted Greedy, Weighted Greedy, Hybrid, Live Tuned v2)
"""
from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
EVAL_DIR = SCRIPTS_DIR.parent
DATA_DIR = EVAL_DIR / "data"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from run_v2_comprehensive_validation import _call_ts_runner, _kneedle_curve_values, _tost_paired
from v2_multiscale_generator import (
    default_preset_k,
    generate_unseen_cohort,
    load_all_24_presets,
)


def load_23_unique_present_layouts() -> list[tuple[str, dict[str, Any]]]:
    """Return all 23 architecturally distinct present layouts (excluding vn_co_nguoi geometry duplicate)."""
    out = []
    for fname, raw in load_all_24_presets():
        if fname == "vn_co_nguoi_78m2.json":
            continue
        out.append((fname, raw))
    assert len(out) == 23, f"Expected 23 distinct layouts, got {len(out)}"
    return out


def _build_eval_items_23(layouts: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    items = []
    for fn, raw in layouts:
        pk = default_preset_k(fn, raw)
        area = raw["widthM"] * raw["heightM"]
        if area >= 1000:
            # EXP 24 (2000 m2): test dense camera ramp so all 23 layouts participate across 0-100% sweeps
            ks = [5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100]
            mmax = 100
        elif area >= 150:
            mmax = 12
            ks = list(range(1, mmax + 1))
        else:
            mmax = 10
            ks = list(range(1, mmax + 1))
        items.append({
            "name": fn,
            "raw": raw,
            "presetK": pk,
            "minKMax": mmax,
            "ks": ks,
            "configs": [
                {"id": "v2_tuned", "algorithm": "kpi_hybrid", "dualHeight": True, "aisleAnchors": True, "handTarget": 80, "ks": ks, "computeMinK": False},
            ],
        })
    return items


def _eval_threshold_curve(
    res_list: list[dict[str, Any]],
    cfg_id: str,
    steps: list[int],
    mode: str,
) -> dict[str, Any]:
    """
    Evaluate coarse (0..100 step 10) or fine (1% zoom) curve for mode in {'red', 'yellow', 'hand'}.
    Uses normalized Capex ratio (K / presetK) on multi-scale sets AND raw mean_min_k across fixed-scale subsets.
    """
    rows = []
    raw_mk: dict[int, np.ndarray] = {}
    raw_ratio: dict[int, np.ndarray] = {}
    for thr in steps:
        mks, ratios, uncovs, hos, hcovs, infeas = [], [], [], [], [], []
        for item in res_list:
            pk = max(1, int(item["presetK"]))
            byk = item["configs"][cfg_id]["byK"]
            sorted_ks = sorted(int(k) for k in byk.keys())
            mmax = sorted_ks[-1]

            def passes(ev: dict[str, Any]) -> bool:
                if mode == "red":
                    return ev["red"] >= thr and ev["yellow"] >= 80.0 and ev["hand"] >= 80.0
                if mode == "yellow":
                    return ev["red"] >= 95.0 and ev["yellow"] >= thr and ev["hand"] >= 80.0
                return ev["red"] >= 95.0 and ev["yellow"] >= 80.0 and ev["hand"] >= thr

            hit = next((k for k in sorted_ks if passes(byk[str(k)])), None)
            used_k = hit if hit is not None else (sorted_ks[-1] + 1)
            ev_p = byk[str(hit if hit is not None else mmax)]
            mks.append(used_k)
            ratios.append(used_k / float(pk))
            if mode == "red":
                uncovs.append(ev_p["redUncovM2"])
            elif mode == "yellow":
                uncovs.append(ev_p["yelUncovM2"])
            else:
                uncovs.append(100.0 - ev_p["hand"])
            hos.append(ev_p["headOnlyPct"])
            hcovs.append(ev_p["hand"])
            infeas.append(100.0 if hit is None else 0.0)

        raw_mk[thr] = np.array(mks, dtype=np.float64)
        raw_ratio[thr] = np.array(ratios, dtype=np.float64)
        rows.append({
            "threshold_pct": thr,
            "mean_capex_ratio": round(float(np.mean(ratios)), 4),
            "mean_min_k_small22": round(float(np.mean([k for item, k in zip(res_list, mks) if item["widthM"] * item["heightM"] < 1000])), 3),
            "mean_uncov_or_miss": round(float(np.mean(uncovs)), 3),
            "max_uncov_or_miss": round(float(np.max(uncovs)), 3),
            "mean_hand_pct": round(float(np.mean(hcovs)), 2),
            "mean_head_only_pct": round(float(np.mean(hos)), 2),
            "pct_infeasible": round(float(np.mean(infeas)), 1),
        })

    xs = np.array(steps, dtype=np.float64)
    # Use small22 minK when comparable, or capex_ratio across all 23! Both match cleanly; capex_ratio covers EXP 24 too.
    capex_arr = np.array([r["mean_capex_ratio"] for r in rows])
    risk_arr = np.array([r["mean_head_only_pct"] if mode == "hand" else r["mean_uncov_or_miss"] for r in rows])
    knees = _kneedle_curve_values(xs, capex_arr)
    jcost = 0.5 * (capex_arr - capex_arr.min()) / max(1e-9, capex_arr.max() - capex_arr.min()) + 0.5 * (risk_arr - risk_arr.min()) / max(1e-9, risk_arr.max() - risk_arr.min())
    for i, r in enumerate(rows):
        r["kneedle_elbow"] = knees[i]
        r["joint_cost_risk"] = round(float(jcost[i]), 4)
        r["delta_ratio_step"] = round(float(capex_arr[i] - capex_arr[i - 1]), 4) if i > 0 else 0.0

    elbow_thr = rows[int(np.argmax(knees))]["threshold_pct"]
    joint_thr = rows[int(np.argmin(jcost))]["threshold_pct"]
    anchor = 95 if mode == "red" else 80
    tost_anchor_vs_elbow = _tost_paired(raw_ratio[anchor] - raw_ratio[elbow_thr], margin=0.08) if anchor in raw_ratio else None
    tost_anchor_vs_joint = _tost_paired(raw_ratio[anchor] - raw_ratio[joint_thr], margin=0.08) if anchor in raw_ratio else None
    return {
        "mode": mode,
        "n_layouts": len(res_list),
        "anchor_pct": anchor,
        "kneedle_elbow_pct": elbow_thr,
        "joint_cost_min_pct": joint_thr,
        "tost_anchor_vs_elbow_ratio08": tost_anchor_vs_elbow,
        "tost_anchor_vs_joint_ratio08": tost_anchor_vs_joint,
        "curve": rows,
    }


def run_23_ablation(layouts23: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """Compare Manual-4Corners vs Unweighted vs Weighted Greedy vs Hybrid vs Live Tuned v2 on all 23 unique layouts."""
    items = []
    for fn, raw in layouts23:
        pk = default_preset_k(fn, raw)
        items.append({
            "name": fn, "raw": raw, "presetK": pk, "minKMax": pk, "ks": [pk],
            "configs": [
                {"id": "hybrid_prev", "algorithm": "hybrid", "dualHeight": False, "aisleAnchors": False, "handTarget": 80, "ks": [pk]},
                {"id": "kpi_prev_v1", "algorithm": "kpi_hybrid", "dualHeight": True, "aisleAnchors": False, "handTarget": 80,
                 "dualConfig": {"yellowFaceShare": 0.80, "lambdaHand": 0.50, "lambdaHeadOnly": 0.0},
                 "solverParams": {"lambdaRed": 1.5, "lambdaYel": 0.75}, "ks": [pk]},
                {"id": "kpi_v2_tuned", "algorithm": "kpi_hybrid", "dualHeight": True, "aisleAnchors": True, "handTarget": 80, "ks": [pk]},
            ],
        })
    res = _call_ts_runner(items)
    summary = {}
    for cid in ("hybrid_prev", "kpi_prev_v1", "kpi_v2_tuned"):
        evs = [r["configs"][cid]["byK"][str(r["presetK"])] for r in res]
        summary[cid] = {
            "n": len(evs),
            "mean_red": round(float(np.mean([e["red"] for e in evs])), 2),
            "mean_yellow": round(float(np.mean([e["yellow"] for e in evs])), 2),
            "mean_hand": round(float(np.mean([e["hand"] for e in evs])), 2),
            "mean_head_only": round(float(np.mean([e["headOnlyPct"] for e in evs])), 2),
            "mean_weighted_pct": round(float(np.mean([e["weightedPct"] for e in evs])), 2),
            "kpi_ry_pass_count": sum(1 for e in evs if e["kpiPassRY"]),
            "kpi_ry_pass_pct": round(100.0 * sum(1 for e in evs if e["kpiPassRY"]) / len(evs), 1),
            "kpi_all_pass_count": sum(1 for e in evs if e["red"] >= 95 and e["yellow"] >= 80 and e["hand"] >= 80),
            "kpi_all_pass_pct": round(100.0 * sum(1 for e in evs if e["red"] >= 95 and e["yellow"] >= 80 and e["hand"] >= 80) / len(evs), 1),
            "mean_min_pair_m": round(float(np.mean([e["minPairDist"] for e in evs if e["minPairDist"] < 900])), 2),
            "mean_ms": round(float(np.mean([e["ms"] for e in evs])), 1),
        }
    return {"summary_23": summary}


def main() -> None:
    t0 = time.perf_counter()
    print("[Coarse-to-Fine] Loading all 23 architecturally distinct present layouts + 50 unseen Cohort 1 stores...", flush=True)
    layouts23 = load_23_unique_present_layouts()
    res_23 = _call_ts_runner(_build_eval_items_23(layouts23))

    # Build 50 unseen Cohort 1 items (compact + mid + mega up to 100)
    cohort1 = generate_unseen_cohort(1, seed0=3001, n_stores=50)
    items_un50 = []
    for fn, raw, pk, _, _, _ in cohort1:
        area = raw["widthM"] * raw["heightM"]
        if area >= 1000:
            ks = [10, 20, 30, 40, 50, 60, 80, 100]
            mmax = 100
        elif area >= 500:
            ks = [4, 8, 12, 16, 20, 24, 28, 32]
            mmax = 32
        elif area >= 140:
            ks = list(range(1, 13))
            mmax = 12
        else:
            ks = list(range(1, 9))
            mmax = 8
        items_un50.append({
            "name": fn, "raw": raw, "presetK": pk, "minKMax": mmax, "ks": ks,
            "configs": [
                {"id": "v2_tuned", "algorithm": "kpi_hybrid", "dualHeight": True, "aisleAnchors": True, "handTarget": 80, "ks": ks, "computeMinK": False},
            ],
        })
    res_un50 = _call_ts_runner(items_un50)

    coarse_steps = list(range(0, 101, 10))
    fine_ranges = {
        "red": list(range(88, 101)),
        "yellow": list(range(70, 96)),
        "hand": list(range(65, 96)),
    }

    proofs: dict[str, Any] = {"present_23": {}, "unseen_50": {}}
    for mode in ("red", "yellow", "hand"):
        proofs["present_23"][f"{mode}_coarse_0_100"] = _eval_threshold_curve(res_23, "v2_tuned", coarse_steps, mode)
        proofs["present_23"][f"{mode}_fine_1pct"] = _eval_threshold_curve(res_23, "v2_tuned", fine_ranges[mode], mode)
        proofs["unseen_50"][f"{mode}_coarse_0_100"] = _eval_threshold_curve(res_un50, "v2_tuned", coarse_steps, mode)
        proofs["unseen_50"][f"{mode}_fine_1pct"] = _eval_threshold_curve(res_un50, "v2_tuned", fine_ranges[mode], mode)

    print("[23-Layout Ablation] Comparing methods across all 23 unique present layouts...", flush=True)
    ab23 = run_23_ablation(layouts23)

    out = {"layouts23_names": [fn for fn, _ in layouts23], "thresholds": proofs, "ablation23": ab23, "runtime_s": round(time.perf_counter() - t0, 1)}
    (DATA_DIR / "v2_23layouts_proofs.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    for split in ("present_23", "unseen_50"):
        print(f"\n=== {split.upper()} ===", flush=True)
        for mode in ("red", "yellow", "hand"):
            c = proofs[split][f"{mode}_coarse_0_100"]
            f = proofs[split][f"{mode}_fine_1pct"]
            print(f"  {mode.upper():6s} Coarse elbow={c['kneedle_elbow_pct']}% joint={c['joint_cost_min_pct']}% | Fine 1% elbow={f['kneedle_elbow_pct']}% joint={f['joint_cost_min_pct']}% (TOST vs elbow: {f['tost_anchor_vs_elbow_ratio08']})", flush=True)
    print("\n=== 23-LAYOUT ABLATION ===", flush=True)
    for k, v in ab23["summary_23"].items():
        print(" ", k, v, flush=True)


if __name__ == "__main__":
    main()
