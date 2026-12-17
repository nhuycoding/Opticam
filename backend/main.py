from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import os
import re
import threading
import time
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import cv2
import ezdxf
import fitz
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from PIL import UnidentifiedImageError
try:
    from pydantic.v1 import BaseModel, Field, ValidationError, root_validator, validator, conint
except ImportError:
    from pydantic import BaseModel, Field, ValidationError, root_validator, validator, conint

if __package__:
    from .footprint import validate_polygon, boundary_anchors, point_in_floor
    from .greedy_optimizer import OptiCamGreedy, camera_ppm, _distance_to_obstacle
    from .importers import import_blueprint_bytes, import_photos_bytes, preview_blueprint_bytes
else:
    from footprint import validate_polygon, boundary_anchors, point_in_floor
    from greedy_optimizer import OptiCamGreedy, camera_ppm, _distance_to_obstacle
    from importers import import_blueprint_bytes, import_photos_bytes, preview_blueprint_bytes


def _load_local_env() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_local_env()

app = FastAPI(title="OptiCam Backend API", version="1.0")


@app.on_event("startup")
def _warmup_importers_bg() -> None:
    def _warm():
        try:
            if __package__:
                from .importers.dl_models import _load_wall_model, _load_door_model
                from .importers.blueprint import _get_ocr
            else:
                from importers.dl_models import _load_wall_model, _load_door_model
                from importers.blueprint import _get_ocr
            _get_ocr()
            _load_wall_model()
            if os.getenv("OPTICAM_ENABLE_RTDETR_DOORS", "").strip().lower() in ("1", "true", "yes"):
                _load_door_model()
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True).start()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

