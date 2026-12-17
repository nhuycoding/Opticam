"""Unified layout normalization contract: 3..150m bounds, dynamic gridM, polygon sanitization, concave containment."""

from __future__ import annotations

import math
from typing import Any

from shapely.geometry import MultiPolygon, Point, Polygon

from .classify import (
    ROOM_PROFILES,
    _classify_label,
    has_retail_cues,
    is_accessibility_ignore,
    is_pos_label,
)

VALID_FIXTURES = frozenset({
    "gondola",
    "wall-shelf",
    "fridge",
    "freezer",
    "locked-cabinet",
    "endcap",
    "promo-island",
    "checkout-rack",
    "food-counter",
    "snack-bar",
    "bakery-case",
    "seating",
    "chair",
    "atm",
    "basket-stand",
    "locker",
    "partition",
    "column",
    "stairs",
})

DEFAULT_ELEV: dict[str, float] = {
    "pos": 1.1,
    "entrance": 2.2,
    "gondola": 1.45,
    "wall-shelf": 1.8,
    "fridge": 2.0,
    "freezer": 0.95,
    "locked-cabinet": 1.85,
    "endcap": 1.5,
    "promo-island": 1.2,
    "checkout-rack": 1.15,
    "food-counter": 1.05,
    "snack-bar": 1.05,
    "bakery-case": 1.35,
    "seating": 0.75,
    "chair": 0.55,
    "atm": 1.45,
    "basket-stand": 0.75,
    "locker": 1.8,
    "partition": 3.2,
    "column": 3.2,
    "stairs": 2.4,
}

MAX_DIM_M = 150.0
MIN_DIM_M = 3.0
MAX_GRID_CELLS = 12_000
_GRID_CANDIDATES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


def _round2(v: float) -> float:
    return round(float(v), 2)


def _point_in_poly(x: float, y: float, poly: list[list[float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = float(poly[i][0]), float(poly[i][1])
        x2, y2 = float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1])
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def _dist_point_to_poly_boundary(px: float, py: float, poly: list[list[float]]) -> float:
    best = float("inf")
    n = len(poly)
    for i in range(n):
        ax, ay = float(poly[i][0]), float(poly[i][1])
        bx, by = float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1])
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if d < best:
            best = d
    return best


def compute_dynamic_grid_m(width_m: float, height_m: float) -> float:
    for g in _GRID_CANDIDATES:
        if math.ceil(width_m / g) * math.ceil(height_m / g) <= MAX_GRID_CELLS:
            return g
    return 2.0


def _poly_self_intersects(poly: list[list[float]]) -> bool:
    n = len(poly)
    if n < 3:
        return True

    def cross(a: list[float], b: list[float], c: list[float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_seg(a: list[float], b: list[float], p: list[float]) -> bool:
        return (
            min(a[0], b[0]) - 1e-6 <= p[0] <= max(a[0], b[0]) + 1e-6
            and min(a[1], b[1]) - 1e-6 <= p[1] <= max(a[1], b[1]) + 1e-6
        )

    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 0.01:
            return True
        c_next = poly[(i + 2) % n]
        if abs(cross(a, b, c_next)) <= 1e-6:
            dot = (b[0] - a[0]) * (c_next[0] - b[0]) + (b[1] - a[1]) * (c_next[1] - b[1])
            if dot < -1e-6:
                return True
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            c, d = poly[j], poly[(j + 1) % n]
            overlaps = (
                max(min(a[0], b[0]), min(c[0], d[0])) <= min(max(a[0], b[0]), max(c[0], d[0]))
                and max(min(a[1], b[1]), min(c[1], d[1])) <= min(max(a[1], b[1]), max(c[1], d[1]))
            )
            if not overlaps:
                continue
            d1, d2 = cross(c, d, a), cross(c, d, b)
            d3, d4 = cross(a, b, c), cross(a, b, d)
            if d1 * d2 <= 0 and d3 * d4 <= 0:
                return True
            if abs(d1) <= 1e-6 and on_seg(c, d, a):
                return True
            if abs(d2) <= 1e-6 and on_seg(c, d, b):
                return True
            if abs(d3) <= 1e-6 and on_seg(a, b, c):
                return True
            if abs(d4) <= 1e-6 and on_seg(a, b, d):
                return True
    return False


def _dedup_vertices(pts: list[list[float]], min_dist: float = 0.02) -> list[list[float]]:
    out: list[list[float]] = []
    for p in pts:
        x, y = float(p[0]), float(p[1])
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) >= min_dist:
            out.append([x, y])
    while len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) < min_dist:
        out.pop()
    return out


