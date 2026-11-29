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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
try:
    from pydantic.v1 import BaseModel, Field, ValidationError, root_validator, validator, conint
except ImportError:
    from pydantic import BaseModel, Field, ValidationError, root_validator, validator, conint

if __package__:
    from .footprint import validate_polygon, boundary_anchors, point_in_floor
    from .greedy_optimizer import OptiCamGreedy, camera_ppm, _distance_to_obstacle
    from .importers import import_blueprint_bytes, import_photos_bytes
else:
    from footprint import validate_polygon, boundary_anchors, point_in_floor
    from greedy_optimizer import OptiCamGreedy, camera_ppm, _distance_to_obstacle
    from importers import import_blueprint_bytes, import_photos_bytes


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


class LayoutData(FiniteModel):
    version: str = "1.0"
    name: str = "Layout"
    widthM: float = Field(gt=0, le=40)
    heightM: float = Field(gt=0, le=40)
    gridM: float = Field(default=0.5, ge=0.1, le=2)
    floorPolygon: list[tuple[float, float]] | None = Field(default=None, min_items=3, max_items=64)
    rooms: list[RoomZone] | None = Field(default=None, max_items=64)
    targetHeight: float = Field(default=1.6, ge=0.5, le=2)
    ceilingHeight: float = Field(default=3.2, ge=2.4, le=6)
    optimization: OptimizationSettings = Field(default_factory=OptimizationSettings)
    obstacles: list[Obstacle] = Field(default_factory=list, max_items=500)
    risk: dict[str, float] = Field(default_factory=dict)
    riskStrokes: list[RiskStroke] = Field(default_factory=list, max_items=50000)
    cameras: list[dict[str, Any]] = Field(default_factory=list, max_items=20)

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
    cameraBudgetK: conint(strict=True, ge=1, le=20) = 3
    cameraProfiles: list[CameraProfile] = Field(default_factory=list, max_items=20)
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


def _wall_anchors(width: float, height: float, step: float, floor_polygon=None) -> list[tuple[float, float]]:
    if floor_polygon:
        return boundary_anchors(floor_polygon, step)
    points = {}
    def add(x, y):
        x, y = round(x, 2), round(y, 2)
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