DATA_DIR = Path(os.environ.get("OPTICAM_DATA_DIR", Path(__file__).parent / "storage" / "layouts"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_GRID_CELLS = 12_000
MAX_CANDIDATE_CELL_EVALUATIONS = 1_000_000
_SAVE_LOCK = threading.Lock()


class FiniteModel(BaseModel):
    @root_validator(pre=True)
    def reject_non_finite_json(cls, values):
        pending = [values]
        while pending:
            value = pending.pop()
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("numeric values must be finite")
            if isinstance(value, dict):
                pending.extend(value.values())
            elif isinstance(value, (list, tuple)):
                pending.extend(value)
        return values

    class Config:
        allow_inf_nan = False


class CameraProfile(FiniteModel):
    fov: float = Field(default=85, ge=30, le=140)
    res: float = Field(default=2560, ge=640, le=7680)
    range: float = Field(default=10, ge=1, le=30)
    height: float = Field(default=2.4, ge=1.8, le=6)
    ceilingDrop: float = Field(default=0.15, ge=0.15, le=1)
    mount: Literal["wall", "ceiling"] = "wall"
    tilt: float | None = Field(default=None, ge=0, le=90)
    vfov: float | None = Field(default=None, ge=10, le=120)
    model: str | None = "Dome IP 4MP (2560px, ống kính 2.8mm)"


class CameraData(CameraProfile):
    id: str = ""
    x: float = 0
    y: float = 0
    pan: float = 0
    target: str | None = None

    class Config:
        extra = "allow"

    @root_validator(pre=True)
    def normalize_pan(cls, values):
        values = dict(values)
        values["pan"] = values.get("pan", values.get("pan_angle", values.get("angle", 0)))
        return values

    @validator("pan")
    def wrap_pan(cls, value):
        return value % 360


class Obstacle(FiniteModel):
    id: str = ""
    type: Literal["shelf", "pos", "entrance"] = "shelf"
    x: float
    y: float
    w: float = Field(default=1, gt=0)
    h: float = Field(default=1, gt=0)
    elev: float = Field(default=1.8, ge=0, le=20)
    angle: float = 0
    riskCategory: Literal["high", "standard", "bulky", "custom"] | None = None
    riskWmax: float | None = Field(default=None, ge=1, le=5)
    riskR0: float | None = Field(default=None, ge=0)
    riskR: float | None = Field(default=None, gt=0)

    class Config:
        extra = "allow"

    @root_validator
    def validate_risk_profile(cls, values: dict[str, Any]) -> dict[str, Any]:
        obstacle_type = values.get("type", "shelf")
        default_radius = 2.0 if obstacle_type == "shelf" else 2.5
        r0 = values.get("riskR0")
        radius = values.get("riskR")
        if (radius if radius is not None else default_radius) <= (r0 if r0 is not None else 1.0):
            raise ValueError("riskR must be greater than riskR0")
        return values


class RiskStroke(FiniteModel):
    x: float
    y: float
    radius: float = Field(gt=0)
    weight: float = Field(ge=1, le=5)


class OptimizationSettings(FiniteModel):
    algorithm: Literal["greedy", "hybrid", "kpi_hybrid"] = "kpi_hybrid"
    mounts: Literal["wall", "mixed", "ceiling"] = "mixed"
    dualHeight: bool = False
    handTarget: float | None = Field(default=None, ge=0, le=100)


class RoomZone(FiniteModel):
    id: str = ""
    name: str = "Room"
    kind: Literal[
        "retail",
        "cashier",
        "lobby",
        "corridor",
        "storage",
        "backroom",
        "office",
        "restroom",
        "changing_room",
        "other",
    ] = "retail"
    polygon: list[tuple[float, float]] = Field(min_items=3, max_items=64)
    monitor: bool = True
    areaM2: float | None = Field(default=None, gt=0)
    riskWeight: float | None = Field(default=None, ge=0, le=5)
    doriTarget: Literal["identify", "recognize", "observe", "detect", "none"] | None = None


class WallWindow(FiniteModel):
    id: str = Field(default="WIN-1", min_length=1, max_length=64)
    x1: float = Field(ge=0, le=150)
    y1: float = Field(ge=0, le=150)
    x2: float = Field(ge=0, le=150)
    y2: float = Field(ge=0, le=150)
    sillM: float = Field(default=0.6, ge=0, le=5)
    heightM: float = Field(default=1.85, ge=0.2, le=5.8)
    label: str | None = Field(default=None, max_length=64)


class LayoutData(FiniteModel):
    version: str = "1.0"
    name: str = "Layout"
    widthM: float = Field(gt=0, le=150)
    heightM: float = Field(gt=0, le=150)
    gridM: float = Field(default=0.5, ge=0.1, le=2)
    floorPolygon: list[tuple[float, float]] | None = Field(default=None, min_items=3, max_items=64)
    rooms: list[RoomZone] | None = Field(default=None, max_items=64)
    windows: list[WallWindow] | None = Field(default=None, max_items=64)
    targetHeight: float = Field(default=1.6, ge=0.5, le=2)
    ceilingHeight: float = Field(default=3.2, ge=2.4, le=6)
    optimization: OptimizationSettings = Field(default_factory=OptimizationSettings)
    obstacles: list[Obstacle] = Field(default_factory=list, max_items=1000)
    risk: dict[str, float] = Field(default_factory=dict)
    riskStrokes: list[RiskStroke] = Field(default_factory=list, max_items=50000)
    cameras: list[dict[str, Any]] = Field(default_factory=list)

    class Config:
        extra = "allow"

    @validator("cameras", each_item=True)
    def validate_camera(cls, camera):
        return CameraData.parse_obj(camera).dict(exclude_none=True)

    @validator("risk")
    def validate_risk(cls, risk):
        if any(not math.isfinite(value) or not 1 <= value <= 5 for value in risk.values()):
            raise ValueError("risk weights must be finite and between 1 and 5")
        return risk

    @root_validator
    def validate_grid_size(cls, values: dict[str, Any]) -> dict[str, Any]:
        width, height, grid = values.get("widthM"), values.get("heightM"), values.get("gridM")
        if width is None or height is None or grid is None:
            return values
        if width < 3 or height < 3:
            raise ValueError("room dimensions must be at least 3 meters")
        if math.ceil(width / grid) * math.ceil(height / grid) > MAX_GRID_CELLS:
            raise ValueError(f"layout cannot exceed {MAX_GRID_CELLS} grid cells")
        polygon = values.get("floorPolygon")
        validate_polygon(polygon, width, height)
        for index, camera in enumerate(values.get("cameras", [])):
            camera["id"] = camera["id"] or f"CAM-{index + 1:02}"
            ceiling = values.get("ceilingHeight", 3.2)
            if camera.get("mount") == "ceiling":
                camera["ceilingDrop"] = min(camera.get("ceilingDrop", 0.15), ceiling - 1.8)
                camera["height"] = ceiling - camera["ceilingDrop"]
            else:
                camera["height"] = min(camera["height"], ceiling - 0.3)
            if camera.get("mount") == "ceiling":
                polygon_outline = polygon or [(0, 0), (width, 0), (width, height), (0, height)]
                if not all(point_in_floor((camera["x"] + dx, camera["y"] + dy), polygon_outline) for dx, dy in [(0,0),(.12,0),(-.12,0),(0,.12),(0,-.12)]):
                    raise ValueError("ceiling camera needs clearance inside the room")
                if any(o.type != "entrance" and o.elev >= camera["height"] - .08 and _distance_to_obstacle((camera["x"], camera["y"]), o) < .12 for o in values.get("obstacles", [])):
                    raise ValueError("ceiling camera intersects a tall fixture")
            if not 0 <= camera["x"] <= width or not 0 <= camera["y"] <= height or (polygon and not point_in_floor((camera["x"], camera["y"]), polygon)):
                raise ValueError("camera coordinates must be inside the room")
        ids = [camera["id"] for camera in values.get("cameras", []) if camera["id"]]
        if len(ids) != len(set(ids)):
            raise ValueError("camera IDs must be unique")
        return values


class GridData(FiniteModel):
    rows: conint(strict=True, gt=0)
    cols: conint(strict=True, gt=0)
    cellSizeM: float = Field(gt=0)


class OptimizeRequest(FiniteModel):
    cameraBudgetK: conint(strict=True, ge=1) = 3
    cameraProfiles: list[CameraProfile] = Field(default_factory=list)
    layout: LayoutData
    grid: GridData
    riskMatrix: list[list[float]]
    blockedMatrix: list[list[conint(strict=True, ge=0, le=1)]]

    @root_validator
    def validate_matrices(cls, values: dict[str, Any]) -> dict[str, Any]:
        grid, layout = values.get("grid"), values.get("layout")
        risk_matrix, blocked_matrix = values.get("riskMatrix"), values.get("blockedMatrix")
        if grid is None or layout is None or risk_matrix is None or blocked_matrix is None:
            return values
        rows, cols = grid.rows, grid.cols
        if rows * cols > MAX_GRID_CELLS:
            raise ValueError(f"grid cannot exceed {MAX_GRID_CELLS} cells")
        if abs(grid.cellSizeM - layout.gridM) > 1e-6:
            raise ValueError("grid cellSizeM must match layout gridM")
        if rows != math.floor(layout.heightM / grid.cellSizeM + 0.5) or cols != math.floor(layout.widthM / grid.cellSizeM + 0.5):
            raise ValueError("grid dimensions must match layout dimensions")
        if len(risk_matrix) != rows or any(len(row) != cols for row in risk_matrix):
            raise ValueError("riskMatrix dimensions must match grid")
        if len(blocked_matrix) != rows or any(len(row) != cols for row in blocked_matrix):
            raise ValueError("blockedMatrix dimensions must match grid")
        if any(not 1 <= value <= 5 for row in risk_matrix for value in row):
            raise ValueError("riskMatrix values must be between 1 and 5")
        if any(value not in (0, 1) for row in blocked_matrix for value in row):
            raise ValueError("blockedMatrix values must be 0 or 1")
        return values


class ProjectExportRequest(FiniteModel):
    layout: LayoutData
    score: dict[str, Any] = Field(default_factory=dict)


def _point_on_window(x: float, y: float, windows: list[Any] | None, margin: float = 0.15) -> bool:
    if not windows:
        return False
    for win in windows:
        wx1 = float(win.x1 if hasattr(win, "x1") else win.get("x1", 0.0))
        wy1 = float(win.y1 if hasattr(win, "y1") else win.get("y1", 0.0))
        wx2 = float(win.x2 if hasattr(win, "x2") else win.get("x2", 0.0))
        wy2 = float(win.y2 if hasattr(win, "y2") else win.get("y2", 0.0))
        dx, dy = wx2 - wx1, wy2 - wy1
        seg_len = math.hypot(dx, dy)
        if seg_len < 0.2:
            continue
        t = ((x - wx1) * dx + (y - wy1) * dy) / (seg_len * seg_len)
        pad_t = margin / seg_len
        if -pad_t <= t <= 1.0 + pad_t:
            px, py = wx1 + max(0.0, min(1.0, t)) * dx, wy1 + max(0.0, min(1.0, t)) * dy
            if math.hypot(x - px, y - py) <= 0.25:
                return True
    return False


def _wall_anchors(width: float, height: float, step: float, floor_polygon=None, windows=None) -> list[tuple[float, float]]:
    if floor_polygon:
        pts = boundary_anchors(floor_polygon, step)
        return [p for p in pts if not _point_on_window(p[0], p[1], windows)] if windows else pts
    points = {}
    def add(x, y):
        x, y = round(x, 2), round(y, 2)
        if not _point_on_window(x, y, windows):
            points[(x, y)] = (x, y)
    for i in range(math.floor(width / step) + 1):
        add(i * step, 0)
        add(i * step, height)
    for j in range(math.floor(height / step) + 1):
        add(0, j * step)
        add(width, j * step)
    add(width, 0)
    add(width, height)
    add(0, height)
    return list(points.values())


def _snap_to_floor_edge(x: float, y: float, width: float, height: float, floor_polygon=None) -> tuple[float, float]:
    if not floor_polygon or len(floor_polygon) < 3:
        return round(max(0.0, min(width, x)), 2), round(max(0.0, min(height, y)), 2)
    best_x, best_y, best_d2 = x, y, float("inf")
    n = len(floor_polygon)
    for i in range(n):
        ax, ay = floor_polygon[i]
        bx, by = floor_polygon[(i + 1) % n]
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy
        t = 0.0 if l2 <= 1e-12 else max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / l2))
        px, py = ax + vx * t, ay + vy * t
        d2 = (x - px) ** 2 + (y - py) ** 2
        if d2 < best_d2:
            best_d2, best_x, best_y = d2, px, py
    return round(best_x, 2), round(best_y, 2)


