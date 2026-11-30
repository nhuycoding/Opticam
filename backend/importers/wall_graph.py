"""Planar wall-graph extraction, Shapely polygonize room segmentation, and commercial room classifier."""

from __future__ import annotations

import math
import re
from typing import Any

import cv2
import numpy as np
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import polygonize, unary_union

# kind -> (default_english_name, monitor, default_risk_weight, default_dori_target)
ROOM_PROFILES: dict[str, tuple[str, bool, float, str]] = {
    "retail": ("Sales Floor", True, 1.5, "recognize"),
    "cashier": ("Cashier", True, 3.5, "identify"),
    "lobby": ("Lobby", True, 2.5, "identify"),
    "corridor": ("Corridor", True, 2.0, "recognize"),
    "storage": ("Storage", True, 2.5, "recognize"),
    "backroom": ("Backroom", True, 2.0, "observe"),
    "office": ("Office", True, 1.5, "observe"),
    "restroom": ("Restroom", False, 0.0, "none"),
    "changing_room": ("Changing Room", False, 0.0, "none"),
    "other": ("Zone", True, 1.0, "observe"),
}


def _round2(v: float) -> float:
    return round(float(v), 2)


def _point_in_poly(x: float, y: float, poly: list[list[float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def _skeletonize_binary(mask: np.ndarray, max_iters: int = 24) -> np.ndarray:
    """Pure-OpenCV morphological skeletonization compatible with all opencv-python builds."""
    img = (mask > 0).astype(np.uint8) * 255
    skel = np.zeros_like(img)
    kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(max_iters):
        eroded = cv2.erode(img, kernel)
        opened = cv2.dilate(eroded, kernel)
        subset = cv2.subtract(img, opened)
        skel = cv2.bitwise_or(skel, subset)
        img = eroded
        if not np.any(img):
            break
    return skel


def _perim_edges_from_poly(
    floor_poly: list[list[float]] | None,
    width_m: float,
    height_m: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    poly = (
        floor_poly
        if floor_poly and len(floor_poly) >= 3
        else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    )
    return [((float(poly[i][0]), float(poly[i][1])), (float(poly[(i + 1) % len(poly)][0]), float(poly[(i + 1) % len(poly)][1]))) for i in range(len(poly))]


def _gap_has_ink(
    ink_crop: np.ndarray,
    gx0: float,
    gy0: float,
    gx1: float,
    gy1: float,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
) -> bool:
    px0 = max(0, min(rw_px - 1, int(math.floor((min(gx0, gx1) / width_m) * rw_px))))
    py0 = max(0, min(rh_px - 1, int(math.floor((min(gy0, gy1) / height_m) * rh_px))))
    px1 = max(px0 + 1, min(rw_px, int(math.ceil((max(gx0, gx1) / width_m) * rw_px))))
    py1 = max(py0 + 1, min(rh_px, int(math.ceil((max(gy0, gy1) / height_m) * rh_px))))
    roi = ink_crop[py0:py1, px0:px1]
    return bool(roi.size and float(np.mean(roi > 0)) >= 0.25)


def _extend_hv_partitions(
    partitions: list[dict[str, Any]],
    floor_poly: list[list[float]] | None,
    ink_crop: np.ndarray,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
) -> list[dict[str, Any]]:
    """Extend H/V interior partitions along ink_crop and snap flush to perimeter & T/L junctions."""
    if not partitions or rw_px <= 0 or rh_px <= 0 or width_m <= 0 or height_m <= 0:
        return partitions

    perim_edges = _perim_edges_from_poly(floor_poly, width_m, height_m)
    max_ext_px = max(12, int(min(rw_px, rh_px) * 0.10))
    boxes: list[dict[str, Any]] = []

    for p in partitions:
        x0_m = float(p["x"])
        y0_m = float(p["y"])
        x1_m = x0_m + float(p["w"])
        y1_m = y0_m + float(p["h"])
        is_horiz = float(p["w"]) >= float(p["h"])

        x0_px = max(0, min(rw_px - 1, int(round((x0_m / width_m) * rw_px))))
        y0_px = max(0, min(rh_px - 1, int(round((y0_m / height_m) * rh_px))))
        x1_px = max(x0_px + 1, min(rw_px, int(round((x1_m / width_m) * rw_px))))
        y1_px = max(y0_px + 1, min(rh_px, int(round((y1_m / height_m) * rh_px))))

        if is_horiz:
            ym = (y0_m + y1_m) * 0.5
            min_x_m = max(
                [
                    (ax + bx) * 0.5
                    for (ax, ay), (bx, by) in perim_edges
                    if abs(ax - bx) <= 0.08
                    and min(ay, by) - 0.15 <= ym <= max(ay, by) + 0.15
                    and (ax + bx) * 0.5 <= x0_m + 0.05
                ],
                default=0.0,
            )
            max_x_m = min(
                [
                    (ax + bx) * 0.5
                    for (ax, ay), (bx, by) in perim_edges
                    if abs(ax - bx) <= 0.08
                    and min(ay, by) - 0.15 <= ym <= max(ay, by) + 0.15
                    and (ax + bx) * 0.5 >= x1_m - 0.05
                ],
                default=width_m,
            )
            min_x_px = max(0, int(round((min_x_m / width_m) * rw_px)))
            max_x_px = min(rw_px, int(round((max_x_m / width_m) * rw_px)) + 1)

            cy_px = (y0_px + y1_px) // 2
            ry_a, ry_b = max(0, cy_px - 1), min(rh_px, cy_px + 2)
            best_left = x0_px
            gap = 0
            for col in range(x0_px - 1, max(min_x_px - 1, x0_px - max_ext_px - 1), -1):
                if np.any(ink_crop[ry_a:ry_b, col] > 0):
                    best_left = col
                    gap = 0
                else:
                    gap += 1
                    if gap > 2:
                        break
            best_right = x1_px
            gap = 0
            for col in range(x1_px, min(max_x_px, x1_px + max_ext_px)):
                if np.any(ink_crop[ry_a:ry_b, col] > 0):
                    best_right = col + 1
                    gap = 0
                else:
                    gap += 1
                    if gap > 2:
                        break
            x0_m = max(min_x_m, (best_left / rw_px) * width_m)
            x1_m = min(max_x_m, (best_right / rw_px) * width_m)
        else:
            xm = (x0_m + x1_m) * 0.5
            min_y_m = max(
                [
                    (ay + by) * 0.5
                    for (ax, ay), (bx, by) in perim_edges
                    if abs(ay - by) <= 0.08
                    and min(ax, bx) - 0.15 <= xm <= max(ax, bx) + 0.15
                    and (ay + by) * 0.5 <= y0_m + 0.05
                ],
                default=0.0,
            )
            max_y_m = min(
                [
                    (ay + by) * 0.5
                    for (ax, ay), (bx, by) in perim_edges
                    if abs(ay - by) <= 0.08
                    and min(ax, bx) - 0.15 <= xm <= max(ax, bx) + 0.15
                    and (ay + by) * 0.5 >= y1_m - 0.05
                ],
                default=height_m,
            )
            min_y_px = max(0, int(round((min_y_m / height_m) * rh_px)))
            max_y_px = min(rh_px, int(round((max_y_m / height_m) * rh_px)) + 1)

            cx_px = (x0_px + x1_px) // 2
            rx_a, rx_b = max(0, cx_px - 1), min(rw_px, cx_px + 2)
            best_top = y0_px
            gap = 0
            for row in range(y0_px - 1, max(min_y_px - 1, y0_px - max_ext_px - 1), -1):
                if np.any(ink_crop[row, rx_a:rx_b] > 0):
                    best_top = row
                    gap = 0
                else:
                    gap += 1
                    if gap > 2:
                        break
            best_bot = y1_px
            gap = 0
            for row in range(y1_px, min(max_y_px, y1_px + max_ext_px)):
                if np.any(ink_crop[row, rx_a:rx_b] > 0):
                    best_bot = row + 1
                    gap = 0
                else:
                    gap += 1
                    if gap > 2:
                        break
            y0_m = max(min_y_m, (best_top / rh_px) * height_m)
            y1_m = min(max_y_m, (best_bot / rh_px) * height_m)

        boxes.append({
            "src": p,
            "is_horiz": is_horiz,
            "x0": x0_m,
            "y0": y0_m,
            "x1": x1_m,
            "y1": y1_m,
        })

    for b in boxes:
        if b["is_horiz"]:
            ym = (b["y0"] + b["y1"]) * 0.5
            for (ax, ay), (bx, by) in perim_edges:
                if abs(ax - bx) <= 0.08:
                    ex = (ax + bx) * 0.5
                    if min(ay, by) - 0.15 <= ym <= max(ay, by) + 0.15:
                        if -0.08 <= b["x0"] - ex <= 0.18:
                            b["x0"] = ex
                        if -0.08 <= ex - b["x1"] <= 0.18:
                            b["x1"] = ex
        else:
            xm = (b["x0"] + b["x1"]) * 0.5
            for (ax, ay), (bx, by) in perim_edges:
                if abs(ay - by) <= 0.08:
                    ey = (ay + by) * 0.5
                    if min(ax, bx) - 0.15 <= xm <= max(ax, bx) + 0.15:
                        if -0.08 <= b["y0"] - ey <= 0.18:
                            b["y0"] = ey
                        if -0.08 <= ey - b["y1"] <= 0.18:
                            b["y1"] = ey

    h_boxes = [b for b in boxes if b["is_horiz"]]
    v_boxes = [b for b in boxes if not b["is_horiz"]]
    for hb in h_boxes:
        hym = (hb["y0"] + hb["y1"]) * 0.5
        for vb in v_boxes:
            vxm = (vb["x0"] + vb["x1"]) * 0.5
            if vb["y0"] - 0.25 <= hym <= vb["y1"] + 0.25:
                gap_l = hb["x0"] - vb["x1"]
                if 0.0 <= gap_l <= 0.25 and (gap_l <= 0.10 or _gap_has_ink(ink_crop, vb["x1"], hb["y0"], hb["x0"], hb["y1"], rw_px, rh_px, width_m, height_m)):
                    hb["x0"] = vb["x0"]
                gap_r = vb["x0"] - hb["x1"]
                if 0.0 <= gap_r <= 0.25 and (gap_r <= 0.10 or _gap_has_ink(ink_crop, hb["x1"], hb["y0"], vb["x0"], hb["y1"], rw_px, rh_px, width_m, height_m)):
                    hb["x1"] = vb["x1"]
            if hb["x0"] - 0.25 <= vxm <= hb["x1"] + 0.25:
                gap_t = vb["y0"] - hb["y1"]
                if 0.0 <= gap_t <= 0.25 and (gap_t <= 0.10 or _gap_has_ink(ink_crop, vb["x0"], hb["y1"], vb["x1"], vb["y0"], rw_px, rh_px, width_m, height_m)):
                    vb["y0"] = hb["y0"]
                gap_b = hb["y0"] - vb["y1"]
                if 0.0 <= gap_b <= 0.25 and (gap_b <= 0.10 or _gap_has_ink(ink_crop, vb["x0"], vb["y1"], vb["x1"], hb["y0"], rw_px, rh_px, width_m, height_m)):
                    vb["y1"] = hb["y1"]

    updated: list[dict[str, Any]] = []
    for b in boxes:
        p = dict(b["src"])
        x0 = max(0.0, min(width_m, b["x0"]))
        y0 = max(0.0, min(height_m, b["y0"]))
        x1 = max(0.0, min(width_m, b["x1"]))
        y1 = max(0.0, min(height_m, b["y1"]))
        nw = max(0.15, x1 - x0)
        nh = max(0.15, y1 - y0)
        x0 = max(0.0, min(width_m - nw, x0))
        y0 = max(0.0, min(height_m - nh, y0))
        p["x"] = _round2(x0)
        p["y"] = _round2(y0)
        p["w"] = _round2(nw)
        p["h"] = _round2(nh)
        updated.append(p)
    return updated


def _merge_collinear_segments(
    segs: list[tuple[tuple[float, float], tuple[float, float], float]],
    ang_tol_deg: float = 4.0,
    perp_tol_m: float = 0.14,
    gap_tol_m: float = 0.25,
) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    if len(segs) <= 1:
        return segs

    used = [False] * len(segs)
    merged: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    for i, s1 in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        p1, p2, thick = s1
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        slen = math.hypot(dx, dy)
        if slen < 1e-4:
            continue
        ux, uy = dx / slen, dy / slen
        ang1 = math.degrees(math.atan2(uy, ux)) % 180.0
        nx, ny = -uy, ux

        projs = [0.0, slen]
        thicks = [thick]

        changed = True
        while changed:
            changed = False
            for j, s2 in enumerate(segs):
                if used[j]:
                    continue
                q1, q2, t2 = s2
                qdx, qdy = q2[0] - q1[0], q2[1] - q1[1]
                qlen = math.hypot(qdx, qdy)
                if qlen < 1e-4:
                    used[j] = True
                    continue
                ang2 = math.degrees(math.atan2(qdy, qdx)) % 180.0
                adiff = min(abs(ang1 - ang2), 180.0 - abs(ang1 - ang2))
                if adiff > ang_tol_deg:
                    continue
                off1 = abs((q1[0] - p1[0]) * nx + (q1[1] - p1[1]) * ny)
                off2 = abs((q2[0] - p1[0]) * nx + (q2[1] - p1[1]) * ny)
                if max(off1, off2) > perp_tol_m:
                    continue
                pr1 = (q1[0] - p1[0]) * ux + (q1[1] - p1[1]) * uy
                pr2 = (q2[0] - p1[0]) * ux + (q2[1] - p1[1]) * uy
                lo_c, hi_c = min(projs), max(projs)
                lo_q, hi_q = min(pr1, pr2), max(pr1, pr2)
                if hi_q < lo_c - gap_tol_m or lo_q > hi_c + gap_tol_m:
                    continue
                used[j] = True
                projs.extend([lo_q, hi_q])
                thicks.append(t2)
                changed = True

        lo, hi = min(projs), max(projs)
        merged.append((
            (_round2(p1[0] + ux * lo), _round2(p1[1] + uy * lo)),
            (_round2(p1[0] + ux * hi), _round2(p1[1] + uy * hi)),
            _round2(sum(thicks) / len(thicks)),
        ))

    return merged


def _extend_point_along_ink(
    pt: tuple[float, float],
    dir_x: float,
    dir_y: float,
    ink_crop: np.ndarray,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    max_steps_px: int,
) -> tuple[float, float]:
    """Walk pixel-by-pixel from an endpoint along its tangent while CAD ink supports it."""
    if rw_px <= 1 or rh_px <= 1 or width_m <= 0 or height_m <= 0:
        return pt
    m_per_px_x = width_m / rw_px
    m_per_px_y = height_m / rh_px
    step_px_m = 0.5 * (m_per_px_x + m_per_px_y)
    cur_x, cur_y = pt
    last_hit = pt
    gap = 0
    for _ in range(max_steps_px):
        cur_x += dir_x * step_px_m
        cur_y += dir_y * step_px_m
        px = int(round((cur_x / width_m) * rw_px))
        py = int(round((cur_y / height_m) * rh_px))
        if not (0 <= px < rw_px and 0 <= py < rh_px):
            break
        roi = ink_crop[max(0, py - 1) : min(rh_px, py + 2), max(0, px - 1) : min(rw_px, px + 2)]
        if np.any(roi > 0):
            last_hit = (cur_x, cur_y)
            gap = 0
        else:
            gap += 1
            if gap > 3:
                break
    return (_round2(max(0.0, min(width_m, last_hit[0]))), _round2(max(0.0, min(height_m, last_hit[1]))))


def _min_dist_to_segments(
    pt: tuple[float, float],
    targets: list[tuple[tuple[float, float], tuple[float, float]]],
) -> float:
    px, py = pt
    best = float("inf")
    for a, b in targets:
        vx, vy = b[0] - a[0], b[1] - a[1]
        v2 = vx * vx + vy * vy
        t = 0.0 if v2 < 1e-8 else max(0.0, min(1.0, ((px - a[0]) * vx + (py - a[1]) * vy) / v2))
        d = math.hypot(px - (a[0] + t * vx), py - (a[1] + t * vy))
        if d < best:
            best = d
    return best


def _snap_endpoint_to_segments(
    pt: tuple[float, float],
    targets: list[tuple[tuple[float, float], tuple[float, float]]],
    max_dist_m: float = 0.28,
) -> tuple[float, float]:
    best = pt
    best_d = max_dist_m
    px, py = pt
    for a, b in targets:
        # Snap to endpoint first if closer
        for ep in (a, b):
            de = math.hypot(px - ep[0], py - ep[1])
            if de < best_d:
                best_d = de
                best = ep
        # Or perpendicular projection onto segment
        vx, vy = b[0] - a[0], b[1] - a[1]
        v2 = vx * vx + vy * vy
        if v2 < 1e-8:
            continue
        t = ((px - a[0]) * vx + (py - a[1]) * vy) / v2
        if 0.0 <= t <= 1.0:
            proj = (a[0] + t * vx, a[1] + t * vy)
            dp = math.hypot(px - proj[0], py - proj[1])
            if dp < best_d:
                best_d = dp
                best = proj
    return (_round2(best[0]), _round2(best[1]))


def extract_wall_segments_from_mask(
    arch_crop: np.ndarray,
    ink_crop: np.ndarray,
    eroded_interior_crop: np.ndarray,
    floor_poly: list[list[float]] | None,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    ceiling_height: float = 3.2,
) -> tuple[list[tuple[tuple[float, float], tuple[float, float], float]], list[dict[str, Any]], np.ndarray]:
    """Extract H/V and arbitrary-angle interior wall segments, extend/snap junctions, and emit partitions.

    Returns (wall_segments_m, partition_obstacles, wall_lines_mask).
    """
    room_walls = cv2.bitwise_and(arch_crop, eroded_interior_crop)
    h_len = max(8, min(int(rw_px * 0.035), int((0.40 / max(1.0, width_m)) * rw_px)))
    v_len = max(8, min(int(rh_px * 0.035), int((0.40 / max(1.0, height_m)) * rh_px)))
    h_walls = cv2.morphologyEx(room_walls, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (h_len, 1)))
    v_walls = cv2.morphologyEx(room_walls, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_len)))

    wall_lines_mask = np.zeros_like(room_walls)
    raw_hv_partitions: list[dict[str, Any]] = []
    for wmask in (h_walls, v_walls):
        wcnts, _ = cv2.findContours(wmask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for wc in wcnts:
            wx, wy, wbw, wbh = cv2.boundingRect(wc)
            ox = (wx / rw_px) * width_m
            oy = (wy / rh_px) * height_m
            ow = max(0.15, (wbw / rw_px) * width_m)
            oh = max(0.15, (wbh / rh_px) * height_m)
            long_s, short_s = max(ow, oh), min(ow, oh)
            if long_s >= 0.42 and short_s <= 0.38 and (long_s / max(0.05, short_s)) >= 2.0:
                raw_hv_partitions.append({
                    "name": "Partition Wall",
                    "type": "shelf",
                    "fixture": "partition",
                    "x": ox,
                    "y": oy,
                    "w": ow,
                    "h": oh,
                    "elev": ceiling_height,
                })

    raw_hv_partitions = _extend_hv_partitions(
        raw_hv_partitions,
        floor_poly,
        ink_crop,
        rw_px,
        rh_px,
        width_m,
        height_m,
    )

    perim_edges = _perim_edges_from_poly(floor_poly, width_m, height_m)

    def _hugs_perimeter(part: dict[str, Any]) -> bool:
        x0, y0 = float(part["x"]), float(part["y"])
        pw, ph = float(part["w"]), float(part["h"])
        x1, y1 = x0 + pw, y0 + ph
        is_h = pw >= ph
        for (ax, ay), (bx, by) in perim_edges:
            if is_h and abs(ay - by) <= 0.12:
                ym = (y0 + y1) * 0.5
                ey = (ay + by) * 0.5
                overlap = min(x1, max(ax, bx)) - max(x0, min(ax, bx))
                if abs(ym - ey) <= 0.22 and overlap >= min(0.35, pw * 0.55):
                    return True
            elif (not is_h) and abs(ax - bx) <= 0.12:
                xm = (x0 + x1) * 0.5
                ex = (ax + bx) * 0.5
                overlap = min(y1, max(ay, by)) - max(y0, min(ay, by))
                if abs(xm - ex) <= 0.22 and overlap >= min(0.35, ph * 0.55):
                    return True
        return False

    non_perim_parts = [p for p in raw_hv_partitions if not _hugs_perimeter(p)]
    long_wall_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    part_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for p in non_perim_parts:
        x0, y0, pw, ph = float(p["x"]), float(p["y"]), float(p["w"]), float(p["h"])
        if pw >= ph:
            cy = y0 + ph * 0.5
            seg = ((x0, cy), (x0 + pw, cy))
        else:
            cx = x0 + pw * 0.5
            seg = ((cx, y0), (cx, y0 + ph))
        part_lines.append(seg)
        if max(pw, ph) >= 1.15:
            long_wall_lines.append(seg)

    def _is_floating_gondola_spine(part: dict[str, Any], seg: tuple[tuple[float, float], tuple[float, float]]) -> bool:
        ep_a, ep_b = seg
        targets = [t for t in (perim_edges + long_wall_lines) if t != seg]
        if min(_min_dist_to_segments(ep_a, targets), _min_dist_to_segments(ep_b, targets)) <= 0.45:
            return False
        if rw_px <= 0 or rh_px <= 0 or width_m <= 0 or height_m <= 0:
            return False
        x0, y0, pw, ph = float(part["x"]), float(part["y"]), float(part["w"]), float(part["h"])
        is_h = pw >= ph
        if is_h:
            px0 = max(0, min(rw_px - 1, int(round((x0 / width_m) * rw_px))))
            px1 = max(px0 + 1, min(rw_px, int(round(((x0 + pw) / width_m) * rw_px))))
            cy_px = int(round(((y0 + ph * 0.5) / height_m) * rh_px))
            d_lo = max(4, int(round((0.15 / height_m) * rh_px)))
            d_hi = max(d_lo + 2, int(round((0.55 / height_m) * rh_px)))
            above = ink_crop[max(0, cy_px - d_hi) : max(0, cy_px - d_lo), px0:px1]
            below = ink_crop[min(rh_px, cy_px + d_lo) : min(rh_px, cy_px + d_hi), px0:px1]
            cov_a = float(np.mean(np.any(above > 0, axis=0))) if above.size else 0.0
            cov_b = float(np.mean(np.any(below > 0, axis=0))) if below.size else 0.0
            return cov_a >= 0.45 and cov_b >= 0.45
        py0 = max(0, min(rh_px - 1, int(round((y0 / height_m) * rh_px))))
        py1 = max(py0 + 1, min(rh_px, int(round(((y0 + ph) / height_m) * rh_px))))
        cx_px = int(round(((x0 + pw * 0.5) / width_m) * rw_px))
        d_lo = max(4, int(round((0.15 / width_m) * rw_px)))
        d_hi = max(d_lo + 2, int(round((0.55 / width_m) * rw_px)))
        left = ink_crop[py0:py1, max(0, cx_px - d_hi) : max(0, cx_px - d_lo)]
        right = ink_crop[py0:py1, min(rw_px, cx_px + d_lo) : min(rw_px, cx_px + d_hi)]
        cov_l = float(np.mean(np.any(left > 0, axis=1))) if left.size else 0.0
        cov_r = float(np.mean(np.any(right > 0, axis=1))) if right.size else 0.0
        return cov_l >= 0.45 and cov_r >= 0.45

    # Drop completely floating furniture/gondola clusters (>0.45m from perimeter) whose footprint is compact/shaded
    n_parts = len(non_perim_parts)
    if n_parts > 0:
        adj: list[list[int]] = [[] for _ in range(n_parts)]
        for i in range(n_parts):
            a1, b1 = part_lines[i]
            for j in range(i + 1, n_parts):
                a2, b2 = part_lines[j]
                if min(
                    _min_dist_to_segments(a1, [part_lines[j]]),
                    _min_dist_to_segments(b1, [part_lines[j]]),
                    _min_dist_to_segments(a2, [part_lines[i]]),
                    _min_dist_to_segments(b2, [part_lines[i]]),
                ) <= 0.30:
                    adj[i].append(j)
                    adj[j].append(i)
        visited = [False] * n_parts
        floating_idx: set[int] = set()
        for start in range(n_parts):
            if visited[start]:
                continue
            comp: list[int] = []
            stack = [start]
            visited[start] = True
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in adj[cur]:
                    if not visited[nxt]:
                        visited[nxt] = True
                        stack.append(nxt)
            touches_perim = any(
                min(_min_dist_to_segments(part_lines[k][0], perim_edges), _min_dist_to_segments(part_lines[k][1], perim_edges)) <= 0.45
                for k in comp
            )
            if touches_perim:
                continue
            xs_c = [float(non_perim_parts[k]["x"]) for k in comp] + [float(non_perim_parts[k]["x"]) + float(non_perim_parts[k]["w"]) for k in comp]
            ys_c = [float(non_perim_parts[k]["y"]) for k in comp] + [float(non_perim_parts[k]["y"]) + float(non_perim_parts[k]["h"]) for k in comp]
            cw_m = max(xs_c) - min(xs_c)
            ch_m = max(ys_c) - min(ys_c)
            if min(cw_m, ch_m) <= 2.3 and max(cw_m, ch_m) <= 4.6:
                px0 = max(0, min(rw_px - 1, int(round((min(xs_c) / width_m) * rw_px))))
                py0 = max(0, min(rh_px - 1, int(round((min(ys_c) / height_m) * rh_px))))
                px1 = max(px0 + 1, min(rw_px, int(round((max(xs_c) / width_m) * rw_px))))
                py1 = max(py0 + 1, min(rh_px, int(round((max(ys_c) / height_m) * rh_px))))
                roi_ink = ink_crop[py0:py1, px0:px1]
                ink_frac = float(np.mean(roi_ink > 0)) if roi_ink.size else 0.0
                # Drop if gray-filled fixture island (>= 22% ink) or open single/T-shape shelf spine (< 2.2m2 room)
                if ink_frac >= 0.22 or len(comp) <= 2 or (cw_m * ch_m) < 2.2:
                    floating_idx.update(comp)
        if floating_idx:
            non_perim_parts = [p for idx_p, p in enumerate(non_perim_parts) if idx_p not in floating_idx]
            part_lines = [s for idx_p, s in enumerate(part_lines) if idx_p not in floating_idx]
            long_wall_lines = [s for p, s in zip(non_perim_parts, part_lines) if max(float(p["w"]), float(p["h"])) >= 1.15]

    kept_hv_partitions: list[dict[str, Any]] = []
    structural_targets = perim_edges + long_wall_lines
    for idx_p, p in enumerate(non_perim_parts):
        if _is_floating_gondola_spine(p, part_lines[idx_p]):
            continue
        long_s = max(float(p["w"]), float(p["h"]))
        if long_s >= 1.15:
            kept_hv_partitions.append(p)
            continue
        ep_a, ep_b = part_lines[idx_p]
        if min(_min_dist_to_segments(ep_a, structural_targets), _min_dist_to_segments(ep_b, structural_targets)) <= 0.26:
            kept_hv_partitions.append(p)
    raw_hv_partitions = kept_hv_partitions

    wall_segments: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    partition_obstacles: list[dict[str, Any]] = []

    for p in raw_hv_partitions:
        px0 = max(0, min(rw_px - 1, int(round((p["x"] / width_m) * rw_px))))
        py0 = max(0, min(rh_px - 1, int(round((p["y"] / height_m) * rh_px))))
        px1 = max(px0 + 1, min(rw_px, int(round(((p["x"] + p["w"]) / width_m) * rw_px))))
        py1 = max(py0 + 1, min(rh_px, int(round(((p["y"] + p["h"]) / height_m) * rh_px))))
        cv2.rectangle(wall_lines_mask, (px0, py0), (px1 - 1, py1 - 1), 255, -1)
        if p["w"] >= p["h"]:
            cy_m = _round2(p["y"] + p["h"] * 0.5)
            wall_segments.append(((p["x"], cy_m), (_round2(p["x"] + p["w"]), cy_m), float(p["h"])))
            cy_line = (py0 + py1) // 2
            cv2.line(wall_lines_mask, (px0, cy_line), (px1, cy_line), 255, 3)
        else:
            cx_m = _round2(p["x"] + p["w"] * 0.5)
            wall_segments.append(((cx_m, p["y"]), (cx_m, _round2(p["y"] + p["h"])), float(p["w"])))
            cx_line = (px0 + px1) // 2
            cv2.line(wall_lines_mask, (cx_line, py0), (cx_line, py1), 255, 3)
        partition_obstacles.append(p)

    # Diagonal / arbitrary-angle interior walls
    hv_dilated = cv2.dilate(cv2.bitwise_or(h_walls, v_walls), cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    diag_mask = cv2.subtract(room_walls, hv_dilated)
    if int(np.count_nonzero(diag_mask)) >= 60:
        skel = _skeletonize_binary(diag_mask)
        dist_map = cv2.distanceTransform((arch_crop > 0).astype(np.uint8), cv2.DIST_L2, 3)
        m_per_px_avg = 0.5 * (width_m / max(1, rw_px) + height_m / max(1, rh_px))
        min_len_px = max(12, int(0.75 / max(1e-4, m_per_px_avg)))
        lines = cv2.HoughLinesP(
            skel,
            rho=1.0,
            theta=np.pi / 180.0,
            threshold=max(14, int(min_len_px * 0.42)),
            minLineLength=min_len_px,
            maxLineGap=6,
        )
        diag_raw: list[tuple[tuple[float, float], tuple[float, float], float]] = []
        if lines is not None:
            for row in np.asarray(lines).reshape(-1, 4):
                lx0, ly0, lx1, ly1 = [int(v) for v in row]
                ang_deg = math.degrees(math.atan2(ly1 - ly0, lx1 - lx0)) % 90.0
                if ang_deg <= 4.0 or ang_deg >= 86.0:
                    continue
                x1_m, y1_m = (lx0 / rw_px) * width_m, (ly0 / rh_px) * height_m
                x2_m, y2_m = (lx1 / rw_px) * width_m, (ly1 / rh_px) * height_m
                seg_len_m = math.hypot(x2_m - x1_m, y2_m - y1_m)
                if seg_len_m < 0.75:
                    continue

                # Sample thickness & arch ink support along segment
                hits = 0
                radii: list[float] = []
                n_samp = 16
                for s_idx in range(n_samp):
                    t = (s_idx + 0.5) / n_samp
                    sx = max(1, min(rw_px - 2, int(round(lx0 + t * (lx1 - lx0)))))
                    sy = max(1, min(rh_px - 2, int(round(ly0 + t * (ly1 - ly0)))))
                    if np.any(arch_crop[sy - 1 : sy + 2, sx - 1 : sx + 2] > 0):
                        hits += 1
                    d_val = float(dist_map[sy, sx])
                    if d_val > 0.4:
                        radii.append(d_val)
                if hits / n_samp < 0.72 or not radii:
                    continue
                thick_m = float(np.median(radii)) * 2.0 * m_per_px_avg
                if not (0.08 <= thick_m <= 0.42):
                    continue
                diag_raw.append(((x1_m, y1_m), (x2_m, y2_m), max(0.15, min(0.35, thick_m))))

        diag_merged = _merge_collinear_segments(diag_raw)
        snap_targets = _perim_edges_from_poly(floor_poly, width_m, height_m) + [(a, b) for a, b, _ in wall_segments]
        max_ray_steps = max(24, int(min(rw_px, rh_px) * 0.08))
        for a, b, thick in diag_merged:
            adx, ady = b[0] - a[0], b[1] - a[1]
            alen = math.hypot(adx, ady)
            if alen >= 0.2:
                aux, auy = adx / alen, ady / alen
                a = _extend_point_along_ink(a, -aux, -auy, ink_crop, rw_px, rh_px, width_m, height_m, max_ray_steps)
                b = _extend_point_along_ink(b, aux, auy, ink_crop, rw_px, rh_px, width_m, height_m, max_ray_steps)
            sa = _snap_endpoint_to_segments(a, snap_targets, max_dist_m=0.30)
            sb = _snap_endpoint_to_segments(b, snap_targets, max_dist_m=0.30)
            seg_len = math.hypot(sb[0] - sa[0], sb[1] - sa[1])
            if seg_len < 0.90:
                continue
            wall_segments.append((sa, sb, thick))
            px0 = max(0, min(rw_px - 1, int(round((sa[0] / width_m) * rw_px))))
            py0 = max(0, min(rh_px - 1, int(round((sa[1] / height_m) * rh_px))))
            px1 = max(0, min(rw_px - 1, int(round((sb[0] / width_m) * rw_px))))
            py1 = max(0, min(rh_px - 1, int(round((sb[1] / height_m) * rh_px))))
            cv2.line(wall_lines_mask, (px0, py0), (px1, py1), 255, 3)

            mx = (sa[0] + sb[0]) * 0.5
            my = (sa[1] + sb[1]) * 0.5
            raw_deg = math.degrees(math.atan2(sb[1] - sa[1], sb[0] - sa[0])) % 360.0
            ox = mx - seg_len * 0.5
            oy = my - thick * 0.5
            diag_obs: dict[str, Any] = {
                "name": "Partition Wall",
                "type": "shelf",
                "fixture": "partition",
                "elev": ceiling_height,
            }
            if ox >= 0.0 and oy >= 0.0 and (ox + seg_len) <= width_m and (oy + thick) <= height_m:
                diag_obs.update({
                    "x": _round2(ox),
                    "y": _round2(oy),
                    "w": _round2(seg_len),
                    "h": _round2(thick),
                    "angle": round(raw_deg, 1),
                })
            else:
                ux = (sb[0] - sa[0]) / seg_len
                uy = (sb[1] - sa[1]) / seg_len
                nx_v, ny_v = -uy * (thick * 0.5), ux * (thick * 0.5)
                corners = [
                    [sa[0] + nx_v, sa[1] + ny_v],
                    [sb[0] + nx_v, sb[1] + ny_v],
                    [sb[0] - nx_v, sb[1] - ny_v],
                    [sa[0] - nx_v, sa[1] - ny_v],
                ]
                cx0 = max(0.0, min(c[0] for c in corners))
                cy0 = max(0.0, min(c[1] for c in corners))
                cx1 = min(width_m, max(c[0] for c in corners))
                cy1 = min(height_m, max(c[1] for c in corners))
                diag_obs.update({
                    "x": _round2(cx0),
                    "y": _round2(cy0),
                    "w": _round2(max(0.15, cx1 - cx0)),
                    "h": _round2(max(0.15, cy1 - cy0)),
                    "angle": 0.0,
                    "polygon": [[_round2(c[0] - cx0), _round2(c[1] - cy0)] for c in corners],
                })
            partition_obstacles.append(diag_obs)

    return wall_segments, partition_obstacles, wall_lines_mask


def classify_commercial_room(
    poly_pts: list[list[float]],
    area_m2: float,
    texts_inside: list[str],
    adj_doors: int,
    total_area: float,
) -> tuple[str, list[float]]:
    """Classify a room polygon into a commercial room kind using OCR tokens & geometry."""
    joined = " ".join(texts_inside).upper()
    is_minority = area_m2 <= 42.0 and (area_m2 <= total_area * 0.55 or total_area <= 30.0)
    if is_minority and any(k in joined for k in ("WHEEL", "CHAIR", "TURNING", "RADIUS", "RESTROOM", "REST ROOM", "TOILET", "WC", "BATH", "LAVATORY", "VE SINH", "VỆ SINH", "MEN", "WOMEN")):
        return "restroom", []
    if is_minority and any(k in joined for k in ("CHANGING", "FITTING", "THU DO", "THỬ ĐỒ", "PHONG THU", "PHÒNG THỬ")):
        return "changing_room", []
    if area_m2 <= 38.0 and (area_m2 <= total_area * 0.35 or total_area <= 30.0) and any(
        k in joined for k in ("THU NGAN", "THU NGÂN", "KVTHU", "CASHIER", "CHECKOUT", "QUAY TIEN", "QUẦY TIỀN")
    ):
        return "cashier", []
    if area_m2 <= 65.0 and any(k in joined for k in ("LOBBY", "SANH", "SẢNH", "RECEPTION", "LE TAN", "LỄ TÂN", "WAITING")):
        return "lobby", []
    if area_m2 <= 60.0 and any(k in joined for k in ("CORRIDOR", "HALLWAY", "HANH LANG", "HÀNH LANG", "PASSAGE")):
        return "corridor", []
    if area_m2 <= 45.0 and any(k in joined for k in ("STORAGE", "STOCK", "KHO", "WAREHOUSE", "CHUA HANG")):
        return "storage", []
    if area_m2 <= 40.0 and any(k in joined for k in ("BACKROOM", "BACK ROOM", "HAU CAN", "HẬU CẦN", "KITCHEN", "BEP", "BẾP", "PREP", "UTILITY", "SERVER")):
        return "backroom", []
    if area_m2 <= 35.0 and any(k in joined for k in ("OFFICE", "VAN PHONG", "VĂN PHÒNG", "MANAGER", "MEETING", "HOP")):
        return "office", []
    if any(k in joined for k in ("SALES", "STORE", "BAN HANG", "BÁN HÀNG", "SHOWROOM", "SHOP")):
        return "retail", []

    # Geometric heuristic fallback when labels are sparse
    if len(poly_pts) >= 3:
        pts_np = np.array(poly_pts, dtype=np.float32)
        (_, _), (rw, rh), _ = cv2.minAreaRect(pts_np)
        rect_aspect = max(rw, rh) / max(0.1, min(rw, rh))
        if rect_aspect >= 3.2 and adj_doors >= 2 and area_m2 <= total_area * 0.35:
            return "corridor", []

    if area_m2 >= total_area * 0.40:
        return "retail", []
    return "retail", []


def polygonize_rooms_from_wall_graph(
    wall_segments: list[tuple[tuple[float, float], tuple[float, float], float]],
    floor_poly: list[list[float]] | None,
    doors: list[dict[str, Any]],
    raw_ocr_words: list[tuple[float, float, str]],
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    structure_plan: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Node floor boundary + interior wall segments + interior door chords via Shapely polygonize."""
    outer_pts = (
        floor_poly
        if floor_poly and len(floor_poly) >= 3
        else [[0.0, 0.0], [_round2(width_m), 0.0], [_round2(width_m), _round2(height_m)], [0.0, _round2(height_m)]]
    )
    floor_geom = Polygon(outer_pts)
    if not floor_geom.is_valid:
        floor_geom = floor_geom.buffer(0)
    if floor_geom.is_empty or floor_geom.area < 2.0:
        return []

    line_geoms: list[LineString] = []
    # Add outer floor boundary lines
    if isinstance(floor_geom, MultiPolygon):
        floor_geom = max(floor_geom.geoms, key=lambda g: g.area)
    line_geoms.append(LineString(list(floor_geom.exterior.coords)))
    for hole in floor_geom.interiors:
        line_geoms.append(LineString(list(hole.coords)))

    # Snap interior wall endpoints cleanly onto floor perimeter vertices / transverse edges & other walls
    perim_snap_targets = _perim_edges_from_poly(outer_pts, width_m, height_m)
    snapped_walls: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for idx_w, (a, b, thick) in enumerate(wall_segments):
        dx, dy = b[0] - a[0], b[1] - a[1]
        slen = math.hypot(dx, dy)
        if slen < 0.20:
            continue
        ux, uy = dx / slen, dy / slen
        other_walls = [(oa, ob) for j_w, (oa, ob, _) in enumerate(wall_segments) if j_w != idx_w]
        all_targets = perim_snap_targets + other_walls

        def _snap_junction(pt: tuple[float, float]) -> tuple[float, float]:
            best = pt
            best_d = 0.26
            px, py = pt
            # Prefer snapping near a corner/wall vertex first
            for ta, tb in all_targets:
                for ep in (ta, tb):
                    de = math.hypot(px - ep[0], py - ep[1])
                    if de < best_d:
                        best_d = de
                        best = ep
            # Or snap onto a transverse (non-parallel) segment
            for ta, tb in all_targets:
                vx, vy = tb[0] - ta[0], tb[1] - ta[1]
                vlen = math.hypot(vx, vy)
                if vlen < 1e-4:
                    continue
                if abs((ux * vx + uy * vy) / vlen) > 0.65:
                    continue
                t = ((px - ta[0]) * vx + (py - ta[1]) * vy) / (vlen * vlen)
                if 0.0 <= t <= 1.0:
                    proj = (ta[0] + t * vx, ta[1] + t * vy)
                    dp = math.hypot(px - proj[0], py - proj[1])
                    if dp < min(best_d, 0.25):
                        best_d = dp
                        best = proj
            return best

        sa = _snap_junction(a)
        sb = _snap_junction(b)
        snapped_walls.append((sa, sb, thick))
        sdx, sdy = sb[0] - sa[0], sb[1] - sa[1]
        sslen = math.hypot(sdx, sdy)
        if sslen < 0.20:
            continue
        sux, suy = sdx / sslen, sdy / sslen
        p1 = (sa[0] - sux * 0.08, sa[1] - suy * 0.08)
        p2 = (sb[0] + sux * 0.08, sb[1] + suy * 0.08)
        line_geoms.append(LineString([p1, p2]))

    # Bridge interior doors across wall openings using temporary door chords
    wall_eps: list[tuple[float, float]] = []
    for a, b, _ in snapped_walls:
        wall_eps.extend([a, b])
    for d in doors:
        dx, dy, dw, dh = float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"])
        if max(dw, dh) > 1.85:
            continue
        dcx, dcy = dx + dw * 0.5, dy + dh * 0.5
        if floor_geom.boundary.distance(Point(dcx, dcy)) < 0.22:
            continue
        near_eps = [
            ep for ep in wall_eps
            if (dx - 0.35) <= ep[0] <= (dx + dw + 0.35) and (dy - 0.35) <= ep[1] <= (dy + dh + 0.35)
        ]
        if len(near_eps) >= 2:
            # Connect the two farthest distinct wall endpoints flanking the doorway (handles H, V, and angled doors)
            best_pair = max(
                ((near_eps[i], near_eps[j]) for i in range(len(near_eps)) for j in range(i + 1, len(near_eps))),
                key=lambda pr: math.hypot(pr[1][0] - pr[0][0], pr[1][1] - pr[0][1]),
            )
            if math.hypot(best_pair[1][0] - best_pair[0][0], best_pair[1][1] - best_pair[0][1]) >= 0.38:
                line_geoms.append(LineString([best_pair[0], best_pair[1]]))
                continue
        if dw >= dh:
            if len(near_eps) == 1:
                dcy = near_eps[0][1]
            line_geoms.append(LineString([(dx - 0.26, dcy), (dx + dw + 0.26, dcy)]))
        else:
            if len(near_eps) == 1:
                dcx = near_eps[0][0]
            line_geoms.append(LineString([(dcx, dy - 0.26), (dcx, dy + dh + 0.26)]))

    # Bridge collinear open cased doorways (wall ends aligned across an open doorway without a door arc)
    for i in range(len(snapped_walls)):
        a1, b1, _ = snapped_walls[i]
        d1x, d1y = b1[0] - a1[0], b1[1] - a1[1]
        l1 = math.hypot(d1x, d1y)
        if l1 < 0.35:
            continue
        u1x, u1y = d1x / l1, d1y / l1
        n1x, n1y = -u1y, u1x
        for j in range(i + 1, len(snapped_walls)):
            a2, b2, _ = snapped_walls[j]
            d2x, d2y = b2[0] - a2[0], b2[1] - a2[1]
            l2 = math.hypot(d2x, d2y)
            if l2 < 0.35:
                continue
            u2x, u2y = d2x / l2, d2y / l2
            if abs(u1x * u2x + u1y * u2y) < 0.994:
                continue
            perp1 = abs((a2[0] - a1[0]) * n1x + (a2[1] - a1[1]) * n1y)
            perp2 = abs((b2[0] - a1[0]) * n1x + (b2[1] - a1[1]) * n1y)
            if max(perp1, perp2) > 0.22:
                continue
            p_a1, p_b1 = 0.0, l1
            p_a2 = (a2[0] - a1[0]) * u1x + (a2[1] - a1[1]) * u1y
            p_b2 = (b2[0] - a1[0]) * u1x + (b2[1] - a1[1]) * u1y
            lo1, hi1 = min(p_a1, p_b1), max(p_a1, p_b1)
            lo2, hi2 = min(p_a2, p_b2), max(p_a2, p_b2)
            # Segments must be disjoint along the shared axis with an interior opening of 0.25..1.65 m
            if not (hi1 <= lo2 + 0.05 or hi2 <= lo1 + 0.05):
                continue
            best_ep_pair = min(
                ((p, q) for p in (a1, b1) for q in (a2, b2)),
                key=lambda pr: math.hypot(pr[1][0] - pr[0][0], pr[1][1] - pr[0][1]),
            )
            gap_d = math.hypot(best_ep_pair[1][0] - best_ep_pair[0][0], best_ep_pair[1][1] - best_ep_pair[0][1])
            if 0.25 <= gap_d <= 1.65:
                line_geoms.append(LineString([best_ep_pair[0], best_ep_pair[1]]))

    # Bridge corner doorways (wall stub >= 0.55m aiming straight at a perpendicular wall 0.25..1.05m ahead)
    all_target_segs = perim_snap_targets + [(wa, wb) for wa, wb, _ in snapped_walls]
    for idx_w, (wa, wb, _) in enumerate(snapped_walls):
        wdx, wdy = wb[0] - wa[0], wb[1] - wa[1]
        wlen = math.hypot(wdx, wdy)
        if wlen < 0.55:
            continue
        wux, wuy = wdx / wlen, wdy / wlen
        other_targets = perim_snap_targets + [(oa, ob) for j_w, (oa, ob, _) in enumerate(snapped_walls) if j_w != idx_w]
        for ep, dir_x, dir_y in ((wa, -wux, -wuy), (wb, wux, wuy)):
            if _min_dist_to_segments(ep, other_targets) <= 0.15:
                continue
            best_t = 1.06
            best_hit: tuple[float, float] | None = None
            for ta, tb in other_targets:
                tx, ty = tb[0] - ta[0], tb[1] - ta[1]
                tlen = math.hypot(tx, ty)
                if tlen < 1e-4 or abs((dir_x * tx + dir_y * ty) / tlen) > 0.35:
                    continue
                denom = dir_x * ty - dir_y * tx
                if abs(denom) < 1e-6:
                    continue
                rx, ry = ta[0] - ep[0], ta[1] - ep[1]
                t_ray = (rx * ty - ry * tx) / denom
                u_seg = (rx * dir_y - ry * dir_x) / denom
                if 0.25 <= t_ray < best_t and -0.05 <= u_seg <= 1.05:
                    best_t = t_ray
                    best_hit = (ep[0] + dir_x * (t_ray + 0.05), ep[1] + dir_y * (t_ray + 0.05))
            if best_hit is not None:
                line_geoms.append(LineString([ep, best_hit]))

    noded = unary_union(line_geoms)
    raw_faces = list(polygonize(noded))
    if not raw_faces:
        return []

    valid_faces: list[Polygon] = []
    for face in raw_faces:
        if face.area < 0.6:
            continue
        clipped = face.intersection(floor_geom)
        if clipped.is_empty:
            continue
        geoms = list(clipped.geoms) if isinstance(clipped, MultiPolygon) else [clipped]
        for g in geoms:
            if isinstance(g, Polygon) and g.area >= 0.8:
                valid_faces.append(g)

    if not valid_faces:
        return []

    # Absorb sub-1.2m2 slivers inside floor_geom into adjacent face sharing longest boundary
    large_faces = [f for f in valid_faces if f.area >= 1.2]
    small_faces = [f for f in valid_faces if f.area < 1.2]
    if large_faces and small_faces:
        for sf in small_faces:
            best_i = max(range(len(large_faces)), key=lambda idx: large_faces[idx].boundary.intersection(sf.boundary).length)
            merged_poly = large_faces[best_i].union(sf)
            if isinstance(merged_poly, Polygon) and merged_poly.area >= 1.2:
                large_faces[best_i] = merged_poly
    if not large_faces:
        large_faces = [floor_geom]

    # Map OCR words into metric coords once
    ocr_m: list[tuple[float, float, str]] = []
    for cx_px, cy_px, word in raw_ocr_words:
        xm = ((cx_px - rx0) / max(1, rw_px)) * width_m
        ym = ((cy_px - ry0) / max(1, rh_px)) * height_m
        ocr_m.append((xm, ym, word))

    total_area = max(1.0, sum(f.area for f in large_faces))
    rooms_raw: list[tuple[float, dict[str, Any]]] = []

    for face in large_faces:
        simp = face.simplify(0.04, preserve_topology=True)
        if not isinstance(simp, Polygon) or simp.is_empty:
            simp = face
        coords = [[_round2(pt[0]), _round2(pt[1])] for pt in list(simp.exterior.coords)[:-1]]
        if len(coords) < 3:
            continue

        texts_inside: list[str] = []
        rr_xs: list[float] = []
        buffered_face = face.buffer(0.15)
        for xm, ym, word in ocr_m:
            if buffered_face.contains(Point(xm, ym)):
                texts_inside.append(word)
                wu = word.upper()
                if any(k in wu for k in ("WHEEL", "CHAIR", "TURNING", "RESTROOM", "TOILET", "WC", "VE SINH", "VỆ SINH")):
                    rr_xs.append(xm)

        adj_doors = 0
        for d in doors:
            dcx = float(d["x"]) + float(d["w"]) * 0.5
            dcy = float(d["y"]) + float(d["h"]) * 0.5
            if face.boundary.distance(Point(dcx, dcy)) <= 0.38:
                adj_doors += 1

        kind, _ = classify_commercial_room(coords, float(face.area), texts_inside, adj_doors, total_area)
        rooms_raw.append((
            float(face.area),
            {
                "kind": kind,
                "polygon": coords,
                "areaM2": _round2(float(face.area)),
                "rr_xs": rr_xs,
                "_has_text": bool(texts_inside),
                "_adj_doors": adj_doors,
                "_face": face,
            },
        ))

    if not rooms_raw:
        return []

    # Propagate restroom kind to unlabeled twin stalls sharing a plumbing wall with a labeled restroom
    restroom_faces = [
        (area_m2, rm["_face"])
        for area_m2, rm in rooms_raw
        if rm["kind"] == "restroom" and area_m2 <= 8.5
    ]
    if restroom_faces:
        for area_m2, rm in rooms_raw:
            if (
                rm["kind"] == "retail"
                and not rm["_has_text"]
                and area_m2 <= 6.5
                and rm["_adj_doors"] <= 1
            ):
                f_cur = rm["_face"]
                if any(f_cur.boundary.intersection(rf).length >= 0.9 for _, rf in restroom_faces):
                    rm["kind"] = "restroom"

    for _, rm in rooms_raw:
        rm.pop("_has_text", None)
        rm.pop("_adj_doors", None)
        rm.pop("_face", None)

    rooms_raw.sort(key=lambda pair: pair[0], reverse=True)
    # Fallback split if a combined restroom contour wasn't separated by a partition wall
    expected_restrooms = sum(
        1 for er in (structure_plan or {}).get("expectedRooms", [])
        if isinstance(er, dict) and er.get("kind") == "restroom"
    )
    split_rooms: list[tuple[float, dict[str, Any]]] = []
    for area_m2, rm in rooms_raw:
        rr_xs = rm.pop("rr_xs", [])
        has_two_ocr_clusters = len(rr_xs) >= 2 and (max(rr_xs) - min(rr_xs)) >= 1.5
        if rm["kind"] == "restroom" and area_m2 >= 7.0 and (expected_restrooms >= 2 or has_two_ocr_clusters):
            xs = [p[0] for p in rm["polygon"]]
            ys = [p[1] for p in rm["polygon"]]
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            if (x1 - x0) >= 3.2:
                xm_split = _round2((x0 + x1) * 0.5)
                split_rooms.append((_round2(area_m2 * 0.5), {"kind": "restroom", "polygon": [[x0, y0], [xm_split, y0], [xm_split, y1], [x0, y1]], "areaM2": _round2(area_m2 * 0.5)}))
                split_rooms.append((_round2(area_m2 * 0.5), {"kind": "restroom", "polygon": [[xm_split, y0], [x1, y0], [x1, y1], [xm_split, y1]], "areaM2": _round2(area_m2 * 0.5)}))
                continue
        split_rooms.append((area_m2, rm))
    rooms_raw = split_rooms

    # Build standardized commercial RoomZone objects
    counters: dict[str, int] = {}
    rooms: list[dict[str, Any]] = []
    for idx, (_, rm) in enumerate(rooms_raw):
        k = rm["kind"] if rm["kind"] in ROOM_PROFILES else "other"
        base_name, default_monitor, default_w, default_dori = ROOM_PROFILES[k]
        counters[k] = counters.get(k, 0) + 1
        rname = base_name if counters[k] == 1 else f"{base_name} {counters[k]}"
        rooms.append({
            "id": f"ROOM-{idx + 1}",
            "name": rname,
            "kind": k,
            "polygon": rm["polygon"],
            "monitor": default_monitor,
            "areaM2": rm["areaM2"],
            "riskWeight": default_w,
            "doriTarget": default_dori,
        })
    return rooms