def _camera_configurations(layout, profile, spacing):
    configurations = []
    mode = layout.optimization.mounts
    wall_tilt = profile.get("tilt", 20)
    wall_tilts = list(dict.fromkeys([wall_tilt, max(0, wall_tilt - 15), min(90, wall_tilt + 15)]))
    ceiling_tilts = list(dict.fromkeys([35, 55, 75, 90] + ([profile["tilt"]] if "tilt" in profile else [])))
    def add(x, y, mount, tilts):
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
        for tilt in tilts:
            for pan in range(0, 360, 30):
                configurations.append({**profile, "x": x, "y": y, "pan": float(pan), "tilt": tilt, "mount": mount, "height": height, **({"ceilingDrop": drop} if mount == "ceiling" else {})})
    if mode != "ceiling":
        for x, y in _wall_anchors(layout.widthM, layout.heightM, spacing, layout.floorPolygon):
            add(x, y, "wall", wall_tilts)
    if mode != "wall":
        nx, ny = max(1, math.ceil(layout.widthM / max(1, spacing))), max(1, math.ceil(layout.heightM / max(1, spacing)))
        for ix in range(nx):
            for iy in range(ny):
                x, y = layout.widthM * (ix + 0.5) / nx, layout.heightM * (iy + 0.5) / ny
                if not layout.floorPolygon or point_in_floor((x, y), layout.floorPolygon):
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
    cells = optimizer.generate_grid(grid, request.riskMatrix, request.blockedMatrix)

    anchor_step = max(grid, 0.5)
    profile_cache = {}
    unique = len({json.dumps({k: v for k, v in p.items() if k != "mount"}, sort_keys=True) for p in profiles}) or 1
    cap = max(1, min(math.floor(12_000 / unique), math.floor(1_500_000 / unique / max(1, len(cells)))))
    candidate_groups = []
    for profile in profiles:
        spec = {k: v for k, v in profile.items() if k != "mount"}
        key = json.dumps(spec, sort_keys=True)
        if key not in profile_cache:
            step = max(grid, 0.5)
            candidates = _camera_configurations(layout, spec, step) if cells else []
            while len(candidates) > cap and step < max(layout.widthM, layout.heightM) * 2:
                step *= 2
                candidates = _camera_configurations(layout, spec, step)
            if len(candidates) > cap:
                candidates = [candidates[math.floor(i * len(candidates) / cap)] for i in range(cap)]
            anchor_step = max(anchor_step, step)
            profile_cache[key] = candidates
        candidate_groups.append(profile_cache[key])
    selected, coverage = optimizer.run_greedy(
        candidate_groups[0] if candidate_groups else [], cells, request.cameraBudgetK,
        camera_candidate_groups=candidate_groups, algorithm=layout.optimization.algorithm,
        dual_height=layout.optimization.dualHeight,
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


@app.post("/api/v1/optimize")
def optimize_camera_layout(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        req = OptimizeRequest.parse_obj(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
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
    payload: LayoutData,
    filename: str = Query(default="layout_v1.json", max_length=110),
) -> dict[str, str]:
    safe_name = _safe_filename(filename)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    target_path = DATA_DIR / safe_name
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR, suffix=".tmp", delete=False) as output:
            temporary_path = Path(output.name)
            json.dump(payload.dict(), output, ensure_ascii=False, indent=2)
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
    pos = next((o for o in layout.obstacles if o.type == "pos"), None)
    nx = pos.x + pos.w / 2 if pos else 0
    ny = pos.y + pos.h / 2 if pos else 0

    for camera in cameras:
        cable_m = math.ceil((abs(float(camera.get("x", 0)) - nx)
                             + abs(float(camera.get("y", 0)) - ny)
                             + float(camera.get("height", 2.4)) + 3) * 1.1)
        rows.append(
            {
                "id": str(camera.get("id", f"CAM-{len(rows) + 1:02}")),
                "x": float(camera.get("x", 0)),
                "y": float(camera.get("y", 0)),
                "height": float(camera.get("height", 2.4)),
                "pan": float(camera.get("pan", camera.get("pan_angle", 0))),
                "fov": float(camera.get("fov", 85)),
                "mount": camera.get("mount", "wall"),
                "tilt": camera.get("tilt", 45 if camera.get("mount") == "ceiling" else 20),
                "target": str(camera.get("target", "Giám sát bổ sung")),
                "model": str(camera.get("model", "Dome IP 4MP")),
                "cableM": cable_m,
            }
        )

    total_cable = sum(row["cableM"] for row in rows)
    return {
        "rows": rows,
        "totalCameras": len(rows),
        "totalCableM": total_cable,
        "totalCostVnd": len(rows) * 1_250_000 + (1_500_000 if rows else 0),
        "poePorts": len(rows),
    }


@app.post("/api/v1/bom/export")
def export_bom(
    payload: LayoutData,
    format: Literal["json", "csv", "xlsx"] = Query(default="json"),
) -> Any:
    bom = generate_bom_data(payload)
    if format == "json":
        return bom

    headers = ["Mã camera", "X (m)", "Y (m)", "Cao độ (m)", "Kiểu lắp", "Góc chúc (độ)", "Góc xoay (độ)",
               "FOV (độ)", "Mục tiêu", "Model", "Cáp dự kiến (m)"]
    def spreadsheet_value(value):
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
            return "'" + value
        return value

    rows = [[spreadsheet_value(row[key]) for key in ("id", "x", "y", "height", "mount", "tilt", "pan", "fov", "target", "model", "cableM")]
            for row in bom["rows"]]
    if format == "csv":
        stream = io.StringIO()
        stream.write("\ufeff")
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)
        writer.writerow(["TỔNG", "", "", "", "", "", "", "", "", f'{bom["totalCameras"]} camera', bom["totalCableM"]])
        stream.seek(0)
        return StreamingResponse(
            iter([stream.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OptiCam_BOM_Report.csv"'},
        )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Bao_Cao_BOM"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    sheet.append(["TỔNG", "", "", "", "", "", "", "", "", f'{bom["totalCameras"]} camera', bom["totalCableM"]])
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="OptiCam_BOM_Report.xlsx"'},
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
    payload: ProjectExportRequest,
    download_file: bool = Query(default=False),
) -> Any:
    layout = payload.layout
    bom = generate_bom_data(layout)
    bundle = {
        "format": "opticam-bundle",
        "version": "1.0",
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "layout": layout.dict(),
        "score": payload.score,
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


async def _prepare_blueprint_upload(
    file: UploadFile, calibration_line: str | None
) -> tuple[str, bytes, dict[str, Any] | None]:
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
    return file.filename, raw, cal_obj


@app.post("/api/v1/import/blueprint")
async def import_blueprint_endpoint(
    file: UploadFile = File(...),
    widthM: float | None = Form(default=None),
    heightM: float | None = Form(default=None),
    ceilingHeight: float = Form(default=3.2),
    calibrationLine: str | None = Form(default=None),
    preferOffline: bool = Form(default=False),
) -> dict[str, Any]:
    filename, raw, cal_obj = await _prepare_blueprint_upload(file, calibrationLine)
    try:
        result = import_blueprint_bytes(
            filename,
            raw,
            width_m=widthM,
            height_m=heightM,
            ceiling_height=ceilingHeight,
            calibration_line=cal_obj,
            prefer_offline=preferOffline,
        )
        LayoutData.parse_obj(result["layout"])
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/import/blueprint/stream")
async def import_blueprint_stream_endpoint(
    file: UploadFile = File(...),
    widthM: float | None = Form(default=None),
    heightM: float | None = Form(default=None),
    ceilingHeight: float = Form(default=3.2),
    calibrationLine: str | None = Form(default=None),
    preferOffline: bool = Form(default=False),
) -> StreamingResponse:
    """Stream real-time NDJSON progress events followed by final blueprint result."""
    filename, raw, cal_obj = await _prepare_blueprint_upload(file, calibrationLine)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def _emit(payload: dict[str, Any]) -> None:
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
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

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
        result = import_photos_bytes(
            loaded,
            width_m=widthM,
            height_m=heightM,
            ceiling_height=ceilingHeight,
            photo_scale_line=scale_obj,
            prefer_offline=preferOffline,
        )
        LayoutData.parse_obj(result["layout"])
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