def _aisle_anchor_points(layout) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    shelves = [o for o in layout.obstacles if o.type == "shelf" and o.elev >= 1.2]
    if len(shelves) < 2:
        return [], []
    boxes = []
    for o in shelves:
        rp = math.radians(o.angle)
        c, s = abs(math.cos(rp)), abs(math.sin(rp))
        cx, cy = o.x + o.w / 2.0, o.y + o.h / 2.0
        ex, ey = (o.w / 2.0) * c + (o.h / 2.0) * s, (o.w / 2.0) * s + (o.h / 2.0) * c
        boxes.append((cx - ex, cx + ex, cy - ey, cy + ey))
    xs, ys = set(), set()
    wall_pts, ceil_pts = [], []
    fp = layout.floorPolygon
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            ax0, ax1, ay0, ay1 = boxes[i]
            bx0, bx1, by0, by1 = boxes[j]
            ov_y = min(ay1, by1) - max(ay0, by0)
            gap_x = max(ax0, bx0) - min(ax1, bx1)
            if ov_y >= 0.8 and 0.6 <= gap_x <= 2.4:
                mx = round((min(ax1, bx1) + gap_x * 0.5) * 4) / 4
                if mx not in xs:
                    xs.add(mx)
                    ylo, yhi = max(0.5, min(ay0, by0)), min(layout.heightM - 0.5, max(ay1, by1))
                    wall_pts.append(_snap_to_floor_edge(mx, 0.0, layout.widthM, layout.heightM, fp))
                    wall_pts.append(_snap_to_floor_edge(mx, layout.heightM, layout.widthM, layout.heightM, fp))
                    for frac in (0.15, 0.5, 0.85):
                        cy = round((ylo + (yhi - ylo) * frac) * 4) / 4
                        if not fp or point_in_floor((mx, cy), fp):
                            ceil_pts.append((mx, cy))
            ov_x = min(ax1, bx1) - max(ax0, bx0)
            gap_y = max(ay0, by0) - min(ay1, by1)
            if ov_x >= 0.8 and 0.6 <= gap_y <= 2.4:
                my = round((min(ay1, by1) + gap_y * 0.5) * 4) / 4
                if my not in ys:
                    ys.add(my)
                    xlo, xhi = max(0.5, min(ax0, bx0)), min(layout.widthM - 0.5, max(ax1, bx1))
                    wall_pts.append(_snap_to_floor_edge(0.0, my, layout.widthM, layout.heightM, fp))
                    wall_pts.append(_snap_to_floor_edge(layout.widthM, my, layout.widthM, layout.heightM, fp))
                    for frac in (0.15, 0.5, 0.85):
                        cx = round((xlo + (xhi - xlo) * frac) * 4) / 4
                        if not fp or point_in_floor((cx, my), fp):
                            ceil_pts.append((cx, my))
    return wall_pts, ceil_pts


