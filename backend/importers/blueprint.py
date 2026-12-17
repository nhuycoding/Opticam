"""Unified blueprint importer facade supporting DXF, Vector/Scanned/Multi-Page PDF, SVG, and Raster images."""

from __future__ import annotations

import math
import os
from typing import Any, Callable

from .classify import ROOM_PROFILES, _classify_label, _strip_accents_upper, classify_label
from .dxf_parser import _dxf_unit_scale, _parse_dxf
from .ingest import normalize_crop_box, preview_blueprint_bytes, remap_calibration_line
from .normalize import (
    DEFAULT_ELEV,
    VALID_FIXTURES,
    _dist_point_to_poly_boundary,
    _point_in_poly,
    _round2,
    normalize_layout_draft,
)
from .raster import (
    _align_and_validate_fixtures,
    _extract_rooms_from_walls,
    _finalize_doors_and_furniture,
    _get_ocr,
    _heal_perimeter_door_notches,
    _parse_raster_image,
    _prepare_raster_masks,
    _run_multi_angle_ocr,
    _seal_and_flood_with_fallback,
)
from .scale import _estimate_scale_ransac, _extract_area_m2_from_ocr, _parse_dim_value
from .svg_parser import _parse_svg
from .vector_pdf import _parse_pdf
from .vision import _try_cloud_vision_refine

_RASTER_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"})


def _validate_calibration_line(calibration_line: dict[str, Any] | None) -> dict[str, float] | None:
    if calibration_line is None:
        return None
    if not isinstance(calibration_line, dict):
        raise ValueError("calibrationLine phải là JSON object {x1, y1, x2, y2, meters}.")
    try:
        x1 = float(calibration_line["x1"])
        y1 = float(calibration_line["y1"])
        x2 = float(calibration_line["x2"])
        y2 = float(calibration_line["y2"])
        meters = float(calibration_line["meters"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("calibrationLine thiếu tọa độ x1, y1, x2, y2 hoặc meters.") from exc
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2, meters)):
        raise ValueError("calibrationLine chứa giá trị không hợp lệ.")
    if meters <= 0.0 or meters > 500.0:
        raise ValueError("Chiều dài calibrationLine phải nằm trong khoảng (0, 500] m.")
    if math.hypot(x2 - x1, y2 - y1) < 1e-4:
        raise ValueError("Hai điểm hiệu chỉnh calibrationLine trùng nhau.")
    if not all(0.0 <= v <= 1.0 for v in (x1, y1, x2, y2)):
        raise ValueError("Tọa độ calibrationLine phải chuẩn hóa trong [0, 1].")
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "meters": meters}


def import_blueprint_bytes(
    filename: str,
    raw: bytes,
    width_m: float | None = None,
    height_m: float | None = None,
    ceiling_height: float = 3.2,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
    page_index: int | None = None,
    crop_box: dict[str, Any] | None = None,
    vision_tier: str = "standard",
    cancel_event: Any = None,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    """Dispatch DXF, PDF, SVG, or raster blueprint into normalized OptiCam Layout JSON."""
    if not raw:
        raise ValueError("File bản vẽ rỗng.")
    if width_m is not None and (not math.isfinite(float(width_m)) or float(width_m) <= 0):
        raise ValueError("Chiều rộng widthM phải lớn hơn 0.")
    if height_m is not None and (not math.isfinite(float(height_m)) or float(height_m) <= 0):
        raise ValueError("Chiều dài heightM phải lớn hơn 0.")
    if not math.isfinite(float(ceiling_height)) or float(ceiling_height) <= 0:
        raise ValueError("Chiều cao trần ceilingHeight phải lớn hơn 0.")
    if page_index is not None and int(page_index) < 0:
        raise ValueError("pageIndex phải >= 0.")

    norm_cal = _validate_calibration_line(calibration_line)
    norm_crop = normalize_crop_box(crop_box)

    ext = os.path.splitext(filename.lower())[1]
    base_name = os.path.splitext(os.path.basename(filename))[0] or "Bản vẽ nhập"
    if progress_cb:
        progress_cb("init", 5, f"Đang khởi tạo bộ chuyển đổi cho {filename}…")

    if ext == ".dxf":
        cal_for_vec = remap_calibration_line(norm_cal, norm_crop)
        return _parse_dxf(
            raw,
            base_name,
            width_m,
            height_m,
            ceiling_height,
            calibration_line=cal_for_vec,
            crop_box=norm_crop,
            progress_cb=progress_cb,
        )
    if ext == ".pdf":
        cal_for_vec = remap_calibration_line(norm_cal, norm_crop)
        return _parse_pdf(
            raw,
            base_name,
            width_m,
            height_m,
            ceiling_height,
            calibration_line=cal_for_vec,
            prefer_offline=prefer_offline,
            page_index=page_index,
            crop_box=norm_crop,
            vision_tier=vision_tier,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
    if ext == ".svg":
        cal_for_vec = remap_calibration_line(norm_cal, norm_crop)
        return _parse_svg(
            raw,
            base_name,
            width_m,
            height_m,
            ceiling_height,
            calibration_line=cal_for_vec,
            prefer_offline=prefer_offline,
            crop_box=norm_crop,
            vision_tier=vision_tier,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
    if ext in _RASTER_EXTS:
        mime = (
            "image/png"
            if ext == ".png"
            else "image/webp"
            if ext == ".webp"
            else "image/tiff"
            if ext in (".tif", ".tiff")
            else "image/bmp"
            if ext == ".bmp"
            else "image/jpeg"
        )
        return _parse_raster_image(
            raw,
            mime,
            base_name,
            width_m,
            height_m,
            ceiling_height,
            calibration_line=norm_cal,
            prefer_offline=prefer_offline,
            crop_box=norm_crop,
            vision_tier=vision_tier,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
    raise ValueError(
        f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: PNG, JPG, WebP, BMP, TIFF, PDF, DXF, SVG."
    )


__all__ = [
    "DEFAULT_ELEV",
    "ROOM_PROFILES",
    "VALID_FIXTURES",
    "_align_and_validate_fixtures",
    "_classify_label",
    "_dist_point_to_poly_boundary",
    "_dxf_unit_scale",
    "_estimate_scale_ransac",
    "_extract_area_m2_from_ocr",
    "_extract_rooms_from_walls",
    "_finalize_doors_and_furniture",
    "_get_ocr",
    "_heal_perimeter_door_notches",
    "_parse_dim_value",
    "_parse_dxf",
    "_parse_pdf",
    "_parse_raster_image",
    "_parse_svg",
    "_point_in_poly",
    "_prepare_raster_masks",
    "_round2",
    "_run_multi_angle_ocr",
    "_seal_and_flood_with_fallback",
    "_strip_accents_upper",
    "_try_cloud_vision_refine",
    "classify_label",
    "import_blueprint_bytes",
    "normalize_layout_draft",
    "preview_blueprint_bytes",
]
