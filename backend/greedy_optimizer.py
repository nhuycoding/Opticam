"""Greedy camera placement with field-of-view and obstacle line-of-sight checks."""

from __future__ import annotations

import math
from array import array
import time
from typing import Any, Sequence

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

if __package__:
    from .footprint import point_in_floor, segment_in_floor
else:
    from footprint import point_in_floor, segment_in_floor

FACE_HEIGHT_M = 1.6
DORI_FACTORS = ((250, 1.0), (125, 0.75), (62.5, 0.4), (25, 0.2), (0, 0.0))
RISK_RED_THRESHOLD = 4.0
RISK_YELLOW_THRESHOLD = 2.0
ID_PPM = 250.0
REC_PPM = 125.0
OBS_PPM = 62.5
DET_PPM = 25.0

# Explicit, fine-tuned parameters mirrored cleanly with frontend/src/core/optics.ts
DUAL_HEIGHT_SCORING = {
    "hand_min_ppm": OBS_PPM,
    "hand_full_ppm": REC_PPM,
    "hand_detect_ppm": DET_PPM,
    "hand_tier_multipliers": (0.0, 0.5, 0.85, 1.0),
    "red_face_share": 0.65,
    "yellow_face_share": 0.65,
    "min_weight_for_hand_check": 3.0,
    "hand_target_pct": 80.0,
    "lambda_hand": 0.85,
    "lambda_head_only": 0.35,
}

GridPoint = tuple[float, float, float]
RISK_DEFAULTS = {
    "pos": (5.0, 1.0, 2.5),
    "entrance": (5.0, 1.0, 2.5),
    "shelf": (3.0, 1.0, 2.0),
}
SHELF_RISK_PROFILES = {"high": 4.5, "standard": 3.0, "bulky": 1.8, "custom": 3.0}


def risk_weight_at(distance: float, wmax: float, r0: float, radius: float) -> float:
    if radius <= r0 or distance <= r0:
        return wmax
    if distance >= radius:
        return 1.0
    t = (distance - r0) / (radius - r0)
    return 1.0 + (wmax - 1.0) * (1.0 - t)


def dori_factor(ppm: float) -> float:
    for threshold, factor in DORI_FACTORS:
        if ppm >= threshold:
            return factor
    return 0.0


def _value(obstacle: Any, key: str, default: Any = None) -> Any:
    if isinstance(obstacle, dict):
        return obstacle.get(key, default)
    if hasattr(obstacle, key):
        return getattr(obstacle, key)
    if hasattr(obstacle, "dict"):
        return obstacle.dict().get(key, default)
    return default


def _obstacle_rect(obstacle: Any) -> tuple[float, float, float, float, float] | None:
    if _value(obstacle, "start_x") is not None:
        x1 = float(_value(obstacle, "start_x"))
        y1 = float(_value(obstacle, "start_y"))
        x2 = float(_value(obstacle, "end_x"))
        y2 = float(_value(obstacle, "end_y"))
        return (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), 0.0)
    x, y = _value(obstacle, "x"), _value(obstacle, "y")
    width = _value(obstacle, "w", _value(obstacle, "width"))
    height = _value(obstacle, "h", _value(obstacle, "length"))
    if None in (x, y, width, height):
        return None
    return float(x), float(y), float(width), float(height), float(_value(obstacle, "angle", 0))