def _camera_configurations(layout, profile, spacing, pan_step=30, tilt_cap=99, target_k=0, bounds=None):
    configurations = []
    seen_anchor = set()
    mode = layout.optimization.mounts
    wall_tilt = profile.get("tilt", 20)
    wall_tilts = list(dict.fromkeys([wall_tilt, max(0, wall_tilt - 15), min(90, wall_tilt + 15)]))[:tilt_cap]
    ceiling_tilts = list(dict.fromkeys([35, 55, 75, 90] + ([profile["tilt"]] if "tilt" in profile else [])))[:tilt_cap]
    aisle_wall, aisle_ceil = _aisle_anchor_points(layout) if layout.optimization.dualHeight else ([], [])
    def add(x, y, mount, tilts):
        if bounds is not None and (x < bounds[0] or x > bounds[1] or y < bounds[2] or y > bounds[3]):
            return
        akey = f"{mount}:{x:.2f},{y:.2f}"
        if akey in seen_anchor:
            return
        seen_anchor.add(akey)
        if layout.rooms and any((not rm.monitor) and point_in_floor((x, y), rm.polygon) for rm in layout.rooms):
            return
        drop = min(profile.get("ceilingDrop", 0.15), layout.ceilingHeight - 1.8)
        height = layout.ceilingHeight - drop if mount == "ceiling" else min(profile["height"], layout.ceilingHeight - 0.3)
        if any(o.type != "entrance" and o.elev >= height - 0.08 and _distance_to_obstacle((x, y), o) < 0.12 for o in layout.obstacles):
            return
        if mount == "ceiling":
            polygon = layout.floorPolygon or [(0, 0), (layout.widthM, 0), (layout.widthM, layout.heightM), (0, layout.heightM)]
            if not all(point_in_floor((x + dx, y + dy), polygon) for dx, dy in [(0,0),(.12,0),(-.12,0),(0,.12),(0,-.12)]):
                return
            if layout.widthM * layout.heightM >= 300.0 and target_k <= 45 and any(o.type != "entrance" and o.elev >= 1.5 and _distance_to_obstacle((x, y), o) < 0.25 for o in layout.obstacles):
                return
        phase = ((round(x + y) & 1) * (pan_step / 2.0)) if pan_step >= 60 else 0.0
        for tilt in tilts:
            for pan in range(0, 360, pan_step):
                configurations.append({**profile, "x": x, "y": y, "pan": float((pan + phase) % 360), "tilt": tilt, "mount": mount, "height": height, **({"ceilingDrop": drop} if mount == "ceiling" else {})})
    if mode != "ceiling":
        for x, y in _wall_anchors(layout.widthM, layout.heightM, spacing, layout.floorPolygon, layout.windows):
            add(x, y, "wall", wall_tilts)
        for x, y in aisle_wall:
            add(x, y, "wall", wall_tilts)
    if mode != "wall":
        nx, ny = max(1, math.ceil(layout.widthM / max(1, spacing))), max(1, math.ceil(layout.heightM / max(1, spacing)))
        for ix in range(nx):
            for iy in range(ny):
                x, y = layout.widthM * (ix + 0.5) / nx, layout.heightM * (iy + 0.5) / ny
                if not layout.floorPolygon or point_in_floor((x, y), layout.floorPolygon):
                    add(x, y, "ceiling", ceiling_tilts)
        for x, y in aisle_ceil:
            add(x, y, "ceiling", ceiling_tilts)
    return configurations


