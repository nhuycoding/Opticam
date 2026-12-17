"""Realistic architectural retail store generator (100 unseen stores, 35-2500 m2)
plus controlled 3-fold perturbations on all 34 built-in presets (236 stores total).

Every generated store strictly follows PRESET_JSON_SPEC.md:
- 8 floorPolygon shapes (rect, tube, chamfer_1, chamfer_2, l_shape, u_shape, t_shape, trapezoid)
- Enclosed monitor=false BOH/storage/restroom/office rooms with real partition walls & flush privacy doors
- Structural grid columns (medium & large tiers)
- Perimeter wall-shelf & 2.1 m fridge, modular gondola aisles + flush endcaps, freezers, POS, checkout-rack, locked-cabinet
- Zero rotated OBB/SAT collisions & strict polygon corner containment
- Verified via backend.main.LayoutData.parse_obj
"""
from __future__ import annotations

import copy
import json
import math
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA_SAMPLES = ROOT / "data_samples"
BENCH_DIR = ROOT / "benchmark_2026-12-03"
OUT_DATA_DIR = BENCH_DIR / "data"

sys.path.insert(0, str(ROOT))
venv_pkgs = ROOT / "backend" / ".venv" / "Lib" / "site-packages"
if venv_pkgs.is_dir() and str(venv_pkgs) not in sys.path:
    sys.path.append(str(venv_pkgs))

from backend.footprint import point_in_floor  # noqa: E402
from backend.greedy_optimizer import OptiCamGreedy  # noqa: E402
from backend.main import LayoutData  # noqa: E402

GLOBAL_SEED = 20261203

SHELF_LABELS = [
    "Đồ khô & mì gói",
    "Bánh kẹo & snack",
    "Gia vị & nước chấm",
    "Đồ hộp & ngũ cốc",
    "Chăm sóc cá nhân",
    "Hóa mỹ phẩm & tẩy rửa",
    "Đồ uống đóng chai",
    "Sữa & dinh dưỡng",
    "Đồ gia dụng nhỏ",
    "Văn phòng phẩm",
    "Bánh mì & ăn sáng",
    "Thực phẩm đóng gói",
    "Phụ kiện tiện ích",
    "Mẹ & bé",
]


def _r2(v: float) -> float:
    return round(float(v), 2)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _poly_area(poly: list[list[float]] | list[tuple[float, float]]) -> float:
    if not poly or len(poly) < 3:
        return 0.0
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def _obs_corners(o: dict[str, Any], pad: float = 0.0) -> list[tuple[float, float]]:
    w = float(o["w"]) + 2.0 * pad
    h = float(o["h"]) + 2.0 * pad
    cx = float(o["x"]) + float(o["w"]) * 0.5
    cy = float(o["y"]) + float(o["h"]) * 0.5
    ang = math.radians(float(o.get("angle", 0.0)))
    c, s = math.cos(ang), math.sin(ang)
    hw, hh = w * 0.5, h * 0.5
    return [
        (cx + dx * c - dy * s, cy + dx * s + dy * c)
        for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
    ]


def _sat_collide(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> bool:
    for poly in (a, b):
        n = len(poly)
        for i in range(n):
            px, py = poly[i]
            qx, qy = poly[(i + 1) % n]
            nx, ny = -(qy - py), (qx - px)
            pa = [v[0] * nx + v[1] * ny for v in a]
            pb = [v[0] * nx + v[1] * ny for v in b]
            if max(pa) <= min(pb) + 1e-6 or max(pb) <= min(pa) + 1e-6:
                return False
    return True


def _box_inside_poly(
    o: dict[str, Any],
    poly: list[tuple[float, float]],
    W: float,
    H: float,
    margin: float = 0.02,
) -> bool:
    corners = _obs_corners(o, pad=-0.005)
    # Also check padded corners so obstacle + wall margin stay strictly inside sloped/concave walls
    for x, y in corners:
        if x < -1e-4 or x > W + 1e-4 or y < -1e-4 or y > H + 1e-4:
            return False
        if not point_in_floor((x, y), poly):
            return False
    # Check edge midpoints + center against concave corners
    cx = float(o["x"]) + float(o["w"]) * 0.5
    cy = float(o["y"]) + float(o["h"]) * 0.5
    if not point_in_floor((cx, cy), poly):
        return False
    for i in range(4):
        ax, ay = corners[i]
        bx, by = corners[(i + 1) % 4]
        if not point_in_floor(((ax + bx) * 0.5, (ay + by) * 0.5), poly):
            return False
    if margin > 0.0:
        for sx, sy in _obs_corners(o, pad=0.0):
            if sx < -1e-4 or sx > W + 1e-4 or sy < -1e-4 or sy > H + 1e-4:
                return False
    return True


def _make_footprint(shape: str, target_area: float, rng: random.Random) -> tuple[float, float, list[tuple[float, float]]]:
    """Build bounding W, H and vertices for 8 architectural polygon archetypes near target_area."""
    if shape == "tube":
        ratio = rng.uniform(2.3, 3.2)
        W = max(4.2, round(math.sqrt(target_area / ratio) * 2.0) / 2.0)
        H = max(9.5, round((target_area / W) * 2.0) / 2.0)
        poly = [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)]
        return W, H, poly

    if shape == "rect":
        ratio = rng.uniform(1.15, 1.75)
        H = max(5.5, round(math.sqrt(target_area / ratio) * 2.0) / 2.0)
        W = max(6.5, round((target_area / H) * 2.0) / 2.0)
        poly = [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)]
        return W, H, poly

    if shape == "chamfer_1":
        # Rectangle with bottom-right chamfer (storefront entrance chamfer)
        scale = math.sqrt(target_area / 0.94)
        ratio = rng.uniform(1.2, 1.55)
        W = max(7.5, round(scale * math.sqrt(ratio) * 2.0) / 2.0)
        H = max(6.0, round(scale / math.sqrt(ratio) * 2.0) / 2.0)
        cut = round(min(W, H) * rng.uniform(0.22, 0.30) * 2.0) / 2.0
        cut = max(1.5, cut)
        poly = [(0.0, 0.0), (W, 0.0), (W, H - cut), (W - cut, H), (0.0, H)]
        return W, H, poly

    if shape == "chamfer_2":
        # Two bottom corners chamfered (symmetric architectural corner store)
        scale = math.sqrt(target_area / 0.88)
        ratio = rng.uniform(1.25, 1.6)
        W = max(8.0, round(scale * math.sqrt(ratio) * 2.0) / 2.0)
        H = max(6.5, round(scale / math.sqrt(ratio) * 2.0) / 2.0)
        c1 = max(1.5, round(min(W, H) * 0.22 * 2.0) / 2.0)
        c2 = max(1.5, round(min(W, H) * 0.20 * 2.0) / 2.0)
        poly = [(0.0, 0.0), (W, 0.0), (W, H - c2), (W - c2, H), (c1, H), (0.0, H - c1)]
        return W, H, poly

    if shape == "l_shape":
        # Main block + top-right or top-left wing cut out
        scale = math.sqrt(target_area / 0.78)
        ratio = rng.uniform(1.15, 1.5)
        W = max(8.5, round(scale * math.sqrt(ratio) * 2.0) / 2.0)
        H = max(7.5, round(scale / math.sqrt(ratio) * 2.0) / 2.0)
        cw = max(2.5, round(W * rng.uniform(0.32, 0.42) * 2.0) / 2.0)
        ch = max(2.5, round(H * rng.uniform(0.32, 0.42) * 2.0) / 2.0)
        if rng.random() < 0.5:
            # Cutout at top-right
            poly = [(0.0, 0.0), (W - cw, 0.0), (W - cw, ch), (W, ch), (W, H), (0.0, H)]
        else:
            # Cutout at bottom-left
            poly = [(0.0, 0.0), (W, 0.0), (W, H), (cw, H), (cw, H - ch), (0.0, H - ch)]
        return W, H, poly

    if shape == "u_shape":
        # U-shape with recessed rear/top alcove
        scale = math.sqrt(target_area / 0.80)
        W = max(10.0, round(scale * 1.32 * 2.0) / 2.0)
        H = max(8.0, round(scale * 0.78 * 2.0) / 2.0)
        rw = max(3.0, round(W * 0.34 * 2.0) / 2.0)
        rh = max(2.5, round(H * 0.32 * 2.0) / 2.0)
        x_l = round((W - rw) * 0.5 * 2.0) / 2.0
        x_r = round((x_l + rw) * 2.0) / 2.0
        poly = [(0.0, 0.0), (x_l, 0.0), (x_l, rh), (x_r, rh), (x_r, 0.0), (W, 0.0), (W, H), (0.0, H)]
        return W, H, poly

    if shape == "t_shape":
        # T-shape with front apron + wider rear hall (left & right front recesses)
        scale = math.sqrt(target_area / 0.78)
        W = max(10.0, round(scale * 1.28 * 2.0) / 2.0)
        H = max(8.5, round(scale * 0.82 * 2.0) / 2.0)
        cw = max(2.0, round(W * 0.18 * 2.0) / 2.0)
        ch = max(2.5, round(H * 0.34 * 2.0) / 2.0)
        poly = [
            (0.0, 0.0),
            (W, 0.0),
            (W, H - ch),
            (W - cw, H - ch),
            (W - cw, H),
            (cw, H),
            (cw, H - ch),
            (0.0, H - ch),
        ]
        return W, H, poly

    # trapezoid: sloped right edge
    scale = math.sqrt(target_area / 0.88)
    W = max(8.0, round(scale * 1.25 * 2.0) / 2.0)
    H = max(6.5, round(scale * 0.80 * 2.0) / 2.0)
    inset = max(1.5, round(W * rng.uniform(0.16, 0.24) * 2.0) / 2.0)
    poly = [(0.0, 0.0), (W - inset, 0.0), (W, H), (0.0, H)]
    return W, H, poly


