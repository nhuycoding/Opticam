"""Multi-photo store reconstruction -> OptiCam Layout JSON (Cloud/GPU 3D + CPU fallback)."""

from __future__ import annotations

import base64
import json
import math
import os
import urllib.request
from typing import Any

import cv2
import numpy as np

from .blueprint import normalize_layout_draft


def _try_cloud_3d_or_vision(
    images: list[tuple[bytes, str]],
    width_m: float,
    height_m: float,
    ceiling_height: float,
    scale_hint: str,
) -> tuple[dict[str, Any] | None, str]:
    """Use external VGGT/MASt3R GPU endpoint or Gemini multi-view Vision if configured."""
    endpoint = os.getenv("OPTICAM_3D_ENDPOINT", "").strip()
    if endpoint:
        payload = json.dumps({
            "images": [{"mime": m, "b64": base64.b64encode(b).decode("ascii")} for b, m in images],
            "widthM": width_m,
            "heightM": height_m,
            "ceilingHeight": ceiling_height,
            "scaleHint": scale_hint,
        }).encode("utf-8")
        req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("obstacles"), list):
                return parsed, "cloud-3d-vggt"
        except Exception:
            pass

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None, ""

    parts: list[dict[str, Any]] = [{
        "text": (
            f"Reconstruct a top-down 2.5D retail store layout from these {len(images)} interior photos. "
            f"Room bounds: {width_m:.1f}m wide (X) x {height_m:.1f}m deep (Y), ceilingHeight={ceiling_height:.1f}m. "
            f"{scale_hint} "
            "Return ONLY valid JSON with keys: "
            '"floorPolygon": [[x,y], ...] in meters, and '
            '"obstacles": [{"type": "pos"|"entrance"|"shelf", "fixture": "gondola"|"wall-shelf"|"fridge"|"freezer"|"partition"|"column", '
            '"x": float, "y": float, "w": float, "h": float, "elev": float, "angle": 0}].'
        )
    }]
    for raw, mime in images[:6]:
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode("ascii")}})

    payload = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
    }).encode("utf-8")
    model = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip() or "gemini-flash-lite-latest"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        if isinstance(parsed, dict) and isinstance(parsed.get("obstacles"), list):
            return parsed, "cloud-multiview-vision"
    except Exception:
        return None, ""
    return None, ""


def _estimate_scale_from_photos(
    decoded: list[np.ndarray],
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    photo_scale_line: dict[str, Any] | None,
) -> tuple[float, float, str, list[str]]:
    warnings: list[str] = []
    if width_override and height_override:
        return width_override, height_override, f"User dimensions {width_override:.1f}x{height_override:.1f}m", warnings

    if photo_scale_line and photo_scale_line.get("meters", 0) > 0:
        idx = int(photo_scale_line.get("imageIndex", 0))
        img = decoded[max(0, min(len(decoded) - 1, idx))]
        ih, iw = img.shape[:2]
        dx = (float(photo_scale_line["x2"]) - float(photo_scale_line["x1"])) * iw
        dy = (float(photo_scale_line["y2"]) - float(photo_scale_line["y1"])) * ih
        frac = max(0.05, math.hypot(dx, dy) / max(1.0, math.hypot(iw, ih)))
        est_span = max(4.0, min(28.0, float(photo_scale_line["meters"]) / frac))
        w = width_override or round(est_span, 1)
        h = height_override or round(max(4.0, est_span * 0.7), 1)
        return w, h, f"Calibrated from photo line ({photo_scale_line['meters']}m)", warnings

    # Anchor via ceiling height heuristic
    w = width_override or round(max(6.0, ceiling_height * 2.8), 1)
    h = height_override or round(max(5.0, ceiling_height * 2.0), 1)
    warnings.append(
        f"Ước lượng kích thước từ cao độ trần {ceiling_height:.1f} m (~{w} × {h} m). "
        "Hãy nhập Rộng/Dài hoặc vẽ 1 đoạn chuẩn trên ảnh để tăng độ chính xác."
    )
    return w, h, f"Ceiling-height anchor {ceiling_height:.1f}m", warnings


