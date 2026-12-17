"""Controlled benchmark of (POS, Shelf, Floor) risk weight triples under production kpi_hybrid + dual_height."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import greedy_optimizer as go
from footprint import boundary_anchors

DATA_DIR = ROOT / "data_samples"

PROFILES = [
    ("(1, 1, 1) Uniform", 1.0, 1.0, 1.0),
    ("(4, 2, 1) Linear Mid", 4.0, 2.0, 1.0),
    ("(5, 3, 1) OptiCam", 5.0, 3.0, 1.0),
    ("(8, 3, 1) High POS", 8.0, 3.0, 1.0),
    ("(12, 3, 1) Extreme POS", 12.0, 3.0, 1.0),
]


def build_custom_grid(opt: go.OptiCamGreedy, cell_size: float, w_pos: float, w_shelf: float, w_floor: float) -> list:
    # Start from standard grid coordinates, then re-weight using the tested (w_pos, w_shelf, w_floor) triple
    base_grid = opt.generate_grid(cell_size=cell_size)
    out = []
    for x, y, _ in base_grid:
        w = w_floor
        for obs in opt.obstacles:
            t = go._value(obs, "type", "shelf")
            d = go._distance_to_obstacle((x, y), obs)
            if t in ("pos", "entrance"):
                r0, radius = 1.0, 2.5
                wmax = 1.0 if (t == "entrance" and any(k in str(go._value(obs, "label", "")).lower() for k in ("wc", "toilet", "vệ sinh", "restroom", "kho", "cold", "office", "văn phòng", "nhân viên", "staff", "break"))) else w_pos
            else:
                r0, radius = 1.0, 2.0
                cat = go._value(obs, "riskCategory", "standard")
                if t == "shelf" and cat == "high":
                    wmax = w_shelf * 1.5
                elif t == "shelf" and cat == "bulky":
                    wmax = max(1.0, w_shelf * 0.6)
                else:
                    wmax = w_shelf
            w = max(w, go.risk_weight_at(d, wmax, r0, radius))
        out.append((x, y, w))
    return out


def eval_physical(opt: go.OptiCamGreedy, std_grid: list, cams: list[dict], floor_poly) -> dict:
    obs = [o for o in opt.obstacles if o.get("type") != "entrance"]
    red_n = red_ok = yel_n = yel_ok = hand_n = hand_ok = vis_n = ho_n = det_ok = 0
    for x, y, w in std_grid:
        fp = hp = 0.0
        for c in cams:
            fv = go.camera_ppm(c, (x, y), obs, 1.6, floor_polygon=floor_poly)
            hv = go.camera_ppm(c, (x, y), obs, 1.0, floor_polygon=floor_poly)
            if fv > fp:
                fp = fv
            if hv > hp:
                hp = hv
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
    floor_pct = 100.0 * det_ok / len(std_grid) if std_grid else 100.0
    ho_pct = 100.0 * ho_n / vis_n if vis_n else 0.0
    return {
        "red": red_pct,
        "yel": yel_pct,
        "hand": hand_pct,
        "floor": floor_pct,
        "headOnly": ho_pct,
        "pass3": red_pct >= 95.0 and yel_pct >= 80.0 and hand_pct >= 80.0,
    }


def main() -> None:
    layouts = []
    for f in sorted(DATA_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d["widthM"] * d["heightM"] <= 150:
            layouts.append(d)
        if len(layouts) >= 16:
            break

    rows = []
    for k in (3, 4):
        for label, wp, ws, wf in PROFILES:
            metrics = []
            for l in layouts:
                w, h, g = l["widthM"], l["heightM"], l.get("gridM", 0.5)
                poly = l.get("floorPolygon") or [[0, 0], [w, 0], [w, h], [0, h]]
                opt = go.OptiCamGreedy(w, h, l["obstacles"], floor_polygon=l.get("floorPolygon"), rooms=l.get("rooms", []))
                std_grid = opt.generate_grid(cell_size=g)
                test_grid = build_custom_grid(opt, g, wp, ws, wf)
                anchors = boundary_anchors(poly, step=max(1.0, g * 2))
                cands = [
                    {"x": ax, "y": ay, "pan": pan, "fov": 85, "res": 2560, "range": 10, "height": 2.4, "tilt": 20, "mount": "wall"}
                    for ax, ay in anchors
                    for pan in range(0, 360, 15)
                ]
                cams, _ = opt.run_greedy(cands, test_grid, k, algorithm="kpi_hybrid", dual_height=True)
                metrics.append(eval_physical(opt, std_grid, cams, l.get("floorPolygon")))
            n = len(metrics)
            row = {
                "k": k,
                "label": label,
                "red_pct": round(sum(m["red"] for m in metrics) / n, 2),
                "yel_pct": round(sum(m["yel"] for m in metrics) / n, 2),
                "hand_pct": round(sum(m["hand"] for m in metrics) / n, 2),
                "floor_pct": round(sum(m["floor"] for m in metrics) / n, 2),
                "head_only_pct": round(sum(m["headOnly"] for m in metrics) / n, 2),
                "pass3_pct": round(100.0 * sum(1 for m in metrics if m["pass3"]) / n, 1),
            }
            rows.append(row)
            print(json.dumps(row))

    out_path = ROOT / "paper_evaluation_2026-11-26" / "data" / "weights_531_validation.json"
    out_path.write_text(json.dumps({"stores": len(layouts), "results": rows}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
