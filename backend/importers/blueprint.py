"""Construction drawing (DXF, Vector/Scanned PDF, PNG/JPG) -> OptiCam Layout JSON."""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import urllib.request
from typing import Any

import cv2
import ezdxf
import fitz  # PyMuPDF
import numpy as np

from .dl_models import predict_cad_doors, predict_cubicasa_wall_mask

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:  # pragma: no cover
    RapidOCR = None  # type: ignore[assignment]

_OCR_ENGINE: Any = None


def _get_ocr() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is None and RapidOCR is not None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _parse_dim_value(text: str) -> float | None:
    """Parse CAD dimension text ('8000', '11.9m', '12\'-6\"', '39 ft', '120 in') into meters (ignore '1200x400')."""
    s = text.strip().replace(",", ".").replace("’", "'").replace("′", "'").replace("”", '"').replace("″", '"')
    if re.search(r"[xX×*]", s):
        return None

    # Feet + inches: 12'-6", 12' 6", 12'6.5"
    m_fi = re.fullmatch(r"(\d+(?:\.\d+)?)\s*'\s*-?\s*(\d+(?:\.\d+)?)\s*(?:\"|in)?", s, flags=re.IGNORECASE)
    if m_fi:
        val = float(m_fi.group(1)) * 0.3048 + float(m_fi.group(2)) * 0.0254
        return round(val, 3) if 0.5 <= val <= 40.0 else None

    # Feet only: 39', 39 ft, 12.5ft
    m_ft = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:'|ft|feet)", s, flags=re.IGNORECASE)
    if m_ft:
        val = float(m_ft.group(1)) * 0.3048
        return round(val, 3) if 0.5 <= val <= 40.0 else None

    # Inches only: 120", 120 in
    m_in = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:\"|in|inch|inches)", s, flags=re.IGNORECASE)
    if m_in:
        val = float(m_in.group(1)) * 0.0254
        return round(val, 3) if 0.5 <= val <= 40.0 else None

    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(mm|cm|m)?", s, flags=re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit == "mm" or (not unit and 1000 <= val <= 45000):
        val *= 0.001
    elif unit == "cm":
        val *= 0.01
    if 1.0 <= val <= 40.0:
        return val
    return None


def _analyze_ocr_dimensions(
    img: np.ndarray,
) -> tuple[float | None, float | None, tuple[int, int, int, int] | None, list[tuple[float, float]]]:
    """Read dimension numbers via RapidOCR, compute outer margin trim box, and locate POS text."""
    ocr = _get_ocr()
    if ocr is None:
        return None, None, None, []
    ih, iw = img.shape[:2]
    try:
        result, _ = ocr(img)
    except Exception:
        return None, None, None, []
    if not result:
        return None, None, None, []

    top_dims: list[float] = []
    bot_dims: list[float] = []
    left_dims: list[float] = []
    right_dims: list[float] = []
    pos_centers: list[tuple[float, float]] = []

    trim_left, trim_top, trim_right, trim_bot = 0, 0, iw, ih
    pad = max(2, min(5, int(min(iw, ih) * 0.005)))

    for item in result:
        box, text, _score = item
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        bx0, bx1 = min(xs), max(xs)
        by0, by1 = min(ys), max(ys)
        cx, cy = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5

        upper = str(text).upper()
        if any(k in upper for k in ("THU NGAN", "THU NGÂN", "QUAY", "QUẦY", "POS", "CASH")):
            pos_centers.append((cx, cy))

        val = _parse_dim_value(str(text))
        if val is None:
            continue

        # Outer margin bands (top / bottom / left / right 14% strips)
        if cy < ih * 0.14 and abs(bx1 - bx0) >= abs(by1 - by0) * 0.7:
            top_dims.append(val)
            trim_top = max(trim_top, min(int(ih * 0.2), int(by1) + pad))
        elif cy > ih * 0.86 and abs(bx1 - bx0) >= abs(by1 - by0) * 0.7:
            bot_dims.append(val)
            trim_bot = min(trim_bot, max(int(ih * 0.8), int(by0) - pad))
        elif cx < iw * 0.14:
            left_dims.append(val)
            trim_left = max(trim_left, min(int(iw * 0.2), int(bx1) + pad))
        elif cx > iw * 0.86:
            right_dims.append(val)
            trim_right = min(trim_right, max(int(iw * 0.8), int(bx0) - pad))

    ocr_w = max((sum(top_dims) if top_dims else 0.0), (sum(bot_dims) if bot_dims else 0.0))
    ocr_h = max((sum(left_dims) if left_dims else 0.0), (sum(right_dims) if right_dims else 0.0))
    w_est = round(ocr_w, 2) if 3.0 <= ocr_w <= 40.0 else None
    h_est = round(ocr_h, 2) if 3.0 <= ocr_h <= 40.0 else None

    trim_box = (trim_left, trim_top, trim_right, trim_bot) if (trim_right > trim_left + 40 and trim_bot > trim_top + 40) else None
    return w_est, h_est, trim_box, pos_centers


DEFAULT_ELEV = {
    "pos": 1.1,
    "entrance": 2.2,
    "gondola": 1.45,
    "wall-shelf": 1.8,
    "fridge": 2.0,
    "freezer": 0.95,
    "partition": 3.2,
    "column": 3.2,
}


def _round2(v: float) -> float:
    return round(float(v), 2)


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
) -> dict[str, Any]:
    """Clamp dimensions, normalize polygon & obstacles into valid OptiCam Layout JSON."""
    w = max(3.0, min(40.0, float(width_m)))
    h = max(3.0, min(40.0, float(height_m)))
    ceil_h = max(2.4, min(6.0, float(ceiling_height)))

    clean_poly: list[list[float]] | None = None
    if floor_polygon and len(floor_polygon) >= 3:
        clean_poly = [
            [_round2(max(0.0, min(w, pt[0]))), _round2(max(0.0, min(h, pt[1])))]
            for pt in floor_polygon
        ]

    clean_obs: list[dict[str, Any]] = []
    for idx, obs in enumerate(obstacles[:150]):
        otype = obs.get("type", "shelf")
        if otype not in ("shelf", "pos", "entrance"):
            otype = "shelf"
        fixture = obs.get("fixture")
        ow = max(0.2, min(w, float(obs.get("w", 1.0))))
        oh = max(0.15, min(h, float(obs.get("h", 0.5))))
        ox = max(0.0, min(w - ow, float(obs.get("x", 0.0))))
        oy = max(0.0, min(h - oh, float(obs.get("y", 0.0))))
        elev_default = ceil_h if fixture in ("partition", "column") else DEFAULT_ELEV.get(fixture or otype, 1.45)
        elev = max(0.3, min(ceil_h, float(obs.get("elev", elev_default))))
        angle = float(obs.get("angle", 0.0)) % 360.0
        item: dict[str, Any] = {
            "id": str(obs.get("id") or f"IMP-{idx + 1:02d}"),
            "type": otype,
            "x": _round2(ox),
            "y": _round2(oy),
            "w": _round2(ow),
            "h": _round2(oh),
            "elev": _round2(elev),
            "angle": _round2(angle),
        }
        if fixture and otype == "shelf":
            item["fixture"] = fixture
        if isinstance(obs.get("polygon"), list) and len(obs["polygon"]) >= 3:
            item["polygon"] = [
                [_round2(max(0.0, min(ow, float(pt[0])))), _round2(max(0.0, min(oh, float(pt[1]))))]
                for pt in obs["polygon"][:24]
            ]
        if obs.get("name") or obs.get("label"):
            lbl_str = str(obs.get("name") or obs.get("label"))[:40]
            item["name"] = lbl_str
            item["label"] = lbl_str
        else:
            item["label"] = "POS" if otype == "pos" else "Cửa" if otype == "entrance" else "Kệ"
        if otype == "pos":
            item.update({"riskCategory": "custom", "riskWmax": 5, "riskR0": 1, "riskR": 2.5})
        elif otype == "entrance":
            item.update({"riskWmax": 5, "riskR0": 1, "riskR": 2.5})
        elif fixture in ("partition", "column"):
            item.update({"riskCategory": "custom", "riskWmax": 1, "riskR0": 1, "riskR": 2})
        else:
            item.update({"riskCategory": "standard", "riskWmax": 3, "riskR0": 1, "riskR": 2})
        clean_obs.append(item)

    return {
        "layout": {
            "version": "1.0",
            "name": name or "Mặt bằng từ bản vẽ",
            "widthM": _round2(w),
            "heightM": _round2(h),
            "gridM": 0.5,
            "pixelsPerMeter": 68,
            "targetHeight": 1.6,
            "ceilingHeight": _round2(ceil_h),
            "optimization": {"algorithm": "kpi_hybrid", "mounts": "mixed", "dualHeight": True},
            **({"floorPolygon": clean_poly} if clean_poly else {}),
            **({"rooms": rooms} if rooms else {}),
            "obstacles": clean_obs,
            "risk": {},
            "riskStrokes": [],
            "cameras": [],
        },
        "meta": {
            "mode": mode,
            "confidence": _round2(confidence),
            "warnings": warnings,
            **({"underlayDataUrl": underlay_data_url} if underlay_data_url else {}),
        },
    }