def _signed_area(pts: list[list[float]]) -> float:
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def sanitize_polygon(
    raw_pts: list[list[float]] | list[tuple[float, float]] | None,
    width_m: float,
    height_m: float,
    max_vertices: int = 32,
    min_area: float = 1.0,
) -> list[list[float]] | None:
    """Deduplicate vertices (<0.02m), clamp to bounds, simplify <=max_vertices, and ensure non-self-intersection."""
    if not raw_pts or len(raw_pts) < 3:
        return None
    clamped = [
        [max(0.0, min(width_m, float(p[0]))), max(0.0, min(height_m, float(p[1])))]
        for p in raw_pts
        if len(p) >= 2 and math.isfinite(float(p[0])) and math.isfinite(float(p[1]))
    ]
    pts = _dedup_vertices(clamped, min_dist=0.02)
    if len(pts) < 3:
        return None

    geom = Polygon(pts)
    if not geom.is_valid:
        geom = geom.buffer(0)
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area) if geom.geoms else Polygon()
    if not isinstance(geom, Polygon) or geom.is_empty or geom.area < min_area:
        hull = Polygon(pts).convex_hull
        if isinstance(hull, Polygon) and not hull.is_empty and hull.area >= min_area:
            geom = hull
        else:
            return None

    def _extract_ring(g: Polygon) -> list[list[float]]:
        return [[max(0.0, min(width_m, float(x))), max(0.0, min(height_m, float(y)))] for x, y in list(g.exterior.coords)[:-1]]

    coords = _dedup_vertices(_extract_ring(geom), min_dist=0.02)
    if len(coords) > max_vertices:
        gx0, gy0, gx1, gy1 = geom.bounds
        max_tol = max(20.0, gx1 - gx0, gy1 - gy0)
        tol = 0.01
        while tol <= max_tol:
            cand = geom.simplify(tol, preserve_topology=True)
            if isinstance(cand, MultiPolygon) and cand.geoms:
                cand = max(cand.geoms, key=lambda g: g.area)
            if isinstance(cand, Polygon) and not cand.is_empty and cand.area >= min_area:
                ring = _dedup_vertices(_extract_ring(cand), min_dist=0.02)
                if 3 <= len(ring) <= max_vertices:
                    coords = ring
                    break
            tol *= 1.45
        if len(coords) > max_vertices:
            step = len(coords) / float(max_vertices)
            coords = [coords[int(i * step)] for i in range(max_vertices)]

    rounded = _dedup_vertices([[_round2(max(0.0, min(width_m, p[0]))), _round2(max(0.0, min(height_m, p[1])))] for p in coords], min_dist=0.02)
    if len(rounded) >= 3 and _signed_area(rounded) >= min_area and not _poly_self_intersects(rounded):
        return rounded

    # Repair tiny rounding foldbacks via buffer(0) / simplify / convex hull
    rep = Polygon(rounded if len(rounded) >= 3 else pts).buffer(0)
    if isinstance(rep, MultiPolygon) and rep.geoms:
        rep = max(rep.geoms, key=lambda g: g.area)
    if isinstance(rep, Polygon) and not rep.is_empty and rep.area >= min_area:
        for tol in (0.0, 0.03, 0.08, 0.2):
            g_try = rep if tol == 0.0 else rep.simplify(tol, preserve_topology=True)
            if isinstance(g_try, Polygon) and not g_try.is_empty:
                ring = _dedup_vertices([[_round2(x), _round2(y)] for x, y in _extract_ring(g_try)], min_dist=0.02)
                if 3 <= len(ring) <= max_vertices and _signed_area(ring) >= min_area and not _poly_self_intersects(ring):
                    return ring

    hull = Polygon(pts).convex_hull
    if isinstance(hull, Polygon) and not hull.is_empty and hull.area >= min_area:
        ring = _dedup_vertices([[_round2(x), _round2(y)] for x, y in _extract_ring(hull)], min_dist=0.02)
        if 3 <= len(ring) <= max_vertices and _signed_area(ring) >= min_area and not _poly_self_intersects(ring):
            return ring
    return None