def import_photos_bytes(
    files: list[tuple[str, bytes]],
    width_m: float | None = None,
    height_m: float | None = None,
    ceiling_height: float = 3.2,
    photo_scale_line: dict[str, Any] | None = None,
    prefer_offline: bool = False,
) -> dict[str, Any]:
    """Reconstruct an OptiCam Layout draft from 1..20 user store photos."""
    if not files:
        raise ValueError("Cần ít nhất 1 ảnh chụp cửa hàng để tái tạo mô hình.")

    decoded: list[np.ndarray] = []
    encoded_pairs: list[tuple[bytes, str]] = []
    for fname, raw in files[:20]:
        arr = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            continue
        decoded.append(img)
        ext = os.path.splitext(fname.lower())[1]
        mime = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        encoded_pairs.append((raw, mime))

    if not decoded:
        raise ValueError("Không thể giải mã các file ảnh đã tải lên.")

    w, h, scale_hint, warnings = _estimate_scale_from_photos(
        decoded, width_m, height_m, ceiling_height, photo_scale_line
    )

    if not prefer_offline:
        cloud_data, cloud_mode = _try_cloud_3d_or_vision(encoded_pairs, w, h, ceiling_height, scale_hint)
        if cloud_data:
            return normalize_layout_draft(
                name="Mặt bằng tái tạo từ ảnh",
                width_m=w,
                height_m=h,
                ceiling_height=ceiling_height,
                floor_polygon=cloud_data.get("floorPolygon"),
                obstacles=cloud_data.get("obstacles", []),
                mode=cloud_mode,
                confidence=0.84,
                warnings=warnings,
            )

    # Local CPU fallback: extract edge/structure density across uploaded views into a clean editable draft
    warnings.append(
        "Đang dùng chế độ CPU offline (không có GPU 3D / Cloud API): hệ thống dựng khung bố cục sơ bộ từ cấu trúc ảnh để bạn tinh chỉnh nhanh trên 2.5D."
    )
    obstacles: list[dict[str, Any]] = [
        {"id": "IMP-DOOR", "type": "entrance", "x": round(w * 0.4, 2), "y": 0.0, "w": 1.6, "h": 0.25, "elev": 2.2},
        {"id": "IMP-POS", "type": "pos", "x": 0.4, "y": 0.8, "w": min(2.2, w * 0.28), "h": 0.9, "elev": 1.1},
    ]

    # Estimate shelf density from lower-half vertical edges across photos
    edge_scores: list[float] = []
    for img in decoded:
        ih, iw = img.shape[:2]
        roi = cv2.cvtColor(img[ih // 3 :, :], cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(roi, 60, 150)
        edge_scores.append(float(np.mean(edges > 0)))
    avg_density = sum(edge_scores) / len(edge_scores)
    aisle_count = 1 if w < 6.5 else 2 if w < 10.5 else 3
    shelf_len = max(1.8, round(h * (0.42 if avg_density < 0.08 else 0.52), 2))
    for i in range(aisle_count):
        gx = round(w * (0.28 + i * (0.55 / max(1, aisle_count))), 2)
        if gx + 0.8 < w - 0.5:
            obstacles.append({
                "id": f"IMP-GOND-{i + 1}",
                "type": "shelf",
                "fixture": "gondola",
                "x": gx,
                "y": round(h * 0.3, 2),
                "w": 0.9,
                "h": shelf_len,
                "elev": 1.45,
            })
    obstacles.append({
        "id": "IMP-WALL-1",
        "type": "shelf",
        "fixture": "wall-shelf",
        "x": round(w - 0.5, 2),
        "y": round(h * 0.2, 2),
        "w": 0.45,
        "h": max(2.0, round(h * 0.55, 2)),
        "elev": 1.8,
    })

    return normalize_layout_draft(
        name="Mặt bằng từ ảnh chụp",
        width_m=w,
        height_m=h,
        ceiling_height=ceiling_height,
        floor_polygon=None,
        obstacles=obstacles,
        mode="local-cpu-approx",
        confidence=0.55,
        warnings=warnings,
    )