def _dxf_unit_scale(doc: ezdxf.document.Drawing, raw_pts: list[tuple[float, float]]) -> float:
    units = int(doc.header.get("$INSUNITS", 0))
    if units == 4:
        return 0.001  # mm -> m
    if units == 5:
        return 0.01   # cm -> m
    if units == 6:
        return 1.0    # m
    if not raw_pts:
        return 1.0
    xs = [p[0] for p in raw_pts]
    ys = [p[1] for p in raw_pts]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    if span > 250.0:
        return 0.001
    if span > 60.0:
        return 0.01
    return 1.0


def _poly_area(pts: list[tuple[float, float]]) -> float:
    if len(pts) < 3:
        return 0.0
    area = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


def _parse_dxf(
    raw: bytes,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
) -> dict[str, Any]:
    doc = ezdxf.read(io.StringIO(raw.decode("utf-8", errors="replace")))
    msp = doc.modelspace()
    warnings: list[str] = []

    closed_loops: list[tuple[str, list[tuple[float, float]]]] = []
    segments: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    door_pts: list[tuple[float, float]] = []
    all_pts: list[tuple[float, float]] = []

    for ent in msp:
        etype = ent.dxftype()
        layer = (ent.dxf.layer or "").upper()
        if etype == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
            if len(pts) >= 2:
                all_pts.extend(pts)
                if ent.closed or (len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3):
                    closed_loops.append((layer, pts))
                else:
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))
        elif etype == "LINE":
            p1 = (float(ent.dxf.start.x), float(ent.dxf.start.y))
            p2 = (float(ent.dxf.end.x), float(ent.dxf.end.y))
            all_pts.extend([p1, p2])
            segments.append((layer, p1, p2))
        elif etype == "ARC" and any(k in layer for k in ("DOOR", "CUA", "ENTRANCE")):
            c = ent.dxf.center
            door_pts.append((float(c.x), float(c.y)))
            all_pts.append((float(c.x), float(c.y)))
        elif etype == "INSERT":
            bname = (ent.dxf.name or "").upper()
            ins = ent.dxf.insert
            pt = (float(ins.x), float(ins.y))
            all_pts.append(pt)
            if any(k in layer or k in bname for k in ("DOOR", "CUA", "ENTRANCE")):
                door_pts.append(pt)

    if not all_pts:
        raise ValueError("File DXF không chứa hình học 2D hợp lệ.")

    scale = _dxf_unit_scale(doc, all_pts)
    min_x = min(p[0] for p in all_pts)
    max_x = max(p[0] for p in all_pts)
    min_y = min(p[1] for p in all_pts)
    max_y = max(p[1] for p in all_pts)

    raw_w = max(0.5, (max_x - min_x) * scale)
    raw_h = max(0.5, (max_y - min_y) * scale)
    target_w = width_override if width_override else raw_w
    target_h = height_override if height_override else raw_h
    sx = (target_w / raw_w) * scale
    sy = (target_h / raw_h) * scale

    # Flip Y from CAD (+Y up) to OptiCam (+Y down)
    def to_opticam(pt: tuple[float, float]) -> list[float]:
        return [_round2((pt[0] - min_x) * sx), _round2((max_y - pt[1]) * sy)]

    floor_poly: list[list[float]] | None = None
    outer_idx = -1
    if closed_loops:
        wall_loops = [(i, lp) for i, (lyr, lp) in enumerate(closed_loops) if any(k in lyr for k in ("WALL", "TUONG", "BOUND", "FLOOR", "0"))]
        pool = wall_loops if wall_loops else list(enumerate([lp for _, lp in closed_loops]))
        outer_idx, outer_lp = max(pool, key=lambda pair: _poly_area(pair[1]))
        if len(outer_lp) >= 3:
            floor_poly = [to_opticam(p) for p in outer_lp]

    obstacles: list[dict[str, Any]] = []
    for i, (lyr, lp) in enumerate(closed_loops):
        if i == outer_idx:
            continue
        pts_m = [to_opticam(p) for p in lp]
        xs = [p[0] for p in pts_m]
        ys = [p[1] for p in pts_m]
        ow = max(0.2, max(xs) - min(xs))
        oh = max(0.2, max(ys) - min(ys))
        if ow > target_w * 0.85 and oh > target_h * 0.85:
            continue
        if any(k in lyr for k in ("POS", "CASH", "QUAY")):
            obstacles.append({"type": "pos", "x": min(xs), "y": min(ys), "w": ow, "h": oh, "elev": 1.1})
        elif any(k in lyr for k in ("DOOR", "CUA", "ENTRANCE")):
            obstacles.append({"type": "entrance", "x": min(xs), "y": min(ys), "w": max(0.9, ow), "h": max(0.2, oh), "elev": 2.2})
        elif any(k in lyr for k in ("FRIDGE", "COOLER", "LANH")):
            obstacles.append({"type": "shelf", "fixture": "fridge", "x": min(xs), "y": min(ys), "w": ow, "h": oh, "elev": 2.0})
        elif any(k in lyr for k in ("COL", "COT")) or (ow <= 0.7 and oh <= 0.7):
            obstacles.append({"type": "shelf", "fixture": "column", "x": min(xs), "y": min(ys), "w": ow, "h": oh, "elev": ceiling_height})
        else:
            obstacles.append({"type": "shelf", "fixture": "gondola", "x": min(xs), "y": min(ys), "w": ow, "h": oh, "elev": 1.45})

    for lyr, p1, p2 in segments:
        if not any(k in lyr for k in ("WALL", "PART", "TUONG", "VACH")):
            continue
        a, b = to_opticam(p1), to_opticam(p2)
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 0.4:
            continue
        # Skip outer perimeter segments when they hug the room bounds
        if (abs(dx) < 0.05 and (abs(a[0]) < 0.1 or abs(a[0] - target_w) < 0.1)) or (
            abs(dy) < 0.05 and (abs(a[1]) < 0.1 or abs(a[1] - target_h) < 0.1)
        ):
            continue
        cx, cy = (a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5
        ang = math.degrees(math.atan2(dy, dx))
        obstacles.append({
            "type": "shelf",
            "fixture": "partition",
            "x": cx - length * 0.5,
            "y": cy - 0.075,
            "w": length,
            "h": 0.15,
            "elev": ceiling_height,
            "angle": ang,
        })

    for dp in door_pts:
        p = to_opticam(dp)
        obstacles.append({"type": "entrance", "x": p[0] - 0.5, "y": p[1] - 0.1, "w": 1.0, "h": 0.2, "elev": 2.2})

    if not obstacles:
        warnings.append("DXF chỉ có đường bao tường; hãy bổ sung quầy POS, cửa và kệ trong giao diện 2.5D.")

    return normalize_layout_draft(
        name=name,
        width_m=target_w,
        height_m=target_h,
        ceiling_height=ceiling_height,
        floor_polygon=floor_poly,
        obstacles=obstacles,
        mode="local-dxf",
        confidence=0.92 if obstacles else 0.78,
        warnings=warnings,
    )


def _try_online_structure_plan(
    image_bytes: bytes,
    mime_type: str,
) -> dict[str, Any] | None:
    """Stage 1 (Online): Understand overall building shape, expected rooms, and rotated/icon labels BEFORE local geometry."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    b64 = base64.b64encode(image_bytes).decode("ascii")
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    prompt = (
        "Analyze this floor plan's HIGH-LEVEL STRUCTURE before geometric extraction (do NOT output pixel/meter coordinates). Return ONLY valid JSON:\n"
        '{"storeName": "Convenience Store or null", '
        '"outerShape": "rectangle|L-top-right-notch|L-bottom-left-recess|other", '
        '"expectedRooms": [{"name": "Restroom 1", "kind": "restroom|storage|office|retail", "region": "top-left|top-right|bottom-left|bottom-right|center"}], '
        '"rotatedOrIconLabels": [{"name": "Register / POS", "type": "pos|shelf|entrance", "fixture": "gondola|wall-shelf|fridge|freezer|food-counter|null", "region": "top-left|top-right|bottom-left|bottom-right|center"}]}. '
        "Include upside-down/rotated text or icon-only items (e.g. Toilet, Sink, Register/POS, Hot Dogs/Nacho, Tủ hải sản, Bàn bếp)."
    )
    payload = json.dumps({
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": b64}},
            ]
        }],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
    }).encode("utf-8")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_ocr_expectations(
    raw_ocr_words: list[tuple[float, float, str]],
) -> dict[str, Any]:
    """Read drawing words first to know what rooms & fixture types to expect."""
    room_seeds: list[dict[str, Any]] = []
    expected_fixtures: set[str] = set()
    store_title: str | None = None
    for cx, cy, txt in raw_ocr_words:
        u = txt.upper()
        if any(k in u for k in ("CONVENIENCE", "MINI MART", "SUPERMARKET", "SIEU THI", "SIÊU THỊ", "STORE")):
            store_title = txt.strip()
        if any(k in u for k in ("WHEEL", "CHAIR", "TURNING", "RESTROOM", "TOILET", "WC", "NHA VE SINH")):
            room_seeds.append({"cx": cx, "cy": cy, "kind": "restroom", "text": txt})
        elif any(k in u for k in ("STORAGE", "KHO", "STOCK")):
            room_seeds.append({"cx": cx, "cy": cy, "kind": "storage", "text": txt})
        elif any(k in u for k in ("OFFICE", "VAN PHONG", "VĂN PHÒNG")):
            room_seeds.append({"cx": cx, "cy": cy, "kind": "office", "text": txt})
        cls = _classify_label(txt)
        if cls:
            expected_fixtures.add(cls[1] or cls[0])
    return {"store_title": store_title, "room_seeds": room_seeds, "expected_fixtures": expected_fixtures}


def _extract_rooms_from_walls(
    room_int: np.ndarray,
    wall_lines_mask: np.ndarray,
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
    """Segment interior floor space into distinct rooms (Sales Floor, Restroom, Storage, Office)."""
    # Include 2px perimeter ring before closing so partition walls bridge cleanly to outer room walls
    perim_ring = cv2.subtract(room_int, cv2.erode(room_int, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))))
    wall_seed = cv2.bitwise_or(wall_lines_mask, perim_ring)
    # Extend partition wall endpoints slightly so divider walls between adjacent restrooms meet the outer/door walls
    gap_px = max(28, int(min(rw_px, rh_px) * 0.085))
    h_close = cv2.morphologyEx(wall_seed, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (gap_px, 3)))
    v_close = cv2.morphologyEx(wall_seed, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, gap_px)))
    split_mask = cv2.dilate(cv2.bitwise_or(h_close, v_close), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    # Seal doorways along interior partition walls so enclosed rooms separate cleanly
    for d in doors:
        x1 = int((d["x"] / width_m) * rw_px)
        y1 = int((d["y"] / height_m) * rh_px)
        x2 = int(((d["x"] + d["w"]) / width_m) * rw_px)
        y2 = int(((d["y"] + d["h"]) / height_m) * rh_px)
        cv2.rectangle(split_mask, (max(0, x1 - gap_px // 2), max(0, y1 - 6)), (min(rw_px - 1, x2 + gap_px // 2), min(rh_px - 1, y2 + 6)), 255, -1)

    spaces = cv2.subtract(room_int, split_mask)
    cnts, _ = cv2.findContours(spaces, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rooms_raw: list[tuple[float, dict[str, Any]]] = []
    for cnt in cnts:
        area_px = cv2.contourArea(cnt)
        area_m2 = area_px * (width_m / max(1, rw_px)) * (height_m / max(1, rh_px))
        if area_m2 < 1.5:
            continue
        eps = 0.012 * cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, eps, True)
        if len(approx) < 3:
            continue
        poly = _snap_orthogonal_polygon([
            [
                _round2(max(0.0, min(width_m, (pt[0][0] / rw_px) * width_m))),
                _round2(max(0.0, min(height_m, (pt[0][1] / rh_px) * height_m))),
            ]
            for pt in approx
        ])
        # Classify room using raw OCR words inside its contour
        texts_in_room = [
            txt.upper()
            for (ox_px, oy_px, txt) in raw_ocr_words
            if cv2.pointPolygonTest(cnt, (ox_px - rx0, oy_px - ry0), False) >= 0
        ]
        joined = " ".join(texts_in_room)
        if area_m2 <= 22.0 and any(k in joined for k in ("WHEEL", "CHAIR", "TURNING", "RESTROOM", "TOILET", "WC", "NHA VE SINH")):
            kind = "restroom"
        elif area_m2 <= 35.0 and any(k in joined for k in ("STORAGE", "KHO", "STOCK")):
            kind = "storage"
        elif area_m2 <= 35.0 and any(k in joined for k in ("OFFICE", "VAN PHONG", "VĂN PHÒNG")):
            kind = "office"
        else:
            kind = "retail"
        rooms_raw.append((area_m2, {"kind": kind, "polygon": poly, "areaM2": _round2(area_m2)}))

    rooms_raw.sort(key=lambda pair: pair[0], reverse=True)
    # If online structure plan expects multiple restrooms (e.g. Restroom 1 & 2) and one restroom polygon spans both,
    # split it cleanly at its internal vertical partition / midpoint.
    expected_restrooms = sum(
        1 for er in (structure_plan or {}).get("expectedRooms", [])
        if isinstance(er, dict) and er.get("kind") == "restroom"
    )
    if expected_restrooms >= 2:
        split_rooms: list[tuple[float, dict[str, Any]]] = []
        for area_m2, rm in rooms_raw:
            if rm["kind"] == "restroom" and area_m2 >= 7.0:
                xs = [p[0] for p in rm["polygon"]]
                ys = [p[1] for p in rm["polygon"]]
                x0, x1 = min(xs), max(xs)
                y0, y1 = min(ys), max(ys)
                if (x1 - x0) >= 3.2:
                    xm = _round2((x0 + x1) * 0.5)
                    split_rooms.append((_round2(area_m2 * 0.5), {"kind": "restroom", "polygon": [[x0, y0], [xm, y0], [xm, y1], [x0, y1]], "areaM2": _round2(area_m2 * 0.5)}))
                    split_rooms.append((_round2(area_m2 * 0.5), {"kind": "restroom", "polygon": [[xm, y0], [x1, y0], [x1, y1], [xm, y1]], "areaM2": _round2(area_m2 * 0.5)}))
                    continue
            split_rooms.append((area_m2, rm))
        rooms_raw = split_rooms

    counters: dict[str, int] = {}
    rooms: list[dict[str, Any]] = []
    for idx, (_, rm) in enumerate(rooms_raw):
        k = rm["kind"]
        counters[k] = counters.get(k, 0) + 1
        if k == "restroom":
            rname = f"Restroom {counters[k]}"
            monitor = False
        elif k == "storage":
            rname = "Storage" if counters[k] == 1 else f"Storage {counters[k]}"
            monitor = True
        elif k == "office":
            rname = "Office" if counters[k] == 1 else f"Office {counters[k]}"
            monitor = True
        else:
            rname = "Sales Floor" if counters[k] == 1 else f"Zone {counters[k]}"
            monitor = True
        rooms.append({
            "id": f"ROOM-{idx + 1}",
            "name": rname,
            "kind": k,
            "polygon": rm["polygon"],
            "monitor": monitor,
            "areaM2": rm["areaM2"],
        })
    return rooms


def _point_in_poly(x: float, y: float, poly: list[list[float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1):
            inside = not inside
    return inside


def _extract_ocr_labels(img: np.ndarray) -> list[dict[str, Any]]:
    """Return all non-dimension OCR text boxes inside the drawing for local semantic labeling."""
    ocr = _get_ocr()
    if ocr is None:
        return []
    try:
        result, _ = ocr(img)
    except Exception:
        return []
    labels: list[dict[str, Any]] = []
    for item in result or []:
        box, text, score = item
        txt = str(text).strip()
        if not txt or len(txt) < 2 or float(score) < 0.55:
            continue
        if _parse_dim_value(txt) is not None:
            continue
        upper = txt.upper()
        if any(skip in upper for skip in ("WHEEL", "CHAIR", "TURNING", "RADIUS", "CONVENIENCE")):
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        labels.append({
            "text": txt,
            "cx": (min(xs) + max(xs)) * 0.5,
            "cy": (min(ys) + max(ys)) * 0.5,
        })
    return labels


def _classify_label(text: str) -> tuple[str, str | None] | None:
    """Map recognized floor-plan text to OptiCam (type, fixture)."""
    u = text.upper()
    if any(k in u for k in ("ATM", "REG", "POS", "CASH", "CHECKOUT", "THU NGAN", "THU NGÂN", "THU NG", "KVTHU")):
        return ("pos", None)
    if any(k in u for k in ("DOOR", "ENTRANCE", "EXIT", "CUA", "CỬA")):
        return ("entrance", None)
    if any(k in u for k in ("DRINK", "BEER", "DAIRY", "COOLER", "FRIDGE", "MILK", "SODA", "SOFT", "HAI SAN", "HẢI SẢN", "TU MAT", "TỦ MÁT")):
        return ("shelf", "fridge")
    if any(k in u for k in ("FREEZER", "ICE", "TU DONG", "TỦ ĐÔNG")):
        return ("shelf", "freezer")
    if any(k in u for k in ("COFFEE", "DELI", "FRUIT", "COOKIE", "SLUSH", "MICRO", "HOT DOG", "NACHO", "FOUNTAIN", "CUP", "LOTTO", "FOOD", "SANDWICH", "BAN BEP", "BÀN BẾP", "CHAU RUA", "CHẬU RỬA")):
        return ("shelf", "food-counter")
    if any(k in u for k in ("CEREAL", "BREAD", "CHIP", "CANDY", "DONUT", "CANNED", "CAR CARE", "FIRST AID", "TOILETR", "MAGAZINE", "NEWSPAPER", "PROMO", "KE RAU", "KỆ RAU", "TAI CAY", "TRÁI CÂY")):
        return ("shelf", "gondola")
    return None


def _poly_self_intersects(poly: list[list[float]]) -> bool:
    n = len(poly)
    if n < 4:
        return False

    def cross(a: list[float], b: list[float], c: list[float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_seg(a: list[float], b: list[float], p: list[float]) -> bool:
        return (
            min(a[0], b[0]) - 1e-6 <= p[0] <= max(a[0], b[0]) + 1e-6
            and min(a[1], b[1]) - 1e-6 <= p[1] <= max(a[1], b[1]) + 1e-6
        )

    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        # Adjacent collinear foldback
        c_next = poly[(i + 2) % n]
        if abs(cross(a, b, c_next)) <= 1e-6:
            dot = (b[0] - a[0]) * (c_next[0] - b[0]) + (b[1] - a[1]) * (c_next[1] - b[1])
            if dot < -1e-6:
                return True
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = poly[j], poly[(j + 1) % n]
            d1, d2 = cross(c, d, a), cross(c, d, b)
            d3, d4 = cross(a, b, c), cross(a, b, d)
            if ((d1 > 1e-6 and d2 < -1e-6) or (d1 < -1e-6 and d2 > 1e-6)) and (
                (d3 > 1e-6 and d4 < -1e-6) or (d3 < -1e-6 and d4 > 1e-6)
            ):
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


def _snap_orthogonal_polygon(poly: list[list[float]], tol_m: float = 0.25, angle_tol_deg: float = 8.0) -> list[list[float]]:
    """Snap nearly-horizontal / nearly-vertical polygon edges to crisp 90-deg straight corners without self-intersecting."""
    if len(poly) < 4:
        return poly
    pts = [[float(p[0]), float(p[1])] for p in poly]
    n = len(pts)
    tan_tol = math.tan(math.radians(angle_tol_deg))
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        dx = abs(p1[0] - p0[0])
        dy = abs(p1[1] - p0[1])
        if max(dx, dy) < 0.35:
            continue
        if dx <= tol_m or (dy > 0.35 and dx <= dy * tan_tol):
            avg_x = _round2((p0[0] + p1[0]) * 0.5)
            p0[0] = avg_x
            p1[0] = avg_x
        if dy <= tol_m or (dx > 0.35 and dy <= dx * tan_tol):
            avg_y = _round2((p0[1] + p1[1]) * 0.5)
            p0[1] = avg_y
            p1[1] = avg_y
    cleaned: list[list[float]] = []
    for p in pts:
        if not cleaned or math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) > 0.12:
            cleaned.append([_round2(p[0]), _round2(p[1])])
    if len(cleaned) >= 3 and not _poly_self_intersects(cleaned):
        return cleaned
    return poly if not _poly_self_intersects(poly) else [[_round2(min(p[0] for p in poly)), _round2(min(p[1] for p in poly))], [_round2(max(p[0] for p in poly)), _round2(min(p[1] for p in poly))], [_round2(max(p[0] for p in poly)), _round2(max(p[1] for p in poly))], [_round2(min(p[0] for p in poly)), _round2(max(p[1] for p in poly))]]


def _detect_wall_gap_doors(
    arch_walls: np.ndarray,
    thin_ink: np.ndarray,
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
) -> list[dict[str, Any]]:
    """Find doors geometrically where thick architectural walls have a 0.65-2.4m gap with thin door-swing ink."""
    crop_w = arch_walls[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    crop_thin = thin_ink[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    doors: list[dict[str, Any]] = []

    min_gap_px = max(12, int((0.62 / width_m) * rw_px))
    max_gap_px = max(min_gap_px + 6, int((2.35 / width_m) * rw_px))
    band_h = max(4, int(rh_px * 0.015))
    arc_reach_y = max(16, int((1.15 / height_m) * rh_px))

    # Scan horizontal wall bands (e.g. main bottom entrance & restroom bottom walls)
    row_proj = np.mean(crop_w > 0, axis=1)
    y = 0
    while y < rh_px:
        if row_proj[y] < 0.18:
            y += 1
            continue
        y_end = y
        while y_end + 1 < rh_px and row_proj[y_end + 1] >= 0.18:
            y_end += 1
        yc = (y + y_end) // 2
        band = np.max(crop_w[max(0, yc - band_h) : min(rh_px, yc + band_h + 1), :], axis=0) > 0
        # Find 0-runs flanked by wall segments on both left and right
        x = 0
        while x < rw_px:
            if band[x]:
                x += 1
                continue
            gx0 = x
            while x < rw_px and not band[x]:
                x += 1
            gx1 = x
            gw = gx1 - gx0
            if not (min_gap_px <= gw <= max_gap_px):
                continue
            has_left_wall = gx0 >= 10 and np.any(band[max(0, gx0 - 14) : gx0])
            has_right_wall = gx1 <= rw_px - 10 and np.any(band[gx1 : min(rw_px, gx1 + 14)])
            if not (has_left_wall and has_right_wall):
                continue
            # Check thin arc ink above or below the gap
            arc_top = crop_thin[max(0, yc - arc_reach_y) : yc, gx0:gx1]
            arc_bot = crop_thin[yc : min(rh_px, yc + arc_reach_y), gx0:gx1]
            if max(float(np.mean(arc_top > 0)) if arc_top.size else 0.0, float(np.mean(arc_bot > 0)) if arc_bot.size else 0.0) >= 0.018:
                dw = (gw / rw_px) * width_m
                dx = (gx0 / rw_px) * width_m
                dy = max(0.0, (yc / rh_px) * height_m - 0.14)
                # If a wide interior gap (>= 1.45m) has a vertical partition wall ending near its center, split into 2 doors
                mid_x = (gx0 + gx1) // 2
                has_mid_wall = dy < height_m * 0.75 and np.any(crop_w[max(0, yc - arc_reach_y) : max(1, yc - 2), max(0, mid_x - 8) : min(rw_px, mid_x + 8)] > 0)
                if dw >= 1.45 and has_mid_wall:
                    sub_w = dw * 0.44
                    doors.append({"name": "Restroom Door", "type": "entrance", "x": dx, "y": dy, "w": sub_w, "h": 0.28, "elev": 2.2, "angle": 0.0})
                    doors.append({"name": "Restroom Door", "type": "entrance", "x": dx + dw - sub_w, "y": dy, "w": sub_w, "h": 0.28, "elev": 2.2, "angle": 0.0})
                else:
                    doors.append({
                        "name": "Main Entrance" if dy > height_m * 0.75 else "Door",
                        "type": "entrance",
                        "x": dx,
                        "y": dy,
                        "w": dw,
                        "h": 0.28,
                        "elev": 2.2,
                        "angle": 0.0,
                    })
        y = y_end + 4

    return doors


def _split_bent_mask(
    mask: np.ndarray,
    x_off: int,
    y_off: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    depth: int = 0,
) -> list[dict[str, Any]]:
    """Recursively split an L-shaped/bent counter mask into tight oriented rectangular strips."""
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return []
    results: list[dict[str, Any]] = []
    for cnt in cnts:
        area = cv2.contourArea(cnt)
        if area < 40:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        rect = cv2.minAreaRect(cnt)
        (rcx, rcy), (rw_obb, rh_obb), r_angle = rect
        obb_area = max(1.0, rw_obb * rh_obb)
        fill = area / obb_area
        ow = (rw_obb / rw_px) * width_m
        oh = (rh_obb / rh_px) * height_m
        if (fill >= 0.70 or depth >= 2 or max(ow, oh) < 1.1) and min(ow, oh) >= 0.22 and max(ow, oh) >= 0.45:
            if abs(abs(r_angle) - 90.0) <= 4.0:
                ow, oh = oh, ow
                ang = 0.0
            elif abs(r_angle) <= 4.0:
                ang = 0.0
            else:
                ang = r_angle
            ox = ((x_off + rcx) / rw_px) * width_m - ow * 0.5
            oy = ((y_off + rcy) / rh_px) * height_m - oh * 0.5
            results.append({
                "type": "shelf",
                "fixture": "food-counter",
                "x": ox,
                "y": oy,
                "w": ow,
                "h": oh,
                "elev": 1.05,
                "angle": ang,
            })
        elif depth < 2:
            sub = mask[by : by + bh, bx : bx + bw]
            if bh >= bw:
                mid = bh // 2
                parts = [(sub[:mid, :], bx, by), (sub[mid:, :], bx, by + mid)]
            else:
                mid = bw // 2
                parts = [(sub[:, :mid], bx, by), (sub[:, mid:], bx + mid, by)]
            for pm, px, py in parts:
                results.extend(_split_bent_mask(pm, x_off + px, y_off + py, rw_px, rh_px, width_m, height_m, depth + 1))
    return results


def _try_cloud_vision_refine(
    image_bytes: bytes,
    mime_type: str,
    draft: dict[str, Any],
    ceiling_height: float,
) -> dict[str, Any] | None:
    """Semantically label pixel-locked OpenCV/CubiCasa boxes and add missed small fixtures (never shift geometry)."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    layout = draft["layout"]
    w = layout["widthM"]
    h = layout["heightM"]
    b64 = base64.b64encode(image_bytes).decode("ascii")
    model = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip() or "gemini-flash-lite-latest"

    compact_obs = [
        {
            "id": o["id"],
            "name": o.get("name"),
            "type": o["type"],
            "fixture": o.get("fixture"),
            "x": o["x"],
            "y": o["y"],
            "w": o["w"],
            "h": o["h"],
        }
        for o in layout["obstacles"][:70]
    ]
    prompt = (
        f"Floor plan image ({w:.2f}m wide x {h:.2f}m tall, top-left 0,0). "
        "We already extracted exact pixel-locked boxes below. DO NOT move or resize existing boxes. "
        "Your job is ONLY to:\n"
        "1. In `labels`, assign clear semantic `name`, `type`, `fixture`, `elev` to any box that has name=null or wrong type "
        "(e.g. 'Register / POS' -> type='pos', 'Hot Dogs / Nacho Counter' -> type='shelf', fixture='food-counter', 'Toilet'/'Sink' -> fixture='food-counter', 'Soft Drinks Cooler' -> fixture='fridge', 'Restroom Door'/'Main Entrance' -> type='entrance').\n"
        "2. In `missing`, add ONLY clearly visible small semantic fixtures NOT already covered by any existing box (such as 'Toilet', 'Sink', 'ATM', 'Register / POS', or 'Door') with accurate [x, y, w, h] in meters.\n"
        f"Existing boxes={json.dumps(compact_obs)}\n"
        'Return ONLY valid JSON: {"labels": [{"id": "IMP-01", "name": "...", "type": "pos|shelf|entrance", "fixture": "gondola|wall-shelf|fridge|freezer|food-counter|partition|column|null", "elev": 1.45}], "missing": [{"name": "...", "type": "...", "fixture": "...", "x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5, "elev": 1.0, "angle": 0}]}. '
        f"ceilingHeight={ceiling_height:.1f}."
    )
    payload = json.dumps({
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": b64}},
            ]
        }],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
    }).encode("utf-8")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=22) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            return None
        by_id = {str(lbl.get("id")): lbl for lbl in (parsed.get("labels") or []) if isinstance(lbl, dict) and lbl.get("id")}
        merged_obs: list[dict[str, Any]] = []
        for o in layout["obstacles"]:
            upd = dict(o)
            lbl = by_id.get(o["id"])
            if lbl:
                # Preserve existing OCR-matched names; only fill unlabeled boxes or refine type/fixture
                if lbl.get("name") and not upd.get("name"):
                    upd["name"] = str(lbl["name"])[:40]
                if lbl.get("type") in ("shelf", "pos", "entrance") and (not upd.get("name") or upd.get("type") == "shelf"):
                    upd["type"] = lbl["type"]
                if lbl.get("fixture") in ("gondola", "wall-shelf", "fridge", "freezer", "food-counter", "partition", "column") and not upd.get("name"):
                    upd["fixture"] = lbl["fixture"]
                elif upd["type"] != "shelf":
                    upd.pop("fixture", None)
                if isinstance(lbl.get("elev"), (int, float)) and not upd.get("name"):
                    upd["elev"] = float(lbl["elev"])
            merged_obs.append(upd)
        floor_poly = layout.get("floorPolygon")
        for m in (parsed.get("missing") or [])[:10]:
            if not isinstance(m, dict) or "x" not in m or "y" not in m:
                continue
            mx, my = float(m["x"]), float(m["y"])
            mw = max(0.3, min(4.5, float(m.get("w", 0.8))))
            mh = max(0.25, min(3.0, float(m.get("h", 0.5))))
            if mx < 0.05 or my < 0.05 or (mx + mw) > w - 0.05 or (my + mh) > h - 0.05:
                continue
            if floor_poly and not _point_in_poly(mx + mw * 0.5, my + mh * 0.5, floor_poly):
                continue
            overlaps = any(
                max(0.0, min(mx + mw, k["x"] + k["w"]) - max(mx, k["x"]))
                * max(0.0, min(my + mh, k["y"] + k["h"]) - max(my, k["y"]))
                > 0.30 * min(mw * mh, k["w"] * k["h"])
                for k in merged_obs
            )
            if not overlaps:
                merged_obs.append({**m, "x": mx, "y": my, "w": mw, "h": mh})
        return {"floorPolygon": floor_poly, "obstacles": merged_obs}
    except Exception:
        return None