def optimize_layout(request: OptimizeRequest) -> dict[str, Any]:
    started = time.perf_counter()
    layout = request.layout
    grid = request.grid.cellSizeM
    profiles = [
        (request.cameraProfiles[index] if index < len(request.cameraProfiles) else CameraProfile())
        .dict(exclude_none=True)
        for index in range(request.cameraBudgetK)
    ]
    optimizer = OptiCamGreedy(
        layout.widthM, layout.heightM, layout.obstacles, layout.targetHeight,
        layout.riskStrokes, layout.risk, layout.floorPolygon, layout.rooms or ()
    )
    raw_cells = optimizer.generate_grid(grid, request.riskMatrix, request.blockedMatrix)

    def _coarsen_cells(cell_list: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
        if grid >= 0.5 or len(cell_list) <= 1200:
            return cell_list
        stride = max(2, math.ceil(math.sqrt(len(cell_list) / 900.0)))
        step_m = grid * stride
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

    def _build_groups_for(
        target_cells: list[tuple[float, float, float]],
        target_profiles: list[dict[str, Any]],
        target_k: int,
        bounds: tuple[float, float, float, float] | None = None,
    ) -> list[list[dict[str, Any]]]:
        nonlocal anchor_step
        profile_cache: dict[str, list[dict[str, Any]]] = {}
        raw_specs = [{k: v for k, v in p.items() if k != "mount"} for p in target_profiles]
        raw_unique = len({json.dumps(s, sort_keys=True) for s in raw_specs}) or 1

        def _bucket_key_spec(s: dict[str, Any]) -> dict[str, Any]:
            if raw_unique <= 3:
                return s
            b = {k: v for k, v in s.items() if k not in ("tilt", "height", "model")}
            if "fov" in b:
                b["fov"] = round(b["fov"] / 30) * 30
            if "range" in b:
                b["range"] = round(b["range"] / 5) * 5
            return b

        bucket_specs = [_bucket_key_spec(s) for s in raw_specs]
        unique = len({json.dumps(s, sort_keys=True) for s in bucket_specs}) or 1
        min_per_pool = min(2000, max(240, target_k * 5)) if target_k >= 4 else 1
        max_cells_budget = 2_400_000 if target_k >= 4 else 1_500_000
        cap = max(min_per_pool, min(math.floor(12_000 / unique), math.floor(max_cells_budget / unique / max(1, len(target_cells)))))
        area = max(1.0, layout.widthM * layout.heightM)
        min_anchors = math.ceil(target_k * 1.35) if target_k >= 4 else 0

        groups: list[list[dict[str, Any]]] = []
        for idx, bspec in enumerate(bucket_specs):
            key = json.dumps(bspec, sort_keys=True)
            if key not in profile_cache:
                spec = raw_specs[idx] if raw_unique <= 3 else {**raw_specs[idx], **bspec}
                step = max(grid, 0.5)
                anchor_max_step = max(step, math.sqrt(area / min_anchors)) if min_anchors > 0 else step
                spatial_max = max(step, min(4.0, math.sqrt(area / 16.0)), anchor_max_step)
                grid_max_step = max(spatial_max, math.sqrt(area / max(8.0, target_k * 1.25))) if target_k >= 4 else max(layout.widthM, layout.heightM) * 2
                candidates = _camera_configurations(layout, spec, step, target_k=target_k, bounds=bounds) if target_cells else []
                if len(candidates) > cap:
                    while len(candidates) > cap and step < spatial_max:
                        step = min(spatial_max, step * 2)
                        candidates = _camera_configurations(layout, spec, step, target_k=target_k, bounds=bounds)
                    cur_a_step, cur_t_cap = 30, 99
                    for a_step, t_cap in ((45, 2), (60, 2), (90, 1)):
                        if len(candidates) <= cap:
                            break
                        cur_a_step, cur_t_cap = a_step, t_cap
                        candidates = _camera_configurations(layout, spec, step, a_step, t_cap, target_k=target_k, bounds=bounds)
                    while len(candidates) > cap and step < grid_max_step:
                        step = min(grid_max_step, step * 1.25)
                        candidates = _camera_configurations(layout, spec, step, cur_a_step, cur_t_cap, target_k=target_k, bounds=bounds)
                if len(candidates) > cap:
                    candidates = [candidates[math.floor(i * len(candidates) / cap)] for i in range(cap)]
                anchor_step = max(anchor_step, step)
                profile_cache[key] = candidates
            groups.append(profile_cache[key])
        return groups

    budget_k = request.cameraBudgetK
    budget_k = request.cameraBudgetK
    anchor_step = max(grid, 0.5)
    coverage: dict[str, Any] = {"weighted_coverage_pct": 0.0, "area_coverage_pct": 0.0, "target_coverage_reached": False}
    if budget_k >= 16 and (len(raw_cells) > 2500 or layout.widthM * layout.heightM >= 600.0):
        min_x = min(c[0] for c in raw_cells)
        max_x = max(c[0] for c in raw_cells)
        min_y = min(c[1] for c in raw_cells)
        max_y = max(c[1] for c in raw_cells)
        sx = 3 if layout.widthM >= layout.heightM and budget_k >= 48 else 2
        sy = 2
        dx = max(1e-6, max_x - min_x)
        dy = max(1e-6, max_y - min_y)
        sectors: list[dict[str, Any]] = [
            {
                "cells": [],
                "weight_sum": 0.0,
                "bounds": (
                    min_x + (ix / sx) * dx + (0.55 if ix > 0 else 0.0),
                    min_x + ((ix + 1) / sx) * dx - (0.55 if ix < sx - 1 else 0.0),
                    min_y + (iy / sy) * dy + (0.55 if iy > 0 else 0.0),
                    min_y + ((iy + 1) / sy) * dy - (0.55 if iy < sy - 1 else 0.0),
                ),
            }
            for iy in range(sy)
            for ix in range(sx)
        ]
        for cell in raw_cells:
            ix = min(sx - 1, max(0, math.floor(((cell[0] - min_x) / dx) * sx)))
            iy = min(sy - 1, max(0, math.floor(((cell[1] - min_y) / dy) * sy)))
            sec = sectors[iy * sx + ix]
            sec["cells"].append(cell)
            sec["weight_sum"] += cell[2]
        active_secs = [s for s in sectors if s["cells"]]
        total_w = sum(s["weight_sum"] for s in active_secs) or 1.0
        counts = [1 if budget_k >= len(active_secs) else 0 for _ in active_secs]
        rem_budget = max(0, budget_k - sum(counts))
        quotas = [(s["weight_sum"] / total_w) * rem_budget for s in active_secs]
        floors = [math.floor(q) for q in quotas]
        for idx, fl in enumerate(floors):
            counts[idx] += fl
        left = rem_budget - sum(floors)
        order = sorted(range(len(active_secs)), key=lambda i: quotas[i] - floors[i], reverse=True)
        for t in range(left):
            counts[order[t % len(order)]] += 1

        selected = []
        total_cand = 0
        total_greedy = 0.0
        total_final = 0.0
        total_iters = 0
        profile_offset = 0
        halo = 0.0
        for sec, ks in zip(active_secs, counts):
            if ks <= 0:
                continue
            sec_cells = _coarsen_cells(sec["cells"])
            sec_profiles = [profiles[(profile_offset + j) % len(profiles)] for j in range(ks)] if profiles else []
            profile_offset += ks
            bx0, bx1, by0, by1 = sec["bounds"]
            sec_groups = _build_groups_for(sec_cells, sec_profiles, ks, (bx0 - halo, bx1 + halo, by0 - halo, by1 + halo))
            sec_sel, sec_cov = optimizer.run_greedy(
                sec_groups[0] if sec_groups else [],
                sec_cells,
                ks,
                camera_candidate_groups=sec_groups,
                algorithm=layout.optimization.algorithm,
                dual_height=layout.optimization.dualHeight,
                hand_target=layout.optimization.handTarget,
            )
            selected.extend(sec_sel)
            sec_diag = sec_cov.get("diagnostics", {})
            total_cand += int(sec_diag.get("candidateCount", 0))
            total_greedy += float(sec_diag.get("greedyScore", 0.0))
            total_final += float(sec_diag.get("finalScore", 0.0))
            total_iters += int(sec_diag.get("iterations", 0))
        diagnostics = {
            "algorithm": layout.optimization.algorithm,
            "greedyScore": total_greedy,
            "finalScore": total_final,
            "iterations": total_iters,
            "candidateCount": total_cand,
            "ms": (time.perf_counter() - started) * 1000,
        }
    else:
        cells = _coarsen_cells(raw_cells)
        candidate_groups = _build_groups_for(cells, profiles, budget_k)
        selected, coverage = optimizer.run_greedy(
            candidate_groups[0] if candidate_groups else [], cells, budget_k,
            camera_candidate_groups=candidate_groups, algorithm=layout.optimization.algorithm,
            dual_height=layout.optimization.dualHeight,
            hand_target=layout.optimization.handTarget,
        )
        diagnostics = {**coverage["diagnostics"], "ms": (time.perf_counter() - started) * 1000}
    cameras = [
        {
            "id": f"CAM-{index + 1:02}",
            **camera,
        }
        for index, camera in enumerate(selected)
    ]
    return {
        "cameras": cameras,
        "diagnostics": diagnostics,
        "metrics": {
            "weighted_coverage_pct": coverage["weighted_coverage_pct"],
            "area_coverage_pct": coverage["area_coverage_pct"],
            "target_coverage_reached": coverage["target_coverage_reached"],
            "target_coverage_pct": 95.0,
            "cameras_used": len(cameras),
            "runtime_ms": round((time.perf_counter() - started) * 1000, 2),
            "anchor_step_m": anchor_step,
        },
    }


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _parse_body_model(model_cls: type[FiniteModel], raw_payload: Any):
    """Parse JSON body dictionaries explicitly with Pydantic v1 models (safe under PEP 563)."""
    if isinstance(raw_payload, model_cls):
        return raw_payload
    try:
        return model_cls.parse_obj(raw_payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc


@app.post("/api/v1/optimize")
def optimize_camera_layout(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    req = _parse_body_model(OptimizeRequest, payload)
    return optimize_layout(req)


def _safe_filename(filename: str) -> str:
    if not filename.endswith(".json"):
        filename += ".json"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.json", filename):
        raise HTTPException(status_code=400, detail="Tên file chỉ được chứa chữ, số, dấu chấm, gạch dưới và gạch nối.")
    if filename in {".json", "..json"}:
        raise HTTPException(status_code=400, detail="Tên file không hợp lệ.")
    return filename


@app.post("/api/v1/layouts/save")
def save_layout(
    payload: dict[str, Any] = Body(...),
    filename: str = Query(default="layout_v1.json", max_length=110),
) -> dict[str, str]:
    layout = _parse_body_model(LayoutData, payload)
    safe_name = _safe_filename(filename)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    target_path = DATA_DIR / safe_name
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR, suffix=".tmp", delete=False) as output:
            temporary_path = Path(output.name)
            json.dump(layout.dict(), output, ensure_ascii=False, indent=2)
        with _SAVE_LOCK:
            for attempt in range(10):
                try:
                    os.replace(temporary_path, target_path)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.01 * (attempt + 1))
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return {"status": "success", "saved_file": safe_name}


@app.get("/api/v1/layouts/load")
def load_layout(filename: str = Query(default="layout_v1.json", max_length=110)) -> dict[str, Any]:
    safe_name = _safe_filename(filename)
    path = DATA_DIR / safe_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy file cấu hình phòng.")
    try:
        return LayoutData.parse_raw(path.read_text(encoding="utf-8-sig")).dict()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="File cấu hình không hợp lệ.") from exc