def _rect_poly(cx: float, cy: float, w: float, h: float, angle_deg: float) -> list[tuple[float, float]]:
    r = math.radians(angle_deg)
    c, s = math.cos(r), math.sin(r)
    hw, hh = w * 0.5, h * 0.5
    return [
        (cx + dx * c - dy * s, cy + dx * s + dy * c)
        for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
    ]


def _world_obs_poly(ox: float, oy: float, ow: float, oh: float, angle_deg: float, rel_poly: list[list[float]] | None) -> list[tuple[float, float]]:
    if not rel_poly or len(rel_poly) < 3:
        return _rect_poly(ox + ow * 0.5, oy + oh * 0.5, ow, oh, angle_deg)
    cx, cy = ox + ow * 0.5, oy + oh * 0.5
    r = math.radians(angle_deg)
    c, s = math.cos(r), math.sin(r)
    out: list[tuple[float, float]] = []
    for px, py in rel_poly:
        dx = ox + float(px) - cx
        dy = oy + float(py) - cy
        out.append((cx + dx * c - dy * s, cy + dx * s + dy * c))
    return out


def _clamp_rotated_box(cx: float, cy: float, ow: float, oh: float, angle_deg: float, w: float, h: float) -> tuple[float, float, float, float]:
    r = math.radians(angle_deg)
    ca, sa = abs(math.cos(r)), abs(math.sin(r))
    ex = (ow * 0.5) * ca + (oh * 0.5) * sa
    ey = (ow * 0.5) * sa + (oh * 0.5) * ca
    if ex * 2.0 > w:
        scale_x = (w * 0.999) / max(1e-6, ex * 2.0)
        ow *= scale_x
        oh *= scale_x
        ex = (ow * 0.5) * ca + (oh * 0.5) * sa
        ey = (ow * 0.5) * sa + (oh * 0.5) * ca
    if ey * 2.0 > h:
        scale_y = (h * 0.999) / max(1e-6, ey * 2.0)
        ow *= scale_y
        oh *= scale_y
        ex = (ow * 0.5) * ca + (oh * 0.5) * sa
        ey = (ow * 0.5) * sa + (oh * 0.5) * ca
    ncx = max(ex, min(w - ex, cx))
    ncy = max(ey, min(h - ey, cy))
    return ncx, ncy, max(0.15, ow), max(0.15, oh)


def _point_strictly_fits_floor(pt: tuple[float, float], floor_geom: Polygon) -> bool:
    p = Point(pt[0], pt[1])
    return bool(floor_geom.covers(p) or floor_geom.boundary.distance(p) <= 1e-6)