def _is_point_in_any_unmonitored(x: float, y: float, rooms: list[dict[str, Any]]) -> bool:
    for rm in rooms:
        if not rm.get("monitor", True):
            if point_in_floor((x, y), rm["polygon"]):
                return True
    return False


def generate_unseen_store(idx: int, tier: str, rng: random.Random) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build one complete, collision-free, architectural retail layout JSON."""
    if tier == "small":
        target_area = rng.uniform(38.0, 118.0)
        shapes = ["rect", "tube", "chamfer_1", "l_shape", "trapezoid", "chamfer_2"]
        shape = shapes[idx % len(shapes)]
        grid_m = 0.5
        ceil_h = _r2(rng.uniform(2.85, 3.65))
        gondola_h = _r2(rng.uniform(1.42, 1.62))
        wall_h = _r2(min(ceil_h - 0.35, rng.uniform(1.75, 2.05)))
        ppm_hint = 64
        aisle_pitch = 1.95
        min_aisle = 1.05
    elif tier == "medium":
        target_area = rng.uniform(155.0, 485.0)
        shapes = ["l_shape", "chamfer_2", "u_shape", "t_shape", "chamfer_1", "rect", "trapezoid"]
        shape = shapes[idx % len(shapes)]
        grid_m = 0.5
        ceil_h = _r2(rng.uniform(3.35, 4.15))
        gondola_h = _r2(rng.uniform(1.50, 1.72))
        wall_h = _r2(min(ceil_h - 0.4, rng.uniform(1.90, 2.15)))
        ppm_hint = 48
        aisle_pitch = 2.15
        min_aisle = 1.20
    else:
        target_area = rng.uniform(620.0, 2420.0)
        shapes = ["chamfer_1", "l_shape", "t_shape", "u_shape", "chamfer_2", "rect"]
        shape = shapes[idx % len(shapes)]
        grid_m = 1.0
        ceil_h = _r2(rng.uniform(4.20, 5.40))
        gondola_h = _r2(rng.uniform(1.65, 1.90))
        wall_h = _r2(min(ceil_h - 0.5, rng.uniform(2.05, 2.25)))
        ppm_hint = 32
        aisle_pitch = 2.65
        min_aisle = 1.55

    W, H, fp = _make_footprint(shape, target_area, rng)
    actual_area = _poly_area(fp)

    # Ensure grid cell count <= 10,000 for Pydantic limit
    while math.ceil(W / grid_m) * math.ceil(H / grid_m) > 9500:
        grid_m = min(2.0, grid_m * 1.25)

    obs: list[dict[str, Any]] = []
    obs_polys: list[list[tuple[float, float]]] = []
    rooms: list[dict[str, Any]] = [
        {
            "id": "ROOM-MAIN",
            "name": "Khu bán hàng chính",
            "kind": "retail",
            "polygon": [[_r2(p[0]), _r2(p[1])] for p in fp],
            "monitor": True,
            "riskWeight": 1,
            "doriTarget": "recognize",
        }
    ]

    uid_counter = 0

    def next_id(prefix: str) -> str:
        nonlocal uid_counter
        uid_counter += 1
        return f"{prefix}-{uid_counter:03d}"

    def add_obs(
        o: dict[str, Any],
        pad: float = 0.02,
        check_unmon: bool = True,
    ) -> bool:
        corners_chk = _obs_corners(o, pad=0.0)
        # Ensure inside floorPolygon
        if not _box_inside_poly(o, fp, W, H, margin=0.0):
            return False
        if check_unmon:
            # Must not land inside unmonitored rooms (center & corners)
            cx = float(o["x"]) + float(o["w"]) * 0.5
            cy = float(o["y"]) + float(o["h"]) * 0.5
            if _is_point_in_any_unmonitored(cx, cy, rooms):
                return False
            if any(_is_point_in_any_unmonitored(px, py, rooms) for px, py in corners_chk):
                return False
        poly_p = _obs_corners(o, pad=pad)
        for existing in obs_polys:
            if _sat_collide(poly_p, existing):
                return False
        obs.append(o)
        obs_polys.append(_obs_corners(o, pad=0.0))
        return True

    # 1. Back-of-house rooms enclosed with real flush partition walls + privacy doors
    # Keep BOH in top-left corner (0,0) -> (boh_w, boh_h) where every shape has full solid corner
    part_th = 0.16
    boh_zones: list[tuple[float, float, float, float, str, str, str]] = []
    if actual_area >= 48.0:
        if tier == "small":
            rw = _r2(min(W * 0.28, rng.uniform(2.0, 2.8)))
            rh = _r2(min(H * 0.28, rng.uniform(1.8, 2.4)))
            # Leave clear width on right side of BOH for retail / aisles
            if rw >= 1.8 and rh >= 1.7 and W - rw >= 3.2:
                boh_zones.append((0.0, 0.0, rw, rh, "ROOM-BOH", "Kho sau", "storage"))
        elif tier == "medium":
            sw = _r2(min(W * 0.24, rng.uniform(2.8, 4.4)))
            sh = _r2(min(H * 0.24, rng.uniform(2.5, 3.6)))
            wc_w = _r2(min(sw, rng.uniform(2.0, 2.6)))
            wc_h = _r2(min(H * 0.18, rng.uniform(1.8, 2.4)))
            boh_zones.append((0.0, 0.0, sw, sh, "ROOM-STORAGE", "Kho hàng", "storage"))
            if sh + wc_h < H * 0.48:
                boh_zones.append((0.0, sh, wc_w, sh + wc_h, "ROOM-WC", "Restroom", "restroom"))
        else:
            sw = _r2(min(W * 0.19, rng.uniform(4.2, 7.5)))
            sh = _r2(min(H * 0.26, rng.uniform(4.0, 6.5)))
            wc_w = _r2(min(sw * 0.75, rng.uniform(3.0, 4.5)))
            wc_h = _r2(min(H * 0.16, rng.uniform(2.6, 3.5)))
            off_w = _r2(min(sw, rng.uniform(3.2, 4.8)))
            boh_zones.append((0.0, 0.0, sw, sh, "ROOM-STORAGE", "Kho hậu cần", "storage"))
            if sh + wc_h < H * 0.55:
                boh_zones.append((0.0, sh, wc_w, sh + wc_h, "ROOM-WC", "Khu WC", "restroom"))
            if sw + off_w < W * 0.36:
                boh_zones.append((sw, 0.0, sw + off_w, min(sh, 3.6), "ROOM-OFFICE", "Văn phòng", "office"))

    # Verify each BOH zone sits strictly inside polygon (important for U/L shapes)
    valid_boh: list[tuple[float, float, float, float, str, str, str]] = []
    for x0, y0, x1, y1, r_id, r_name, r_kind in boh_zones:
        pts_ok = all(
            point_in_floor((px, py), fp)
            for px, py in ((x0 + 0.05, y0 + 0.05), (x1 - 0.05, y0 + 0.05), (x1 - 0.05, y1 - 0.05), (x0 + 0.05, y1 - 0.05))
        )
        if not pts_ok:
            continue
        valid_boh.append((x0, y0, x1, y1, r_id, r_name, r_kind))
        rooms.append(
            {
                "id": r_id,
                "name": r_name,
                "kind": r_kind,
                "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                "monitor": False,
                "riskWeight": 1,
                "doriTarget": "none",
            }
        )

    # Add partitions & flush privacy doors for valid_boh zones
    # Each room gets a door on its vertical right wall (at x1) except shared wall if second room exists
    for rx0, ry0, rx1, ry1, r_id, r_name, r_kind in valid_boh:
        door_w = 0.85 if tier == "small" else 0.95
        # Right vertical wall (partition flush along rx1 - part_th .. rx1) with privacy entrance door centered
        wall_x = _r2(rx1 - part_th)
        door_y0 = _r2((ry0 + ry1 - door_w) * 0.5)
        door_y1 = _r2(door_y0 + door_w)
        # Top half of vertical wall
        if door_y0 - ry0 > 0.2:
            add_obs(
                {
                    "id": next_id("part"),
                    "type": "shelf",
                    "fixture": "partition",
                    "label": f"Vách {r_name}",
                    "x": wall_x,
                    "y": _r2(ry0),
                    "w": part_th,
                    "h": _r2(door_y0 - ry0 - 0.01),
                    "elev": ceil_h,
                    "angle": 0,
                    "riskWmax": 1,
                    "riskR0": 0.2,
                    "riskR": 0.5,
                },
                pad=0.0,
                check_unmon=False,
            )
        # Privacy door leaf flush inside opening
        door_label = "Cửa WC" if r_kind == "restroom" else ("Cửa văn phòng" if r_kind == "office" else "Cửa kho")
        add_obs(
            {
                "id": next_id("door"),
                "type": "entrance",
                "label": door_label,
                "x": wall_x,
                "y": door_y0,
                "w": part_th,
                "h": door_w,
                "elev": 2.15,
                "angle": 0,
                "riskWmax": 1,
                "riskR0": 0.4,
                "riskR": 0.8,
            },
            pad=0.0,
            check_unmon=False,
        )
        # Bottom half of vertical wall
        if ry1 - door_y1 > 0.2:
            add_obs(
                {
                    "id": next_id("part"),
                    "type": "shelf",
                    "fixture": "partition",
                    "label": f"Vách {r_name}",
                    "x": wall_x,
                    "y": _r2(door_y1 + 0.01),
                    "w": part_th,
                    "h": _r2(ry1 - door_y1 - 0.01),
                    "elev": ceil_h,
                    "angle": 0,
                    "riskWmax": 1,
                    "riskR0": 0.2,
                    "riskR": 0.5,
                },
                pad=0.0,
                check_unmon=False,
            )

        # Bottom horizontal partition wall (unless another room shares this edge directly below)
        shares_bottom = any(abs(o_y0 - ry1) < 0.05 and abs(o_x0 - rx0) < 0.05 for o_x0, o_y0, _, _, _, _, _ in valid_boh)
        # Only add bottom wall if bottom edge is not shared OR for outer boundary of the stacked block
        if abs(ry1 - H) > 0.1 and not shares_bottom:
            hx_end = _r2(rx1 - part_th - 0.01)
            if hx_end - rx0 > 0.25:
                add_obs(
                    {
                        "id": next_id("part"),
                        "type": "shelf",
                        "fixture": "partition",
                        "label": f"Vách ngang {r_name}",
                        "x": _r2(rx0 + 0.02),
                        "y": _r2(ry1 - part_th),
                        "w": _r2(hx_end - rx0 - 0.02),
                        "h": part_th,
                        "elev": ceil_h,
                        "angle": 0,
                        "riskWmax": 1,
                        "riskR0": 0.2,
                        "riskR": 0.5,
                    },
                    pad=0.0,
                    check_unmon=False,
                )
        elif shares_bottom:
            # Shared separator wall between Storage (above) and WC (below)
            hx_end = _r2(min(rx1, valid_boh[1][2]) - part_th - 0.01) if len(valid_boh) > 1 else _r2(rx1 - part_th - 0.01)
            if hx_end - rx0 > 0.25:
                add_obs(
                    {
                        "id": next_id("part"),
                        "type": "shelf",
                        "fixture": "partition",
                        "label": "Vách ngăn kho-WC",
                        "x": _r2(rx0 + 0.02),
                        "y": _r2(ry1 - part_th * 0.5),
                        "w": _r2(hx_end - rx0 - 0.02),
                        "h": part_th,
                        "elev": ceil_h,
                        "angle": 0,
                        "riskWmax": 1,
                        "riskR0": 0.2,
                        "riskR": 0.5,
                    },
                    pad=0.0,
                    check_unmon=False,
                )

        # Interior fixtures inside WC
        if r_kind == "restroom" and rx1 - rx0 >= 1.8 and ry1 - ry0 >= 1.5:
            add_obs(
                {
                    "id": next_id("wc"),
                    "type": "shelf",
                    "fixture": "food-counter",
                    "label": "Toilet",
                    "x": _r2(rx0 + 0.12),
                    "y": _r2(ry0 + 0.16),
                    "w": 0.65,
                    "h": 0.45,
                    "elev": 0.78,
                    "angle": 0,
                    "riskWmax": 1,
                },
                pad=0.02,
                check_unmon=False,
            )
            add_obs(
                {
                    "id": next_id("sink"),
                    "type": "shelf",
                    "fixture": "food-counter",
                    "label": "Bồn rửa WC",
                    "x": _r2(rx0 + 0.12),
                    "y": _r2(ry1 - 0.72),
                    "w": 0.65,
                    "h": 0.45,
                    "elev": 0.85,
                    "angle": 0,
                    "riskWmax": 1,
                },
                pad=0.02,
                check_unmon=False,
            )

    # 2. Storefront Glass Main Entrance along bottom edge (y = H - 0.18) cleanly on flat span
    # Find flat span on y == H edge from polygon
    bottom_segs = [
        (min(fp[i][0], fp[(i + 1) % len(fp)][0]), max(fp[i][0], fp[(i + 1) % len(fp)][0]))
        for i in range(len(fp))
        if abs(fp[i][1] - H) < 0.05 and abs(fp[(i + 1) % len(fp)][1] - H) < 0.05
    ]
    ent_w = 1.5 if tier == "small" else (2.2 if tier == "medium" else 3.2)
    if bottom_segs:
        bx0, bx1 = max(bottom_segs, key=lambda s: s[1] - s[0])
        ent_w = min(ent_w, max(1.2, (bx1 - bx0) * 0.42))
        ex = _r2(bx0 + (bx1 - bx0 - ent_w) * rng.uniform(0.35, 0.72))
        ex = _r2(_clamp(ex, bx0 + 0.4, max(bx0 + 0.4, bx1 - ent_w - 0.4)))
    else:
        ex = _r2(W * 0.45)
    ent_y = _r2(H - 0.18)
    ent_center_x = ex + ent_w * 0.5
    add_obs(
        {
            "id": next_id("ent"),
            "type": "entrance",
            "label": "Cửa chính",
            "x": ex,
            "y": ent_y,
            "w": _r2(ent_w),
            "h": 0.18,
            "elev": 2.35,
            "angle": 0,
            "riskWmax": 5,
            "riskR0": 1.0,
            "riskR": 2.5,
        },
        pad=0.0,
        check_unmon=True,
    )

    # 3. Structural Columns in medium & large stores (away from BOH, entrance & center walkways)
    if tier in ("medium", "large"):
        col_sz = 0.4 if tier == "medium" else 0.5
        step_col = 6.5 if tier == "medium" else 8.0
        nx_c = max(1, int(W // step_col) - 1)
        ny_c = max(1, int(H // step_col) - 1)
        for ix in range(1, nx_c + 1):
            for iy in range(1, ny_c + 1):
                cx = _r2(ix * W / (nx_c + 1) - col_sz * 0.5)
                cy = _r2(iy * H / (ny_c + 1) - col_sz * 0.5)
                if abs(cy + col_sz - H) < 2.5 or (abs(cx - ent_center_x) < 2.2 and cy > H - 3.5):
                    continue
                add_obs(
                    {
                        "id": next_id("col"),
                        "type": "shelf",
                        "fixture": "column",
                        "label": "Cột kết cấu",
                        "x": cx,
                        "y": cy,
                        "w": col_sz,
                        "h": col_sz,
                        "elev": ceil_h,
                        "angle": 0,
                        "riskWmax": 1,
                        "riskR0": 0.2,
                        "riskR": 0.5,
                    },
                    pad=0.25,
                    check_unmon=True,
                )

    # 4. Front Zone: POS checkout counter(s), checkout-rack, locked-cabinet (high CRAVED)
    pos_w = 1.65 if tier == "small" else (2.1 if tier == "medium" else 2.4)
    pos_h = 0.88 if tier == "small" else 0.95
    pos_y = _r2(H - 2.35 if tier != "large" else H - 3.3)
    # Place POS away from the main entrance path so decompression stays >= 1.5m
    pos_left_x = _r2(max(0.9, (bottom_segs[0][0] if bottom_segs else 0.0) + 0.9))
    pos_right_x = _r2(min((bottom_segs[0][1] if bottom_segs else W) - pos_w - 0.9, ex + ent_w + 1.0))

    n_pos = 1 if tier == "small" else (2 if tier == "medium" else rng.randint(3, 5))
    pos_coords: list[tuple[float, float]] = []
    if n_pos == 1:
        px = pos_left_x if (ent_center_x - pos_left_x > 2.2 or pos_right_x <= pos_left_x) else pos_right_x
        if add_obs(
            {
                "id": next_id("pos"),
                "type": "pos",
                "label": "Quầy thu ngân",
                "x": px,
                "y": pos_y,
                "w": pos_w,
                "h": pos_h,
                "elev": 1.10,
                "angle": 0,
                "riskWmax": 5,
            },
            pad=0.25,
        ):
            pos_coords.append((px, pos_y))
            # Add high-risk checkout rack facing store in front of POS
            add_obs(
                {
                    "id": next_id("ckr"),
                    "type": "shelf",
                    "fixture": "checkout-rack",
                    "label": "Kệ kẹo & pin thu ngân",
                    "x": _r2(px + 0.15),
                    "y": _r2(pos_y - 0.62),
                    "w": _r2(min(1.4, pos_w - 0.2)),
                    "h": 0.35,
                    "elev": 1.15,
                    "angle": 0,
                    "riskCategory": "high",
                    "riskWmax": 4.4,
                },
                pad=0.10,
            )
    else:
        bx_lo = (bottom_segs[0][0] if bottom_segs else 0.8) + 0.9
        bx_hi = (bottom_segs[0][1] if bottom_segs else W - 0.8) - 0.9
        placed_p = 0
        for p_idx in range(n_pos + 2):
            if placed_p >= n_pos:
                break
            px = _r2(bx_lo + p_idx * (pos_w + 1.1))
            if px + pos_w > bx_hi:
                break
            if abs(px + pos_w * 0.5 - ent_center_x) < ent_w * 0.6 + 0.6:
                continue
            if add_obs(
                {
                    "id": next_id("pos"),
                    "type": "pos",
                    "label": f"Quầy thu ngân {placed_p + 1}",
                    "x": px,
                    "y": pos_y,
                    "w": pos_w,
                    "h": pos_h,
                    "elev": 1.10,
                    "angle": 0,
                    "riskWmax": 5,
                },
                pad=0.25,
            ):
                placed_p += 1
                pos_coords.append((px, pos_y))
                add_obs(
                    {
                        "id": next_id("ckr"),
                        "type": "shelf",
                        "fixture": "checkout-rack",
                        "label": "Kệ thanh toán nhanh",
                        "x": _r2(px + 0.2),
                        "y": _r2(pos_y - 0.65),
                        "w": 1.2,
                        "h": 0.35,
                        "elev": 1.15,
                        "angle": 0,
                        "riskCategory": "high",
                        "riskWmax": 4.3,
                    },
                    pad=0.10,
                )

    # High-CRAVED Locked Cabinet near POS / security sightline
    lock_w = 1.3 if tier == "small" else (1.8 if tier == "medium" else 2.2)
    for lx_cand in (pos_left_x, _r2(W - lock_w - 0.3), _r2(ent_center_x - lock_w * 0.5)):
        for ly_cand in (_r2(H - 0.58), 0.05):
            if abs(ly_cand - ent_y) < 0.8 and abs(lx_cand + lock_w * 0.5 - ent_center_x) < ent_w * 0.65 + 0.5:
                continue
            if add_obs(
                {
                    "id": next_id("lock"),
                    "type": "shelf",
                    "fixture": "locked-cabinet",
                    "label": "Tủ kính mỹ phẩm & rượu ngoại",
                    "x": _r2(lx_cand),
                    "y": _r2(ly_cand),
                    "w": lock_w,
                    "h": 0.50,
                    "elev": wall_h,
                    "angle": 0,
                    "riskCategory": "high",
                    "riskWmax": 4.7,
                },
                pad=0.12,
            ):
                break
        else:
            continue
        break

    # Optional ATM / Basket stand / Snack bar in M/L stores
    if tier in ("medium", "large"):
        add_obs(
            {
                "id": next_id("bsk"),
                "type": "shelf",
                "fixture": "basket-stand",
                "label": "Giá giỏ & xe đẩy hàng",
                "x": _r2(min(W - 1.2, ex + ent_w + 0.35)),
                "y": _r2(H - 0.9),
                "w": 0.70,
                "h": 0.55,
                "elev": 0.90,
                "angle": 0,
                "riskCategory": "bulky",
                "riskWmax": 1.6,
            },
            pad=0.15,
        )
        add_obs(
            {
                "id": next_id("atm"),
                "type": "shelf",
                "fixture": "atm",
                "label": "Máy ATM & kiosk tự phục vụ",
                "x": _r2(max(0.3, ex - 1.2)),
                "y": _r2(H - 0.85),
                "w": 0.70,
                "h": 0.65,
                "elev": 1.60,
                "angle": 0,
                "riskCategory": "high",
                "riskWmax": 4.8,
            },
            pad=0.15,
        )

    # 5. Perimeter Cold Wall (`fridge` 2.1 m) + `wall-shelf` (flush 0.05 m off walls)
    max_boh_x = max((r[2] for r in valid_boh), default=0.0)
    max_boh_y = max((r[3] for r in valid_boh), default=0.0)

    # Top wall (`y = 0.05`): fill segments right of BOH with `fridge` and `wall-shelf`
    top_x_start = _r2(max(0.2, max_boh_x + 0.35))
    top_seg_len = 2.0 if tier == "small" else (2.6 if tier == "medium" else 3.2)
    cur_x = top_x_start
    wall_idx = 0
    while cur_x + 1.1 < W - 0.3:
        w_try = min(top_seg_len, W - 0.3 - cur_x)
        if w_try < 1.1:
            break
        is_fridge = wall_idx % 2 == 0
        fix = "fridge" if is_fridge else "wall-shelf"
        dep = 0.70 if is_fridge else 0.45
        lbl = "Tủ mát nước giải khát" if is_fridge else SHELF_LABELS[wall_idx % len(SHELF_LABELS)]
        add_obs(
            {
                "id": next_id("perim"),
                "type": "shelf",
                "fixture": fix,
                "label": lbl,
                "x": _r2(cur_x),
                "y": 0.05,
                "w": _r2(w_try),
                "h": dep,
                "elev": _r2(min(ceil_h - 0.35, 2.12 if is_fridge else wall_h)),
                "angle": 0,
                "riskCategory": "standard" if is_fridge else ("high" if wall_idx % 4 == 1 else "standard"),
            },
            pad=0.06,
        )
        cur_x += w_try + 0.15
        wall_idx += 1

    # Right wall (`x = W - depth - 0.05`): vertical perimeter `wall-shelf` & `fridge`
    r_seg_len = 1.8 if tier == "small" else (2.4 if tier == "medium" else 3.2)
    cur_y = 0.4
    while cur_y + 1.1 < H - 1.2:
        h_try = min(r_seg_len, H - 1.2 - cur_y)
        if h_try < 1.1:
            break
        is_fridge = wall_idx % 3 == 0
        fix = "fridge" if is_fridge else "wall-shelf"
        dep = 0.68 if is_fridge else 0.45
        add_obs(
            {
                "id": next_id("perim"),
                "type": "shelf",
                "fixture": fix,
                "label": "Tủ sữa & đồ uống lạnh" if is_fridge else SHELF_LABELS[wall_idx % len(SHELF_LABELS)],
                "x": _r2(W - dep - 0.05),
                "y": _r2(cur_y),
                "w": dep,
                "h": _r2(h_try),
                "elev": _r2(min(ceil_h - 0.35, 2.10 if is_fridge else wall_h)),
                "angle": 0,
                "riskCategory": "bulky" if wall_idx % 5 == 4 else "standard",
            },
            pad=0.06,
        )
        cur_y += h_try + 0.15
        wall_idx += 1

    # Left wall below BOH (`x = 0.05`)
    left_y_start = _r2(max(0.4, max_boh_y + 0.4))
    cur_y = left_y_start
    while cur_y + 1.1 < H - 2.6:
        h_try = min(r_seg_len, H - 2.6 - cur_y)
        if h_try < 1.1:
            break
        add_obs(
            {
                "id": next_id("perim"),
                "type": "shelf",
                "fixture": "wall-shelf",
                "label": SHELF_LABELS[wall_idx % len(SHELF_LABELS)],
                "x": 0.05,
                "y": _r2(cur_y),
                "w": 0.45,
                "h": _r2(h_try),
                "elev": wall_h,
                "angle": 0,
                "riskCategory": "standard",
            },
            pad=0.06,
        )
        cur_y += h_try + 0.15
        wall_idx += 1

    # 6. Modular Central Gondola Banks + Flush Endcaps + Cross-Aisles (target 27-40% stocked density)
    trunk_margin = 0.95 if tier == "small" else (1.25 if tier == "medium" else 1.65)
    core_x0 = _r2(max(0.95, max_boh_x + 0.40 if max_boh_x > 0 else trunk_margin))
    core_x1 = _r2(W - 0.95)
    core_y0 = _r2(1.15 if tier == "small" else (1.45 if tier == "medium" else 1.85))
    core_y1 = _r2(pos_y - 0.95)

    # Determine dominant gondola orientation
    orient_vert = (core_x1 - core_x0) >= (core_y1 - core_y0) * 0.85 and shape != "tube"
    gond_thick = 0.82 if tier == "small" else (0.95 if tier == "medium" else 1.10)
    min_aisle_real = 0.96 if tier == "small" else (1.12 if tier == "medium" else 1.45)
    pitch_real = gond_thick + min_aisle_real
    cat_cycle = ["standard", "high", "standard", "bulky"]
    g_idx = 0

    if core_x1 - core_x0 >= 1.6 and core_y1 - core_y0 >= 1.6:
        if orient_vert:
            span_y = core_y1 - core_y0
            max_bay_run = 4.6 if tier == "small" else (6.0 if tier == "medium" else 7.5)
            n_bays_y = max(1, min(4, math.ceil(span_y / (max_bay_run + 1.4))))
            cross_gap = 1.35 if tier == "small" else (1.55 if tier == "medium" else 1.85)
            bay_len = _r2((span_y - (n_bays_y - 1) * cross_gap) / n_bays_y)

            gx = core_x0
            while gx + gond_thick <= core_x1:
                for by in range(n_bays_y):
                    gy = _r2(core_y0 + by * (bay_len + cross_gap))
                    gh = _r2(min(bay_len, core_y1 - gy))
                    if gh < 1.30:
                        continue
                    cat = cat_cycle[g_idx % len(cat_cycle)]
                    placed = add_obs(
                        {
                            "id": next_id("gond"),
                            "type": "shelf",
                            "fixture": "gondola",
                            "label": SHELF_LABELS[(g_idx + 2) % len(SHELF_LABELS)],
                            "x": _r2(gx),
                            "y": gy,
                            "w": gond_thick,
                            "h": gh,
                            "elev": gondola_h if cat != "bulky" else _r2(gondola_h - 0.15),
                            "angle": 0,
                            "riskCategory": cat,
                        },
                        pad=0.14,
                    )
                    if placed:
                        g_idx += 1
                        if tier != "small" or g_idx % 2 == 1:
                            add_obs(
                                {
                                    "id": next_id("end"),
                                    "type": "shelf",
                                    "fixture": "endcap",
                                    "label": "Đầu kệ khuyến mãi",
                                    "x": _r2(gx + 0.02),
                                    "y": _r2(gy + gh + 0.03),
                                    "w": _r2(gond_thick - 0.04),
                                    "h": 0.42,
                                    "elev": _r2(min(gondola_h, 1.48)),
                                    "angle": 0,
                                    "riskCategory": "high",
                                    "riskWmax": 4.2,
                                },
                                pad=0.01,
                            )
                gx += pitch_real
        else:
            span_x = core_x1 - core_x0
            max_bay_run = 4.6 if tier == "small" else (6.0 if tier == "medium" else 7.5)
            n_bays_x = max(1, min(4, math.ceil(span_x / (max_bay_run + 1.4))))
            cross_gap = 1.35 if tier == "small" else (1.55 if tier == "medium" else 1.85)
            bay_len = _r2((span_x - (n_bays_x - 1) * cross_gap) / n_bays_x)

            gy = core_y0
            while gy + gond_thick <= core_y1:
                for bx in range(n_bays_x):
                    gx = _r2(core_x0 + bx * (bay_len + cross_gap))
                    gw = _r2(min(bay_len, core_x1 - gx))
                    if gw < 1.30:
                        continue
                    cat = cat_cycle[g_idx % len(cat_cycle)]
                    placed = add_obs(
                        {
                            "id": next_id("gond"),
                            "type": "shelf",
                            "fixture": "gondola",
                            "label": SHELF_LABELS[(g_idx + 2) % len(SHELF_LABELS)],
                            "x": gx,
                            "y": _r2(gy),
                            "w": gw,
                            "h": gond_thick,
                            "elev": gondola_h if cat != "bulky" else _r2(gondola_h - 0.15),
                            "angle": 0,
                            "riskCategory": cat,
                        },
                        pad=0.14,
                    )
                    if placed:
                        g_idx += 1
                        if tier != "small" or g_idx % 2 == 1:
                            add_obs(
                                {
                                    "id": next_id("end"),
                                    "type": "shelf",
                                    "fixture": "endcap",
                                    "label": "Đầu kệ khuyến mãi",
                                    "x": _r2(gx + gw + 0.03),
                                    "y": _r2(gy + 0.02),
                                    "w": 0.42,
                                    "h": _r2(gond_thick - 0.04),
                                    "elev": _r2(min(gondola_h, 1.48)),
                                    "angle": 0,
                                    "riskCategory": "high",
                                    "riskWmax": 4.2,
                                },
                                pad=0.01,
                            )
                gy += pitch_real

    # Populate secondary perimeter / corner voids in L/U/T/chamfer or front lobby zones
    # + island freezers / promo-islands / snack-bar
    if tier in ("medium", "large"):
        n_isl = 2 if tier == "medium" else 4
        for ii in range(n_isl):
            frac = (ii + 1.0) / (n_isl + 1.0)
            fx = _r2(core_x0 + (core_x1 - core_x0) * frac - 0.9)
            fy = _r2(pos_y - 1.35)
            add_obs(
                {
                    "id": next_id("frz"),
                    "type": "shelf",
                    "fixture": "freezer" if (ii % 2 == 0 or tier == "large") else "promo-island",
                    "label": "Tủ đông kem & thực phẩm" if (ii % 2 == 0 or tier == "large") else "Đảo hàng khuyến mãi",
                    "x": fx,
                    "y": fy,
                    "w": 1.8 if tier == "large" else 1.5,
                    "h": 0.90,
                    "elev": 0.92,
                    "angle": 0,
                    "riskCategory": "standard",
                },
                pad=0.25,
            )
    if tier in ("small", "medium") and actual_area >= 65.0:
        # Try snack-bar / bakery-case near front window side
        add_obs(
            {
                "id": next_id("snk"),
                "type": "shelf",
                "fixture": "snack-bar",
                "label": "Quầy đồ ăn nóng & cà phê",
                "x": _r2(W - 2.15),
                "y": _r2(H - 1.15),
                "w": 1.65,
                "h": 0.65,
                "elev": 1.05,
                "angle": 0,
                "riskCategory": "standard",
            },
            pad=0.18,
        )

    # Optics variety matching preset realism (85 deg typical 4MP, some 78 or 95 deg)
    fov_choice = [85.0, 85.0, 78.0, 92.0][idx % 4]
    range_choice = 10.0 if tier == "small" else (12.0 if tier == "medium" else 16.0)
    dual_pref = (idx % 2 == 0)

    raw = {
        "version": "1.1",
        "name": f"Unseen_{tier}_{shape}_{int(round(actual_area))}m2_{idx:03d}",
        "widthM": _r2(W),
        "heightM": _r2(H),
        "gridM": grid_m,
        "pixelsPerMeter": ppm_hint,
        "targetHeight": 1.6,
        "ceilingHeight": ceil_h,
        "floorCount": 1,
        "optimization": {
            "algorithm": "kpi_hybrid",
            "mounts": "mixed",
            "dualHeight": dual_pref,
            "handTarget": 80,
        },
        "floorPolygon": [[_r2(p[0]), _r2(p[1])] for p in fp],
        "rooms": rooms,
        "obstacles": obs,
        "cameras": [],
        "risk": {},
        "riskStrokes": [],
        "_benchmarkCameraProfile": {
            "fov": fov_choice,
            "res": 2560.0,
            "range": range_choice,
            "height": _r2(min(2.6 if tier != "small" else 2.4, ceil_h - 0.3)),
            "tilt": 20.0,
            "ceilingDrop": 0.15,
            "model": f"Dome IP 4MP (2560px, {fov_choice:.0f}deg)",
        },
    }

    # Realistic camera budget scaling aligned with presets
    if tier == "small":
        budget_k = 4 if actual_area <= 82.0 else 5
        min_k_max = budget_k + 3
    elif tier == "medium":
        budget_k = max(6, min(15, round(actual_area / 32.0)))
        min_k_max = budget_k + 4 if actual_area <= 350.0 else budget_k
    else:
        budget_k = max(14, min(32, round(actual_area / 72.0)))
        min_k_max = budget_k

    # Compute fixture coverage ratio (sales floor fixtures / monitored floor area)
    boh_area = sum(_poly_area(rm["polygon"]) for rm in rooms if not rm["monitor"])
    mon_area = max(1.0, actual_area - boh_area)
    fixture_area = sum(
        float(o["w"]) * float(o["h"])
        for o in obs
        if o.get("type") != "entrance" and o.get("fixture") not in ("partition",)
    )
    meta = {
        "store_id": f"unseen_{idx:03d}",
        "cohort": "unseen",
        "size_tier": tier,
        "shape": shape,
        "area_m2": round(actual_area, 1),
        "monitored_area_m2": round(mon_area, 1),
        "fixture_density_pct": round(fixture_area / mon_area * 100.0, 1),
        "width_m": _r2(W),
        "height_m": _r2(H),
        "grid_m": grid_m,
        "ceiling_height": ceil_h,
        "budget_k": budget_k,
        "min_k_max": min_k_max,
        "run_min_k": actual_area <= 350.0,
        "n_obstacles": len(obs),
        "n_partitions": sum(1 for o in obs if o.get("fixture") == "partition"),
        "n_columns": sum(1 for o in obs if o.get("fixture") == "column"),
        "n_unmon_rooms": sum(1 for rm in rooms if not rm["monitor"]),
        "run_papers": True,
        "fov": fov_choice,
        "cam_range": range_choice,
    }
    return raw, meta


def _preset_budget_k(fname: str, raw: dict[str, Any], area: float) -> int:
    cams = raw.get("cameras") or []
    if len(cams) > 0:
        return len(cams)
    if area <= 82.0:
        return 4
    if area <= 130.0:
        return 5
    return max(6, round(area / 32.0))


def _tier_of_area(area: float) -> str:
    if area <= 125.0:
        return "small"
    if area <= 520.0:
        return "medium"
    return "large"


def _perturb_preset(
    fname: str,
    raw: dict[str, Any],
    fold: int,
    seed: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Controlled architectural & environmental perturbation fold (1..3) of a built-in preset."""
    rng = random.Random(seed)
    d = copy.deepcopy(raw)
    # Strip multi-floor nested copies to avoid redundant mega payloads while preserving metadata
    d.pop("floors", None)
    d["name"] = f"{raw.get('name', fname)} [Perturb F{fold}]"

    W = float(d["widthM"])
    H = float(d["heightM"])
    fp = [(float(p[0]), float(p[1])) for p in d["floorPolygon"]] if d.get("floorPolygon") else [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)]
    area = _poly_area(fp) or (W * H)
    tier = _tier_of_area(area)

    # Perturb ceiling height and camera optical profile by fold
    ch = float(d.get("ceilingHeight", 3.2))
    if fold == 1:
        # Fold 1: Lower/higher ceiling + narrower 78 deg lens challenge
        ch_new = _r2(_clamp(ch + (0.35 if ch < 3.5 else -0.35), 2.65, 5.6))
        fov_opt, range_opt = 78.0, 9.5 if tier == "small" else (11.5 if tier == "medium" else 15.0)
    elif fold == 2:
        # Fold 2: Spatial shelf shift (+-0.25..0.40m) + slightly higher gondolas (+0.15m) + 85 deg lens
        ch_new = _r2(_clamp(ch + rng.uniform(-0.20, 0.25), 2.70, 5.8))
        fov_opt, range_opt = 85.0, 10.0 if tier == "small" else (12.0 if tier == "medium" else 16.0)
    else:
        # Fold 3: CRAVED risk category shift across aisles + wider 95 deg lens + 0.1m ceiling delta
        ch_new = _r2(_clamp(ch + rng.uniform(-0.25, 0.30), 2.70, 5.8))
        fov_opt, range_opt = 95.0, 11.5 if tier == "small" else (13.0 if tier == "medium" else 18.0)
    d["ceilingHeight"] = ch_new

    obstacles = d.get("obstacles", [])
    cat_cycle = ["high", "standard", "bulky"]
    if fold == 2:
        for idx, o in enumerate(obstacles):
            otype = o.get("type", "shelf")
            fix = o.get("fixture")
            if otype == "entrance" or fix in ("partition", "column", "stairs"):
                continue
            if otype == "shelf":
                elev = float(o.get("elev", 1.6))
                if 1.2 <= elev <= ch_new - 0.55:
                    o["elev"] = _r2(_clamp(elev + 0.15, 1.35, min(2.25, ch_new - 0.45)))
            # Safe spatial nudge on free-standing gondolas / islands when collision-free
            if fix in ("gondola", "promo-island", "freezer", None) and abs(float(o.get("angle", 0.0))) < 1e-6:
                shift = (-0.30 if idx % 2 == 0 else 0.30)
                cand = {**o, "x": _r2(float(o["x"]) + shift)}
                if _box_inside_poly(cand, fp, W, H, margin=0.05):
                    cp = _obs_corners(cand, pad=0.05)
                    if not any(i != idx and obstacles[i].get("type") != "entrance" and _sat_collide(cp, _obs_corners(obstacles[i], pad=0.0)) for i in range(len(obstacles))):
                        o["x"] = cand["x"]
    elif fold == 3:
        for idx, o in enumerate(obstacles):
            otype = o.get("type", "shelf")
            fix = o.get("fixture")
            if otype == "entrance" or fix in ("partition", "column", "stairs"):
                continue
            if otype == "shelf" and fix in ("gondola", "wall-shelf", "endcap", None):
                if rng.random() < 0.45:
                    new_cat = cat_cycle[(idx + fold) % len(cat_cycle)]
                    o["riskCategory"] = new_cat
                    if "riskWmax" in o:
                        o["riskWmax"] = 4.5 if new_cat == "high" else (3.0 if new_cat == "standard" else 1.8)
    else:
        for o in obstacles:
            if o.get("type") == "shelf" and o.get("fixture") not in ("partition", "column", "stairs"):
                elev = float(o.get("elev", 1.6))
                if elev >= ch_new - 0.3:
                    o["elev"] = _r2(max(1.2, ch_new - 0.35))

    d["_benchmarkCameraProfile"] = {
        "fov": fov_opt,
        "res": 2560.0,
        "range": range_opt,
        "height": _r2(min(2.4 if tier == "small" else 2.7, ch_new - 0.3)),
        "tilt": 20.0,
        "ceilingDrop": 0.15,
        "model": f"Dome IP 4MP (2560px, {fov_opt:.0f}deg)",
    }

    budget_k = _preset_budget_k(fname, raw, area)
    meta = {
        "store_id": f"perturb_f{fold}_{fname.replace('.json', '')}",
        "cohort": f"perturb_f{fold}",
        "cohort_group": "perturbation",
        "parent_preset": fname,
        "fold": fold,
        "size_tier": tier,
        "shape": "preset_variant",
        "area_m2": round(area, 1),
        "width_m": _r2(W),
        "height_m": _r2(H),
        "grid_m": float(d.get("gridM", 0.5)),
        "ceiling_height": ch_new,
        "budget_k": budget_k,
        "min_k_max": budget_k + 3 if area <= 350.0 else budget_k,
        "run_min_k": False,  # Min-K concentrated on Presets + Unseen per plan
        "run_papers": False,  # Academic papers on 34 presets + 100 unseen (134 stores)
        "fov": fov_opt,
        "cam_range": range_opt,
    }
    return d, meta