def generate_bom_data(layout: LayoutData) -> dict[str, Any]:
    cameras = layout.cameras
    rows: list[dict[str, Any]] = []

    for camera in cameras:
        mount = "ceiling" if camera.get("mount") == "ceiling" else "wall"
        height = float(camera.get("height", 2.4))
        model = str(camera.get("model", "Dome IP 4MP"))
        rows.append(
            {
                "id": str(camera.get("id", f"CAM-{len(rows) + 1:02}")),
                "name": model,
                "mount": mount,
                "mountLabel": "Trần" if mount == "ceiling" else "Tường",
                "x": float(camera.get("x", 0)),
                "y": float(camera.get("y", 0)),
                "z": height,
                "height": height,
                "pan": float(camera.get("pan", camera.get("pan_angle", 0))),
                "tilt": float(camera.get("tilt", 45 if mount == "ceiling" else 20)),
                "fov": float(camera.get("fov", 85)),
                "res": int(float(camera.get("res", 2560))),
                "range": float(camera.get("range", 10)),
                "target": str(camera.get("target", "Giám sát bổ sung")),
                "model": model,
            }
        )

    wall_cameras = sum(1 for row in rows if row["mount"] == "wall")
    ceiling_cameras = len(rows) - wall_cameras
    return {
        "rows": rows,
        "totalCameras": len(rows),
        "summary": {
            "totalCameras": len(rows),
            "wallCameras": wall_cameras,
            "ceilingCameras": ceiling_cameras,
        },
    }