def _fit_obstacle_to_floor(
    item: dict[str, Any],
    floor_geom: Polygon | None,
    w: float,
    h: float,
) -> dict[str, Any] | None:
    """Ensure obstacle (and optional polygon) fits inside [0, w] x [0, h] and concave floorPolygon."""
    ox, oy, ow, oh = float(item["x"]), float(item["y"]), float(item["w"]), float(item["h"])
    angle = float(item.get("angle", 0.0))
    rel_poly = item.get("polygon")

    # Clamp center so rotated bounds stay inside [0, w] x [0, h]
    orig_ow, orig_oh = ow, oh
    ncx, ncy, ow, oh = _clamp_rotated_box(ox + ow * 0.5, oy + oh * 0.5, ow, oh, angle, w, h)
    ox = ncx - ow * 0.5
    oy = ncy - oh * 0.5
    if rel_poly and len(rel_poly) >= 3:
        sx_fit = (ow / orig_ow) if orig_ow > 1e-9 else 1.0
        sy_fit = (oh / orig_oh) if orig_oh > 1e-9 else 1.0
        rel_poly = [
            [max(0.0, min(ow, float(p[0]) * sx_fit)), max(0.0, min(oh, float(p[1]) * sy_fit))]
            for p in rel_poly
        ]

    if floor_geom is not None:
        pts_world = _world_obs_poly(ox, oy, ow, oh, angle, rel_poly)
        obs_geom = Polygon(pts_world)
        if not obs_geom.is_valid:
            obs_geom = obs_geom.buffer(0)
        if isinstance(obs_geom, MultiPolygon) and obs_geom.geoms:
            obs_geom = max(obs_geom.geoms, key=lambda g: g.area)
        if not isinstance(obs_geom, Polygon) or obs_geom.is_empty or obs_geom.area < 0.02:
            return None

        if not floor_geom.covers(obs_geom):
            # Try inward nudging toward nearest interior point of floor_geom first
            rep = floor_geom.representative_point()
            if not floor_geom.contains(rep):
                rep = floor_geom.centroid
            vx, vy = rep.x - (ox + ow * 0.5), rep.y - (oy + oh * 0.5)
            vlen = math.hypot(vx, vy)
            nudged_ok = False
            if vlen > 1e-6 and not rel_poly:
                ux, uy = vx / vlen, vy / vlen
                for dist in (0.02, 0.05, 0.10, 0.18, 0.28, 0.40):
                    cand_cx, cand_cy, cw2, ch2 = _clamp_rotated_box(
                        ox + ow * 0.5 + ux * dist, oy + oh * 0.5 + uy * dist, ow, oh, angle, w, h
                    )
                    cand_pts = _rect_poly(cand_cx, cand_cy, cw2, ch2, angle)
                    cand_g = Polygon(cand_pts)
                    if floor_geom.covers(cand_g):
                        ox, oy, ow, oh = cand_cx - cw2 * 0.5, cand_cy - ch2 * 0.5, cw2, ch2
                        nudged_ok = True
                        break

            if not nudged_ok:
                # Clip via Shapely intersection with floorPolygon
                clipped = obs_geom.intersection(floor_geom.buffer(-0.004))
                if clipped.is_empty or clipped.area < 0.02:
                    clipped = obs_geom.intersection(floor_geom)
                if isinstance(clipped, MultiPolygon) and clipped.geoms:
                    clipped = max(clipped.geoms, key=lambda g: g.area)
                if not isinstance(clipped, Polygon) or clipped.is_empty or clipped.area < 0.02:
                    return None
                ext_pts = [[float(x), float(y)] for x, y in list(clipped.exterior.coords)[:-1]]
                if len(ext_pts) > 24:
                    simp = clipped.simplify(0.03, preserve_topology=True)
                    if isinstance(simp, Polygon) and not simp.is_empty and simp.area >= 0.02:
                        ext_pts = [[float(x), float(y)] for x, y in list(simp.exterior.coords)[:-1]]
                ext_pts = _dedup_vertices(ext_pts, min_dist=0.02)[:24]
                if len(ext_pts) < 3:
                    return None
                minx = min(p[0] for p in ext_pts)
                miny = min(p[1] for p in ext_pts)
                maxx = max(p[0] for p in ext_pts)
                maxy = max(p[1] for p in ext_pts)
                ox, oy = minx, miny
                ow = max(0.15, maxx - minx)
                oh = max(0.15, maxy - miny)
                angle = 0.0
                is_axis_box = len(ext_pts) == 4 and all(
                    (abs(px - minx) < 0.02 or abs(px - maxx) < 0.02) and (abs(py - miny) < 0.02 or abs(py - maxy) < 0.02)
                    for px, py in ext_pts
                )
                if is_axis_box and abs(clipped.area - ow * oh) <= 0.05 * ow * oh:
                    rel_poly = None
                else:
                    rel_poly = [[_round2(max(0.0, min(ow, px - ox))), _round2(max(0.0, min(oh, py - oy)))] for px, py in ext_pts]

    item["x"] = _round2(ox)
    item["y"] = _round2(oy)
    item["w"] = _round2(max(0.2 if item.get("type") != "entrance" else 0.2, ow))
    item["h"] = _round2(max(0.15, oh))
    item["angle"] = _round2(angle % 360.0)
    if rel_poly and len(rel_poly) >= 3:
        item["polygon"] = [
            [_round2(max(0.0, min(item["w"], pt[0]))), _round2(max(0.0, min(item["h"], pt[1])))]
            for pt in rel_poly[:24]
        ]
    else:
        item.pop("polygon", None)

    # Final post-rounding safety check against floor_geom & [0, w] x [0, h]
    final_pts = _world_obs_poly(item["x"], item["y"], item["w"], item["h"], item["angle"], item.get("polygon"))
    if any(px < -0.009 or py < -0.009 or px > w + 0.009 or py > h + 0.009 for px, py in final_pts):
        cx_f, cy_f, cw_f, ch_f = _clamp_rotated_box(
            item["x"] + item["w"] * 0.5, item["y"] + item["h"] * 0.5, item["w"], item["h"], item["angle"], w, h
        )
        item["w"] = _round2(cw_f)
        item["h"] = _round2(ch_f)
        item["x"] = _round2(cx_f - item["w"] * 0.5)
        item["y"] = _round2(cy_f - item["h"] * 0.5)
        final_pts = _world_obs_poly(item["x"], item["y"], item["w"], item["h"], item["angle"], item.get("polygon"))

    if floor_geom is not None:
        # If rounding nudged any vertex slightly outside floor_geom (>1e-6), nudge relative polygon vertex or center slightly inward
        if any(not _point_strictly_fits_floor(pt, floor_geom) for pt in final_pts):
            rep = floor_geom.representative_point()
            if item.get("polygon") and len(item["polygon"]) == len(final_pts):
                ang_r = math.radians(float(item.get("angle", 0.0)))
                cos_r, sin_r = math.cos(ang_r), math.sin(ang_r)
                icx = item["x"] + item["w"] * 0.5
                icy = item["y"] + item["h"] * 0.5
                fixed_rel: list[list[float]] = []
                for idx_p, (wx, wy) in enumerate(final_pts):
                    if _point_strictly_fits_floor((wx, wy), floor_geom):
                        fixed_rel.append(item["polygon"][idx_p])
                    else:
                        dx_r, dy_r = rep.x - wx, rep.y - wy
                        d_r = max(1e-6, math.hypot(dx_r, dy_r))
                        nx_w = wx + (dx_r / d_r) * 0.02
                        ny_w = wy + (dy_r / d_r) * 0.02
                        dwx, dwy = nx_w - icx, ny_w - icy
                        lx = dwx * cos_r + dwy * sin_r + item["w"] * 0.5
                        ly = -dwx * sin_r + dwy * cos_r + item["h"] * 0.5
                        fixed_rel.append([
                            _round2(max(0.0, min(item["w"], lx))),
                            _round2(max(0.0, min(item["h"], ly))),
                        ])
                item["polygon"] = fixed_rel
            else:
                dx_c, dy_c = rep.x - (item["x"] + item["w"] * 0.5), rep.y - (item["y"] + item["h"] * 0.5)
                d_c = max(1e-6, math.hypot(dx_c, dy_c))
                for step in (0.015, 0.03, 0.06):
                    tx = _round2(item["x"] + (dx_c / d_c) * step)
                    ty = _round2(item["y"] + (dy_c / d_c) * step)
                    tpts = _rect_poly(tx + item["w"] * 0.5, ty + item["h"] * 0.5, item["w"], item["h"], item["angle"])
                    if all(_point_strictly_fits_floor(pt, floor_geom) for pt in tpts):
                        item["x"] = tx
                        item["y"] = ty
                        break

    return item