def _obstacle_world_polygon(obstacle: Any) -> list[tuple[float, float]] | None:
    raw_poly = _value(obstacle, "polygon")
    if not isinstance(raw_poly, (list, tuple)) or len(raw_poly) < 3:
        return None
    rect = _obstacle_rect(obstacle)
    if rect is None:
        return None
    ox, oy, ow, oh, angle_deg = rect
    cx, cy = ox + ow * 0.5, oy + oh * 0.5
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    pts: list[tuple[float, float]] = []
    for pt in raw_poly:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            return None
        dx = ox + float(pt[0]) - cx
        dy = oy + float(pt[1]) - cy
        pts.append((cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
    return pts if len(pts) >= 3 else None


def _point_to_seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _poly_contains(px: float, py: float, poly: Sequence[tuple[float, float]]) -> bool:
    n = len(poly)
    inside = False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if _point_to_seg_dist(px, py, x1, y1, x2, y2) <= 1e-9:
            return True
        if ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / ((y2 - y1) or 1e-12) + x1):
            inside = not inside
    return inside


def _segment_poly_t_range(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    poly: Sequence[tuple[float, float]],
) -> tuple[float, float] | None:
    dx, dy = x1 - x0, y1 - y0
    ts: list[float] = []
    if _poly_contains(x0, y0, poly):
        ts.append(0.0)
    if _poly_contains(x1, y1, poly):
        ts.append(1.0)
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        denom = dx * ey - dy * ex
        qpx, qpy = ax - x0, ay - y0
        if abs(denom) < 1e-12:
            # Collinear overlap check
            if abs(qpx * dy - qpy * dx) < 1e-9:
                seg_l2 = dx * dx + dy * dy
                if seg_l2 > 1e-12:
                    t_a = max(0.0, min(1.0, (qpx * dx + qpy * dy) / seg_l2))
                    t_b = max(0.0, min(1.0, ((bx - x0) * dx + (by - y0) * dy) / seg_l2))
                    if _point_to_seg_dist(x0 + t_a * dx, y0 + t_a * dy, ax, ay, bx, by) <= 1e-7:
                        ts.append(t_a)
                    if _point_to_seg_dist(x0 + t_b * dx, y0 + t_b * dy, ax, ay, bx, by) <= 1e-7:
                        ts.append(t_b)
            continue
        t = (qpx * ey - qpy * ex) / denom
        u = (qpx * dy - qpy * dx) / denom
        if -1e-9 <= t <= 1.0 + 1e-9 and -1e-9 <= u <= 1.0 + 1e-9:
            ts.append(max(0.0, min(1.0, t)))
    if not ts:
        return None
    ts.sort()
    dedup = [ts[0]]
    for tv in ts[1:]:
        if tv - dedup[-1] > 1e-7:
            dedup.append(tv)
    if len(dedup) == 1:
        t_only = dedup[0]
        return (t_only, t_only) if _poly_contains(x0 + dx * t_only, y0 + dy * t_only, poly) else None
    valid_ts: list[float] = []
    for i in range(len(dedup) - 1):
        t_a, t_b = dedup[i], dedup[i + 1]
        tm = 0.5 * (t_a + t_b)
        if _poly_contains(x0 + dx * tm, y0 + dy * tm, poly):
            valid_ts.append(t_a)
            valid_ts.append(t_b)
    if not valid_ts:
        for tv in dedup:
            if _poly_contains(x0 + dx * tv, y0 + dy * tv, poly):
                valid_ts.append(tv)
    if not valid_ts:
        return None
    return min(valid_ts), max(valid_ts)


def segment_hits_obstacle(
    start: tuple[float, float],
    end: tuple[float, float],
    obstacle: Any,
    camera_height: float = 2.4,
    target_height: float = FACE_HEIGHT_M,
) -> bool:
    """Return whether the 3D sightline crosses the obstacle's occupied volume (including custom polygon footprint)."""
    obstacle_type = _value(obstacle, "type", "shelf")
    elevation = float(_value(obstacle, "elev", _value(obstacle, "height", 1.8)))
    if obstacle_type == "entrance" or elevation <= 0:
        return False

    world_poly = _obstacle_world_polygon(obstacle)
    if world_poly is not None:
        t_range = _segment_poly_t_range(start[0], start[1], end[0], end[1], world_poly)
        if t_range is None:
            return False
        t_min, t_max = t_range
        heights = (
            camera_height + (target_height - camera_height) * t_min,
            camera_height + (target_height - camera_height) * t_max,
        )
        return min(heights) <= elevation + 1e-9

    rect = _obstacle_rect(obstacle)
    if rect is None:
        return False
    x, y, width, height, angle_deg = rect
    cx, cy = x + width / 2, y + height / 2
    angle = math.radians(-angle_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)

    def local(point: tuple[float, float]) -> tuple[float, float]:
        dx, dy = point[0] - cx, point[1] - cy
        return dx * cos_a - dy * sin_a, dx * sin_a + dy * cos_a

    x0, y0 = local(start)
    x1, y1 = local(end)
    dx, dy = x1 - x0, y1 - y0
    t_min, t_max = 0.0, 1.0
    for origin, delta, half_size in ((x0, dx, width / 2), (y0, dy, height / 2)):
        if abs(delta) < 1e-12:
            if origin < -half_size or origin > half_size:
                return False
            continue
        near = (-half_size - origin) / delta
        far = (half_size - origin) / delta
        t_min = max(t_min, min(near, far))
        t_max = min(t_max, max(near, far))
        if t_min > t_max:
            return False
    if t_max < t_min:
        return False
    heights = (
        camera_height + (target_height - camera_height) * t_min,
        camera_height + (target_height - camera_height) * t_max,
    )
    return min(heights) <= elevation + 1e-9


def _point_inside_obstacle(point: tuple[float, float], obstacle: Any) -> bool:
    if _value(obstacle, "type", "shelf") == "entrance":
        return False
    world_poly = _obstacle_world_polygon(obstacle)
    if world_poly is not None:
        return _poly_contains(point[0], point[1], world_poly)
    rect = _obstacle_rect(obstacle)
    if rect is None:
        return False
    x, y, width, height, angle_deg = rect
    cx, cy = x + width / 2, y + height / 2
    angle = math.radians(-angle_deg)
    dx, dy = point[0] - cx, point[1] - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return abs(local_x) <= width / 2 and abs(local_y) <= height / 2


def _distance_to_obstacle(point: tuple[float, float], obstacle: Any) -> float:
    world_poly = _obstacle_world_polygon(obstacle)
    if world_poly is not None:
        if _poly_contains(point[0], point[1], world_poly):
            return 0.0
        n = len(world_poly)
        return min(
            _point_to_seg_dist(point[0], point[1], world_poly[i][0], world_poly[i][1], world_poly[(i + 1) % n][0], world_poly[(i + 1) % n][1])
            for i in range(n)
        )
    rect = _obstacle_rect(obstacle)
    if rect is None:
        return math.inf
    x, y, width, height, angle_deg = rect
    cx, cy = x + width / 2, y + height / 2
    angle = math.radians(-angle_deg)
    dx, dy = point[0] - cx, point[1] - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return math.hypot(max(0.0, abs(local_x) - width / 2), max(0.0, abs(local_y) - height / 2))


def obstacle_risk_weight(point: tuple[float, float], obstacles: Sequence[Any]) -> float:
    weight = 1.0
    for obstacle in obstacles:
        obstacle_type = _value(obstacle, "type", "shelf")
        defaults = RISK_DEFAULTS.get(obstacle_type)
        if defaults is None:
            continue
        wmax, r0, radius = defaults
        category = _value(obstacle, "riskCategory", "standard") or "standard"
        category_wmax = SHELF_RISK_PROFILES.get(category, defaults[0]) if obstacle_type == "shelf" else defaults[0]
        custom_wmax = _value(obstacle, "riskWmax")
        custom_r0 = _value(obstacle, "riskR0")
        custom_radius = _value(obstacle, "riskR")
        wmax = float(category_wmax if custom_wmax is None else custom_wmax)
        r0 = float(r0 if custom_r0 is None else custom_r0)
        radius = float(radius if custom_radius is None else custom_radius)
        weight = max(weight, risk_weight_at(_distance_to_obstacle(point, obstacle), wmax, r0, radius))
    return weight


def camera_ppm(
    camera: dict[str, Any],
    point: tuple[float, float],
    obstacles: Sequence[Any],
    target_height: float = FACE_HEIGHT_M,
    floor_polygon=None,
) -> float:
    dx, dy = point[0] - camera["x"], point[1] - camera["y"]
    dz = target_height - camera["height"]
    slant_distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    if slant_distance < 0.03 or slant_distance > camera["range"]:
        return 0.0
    pan = math.radians(camera["pan"])
    tilt = math.radians(camera.get("tilt", 45 if camera.get("mount") == "ceiling" else 20))
    forward = (dx * math.cos(pan) + dy * math.sin(pan)) * math.cos(tilt) - dz * math.sin(tilt)
    right = -dx * math.sin(pan) + dy * math.cos(pan)
    up = (dx * math.cos(pan) + dy * math.sin(pan)) * math.sin(tilt) + dz * math.cos(tilt)
    tan_h = math.tan(math.radians(camera["fov"] / 2))
    vfov = camera.get("vfov") or math.degrees(2 * math.atan(tan_h / (16 / 9)))
    if forward <= 0 or abs(right) > forward * tan_h + 1e-9 or abs(up) > forward * math.tan(math.radians(vfov / 2)) + 1e-9:
        return 0.0
    origin = (camera["x"], camera["y"])
    if floor_polygon and not segment_in_floor(origin, point, floor_polygon):
        return 0.0
    if any(segment_hits_obstacle(origin, point, obstacle, camera["height"], target_height) for obstacle in obstacles):
        return 0.0
    return camera["res"] / (2 * slant_distance * math.tan(math.radians(camera["fov"] / 2)))


class OptiCamGreedy:
    """Select wall-mounted camera candidates by weighted DORI gain."""

    def __init__(
        self,
        room_width: float,
        room_length: float,
        obstacles_data: Sequence[Any],
        target_height: float = FACE_HEIGHT_M,
        risk_strokes: Sequence[Any] = (),
        legacy_risk: dict[str, float] | None = None,
        floor_polygon=None,
        rooms: Sequence[Any] = (),
    ):
        self.floor_polygon = floor_polygon
        self.room_width = room_width
        self.room_length = room_length
        self.obstacles = [obstacle.dict() if hasattr(obstacle, "dict") else obstacle for obstacle in obstacles_data]
        self.target_height = target_height
        self.risk_strokes = list(risk_strokes)
        self.legacy_risk = legacy_risk or {}
        self.rooms = [room.dict() if hasattr(room, "dict") else room for room in (rooms or ())]

    def _room_state_at(self, point: tuple[float, float]) -> tuple[bool, float]:
        """Return (is_monitored, max_room_risk_weight) for a floor point."""
        max_w = 1.0
        for room in self.rooms:
            poly = _value(room, "polygon")
            if not poly or len(poly) < 3:
                continue
            if point_in_floor(point, poly):
                if not _value(room, "monitor", True):
                    return False, 0.0
                rw = _value(room, "riskWeight")
                if rw is not None:
                    max_w = max(max_w, float(rw))
        return True, max_w

    def _point_has_manual_override(self, row: int, col: int, point: tuple[float, float]) -> bool:
        if f"{row}_{col}" in self.legacy_risk:
            return True
        for stroke in self.risk_strokes:
            sx, sy = float(_value(stroke, "x", 0)), float(_value(stroke, "y", 0))
            radius = float(_value(stroke, "radius", 0))
            if math.hypot(point[0] - sx, point[1] - sy) <= radius:
                return True
        return False

    def generate_grid(
        self,
        cell_size: float = 0.5,
        risk_matrix: Sequence[Sequence[int]] | None = None,
        blocked_matrix: Sequence[Sequence[int]] | None = None,
    ) -> list[GridPoint]:
        rows = math.floor(self.room_length / cell_size + 0.5)
        cols = math.floor(self.room_width / cell_size + 0.5)
        points: list[GridPoint] = []
        for row in range(rows):
            for col in range(cols):
                x, y = (col + 0.5) * cell_size, (row + 0.5) * cell_size
                if self.floor_polygon and not point_in_floor((x, y), self.floor_polygon):
                    continue
                monitored, room_weight = self._room_state_at((x, y))
                if not monitored:
                    continue
                if blocked_matrix is not None and blocked_matrix[row][col]:
                    continue
                if blocked_matrix is None and any(
                    _point_inside_obstacle((x, y), obstacle) for obstacle in self.obstacles
                ):
                    continue
                if risk_matrix is not None:
                    weight = float(risk_matrix[row][col])
                    if not self._point_has_manual_override(row, col, (x, y)):
                        weight = max(weight, room_weight)
                else:
                    weight = max(obstacle_risk_weight((x, y), self.obstacles), room_weight)
                    weight = float(self.legacy_risk.get(f"{row}_{col}", weight))
                    for stroke in self.risk_strokes:
                        sx, sy = float(_value(stroke, "x", 0)), float(_value(stroke, "y", 0))
                        radius = float(_value(stroke, "radius", 0))
                        if math.hypot(x - sx, y - sy) <= radius:
                            weight = float(_value(stroke, "weight", weight))
                points.append((x, y, weight))
        return points

    def get_covered_points(
        self,
        cam_x: float,
        cam_y: float,
        radius: float,
        grid_points: Sequence[GridPoint],
        pan_angle_deg: float = 180,
        fov_deg: float = 360,
        resolution: float = 2560,
        camera_height: float = 2.4,
    ) -> set[int]:
        """Return grid indices meeting the minimum DORI detection threshold."""
        camera = {
            "x": cam_x,
            "y": cam_y,
            "pan": pan_angle_deg,
            "fov": fov_deg,
            "res": resolution,
            "range": radius,
            "height": camera_height,
        }
        covered = set()
        for index, (x, y, _) in enumerate(grid_points):
            point = (x, y)
            if fov_deg >= 360:
                distance = math.hypot(x - cam_x, y - cam_y)
                visible = distance <= radius and (not self.floor_polygon or segment_in_floor((cam_x, cam_y), point, self.floor_polygon)) and not any(
                    segment_hits_obstacle((cam_x, cam_y), point, obstacle, camera_height, self.target_height)
                    for obstacle in self.obstacles
                )
            else:
                visible = camera_ppm(camera, point, self.obstacles, self.target_height, self.floor_polygon) >= 25
            if visible:
                covered.add(index)
        return covered

    def run_greedy(
        self, camera_candidates, grid_points, camera_budget, target_coverage=0.95,
        camera_candidate_groups=None, algorithm="greedy",
        red_target=95.0, yellow_target=80.0, lambda_red=2.0, lambda_yel=1.0, dual_height=False,
        hand_target=None,
    ):
        """Greedy, hybrid local search, and Two-Stage KPI-aware hybrid search on the shared candidate pool."""
        started = time.perf_counter()
        groups = camera_candidate_groups or [camera_candidates]
        count = len(grid_points)
        weights = [w for _, _, w in grid_points]
        is_kpi = algorithm == "kpi_hybrid"
        red_mask = [w >= RISK_RED_THRESHOLD for w in weights]
        yel_mask = [RISK_YELLOW_THRESHOLD <= w < RISK_RED_THRESHOLD for w in weights]
        hand_min_ppm = DUAL_HEIGHT_SCORING["hand_min_ppm"]
        hand_detect_ppm = DUAL_HEIGHT_SCORING["hand_detect_ppm"]
        min_hand_w = DUAL_HEIGHT_SCORING["min_weight_for_hand_check"]
        hand_target = float(DUAL_HEIGHT_SCORING["hand_target_pct"] if hand_target is None else hand_target)
        lambda_hand = DUAL_HEIGHT_SCORING["lambda_hand"]
        lambda_head_only = DUAL_HEIGHT_SCORING["lambda_head_only"]
        hand_mask = [w >= min_hand_w for w in weights]
        red_n = sum(1 for m in red_mask if m)
        yel_n = sum(1 for m in yel_mask if m)
        hand_n = sum(1 for m in hand_mask if m)
        total_w = sum(weights)

        def _compile_obstacles():
            compiled = []
            for obs in self.obstacles:
                if _value(obs, "type", "shelf") == "entrance":
                    continue
                elev = float(_value(obs, "elev", _value(obs, "height", 1.8)))
                if elev <= 0:
                    continue
                rect = _obstacle_rect(obs)
                if rect is None:
                    continue
                ox, oy, ow, oh, angle_deg = rect
                ang = math.radians(-angle_deg)
                ca, sa = math.cos(ang), math.sin(ang)
                hw, hh = ow / 2.0, oh / 2.0
                ocx, ocy = ox + hw, oy + hh
                world_poly = _obstacle_world_polygon(obs)
                if world_poly is not None:
                    xs_p = [p[0] for p in world_poly]
                    ys_p = [p[1] for p in world_poly]
                    compiled.append((ocx, ocy, hw, hh, ca, sa, elev, min(xs_p), max(xs_p), min(ys_p), max(ys_p), tuple(world_poly)))
                else:
                    ex = hw * abs(ca) + hh * abs(sa)
                    ey = hw * abs(sa) + hh * abs(ca)
                    compiled.append((ocx, ocy, hw, hh, ca, sa, elev, ocx - ex, ocx + ex, ocy - ey, ocy + ey, None))
            return compiled

        compiled_obs = _compile_obstacles()
        pts_xy = [(x, y) for x, y, _ in grid_points]
        fp = self.floor_polygon
        fp_is_convex = False
        if fp and len(fp) >= 3:
            sign = 0
            convex = True
            n_fp = len(fp)
            for idx_fp in range(n_fp):
                ax, ay = fp[idx_fp]
                bx, by = fp[(idx_fp + 1) % n_fp]
                cx, cy = fp[(idx_fp + 2) % n_fp]
                cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
                if abs(cross) > 1e-9:
                    s = 1 if cross > 0 else -1
                    if sign == 0:
                        sign = s
                    elif sign != s:
                        convex = False
                        break
            fp_is_convex = convex and all(point_in_floor(pt, fp) for pt in pts_xy)
        fp_edges = (
            [
                (
                    a[0], a[1], b[0] - a[0], b[1] - a[1],
                    min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]),
                )
                for i, a in enumerate(fp)
                for b in (fp[(i + 1) % len(fp)],)
            ]
            if (fp and not fp_is_convex) else None
        )

        def _seg_in_concave_floor(ax: float, ay: float, bx: float, by: float) -> bool:
            smin_x, smax_x = (ax, bx) if ax < bx else (bx, ax)
            smin_y, smax_y = (ay, by) if ay < by else (by, ay)
            dx_s, dy_s = bx - ax, by - ay
            for eax, eay, ex, ey, emin_x, emax_x, emin_y, emax_y in fp_edges:
                if smax_x < emin_x - 1e-7 or smin_x > emax_x + 1e-7 or smax_y < emin_y - 1e-7 or smin_y > emax_y + 1e-7:
                    continue
                denom = dx_s * ey - dy_s * ex
                if abs(denom) < 1e-10:
                    return segment_in_floor((ax, ay), (bx, by), fp)
                t = ((eax - ax) * ey - (eay - ay) * ex) / denom
                if 1e-9 < t < 1.0 - 1e-9:
                    u = ((eax - ax) * dy_s - (eay - ay) * dx_s) / denom
                    if -1e-9 <= u <= 1.0 + 1e-9:
                        return segment_in_floor((ax, ay), (bx, by), fp)
            return point_in_floor(((ax + bx) * 0.5, (ay + by) * 0.5), fp)

        th = self.target_height
        hand_h = min(th, 1.0)
        use_dual = bool(dual_height and th > 1.0 + 1e-6)

        blind_m, det_m, obs_m, rec_m = DUAL_HEIGHT_SCORING["hand_tier_multipliers"]
        hand_full_ppm = DUAL_HEIGHT_SCORING["hand_full_ppm"]
        hand_det_ppm = DUAL_HEIGHT_SCORING["hand_detect_ppm"]
        red_face_share = DUAL_HEIGHT_SCORING["red_face_share"]
        yellow_face_share = DUAL_HEIGHT_SCORING["yellow_face_share"]

        def _hand_multiplier(hand_p):
            if hand_p >= hand_full_ppm:
                return rec_m
            if hand_p >= hand_min_ppm:
                return obs_m
            if hand_p >= hand_det_ppm:
                return det_m
            return blind_m

        def _cell_factor(j, face_p, hand_p):
            face_f = dori_factor(face_p)
            if not use_dual or face_f <= 0.0 or weights[j] < min_hand_w:
                return face_f
            share = red_face_share if weights[j] >= RISK_RED_THRESHOLD else yellow_face_share
            return face_f * (share + (1.0 - share) * _hand_multiplier(hand_p))

        px_arr = np.fromiter((p[0] for p in pts_xy), dtype=np.float64, count=count) if (np is not None and count) else None
        py_arr = np.fromiter((p[1] for p in pts_xy), dtype=np.float64, count=count) if (np is not None and count) else None
        if np is not None and fp_edges is not None:
            fp_ax = np.array([e[0] for e in fp_edges], dtype=np.float64)
            fp_ay = np.array([e[1] for e in fp_edges], dtype=np.float64)
            fp_ex = np.array([e[2] for e in fp_edges], dtype=np.float64)
            fp_ey = np.array([e[3] for e in fp_edges], dtype=np.float64)
            fp_bx = fp_ax + fp_ex
            fp_by = fp_ay + fp_ey
            fp_emin_x = np.array([e[4] for e in fp_edges], dtype=np.float64)
            fp_emax_x = np.array([e[5] for e in fp_edges], dtype=np.float64)
            fp_emin_y = np.array([e[6] for e in fp_edges], dtype=np.float64)
            fp_emax_y = np.array([e[7] for e in fp_edges], dtype=np.float64)
            fp_elen2 = fp_ex * fp_ex + fp_ey * fp_ey
        else:
            fp_ax = fp_ay = fp_ex = fp_ey = fp_bx = fp_by = None
            fp_emin_x = fp_emax_x = fp_emin_y = fp_emax_y = fp_elen2 = None

        def _raycast_candidate(camera):
            cx_cam, cy_cam, ch = camera["x"], camera["y"], camera["height"]
            origin = (cx_cam, cy_cam)
            if fp_is_convex and not point_in_floor(origin, fp):
                return None
            rng = camera["range"]
            rng_sq = rng * rng
            dz = th - ch
            dz_sq = dz * dz
            dz_h = hand_h - ch
            dz_h_sq = dz_h * dz_h
            pan = math.radians(camera["pan"])
            tilt = math.radians(camera.get("tilt", 45 if camera.get("mount") == "ceiling" else 20))
            cp, sp = math.cos(pan), math.sin(pan)
            ct, st = math.cos(tilt), math.sin(tilt)
            tan_h = math.tan(math.radians(camera["fov"] / 2))
            vfov = camera.get("vfov") or math.degrees(2 * math.atan(tan_h / (16 / 9)))
            tan_v = math.tan(math.radians(vfov / 2))
            scale = camera["res"] / (2.0 * tan_h)
            cam_obs = [
                o for o in compiled_obs
                if o[8] >= cx_cam - rng and o[7] <= cx_cam + rng and o[10] >= cy_cam - rng and o[9] <= cy_cam + rng
            ]

            if px_arr is not None:
                dx = px_arr - cx_cam
                dy = py_arr - cy_cam
                d_xy2 = dx * dx + dy * dy
                dist_sq = d_xy2 + dz_sq
                ok_f = (0.0009 <= dist_sq) & (dist_sq <= rng_sq)
                if use_dual:
                    dist_h_sq = d_xy2 + dz_h_sq
                    ok_h = (0.0009 <= dist_h_sq) & (dist_h_sq <= rng_sq)
                    active_mask = ok_f | ok_h
                else:
                    ok_h = None
                    active_mask = ok_f
                idx = np.flatnonzero(active_mask)
                if idx.size == 0:
                    return None
                dx_a = dx[idx]
                dy_a = dy[idx]
                along = dx_a * cp + dy_a * sp
                right = -dx_a * sp + dy_a * cp
                ok_fa = ok_f[idx]
                if ok_fa.any():
                    fwd = along * ct - dz * st
                    up = along * st + dz * ct
                    ok_fa &= (fwd > 0.0) & (np.abs(right) <= fwd * tan_h + 1e-9) & (np.abs(up) <= fwd * tan_v + 1e-9)
                if use_dual:
                    ok_ha = ok_h[idx]
                    if ok_ha.any():
                        fwd_h = along * ct - dz_h * st
                        up_h = along * st + dz_h * ct
                        ok_ha &= (fwd_h > 0.0) & (np.abs(right) <= fwd_h * tan_h + 1e-9) & (np.abs(up_h) <= fwd_h * tan_v + 1e-9)
                    keep = ok_fa | ok_ha
                else:
                    ok_ha = None
                    keep = ok_fa
                if not keep.any():
                    return None
                idx = idx[keep]
                ok_fa = ok_fa[keep]
                if use_dual:
                    ok_ha = ok_ha[keep]

                if fp_edges is not None:
                    if not point_in_floor(origin, fp):
                        return None
                    px_k = px_arr[idx]
                    py_k = py_arr[idx]
                    smin_x = np.minimum(cx_cam, px_k)[:, None]
                    smax_x = np.maximum(cx_cam, px_k)[:, None]
                    smin_y = np.minimum(cy_cam, py_k)[:, None]
                    smax_y = np.maximum(cy_cam, py_k)[:, None]
                    ov = (smax_x >= fp_emin_x - 1e-7) & (smin_x <= fp_emax_x + 1e-7) & (smax_y >= fp_emin_y - 1e-7) & (smin_y <= fp_emax_y + 1e-7)
                    dx_s = (px_k - cx_cam)[:, None]
                    dy_s = (py_k - cy_cam)[:, None]
                    denom = dx_s * fp_ey - dy_s * fp_ex
                    collinear = (np.abs(denom) < 1e-10) & ov
                    safe_d = np.where(np.abs(denom) >= 1e-10, denom, 1.0)
                    rx = fp_ax - cx_cam
                    ry = fp_ay - cy_cam
                    t_m = (rx * fp_ey - ry * fp_ex) / safe_d
                    u_m = (rx * dy_s - ry * dx_s) / safe_d
                    cross_hit = ov & (np.abs(denom) >= 1e-10) & (t_m > 1e-9) & (t_m < 1.0 - 1e-9) & (u_m >= -1e-9) & (u_m <= 1.0 + 1e-9)
                    needs_exact = (collinear | cross_hit).any(axis=1)
                    mx = ((cx_cam + px_k) * 0.5)[:, None]
                    my = ((cy_cam + py_k) * 0.5)[:, None]
                    # Vectorized point_in_floor for midpoints that did not cross any edge
                    t_proj = np.where(fp_elen2 > 0, np.clip(((mx - fp_ax) * fp_ex + (my - fp_ay) * fp_ey) / np.where(fp_elen2 > 0, fp_elen2, 1.0), 0.0, 1.0), 0.0)
                    on_edge = (((mx - fp_ax - t_proj * fp_ex) ** 2 + (my - fp_ay - t_proj * fp_ey) ** 2) < 1e-14).any(axis=1)
                    cond_y = (fp_ay > my) != (fp_by > my)
                    dy_e = np.where(cond_y, fp_by - fp_ay, 1.0)
                    slope_x = fp_ax + np.where(cond_y, fp_ex * (my - fp_ay) / dy_e, 0.0)
                    odd = ((cond_y & (mx < slope_x)).sum(axis=1) % 2) == 1
                    keep_fp = on_edge | odd
                    if needs_exact.any():
                        for k_ex in np.flatnonzero(needs_exact):
                            keep_fp[k_ex] = segment_in_floor(origin, (float(px_k[k_ex]), float(py_k[k_ex])), fp)
                    if not keep_fp.any():
                        return None
                    idx = idx[keep_fp]
                    ok_fa = ok_fa[keep_fp]
                    if use_dual:
                        ok_ha = ok_ha[keep_fp]

                if cam_obs:
                    px_k = px_arr[idx]
                    py_k = py_arr[idx]
                    smin_x = np.minimum(cx_cam, px_k)
                    smax_x = np.maximum(cx_cam, px_k)
                    smin_y = np.minimum(cy_cam, py_k)
                    smax_y = np.maximum(cy_cam, py_k)
                    for ocx, ocy, ohw, ohh, oca, osa, oelev, omin_x, omax_x, omin_y, omax_y, opoly in cam_obs:
                        hit = (smax_x >= omin_x) & (smin_x <= omax_x) & (smax_y >= omin_y) & (smin_y <= omax_y)
                        if not hit.any():
                            continue
                        sub = np.flatnonzero(hit)
                        if opoly is not None:
                            hit_poly_sub = []
                            tm_list = []
                            tx_list = []
                            for si in sub:
                                tr = _segment_poly_t_range(cx_cam, cy_cam, float(px_k[si]), float(py_k[si]), opoly)
                                if tr is not None:
                                    hit_poly_sub.append(int(si))
                                    tm_list.append(tr[0])
                                    tx_list.append(tr[1])
                            if not hit_poly_sub:
                                continue
                            sub_v = np.asarray(hit_poly_sub, dtype=np.intp)
                            tm_v = np.asarray(tm_list, dtype=np.float64)
                            tx_v = np.asarray(tx_list, dtype=np.float64)
                            if ok_fa[sub_v].any():
                                hf0 = ch + dz * tm_v
                                hf1 = ch + dz * tx_v
                                ok_fa[sub_v] &= np.minimum(hf0, hf1) > oelev + 1e-9
                            if use_dual and ok_ha[sub_v].any():
                                hh0 = ch + dz_h * tm_v
                                hh1 = ch + dz_h * tx_v
                                ok_ha[sub_v] &= np.minimum(hh0, hh1) > oelev + 1e-9
                            if not ok_fa.any() and (not use_dual or not ok_ha.any()):
                                return None
                            continue
                        odx0, ody0 = cx_cam - ocx, cy_cam - ocy
                        x0 = odx0 * oca - ody0 * osa
                        y0 = odx0 * osa + ody0 * oca
                        odx1 = px_k[sub] - ocx
                        ody1 = py_k[sub] - ocy
                        x1 = odx1 * oca - ody1 * osa
                        y1 = odx1 * osa + ody1 * oca
                        ddx = x1 - x0
                        ddy = y1 - y0
                        t_min = np.zeros(sub.size, dtype=np.float64)
                        t_max = np.ones(sub.size, dtype=np.float64)
                        valid = np.ones(sub.size, dtype=bool)
                        px_par = np.abs(ddx) < 1e-12
                        if px_par.any():
                            valid &= (~px_par) | ((x0 >= -ohw) & (x0 <= ohw))
                        px_npar = ~px_par
                        if px_npar.any():
                            inv_x = np.where(px_npar, 1.0 / np.where(px_npar, ddx, 1.0), 0.0)
                            n_x = (-ohw - x0) * inv_x
                            f_x = (ohw - x0) * inv_x
                            lo_x = np.minimum(n_x, f_x)
                            hi_x = np.maximum(n_x, f_x)
                            t_min = np.where(px_npar & (lo_x > t_min), lo_x, t_min)
                            t_max = np.where(px_npar & (hi_x < t_max), hi_x, t_max)
                            valid &= (~px_npar) | (t_min <= t_max)
                        py_par = np.abs(ddy) < 1e-12
                        if py_par.any():
                            valid &= (~py_par) | ((y0 >= -ohh) & (y0 <= ohh))
                        py_npar = ~py_par
                        if py_npar.any():
                            inv_y = np.where(py_npar, 1.0 / np.where(py_npar, ddy, 1.0), 0.0)
                            n_y = (-ohh - y0) * inv_y
                            f_y = (ohh - y0) * inv_y
                            lo_y = np.minimum(n_y, f_y)
                            hi_y = np.maximum(n_y, f_y)
                            t_min = np.where(py_npar & (lo_y > t_min), lo_y, t_min)
                            t_max = np.where(py_npar & (hi_y < t_max), hi_y, t_max)
                            valid &= (~py_npar) | (t_min <= t_max)
                        if not valid.any():
                            continue
                        sub_v = sub[valid]
                        tm_v = t_min[valid]
                        tx_v = t_max[valid]
                        if ok_fa[sub_v].any():
                            hf0 = ch + dz * tm_v
                            hf1 = ch + dz * tx_v
                            ok_fa[sub_v] &= np.minimum(hf0, hf1) > oelev + 1e-9
                        if use_dual and ok_ha[sub_v].any():
                            hh0 = ch + dz_h * tm_v
                            hh1 = ch + dz_h * tx_v
                            ok_ha[sub_v] &= np.minimum(hh0, hh1) > oelev + 1e-9
                        if not ok_fa.any() and (not use_dual or not ok_ha.any()):
                            return None

                if not use_dual:
                    if not ok_fa.any():
                        return None
                    nz_idx = idx[ok_fa]
                    ppms = scale / np.sqrt(dist_sq[nz_idx])
                    factors = np.where(ppms >= ID_PPM, 1.0, np.where(ppms >= REC_PPM, 0.75, np.where(ppms >= OBS_PPM, 0.4, np.where(ppms >= DET_PPM, 0.2, 0.0))))
                    ties = np.minimum(ppms, ID_PPM)
                    nz = tuple(zip(nz_idx.tolist(), ppms.tolist(), factors.tolist(), ties.tolist()))
                    return (camera, None, nz, None)
                keep_final = ok_fa | ok_ha
                if not ok_fa.any():
                    return None
                idx_f = idx[keep_final]
                fa_f = ok_fa[keep_final]
                ha_f = ok_ha[keep_final]
                f_ppms = np.where(fa_f, scale / np.sqrt(dist_sq[idx_f]), 0.0)
                h_ppms = np.where(ha_f, scale / np.sqrt(dist_h_sq[idx_f]), 0.0)
                nz_sub = f_ppms > 0.0
                f_nz = f_ppms[nz_sub]
                f_factors = np.where(f_nz >= ID_PPM, 1.0, np.where(f_nz >= REC_PPM, 0.75, np.where(f_nz >= OBS_PPM, 0.4, np.where(f_nz >= DET_PPM, 0.2, 0.0))))
                f_ties = np.minimum(f_nz, ID_PPM)
                nz = tuple(zip(idx_f[nz_sub].tolist(), f_nz.tolist(), f_factors.tolist(), f_ties.tolist()))
                nz_dual = tuple(zip(idx_f.tolist(), f_ppms.tolist(), h_ppms.tolist()))
                return (camera, None, nz, nz_dual)

            ppm_list = [0.0] * count
            hand_list = [0.0] * count if use_dual else None
            for j, (px, py) in enumerate(pts_xy):
                dx = px - cx_cam
                dy = py - cy_cam
                d_xy2 = dx * dx + dy * dy
                dist_sq = d_xy2 + dz_sq
                dist_h_sq = d_xy2 + dz_h_sq
                ok_f = 0.0009 <= dist_sq <= rng_sq
                ok_h = use_dual and 0.0009 <= dist_h_sq <= rng_sq
                if not ok_f and not ok_h:
                    continue
                along = dx * cp + dy * sp
                right = -dx * sp + dy * cp
                if ok_f:
                    forward = along * ct - dz * st
                    up = along * st + dz * ct
                    ok_f = forward > 0.0 and abs(right) <= forward * tan_h + 1e-9 and abs(up) <= forward * tan_v + 1e-9
                if ok_h:
                    forward_h = along * ct - dz_h * st
                    up_h = along * st + dz_h * ct
                    ok_h = forward_h > 0.0 and abs(right) <= forward_h * tan_h + 1e-9 and abs(up_h) <= forward_h * tan_v + 1e-9
                if not ok_f and not ok_h:
                    continue
                if fp_edges is not None and not _seg_in_concave_floor(cx_cam, cy_cam, px, py):
                    continue
                smin_x, smax_x = (cx_cam, px) if cx_cam < px else (px, cx_cam)
                smin_y, smax_y = (cy_cam, py) if cy_cam < py else (py, cy_cam)
                for ocx, ocy, ohw, ohh, oca, osa, oelev, omin_x, omax_x, omin_y, omax_y, opoly in cam_obs:
                    if smax_x < omin_x or smin_x > omax_x or smax_y < omin_y or smin_y > omax_y:
                        continue
                    if opoly is not None:
                        tr = _segment_poly_t_range(cx_cam, cy_cam, px, py, opoly)
                        if tr is None:
                            continue
                        t_min, t_max = tr
                        if ok_f:
                            hf0, hf1 = ch + dz * t_min, ch + dz * t_max
                            if (hf0 if hf0 < hf1 else hf1) <= oelev + 1e-9:
                                ok_f = False
                        if ok_h:
                            hh0, hh1 = ch + dz_h * t_min, ch + dz_h * t_max
                            if (hh0 if hh0 < hh1 else hh1) <= oelev + 1e-9:
                                ok_h = False
                        if not ok_f and not ok_h:
                            break
                        continue
                    odx0, ody0 = cx_cam - ocx, cy_cam - ocy
                    odx1, ody1 = px - ocx, py - ocy
                    x0 = odx0 * oca - ody0 * osa
                    y0 = odx0 * osa + ody0 * oca
                    x1 = odx1 * oca - ody1 * osa
                    y1 = odx1 * osa + ody1 * oca
                    t_min, t_max = 0.0, 1.0
                    ddx, ddy = x1 - x0, y1 - y0
                    if abs(ddx) < 1e-12:
                        if x0 < -ohw or x0 > ohw:
                            continue
                    else:
                        n = (-ohw - x0) / ddx
                        f = (ohw - x0) / ddx
                        if n > f:
                            n, f = f, n
                        if n > t_min:
                            t_min = n
                        if f < t_max:
                            t_max = f
                        if t_min > t_max:
                            continue
                    if abs(ddy) < 1e-12:
                        if y0 < -ohh or y0 > ohh:
                            continue
                    else:
                        n = (-ohh - y0) / ddy
                        f = (ohh - y0) / ddy
                        if n > f:
                            n, f = f, n
                        if n > t_min:
                            t_min = n
                        if f < t_max:
                            t_max = f
                        if t_min > t_max:
                            continue
                    if ok_f:
                        hf0, hf1 = ch + dz * t_min, ch + dz * t_max
                        if (hf0 if hf0 < hf1 else hf1) <= oelev + 1e-9:
                            ok_f = False
                    if ok_h:
                        hh0, hh1 = ch + dz_h * t_min, ch + dz_h * t_max
                        if (hh0 if hh0 < hh1 else hh1) <= oelev + 1e-9:
                            ok_h = False
                    if not ok_f and not ok_h:
                        break
                if ok_f:
                    ppm_list[j] = scale / math.sqrt(dist_sq)
                if ok_h:
                    hand_list[j] = scale / math.sqrt(dist_h_sq)
            ppm = array('f', ppm_list)
            if not any(ppm):
                return None
            if not use_dual:
                nz = tuple((j, p, dori_factor(p), p if p < ID_PPM else ID_PPM) for j, p in enumerate(ppm) if p > 0.0)
                return (camera, ppm, nz, None)
            nz = tuple((j, p, dori_factor(p), p if p < ID_PPM else ID_PPM) for j, p in enumerate(ppm) if p > 0.0)
            nz_dual = tuple((j, ppm_list[j], hand_list[j]) for j in range(count) if ppm_list[j] > 0.0 or hand_list[j] > 0.0)
            return (camera, ppm, nz, nz_dual)

        cache = {}
        candidate_groups = []
        for group in groups:
            if id(group) not in cache:
                candidates = []
                for camera in group:
                    item = _raycast_candidate(camera)
                    if item is not None:
                        candidates.append(item)
                cache[id(group)] = candidates
            candidate_groups.append(cache[id(group)])

        def pose(camera):
            return (camera.get("mount", "wall"), camera["x"], camera["y"], camera["pan"], camera.get("tilt", 20), camera["height"])

        selected = []

        def merge_state(except_index=-1):
            face = [0.0] * count
            hand = [0.0] * count if use_dual else None
            for i, (candidate, _) in enumerate(selected):
                if i != except_index:
                    if not use_dual:
                        for j, p, _, _ in candidate[2]:
                            if p > face[j]:
                                face[j] = p
                    else:
                        for j, fp, hp in candidate[3]:
                            if fp > face[j]:
                                face[j] = fp
                            if hp > hand[j]:
                                hand[j] = hp
            if not use_dual:
                return face, face, None, [dori_factor(p) for p in face]
            factors = [_cell_factor(j, face[j], hand[j]) for j in range(count)]
            return face, face, hand, factors

        def base_kpi_stats(base_face, base_hand):
            red_ok = sum(1 for rm, p in zip(red_mask, base_face) if rm and p >= ID_PPM)
            yel_ok = sum(1 for ym, p in zip(yel_mask, base_face) if ym and p >= REC_PPM)
            hand_ok = 0
            head_only_pri = 0
            if use_dual:
                for hm, fp, hp in zip(hand_mask, base_face, base_hand):
                    if hm:
                        if hp >= hand_min_ppm:
                            hand_ok += 1
                        if fp >= hand_detect_ppm and hp < hand_detect_ppm:
                            head_only_pri += 1
            red_pct = (100.0 * red_ok / red_n) if red_n else 100.0
            yel_pct = (100.0 * yel_ok / yel_n) if yel_n else 100.0
            hand_pct = (100.0 * hand_ok / hand_n) if (use_dual and hand_n) else 100.0
            ho_pct = (100.0 * head_only_pri / hand_n) if (use_dual and hand_n) else 0.0
            hinge = total_w * 0.01 * (
                lambda_red * max(0.0, red_target - red_pct)
                + lambda_yel * max(0.0, yellow_target - yel_pct)
                + ((lambda_hand * max(0.0, hand_target - hand_pct) + lambda_head_only * ho_pct) if use_dual else 0.0)
            )
            return red_ok, yel_ok, hand_ok, head_only_pri, red_pct, hinge

        def addition(base_face, base_hand, base_f, base_t, candidate, stage1_red=False, stats=None):
            delta_w = tie = 0.0
            add_red = add_yel = add_hand = delta_ho = 0
            if not use_dual:
                for j, new, new_f, new_t in candidate[2]:
                    old = base_face[j]
                    if new > old:
                        w = weights[j]
                        delta_w += w * (new_f - base_f[j])
                        tie += w * (new_t - base_t[j])
                        if is_kpi:
                            if red_mask[j] and old < ID_PPM <= new:
                                add_red += 1
                            if yel_mask[j] and old < REC_PPM <= new:
                                add_yel += 1
            else:
                for j, fp_cand, hp_cand in candidate[3]:
                    old_f = base_face[j]
                    old_h = base_hand[j]
                    if fp_cand <= old_f and hp_cand <= old_h:
                        continue
                    fp = fp_cand if fp_cand > old_f else old_f
                    hp = hp_cand if hp_cand > old_h else old_h
                    new_factor = _cell_factor(j, fp, hp)
                    w = weights[j]
                    if new_factor > base_f[j]:
                        delta_w += w * (new_factor - base_f[j])
                    if fp > old_f:
                        new_t = fp if fp < ID_PPM else ID_PPM
                        tie += w * (new_t - base_t[j])
                        if is_kpi:
                            if red_mask[j] and old_f < ID_PPM <= fp:
                                add_red += 1
                            if yel_mask[j] and old_f < REC_PPM <= fp:
                                add_yel += 1
                    if is_kpi and hand_mask[j]:
                        if old_h < hand_min_ppm <= hp:
                            add_hand += 1
                        if lambda_head_only > 0.0:
                            was_ho = 1 if (old_f >= hand_detect_ppm and old_h < hand_detect_ppm) else 0
                            is_ho = 1 if (fp >= hand_detect_ppm and hp < hand_detect_ppm) else 0
                            delta_ho += is_ho - was_ho
            if not is_kpi or stats is None:
                return delta_w, tie
            if stage1_red:
                return add_red * (total_w / max(1, red_n)) + 0.1 * delta_w, tie
            red_ok, yel_ok, hand_ok, head_only_pri, _, base_hinge = stats
            new_red_pct = (100.0 * (red_ok + add_red) / red_n) if red_n else 100.0
            new_yel_pct = (100.0 * (yel_ok + add_yel) / yel_n) if yel_n else 100.0
            new_hand_pct = (100.0 * (hand_ok + add_hand) / hand_n) if (use_dual and hand_n) else 100.0
            new_ho_pct = (100.0 * max(0, head_only_pri + delta_ho) / hand_n) if (use_dual and hand_n) else 0.0
            new_hinge = total_w * 0.01 * (
                lambda_red * max(0.0, red_target - new_red_pct)
                + lambda_yel * max(0.0, yellow_target - new_yel_pct)
                + ((lambda_hand * max(0.0, hand_target - new_hand_pct) + lambda_head_only * new_ho_pct) if use_dual else 0.0)
            )
            return delta_w + (base_hinge - new_hinge), tie

        def better(score, tie, best_score, best_tie):
            return score > best_score + 1e-9 or (abs(score - best_score) <= 1e-9 and tie > best_tie + 1e-9)

        use_spread = camera_budget >= 4 and count > 0
        if use_spread:
            xs = [c[0] for c in pts_xy]
            ys = [c[1] for c in pts_xy]
            span_area = max(1.0, (max(xs) - min(xs) + 1.0) * (max(ys) - min(ys) + 1.0))
            avg_weight = total_w / count
            crowd_radius = max(1.1, min(3.6, 0.45 * math.sqrt(span_area / camera_budget)))
            hard_sep_cap = 2.2 if span_area >= 300.0 else 1.0
            hard_sep = min(hard_sep_cap, crowd_radius * 0.58)
        else:
            avg_weight = 1.0
            crowd_radius = 0.0
            hard_sep = 0.0

        def nearest_cam_dist(cam, except_index=-1):
            best_d2 = float("inf")
            cx0, cy0 = cam["x"], cam["y"]
            for idx_s, (cand_s, _) in enumerate(selected):
                if idx_s == except_index:
                    continue
                other = cand_s[0]
                dx = cx0 - other["x"]
                dy = cy0 - other["y"]
                d2 = dx * dx + dy * dy
                if d2 < best_d2:
                    best_d2 = d2
            return float("inf") if best_d2 == float("inf") else math.sqrt(best_d2)

        def adjust_for_spread(raw_score, raw_tie, cam, except_index=-1):
            if not use_spread or len(selected) <= (1 if except_index >= 0 else 0):
                return raw_score, raw_tie, False
            min_d = nearest_cam_dist(cam, except_index)
            crowded = min_d < hard_sep
            prox = ((crowd_radius - min_d) / crowd_radius) if min_d < crowd_radius else 0.0
            penalty = 0.35 * avg_weight * prox * prox if prox > 0.0 else 0.0
            dist_bonus = min(min_d, crowd_radius * 2.5) * avg_weight * 0.25
            return raw_score - penalty, raw_tie + dist_bonus, crowded

        max_red_slots = max(1, math.ceil(0.67 * camera_budget))
        for slot in range(camera_budget):
            group = candidate_groups[min(slot, len(candidate_groups) - 1)]
            _, base_face, base_hand, base_f = merge_state()
            base_t = [p if p < ID_PPM else ID_PPM for p in base_face]
            used = {pose(candidate[0]) for candidate, _ in selected}
            stats = base_kpi_stats(base_face, base_hand) if is_kpi else None
            stage1_red = bool(is_kpi and red_n > 0 and slot < max_red_slots and stats[3] < red_target)
            best_spread, best_score, best_tie = None, float("-inf"), float("-inf")
            best_fb, fb_score, fb_tie = None, float("-inf"), float("-inf")
            for candidate in group:
                if pose(candidate[0]) in used:
                    continue
                raw_score, raw_tie = addition(base_face, base_hand, base_f, base_t, candidate, stage1_red, stats)
                score, tie, crowded = adjust_for_spread(raw_score, raw_tie, candidate[0])
                if not crowded:
                    if better(score, tie, best_score, best_tie):
                        best_spread, best_score, best_tie = candidate, score, tie
                elif better(score, tie, fb_score, fb_tie):
                    best_fb, fb_score, fb_tie = candidate, score, tie
            chosen = best_spread if best_spread is not None else best_fb
            if chosen is not None:
                selected.append((chosen, slot))

        def objective(factors):
            return sum(w * f for w, f in zip(weights, factors))

        greedy_score = objective(merge_state()[3])
        iterations = 0
        swap_passes = 0 if camera_budget > 48 else (1 if camera_budget > 28 else (2 if camera_budget > 20 else 3))
        if algorithm in ("hybrid", "kpi_hybrid"):
            for _ in range(swap_passes):
                improved = False
                for index, (old, slot) in enumerate(selected):
                    _, base_face, base_hand, base_f = merge_state(index)
                    base_t = [p if p < ID_PPM else ID_PPM for p in base_face]
                    used = {pose(c[0]) for i, (c, _) in enumerate(selected) if i != index}
                    stats = base_kpi_stats(base_face, base_hand) if is_kpi else None
                    old_raw_gain, old_raw_tie = addition(base_face, base_hand, base_f, base_t, old, False, stats)
                    old_gain, old_tie, old_crowded = adjust_for_spread(old_raw_gain, old_raw_tie, old[0], index)
                    best, best_gain, best_tie, best_crowded = old, old_gain, old_tie, old_crowded
                    for candidate in candidate_groups[min(slot, len(candidate_groups) - 1)]:
                        if pose(candidate[0]) in used:
                            continue
                        raw_gain, raw_tie = addition(base_face, base_hand, base_f, base_t, candidate, False, stats)
                        gain, tie, crowded = adjust_for_spread(raw_gain, raw_tie, candidate[0], index)
                        if best_crowded and not crowded and raw_gain >= old_raw_gain - 0.15 * avg_weight:
                            best, best_gain, best_tie, best_crowded = candidate, gain, tie, False
                            continue
                        if not crowded or best_crowded:
                            if better(gain, tie, best_gain, best_tie):
                                best, best_gain, best_tie, best_crowded = candidate, gain, tie, crowded
                    if best is not old and (best_gain > old_gain + 1e-9 or (old_crowded and not best_crowded)):
                        selected[index] = (best, slot)
                        improved, iterations = True, iterations + 1
                if not improved:
                    break
        _, ppm, _, factors = merge_state()
        final_score = objective(factors)
        coverage = sum(p >= 25 for p in ppm) / count * 100 if count else 100
        return [candidate[0] for candidate, _ in selected], {
            "area_coverage_pct": round(coverage, 1),
            "target_coverage_reached": coverage / 100 >= target_coverage,
            "weighted_coverage_pct": round(final_score / total_w * 100, 1) if total_w else 100,
            "diagnostics": {"algorithm": algorithm, "greedyScore": greedy_score, "finalScore": final_score,
                            "iterations": iterations, "candidateCount": sum(len(c) for c in cache.values()),
                            "ms": (time.perf_counter() - started) * 1000},
        }