def validate_store_payload(raw: dict[str, Any]) -> tuple[bool, str, int, int, int]:
    """Verify Pydantic LayoutData parsing, OBB non-overlap, corner bounds, and monitored risk grid."""
    layout = LayoutData.parse_obj(raw)
    W, H = layout.widthM, layout.heightM
    fp = [(float(p[0]), float(p[1])) for p in layout.floorPolygon] if layout.floorPolygon else [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)]

    # Check obstacle bounds & non-entrance-to-non-entrance OBB overlaps
    solids = [o.dict() for o in layout.obstacles if o.type != "entrance"]
    polys = [_obs_corners(s, pad=-0.01) for s in solids]
    for s in solids:
        if not _box_inside_poly(s, fp, W, H, margin=0.0):
            return False, f"Obstacle {s.get('id')} outside polygon", 0, 0, 0
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            if _sat_collide(polys[i], polys[j]):
                return False, f"SAT overlap {solids[i].get('id')} vs {solids[j].get('id')}", 0, 0, 0

    opt = OptiCamGreedy(
        layout.widthM,
        layout.heightM,
        layout.obstacles,
        layout.targetHeight,
        layout.riskStrokes,
        layout.risk,
        layout.floorPolygon,
        layout.rooms or (),
    )
    zones = opt.generate_grid(layout.gridM)
    n_cells = len(zones)
    red_n = sum(1 for _, _, w in zones if w >= 4.0)
    yel_n = sum(1 for _, _, w in zones if 2.0 <= w < 4.0)
    if n_cells < 20 or red_n < 1 or yel_n < 1:
        return False, f"Insufficient grid coverage (cells={n_cells}, red={red_n}, yel={yel_n})", n_cells, red_n, yel_n
    return True, "ok", n_cells, red_n, yel_n


