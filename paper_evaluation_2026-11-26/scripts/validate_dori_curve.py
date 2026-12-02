"""Controlled benchmark comparing DORI utility curves under production kpi_hybrid + dual_height."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import greedy_optimizer as go
from footprint import boundary_anchors

DATA_DIR = ROOT / "data_samples"

CURVES = [
    ("Binary ID-Only (1, 0, 0, 0)", ((250, 1.0), (125, 0.0), (62.5, 0.0), (25, 0.0), (0, 0.0))),
    ("Steep Half-Decay (1, 0.50, 0.25, 0.10)", ((250, 1.0), (125, 0.50), (62.5, 0.25), (25, 0.10), (0, 0.0))),
    ("Aggressive (1, 0.65, 0.35, 0.15)", ((250, 1.0), (125, 0.65), (62.5, 0.35), (25, 0.15), (0, 0.0))),
    ("OptiCam Standard (1, 0.75, 0.40, 0.20)", ((250, 1.0), (125, 0.75), (62.5, 0.40), (25, 0.20), (0, 0.0))),
    ("Generous Flat (1, 0.85, 0.55, 0.30)", ((250, 1.0), (125, 0.85), (62.5, 0.55), (25, 0.30), (0, 0.0))),
    ("Uniform Visible (1, 1, 1, 1)", ((250, 1.0), (125, 1.0), (62.5, 1.0), (25, 1.0), (0, 0.0))),
]


def eval_physical(opt: go.OptiCamGreedy, grid: list, cams: list[dict], floor_poly) -> dict:
    obs = [o for o in opt.obstacles if o.get("type") != "entrance"]
    red_n = red_ok = yel_n = yel_ok = hand_n = hand_ok = vis_n = ho_n = det_ok = 0
    for x, y, w in grid:
        fp = 0.0
        hp = 0.0
        for c in cams:
            f_val = go.camera_ppm(c, (x, y), obs, 1.6, floor_polygon=floor_poly)
            h_val = go.camera_ppm(c, (x, y), obs, 1.0, floor_polygon=floor_poly)
            if f_val > fp:
                fp = f_val
            if h_val > hp:
                hp = h_val
        if fp >= 25.0:
            det_ok += 1
            vis_n += 1
            if hp < 25.0:
                ho_n += 1
        if w >= 4.0:
            red_n += 1
            if fp >= 250.0:
                red_ok += 1
        elif w >= 2.0:
            yel_n += 1
            if fp >= 125.0:
                yel_ok += 1
        if w >= 3.0:
            hand_n += 1
            if hp >= 62.5:
                hand_ok += 1
    red_pct = 100.0 * red_ok / red_n if red_n else 100.0
    yel_pct = 100.0 * yel_ok / yel_n if yel_n else 100.0
    hand_pct = 100.0 * hand_ok / hand_n if hand_n else 100.0
    floor_pct = 100.0 * det_ok / len(grid) if grid else 100.0
    ho_pct = 100.0 * ho_n / vis_n if vis_n else 0.0
    passed_3 = red_pct >= 95.0 and yel_pct >= 80.0 and hand_pct >= 80.0
    return {
        "red": red_pct,
        "yel": yel_pct,
        "hand": hand_pct,
        "floor": floor_pct,
        "headOnly": ho_pct,
        "pass3": passed_3,
    }


def main() -> None:
    layouts = []
    for f in sorted(DATA_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["widthM"] * d["heightM"] <= 150:
            layouts.append(d)
        if len(layouts) >= 16:
            break

    results = []
    for label, curve in CURVES:
        go.DORI_FACTORS = curve
        metrics = []
        for l in layouts:
            w, h, g = l["widthM"], l["heightM"], l.get("gridM", 0.5)
            poly = l.get("floorPolygon") or [[0, 0], [w, 0], [w, h], [0, h]]
            opt = go.OptiCamGreedy(w, h, l["obstacles"], floor_polygon=l.get("floorPolygon"), rooms=l.get("rooms", []))
            grid = opt.generate_grid(cell_size=g)
            anchors = boundary_anchors(poly, step=max(1.0, g * 2))
            cands = [
                {"x": ax, "y": ay, "pan": pan, "fov": 85, "res": 2560, "range": 10, "height": 2.4, "tilt": 20, "mount": "wall"}
                for ax, ay in anchors
                for pan in range(0, 360, 15)
            ]
            cams, _ = opt.run_greedy(cands, grid, 4, algorithm="kpi_hybrid", dual_height=True)
            metrics.append(eval_physical(opt, grid, cams, l.get("floorPolygon")))
        n = len(metrics)
        row = {
            "label": label,
            "red_pct": round(sum(m["red"] for m in metrics) / n, 2),
            "yel_pct": round(sum(m["yel"] for m in metrics) / n, 2),
            "hand_pct": round(sum(m["hand"] for m in metrics) / n, 2),
            "floor_pct": round(sum(m["floor"] for m in metrics) / n, 2),
            "head_only_pct": round(sum(m["headOnly"] for m in metrics) / n, 2),
            "pass3_pct": round(100.0 * sum(1 for m in metrics if m["pass3"]) / n, 1),
        }
        results.append(row)
        print(json.dumps(row))

    out_path = ROOT / "paper_evaluation_2026-11-26" / "data" / "dori_curve_validation.json"
    out_path.write_text(json.dumps({"stores": len(layouts), "k": 4, "results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