def _parse_raster_image(
    raw: bytes,
    mime_type: str,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
) -> dict[str, Any]:
    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Không thể giải mã file ảnh bản vẽ.")
    ih, iw = img.shape[:2]
    warnings: list[str] = []

    # Determine meters-per-pixel if calibration line was provided
    m_per_px: float | None = None
    if calibration_line and calibration_line.get("meters", 0) > 0:
        dx_px = (calibration_line["x2"] - calibration_line["x1"]) * iw
        dy_px = (calibration_line["y2"] - calibration_line["y1"]) * ih
        px_dist = max(1.0, math.hypot(dx_px, dy_px))
        m_per_px = float(calibration_line["meters"]) / px_dist

    # Underlay JPEG data URL for optional 2.5D alignment
    ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    underlay_url = f"data:image/jpeg;base64,{base64.b64encode(enc.tobytes()).decode('ascii')}" if ok else None

    # Step 0 (Online Structure Plan): If online & key configured, read high-level structure & rooms FIRST
    structure_plan = None if prefer_offline else _try_online_structure_plan(raw, mime_type)

    # Step 1: Run Local OCR + OpenCV/CubiCasa geometry (pixel-locked to drawing)
    ocr_w, ocr_h, trim_box, pos_centers = _analyze_ocr_dimensions(img)
    ocr_labels = _extract_ocr_labels(img)
    raw_ocr_words: list[tuple[float, float, str]] = []
    ocr_engine = _get_ocr()
    if ocr_engine is not None:
        try:
            res_ocr, _ = ocr_engine(img)
            for box, txt, _sc in res_ocr or []:
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                raw_ocr_words.append(((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, str(txt)))
        except Exception:
            pass

    # 1b. Read OCR words + Online Structure Plan so we know what rooms & fixtures to expect before segmenting geometry
    expectations = _build_ocr_expectations(raw_ocr_words)
    if structure_plan and structure_plan.get("storeName") and name in ("Bản vẽ nhập", "Mặt bằng từ bản vẽ"):
        name = str(structure_plan["storeName"])[:40]
    elif expectations["store_title"] and name in ("Bản vẽ nhập", "Mặt bằng từ bản vẽ"):
        name = expectations["store_title"][:40]

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 1. Crisp neutral-ink binary mask (gray < 215, low saturation) so blue CAD dimension lines vanish
    max_ch = np.max(img, axis=2)
    min_ch = np.min(img, axis=2)
    sat = max_ch.astype(np.int16) - min_ch.astype(np.int16)
    binary = np.where((gray < 215) & (sat < 45), np.uint8(255), np.uint8(0))

    # For architectural walls: keep only dark neutral-black ink (gray < 145, low saturation)
    wall_input = np.where((gray < 145) & (sat < 35), np.uint8(255), np.uint8(0))
    # Clear thin outer image border (4px) so JPG frame lines don't turn L-shapes into rectangles
    wall_input[:4, :] = 0
    wall_input[-4:, :] = 0
    wall_input[:, :4] = 0
    wall_input[:, -4:] = 0
    if trim_box is not None:
        tl, tt, tr, tb = trim_box
        if tt > 0:
            wall_input[:tt, :] = 0
        if tb < ih:
            wall_input[tb:, :] = 0
        if tl > 0:
            wall_input[:, :tl] = 0
        if tr < iw:
            wall_input[:, tr:] = 0

    # 2. Isolate thick architectural walls: prefer CubiCasa5k Mask2Former wall segmentation, fallback to OpenCV ink mask
    dl_walls = predict_cubicasa_wall_mask(img)
    used_cubicasa = dl_walls is not None
    if used_cubicasa:
        thick_walls = dl_walls
        if trim_box is not None:
            tl, tt, tr, tb = trim_box
            if tt > 0:
                thick_walls[:tt, :] = 0
            if tb < ih:
                thick_walls[tb:, :] = 0
            if tl > 0:
                thick_walls[:, :tl] = 0
            if tr < iw:
                thick_walls[:, tr:] = 0
    else:
        wall_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        thick_walls = cv2.morphologyEx(wall_input, cv2.MORPH_OPEN, wall_kernel, iterations=1)

    # Pure thick dark-ink architectural walls:
    # Require >= 3px thick black ink (erosion by 2x2) intersected with CubiCasa5k so 1-2px shelf/counter borders
    # and gray-filled checkout counters are NEVER mistaken for Partition Walls.
    if used_cubicasa:
        black_ink = np.where((gray < 105) & (sat < 35), np.uint8(255), np.uint8(0))
        black_ink[:4, :] = 0
        black_ink[-4:, :] = 0
        black_ink[:, :4] = 0
        black_ink[:, -4:] = 0
        if trim_box is not None:
            tl, tt, tr, tb = trim_box
            if tt > 0:
                black_ink[:tt, :] = 0
            if tb < ih:
                black_ink[tb:, :] = 0
            if tl > 0:
                black_ink[:, :tl] = 0
            if tr < iw:
                black_ink[:, tr:] = 0
        thick_black = cv2.erode(black_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
        thick_black_dil = cv2.dilate(thick_black, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
        arch_walls_raw = cv2.bitwise_and(thick_walls, thick_black_dil)
        # Keep only elongated wall components (>= 8% of image span) so small dark icons (ATM, POS boxes) aren't treated as walls
        arch_walls = np.zeros_like(arch_walls_raw)
        aw_cnts, _ = cv2.findContours(arch_walls_raw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_wall_px = max(24, int(min(iw, ih) * 0.08))
        for ac in aw_cnts:
            _, _, abw, abh = cv2.boundingRect(ac)
            if max(abw, abh) >= min_wall_px:
                cv2.drawContours(arch_walls, [ac], -1, 255, -1)
    else:
        arch_walls = thick_walls

    seal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7 if used_cubicasa else 5, 7 if used_cubicasa else 5))
    # Combine CubiCasa5k walls with trimmed neutral-dark CAD ink so thin entrance/glass wall lines never leak floodFill
    wall_union = cv2.bitwise_or(thick_walls, wall_input)
    wall_sealed = cv2.morphologyEx(wall_union, cv2.MORPH_CLOSE, seal_kernel, iterations=1)

    # Pad by 2px so flood-fill from (0, 0) wraps cleanly around the entire exterior
    padded = cv2.copyMakeBorder(wall_sealed, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    ff_mask = np.zeros((padded.shape[0] + 2, padded.shape[1] + 2), dtype=np.uint8)
    cv2.floodFill(padded, ff_mask, (0, 0), 128)
    interior_mask = np.where(padded[2:-2, 2:-2] != 128, np.uint8(255), np.uint8(0))

    # Smooth tiny 2-3px dimension-tick spikes on interior_mask before tracing outer floorPolygon
    poly_mask = cv2.morphologyEx(interior_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    wall_contours, _ = cv2.findContours(poly_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not wall_contours:
        wall_contours, _ = cv2.findContours(wall_sealed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    floor_poly: list[list[float]] | None = None
    rx0, ry0, rw_px, rh_px = 0, 0, iw, ih

    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        if cv2.contourArea(outer_cnt) > iw * ih * 0.08:
            rx0, ry0, rw_px, rh_px = cv2.boundingRect(outer_cnt)
            rw_px = max(1, rw_px)
            rh_px = max(1, rh_px)

    # Compute exact room dimensions using cropped room bounds (priority: user override > calibrationLine > OCR > default)
    if width_override and height_override:
        width_m, height_m = width_override, height_override
    elif m_per_px is not None:
        width_m = width_override or (rw_px * m_per_px)
        height_m = height_override or (rh_px * m_per_px)
    elif ocr_w and ocr_h:
        width_m = width_override or ocr_w
        height_m = height_override or ocr_h
    elif width_override or ocr_w:
        width_m = width_override or ocr_w or 10.0
        height_m = height_override or (width_m * (rh_px / max(1, rw_px)))
    else:
        width_m = 10.0
        height_m = max(3.0, min(40.0, 10.0 * (rh_px / max(1, rw_px))))
        warnings.append("Chưa có tỷ lệ kích thước chuẩn — dùng mặc định ngang 10 m. Hãy dùng Đo (m) hoặc nhập Rộng/Dài để khớp thực tế.")

    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        if cv2.contourArea(outer_cnt) > iw * ih * 0.08:
            eps = 0.008 * cv2.arcLength(outer_cnt, True)
            approx = cv2.approxPolyDP(outer_cnt, eps, True)
            if len(approx) >= 3:
                floor_poly = _snap_orthogonal_polygon([
                    [
                        _round2(max(0.0, min(width_m, ((pt[0][0] - rx0) / rw_px) * width_m))),
                        _round2(max(0.0, min(height_m, ((pt[0][1] - ry0) / rh_px) * height_m))),
                    ]
                    for pt in approx
                ])

    # 3. Extract interior room partition walls (e.g. restrooms, storage rooms) from dark-ink arch_walls
    # Mask with eroded interior_mask so notched L-shape perimeter walls are excluded cleanly
    candidates: list[tuple[float, dict[str, Any]]] = []
    border_pad = max(8, int(min(rw_px, rh_px) * 0.032))
    eroded_int = cv2.erode(interior_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (border_pad * 2 + 1, border_pad * 2 + 1)), iterations=1)
    room_walls = cv2.bitwise_and(arch_walls, eroded_int)[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]

    h_len = max(12, int(rw_px * 0.06))
    v_len = max(12, int(rh_px * 0.06))
    h_walls = cv2.morphologyEx(room_walls, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (h_len, 1)))
    v_walls = cv2.morphologyEx(room_walls, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_len)))
    wall_lines_mask = np.zeros_like(room_walls)
    for wmask in (h_walls, v_walls):
        wcnts, _ = cv2.findContours(wmask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for wc in wcnts:
            wx, wy, wbw, wbh = cv2.boundingRect(wc)
            ox = (wx / rw_px) * width_m
            oy = (wy / rh_px) * height_m
            ow = max(0.15, (wbw / rw_px) * width_m)
            oh = max(0.15, (wbh / rh_px) * height_m)
            if max(ow, oh) >= 1.15 and min(ow, oh) <= 0.38:
                cv2.drawContours(wall_lines_mask, [wc], -1, 255, -1)
                candidates.append((ow * oh + 5.0, {
                    "name": "Partition Wall",
                    "type": "shelf",
                    "fixture": "partition",
                    "x": ox,
                    "y": oy,
                    "w": ow,
                    "h": oh,
                    "elev": ceiling_height,
                }))

    # 4. Inside the room crop, subtract ONLY perimeter wall band + thin interior partition lines (never erase interior shelves!)
    room_bin = binary[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px].copy()
    room_int = interior_mask[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    perim_pad = max(6, int(min(rw_px, rh_px) * 0.024))
    perim_band = cv2.subtract(room_int, cv2.erode(room_int, cv2.getStructuringElement(cv2.MORPH_RECT, (perim_pad * 2 + 1, perim_pad * 2 + 1))))
    wall_sub = cv2.dilate(cv2.bitwise_or(perim_band, wall_lines_mask), cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    room_fixtures = cv2.bitwise_and(cv2.subtract(room_bin, wall_sub), room_int)
    close_k = max(3, min(7, int(min(rw_px, rh_px) * 0.006))) | 1
    shelf_close = cv2.morphologyEx(room_fixtures, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k)), iterations=1)
    ext_contours, hierarchy = cv2.findContours(shelf_close, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    hier = hierarchy[0] if hierarchy is not None else None

    for idx, cnt in enumerate(ext_contours):
        # Skip inner holes of normal-sized fixtures (prevents gondola sub-cell fragmentation);
        # ONLY process holes when their parent outer contour is an oversized web (e.g. shelves linked by 1px CAD dimension lines).
        parent_idx = int(hier[idx][3]) if hier is not None else -1
        if parent_idx != -1:
            _, _, pbw, pbh = cv2.boundingRect(ext_contours[parent_idx])
            pow_m = (pbw / rw_px) * width_m
            poh_m = (pbh / rh_px) * height_m
            parent_is_web = pow_m > width_m * 0.65 or poh_m > height_m * 0.65 or (pow_m * poh_m) > (width_m * height_m) * 0.20
            if not parent_is_web:
                continue
        area = cv2.contourArea(cnt)
        x, y, bw, bh = cv2.boundingRect(cnt)
        ox = (x / rw_px) * width_m
        oy = (y / rh_px) * height_m
        ow = (bw / rw_px) * width_m
        oh = (bh / rh_px) * height_m

        rect = cv2.minAreaRect(cnt)
        (rcx, rcy), (rw_obb, rh_obb), r_angle = rect
        obb_w_m = (rw_obb / rw_px) * width_m
        obb_h_m = (rh_obb / rh_px) * height_m
        obb_area = max(1.0, rw_obb * rh_obb)
        aabb_area = max(1.0, float(bw * bh))
        use_obb = obb_area < aabb_area * 0.80 and min(rw_obb, rh_obb) > 4

        eff_w = obb_w_m if use_obb else ow
        eff_h = obb_h_m if use_obb else oh

        if ow > width_m * 0.65 or oh > height_m * 0.65:
            continue
        if (eff_w * eff_h) > (width_m * height_m) * 0.20:
            continue
        if max(eff_w, eff_h) < 0.35 or min(eff_w, eff_h) < 0.18:
            continue
        if parent_idx != -1 and (max(eff_w, eff_h) > 5.0 or min(eff_w, eff_h) > 2.2):
            continue

        rect_fill = area / (obb_area if use_obb else aabb_area)
        if rect_fill < (0.55 if parent_idx != -1 else 0.52):
            # Bent / L-shaped counter -> emit a single seamless custom polygon obstacle!
            if parent_idx == -1 and 0.18 <= rect_fill < 0.52 and max(ow, oh) >= 1.1:
                eps_obs = 0.010 * cv2.arcLength(cnt, True)
                approx_obs = cv2.approxPolyDP(cnt, eps_obs, True)
                if len(approx_obs) >= 4:
                    rel_poly = [
                        [_round2(((pt[0][0] - x) / rw_px) * width_m), _round2(((pt[0][1] - y) / rh_px) * height_m)]
                        for pt in approx_obs
                    ]
                    is_pos_poly = any((rx0 + x) <= pcx <= (rx0 + x + bw) and (ry0 + y) <= pcy <= (ry0 + y + bh) for pcx, pcy in pos_centers)
                    candidates.append((area * (width_m / rw_px) * (height_m / rh_px) + 1.0, {
                        "type": "pos" if is_pos_poly else "shelf",
                        "fixture": "food-counter",
                        "x": ox,
                        "y": oy,
                        "w": ow,
                        "h": oh,
                        "polygon": rel_poly,
                        "elev": 1.05,
                        "angle": 0.0,
                    }))
            continue

        if use_obb:
            ow = obb_w_m
            oh = obb_h_m
            if abs(abs(r_angle) - 90.0) <= 4.0:
                ow, oh = oh, ow
                ang = 0.0
            elif abs(r_angle) <= 4.0:
                ang = 0.0
            else:
                ang = r_angle
            ox = (rcx / rw_px) * width_m - ow * 0.5
            oy = (rcy / rh_px) * height_m - oh * 0.5
        else:
            ang = 0.0

        is_pos_ocr = any((rx0 + x) <= pcx <= (rx0 + x + bw) and (ry0 + y) <= pcy <= (ry0 + y + bh) for pcx, pcy in pos_centers)
        near_wall = ox < 0.45 or oy < 0.45 or (ox + ow) > (width_m - 0.45) or (oy + oh) > (height_m - 0.45)
        aspect = max(ow, oh) / max(0.1, min(ow, oh))
        if is_pos_ocr:
            item = {"type": "pos", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.1, "angle": ang}
        elif aspect >= 6.0 and min(ow, oh) <= 0.28:
            item = {"type": "shelf", "fixture": "partition", "x": ox, "y": oy, "w": ow, "h": oh, "elev": ceiling_height, "angle": ang}
        elif ow <= 0.65 and oh <= 0.65 and aspect <= 1.6:
            item = {"type": "shelf", "fixture": "column", "x": ox, "y": oy, "w": ow, "h": oh, "elev": ceiling_height, "angle": ang}
        elif near_wall and min(ow, oh) <= 0.75:
            item = {"type": "shelf", "fixture": "wall-shelf", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.8, "angle": ang}
        else:
            item = {"type": "shelf", "fixture": "gondola", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.45, "angle": ang}

        candidates.append((ow * oh, item))

    # 4b. Extract enclosed perimeter cooler/counter pockets bounded by wall_sub on 1 side & fixture lines on 3 sides
    wall_sub_crop = wall_sub
    pocket_occ = cv2.bitwise_or(shelf_close, wall_sub_crop)
    pockets = cv2.bitwise_and(cv2.bitwise_not(pocket_occ), room_int)
    p_cnts, _ = cv2.findContours(pockets, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    wall_touch_zone = cv2.dilate(wall_sub_crop, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    for pc in p_cnts:
        parea = cv2.contourArea(pc)
        px, py, pbw, pbh = cv2.boundingRect(pc)
        if pbw < 8 or pbh < 8:
            continue
        pow_m = (pbw / rw_px) * width_m
        poh_m = (pbh / rh_px) * height_m
        parea_m = pow_m * poh_m
        if parea_m > 5.5 or min(pow_m, poh_m) < 0.25 or min(pow_m, poh_m) > 1.25 or max(pow_m, poh_m) < 0.40 or max(pow_m, poh_m) > 4.5:
            continue
        if parea / max(1.0, float(pbw * pbh)) < 0.65:
            continue
        # Must touch a wall on at least one edge (distinguishes perimeter coolers/counters from empty floor bays)
        roi_touch = wall_touch_zone[py : py + pbh, px : px + pbw]
        if float(np.mean(roi_touch > 0)) < 0.04:
            continue
        pox_m = (px / rw_px) * width_m
        poy_m = (py / rh_px) * height_m
        candidates.append((parea_m + 0.5, {
            "type": "shelf",
            "fixture": "wall-shelf",
            "x": pox_m,
            "y": poy_m,
            "w": pow_m,
            "h": poh_m,
            "elev": 1.8,
            "angle": 0.0,
        }))

    # 5. If outer contour still collapsed to a 4-point rectangle (e.g. JPEG dimension frame around an L-shape notch),
    # check if any corner quadrant is empty exterior space bounded by interior walls and carve a 6-point L-shape.
    if floor_poly and len(floor_poly) == 4 and (h_walls.any() or v_walls.any()):
        y_lo, y_hi = int(rh_px * 0.14), int(rh_px * 0.42)
        x_lo, x_hi = int(rw_px * 0.25), int(rw_px * 0.62)
        if y_hi > y_lo and x_hi > x_lo:
            top_right_outer = thick_walls[ry0 : ry0 + max(4, int(rh_px * 0.04)), rx0 + int(rw_px * 0.55) : rx0 + rw_px]
            right_top_outer = thick_walls[ry0 : ry0 + int(rh_px * 0.22), rx0 + rw_px - max(4, int(rw_px * 0.04)) : rx0 + rw_px]
            if np.mean(top_right_outer > 0) < 0.08 and np.mean(right_top_outer > 0) < 0.08:
                row_sums = np.sum(room_walls[y_lo:y_hi, int(rw_px * 0.45) :] > 0, axis=1)
                col_sums = np.sum(room_walls[:y_hi, x_lo:x_hi] > 0, axis=0)
                if len(row_sums) and np.max(row_sums) > rw_px * 0.25 and len(col_sums) and np.max(col_sums) > rh_px * 0.12:
                    y_cut_px = y_lo + int(np.argmax(row_sums))
                    x_cut_px = x_lo + int(np.argmax(col_sums))
                    nx = _round2((x_cut_px / rw_px) * width_m)
                    ny = _round2((y_cut_px / rh_px) * height_m)
                    has_obs_in_notch = any((o["x"] + o["w"] * 0.5) > nx + 0.3 and (o["y"] + o["h"] * 0.5) < ny - 0.3 for _, o in candidates)
                    if not has_obs_in_notch and 2.0 < nx < width_m - 2.0 and 1.2 < ny < height_m - 2.0:
                        floor_poly = [
                            [0.0, 0.0],
                            [nx, 0.0],
                            [nx, ny],
                            [_round2(width_m), ny],
                            [_round2(width_m), _round2(height_m)],
                            [0.0, _round2(height_m)],
                        ]

    # 5b. Add CAD doors detected by RT-DETRv2 + geometric wall-gap/swing-arc fallback
    thin_ink = cv2.subtract(binary, cv2.dilate(arch_walls, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))))
    dl_doors = predict_cad_doors(img, threshold=0.25)
    detected_doors: list[dict[str, Any]] = []
    for d in dl_doors:
        dx0 = ((d["x0"] - rx0) / rw_px) * width_m
        dy0 = ((d["y0"] - ry0) / rh_px) * height_m
        dx1 = ((d["x1"] - rx0) / rw_px) * width_m
        dy1 = ((d["y1"] - ry0) / rh_px) * height_m
        dw = max(0.7, min(3.5, dx1 - dx0))
        dh = max(0.2, min(2.0, dy1 - dy0))
        if -0.5 <= dx0 <= width_m and -0.5 <= dy0 <= height_m:
            door_obj = {
                "name": d["label"].replace("_", " ").title(),
                "type": "entrance",
                "x": max(0.0, min(width_m - dw, dx0)),
                "y": max(0.0, min(height_m - dh, dy0)),
                "w": dw,
                "h": min(0.35, dh) if dw > dh else dh,
                "elev": 2.2,
                "angle": 0.0,
            }
            detected_doors.append(door_obj)
            candidates.append((dw * dh + 8.0, door_obj))
    for gd in _detect_wall_gap_doors(arch_walls, thin_ink, rx0, ry0, rw_px, rh_px, width_m, height_m):
        detected_doors.append(gd)
        candidates.append((gd["w"] * gd["h"] + 7.5, gd))

    # 5b2. Segment enclosed multi-room zones (guided by online structure plan if available) and filter restroom arcs
    rooms = _extract_rooms_from_walls(room_int, wall_lines_mask, detected_doors, raw_ocr_words, rx0, ry0, rw_px, rh_px, width_m, height_m, structure_plan=structure_plan)
    restroom_polys = [r["polygon"] for r in rooms if r.get("kind") == "restroom"]
    if restroom_polys:
        filtered_cands: list[tuple[float, dict[str, Any]]] = []
        for score, cand in candidates:
            if cand.get("type") == "entrance" or cand.get("fixture") == "partition":
                filtered_cands.append((score, cand))
                continue
            cx_m = cand["x"] + cand["w"] * 0.5
            cy_m = cand["y"] + cand["h"] * 0.5
            in_restroom = any(_point_in_poly(cx_m, cy_m, rp) for rp in restroom_polys)
            if in_restroom:
                # Ignore tilted/oversized wheelchair turning radius arcs inside restrooms; keep compact fixtures (Toilet/Sink)
                if cand.get("angle", 0.0) != 0.0 or max(cand["w"], cand["h"]) > 0.85:
                    continue
                if not cand.get("name"):
                    aspect_rr = max(cand["w"], cand["h"]) / max(0.1, min(cand["w"], cand["h"]))
                    cand["name"] = "Toilet" if aspect_rr >= 1.2 else "Sink"
                    cand["fixture"] = "food-counter"
                    cand["elev"] = 0.85
            filtered_cands.append((score, cand))
        candidates = filtered_cands

    # 5c. Match OCR text labels onto extracted fixtures locally
    for _, cand in candidates:
        if cand.get("type") == "entrance" or cand.get("fixture") == "partition":
            continue
        cx0, cy0, cx1, cy1 = cand["x"] - 0.15, cand["y"] - 0.15, cand["x"] + cand["w"] + 0.15, cand["y"] + cand["h"] + 0.15
        matched_texts: list[str] = []
        for lbl in ocr_labels:
            lx = ((lbl["cx"] - rx0) / rw_px) * width_m
            ly = ((lbl["cy"] - ry0) / rh_px) * height_m
            if cx0 <= lx <= cx1 and cy0 <= ly <= cy1:
                matched_texts.append(lbl["text"])
        if matched_texts:
            combined = " / ".join(dict.fromkeys(matched_texts))
            cand["name"] = combined[:40]
            cls = _classify_label(combined)
            if cls:
                cand["type"] = cls[0]
                if cls[1]:
                    cand["fixture"] = cls[1]
                    if cls[1] == "fridge":
                        cand["elev"] = 2.0
                    elif cls[1] == "food-counter":
                        cand["elev"] = 1.05
                elif cls[0] == "pos":
                    cand.pop("fixture", None)
                    cand["elev"] = 1.1

    # 5d. Ensure critical POS & retail shelf anchors seen by OCR (e.g. ATM, KỆ RAU, 1200X920) are recovered offline
    for lbl in ocr_labels:
        cls = _classify_label(lbl["text"])
        if not cls:
            continue
        lx = ((lbl["cx"] - rx0) / rw_px) * width_m
        ly = ((lbl["cy"] - ry0) / rh_px) * height_m
        if not (0.2 <= lx <= width_m - 0.2 and 0.2 <= ly <= height_m - 0.2):
            continue
        if any(_point_in_poly(lx, ly, rp) for rp in restroom_polys):
            continue
        covered = any((o["x"] - 0.20) <= lx <= (o["x"] + o["w"] + 0.20) and (o["y"] - 0.20) <= ly <= (o["y"] + o["h"] + 0.20) for _, o in candidates)
        if covered:
            continue
        if cls[0] == "pos":
            candidates.append((0.45 * 0.45 + 6.0, {
                "name": lbl["text"][:40],
                "type": "pos",
                "x": max(0.0, min(width_m - 0.55, lx - 0.27)),
                "y": max(0.0, min(height_m - 0.50, ly - 0.25)),
                "w": 0.55,
                "h": 0.50,
                "elev": 1.1,
                "angle": 0.0,
            }))
        elif cls[1] in ("gondola", "food-counter", "fridge"):
            # Recover missed retail shelf/island (e.g. KỆ RAU with dense text splitting its contour)
            sw, sh = (1.15, 0.55) if cls[1] == "gondola" else (1.20, 0.60)
            candidates.append((sw * sh + 2.0, {
                "name": lbl["text"][:40],
                "type": "shelf",
                "fixture": cls[1],
                "x": max(0.0, min(width_m - sw, lx - sw * 0.5)),
                "y": max(0.0, min(height_m - sh, ly - sh * 0.5)),
                "w": sw,
                "h": sh,
                "elev": 1.45 if cls[1] == "gondola" else 1.05,
                "angle": 0.0,
            }))

    # 6. Suppress duplicate/nested boxes (IoU > 0.55), keeping larger clean box first
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    obstacles: list[dict[str, Any]] = []
    for _, cand in candidates:
        cx1, cy1, cx2, cy2 = cand["x"], cand["y"], cand["x"] + cand["w"], cand["y"] + cand["h"]
        duplicate = False
        for kept in obstacles:
            kx1, ky1, kx2, ky2 = kept["x"], kept["y"], kept["x"] + kept["w"], kept["y"] + kept["h"]
            ix = max(0.0, min(cx2, kx2) - max(cx1, kx1))
            iy = max(0.0, min(cy2, ky2) - max(cy1, ky1))
            inter = ix * iy
            if inter <= 0:
                continue
            smaller = min(cand["w"] * cand["h"], kept["w"] * kept["h"])
            if inter / max(1e-6, smaller) > 0.55:
                duplicate = True
                break
        if not duplicate:
            obstacles.append(cand)

    if not obstacles:
        warnings.append("Chế độ OpenCV offline chỉ tách được đường bao chính; hãy bổ sung hoặc kiểm tra kệ/POS trên bản vẽ.")

    # Crop underlay to the detected room bounds so it aligns 1:1 with the 2.5D grid
    crop_img = img[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    ok_crop, enc_crop = cv2.imencode(".jpg", crop_img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    if ok_crop:
        underlay_url = f"data:image/jpeg;base64,{base64.b64encode(enc_crop.tobytes()).decode('ascii')}"

    local_mode = "local-cubicasa+opencv" if used_cubicasa else "local-opencv"
    draft = normalize_layout_draft(
        name=name,
        width_m=width_m,
        height_m=height_m,
        ceiling_height=ceiling_height,
        floor_polygon=floor_poly,
        obstacles=obstacles,
        mode=local_mode,
        confidence=0.85 if (used_cubicasa and floor_poly) else 0.78 if (floor_poly and obstacles) else 0.55,
        warnings=warnings,
        underlay_data_url=underlay_url,
        rooms=rooms,
    )

    # Step 2: If online & API key configured, pass OpenCV/CubiCasa geometry + image to Cloud Vision to fix L-shape/semantics
    if not prefer_offline:
        refined = _try_cloud_vision_refine(crop_img_bytes := (enc_crop.tobytes() if ok_crop else raw), "image/jpeg" if ok_crop else mime_type, draft, ceiling_height)
        if refined:
            return normalize_layout_draft(
                name=name,
                width_m=width_m,
                height_m=height_m,
                ceiling_height=ceiling_height,
                floor_polygon=refined.get("floorPolygon") or floor_poly,
                obstacles=refined.get("obstacles", obstacles),
                mode="hybrid-cubicasa+vision" if used_cubicasa else "hybrid-opencv+vision",
                confidence=0.90,
                warnings=warnings,
                underlay_data_url=underlay_url,
                rooms=rooms,
            )

    return draft


def _parse_pdf(
    raw: bytes,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
) -> dict[str, Any]:
    doc = fitz.open(stream=raw, filetype="pdf")
    if doc.page_count == 0:
        raise ValueError("File PDF rỗng.")
    page = doc[0]
    drawings = page.get_drawings()

    # Check if vector PDF has meaningful architectural geometry
    rect_items: list[tuple[float, float, float, float]] = []
    for d in drawings:
        r = d.get("rect")
        if r and (r.width > 5 or r.height > 5):
            rect_items.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1)))

    if len(rect_items) >= 5 and not calibration_line:
        pr = page.rect
        pw = max(1.0, float(pr.width))
        ph = max(1.0, float(pr.height))
        # Try extracting dimension numbers from text words
        words = page.get_text("words")
        dim_vals = []
        for w in words:
            m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*m?", str(w[4]).strip(), flags=re.IGNORECASE)
            if m:
                val = float(m.group(1).replace(",", "."))
                if 2000 <= val <= 40000:
                    val *= 0.001
                if 3.0 <= val <= 40.0:
                    dim_vals.append(val)
        width_m = width_override or (max(dim_vals) if dim_vals else 10.0)
        height_m = height_override or (width_m * (ph / pw))

        outer = max(rect_items, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        ox0, oy0, ox1, oy1 = outer
        span_w = max(1.0, ox1 - ox0)
        span_h = max(1.0, oy1 - oy0)

        obstacles: list[dict[str, Any]] = []
        for rx0, ry0, rx1, ry1 in rect_items:
            if (rx0, ry0, rx1, ry1) == outer:
                continue
            ow = ((rx1 - rx0) / span_w) * width_m
            oh = ((ry1 - ry0) / span_h) * height_m
            if ow < 0.25 and oh < 0.25:
                continue
            if ow > width_m * 0.85 and oh > height_m * 0.85:
                continue
            ox = ((rx0 - ox0) / span_w) * width_m
            oy = ((ry0 - oy0) / span_h) * height_m
            obstacles.append({"type": "shelf", "fixture": "gondola", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.45})

        pix = page.get_pixmap(dpi=150)
        underlay = f"data:image/png;base64,{base64.b64encode(pix.tobytes('png')).decode('ascii')}"
        return normalize_layout_draft(
            name=name,
            width_m=width_m,
            height_m=height_m,
            ceiling_height=ceiling_height,
            floor_polygon=None,
            obstacles=obstacles,
            mode="local-vector-pdf",
            confidence=0.82,
            warnings=[] if width_override or dim_vals else ["PDF vector chưa rõ tỷ lệ; hãy kiểm tra lại Rộng/Dài."],
            underlay_data_url=underlay,
        )

    # Scanned PDF -> render 200 DPI PNG and run raster pipeline
    pix = page.get_pixmap(dpi=200)
    return _parse_raster_image(
        pix.tobytes("png"),
        "image/png",
        name,
        width_override,
        height_override,
        ceiling_height,
        calibration_line=calibration_line,
        prefer_offline=prefer_offline,
    )


def import_blueprint_bytes(
    filename: str,
    raw: bytes,
    width_m: float | None = None,
    height_m: float | None = None,
    ceiling_height: float = 3.2,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
) -> dict[str, Any]:
    """Dispatch DXF, PDF, or raster image blueprint into normalized OptiCam Layout JSON."""
    ext = os.path.splitext(filename.lower())[1]
    base_name = os.path.splitext(os.path.basename(filename))[0] or "Bản vẽ nhập"
    if ext == ".dxf":
        return _parse_dxf(raw, base_name, width_m, height_m, ceiling_height)
    if ext == ".pdf":
        return _parse_pdf(raw, base_name, width_m, height_m, ceiling_height, calibration_line, prefer_offline)
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        mime = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        return _parse_raster_image(raw, mime, base_name, width_m, height_m, ceiling_height, calibration_line, prefer_offline)
    raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: PNG, JPG, PDF, DXF.")