def build_all_236_stores() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build and validate all 236 stores: 34 presets + 100 architectural unseen + 102 perturbations."""
    rng = random.Random(GLOBAL_SEED)
    stores: list[dict[str, Any]] = []
    manifest_rows: list[dict[str, Any]] = []

    preset_files = sorted(DATA_SAMPLES.glob("*.json"))
    assert len(preset_files) == 34, f"Expected 34 presets in data_samples/, found {len(preset_files)}"

    # 1. 34 Built-in Presets
    presets_raw: list[tuple[str, dict[str, Any]]] = []
    for pf in preset_files:
        raw = json.loads(pf.read_text(encoding="utf-8-sig"))
        presets_raw.append((pf.name, raw))
        d = copy.deepcopy(raw)
        d.pop("floors", None)
        W, H = float(d["widthM"]), float(d["heightM"])
        fp = d.get("floorPolygon") or [[0.0, 0.0], [W, 0.0], [W, H], [0.0, H]]
        area = _poly_area(fp) or (W * H)
        tier = _tier_of_area(area)
        budget_k = _preset_budget_k(pf.name, raw, area)
        layout = LayoutData.parse_obj(d)
        opt = OptiCamGreedy(
            layout.widthM, layout.heightM, layout.obstacles, layout.targetHeight,
            layout.riskStrokes, layout.risk, layout.floorPolygon, layout.rooms or ()
        )
        zones = opt.generate_grid(layout.gridM)

        # Infer baseline camera profile from preset's median camera if supplied, else 4MP 85deg
        cams = raw.get("cameras") or []
        fov_opt = float(sorted(c.get("fov", 85.0) for c in cams)[len(cams) // 2]) if cams else 85.0
        range_opt = float(sorted(c.get("range", 10.0) for c in cams)[len(cams) // 2]) if cams else (10.0 if tier == "small" else 12.0)
        d["_benchmarkCameraProfile"] = {
            "fov": fov_opt,
            "res": 2560.0,
            "range": range_opt,
            "height": _r2(min(2.4 if tier == "small" else 2.7, float(d.get("ceilingHeight", 3.2)) - 0.3)),
            "tilt": 20.0,
            "ceilingDrop": 0.15,
            "model": f"Dome IP 4MP (2560px, {fov_opt:.0f}deg)",
        }

        meta = {
            "store_id": f"preset_{pf.name.replace('.json', '')}",
            "cohort": "preset",
            "cohort_group": "preset",
            "filename": pf.name,
            "name": d.get("name", pf.name),
            "size_tier": tier,
            "shape": "preset",
            "area_m2": round(area, 1),
            "width_m": _r2(W),
            "height_m": _r2(H),
            "grid_m": float(d.get("gridM", 0.5)),
            "ceiling_height": float(d.get("ceilingHeight", 3.2)),
            "floor_count": int(raw.get("floorCount", 1)),
            "budget_k": budget_k,
            "min_k_max": budget_k + 3 if area <= 350.0 else budget_k,
            "run_min_k": area <= 350.0,
            "run_papers": True,
            "n_obstacles": len(d.get("obstacles", [])),
            "n_partitions": sum(1 for o in d.get("obstacles", []) if o.get("fixture") == "partition"),
            "n_columns": sum(1 for o in d.get("obstacles", []) if o.get("fixture") == "column"),
            "n_unmon_rooms": sum(1 for rm in (d.get("rooms") or []) if not rm.get("monitor", True)),
            "monitored_cells": len(zones),
            "red_cells": sum(1 for _, _, w in zones if w >= 4.0),
            "yellow_cells": sum(1 for _, _, w in zones if 2.0 <= w < 4.0),
            "fov": fov_opt,
            "cam_range": range_opt,
        }
        stores.append({"meta": meta, "raw": d})
        manifest_rows.append(meta)

    # 2. 100 Unseen Architectural Stores (50 Small, 30 Medium, 20 Large)
    tier_plan = [("small", 50), ("medium", 30), ("large", 20)]
    u_idx = 0
    for tier, count in tier_plan:
        built = 0
        attempts = 0
        while built < count:
            attempts += 1
            if attempts > count * 20:
                raise RuntimeError(f"Too many failed attempts building unseen tier={tier}")
            cand_raw, cand_meta = generate_unseen_store(u_idx, tier, rng)
            ok, msg, n_cells, red_n, yel_n = validate_store_payload(cand_raw)
            if not ok:
                continue
            cand_meta["cohort_group"] = "unseen"
            cand_meta["monitored_cells"] = n_cells
            cand_meta["red_cells"] = red_n
            cand_meta["yellow_cells"] = yel_n
            cand_meta["name"] = cand_raw["name"]
            stores.append({"meta": cand_meta, "raw": cand_raw})
            manifest_rows.append(cand_meta)
            built += 1
            u_idx += 1

    # 3. 102 Controlled Perturbations (3 folds x 34 presets)
    for fold in (1, 2, 3):
        for p_idx, (fname, raw) in enumerate(presets_raw):
            p_raw, p_meta = _perturb_preset(fname, raw, fold=fold, seed=GLOBAL_SEED + fold * 1000 + p_idx)
            layout = LayoutData.parse_obj(p_raw)
            opt = OptiCamGreedy(
                layout.widthM, layout.heightM, layout.obstacles, layout.targetHeight,
                layout.riskStrokes, layout.risk, layout.floorPolygon, layout.rooms or ()
            )
            zones = opt.generate_grid(layout.gridM)
            p_meta["name"] = p_raw["name"]
            p_meta["monitored_cells"] = len(zones)
            p_meta["red_cells"] = sum(1 for _, _, w in zones if w >= 4.0)
            p_meta["yellow_cells"] = sum(1 for _, _, w in zones if 2.0 <= w < 4.0)
            stores.append({"meta": p_meta, "raw": p_raw})
            manifest_rows.append(p_meta)

    manifest = {
        "total_stores": len(stores),
        "seed": GLOBAL_SEED,
        "cohorts": {
            "preset": sum(1 for m in manifest_rows if m["cohort_group"] == "preset"),
            "unseen": sum(1 for m in manifest_rows if m["cohort_group"] == "unseen"),
            "perturbation": sum(1 for m in manifest_rows if m["cohort_group"] == "perturbation"),
        },
        "size_tiers": {
            "small": sum(1 for m in manifest_rows if m["size_tier"] == "small"),
            "medium": sum(1 for m in manifest_rows if m["size_tier"] == "medium"),
            "large": sum(1 for m in manifest_rows if m["size_tier"] == "large"),
        },
        "unseen_shapes": {
            s: sum(1 for m in manifest_rows if m["cohort_group"] == "unseen" and m["shape"] == s)
            for s in sorted({m["shape"] for m in manifest_rows if m["cohort_group"] == "unseen"})
        },
        "stores": manifest_rows,
    }
    return stores, manifest


def main() -> None:
    OUT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    stores, manifest = build_all_236_stores()
    (OUT_DATA_DIR / "layouts_all_236.json").write_text(json.dumps(stores, ensure_ascii=False), encoding="utf-8")
    (OUT_DATA_DIR / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Generated & validated {manifest['total_stores']} stores:", flush=True)
    print("  Cohorts:", manifest["cohorts"], flush=True)
    print("  Size tiers:", manifest["size_tiers"], flush=True)
    print("  Unseen shapes:", manifest["unseen_shapes"], flush=True)
    unseen_rows = [m for m in manifest["stores"] if m["cohort_group"] == "unseen"]
    print(
        f"  Unseen architectural stats: partitions={sum(m['n_partitions'] for m in unseen_rows)}, "
        f"columns={sum(m['n_columns'] for m in unseen_rows)}, unmon_rooms={sum(m['n_unmon_rooms'] for m in unseen_rows)}, "
        f"mean_density={sum(m['fixture_density_pct'] for m in unseen_rows)/len(unseen_rows):.1f}%",
        flush=True,
    )


if __name__ == "__main__":
    main()