@app.post("/api/v1/bom/export")
def export_bom(
    payload: dict[str, Any] = Body(...),
    format: Literal["json", "csv", "xlsx"] = Query(default="json"),
) -> Any:
    layout = _parse_body_model(LayoutData, payload)
    schedule = generate_bom_data(layout)
    if format == "json":
        return schedule

    headers = [
        "Mã camera",
        "Tên / Model",
        "Kiểu lắp",
        "X (m)",
        "Y (m)",
        "Z (m)",
        "Pan (°)",
        "Tilt (°)",
        "FOV (°)",
        "Độ phân giải (px)",
        "Tầm xa (m)",
        "Mục tiêu",
    ]
    def spreadsheet_value(value):
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
            return "'" + value
        return value

    rows = [
        [
            spreadsheet_value(row[key])
            for key in ("id", "name", "mountLabel", "x", "y", "z", "pan", "tilt", "fov", "res", "range", "target")
        ]
        for row in schedule["rows"]
    ]
    summary = schedule["summary"]
    summary_text = f'{summary["totalCameras"]} camera ({summary["wallCameras"]} tường / {summary["ceilingCameras"]} trần)'
    summary_row = ["TỔNG HỢP", summary_text, "", "", "", "", "", "", "", "", "", ""]

    if format == "csv":
        stream = io.StringIO()
        stream.write("\ufeff")
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)
        writer.writerow(summary_row)
        stream.seek(0)
        return StreamingResponse(
            iter([stream.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OptiCam_Camera_Schedule.csv"'},
        )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Thong_So_Lap_Dat"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    sheet.append(summary_row)
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="OptiCam_Camera_Schedule.xlsx"'},
    )


def _heatmap(layout: LayoutData) -> dict[str, Any]:
    rows = math.floor(layout.heightM / layout.gridM + 0.5)
    cols = math.floor(layout.widthM / layout.gridM + 0.5)
    cameras = layout.cameras
    obstacles = [obstacle.dict() for obstacle in layout.obstacles]
    free_points = {(x, y) for x, y, _ in OptiCamGreedy(layout.widthM, layout.heightM, obstacles, floor_polygon=layout.floorPolygon).generate_grid(layout.gridM)}
    cells = []
    for row in range(rows):
        for col in range(cols):
            x, y = (col + 0.5) * layout.gridM, (row + 0.5) * layout.gridM
            ppm = 0.0
            solid = (x, y) not in free_points
            for source in ([] if solid else cameras):
                camera = {
                    "x": float(source.get("x", 0)),
                    "y": float(source.get("y", 0)),
                    "pan": float(source.get("pan", source.get("pan_angle", 0))),
                    "fov": float(source.get("fov", 85)),
                    "res": float(source.get("res", 2560)),
                    "height": float(source.get("height", 2.4)),
                    "range": float(source.get("range", 10)),
                    "mount": source.get("mount", "wall"),
                    "tilt": source.get("tilt", 45 if source.get("mount") == "ceiling" else 20),
                    **({"vfov": source["vfov"]} if source.get("vfov") is not None else {}),
                }
                ppm = max(ppm, camera_ppm(camera, (x, y), obstacles, layout.targetHeight, layout.floorPolygon))
            tier = next(
                (name for threshold, name in ((250, "identification"), (125, "recognition"),
                                               (62.5, "observation"), (25, "detection"))
                 if ppm >= threshold),
                "blind",
            )
            cells.append({"row": row, "col": col, "x": x, "y": y, "ppm": round(ppm, 1), "dori": tier, "solid": solid})
    return {"rows": rows, "cols": cols, "cellSizeM": layout.gridM, "cells": cells}


@app.post("/api/v1/project/export")
def export_project(
    payload: dict[str, Any] = Body(...),
    download_file: bool = Query(default=False),
) -> Any:
    req = _parse_body_model(ProjectExportRequest, payload)
    layout = req.layout
    bom = generate_bom_data(layout)
    bundle = {
        "format": "opticam-bundle",
        "version": "1.0",
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "layout": layout.dict(),
        "score": req.score,
        "bom": bom,
        "heatmap": _heatmap(layout),
    }
    if not download_file:
        return bundle
    content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="opticam_bundle.json"'},
    )


@app.post("/api/v1/project/import")
async def import_project(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename or Path(file.filename).suffix.lower() != ".json":
        raise HTTPException(status_code=400, detail="File tải lên phải có định dạng .json.")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File bundle vượt quá giới hạn 5 MB.")
    try:
        bundle = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(bundle, dict) or bundle.get("format") != "opticam-bundle":
            raise ValueError("invalid bundle format")
        LayoutData.parse_obj(bundle.get("layout"))
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Cấu trúc file bundle không hợp lệ.") from exc
    return {
        "status": "success",
        "message": "Đã khôi phục layout OptiCam.",
        "project_bundle": bundle,
    }


MAX_MEDIA_UPLOAD_BYTES = 20 * 1024 * 1024

_BLUEPRINT_IMPORT_EXCEPTIONS = (
    ValueError,
    KeyError,
    TypeError,
    ValidationError,
    ezdxf.DXFError,
    fitz.FileDataError,
    cv2.error,
    UnidentifiedImageError,
    ET.ParseError,
)


def _validate_blueprint_form_overrides(
    width_m: float | None,
    height_m: float | None,
    ceiling_height: float,
    page_index: int | None = None,
) -> None:
    if width_m is not None and (not math.isfinite(width_m) or width_m < 3.0 or width_m > 150.0):
        raise HTTPException(status_code=422, detail="Chiều rộng widthM phải là số hữu hạn trong khoảng [3.0, 150.0] m.")
    if height_m is not None and (not math.isfinite(height_m) or height_m < 3.0 or height_m > 150.0):
        raise HTTPException(status_code=422, detail="Chiều dài heightM phải là số hữu hạn trong khoảng [3.0, 150.0] m.")
    if not math.isfinite(ceiling_height) or ceiling_height < 2.4 or ceiling_height > 6.0:
        raise HTTPException(status_code=422, detail="Chiều cao trần ceilingHeight phải là số hữu hạn trong khoảng [2.4, 6.0] m.")
    if page_index is not None and page_index < 0:
        raise HTTPException(status_code=422, detail="pageIndex phải >= 0.")


async def _prepare_blueprint_upload(
    file: UploadFile,
    calibration_line: str | None,
    crop_box: str | None = None,
) -> tuple[str, bytes, dict[str, Any] | None, dict[str, Any] | None]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Thiếu tên file bản vẽ.")
    raw = await file.read(MAX_MEDIA_UPLOAD_BYTES + 1)
    if len(raw) > MAX_MEDIA_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File bản vẽ vượt quá giới hạn 20 MB.")
    cal_obj = None
    if calibration_line:
        try:
            cal_obj = json.loads(calibration_line)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="calibrationLine JSON không hợp lệ.") from exc
    crop_obj = None
    if crop_box:
        try:
            crop_obj = json.loads(crop_box)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="cropBox JSON không hợp lệ.") from exc
    return file.filename, raw, cal_obj, crop_obj