def normalize_layout_draft(
    name: str,
    width_m: float,
    height_m: float,
    ceiling_height: float,
    floor_polygon: list[list[float]] | None,
    obstacles: list[dict[str, Any]],
    mode: str,
    confidence: float,
    warnings: list[str],
    underlay_data_url: str | None = None,
    rooms: list[dict[str, Any]] | None = None,
    windows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Clamp/scale dimensions (3..150m), compute dynamic gridM, sanitize polygons & obstacles into OptiCam Layout JSON."""
    if not (math.isfinite(float(width_m)) and math.isfinite(float(height_m)) and math.isfinite(float(ceiling_height))):
        raise ValueError("Kích thước mặt bằng và chiều cao trần phải là số hữu hạn.")

    raw_w = float(width_m)
    raw_h = float(height_m)
    out_warnings = list(warnings or [])
    scale_factor = 1.0
    if max(raw_w, raw_h) > MAX_DIM_M:
        scale_factor = MAX_DIM_M / max(raw_w, raw_h)
        raw_w *= scale_factor
        raw_h *= scale_factor
        out_warnings.append(
            f"Bản vẽ vượt giới hạn {MAX_DIM_M:g} m — đã tự động thu tỷ lệ về {raw_w:.2f} × {raw_h:.2f} m."
        )

    w = max(MIN_DIM_M, min(MAX_DIM_M, raw_w))
    h = max(MIN_DIM_M, min(MAX_DIM_M, raw_h))
    ceil_h = max(2.4, min(6.0, float(ceiling_height)))
    grid_m = compute_dynamic_grid_m(w, h)

    scaled_poly = (
        [[float(pt[0]) * scale_factor, float(pt[1]) * scale_factor] for pt in floor_polygon]
        if floor_polygon
        else None
    )
    clean_poly = sanitize_polygon(scaled_poly, w, h, max_vertices=32, min_area=1.0)
    floor_geom: Polygon | None = None
    if clean_poly and len(clean_poly) >= 3:
        fg = Polygon(clean_poly)
        if not fg.is_valid:
            fg = fg.buffer(0)
        if isinstance(fg, Polygon) and not fg.is_empty and fg.area >= 1.0:
            floor_geom = fg

    all_labels = [
        str(obs.get("name") or obs.get("label") or "")
        for obs in obstacles
        if obs.get("name") or obs.get("label")
    ] + [
        str(rm.get("name") or "")
        for rm in (rooms or [])
        if rm.get("name")
    ]
    retail_ctx = has_retail_cues(all_labels, obstacles)

    clean_obs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, obs in enumerate(obstacles[:200]):
        otype = obs.get("type", "shelf")
        if otype not in ("shelf", "pos", "entrance"):
            otype = "shelf"
        fixture = obs.get("fixture")
        if fixture not in VALID_FIXTURES:
            fixture = None

        ow = max(0.2, min(w, float(obs.get("w", 1.0)) * scale_factor))
        oh = max(0.15, min(h, float(obs.get("h", 0.5)) * scale_factor))
        ox = float(obs.get("x", 0.0)) * scale_factor
        oy = float(obs.get("y", 0.0)) * scale_factor
        angle = float(obs.get("angle", 0.0)) % 360.0

        lbl_raw = obs.get("name") or obs.get("label")
        lbl_str = str(lbl_raw).strip() if lbl_raw else ""
        lbl_cls = _classify_label(lbl_str) if (lbl_str and not is_accessibility_ignore(lbl_str)) else None

        if otype != "entrance" and fixture not in ("partition", "column", "stairs"):
            if lbl_str and is_pos_label(lbl_str):
                otype = "pos"
                fixture = None
            elif lbl_cls and lbl_cls[0] == "shelf" and lbl_cls[1] in ("seating", "chair") and fixture not in ("seating", "chair"):
                otype = "shelf"
                fixture = lbl_cls[1]

        # Normalize vertical entrance doors: w = max(ow, oh), h = min(ow, oh), angle = 90.0 (preserving center)
        if otype == "entrance" and oh > ow and (angle <= 45.0 or (135.0 <= angle <= 225.0) or angle >= 315.0):
            cx_d = ox + ow * 0.5
            cy_d = oy + oh * 0.5
            ow, oh = max(ow, oh), min(ow, oh)
            angle = 90.0
            ox = cx_d - ow * 0.5
            oy = cy_d - oh * 0.5

        elev_default = ceil_h if fixture in ("partition", "column") else DEFAULT_ELEV.get(fixture or otype, 1.45)
        elev = max(0.3, min(ceil_h, float(obs.get("elev", elev_default))))
        if fixture == "seating":
            elev = min(elev, 0.75)
        elif fixture == "chair":
            elev = min(elev, 0.60)
        elif otype == "pos" and "ordering" in lbl_str.lower():
            elev = min(max(elev, 0.95), 1.15)

        oid = str(obs.get("id") or f"IMP-{idx + 1:02d}")
        while oid in seen_ids:
            oid = f"{oid}_{idx + 1}"
        seen_ids.add(oid)

        item: dict[str, Any] = {
            "id": oid,
            "type": otype,
            "x": ox,
            "y": oy,
            "w": ow,
            "h": oh,
            "elev": _round2(elev),
            "angle": angle,
        }
        if fixture and otype == "shelf":
            item["fixture"] = fixture
        if isinstance(obs.get("polygon"), list) and len(obs["polygon"]) >= 3:
            raw_poly_pts = [
                [float(pt[0]) * scale_factor, float(pt[1]) * scale_factor]
                for pt in obs["polygon"]
                if len(pt) >= 2 and math.isfinite(float(pt[0])) and math.isfinite(float(pt[1]))
            ]
            if len(raw_poly_pts) > 32:
                poly_bw = max(1.0, max(p[0] for p in raw_poly_pts))
                poly_bh = max(1.0, max(p[1] for p in raw_poly_pts))
                simp_poly = sanitize_polygon(raw_poly_pts, poly_bw, poly_bh, min_area=0.005, max_vertices=32)
                if simp_poly and len(simp_poly) >= 3:
                    raw_poly_pts = simp_poly
                else:
                    raw_poly_pts = raw_poly_pts[:32]
            if len(raw_poly_pts) >= 3:
                item["polygon"] = raw_poly_pts
            if len(item["polygon"]) < 3:
                item.pop("polygon", None)

        fitted = _fit_obstacle_to_floor(item, floor_geom, w, h)
        if fitted is None:
            continue
        item = fitted

        if lbl_str:
            short_lbl = lbl_str[:40]
            item["name"] = short_lbl
            item["label"] = short_lbl
        else:
            if otype == "pos":
                item["label"] = "POS"
            elif otype == "entrance":
                item["label"] = "Door"
            elif fixture == "partition":
                item["label"] = "Partition Wall"
            elif fixture == "column":
                item["label"] = "Column"
            elif fixture == "stairs":
                item["label"] = "Stairs"
            elif retail_ctx:
                item["label"] = "Fixture"
            else:
                item["label"] = "Furniture"

        if obs.get("riskWmax") is not None:
            rwmax = max(1.0, min(5.0, float(obs["riskWmax"])))
            r0 = max(0.0, float(obs.get("riskR0", 0.4)))
            rr = max(r0 + 0.1, float(obs.get("riskR", 1.0)))
            item.update({"riskWmax": rwmax, "riskR0": r0, "riskR": rr})
            if otype == "shelf":
                item["riskCategory"] = str(obs.get("riskCategory") or "custom")
        elif otype == "pos":
            item.update({"riskCategory": "custom", "riskWmax": 5, "riskR0": 1, "riskR": 2.5})
        elif otype == "entrance":
            item.update({"riskWmax": 5, "riskR0": 1, "riskR": 2.5})
        elif fixture in ("partition", "column"):
            item.update({"riskCategory": "custom", "riskWmax": 1, "riskR0": 1, "riskR": 2})
        elif fixture in ("atm", "locked-cabinet"):
            item.update({"riskCategory": "high", "riskWmax": 5, "riskR0": 0.8, "riskR": 2.0})
        elif fixture == "checkout-rack":
            item.update({"riskCategory": "high", "riskWmax": 4, "riskR0": 0.8, "riskR": 1.8})
        elif fixture in ("seating", "chair", "basket-stand"):
            item.update({"riskCategory": "bulky", "riskWmax": 1.5, "riskR0": 0.4, "riskR": 1.0})
        elif fixture == "stairs":
            item.update({"riskCategory": "standard", "riskWmax": 2.6, "riskR0": 0.8, "riskR": 1.8})
        else:
            item.update({"riskCategory": "standard", "riskWmax": 3, "riskR0": 1, "riskR": 2})
        clean_obs.append(item)

    clean_rooms: list[dict[str, Any]] | None = None
    if rooms:
        clean_rooms = []
        for idx, rm in enumerate(rooms[:64]):
            raw_rpoly = rm.get("polygon") or []
            if len(raw_rpoly) < 3:
                continue
            scaled_rpoly = [[float(pt[0]) * scale_factor, float(pt[1]) * scale_factor] for pt in raw_rpoly]
            san_rpoly = sanitize_polygon(scaled_rpoly, w, h, max_vertices=32, min_area=1.0)
            if not san_rpoly:
                continue
            rkind = str(rm.get("kind") or ("retail" if retail_ctx else "other"))
            if rkind not in ROOM_PROFILES:
                rkind = "other"
            def_name, def_mon, def_w, def_dori = ROOM_PROFILES[rkind]
            rm_mon = bool(rm.get("monitor", def_mon))
            area_val = _round2(_signed_area(san_rpoly))
            if rm.get("areaM2") and float(rm["areaM2"]) > 0:
                area_val = _round2(float(rm["areaM2"]) * scale_factor * scale_factor)
            default_rname = f"Room {idx + 1}" if rkind == "other" else (def_name if idx == 0 else f"{def_name} {idx + 1}")
            clean_rooms.append({
                "id": str(rm.get("id") or f"ROOM-{idx + 1}"),
                "name": str(rm.get("name") or default_rname)[:40],
                "kind": rkind,
                "polygon": san_rpoly,
                "monitor": rm_mon,
                **({"areaM2": area_val} if area_val > 0 else {}),
                "riskWeight": float(rm["riskWeight"]) if rm.get("riskWeight") is not None else (def_w if rm_mon else 0.0),
                "doriTarget": str(rm.get("doriTarget") or (def_dori if rm_mon else "none")),
            })

    clean_windows: list[dict[str, Any]] | None = None
    if windows:
        clean_windows = []
        for idx, win in enumerate(windows[:64]):
            try:
                x1 = _round2(max(0.0, min(w, float(win["x1"]) * scale_factor)))
                y1 = _round2(max(0.0, min(h, float(win["y1"]) * scale_factor)))
                x2 = _round2(max(0.0, min(w, float(win["x2"]) * scale_factor)))
                y2 = _round2(max(0.0, min(h, float(win["y2"]) * scale_factor)))
            except (KeyError, TypeError, ValueError):
                continue
            if math.hypot(x2 - x1, y2 - y1) < 0.40:
                continue
            raw_sill = win.get("sillM")
            sill_m = _round2(max(0.0, min(ceil_h - 0.6, float(raw_sill)))) if isinstance(raw_sill, (int, float)) and math.isfinite(float(raw_sill)) else 0.6
            raw_wh = win.get("heightM")
            max_wh = max(0.4, ceil_h - sill_m - 0.12)
            win_h = _round2(max(0.4, min(max_wh, float(raw_wh)))) if isinstance(raw_wh, (int, float)) and math.isfinite(float(raw_wh)) else _round2(min(1.85, max_wh))
            w_item: dict[str, Any] = {
                "id": str(win.get("id") or f"WIN-{idx + 1}"),
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "sillM": sill_m,
                "heightM": win_h,
            }
            w_lbl = str(win.get("label") or "").strip()[:32]
            if w_lbl:
                w_item["label"] = w_lbl
            clean_windows.append(w_item)

    return {
        "layout": {
            "version": "1.0",
            "name": name or "Mặt bằng từ bản vẽ",
            "widthM": _round2(w),
            "heightM": _round2(h),
            "gridM": grid_m,
            "pixelsPerMeter": 68,
            "targetHeight": 1.6,
            "ceilingHeight": _round2(ceil_h),
            "optimization": {"algorithm": "kpi_hybrid", "mounts": "mixed", "dualHeight": True},
            **({"floorPolygon": clean_poly} if clean_poly else {}),
            **({"rooms": clean_rooms} if clean_rooms else {}),
            **({"windows": clean_windows} if clean_windows else {}),
            "obstacles": clean_obs,
            "risk": {},
            "riskStrokes": [],
            "cameras": [],
        },
        "meta": {
            "mode": mode,
            "confidence": _round2(confidence),
            "warnings": out_warnings,
            **({"underlayDataUrl": underlay_data_url} if underlay_data_url else {}),
        },
    }
