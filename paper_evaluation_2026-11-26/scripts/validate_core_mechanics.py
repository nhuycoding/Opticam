"""Micro-validation suite for core optical, occlusion, sub-grid, and dispersion mechanics."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from greedy_optimizer import (
    FACE_HEIGHT_M,
    _obstacle_rect,
    segment_hits_obstacle,
)


def pixels_per_meter_at_distance(res: float, hfov: float, dist: float) -> float:
    return res / (2.0 * max(0.001, dist) * math.tan(math.radians(hfov / 2.0)))

DATA_DIR = ROOT / "data_samples"


def validate_optics() -> dict:
    # 1. Tangent vs linear VFOV error across 60..120 deg
    vfov_errors = {}
    for hfov in (60, 85, 100, 110, 120):
        exact = 2 * math.degrees(math.atan(math.tan(math.radians(hfov / 2)) / (16 / 9)))
        linear = hfov / (16 / 9)
        vfov_errors[str(hfov)] = {
            "exact_deg": round(exact, 2),
            "linear_deg": round(linear, 2),
            "err_deg": round(exact - linear, 2),
        }

    # 2. 3D slant vs 2D floor distance error for ceiling camera (z_cam=3.05 m, z_hand=1.0 m)
    z_cam, z_hand = 3.05, 1.0
    dz = z_hand - z_cam
    ppm_cmp = {}
    for d2d in (0.5, 1.0, 2.0, 4.0):
        r3d = math.hypot(d2d, dz)
        ppm_3d = pixels_per_meter_at_distance(2560, 85, r3d)
        ppm_2d = pixels_per_meter_at_distance(2560, 85, d2d)
        ppm_cmp[str(d2d)] = {
            "r3d_m": round(r3d, 2),
            "ppm_3d": round(ppm_3d, 1),
            "ppm_2d": round(ppm_2d, 1),
            "overestimate_pct": round((ppm_2d - ppm_3d) / ppm_3d * 100, 1),
        }
    return {"vfov": vfov_errors, "slant_vs_2d": ppm_cmp}


def validate_occlusion() -> dict:
    files = sorted(DATA_DIR.glob("*.json"))
    total_rays = 0
    exact_vs_dense_mismatch = 0
    midpoint_misses = 0
    for f in files:
        layout = json.loads(f.read_text(encoding="utf-8"))
        cams = layout.get("cameras", [])
        obs = layout.get("obstacles", [])
        w, h = layout["widthM"], layout["heightM"]
        # Sample 12x12 grid points per store
        pts = [(w * (i + 0.5) / 12, h * (j + 0.5) / 12) for i in range(12) for j in range(12)]
        for cam in cams[:6]:
            cx, cy, cz = cam["x"], cam["y"], cam.get("height", 2.4)
            for px, py in pts:
                for o in obs:
                    elev = float(o.get("elev", 1.8))
                    if o.get("type") == "entrance" or elev <= 0:
                        continue
                    rect = _obstacle_rect(o)
                    if not rect:
                        continue
                    ox, oy, ow, oh, ang = rect
                    ocx, ocy = ox + ow / 2, oy + oh / 2
                    r = math.radians(-ang)
                    ca, sa = math.cos(r), math.sin(r)
                    x0, y0 = (cx - ocx) * ca - (cy - ocy) * sa, (cx - ocx) * sa + (cy - ocy) * ca
                    x1, y1 = (px - ocx) * ca - (py - ocy) * sa, (px - ocx) * sa + (py - ocy) * ca
                    dx, dy = x1 - x0, y1 - y0
                    t0, t1 = 0.0, 1.0
                    hit2d = True
                    for origin, delta, half in ((x0, dx, ow / 2), (y0, dy, oh / 2)):
                        if abs(delta) < 1e-12:
                            if origin < -half or origin > half:
                                hit2d = False
                                break
                        else:
                            n, fr = (-half - origin) / delta, (half - origin) / delta
                            t0 = max(t0, min(n, fr))
                            t1 = min(t1, max(n, fr))
                            if t0 > t1:
                                hit2d = False
                                break
                    if not hit2d:
                        continue
                    total_rays += 1
                    exact = segment_hits_obstacle((cx, cy), (px, py), o, cz, 1.0)
                    # Dense 25-point check along [t0, t1]
                    dense = any(cz + (1.0 - cz) * (t0 + (t1 - t0) * k / 24) <= elev + 1e-9 for k in range(25))
                    mid_t = 0.5 * (t0 + t1)
                    mid = cz + (1.0 - cz) * mid_t <= elev + 1e-9
                    if exact != dense:
                        exact_vs_dense_mismatch += 1
                    if exact and not mid:
                        midpoint_misses += 1
    return {
        "stores": len(files),
        "intersecting_rays": total_rays,
        "exact_vs_dense_mismatches": exact_vs_dense_mismatch,
        "midpoint_only_misses": midpoint_misses,
        "midpoint_miss_pct": round(midpoint_misses / max(1, total_rays) * 100, 2),
    }


def validate_subgrid() -> dict:
    files = sorted(DATA_DIR.glob("*.json"))
    total_cells = 0
    rescued_partial = 0
    crevice_filtered = 0
    for f in files:
        layout = json.loads(f.read_text(encoding="utf-8"))
        w, h, g = layout["widthM"], layout["heightM"], layout.get("gridM", 0.5)
        obs = [o for o in layout.get("obstacles", []) if o.get("type") != "entrance"]
        cols, rows = round(w / g), round(h / g)
        if cols * rows > 6000:
            continue

        def dist_obs(px: float, py: float, o: dict) -> float:
            ocx, ocy = o["x"] + o["w"] / 2, o["y"] + o["h"] / 2
            r = math.radians(-o.get("angle", 0))
            dx, dy = px - ocx, py - ocy
            lx = dx * math.cos(r) - dy * math.sin(r)
            ly = dx * math.sin(r) + dy * math.cos(r)
            return math.hypot(max(0.0, abs(lx) - o["w"] / 2), max(0.0, abs(ly) - o["h"] / 2))

        for r in range(rows):
            for c in range(cols):
                total_cells += 1
                cx, cy = (c + 0.5) * g, (r + 0.5) * g
                near = [o for o in obs if dist_obs(cx, cy, o) <= max(g * 0.85, 0.25)]
                if not near:
                    continue
                center_blocked = any(dist_obs(cx, cy, o) < 1e-9 for o in near)
                free_pts = []
                for sr in range(3):
                    for sc in range(3):
                        sx = (c + (sc + 0.5) / 3) * g
                        sy = (r + (sr + 0.5) / 3) * g
                        if not any(dist_obs(sx, sy, o) < 1e-9 for o in near):
                            free_pts.append((sx, sy))
                if len(free_pts) >= 5 and len(free_pts) < 9 and center_blocked:
                    rescued_partial += 1
                if len(free_pts) >= 5:
                    fx = sum(p[0] for p in free_pts) / len(free_pts)
                    fy = sum(p[1] for p in free_pts) / len(free_pts)
                    def clear(dx: float, dy: float) -> float:
                        for st in range(1, 9):
                            d = st * 0.07
                            px, py = fx + dx * d, fy + dy * d
                            if px <= 1e-6 or px >= w - 1e-6 or py <= 1e-6 or py >= h - 1e-6 or any(dist_obs(px, py, o) < 1e-9 for o in near):
                                return d
                        return 0.6
                    if (clear(-1, 0) + clear(1, 0) < 0.56 or clear(0, -1) + clear(0, 1) < 0.56 or
                        clear(-0.707, -0.707) + clear(0.707, 0.707) < 0.56 or clear(0.707, -0.707) + clear(-0.707, 0.707) < 0.56):
                        crevice_filtered += 1
    return {
        "total_cells": total_cells,
        "rescued_offgrid_aisle_cells": rescued_partial,
        "crevice_cells_filtered": crevice_filtered,
    }


if __name__ == "__main__":
    out = {
        "optics": validate_optics(),
        "occlusion": validate_occlusion(),
        "subgrid": validate_subgrid(),
    }
    out_path = ROOT / "paper_evaluation_2026-11-26" / "data" / "core_mechanics_validation.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