@app.post("/api/v1/import/blueprint/preview")
async def preview_blueprint_endpoint(
    file: UploadFile = File(...),
    pageIndex: int | None = Form(default=None),
) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Thiếu tên file bản vẽ.")
    raw = await file.read(MAX_MEDIA_UPLOAD_BYTES + 1)
    if len(raw) > MAX_MEDIA_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File bản vẽ vượt quá giới hạn 20 MB.")
    if pageIndex is not None and pageIndex < 0:
        raise HTTPException(status_code=422, detail="pageIndex phải >= 0.")
    try:
        return await asyncio.to_thread(
            preview_blueprint_bytes,
            file.filename,
            raw,
            page_index=pageIndex,
        )
    except _BLUEPRINT_IMPORT_EXCEPTIONS as exc:
        raise HTTPException(status_code=422, detail=str(exc) or exc.__class__.__name__) from exc


@app.post("/api/v1/import/blueprint")
async def import_blueprint_endpoint(
    file: UploadFile = File(...),
    widthM: float | None = Form(default=None),
    heightM: float | None = Form(default=None),
    ceilingHeight: float = Form(default=3.2),
    calibrationLine: str | None = Form(default=None),
    preferOffline: bool = Form(default=False),
    pageIndex: int | None = Form(default=None),
    cropBox: str | None = Form(default=None),
    visionTier: str = Form(default="standard"),
) -> dict[str, Any]:
    _validate_blueprint_form_overrides(widthM, heightM, ceilingHeight, pageIndex)
    filename, raw, cal_obj, crop_obj = await _prepare_blueprint_upload(file, calibrationLine, cropBox)
    try:
        result = await asyncio.to_thread(
            import_blueprint_bytes,
            filename,
            raw,
            width_m=widthM,
            height_m=heightM,
            ceiling_height=ceilingHeight,
            calibration_line=cal_obj,
            prefer_offline=preferOffline,
            page_index=pageIndex,
            crop_box=crop_obj,
            vision_tier=visionTier,
        )
        LayoutData.parse_obj(result["layout"])
        return result
    except _BLUEPRINT_IMPORT_EXCEPTIONS as exc:
        raise HTTPException(status_code=422, detail=str(exc) or exc.__class__.__name__) from exc


@app.post("/api/v1/import/blueprint/stream")
async def import_blueprint_stream_endpoint(
    request: Request,
    file: UploadFile = File(...),
    widthM: float | None = Form(default=None),
    heightM: float | None = Form(default=None),
    ceilingHeight: float = Form(default=3.2),
    calibrationLine: str | None = Form(default=None),
    preferOffline: bool = Form(default=False),
    pageIndex: int | None = Form(default=None),
    cropBox: str | None = Form(default=None),
    visionTier: str = Form(default="standard"),
) -> StreamingResponse:
    """Stream real-time NDJSON progress events followed by final blueprint result."""
    _validate_blueprint_form_overrides(widthM, heightM, ceilingHeight, pageIndex)
    filename, raw, cal_obj, crop_obj = await _prepare_blueprint_upload(file, calibrationLine, cropBox)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    cancel_event = threading.Event()

    def _emit(payload: dict[str, Any]) -> None:
        if cancel_event.is_set():
            return
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        loop.call_soon_threadsafe(queue.put_nowait, line)

    def _worker() -> None:
        try:
            result = import_blueprint_bytes(
                filename,
                raw,
                width_m=widthM,
                height_m=heightM,
                ceiling_height=ceilingHeight,
                calibration_line=cal_obj,
                prefer_offline=preferOffline,
                page_index=pageIndex,
                crop_box=crop_obj,
                vision_tier=visionTier,
                cancel_event=cancel_event,
                progress_cb=lambda stage, pct, message: _emit(
                    {"type": "progress", "stage": stage, "pct": int(pct), "message": str(message)}
                ),
            )
            LayoutData.parse_obj(result["layout"])
            _emit({"type": "result", "data": result})
        except Exception as exc:  # noqa: BLE001 - stream explicit error payload to UI
            _emit({"type": "error", "detail": str(exc)})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    async def _stream_events():
        worker = threading.Thread(target=_worker, daemon=True)
        worker.start()
        try:
            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.35)
                except asyncio.TimeoutError:
                    continue
                if item is None:
                    break
                yield item
        finally:
            cancel_event.set()

    return StreamingResponse(
        _stream_events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/v1/import/photos")
async def import_photos_endpoint(
    files: list[UploadFile] = File(...),
    widthM: float | None = Form(default=None),
    heightM: float | None = Form(default=None),
    ceilingHeight: float = Form(default=3.2),
    photoScaleLine: str | None = Form(default=None),
    preferOffline: bool = Form(default=False),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Cần ít nhất 1 ảnh chụp.")
    _validate_blueprint_form_overrides(widthM, heightM, ceilingHeight)
    loaded: list[tuple[str, bytes]] = []
    for f in files[:20]:
        raw = await f.read(MAX_MEDIA_UPLOAD_BYTES + 1)
        if len(raw) > MAX_MEDIA_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"Ảnh {f.filename} vượt quá 20 MB.")
        loaded.append((f.filename or "photo.jpg", raw))
    scale_obj = None
    if photoScaleLine:
        try:
            scale_obj = json.loads(photoScaleLine)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="photoScaleLine JSON không hợp lệ.") from exc
    try:
        result = await asyncio.to_thread(
            import_photos_bytes,
            loaded,
            width_m=widthM,
            height_m=heightM,
            ceiling_height=ceilingHeight,
            photo_scale_line=scale_obj,
            prefer_offline=preferOffline,
        )
        LayoutData.parse_obj(result["layout"])
        return result
    except _BLUEPRINT_IMPORT_EXCEPTIONS as exc:
        raise HTTPException(status_code=422, detail=str(exc) or exc.__class__.__name__) from exc
