"""Style-normalized OpenCV + RapidOCR + soft CubiCasa5k raster blueprint importer."""

from __future__ import annotations

import base64
import math
import re
import threading
from typing import Any, Callable

import cv2
import numpy as np

from .classify import (
    _classify_label,
    _strip_accents_upper,
    classify_room_zone,
    has_retail_cues,
    is_accessibility_ignore,
    is_caption_only_label,
    is_pos_label,
    is_restroom_label,
)
from .dl_models import (
    _compute_tile_boxes,
    predict_cad_doors_tiled,
    predict_cubicasa_wall_probs_tiled,
)
from .ingest import (
    crop_raster_bgr,
    decode_raster_bgr,
    deskew_blueprint,
    normalize_crop_box,
    normalize_polarity_and_illumination,
    remap_calibration_line,
)
from .normalize import (
    DEFAULT_ELEV,
    MAX_DIM_M,
    VALID_FIXTURES,
    _dist_point_to_poly_boundary,
    _point_in_poly,
    _round2,
    normalize_layout_draft,
)
from .scale import (
    _estimate_scale_ransac,
    _extract_area_m2_from_ocr,
    _parse_dim_value,
    cluster_margin_dimension_chains,
    resolve_dimensions,
)
from .vision import _in_door_clearance, _try_cloud_vision_refine
from .wall_graph import (
    extract_wall_segments_from_mask,
    polygonize_rooms_from_wall_graph,
)

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:  # pragma: no cover
    RapidOCR = None  # type: ignore[assignment]

_OCR_ENGINE: Any = None
_OCR_LOCK = threading.Lock()
_ZONE_HEADER_RE = re.compile(r"\b(ORDERING|SEATING|DINING|LOUNGE|AREA)\b", re.IGNORECASE)


def _get_ocr() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    if RapidOCR is None:
        return None
    with _OCR_LOCK:
        if _OCR_ENGINE is None and RapidOCR is not None:
            _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _run_multi_angle_ocr(
    img: np.ndarray,
    progress_cb: Callable[[str, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Multi-angle tiled RapidOCR with parallel-chain margin dim clustering and word-boundary label filtering."""
    empty: dict[str, Any] = {
        "ocr_w": None,
        "ocr_h": None,
        "trim_box": None,
        "pos_centers": [],
        "items": [],
        "labels": [],
        "raw_words": [],
    }
    if cancel_event is not None and cancel_event.is_set():
        return empty
    ocr = _get_ocr()
    if ocr is None:
        return empty
    ih, iw = img.shape[:2]
    if progress_cb:
        progress_cb("ocr", 10, "Đang đọc chữ & kích thước trên bản vẽ (OCR)…")

    raw_entries: list[tuple[float, float, float, float, str, float]] = []
    try:
        result, _ = ocr(img)
        for entry in result or []:
            box, text, score = entry
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            raw_entries.append((min(xs), min(ys), max(xs), max(ys), str(text).strip(), float(score)))
    except Exception:
        return empty

    if max(iw, ih) > 1250:
        tiles = _compute_tile_boxes(iw, ih, tile_size=1024, overlap=0.22)
        for idx, (tx0, ty0, tx1, ty1) in enumerate(tiles):
            if cancel_event is not None and cancel_event.is_set():
                break
            if progress_cb:
                pct = 12 + int(round(((idx + 0.5) / max(1, len(tiles))) * 10))
                progress_cb("ocr", pct, f"Đang đọc OCR chi tiết (ô {idx + 1}/{len(tiles)})…")
            try:
                tr, _ = ocr(img[ty0:ty1, tx0:tx1])
            except Exception:
                tr = None
            for entry in tr or []:
                box, text, score = entry
                xs = [float(p[0]) + tx0 for p in box]
                ys = [float(p[1]) + ty0 for p in box]
                raw_entries.append((min(xs), min(ys), max(xs), max(ys), str(text).strip(), float(score)))

    dedup_entries: list[tuple[float, float, float, float, str, float]] = []
    for cand in sorted(raw_entries, key=lambda e: e[5], reverse=True):
        ax0, ay0, ax1, ay1, txt_a, _ = cand
        if not txt_a:
            continue
        area_a = max(1e-6, (ax1 - ax0) * (ay1 - ay0))
        dup = False
        for k in dedup_entries:
            kx0, ky0, kx1, ky1, _, _ = k
            ix = max(0.0, min(ax1, kx1) - max(ax0, kx0))
            iy = max(0.0, min(ay1, ky1) - max(ay0, ky0))
            inter = ix * iy
            if inter <= 0:
                continue
            area_k = max(1e-6, (kx1 - kx0) * (ky1 - ky0))
            if inter / max(1e-6, min(area_a, area_k)) >= 0.45:
                dup = True
                break
        if not dup:
            dedup_entries.append(cand)

    top_entries: list[tuple[float, float, float]] = []
    bot_entries: list[tuple[float, float, float]] = []
    left_entries: list[tuple[float, float, float]] = []
    right_entries: list[tuple[float, float, float]] = []
    pos_centers: list[tuple[float, float]] = []
    items: list[dict[str, Any]] = []

    trim_left, trim_top, trim_right, trim_bot = 0, 0, iw, ih
    pad = max(2, min(5, int(min(iw, ih) * 0.005)))

    for bx0, by0, bx1, by1, txt, sc in dedup_entries:
        cx, cy = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
        bw_px, bh_px = bx1 - bx0, by1 - by0
        val_init = _parse_dim_value(txt)
        is_dim_size = bool(re.fullmatch(r"\d{3,4}\s*[xX×*]\s*\d{3,4}", txt))
        looks_garbled = (
            sc < 0.88
            or (
                len(txt) >= 5
                and any(c.islower() for c in txt)
                and any(c.isupper() for c in txt)
                and " " in txt
                and _classify_label(txt) is None
            )
            or (val_init is None and not is_dim_size and len(txt) >= 5 and _classify_label(txt) is None and any(c.isalpha() for c in txt))
        )
        if (
            (looks_garbled and bw_px >= 20 and bh_px >= 8 and bw_px >= bh_px * 1.2)
            or (sc < 0.70 and max(bw_px, bh_px) >= 24)
        ):
            ix0 = max(0, int(bx0) - 3)
            iy0 = max(0, int(by0) - 3)
            ix1 = min(iw, int(bx1) + 3)
            iy1 = min(ih, int(by1) + 3)
            crop = img[iy0:iy1, ix0:ix1]
            if crop.size > 0:
                try:
                    up = cv2.resize(crop, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
                    rot180 = cv2.rotate(up, cv2.ROTATE_180)
                    pad_rot = cv2.copyMakeBorder(rot180, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                    r180, _ = ocr(pad_rot)
                    if r180:
                        best180 = max(r180, key=lambda r: float(r[2]))
                        t180, s180 = str(best180[1]).strip(), float(best180[2])
                        if (
                            (_classify_label(t180) is not None and _classify_label(txt) is None and s180 >= 0.55)
                            or s180 > sc + 0.04
                        ):
                            txt, sc = t180, s180
                except Exception:
                    pass

        if is_pos_label(txt):
            pos_centers.append((cx, cy))

        val = _parse_dim_value(txt)
        is_dim = val is not None or bool(re.fullmatch(r"\d{3,5}", txt))
        items.append({
            "x0": bx0,
            "y0": by0,
            "x1": bx1,
            "y1": by1,
            "cx": cx,
            "cy": cy,
            "text": txt,
            "score": sc,
            "is_dim": is_dim,
        })

        if val is None or sc < 0.50:
            continue

        if cy < ih * 0.14 and bw_px >= bh_px * 0.7:
            top_entries.append((cx, cy, val))
            trim_top = max(trim_top, min(int(ih * 0.2), int(by1) + pad))
        elif cy > ih * 0.86 and bw_px >= bh_px * 0.7:
            bot_entries.append((cx, cy, val))
            trim_bot = min(trim_bot, max(int(ih * 0.8), int(by0) - pad))
        elif cx < iw * 0.14:
            left_entries.append((cy, cx, val))
            trim_left = max(trim_left, min(int(iw * 0.2), int(bx1) + pad))
        elif cx > iw * 0.86:
            right_entries.append((cy, cx, val))
            trim_right = min(trim_right, max(int(iw * 0.8), int(bx0) - pad))

    if not left_entries and not right_entries and iw >= 120 and ih >= 120:
        strip_w = max(24, int(iw * 0.18))
        for side, x_off, strip in (
            ("left", 0, img[:, :strip_w]),
            ("right", iw - strip_w, img[:, iw - strip_w :]),
        ):
            strip_gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY) if strip.ndim == 3 else strip
            if float(np.mean(strip_gray < 190)) < 0.002:
                continue
            best_ents: list[tuple[float, float, float]] = []
            best_boxes: list[tuple[float, float, float, float]] = []
            for rot_code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
                try:
                    r_rot, _ = ocr(cv2.rotate(strip, rot_code))
                except Exception:
                    r_rot = None
                ents: list[tuple[float, float, float]] = []
                rboxes: list[tuple[float, float, float, float]] = []
                sh_s, sw_s = strip.shape[:2]
                for entry in r_rot or []:
                    rbox, rtxt, rsc = entry
                    if float(rsc) < 0.55:
                        continue
                    v = _parse_dim_value(str(rtxt))
                    if v is not None:
                        pts_orig = []
                        for rx, ry in rbox:
                            if rot_code == cv2.ROTATE_90_CLOCKWISE:
                                ox, oy = float(ry), float(sh_s - 1 - rx)
                            else:
                                ox, oy = float(sw_s - 1 - ry), float(rx)
                            pts_orig.append((ox + x_off, oy))
                        oxs = [p[0] for p in pts_orig]
                        oys = [p[1] for p in pts_orig]
                        ents.append(((min(oys) + max(oys)) * 0.5, (min(oxs) + max(oxs)) * 0.5, v))
                        rboxes.append((min(oxs), min(oys), max(oxs), max(oys)))
                if sum(e[2] for e in ents) > sum(e[2] for e in best_ents):
                    best_ents = ents
                    best_boxes = rboxes
            if best_ents:
                if side == "left":
                    left_entries = best_ents
                    for _, _, rx1_b, _ in best_boxes:
                        trim_left = max(trim_left, min(int(iw * 0.2), int(rx1_b) + pad))
                else:
                    right_entries = best_ents
                    for rx0_b, _, _, _ in best_boxes:
                        trim_right = min(trim_right, max(int(iw * 0.8), int(rx0_b) - pad))

    for it in items:
        bw_px = it["x1"] - it["x0"]
        bh_px = it["y1"] - it["y0"]
        if bh_px >= bw_px * 1.35 and max(bw_px, bh_px) >= 18 and _parse_dim_value(it["text"]) is None:
            ix0 = max(0, int(it["x0"]) - 4)
            iy0 = max(0, int(it["y0"]) - 4)
            ix1 = min(iw, int(it["x1"]) + 4)
            iy1 = min(ih, int(it["y1"]) + 4)
            crop = img[iy0:iy1, ix0:ix1]
            if crop.size > 0:
                best_txt, best_sc = it["text"], float(it["score"])
                for rot_code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
                    try:
                        up = cv2.resize(cv2.rotate(crop, rot_code), None, fx=2.2, fy=2.2, interpolation=cv2.INTER_CUBIC)
                        pad_rot = cv2.copyMakeBorder(up, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                        r90, _ = ocr(pad_rot)
                    except Exception:
                        r90 = None
                    for entry in r90 or []:
                        _, t90, s90 = entry
                        t90_s, s90_f = str(t90).strip(), float(s90)
                        if s90_f >= 0.55 and (_parse_dim_value(t90_s) is not None or s90_f > best_sc + 0.08):
                            best_txt, best_sc = t90_s, s90_f
                if best_txt != it["text"]:
                    it["text"] = best_txt
                    it["score"] = best_sc
                    v90 = _parse_dim_value(best_txt)
                    it["is_dim"] = v90 is not None or bool(re.fullmatch(r"\d{3,5}", best_txt))
                    if is_pos_label(best_txt):
                        pos_centers.append((it["cx"], it["cy"]))
                    if v90 is not None:
                        if it["cx"] < iw * 0.14:
                            left_entries.append((it["cy"], it["cx"], v90))
                        elif it["cx"] > iw * 0.86:
                            right_entries.append((it["cy"], it["cx"], v90))

    top_sum = cluster_margin_dimension_chains(top_entries, ih, iw, prefer_outer="min") or 0.0
    bot_sum = cluster_margin_dimension_chains(bot_entries, ih, iw, prefer_outer="max") or 0.0
    left_sum = cluster_margin_dimension_chains(left_entries, iw, ih, prefer_outer="min") or 0.0
    right_sum = cluster_margin_dimension_chains(right_entries, iw, ih, prefer_outer="max") or 0.0

    def _pick_opposing_axis(a_sum: float, a_ents: list[tuple[float, float, float]], b_sum: float, b_ents: list[tuple[float, float, float]]) -> float:
        if a_sum > 0 and b_sum > 0 and max(a_sum, b_sum) / max(0.1, min(a_sum, b_sum)) >= 1.5:
            # Prefer a margin that has a single spanning value matching its clustered sum over a conflicting multi-part sum
            a_has_span = any(abs(v - a_sum) <= 0.05 for _, _, v in a_ents)
            b_has_span = any(abs(v - b_sum) <= 0.05 for _, _, v in b_ents)
            if a_has_span and not b_has_span:
                return a_sum
            if b_has_span and not a_has_span:
                return b_sum
        return max(a_sum, b_sum)

    ocr_w = _pick_opposing_axis(top_sum, top_entries, bot_sum, bot_entries)
    ocr_h = _pick_opposing_axis(left_sum, left_entries, right_sum, right_entries)

    # Guard against unitless bare 2-digit integers (e.g. '50' cm wall offset) hijacking width/height when no explicit unit exists
    has_explicit_dim_unit = any(
        bool(
            re.search(
                r"\b\d+(?:[.,]\d+)?\s*(?:mm|cm|m|ft|feet|in|inch|inches|['\"])(?![a-zA-Z0-9²³])",
                str(it.get("text") or ""),
                re.IGNORECASE,
            )
        )
        or (
            bool(re.fullmatch(r"\d{4,6}", str(it.get("text") or "").strip()))
            and not (1990 <= int(str(it.get("text") or "").strip()) <= 2099)
        )
        for it in items
    )
    if not has_explicit_dim_unit:
        from .scale import detect_unitless_cm_drawing

        if detect_unitless_cm_drawing([str(it.get("text") or "") for it in items]):
            cm_top: list[tuple[float, float, float]] = []
            cm_bot: list[tuple[float, float, float]] = []
            cm_left: list[tuple[float, float, float]] = []
            cm_right: list[tuple[float, float, float]] = []
            for it in items:
                if float(it.get("score", 0.0)) < 0.50:
                    continue
                v_cm = _parse_dim_value(str(it.get("text") or ""), assume_cm=True)
                if v_cm is None:
                    continue
                cx_i, cy_i = float(it["cx"]), float(it["cy"])
                bw_i, bh_i = float(it["x1"] - it["x0"]), float(it["y1"] - it["y0"])
                if cy_i < ih * 0.14 and bw_i >= bh_i * 0.7:
                    cm_top.append((cx_i, cy_i, v_cm))
                elif cy_i > ih * 0.86 and bw_i >= bh_i * 0.7:
                    cm_bot.append((cx_i, cy_i, v_cm))
                elif cx_i < iw * 0.14:
                    cm_left.append((cy_i, cx_i, v_cm))
                elif cx_i > iw * 0.86:
                    cm_right.append((cy_i, cx_i, v_cm))
            ocr_w = max(
                cluster_margin_dimension_chains(cm_top, ih, iw, prefer_outer="min") or 0.0,
                cluster_margin_dimension_chains(cm_bot, ih, iw, prefer_outer="max") or 0.0,
            )
            ocr_h = max(
                cluster_margin_dimension_chains(cm_left, iw, ih, prefer_outer="min") or 0.0,
                cluster_margin_dimension_chains(cm_right, iw, ih, prefer_outer="max") or 0.0,
            )
        else:
            # Bare 2-digit integer >= 20m without any explicit unit or opposing-margin agreement is almost always a cm offset (e.g. '50', '30')
            if ocr_w >= 20.0 and abs(top_sum - bot_sum) > 1.0 and len(top_entries) + len(bot_entries) <= 2:
                ocr_w = 0.0
            if ocr_h >= 20.0 and abs(left_sum - right_sum) > 1.0 and len(left_entries) + len(right_entries) <= 2:
                ocr_h = 0.0
    w_est = round(ocr_w, 2) if 3.0 <= ocr_w <= MAX_DIM_M else None
    h_est = round(ocr_h, 2) if 3.0 <= ocr_h <= MAX_DIM_M else None
    trim_box = (
        (trim_left, trim_top, trim_right, trim_bot)
        if (trim_right > trim_left + 40 and trim_bot > trim_top + 40)
        else None
    )

    labels: list[dict[str, Any]] = []
    raw_words: list[tuple[float, float, str]] = []
    for it in items:
        raw_words.append((it["cx"], it["cy"], it["text"]))
        txt = it["text"]
        if not txt or len(txt) < 2 or it["score"] < 0.55 or _parse_dim_value(txt) is not None:
            continue
        if is_accessibility_ignore(txt):
            continue
        if sum(c.isdigit() for c in txt) >= 7 and not re.search(r"[xX×*]", txt):
            continue
        labels.append({"text": txt, "cx": it["cx"], "cy": it["cy"]})

    return {
        "ocr_w": w_est,
        "ocr_h": h_est,
        "trim_box": trim_box,
        "pos_centers": pos_centers,
        "items": items,
        "labels": labels,
        "raw_words": raw_words,
    }


def _apply_trim_box(mask: np.ndarray, trim_box: tuple[int, int, int, int] | None, border_px: int = 4) -> np.ndarray:
    ih, iw = mask.shape[:2]
    out = mask.copy()
    if border_px > 0:
        out[:border_px, :] = 0
        out[-border_px:, :] = 0
        out[:, :border_px] = 0
        out[:, -border_px:] = 0
    if trim_box is not None:
        tl, tt, tr, tb = trim_box
        if tt > 0:
            out[:tt, :] = 0
        if tb < ih:
            out[tb:, :] = 0
        if tl > 0:
            out[:, :tl] = 0
        if tr < iw:
            out[:, tr:] = 0
    return out


def _filter_components_by_span(mask: np.ndarray, min_span_px: int) -> np.ndarray:
    out = np.zeros_like(mask)
    num_c, cc_lbl, cc_stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for cid in range(1, num_c):
        cx = int(cc_stats[cid, cv2.CC_STAT_LEFT])
        cy = int(cc_stats[cid, cv2.CC_STAT_TOP])
        cw = int(cc_stats[cid, cv2.CC_STAT_WIDTH])
        ch = int(cc_stats[cid, cv2.CC_STAT_HEIGHT])
        if max(cw, ch) >= min_span_px:
            out[cy : cy + ch, cx : cx + cw][cc_lbl[cy : cy + ch, cx : cx + cw] == cid] = 255
    return out


def _extract_shaded_and_double_walls(
    norm_gray: np.ndarray,
    wall_input: np.ndarray,
    bin_thresh: int,
    sat: np.ndarray,
    has_neutral_dark: bool,
    iw: int,
    ih: int,
    ocr_items: list[dict[str, Any]] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    if has_neutral_dark:
        shaded_band = np.where((norm_gray < bin_thresh) & (sat < 45), np.uint8(255), np.uint8(0))
    else:
        shaded_band = np.where(norm_gray < bin_thresh, np.uint8(255), np.uint8(0))

    k_shade = max(4, min(6, min(iw, ih) // 110))
    shaded_open = cv2.morphologyEx(shaded_band, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_shade, k_shade)), iterations=1)
    k_thick = max(15, min(29, int(min(iw, ih) * 0.032))) | 1
    wide_blocks = cv2.morphologyEx(shaded_open, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_thick, k_thick)), iterations=1)
    thin_shaded = cv2.subtract(shaded_open, cv2.dilate(wide_blocks, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))))

    min_span = max(24, int(min(iw, ih) * 0.04))
    outline_dil = cv2.dilate(wall_input, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    shaded_walls = np.zeros_like(thin_shaded)
    num_s, s_lbl, s_stats, _ = cv2.connectedComponentsWithStats(thin_shaded, connectivity=8)
    for sid in range(1, num_s):
        sx = int(s_stats[sid, cv2.CC_STAT_LEFT])
        sy = int(s_stats[sid, cv2.CC_STAT_TOP])
        sw = int(s_stats[sid, cv2.CC_STAT_WIDTH])
        sh = int(s_stats[sid, cv2.CC_STAT_HEIGHT])
        if max(sw, sh) < min_span:
            continue
        if np.any(outline_dil[sy : sy + sh, sx : sx + sw] > 0):
            shaded_walls[sy : sy + sh, sx : sx + sw][s_lbl[sy : sy + sh, sx : sx + sw] == sid] = 255

    wall_for_dbl = wall_input.copy()
    for it in ocr_items or []:
        bx0 = max(0, int(it["x0"]) - 3)
        by0 = max(0, int(it["y0"]) - 3)
        bx1 = min(iw, int(it["x1"]) + 3)
        by1 = min(ih, int(it["y1"]) + 3)
        if bx1 > bx0 and by1 > by0 and (bx1 - bx0) < iw * 0.40 and (by1 - by0) < ih * 0.25:
            wall_for_dbl[by0:by1, bx0:bx1] = 0

    k_dbl = max(5, min(15, int(min(iw, ih) * 0.018))) | 1
    dbl_v = cv2.morphologyEx(wall_for_dbl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_dbl, 1)))
    dbl_h = cv2.morphologyEx(wall_for_dbl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, k_dbl)))
    dbl_raw = cv2.morphologyEx(cv2.bitwise_or(dbl_v, dbl_h), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)))
    wide_dbl = cv2.morphologyEx(dbl_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_thick, k_thick)), iterations=1)
    dbl_thin = cv2.subtract(dbl_raw, cv2.dilate(cv2.bitwise_or(wide_blocks, wide_dbl), cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))))
    double_walls = _filter_components_by_span(dbl_thin, min_span)

    return shaded_walls, double_walls


def _prepare_raster_masks(
    work_img: np.ndarray,
    illum_gray: np.ndarray | None = None,
    ocr_items: list[dict[str, Any]] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Normalize dark-mode polarity, low contrast, pastel fills, light-gray grids, and colored CAD ink."""
    ih, iw = work_img.shape[:2]
    gray0 = illum_gray if illum_gray is not None else cv2.cvtColor(work_img, cv2.COLOR_BGR2GRAY)

    p2, p95 = np.percentile(gray0, [2, 95])
    if 15.0 < (p95 - p2) < 160.0 and float(p2) < 175.0:
        lo = max(0.0, float(p2) - 8.0)
        hi = max(lo + 1.0, float(p95))
        norm_gray = np.clip((gray0.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    else:
        norm_gray = gray0

    bg_ref = float(np.percentile(norm_gray, 92))
    bin_thresh = min(220, int(round(bg_ref - 35)))
    wall_thresh = min(155, int(round(bg_ref * 0.60)))
    black_thresh = min(115, int(round(bg_ref * 0.44)))

    max_ch = np.max(work_img, axis=2)
    min_ch = np.min(work_img, axis=2)
    sat = max_ch.astype(np.int16) - min_ch.astype(np.int16)

    has_neutral_dark = float(np.mean((norm_gray < wall_thresh) & (sat < 45))) >= 0.003

    block_sz = max(15, min(61, (min(iw, ih) // 24) | 1))
    adapt = cv2.adaptiveThreshold(
        norm_gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block_sz, 14
    )
    adapt_gated = (adapt > 0) & (norm_gray < min(232, int(round(bg_ref - 12))))

    if has_neutral_dark:
        # Detect a dominant uniform colored interior floor fill (e.g., beige/pastel CAD floor, sat >= 18) so it never floods binary
        floor_fill_mask = np.zeros((ih, iw), dtype=np.uint8)
        mid_pixels = work_img[(norm_gray >= 162) & (norm_gray <= 238) & (sat >= 18)]
        if mid_pixels.shape[0] >= int(iw * ih * 0.16):
            # Quantize to 16-level bins to find the dominant uniform floor fill color
            q = (mid_pixels // 16).astype(np.int32)
            keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
            uniq_k, counts_k = np.unique(keys, return_counts=True)
            best_idx = int(np.argmax(counts_k))
            if int(counts_k[best_idx]) >= int(iw * ih * 0.14):
                best_k = int(uniq_k[best_idx])
                dom_pixels = mid_pixels[keys == best_k]
                dom_bgr = np.median(dom_pixels, axis=0).astype(np.int16)
                diff_dom = np.max(np.abs(work_img.astype(np.int16) - dom_bgr.reshape(1, 1, 3)), axis=2)
                floor_fill_mask = np.where(diff_dom <= 22, np.uint8(255), np.uint8(0))

        neutral_bin = np.where(((norm_gray < bin_thresh) | adapt_gated) & (sat < 45) & (floor_fill_mask == 0), np.uint8(255), np.uint8(0))
        # Preserve solid colored fixtures (>=3px) while dropping thin 1-2px colored dims & pastel/beige room fills
        all_dark = np.where(
            ((norm_gray < bin_thresh) | ((min_ch < min(180, int(round(bg_ref * 0.72)))) & (norm_gray < min(198, int(round(bg_ref - 42))))))
            & ((sat < 45) | (norm_gray < 175))
            & (floor_fill_mask == 0),
            np.uint8(255),
            np.uint8(0),
        )
        colored_solid = cv2.morphologyEx(all_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
        binary = cv2.bitwise_or(neutral_bin, colored_solid)

        # Suppress thin 1-2px light-gray floor tile grids while preserving solid light-gray fixtures (gray=217 shelves) & dark borders
        light_band = np.where((binary > 0) & (norm_gray >= 165), np.uint8(255), np.uint8(0))
        if np.any(light_band):
            solid_light = cv2.morphologyEx(light_band, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
            dark_core = np.where((binary > 0) & (norm_gray < 165), np.uint8(255), np.uint8(0))
            near_dark = cv2.dilate(dark_core, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
            keep_light = cv2.bitwise_or(solid_light, cv2.bitwise_and(light_band, near_dark))
            binary = cv2.bitwise_or(dark_core, keep_light)

        wall_input = np.where((norm_gray < wall_thresh) & (sat < 38), np.uint8(255), np.uint8(0))
        black_ink = np.where((norm_gray < black_thresh) & (sat < 38), np.uint8(255), np.uint8(0))
    else:
        chroma_thresh = min(180, int(round(bg_ref * 0.72)))
        binary = np.where((norm_gray < bin_thresh) | (min_ch < chroma_thresh) | adapt_gated, np.uint8(255), np.uint8(0))
        wall_input = np.where((norm_gray < wall_thresh) | (min_ch < min(155, int(round(bg_ref * 0.62)))), np.uint8(255), np.uint8(0))
        black_ink = np.where((norm_gray < black_thresh) | (min_ch < min(125, int(round(bg_ref * 0.50)))), np.uint8(255), np.uint8(0))

    shaded_walls, double_walls = _extract_shaded_and_double_walls(
        norm_gray, wall_input, bin_thresh, sat, has_neutral_dark, iw, ih, ocr_items=ocr_items
    )
    return work_img, norm_gray, binary, wall_input, black_ink, shaded_walls, double_walls


def _flood_interior_from_walls(wall_union: np.ndarray, close_k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], float]:
    seal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k))
    wall_sealed = cv2.morphologyEx(wall_union, cv2.MORPH_CLOSE, seal_kernel, iterations=1)
    return _eval_flood_from_sealed(wall_sealed)


def _eval_flood_from_sealed(wall_sealed: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], float, float]:
    padded = cv2.copyMakeBorder(wall_sealed, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    ff_mask = np.zeros((padded.shape[0] + 2, padded.shape[1] + 2), dtype=np.uint8)
    cv2.floodFill(padded, ff_mask, (0, 0), 128)
    interior_mask = np.where(padded[2:-2, 2:-2] != 128, np.uint8(255), np.uint8(0))
    poly_mask = cv2.morphologyEx(interior_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    wall_contours, _ = cv2.findContours(poly_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not wall_contours:
        wall_contours, _ = cv2.findContours(wall_sealed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    fill_ratio = 0.0
    bbox_fill = 0.0
    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        cnt_area = cv2.contourArea(outer_cnt)
        if cnt_area > 1.0:
            _, _, cbw, cbh = cv2.boundingRect(outer_cnt)
            bbox_fill = cnt_area / max(1.0, float(cbw * cbh))
            cnt_mask = np.zeros_like(interior_mask)
            cv2.drawContours(cnt_mask, [outer_cnt], -1, 255, -1)
            mask_fill = float(np.count_nonzero(cv2.bitwise_and(interior_mask, cnt_mask))) / cnt_area
            # Use interior mask solidity for concave U/H/L courtyards instead of penalizing bbox_fill >= 0.22
            fill_ratio = mask_fill if bbox_fill >= 0.22 else min(mask_fill, bbox_fill)
    return wall_sealed, interior_mask, poly_mask, list(wall_contours), fill_ratio, bbox_fill


def _seal_and_flood_with_fallback(
    wall_union: np.ndarray,
    iw: int,
    ih: int,
    base_k: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], float]:
    wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio, bbox_fill = _flood_interior_from_walls(wall_union, base_k)
    min_area = iw * ih * 0.08
    max_area = max((cv2.contourArea(c) for c in wall_contours), default=0.0)

    # Estimate wall-union bounding box area (ignoring tiny noise) to detect flood-fill leaks through wide exits
    wall_nz = cv2.findNonZero(cv2.morphologyEx(wall_union, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))))
    if wall_nz is not None:
        _, _, wbw, wbh = cv2.boundingRect(wall_nz)
        wall_bbox_area = float(wbw * wbh)
    else:
        wall_bbox_area = float(iw * ih)

    def _cand_score(area_v: float, fr_v: float, bf_v: float) -> float:
        if fr_v < 0.42:
            return area_v * fr_v * 0.25
        # Reward fuller enclosures when base flood leaked through a wide exit (low bbox_fill or low wall coverage)
        return area_v * fr_v * (0.45 + 0.55 * min(1.0, bf_v))

    best_score = _cand_score(max_area, fill_ratio, bbox_fill) if fill_ratio >= 0.42 else 0.0
    leaked_perimeter = bbox_fill < 0.52 or (wall_bbox_area >= min_area and max_area < wall_bbox_area * 0.46)

    if max_area < min_area or fill_ratio < 0.42 or leaked_perimeter:
        for mult in (0.025, 0.05):
            alt_k = max(base_k + 4, int(min(iw, ih) * mult)) | 1
            ws, im, pm, wc, fr, bf = _flood_interior_from_walls(wall_union, alt_k)
            alt_area = max((cv2.contourArea(c) for c in wc), default=0.0)
            cand_score = _cand_score(alt_area, fr, bf)
            if cand_score > best_score and alt_area >= min_area and alt_area <= wall_bbox_area * 1.06:
                wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio, bbox_fill = ws, im, pm, wc, fr, bf
                max_area = alt_area
                best_score = cand_score
            if max_area >= min_area and fill_ratio >= 0.72 and bbox_fill >= 0.60 and max_area >= wall_bbox_area * 0.55:
                break

    leaked_perimeter = bbox_fill < 0.52 or (wall_bbox_area >= min_area and max_area < wall_bbox_area * 0.46)
    if max_area < min_area or fill_ratio < 0.68 or leaked_perimeter:
        for mult in (0.14, 0.24, 0.36):
            k_dir = max(25, int(min(iw, ih) * mult)) | 1
            padded_u = cv2.copyMakeBorder(wall_union, k_dir, k_dir, k_dir, k_dir, cv2.BORDER_CONSTANT, value=0)
            h_sealed = cv2.morphologyEx(padded_u, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_dir, 3)))[k_dir:-k_dir, k_dir:-k_dir]
            v_sealed = cv2.morphologyEx(padded_u, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, k_dir)))[k_dir:-k_dir, k_dir:-k_dir]
            ws, im, pm, wc, fr, bf = _eval_flood_from_sealed(cv2.bitwise_or(h_sealed, v_sealed))
            alt_area = max((cv2.contourArea(c) for c in wc), default=0.0)
            cand_score = _cand_score(alt_area, fr, bf) if fr >= 0.42 else 0.0
            if cand_score > best_score and alt_area >= min_area and alt_area <= wall_bbox_area * 1.06:
                wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio, bbox_fill = ws, im, pm, wc, fr, bf
                max_area = alt_area
                best_score = cand_score
            if max_area >= min_area and fill_ratio >= 0.72 and bbox_fill >= 0.65 and max_area >= wall_bbox_area * 0.60:
                break

    return wall_sealed, interior_mask, poly_mask, wall_contours, max_area if fill_ratio >= 0.42 else 0.0


def _extract_outer_interior(
    wall_union: np.ndarray,
    iw: int,
    ih: int,
    used_cubicasa: bool,
    raw_trim_box: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], np.ndarray | None]:
    base_k = 7 if used_cubicasa else 5
    min_area = iw * ih * 0.08
    wall_sealed, interior_mask, poly_mask, wall_contours, _ = _seal_and_flood_with_fallback(
        wall_union, iw, ih, base_k
    )

    stripped_frame_mask: np.ndarray | None = None
    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        outer_area = cv2.contourArea(outer_cnt)
        ox, oy, obw, obh = cv2.boundingRect(outer_cnt)
        outer_rect_fill = outer_area / max(1.0, float(obw * obh))
        if obw >= iw * 0.82 and obh >= ih * 0.82 and outer_rect_fill >= 0.82:
            # Strategy 0: When outer contour is a full-sheet rectangle AND margin dimension labels define an inner trim_box,
            # anything outside the margin dimension lines is guaranteed to be a sheet border / title block.
            if raw_trim_box is not None:
                rtl, rtt, rtr, rtb = raw_trim_box
                if (rtl > 0 or rtt > 0 or rtr < iw or rtb < ih) and (rtr > rtl + 40 and rtb > rtt + 40):
                    trim_strip = np.full_like(wall_union, 255)
                    trim_strip[rtt:rtb, rtl:rtr] = 0
                    # Also strip right-hand title-block sidebar if a full-height vertical divider exists in right 32%
                    rx_a = ox + int(obw * 0.68)
                    rx_b = ox + int(obw * 0.96)
                    if rx_b > rx_a + 4:
                        col_cov = np.mean(wall_union[max(0, rtt) : min(ih, rtb), rx_a:rx_b] > 0, axis=0)
                        if col_cov.size and float(np.max(col_cov)) >= 0.45:
                            div_x = rx_a + int(np.argmax(col_cov))
                            trim_strip[:, max(0, div_x - 6) :] = 255
                    cand_union = cv2.subtract(wall_union, trim_strip)
                    ws, im, pm, wc, inner_area = _seal_and_flood_with_fallback(cand_union, iw, ih, base_k)
                    if min_area <= inner_area < outer_area * 0.86 and wc:
                        inner_cnt = max(wc, key=cv2.contourArea)
                        ix, iy, ibw, ibh = cv2.boundingRect(inner_cnt)
                        inner_bf = cv2.contourArea(inner_cnt) / max(1.0, float(ibw * ibh))
                        inset_sides = (
                            (ix - ox >= iw * 0.03)
                            + ((ox + obw) - (ix + ibw) >= iw * 0.03)
                            + (iy - oy >= ih * 0.03)
                            + ((oy + obh) - (iy + ibh) >= ih * 0.03)
                        )
                        if inset_sides >= 3 and inner_bf >= 0.55:
                            wall_sealed, interior_mask, poly_mask, wall_contours = ws, im, pm, wc
                            stripped_frame_mask = trim_strip

            # Strategy 1: Thin connected-component sheet frame
            if stripped_frame_mask is None:
                num_c, cc_lbl, cc_stats, _ = cv2.connectedComponentsWithStats(wall_union, connectivity=8)
                frame_mask = np.zeros_like(wall_union)
                found_frame = False
                for cid in range(1, num_c):
                    cw = int(cc_stats[cid, cv2.CC_STAT_WIDTH])
                    ch = int(cc_stats[cid, cv2.CC_STAT_HEIGHT])
                    ca = int(cc_stats[cid, cv2.CC_STAT_AREA])
                    if cw >= iw * 0.82 and ch >= ih * 0.82 and (ca / max(1, cw * ch)) < 0.08:
                        frame_mask[cc_lbl == cid] = 255
                        found_frame = True
                if found_frame:
                    f_nz = max(1, int(np.count_nonzero(frame_mask)))
                    f_thick_nz = int(np.count_nonzero(cv2.erode(frame_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)))))
                    if f_thick_nz < f_nz * 0.25:
                        cand_union = cv2.subtract(wall_union, frame_mask)
                        ws, im, pm, wc, inner_area = _seal_and_flood_with_fallback(cand_union, iw, ih, base_k)
                        if min_area <= inner_area < outer_area * 0.88 and wc:
                            fx, fy, fw, fh = cv2.boundingRect(frame_mask)
                            ix, iy, ibw, ibh = cv2.boundingRect(max(wc, key=cv2.contourArea))
                            inset_sides = (
                                (ix - fx >= iw * 0.015)
                                + ((fx + fw) - (ix + ibw) >= iw * 0.015)
                                + (iy - fy >= ih * 0.015)
                                + ((fy + fh) - (iy + ibh) >= ih * 0.015)
                            )
                            if inset_sides >= 3:
                                wall_sealed, interior_mask, poly_mask, wall_contours = ws, im, pm, wc
                                stripped_frame_mask = frame_mask

            # Strategy 2: Architectural drawing sheet border + title-block sidebar strip (e.g., A3 sheet with right/bottom legend)
            if stripped_frame_mask is None and outer_rect_fill >= 0.86:
                ring_pad = max(14, int(min(iw, ih) * 0.025))
                sheet_strip = np.zeros_like(wall_union)
                # Strip outer border ring of the sheet
                cv2.rectangle(sheet_strip, (0, 0), (iw - 1, min(ih - 1, oy + ring_pad)), 255, -1)
                cv2.rectangle(sheet_strip, (0, max(0, oy + obh - ring_pad)), (iw - 1, ih - 1), 255, -1)
                cv2.rectangle(sheet_strip, (0, 0), (min(iw - 1, ox + ring_pad), ih - 1), 255, -1)
                cv2.rectangle(sheet_strip, (max(0, ox + obw - ring_pad), 0), (iw - 1, ih - 1), 255, -1)
                has_title_block = False
                # Detect full-height vertical title-block divider in the right 32% of the sheet
                right_x0 = ox + int(obw * 0.68)
                right_x1 = ox + int(obw * 0.94)
                if right_x1 > right_x0 + 4:
                    col_cov = np.mean(wall_union[oy + ring_pad : oy + obh - ring_pad, right_x0:right_x1] > 0, axis=0)
                    if col_cov.size and float(np.max(col_cov)) >= 0.78:
                        div_x = right_x0 + int(np.argmax(col_cov))
                        sheet_strip[:, max(0, div_x - 6) :] = 255
                        has_title_block = True
                # Detect full-width horizontal title-block divider in the bottom 22% of the sheet
                bot_y0 = oy + int(obh * 0.78)
                bot_y1 = oy + int(obh * 0.94)
                if bot_y1 > bot_y0 + 4:
                    row_cov = np.mean(wall_union[bot_y0:bot_y1, ox + ring_pad : ox + obw - ring_pad] > 0, axis=1)
                    if row_cov.size and float(np.max(row_cov)) >= 0.78:
                        div_y = bot_y0 + int(np.argmax(row_cov))
                        sheet_strip[max(0, div_y - 6) :, :] = 255
                        has_title_block = True

                if has_title_block:
                    cand_union = cv2.subtract(wall_union, sheet_strip)
                    ws, im, pm, wc, inner_area = _seal_and_flood_with_fallback(cand_union, iw, ih, base_k)
                    if min_area <= inner_area < outer_area * 0.84 and wc:
                        inner_cnt = max(wc, key=cv2.contourArea)
                        ix, iy, ibw, ibh = cv2.boundingRect(inner_cnt)
                        inner_bf = cv2.contourArea(inner_cnt) / max(1.0, float(ibw * ibh))
                        inset_sides = (
                            (ix - ox >= iw * 0.035)
                            + ((ox + obw) - (ix + ibw) >= iw * 0.035)
                            + (iy - oy >= ih * 0.035)
                            + ((oy + obh) - (iy + ibh) >= ih * 0.035)
                        )
                        if inset_sides >= 3 and inner_bf >= 0.55:
                            wall_sealed, interior_mask, poly_mask, wall_contours = ws, im, pm, wc
                            stripped_frame_mask = sheet_strip

    return wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame_mask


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
    if not _poly_self_intersects(poly):
        return poly
    return [
        [_round2(min(p[0] for p in poly)), _round2(min(p[1] for p in poly))],
        [_round2(max(p[0] for p in poly)), _round2(min(p[1] for p in poly))],
        [_round2(max(p[0] for p in poly)), _round2(max(p[1] for p in poly))],
        [_round2(min(p[0] for p in poly)), _round2(max(p[1] for p in poly))],
    ]


def _heal_perimeter_door_notches(poly: list[list[float]] | None) -> list[list[float]] | None:
    if not poly or len(poly) < 5:
        return poly

    def _poly_area(pts: list[list[float]]) -> float:
        s = 0.0
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            s += x1 * y2 - x2 * y1
        return abs(s) * 0.5

    pts = [list(p) for p in poly]
    for _ in range(len(pts)):
        if len(pts) < 5:
            break
        removed = False
        n = len(pts)
        base_area = _poly_area(pts)
        for span_k in (1, 2, 3):
            if n - span_k < 4:
                continue
            for i in range(n):
                prev = pts[(i - 1) % n]
                nxt = pts[(i + span_k) % n]
                run = [pts[(i + k) % n] for k in range(span_k)]
                is_h_span = abs(prev[1] - nxt[1]) <= 0.22 and abs(nxt[0] - prev[0]) <= 2.6
                is_v_span = abs(prev[0] - nxt[0]) <= 0.22 and abs(nxt[1] - prev[1]) <= 2.6
                if is_h_span:
                    lo_x, hi_x = min(prev[0], nxt[0]), max(prev[0], nxt[0])
                    avg_y = 0.5 * (prev[1] + nxt[1])
                    depths = [abs(c[1] - avg_y) for c in run]
                    if all(lo_x - 0.18 <= c[0] <= hi_x + 0.18 for c in run) and 0.18 <= max(depths) <= 1.65:
                        drop_idx = {(i + k) % n for k in range(span_k)}
                        cand = [pts[idx] for idx in range(n) if idx not in drop_idx]
                        if len(cand) >= 3 and _poly_area(cand) > base_area + 0.05:
                            pts = cand
                            removed = True
                            break
                elif is_v_span:
                    lo_y, hi_y = min(prev[1], nxt[1]), max(prev[1], nxt[1])
                    avg_x = 0.5 * (prev[0] + nxt[0])
                    depths = [abs(c[0] - avg_x) for c in run]
                    if all(lo_y - 0.18 <= c[1] <= hi_y + 0.18 for c in run) and 0.18 <= max(depths) <= 1.65:
                        drop_idx = {(i + k) % n for k in range(span_k)}
                        cand = [pts[idx] for idx in range(n) if idx not in drop_idx]
                        if len(cand) >= 3 and _poly_area(cand) > base_area + 0.05:
                            pts = cand
                            removed = True
                            break
            if removed:
                break
        if not removed:
            break

    simplified: list[list[float]] = []
    m = len(pts)
    for i in range(m):
        p = pts[(i - 1) % m]
        c = pts[i]
        nx = pts[(i + 1) % m]
        dx1, dy1 = c[0] - p[0], c[1] - p[1]
        dx2, dy2 = nx[0] - c[0], nx[1] - c[1]
        l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
        if l1 < 1e-4 or l2 < 1e-4:
            continue
        cross_n = abs(dx1 * dy2 - dy1 * dx2) / (l1 * l2)
        if cross_n > 0.02:
            simplified.append(c)
    return simplified if len(simplified) >= 3 else pts


def _carve_l_notch_if_present(
    floor_poly: list[list[float]] | None,
    thick_walls: np.ndarray,
    room_walls: np.ndarray,
    candidates: list[tuple[float, dict[str, Any]]],
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
) -> list[list[float]] | None:
    if not floor_poly or len(floor_poly) != 4:
        return floor_poly
    edge_h = max(4, int(rh_px * 0.04))
    edge_w = max(4, int(rw_px * 0.04))
    y_lo, y_hi = int(rh_px * 0.14), int(rh_px * 0.42)
    y_lo_bot, y_hi_bot = int(rh_px * 0.58), int(rh_px * 0.86)
    x_lo_l, x_hi_l = int(rw_px * 0.38), int(rw_px * 0.75)
    x_lo_r, x_hi_r = int(rw_px * 0.25), int(rw_px * 0.62)

    corner_specs = [
        (
            "tr",
            thick_walls[ry0 : ry0 + edge_h, rx0 + int(rw_px * 0.55) : rx0 + rw_px],
            thick_walls[ry0 : ry0 + int(rh_px * 0.22), rx0 + rw_px - edge_w : rx0 + rw_px],
            (y_lo, y_hi, int(rw_px * 0.45), rw_px),
            (0, y_hi, x_lo_r, x_hi_r),
        ),
        (
            "tl",
            thick_walls[ry0 : ry0 + edge_h, rx0 : rx0 + int(rw_px * 0.45)],
            thick_walls[ry0 : ry0 + int(rh_px * 0.22), rx0 : rx0 + edge_w],
            (y_lo, y_hi, 0, int(rw_px * 0.55)),
            (0, y_hi, x_lo_l, x_hi_l),
        ),
        (
            "br",
            thick_walls[ry0 + rh_px - edge_h : ry0 + rh_px, rx0 + int(rw_px * 0.55) : rx0 + rw_px],
            thick_walls[ry0 + int(rh_px * 0.78) : ry0 + rh_px, rx0 + rw_px - edge_w : rx0 + rw_px],
            (y_lo_bot, y_hi_bot, int(rw_px * 0.45), rw_px),
            (y_lo_bot, rh_px, x_lo_r, x_hi_r),
        ),
        (
            "bl",
            thick_walls[ry0 + rh_px - edge_h : ry0 + rh_px, rx0 : rx0 + int(rw_px * 0.45)],
            thick_walls[ry0 + int(rh_px * 0.78) : ry0 + rh_px, rx0 : rx0 + edge_w],
            (y_lo_bot, y_hi_bot, 0, int(rw_px * 0.55)),
            (y_lo_bot, rh_px, x_lo_l, x_hi_l),
        ),
    ]

    for cname, edge_a, edge_b, (hy0, hy1, hx0, hx1), (vy0, vy1, vx0, vx1) in corner_specs:
        if hy1 <= hy0 or vx1 <= vx0 or edge_a.size == 0 or edge_b.size == 0:
            continue
        if float(np.mean(edge_a > 0)) >= 0.08 or float(np.mean(edge_b > 0)) >= 0.08:
            continue
        row_sums = np.sum(room_walls[hy0:hy1, hx0:hx1] > 0, axis=1)
        col_sums = np.sum(room_walls[vy0:vy1, vx0:vx1] > 0, axis=0)
        if not (len(row_sums) and np.max(row_sums) > rw_px * 0.25 and len(col_sums) and np.max(col_sums) > rh_px * 0.12):
            continue
        y_cut_px = hy0 + int(np.argmax(row_sums))
        x_cut_px = vx0 + int(np.argmax(col_sums))
        nx = _round2((x_cut_px / rw_px) * width_m)
        ny = _round2((y_cut_px / rh_px) * height_m)
        if not (2.0 < nx < width_m - 2.0 and 1.2 < ny < height_m - 2.0):
            continue
        if cname == "tr":
            in_notch = lambda ox, oy: ox > nx + 0.3 and oy < ny - 0.3
            poly_out = [[0.0, 0.0], [nx, 0.0], [nx, ny], [_round2(width_m), ny], [_round2(width_m), _round2(height_m)], [0.0, _round2(height_m)]]
        elif cname == "tl":
            in_notch = lambda ox, oy: ox < nx - 0.3 and oy < ny - 0.3
            poly_out = [[nx, 0.0], [_round2(width_m), 0.0], [_round2(width_m), _round2(height_m)], [0.0, _round2(height_m)], [0.0, ny], [nx, ny]]
        elif cname == "br":
            in_notch = lambda ox, oy: ox > nx + 0.3 and oy > ny + 0.3
            poly_out = [[0.0, 0.0], [_round2(width_m), 0.0], [_round2(width_m), ny], [nx, ny], [nx, _round2(height_m)], [0.0, _round2(height_m)]]
        else:
            in_notch = lambda ox, oy: ox < nx - 0.3 and oy > ny + 0.3
            poly_out = [[0.0, 0.0], [_round2(width_m), 0.0], [_round2(width_m), _round2(height_m)], [nx, _round2(height_m)], [nx, ny], [0.0, ny]]
        if not any(in_notch(o["x"] + o["w"] * 0.5, o["y"] + o["h"] * 0.5) for _, o in candidates):
            return poly_out
    return floor_poly


def _detect_wall_gap_doors(
    arch_walls: np.ndarray,
    thin_ink: np.ndarray,
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    floor_poly: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    """Detect H/V exterior & interior doors where thick walls have a 0.58-2.35m gap with door-swing ink."""
    crop_w = arch_walls[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    crop_thin = thin_ink[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    outer = floor_poly if floor_poly and len(floor_poly) >= 3 else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    doors: list[dict[str, Any]] = []

    for is_vert, cw_mat, ct_mat, span_px, cross_px, span_m, cross_m in (
        (False, crop_w, crop_thin, rw_px, rh_px, width_m, height_m),
        (True, crop_w.T, crop_thin.T, rh_px, rw_px, height_m, width_m),
    ):
        min_gap_px = max(14, int((0.58 / max(0.5, span_m)) * span_px))
        max_gap_px = max(min_gap_px + 6, int((2.35 / max(0.5, span_m)) * span_px))
        band_h = max(4, int(cross_px * 0.015))
        arc_reach = max(16, int((1.15 / max(0.5, cross_m)) * cross_px))

        h_open_k = max(12, int(arc_reach * 0.42))
        h_lines_ct = cv2.morphologyEx(ct_mat, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (h_open_k, 1)))
        v_lines_ct = cv2.morphologyEx(ct_mat, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h_open_k)))
        curved_ct = cv2.subtract(ct_mat, cv2.bitwise_or(h_lines_ct, v_lines_ct))

        row_proj = np.mean(cw_mat > 0, axis=1)
        y = 0
        while y < cross_px:
            if row_proj[y] < 0.24:
                y += 1
                continue
            y_end = y
            while y_end + 1 < cross_px and row_proj[y_end + 1] >= 0.24:
                y_end += 1
            yc = (y + y_end) // 2
            band = np.max(cw_mat[max(0, yc - band_h) : min(cross_px, yc + band_h + 1), :], axis=0) > 0
            x = 0
            while x < span_px:
                if band[x]:
                    x += 1
                    continue
                gx0 = x
                while x < span_px and not band[x]:
                    x += 1
                gx1 = x
                gw = gx1 - gx0
                if not (min_gap_px <= gw <= max_gap_px):
                    continue
                has_left_wall = gx0 >= 12 and int(np.count_nonzero(band[max(0, gx0 - 20) : gx0])) >= 10
                has_right_wall = gx1 <= span_px - 12 and int(np.count_nonzero(band[gx1 : min(span_px, gx1 + 20)])) >= 10
                if not (has_left_wall and has_right_wall):
                    continue
                arc_a = curved_ct[max(0, yc - arc_reach) : yc, gx0:gx1]
                arc_b = curved_ct[yc : min(cross_px, yc + arc_reach), gx0:gx1]
                mean_a = float(np.mean(arc_a > 0)) if arc_a.size else 0.0
                mean_b = float(np.mean(arc_b > 0)) if arc_b.size else 0.0
                gap_len_m = (gw / span_px) * span_m
                pos_along_m = (gx0 / span_px) * span_m
                pos_cross_m = max(0.0, (yc / cross_px) * cross_m - 0.14)
                cx_d = (pos_cross_m + 0.14) if is_vert else (pos_along_m + gap_len_m * 0.5)
                cy_d = (pos_along_m + gap_len_m * 0.5) if is_vert else (pos_cross_m + 0.14)
                is_perim = _dist_point_to_poly_boundary(cx_d, cy_d, outer) <= 0.42

                has_arc = False
                if max(mean_a, mean_b) >= 0.024:
                    strong_arc = arc_a if mean_a >= mean_b else arc_b
                    n_ac, _, st_ac, _ = cv2.connectedComponentsWithStats(strong_arc, connectivity=8)
                    max_ac_span = max(
                        (max(int(st_ac[ci, cv2.CC_STAT_WIDTH]), int(st_ac[ci, cv2.CC_STAT_HEIGHT])) for ci in range(1, n_ac)),
                        default=0,
                    )
                    has_arc = max_ac_span >= max(10, int(gw * 0.36))

                # Also allow clean open perimeter gaps (e.g. fire exits / open diagram entrances without swing arcs)
                is_clean_open_perim = (
                    is_perim
                    and 0.72 <= gap_len_m <= 2.35
                    and gx0 >= 14
                    and gx1 <= span_px - 14
                    and int(np.count_nonzero(band[max(0, gx0 - 24) : gx0])) >= 14
                    and int(np.count_nonzero(band[gx1 : min(span_px, gx1 + 24)])) >= 14
                    and float(np.mean(cw_mat[max(0, yc - band_h) : min(cross_px, yc + band_h + 1), gx0:gx1] > 0)) < 0.02
                )
                if has_arc or is_clean_open_perim:
                    mid_x = (gx0 + gx1) // 2
                    has_mid_wall = (not is_perim) and np.any(
                        cw_mat[max(0, yc - arc_reach) : max(1, yc - 2), max(0, mid_x - 8) : min(span_px, mid_x + 8)] > 0
                    )

                    def _make_door(p_along: float, d_len: float, d_name: str) -> dict[str, Any]:
                        if is_vert:
                            return {"name": d_name, "type": "entrance", "x": pos_cross_m, "y": p_along, "w": 0.28, "h": d_len, "elev": 2.2, "angle": 0.0}
                        return {"name": d_name, "type": "entrance", "x": p_along, "y": pos_cross_m, "w": d_len, "h": 0.28, "elev": 2.2, "angle": 0.0}

                    if has_arc and gap_len_m >= 1.45 and has_mid_wall:
                        sub_w = gap_len_m * 0.44
                        doors.append(_make_door(pos_along_m, sub_w, "Restroom Door"))
                        doors.append(_make_door(pos_along_m + gap_len_m - sub_w, sub_w, "Restroom Door"))
                    else:
                        doors.append(_make_door(pos_along_m, gap_len_m, "Main Entrance" if is_perim else "Door"))
            y = y_end + 4

    return doors


def _clean_fixture_mask(
    room_fixtures: np.ndarray,
    gray_crop: np.ndarray,
    arch_crop: np.ndarray,
    ocr_items: list[dict[str, Any]],
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
) -> np.ndarray:
    cleaned = room_fixtures.copy()
    valid_boxes: list[tuple[int, int, int, int]] = []

    for it in ocr_items:
        x0 = int(round(it["x0"] - rx0))
        y0 = int(round(it["y0"] - ry0))
        x1 = int(round(it["x1"] - rx0))
        y1 = int(round(it["y1"] - ry0))
        if x1 <= 0 or y1 <= 0 or x0 >= rw_px or y0 >= rh_px:
            continue
        bw = x1 - x0
        bh = y1 - y0
        if bw >= rw_px * 0.35 or bh >= rh_px * 0.25:
            continue
        bx0 = max(0, x0 - 2)
        by0 = max(0, y0 - 2)
        bx1 = min(rw_px, x1 + 2)
        by1 = min(rh_px, y1 + 2)
        if bx1 <= bx0 or by1 <= by0:
            continue

        it_text = str(it.get("text") or "").strip()
        ascii_alnum = sum(ch.isascii() and ch.isalnum() for ch in it_text)
        uniq_chars = {ch.lower() for ch in it_text if not ch.isspace()}
        if max(bw, bh) >= 22 and (
            (ascii_alnum < 2 and len(it_text) <= 2)
            or (bool(uniq_chars) and uniq_chars <= {"o", "0", "口", "□", "○", "·", "."})
        ):
            continue
        arch_roi = arch_crop[by0:by1, bx0:bx1]
        if arch_roi.size and float(np.mean(arch_roi > 0)) >= 0.15:
            continue
        gray_roi = gray_crop[by0:by1, bx0:bx1]
        if gray_roi.size and float(np.mean(gray_roi > 220)) < 0.40:
            continue
        valid_boxes.append((bx0, by0, bx1, by1))

    if valid_boxes:
        num_labels, cc_labels, stats, _ = cv2.connectedComponentsWithStats(cleaned, connectivity=8)
        for cid in range(1, num_labels):
            cx = int(stats[cid, cv2.CC_STAT_LEFT])
            cy = int(stats[cid, cv2.CC_STAT_TOP])
            cw = int(stats[cid, cv2.CC_STAT_WIDTH])
            ch = int(stats[cid, cv2.CC_STAT_HEIGHT])
            if cw > 48 or ch > 48:
                continue
            cx2, cy2 = cx + cw, cy + ch
            for bx0, by0, bx1, by1 in valid_boxes:
                if bx0 <= cx and by0 <= cy and cx2 <= bx1 and cy2 <= by1:
                    cleaned[cy:cy2, cx:cx2][cc_labels[cy:cy2, cx:cx2] == cid] = 0
                    break

    return cleaned


def _align_and_validate_fixtures(
    obstacles: list[dict[str, Any]],
    width_m: float,
    height_m: float,
    floor_poly: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for o in obstacles:
        nm = str(o.get("name") or "").strip()
        if nm and re.fullmatch(r"\d+(?:\s*/\s*\d+)*", nm) and _classify_label(nm) is None:
            continue
        if o.get("type") == "shelf" and not o.get("polygon") and abs(float(o.get("angle", 0.0))) < 1e-3:
            m_wh = re.search(r"(\d{3,4})\s*[xX×*]\s*(\d{3,4})", nm)
            if m_wh:
                d1 = float(m_wh.group(1)) * 0.001
                d2 = float(m_wh.group(2)) * 0.001
                if 0.25 <= min(d1, d2) and max(d1, d2) <= 3.0:
                    long_d, short_d = max(d1, d2), min(d1, d2)
                    ow, oh = float(o["w"]), float(o["h"])
                    target_w, target_h = (long_d, short_d) if ow >= oh else (short_d, long_d)
                    if abs(ow - target_w) <= 0.35 * target_w and abs(oh - target_h) <= 0.35 * target_h:
                        cx = o["x"] + ow * 0.5
                        cy = o["y"] + oh * 0.5
                        o["w"] = _round2(target_w)
                        o["h"] = _round2(target_h)
                        o["x"] = _round2(max(0.0, min(width_m - o["w"], cx - o["w"] * 0.5)))
                        o["y"] = _round2(max(0.0, min(height_m - o["h"], cy - o["h"] * 0.5)))
        filtered.append(o)

    rect_shelves = [
        o for o in filtered
        if o.get("type") == "shelf" and o.get("fixture") != "partition" and not o.get("polygon") and abs(float(o.get("angle", 0.0))) < 1e-3
    ]
    for axis_key, size_key, limit in (("x", "w", width_m), ("y", "h", height_m)):
        vals = sorted([float(o[axis_key]) for o in rect_shelves])
        if not vals:
            continue
        clusters: list[list[float]] = [[vals[0]]]
        for v in vals[1:]:
            if v - clusters[-1][-1] <= 0.06:
                clusters[-1].append(v)
            else:
                clusters.append([v])
        snap_map = [(c[-1] + 0.001, _round2(sum(c) / len(c))) for c in clusters if len(c) >= 2]
        if snap_map:
            for o in rect_shelves:
                v = float(o[axis_key])
                for c in clusters:
                    if len(c) >= 2 and c[0] - 1e-4 <= v <= c[-1] + 1e-4:
                        aligned = _round2(sum(c) / len(c))
                        o[axis_key] = _round2(max(0.0, min(limit - float(o[size_key]), aligned)))
                        break

    poly = floor_poly if floor_poly and len(floor_poly) >= 3 else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    perim_edges = [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]

    def _can_commit_snap(target_o: dict[str, Any], nx: float, ny: float, nw: float, nh: float) -> bool:
        if nw > 5.5 or nh > 5.5 or nw < 0.15 or nh < 0.15:
            return False
        if floor_poly and len(floor_poly) >= 3 and not _point_in_poly(nx + nw * 0.5, ny + nh * 0.5, floor_poly):
            return False
        for other in filtered:
            if other is target_o or other.get("fixture") == "partition":
                continue
            ix = max(0.0, min(nx + nw, float(other["x"]) + float(other["w"])) - max(nx, float(other["x"])))
            iy = max(0.0, min(ny + nh, float(other["y"]) + float(other["h"])) - max(ny, float(other["y"])))
            inter = ix * iy
            if inter > 0.25 * min(nw * nh, float(other["w"]) * float(other["h"])):
                return False
        return True

    for o in filtered:
        if o.get("fixture") == "partition" or o.get("type") == "entrance" or o.get("polygon") or abs(float(o.get("angle", 0.0))) >= 1e-3:
            continue
        has_wh = bool(re.search(r"(\d{3,4})\s*[xX×*]\s*(\d{3,4})", str(o.get("name") or "")))
        ox, oy, ow, oh = float(o["x"]), float(o["y"]), float(o["w"]), float(o["h"])
        ox_c, oy_c = ox + ow * 0.5, oy + oh * 0.5
        for (ax, ay), (bx, by) in perim_edges:
            if abs(ay - by) <= 0.08:
                ey = (ay + by) * 0.5
                if min(ax, bx) - 0.05 <= ox_c <= max(ax, bx) + 0.05:
                    if 0.02 <= oy - ey <= 0.28:
                        ny, nh = ey, (oh if has_wh else (oy + oh) - ey)
                        if _can_commit_snap(o, ox, ny, ow, nh):
                            o["y"], o["h"] = _round2(ny), _round2(nh)
                            oy, oh = float(o["y"]), float(o["h"])
                            oy_c = oy + oh * 0.5
                    elif 0.02 <= ey - (oy + oh) <= 0.28:
                        ny, nh = ((ey - oh) if has_wh else oy), (oh if has_wh else (ey - oy))
                        if _can_commit_snap(o, ox, ny, ow, nh):
                            o["y"], o["h"] = _round2(ny), _round2(nh)
                            oy, oh = float(o["y"]), float(o["h"])
                            oy_c = oy + oh * 0.5
            elif abs(ax - bx) <= 0.08:
                ex = (ax + bx) * 0.5
                if min(ay, by) - 0.05 <= oy_c <= max(ay, by) + 0.05:
                    if 0.02 <= ox - ex <= 0.28:
                        nx, nw = ex, (ow if has_wh else (ox + ow) - ex)
                        if _can_commit_snap(o, nx, oy, nw, oh):
                            o["x"], o["w"] = _round2(nx), _round2(nw)
                            ox, ow = float(o["x"]), float(o["w"])
                            ox_c = ox + ow * 0.5
                    elif 0.02 <= ex - (ox + ow) <= 0.28:
                        nx, nw = ((ex - ow) if has_wh else ox), (ow if has_wh else (ex - ox))
                        if _can_commit_snap(o, nx, oy, nw, oh):
                            o["x"], o["w"] = _round2(nx), _round2(nw)
                            ox, ow = float(o["x"]), float(o["w"])
                            ox_c = ox + ow * 0.5

    h_parts = [o for o in filtered if o.get("fixture") == "partition" and abs(float(o.get("angle", 0.0))) < 1e-3 and float(o["w"]) >= float(o["h"])]
    v_parts = [o for o in filtered if o.get("fixture") == "partition" and abs(float(o.get("angle", 0.0))) < 1e-3 and float(o["h"]) > float(o["w"])]
    for v in v_parts:
        vy0 = float(v["y"])
        vy1 = vy0 + float(v["h"])
        vxm = float(v["x"]) + float(v["w"]) * 0.5
        h_left = [h for h in h_parts if (float(h["x"]) + float(h["w"])) <= vxm]
        h_right = [h for h in h_parts if float(h["x"]) >= vxm]
        bridged = False
        for hl in h_left:
            hl_ym = float(hl["y"]) + float(hl["h"]) * 0.5
            for hr in h_right:
                hr_ym = float(hr["y"]) + float(hr["h"]) * 0.5
                if abs(hl_ym - hr_ym) <= 0.20:
                    hy0 = min(float(hl["y"]), float(hr["y"]))
                    hy1 = max(float(hl["y"]) + float(hl["h"]), float(hr["y"]) + float(hr["h"]))
                    if vy0 < hy0 and (hy0 - vy1) <= 0.65 and vy1 < hy1:
                        v["h"] = _round2(hy1 - vy0)
                        bridged = True
                        break
            if bridged:
                break

    all_parts = [o for o in filtered if o.get("fixture") == "partition"]
    # Symmetric horizontal AND vertical interior door alignment to adjacent partition stubs
    for d in filtered:
        if d.get("type") != "entrance":
            continue
        dx0, dy0, dw, dh = float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"])
        if dw > dh:
            dx1 = dx0 + dw
            d_ym = dy0 + dh * 0.5
            adj_h = None
            for h in h_parts:
                h_ym = float(h["y"]) + float(h["h"]) * 0.5
                hx0 = float(h["x"])
                hx1 = hx0 + float(h["w"])
                if abs(h_ym - d_ym) <= 0.20 and (abs(hx1 - dx0) <= 0.15 or abs(hx0 - dx1) <= 0.15):
                    adj_h = h_ym
                    break
            if adj_h is not None:
                d["y"] = _round2(max(0.0, min(height_m - dh, adj_h - dh * 0.5)))
                ndy0, ndy1 = float(d["y"]), float(d["y"]) + dh
                new_x0, new_x1 = dx0, dx1
                for pt in all_parts:
                    px0, px1 = float(pt["x"]), float(pt["x"]) + float(pt["w"])
                    py0, py1 = float(pt["y"]), float(pt["y"]) + float(pt["h"])
                    if py1 < ndy0 - 0.15 or py0 > ndy1 + 0.15:
                        continue
                    if abs(px1 - dx0) <= 0.12:
                        new_x0 = px1
                    if abs(px0 - dx1) <= 0.12:
                        new_x1 = px0
                if new_x1 - new_x0 >= 0.45:
                    d["x"] = _round2(new_x0)
                    d["w"] = _round2(new_x1 - new_x0)
        elif dh > dw:
            dy1 = dy0 + dh
            d_xm = dx0 + dw * 0.5
            adj_v = None
            for v in v_parts:
                v_xm = float(v["x"]) + float(v["w"]) * 0.5
                vy0 = float(v["y"])
                vy1 = vy0 + float(v["h"])
                if abs(v_xm - d_xm) <= 0.20 and (abs(vy1 - dy0) <= 0.15 or abs(vy0 - dy1) <= 0.15):
                    adj_v = v_xm
                    break
            if adj_v is not None:
                d["x"] = _round2(max(0.0, min(width_m - dw, adj_v - dw * 0.5)))
                ndx0, ndx1 = float(d["x"]), float(d["x"]) + dw
                new_y0, new_y1 = dy0, dy1
                for pt in all_parts:
                    px0, px1 = float(pt["x"]), float(pt["x"]) + float(pt["w"])
                    py0, py1 = float(pt["y"]), float(pt["y"]) + float(pt["h"])
                    if px1 < ndx0 - 0.15 or px0 > ndx1 + 0.15:
                        continue
                    if abs(py1 - dy0) <= 0.12:
                        new_y0 = py1
                    if abs(py0 - dy1) <= 0.12:
                        new_y1 = py0
                if new_y1 - new_y0 >= 0.45:
                    d["y"] = _round2(new_y0)
                    d["h"] = _round2(new_y1 - new_y0)

    doors = [o for o in filtered if o.get("type") == "entrance"]
    if doors:
        cleaned_out: list[dict[str, Any]] = []
        for o in filtered:
            if (
                o.get("type") != "entrance"
                and o.get("fixture") != "partition"
                and not o.get("polygon")
                and max(float(o["w"]), float(o["h"])) <= 0.95
                and str(o.get("name") or "").strip() in ("", "Toilet", "Sink")
            ):
                ocx = float(o["x"]) + float(o["w"]) * 0.5
                ocy = float(o["y"]) + float(o["h"]) * 0.5
                if _in_door_clearance(ocx, ocy, doors):
                    continue
            cleaned_out.append(o)
        return cleaned_out

    return filtered


def _finalize_doors_and_furniture(
    obstacles: list[dict[str, Any]],
    floor_poly: list[list[float]] | None,
    ocr_items: list[dict[str, Any]],
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
    restroom_polys: list[list[list[float]]],
) -> list[dict[str, Any]]:
    """Differentiate interior vs. exterior door risk and clean ONLY unlabeled outer-wall residue / captions."""
    outer = floor_poly if floor_poly and len(floor_poly) >= 3 else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    perim_edges = [(outer[i], outer[(i + 1) % len(outer)]) for i in range(len(outer))]

    caption_boxes_m: list[tuple[float, float, float, float]] = []
    for it in ocr_items:
        raw_t = str(it.get("text") or "").strip()
        if is_caption_only_label(raw_t):
            bx0 = ((float(it["x0"]) - rx0) / max(1, rw_px)) * width_m
            by0 = ((float(it["y0"]) - ry0) / max(1, rh_px)) * height_m
            bx1 = ((float(it["x1"]) - rx0) / max(1, rw_px)) * width_m
            by1 = ((float(it["y1"]) - ry0) / max(1, rh_px)) * height_m
            if bx1 > bx0 and by1 > by0:
                caption_boxes_m.append((bx0, by0, bx1, by1))

    def _is_parallel_wall_residue(ox: float, oy: float, ow: float, oh: float, edge_tol: float = 0.14) -> bool:
        horiz = ow >= oh
        for (ax, ay), (bx, by) in perim_edges:
            if horiz and abs(ay - by) <= 0.08:
                ey = (ay + by) * 0.5
                if min(abs(oy - ey), abs((oy + oh) - ey)) <= edge_tol:
                    ov = min(ox + ow, max(ax, bx)) - max(ox, min(ax, bx))
                    if ov >= 0.50 * ow:
                        return True
            elif (not horiz) and abs(ax - bx) <= 0.08:
                ex = (ax + bx) * 0.5
                if min(abs(ox - ex), abs((ox + ow) - ex)) <= edge_tol:
                    ov = min(oy + oh, max(ay, by)) - max(oy, min(ay, by))
                    if ov >= 0.50 * oh:
                        return True
        return False

    cleaned: list[dict[str, Any]] = []
    for o in obstacles:
        ox, oy, ow, oh = float(o["x"]), float(o["y"]), float(o["w"]), float(o["h"])
        cx, cy = ox + ow * 0.5, oy + oh * 0.5
        perim_d = _dist_point_to_poly_boundary(cx, cy, outer)
        edge_min_d = min(
            _dist_point_to_poly_boundary(ox, oy, outer),
            _dist_point_to_poly_boundary(ox + ow, oy, outer),
            _dist_point_to_poly_boundary(ox + ow, oy + oh, outer),
            _dist_point_to_poly_boundary(ox, oy + oh, outer),
        )
        if o.get("type") == "entrance":
            if perim_d > 0.35 and edge_min_d > 0.25:
                if max(ow, oh) > 1.85:
                    continue
                upd = dict(o)
                upd["riskWmax"] = 1.0
                upd["riskR0"] = 0.4
                upd["riskR"] = 0.8
                cleaned.append(upd)
            else:
                cleaned.append(o)
            continue

        nm_raw = str(o.get("name") or o.get("label") or "").strip()
        short_s, long_s = min(ow, oh), max(ow, oh)
        if o.get("fixture") == "partition":
            if not o.get("name") and short_s <= 0.28 and _is_parallel_wall_residue(ox, oy, ow, oh, 0.14):
                continue
            cleaned.append(o)
            continue

        # Drop ONLY unlabeled thin perimeter window frames / wall-hugging residual slivers
        if not o.get("name") and short_s <= 0.34 and (long_s / max(0.05, short_s)) >= 2.8 and _is_parallel_wall_residue(ox, oy, ow, oh, 0.14):
            continue

        # Drop unlabeled small floating OCR caption text boxes
        if not o.get("name") and ow <= 1.25 and oh <= 0.65 and not o.get("polygon") and caption_boxes_m:
            box_area = max(1e-4, ow * oh)
            covered = 0.0
            for bx0, by0, bx1, by1 in caption_boxes_m:
                ix = max(0.0, min(ox + ow, bx1) - max(ox, bx0))
                iy = max(0.0, min(oy + oh, by1) - max(oy, by0))
                covered += ix * iy
            if covered / box_area >= 0.52:
                continue

        # Drop unlabeled perimeter slivers inside restrooms (preserve labeled shelves/cabinets/vanities)
        if not nm_raw and restroom_polys and any(_point_in_poly(cx, cy, rp) for rp in restroom_polys):
            if any(_dist_point_to_poly_boundary(cx, cy, rp) <= 0.22 for rp in restroom_polys) and min(ow, oh) <= 0.28:
                continue
        cleaned.append(o)
    return cleaned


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
    floor_poly: list[list[float]] | None = None,
    partitions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    perim_ring = cv2.subtract(room_int, cv2.erode(room_int, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))))
    wall_seed = cv2.bitwise_or(wall_lines_mask, perim_ring)
    gap_px = max(28, int(min(rw_px, rh_px) * 0.085))
    h_close = cv2.morphologyEx(wall_seed, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (gap_px, 3)))
    v_close = cv2.morphologyEx(wall_seed, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, gap_px)))
    split_mask = cv2.dilate(cv2.bitwise_or(h_close, v_close), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    for d in doors:
        dw_d, dh_d = float(d["w"]), float(d["h"])
        cx_d = float(d["x"]) + dw_d * 0.5
        cy_d = float(d["y"]) + dh_d * 0.5
        ang_r = math.radians(float(d.get("angle", 0.0)))
        ca, sa_a = abs(math.cos(ang_r)), abs(math.sin(ang_r))
        eff_w = dw_d * ca + dh_d * sa_a
        eff_h = dw_d * sa_a + dh_d * ca
        x1 = int(((cx_d - eff_w * 0.5) / width_m) * rw_px)
        y1 = int(((cy_d - eff_h * 0.5) / height_m) * rh_px)
        x2 = int(((cx_d + eff_w * 0.5) / width_m) * rw_px)
        y2 = int(((cy_d + eff_h * 0.5) / height_m) * rh_px)
        pad_x = (gap_px // 2) if eff_w >= eff_h else 6
        pad_y = 6 if eff_w >= eff_h else (gap_px // 2)
        cv2.rectangle(split_mask, (max(0, x1 - pad_x), max(0, y1 - pad_y)), (min(rw_px - 1, x2 + pad_x), min(rh_px - 1, y2 + pad_y)), 255, -1)

    spaces = cv2.subtract(room_int, split_mask)
    cnts, _ = cv2.findContours(spaces, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    retail_ctx = has_retail_cues(w[2] for w in raw_ocr_words)
    total_area_approx = sum(cv2.contourArea(c) * (width_m / max(1, rw_px)) * (height_m / max(1, rh_px)) for c in cnts)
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
        texts_in_room = [
            (ox_px - rx0, txt)
            for (ox_px, oy_px, txt) in raw_ocr_words
            if cv2.pointPolygonTest(cnt, (ox_px - rx0, oy_px - ry0), False) >= 0
        ]
        kind, _ = classify_room_zone(
            poly,
            area_m2,
            [t for _, t in texts_in_room],
            0,
            max(area_m2, total_area_approx),
            has_retail_context=retail_ctx,
        )
        rr_xs = sorted([px for px, t in texts_in_room if is_restroom_label(t)]) if kind == "restroom" else []
        rooms_raw.append((area_m2, {"kind": kind, "polygon": poly, "areaM2": _round2(area_m2), "rr_xs": rr_xs}))

    rooms_raw.sort(key=lambda pair: pair[0], reverse=True)
    split_rooms: list[tuple[float, dict[str, Any]]] = []
    for area_m2, rm in rooms_raw:
        rr_xs = rm.pop("rr_xs", [])
        has_two_ocr_clusters = len(rr_xs) >= 2 and ((max(rr_xs) - min(rr_xs)) / max(1, rw_px)) * width_m >= 1.5
        if rm["kind"] == "restroom" and area_m2 >= 7.0 and has_two_ocr_clusters:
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

    v_lines: list[tuple[float, float, float, int]] = []
    h_lines: list[tuple[float, float, float, int]] = []
    if floor_poly and len(floor_poly) >= 3:
        perim_edges = [(floor_poly[i], floor_poly[(i + 1) % len(floor_poly)]) for i in range(len(floor_poly))]
        for (ax, ay), (bx, by) in perim_edges:
            if abs(ax - bx) <= 0.08:
                v_lines.append(((ax + bx) * 0.5, min(ay, by), max(ay, by), 1))
            if abs(ay - by) <= 0.08:
                h_lines.append(((ay + by) * 0.5, min(ax, bx), max(ax, bx), 1))

    if partitions:
        h_segs: list[tuple[float, float, float]] = []
        for p in partitions:
            px_m, py_m, pw_m, ph_m = float(p["x"]), float(p["y"]), float(p["w"]), float(p["h"])
            if ph_m > pw_m:
                v_lines.append((px_m + pw_m * 0.5, py_m, py_m + ph_m, 0))
            else:
                h_segs.append((py_m + ph_m * 0.5, px_m, px_m + pw_m))
        if h_segs:
            h_segs.sort(key=lambda s: s[0])
            groups: list[list[tuple[float, float, float]]] = [[h_segs[0]]]
            for seg in h_segs[1:]:
                if abs(seg[0] - groups[-1][-1][0]) <= 0.15:
                    groups[-1].append(seg)
                else:
                    groups.append([seg])
            for g in groups:
                mean_y = sum(s[0] for s in g) / len(g)
                h_lines.append((mean_y, min(s[1] for s in g), max(s[2] for s in g), 0))

    if v_lines or h_lines:
        for _, rm in rooms_raw:
            snapped_poly: list[list[float]] = []
            for pt in rm["polygon"]:
                px, py = float(pt[0]), float(pt[1])
                v_cands = [c for c in v_lines if c[1] - 0.25 <= py <= c[2] + 0.25 and abs(px - c[0]) <= 0.28]
                if v_cands:
                    px = _round2(min(v_cands, key=lambda c: (c[3], abs(px - c[0])))[0])
                h_cands = [c for c in h_lines if c[1] - 0.25 <= px <= c[2] + 0.25 and abs(py - c[0]) <= 0.28]
                if h_cands:
                    py = _round2(min(h_cands, key=lambda c: (c[3], abs(py - c[0])))[0])
                snapped_poly.append([px, py])
            rm["polygon"] = snapped_poly

    counters: dict[str, int] = {}
    rooms: list[dict[str, Any]] = []
    from .classify import ROOM_PROFILES

    for idx, (_, rm) in enumerate(rooms_raw):
        k = rm["kind"]
        counters[k] = counters.get(k, 0) + 1
        def_name, def_mon, _, _ = ROOM_PROFILES.get(k, ("Room", True, 1.0, "observe"))
        if k == "other":
            rname = f"Room {counters[k]}"
        elif k == "retail":
            rname = "Sales Floor" if counters[k] == 1 else f"Zone {counters[k]}"
        else:
            rname = def_name if counters[k] == 1 else f"{def_name} {counters[k]}"
        rooms.append({
            "id": f"ROOM-{idx + 1}",
            "name": rname,
            "kind": k,
            "polygon": rm["polygon"],
            "monitor": def_mon,
            "areaM2": rm["areaM2"],
        })
    return rooms


def _parse_raster_image(
    raw: bytes,
    mime_type: str,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
    crop_box: dict[str, Any] | None = None,
    vision_tier: str = "standard",
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    """Parse any raster floor-plan upload (CAD, dark mode, colored, rotated/shadowed paper) into Layout JSON."""
    img0 = decode_raster_bgr(raw)
    norm_crop = normalize_crop_box(crop_box)
    img_cropped = crop_raster_bgr(img0, norm_crop)
    cal_cropped = remap_calibration_line(calibration_line, norm_crop)

    disp_bgr, work_bgr, illum_gray, is_dark_mode, _uneven = normalize_polarity_and_illumination(img_cropped)
    img, work_img, illum_norm, cal_use, deskew_deg = deskew_blueprint(
        disp_bgr, work_bgr, illum_gray, is_dark_mode, calibration_line=cal_cropped
    )
    ih, iw = img.shape[:2]
    warnings: list[str] = []
    if abs(deskew_deg) >= 0.5:
        warnings.append(f"Đã tự động xoay thẳng góc nghiêng {deskew_deg:+.1f}°.")

    m_per_px: float | None = None
    if cal_use and cal_use.get("meters", 0) > 0:
        dx_px = (float(cal_use["x2"]) - float(cal_use["x1"])) * iw
        dy_px = (float(cal_use["y2"]) - float(cal_use["y1"])) * ih
        px_dist = max(1.0, math.hypot(dx_px, dy_px))
        m_per_px = float(cal_use["meters"]) / px_dist

    if not prefer_offline:
        from .vision import extract_blueprint_vision_first

        vision_draft = extract_blueprint_vision_first(
            disp_img=img,
            work_img=work_img,
            name=name,
            width_override=width_override,
            height_override=height_override,
            ceiling_height=ceiling_height,
            m_per_px=m_per_px,
            deskew_deg=deskew_deg,
            is_cropped=bool(norm_crop),
            vision_tier=vision_tier,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if vision_draft is not None:
            return vision_draft

    ocr_data = _run_multi_angle_ocr(work_img, progress_cb=progress_cb, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise ValueError("Yêu cầu nhập bản vẽ đã bị hủy.")

    ocr_w = ocr_data["ocr_w"]
    ocr_h = ocr_data["ocr_h"]
    raw_trim_box = ocr_data["trim_box"]
    trim_box = raw_trim_box
    pos_centers = ocr_data["pos_centers"]
    ocr_items = ocr_data["items"]
    ocr_labels = ocr_data["labels"]
    raw_ocr_words = ocr_data["raw_words"]
    retail_ctx = has_retail_cues(w[2] for w in raw_ocr_words)

    _, norm_gray, binary, wall_input_raw, black_ink_raw, shaded_walls_raw, double_walls_raw = _prepare_raster_masks(
        work_img, illum_gray=illum_norm, ocr_items=ocr_items
    )

    if trim_box is not None:
        tl, tt, tr, tb = trim_box
        open3_check = cv2.morphologyEx(wall_input_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
        if tl > 0 and int(np.count_nonzero(open3_check[:, :tl])) >= max(30, ih // 4):
            tl = 0
        if tr < iw and int(np.count_nonzero(open3_check[:, tr:])) >= max(30, ih // 4):
            tr = iw
        if tt > 0 and int(np.count_nonzero(open3_check[:tt, :])) >= max(30, iw // 4):
            tt = 0
        if tb < ih and int(np.count_nonzero(open3_check[tb:, :])) >= max(30, iw // 4):
            tb = ih
        trim_box = (tl, tt, tr, tb) if (tl > 0 or tt > 0 or tr < iw or tb < ih) and (tr > tl + 40 and tb > tt + 40) else None

    wall_input = _apply_trim_box(wall_input_raw, trim_box, border_px=4)
    shaded_walls = _apply_trim_box(shaded_walls_raw, trim_box, border_px=4)
    double_walls = _apply_trim_box(double_walls_raw, trim_box, border_px=4)

    open3 = cv2.morphologyEx(wall_input, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    if min(iw, ih) >= 480:
        open5 = cv2.morphologyEx(wall_input, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
        open4 = cv2.morphologyEx(wall_input, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)), iterations=1)
        if int(np.count_nonzero(open5)) >= max(200, int(np.count_nonzero(open3) * 0.22)):
            solid_walls = open5
        elif int(np.count_nonzero(open4)) >= max(200, int(np.count_nonzero(open3) * 0.25)):
            solid_walls = open4
        else:
            solid_walls = open3
        solid_4 = open4
    else:
        solid_walls = open3
        solid_4 = open3

    # Preserve continuous >=3px angled/diagonal interior walls erased by 4x4/5x5 square OPEN kernels
    diag_walls = np.zeros_like(open3)
    if solid_walls is not open3:
        rem_open3 = cv2.subtract(open3, cv2.dilate(solid_walls, np.ones((3, 3), np.uint8), iterations=1))
        min_diag_len = max(24, int(min(iw, ih) * 0.05))
        hough_diag = cv2.HoughLinesP(rem_open3, 1, math.pi / 180.0, threshold=20, minLineLength=min_diag_len, maxLineGap=6)
        if hough_diag is not None:
            cand_line_mask = np.zeros_like(open3)
            for ln in np.asarray(hough_diag).reshape(-1, 4):
                lx1, ly1, lx2, ly2 = int(ln[0]), int(ln[1]), int(ln[2]), int(ln[3])
                ldx, ldy = lx2 - lx1, ly2 - ly1
                if math.hypot(ldx, ldy) < min_diag_len:
                    continue
                ang_d = abs(math.degrees(math.atan2(abs(ldy), abs(ldx))))
                if 15.0 <= ang_d <= 75.0:
                    cv2.line(cand_line_mask, (lx1, ly1), (lx2, ly2), 255, thickness=5)
            diag_walls = cv2.bitwise_and(open3, cand_line_mask)

    max_ch = np.max(work_img, axis=2)
    min_ch = np.min(work_img, axis=2)
    sat = max_ch.astype(np.int16) - min_ch.astype(np.int16)
    colored_cand = np.where((binary > 0) & (sat >= 38) & (norm_gray < 215), np.uint8(255), np.uint8(0))
    colored_solid = cv2.morphologyEx(colored_cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    colored_solid = _apply_trim_box(colored_solid, trim_box, border_px=4)

    has_solid_walls = float(np.mean(solid_walls > 0)) >= 0.012
    has_shaded_walls = (not has_solid_walls) and float(np.mean(shaded_walls > 0)) >= 0.008

    # Evidence-preserving local CubiCasa5k soft wall fusion (never dilate into empty white space or promote 2px shelf outlines)
    dl_probs = predict_cubicasa_wall_probs_tiled(work_img, progress_cb=progress_cb, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise ValueError("Yêu cầu nhập bản vẽ đã bị hủy.")

    used_cubicasa = dl_probs is not None
    if used_cubicasa and dl_probs is not None:
        if has_solid_walls:
            dl_extra_solid = np.where((solid_4 > 0) & (dl_probs >= 0.45), np.uint8(255), np.uint8(0))
            dl_colored = np.where((colored_solid > 0) & (dl_probs >= 0.35), np.uint8(255), np.uint8(0))
            dl_double = np.where((double_walls > 0) & (dl_probs >= 0.45), np.uint8(255), np.uint8(0))
            thick_raw = cv2.bitwise_or(
                solid_walls,
                cv2.bitwise_or(diag_walls, cv2.bitwise_or(dl_extra_solid, cv2.bitwise_or(dl_colored, dl_double))),
            )
            thick_walls = _apply_trim_box(thick_raw, trim_box, border_px=4)
            long_min = max(30, int(min(iw, ih) * 0.14))
            arch_walls = _filter_components_by_span(thick_walls, long_min)
            if np.any(diag_walls):
                arch_walls = cv2.bitwise_or(arch_walls, _filter_components_by_span(diag_walls, max(20, int(min(iw, ih) * 0.06))))
            if not np.any(arch_walls):
                arch_walls = _filter_components_by_span(thick_walls, max(18, int(min(iw, ih) * 0.05)))
            if not np.any(arch_walls):
                arch_walls = thick_walls
        else:
            struct_raw = cv2.bitwise_or(solid_walls, cv2.bitwise_or(diag_walls, cv2.bitwise_or(colored_solid, double_walls)))
            if has_shaded_walls:
                struct_raw = cv2.bitwise_or(struct_raw, shaded_walls)
            ink_gate = cv2.bitwise_or(_apply_trim_box(binary, trim_box, border_px=4), struct_raw)
            struct_dil = cv2.dilate(struct_raw, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
            struct_score = np.where(struct_raw > 0, np.float32(1.0), np.where(struct_dil > 0, np.float32(0.55), np.float32(0.0)))
            fused_prob = 0.65 * dl_probs + 0.35 * struct_score

            dl_gate_mask = (
                ((fused_prob >= 0.48) | ((dl_probs >= 0.28) & (struct_dil > 0)) | (dl_probs >= 0.60))
                & (ink_gate > 0)
            )
            thick_raw = np.where(dl_gate_mask | (struct_raw > 0), np.uint8(255), np.uint8(0))
            thick_walls = _apply_trim_box(thick_raw, trim_box, border_px=4)
            arch_raw = _apply_trim_box(
                np.where(((dl_probs >= 0.48) & (ink_gate > 0)) | (struct_raw > 0), np.uint8(255), np.uint8(0)),
                trim_box,
                border_px=4,
            )
            min_wall_px = max(18, int(min(iw, ih) * 0.05))
            arch_walls = _filter_components_by_span(arch_raw, min_wall_px)
            if not np.any(arch_walls):
                arch_walls = _filter_components_by_span(thick_walls, min_wall_px)
            if not np.any(arch_walls):
                arch_walls = thick_walls
    else:
        if float(np.mean(solid_walls > 0)) < 0.012:
            if float(np.mean(shaded_walls > 0)) >= 0.008:
                thick_walls = cv2.bitwise_or(solid_walls, cv2.bitwise_or(shaded_walls, diag_walls))
            else:
                thick_walls = cv2.bitwise_or(solid_walls, cv2.bitwise_or(double_walls, diag_walls))
        else:
            thick_walls = cv2.bitwise_or(solid_walls, diag_walls)

        # Preserve diagonal/angled thick walls even when square OPEN eroded thin staircase steps
        diag_fallback = cv2.bitwise_or(wall_input, cv2.bitwise_or(shaded_walls, double_walls))
        long_min = max(30, int(min(iw, ih) * 0.14))
        arch_walls = _filter_components_by_span(thick_walls, long_min)
        if np.any(diag_walls):
            arch_walls = cv2.bitwise_or(arch_walls, _filter_components_by_span(diag_walls, max(20, int(min(iw, ih) * 0.06))))
        if not np.any(arch_walls):
            arch_walls = _filter_components_by_span(diag_fallback, max(20, int(min(iw, ih) * 0.08)))
        if not np.any(arch_walls):
            arch_walls = thick_walls

    wall_union_clean = cv2.bitwise_or(thick_walls, cv2.bitwise_or(shaded_walls, double_walls))
    wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame = _extract_outer_interior(
        wall_union_clean, iw, ih, used_cubicasa, raw_trim_box=raw_trim_box
    )
    # If wall_union_clean locked onto an outer drawing sheet frame (e.g. hatched inner walls were too thin for thick_walls),
    # retry sheet-frame stripping with full wall_input included so the inner architectural building seals cleanly.
    if stripped_frame is None and raw_trim_box is not None and wall_contours:
        _oc0 = max(wall_contours, key=cv2.contourArea)
        _, _, _obw0, _obh0 = cv2.boundingRect(_oc0)
        if _obw0 >= iw * 0.82 and _obh0 >= ih * 0.82:
            _ws_f, _im_f, _pm_f, _wc_f, _sf_f = _extract_outer_interior(
                cv2.bitwise_or(wall_union_clean, wall_input), iw, ih, used_cubicasa, raw_trim_box=raw_trim_box
            )
            if _sf_f is not None and _wc_f:
                wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame = _ws_f, _im_f, _pm_f, _wc_f, _sf_f
    cnt_ok = bool(wall_contours) and cv2.contourArea(max(wall_contours, key=cv2.contourArea)) >= iw * ih * 0.08
    if cnt_ok:
        oc = max(wall_contours, key=cv2.contourArea)
        _, _, ocbw, ocbh = cv2.boundingRect(oc)
        cnt_ok = (cv2.contourArea(oc) / max(1.0, float(ocbw * ocbh))) >= 0.22
    if not cnt_ok:
        wall_in_scoped = wall_input.copy()
        clean_nz = cv2.findNonZero(wall_union_clean)
        if clean_nz is not None:
            cx, cy, cw_c, ch_c = cv2.boundingRect(clean_nz)
            if cw_c >= iw * 0.45 and ch_c >= ih * 0.45:
                scoped_mask = np.zeros_like(wall_input)
                scoped_mask[max(0, cy - 4) : min(ih, cy + ch_c + 4), max(0, cx - 4) : min(iw, cx + cw_c + 4)] = 255
                wall_in_scoped = cv2.bitwise_and(wall_input, scoped_mask)
        wall_union = cv2.bitwise_or(wall_union_clean, wall_in_scoped)
        wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame = _extract_outer_interior(
            wall_union, iw, ih, used_cubicasa, raw_trim_box=raw_trim_box
        )
    if stripped_frame is not None:
        frame_dil = cv2.dilate(stripped_frame, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
        binary = cv2.subtract(binary, frame_dil)
        arch_walls = cv2.subtract(arch_walls, frame_dil)
        thick_walls = cv2.subtract(thick_walls, frame_dil)

    floor_poly: list[list[float]] | None = None
    rx0, ry0, rw_px, rh_px = 0, 0, iw, ih
    footprint_fill = 1.0

    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        cnt_area = cv2.contourArea(outer_cnt)
        if cnt_area > iw * ih * 0.08:
            rx0, ry0, rw_px, rh_px = cv2.boundingRect(outer_cnt)
            rw_px = max(1, rw_px)
            rh_px = max(1, rh_px)
            footprint_fill = max(0.25, min(1.0, float(cnt_area) / float(rw_px * rh_px)))

    if m_per_px is None:
        need_ransac = not ocr_w or not ocr_h
        if not need_ransac and ocr_w and ocr_h:
            img_asp = rw_px / max(1, rh_px)
            ocr_asp = ocr_w / max(0.1, ocr_h)
            if max(img_asp / ocr_asp, ocr_asp / img_asp) > 1.45:
                need_ransac = True
        if need_ransac:
            ransac_mpp = _estimate_scale_ransac(ocr_items, binary, rx0, ry0, rw_px, rh_px)
            if ransac_mpp is not None:
                rw_cand, rh_cand = rw_px * ransac_mpp, rh_px * ransac_mpp
                if 3.0 <= rw_cand <= MAX_DIM_M and 3.0 <= rh_cand <= MAX_DIM_M:
                    m_per_px = ransac_mpp

    area_m2 = _extract_area_m2_from_ocr(ocr_items, raw_ocr_words) if (not m_per_px and not (ocr_w or ocr_h)) else None
    width_m, height_m, scale_confident, scale_warnings = resolve_dimensions(
        span_w=float(rw_px),
        span_h=float(rh_px),
        width_override=width_override,
        height_override=height_override,
        m_per_unit=m_per_px,
        ocr_w=ocr_w,
        ocr_h=ocr_h,
        area_m2=area_m2,
        footprint_fill=footprint_fill,
    )
    warnings.extend(scale_warnings)

    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        if cv2.contourArea(outer_cnt) > iw * ih * 0.08:
            eps = 0.008 * cv2.arcLength(outer_cnt, True)
            approx = cv2.approxPolyDP(outer_cnt, eps, True)
            if len(approx) >= 3:
                floor_poly = _heal_perimeter_door_notches(_snap_orthogonal_polygon([
                    [
                        _round2(max(0.0, min(width_m, ((pt[0][0] - rx0) / rw_px) * width_m))),
                        _round2(max(0.0, min(height_m, ((pt[0][1] - ry0) / rh_px) * height_m))),
                    ]
                    for pt in approx
                ]))

    candidates: list[tuple[float, dict[str, Any]]] = []
    border_pad = max(8, int(min(rw_px, rh_px) * 0.032))
    eroded_int = cv2.erode(interior_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (border_pad * 2 + 1, border_pad * 2 + 1)), iterations=1)
    eroded_int_crop = eroded_int[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    arch_crop_full = arch_walls[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    room_walls = cv2.bitwise_and(arch_crop_full, eroded_int_crop)

    if progress_cb:
        progress_cb("walls", 54, "Đang dựng đồ thị tường phẳng & nút giao tường…")
    wall_segments, raw_partitions, wall_lines_mask = extract_wall_segments_from_mask(
        arch_crop_full,
        binary[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px],
        eroded_int_crop,
        floor_poly,
        rw_px,
        rh_px,
        width_m,
        height_m,
        ceiling_height=ceiling_height,
    )
    for p in raw_partitions:
        candidates.append((float(p["w"]) * float(p["h"]) + 5.0, p))

    room_bin = binary[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px].copy()
    room_int = interior_mask[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    perim_pad = max(
        3,
        min(
            int(min(rw_px, rh_px) * 0.020),
            max(4, int((0.14 / max(1.0, min(width_m, height_m))) * min(rw_px, rh_px))),
        ),
    )
    perim_band = cv2.subtract(room_int, cv2.erode(room_int, cv2.getStructuringElement(cv2.MORPH_RECT, (perim_pad * 2 + 1, perim_pad * 2 + 1))))
    wall_sub = cv2.dilate(cv2.bitwise_or(perim_band, wall_lines_mask), cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    room_fixtures = cv2.bitwise_and(cv2.subtract(room_bin, wall_sub), room_int)
    room_fixtures = _clean_fixture_mask(
        room_fixtures,
        norm_gray[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px],
        arch_walls[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px],
        ocr_items,
        rx0,
        ry0,
        rw_px,
        rh_px,
    )
    close_k = max(3, min(7, int(min(rw_px, rh_px) * 0.006))) | 1
    shelf_close = cv2.morphologyEx(room_fixtures, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k)), iterations=1)

    # On colored/beige floor plans, bright/white-filled fixtures stand out against the darker colored floor
    work_crop = work_img[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    int_pts = work_crop[room_int > 0]
    if int_pts.shape[0] >= 500:
        med_bgr = np.median(int_pts, axis=0).astype(np.int16)
        med_min_ch = int(np.min(med_bgr))
        med_sat = int(np.max(med_bgr)) - med_min_ch
        med_gray = float(0.114 * med_bgr[0] + 0.587 * med_bgr[1] + 0.299 * med_bgr[2])
        diff_med = np.max(np.abs(work_crop.astype(np.int16) - med_bgr.reshape(1, 1, 3)), axis=2)
        floor_cov = float(np.mean(diff_med[room_int > 0] <= 24))
        if med_sat >= 18 and med_min_ch <= 215 and med_gray >= 150.0 and floor_cov >= 0.35:
            wc_min = np.min(work_crop, axis=2)
            wc_max = np.max(work_crop, axis=2)
            wc_sat = wc_max.astype(np.int16) - wc_min.astype(np.int16)
            bright_fix = np.where(
                (room_int > 0)
                & (wall_sub == 0)
                & (wc_min >= min(238, med_min_ch + 32))
                & (wc_sat <= 22),
                np.uint8(255),
                np.uint8(0),
            )
            bright_fix = cv2.morphologyEx(bright_fix, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
            bright_fix = cv2.morphologyEx(bright_fix, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
            # Only keep compact bright fixture blobs (avoid absorbing whole rooms)
            b_cnts, _ = cv2.findContours(bright_fix, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            bright_valid = np.zeros_like(bright_fix)
            max_fix_px = float(rw_px * rh_px) * 0.16
            for bc in b_cnts:
                ba = cv2.contourArea(bc)
                if 120.0 <= ba <= max_fix_px:
                    cv2.drawContours(bright_valid, [bc], -1, 255, -1)
            if np.any(bright_valid):
                shelf_close = cv2.bitwise_or(shelf_close, bright_valid)

    ext_contours, hierarchy = cv2.findContours(shelf_close, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    hier = hierarchy[0] if hierarchy is not None else None

    def _emit_rect_fixture(
        ox: float,
        oy: float,
        ow: float,
        oh: float,
        ang: float,
        px_x: int,
        px_y: int,
        px_bw: int,
        px_bh: int,
        fill_ratio: float | None = None,
    ) -> None:
        is_pos_ocr = any((rx0 + px_x) <= pcx <= (rx0 + px_x + px_bw) and (ry0 + px_y) <= pcy <= (ry0 + px_y + px_bh) for pcx, pcy in pos_centers)
        near_wall = ox < 0.45 or oy < 0.45 or (ox + ow) > (width_m - 0.45) or (oy + oh) > (height_m - 0.45)
        aspect = max(ow, oh) / max(0.1, min(ow, oh))
        if is_pos_ocr:
            item = {"type": "pos", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.1, "angle": ang}
        elif aspect >= 6.0 and min(ow, oh) <= 0.28:
            item = {"type": "shelf", "fixture": "partition", "x": ox, "y": oy, "w": ow, "h": oh, "elev": ceiling_height, "angle": ang}
        elif ow <= 0.65 and oh <= 0.65 and aspect <= 1.6:
            roi_ink = float(np.mean(room_fixtures[px_y : px_y + px_bh, px_x : px_x + px_bw] > 0)) if px_bw > 0 and px_bh > 0 else 1.0
            is_round_stool = fill_ratio is not None and 0.64 <= fill_ratio <= 0.84 and roi_ink < 0.48
            if is_round_stool and not near_wall:
                item = {"type": "shelf", "fixture": "chair", "x": ox, "y": oy, "w": ow, "h": oh, "elev": DEFAULT_ELEV["chair"], "angle": ang}
            else:
                item = {"type": "shelf", "fixture": "column", "x": ox, "y": oy, "w": ow, "h": oh, "elev": ceiling_height, "angle": ang}
        elif near_wall and min(ow, oh) <= 0.75:
            item = {"type": "shelf", "fixture": "wall-shelf", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.8, "angle": ang}
        elif 0.72 <= min(ow, oh) and max(ow, oh) <= 1.65 and aspect <= 1.5 and not near_wall:
            item = {"type": "shelf", "fixture": "promo-island", "x": ox, "y": oy, "w": ow, "h": oh, "elev": DEFAULT_ELEV["promo-island"], "angle": ang}
        else:
            item = {"type": "shelf", "fixture": "gondola", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.45, "angle": ang}
        candidates.append((ow * oh, item))

    norm_gray_crop = norm_gray[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    bg_ref_crop = float(np.percentile(norm_gray_crop, 92)) if norm_gray_crop.size else 255.0
    wall_thresh_crop = min(155, int(round(bg_ref_crop * 0.60)))

    def _try_split_shaded_web(web_cnt: np.ndarray, web_area: float) -> list[np.ndarray]:
        w_mask = np.zeros_like(shelf_close)
        cv2.drawContours(w_mask, [web_cnt], -1, 255, -1)
        w_mask = cv2.bitwise_and(w_mask, shelf_close)
        mask_px = int(np.count_nonzero(w_mask))
        if mask_px < 120:
            return []
        shaded_fill = np.where((w_mask > 0) & (norm_gray_crop >= wall_thresh_crop), np.uint8(255), np.uint8(0))
        shaded_px = int(np.count_nonzero(shaded_fill))
        dark_px = mask_px - shaded_px
        if (shaded_px / max(1, mask_px)) < 0.35 or (dark_px / max(1, mask_px)) < 0.03:
            return []
        sub_cnts, _ = cv2.findContours(shaded_fill, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        valid_subs: list[np.ndarray] = []
        valid_area = 0.0
        for sc in sub_cnts:
            sc_area = cv2.contourArea(sc)
            if sc_area < 80:
                continue
            _, _, sbw, sbh = cv2.boundingRect(sc)
            sow = (sbw / rw_px) * width_m
            soh = (sbh / rh_px) * height_m
            if sow > width_m * 0.88 or soh > height_m * 0.88 or (sow * soh) > (width_m * height_m) * 0.18:
                continue
            if min(sow, soh) < 0.24 or max(sow, soh) < 0.45:
                continue
            s_rect = cv2.minAreaRect(sc)
            s_obb_area = max(1.0, float(s_rect[1][0] * s_rect[1][1]))
            s_aabb_area = max(1.0, float(sbw * sbh))
            s_use_obb = s_obb_area < s_aabb_area * 0.80 and min(s_rect[1]) > 4
            s_fill = sc_area / (s_obb_area if s_use_obb else s_aabb_area)
            if s_fill < 0.60:
                continue
            valid_subs.append(sc)
            valid_area += sc_area
        if len(valid_subs) >= 2 and valid_area >= max(1.0, web_area) * 0.42:
            return valid_subs
        return []

    contour_queue: list[tuple[np.ndarray, int, int]] = [
        (cnt, int(hier[idx][3]) if hier is not None else -1, idx)
        for idx, cnt in enumerate(ext_contours)
    ]

    for cnt, parent_idx, orig_idx in contour_queue:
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
        rect_fill_raw = area / (obb_area if use_obb else aabb_area)
        is_long_clean_shelf = (
            min(eff_w, eff_h) <= 1.25
            and (eff_w * eff_h) <= (width_m * height_m) * 0.16
            and ow <= width_m * 0.88
            and oh <= height_m * 0.88
            and rect_fill_raw >= 0.72
        )

        is_oversized = (
            (not is_long_clean_shelf and (ow > width_m * 0.65 or oh > height_m * 0.65))
            or (eff_w * eff_h) > (width_m * height_m) * 0.20
        )
        if is_oversized:
            if parent_idx == -1 and orig_idx >= 0:
                shaded_subs = _try_split_shaded_web(cnt, area)
                if shaded_subs:
                    contour_queue.extend((sc, -1, -2) for sc in shaded_subs)
                    continue
                web_mask = np.zeros_like(shelf_close)
                cv2.drawContours(web_mask, [cnt], -1, 255, -1)
                web_mask = cv2.bitwise_and(web_mask, shelf_close)
                split_k = 3 if min(rw_px, rh_px) < 1200 else 5
                split_web = cv2.morphologyEx(
                    web_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (split_k, split_k)), iterations=1
                )
                sub_cnts, _ = cv2.findContours(split_web, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for sc in sub_cnts:
                    _, _, sbw, sbh = cv2.boundingRect(sc)
                    sow = (sbw / rw_px) * width_m
                    soh = (sbh / rh_px) * height_m
                    if sow <= width_m * 0.85 and soh <= height_m * 0.85 and (sow * soh) <= (width_m * height_m) * 0.20:
                        contour_queue.append((sc, -1, -2))
            continue
        if max(eff_w, eff_h) < 0.35 or min(eff_w, eff_h) < 0.18:
            continue
        if parent_idx != -1 and (max(eff_w, eff_h) > 5.0 or min(eff_w, eff_h) > 2.2):
            continue

        rect_fill = rect_fill_raw
        if rect_fill < (0.55 if parent_idx != -1 else 0.52):
            if parent_idx == -1 and rect_fill < 0.18 and 0.35 <= max(ow, oh) <= 5.5 and 0.18 <= min(ow, oh) <= 3.0:
                wf_roi = cv2.copyMakeBorder(room_fixtures[y : y + bh, x : x + bw], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=0)
                wf_k = max(11, close_k + 8) | 1
                wf_closed = cv2.morphologyEx(
                    wf_roi, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (wf_k, wf_k)), iterations=1
                )
                wf_cnts, _ = cv2.findContours(wf_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if len(wf_cnts) == 1:
                    wf_area = cv2.contourArea(wf_cnts[0])
                    if wf_area / aabb_area >= 0.55:
                        _emit_rect_fixture(ox, oy, ow, oh, 0.0, x, y, bw, bh)
                continue
            if parent_idx == -1 and 0.18 <= rect_fill < 0.52 and max(ow, oh) >= 1.1:
                has_pos_in_bbox = any(
                    (rx0 + x) <= pcx <= (rx0 + x + bw) and (ry0 + y) <= pcy <= (ry0 + y + bh)
                    for pcx, pcy in pos_centers
                )
                if orig_idx >= 0 and max(ow, oh) >= 1.8 and not has_pos_in_bbox:
                    shaded_subs = _try_split_shaded_web(cnt, area)
                    if shaded_subs:
                        contour_queue.extend((sc, -1, -2) for sc in shaded_subs)
                        continue
                cand_mask = np.zeros_like(shelf_close)
                cv2.drawContours(cand_mask, [cnt], -1, 255, -1)
                cand_mask = cv2.bitwise_and(cand_mask, shelf_close)
                open_k = max(5, close_k + 2) | 1
                opened = cv2.morphologyEx(
                    cand_mask,
                    cv2.MORPH_OPEN,
                    cv2.getStructuringElement(cv2.MORPH_RECT, (open_k, open_k)),
                    iterations=1,
                )
                open_cnts, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                best_open = max(open_cnts, key=cv2.contourArea) if open_cnts else None
                open_area = cv2.contourArea(best_open) if best_open is not None else 0.0
                if open_area < area * 0.28 and not has_pos_in_bbox:
                    if hier is not None and orig_idx >= 0:
                        for c_idx, c_cnt in enumerate(ext_contours):
                            if int(hier[c_idx][3]) != orig_idx:
                                continue
                            hx, hy, hbw, hbh = cv2.boundingRect(c_cnt)
                            hw_m = (hbw / rw_px) * width_m
                            hh_m = (hbh / rh_px) * height_m
                            h_area = cv2.contourArea(c_cnt)
                            if (
                                h_area / max(1.0, float(hbw * hbh)) >= 0.55
                                and 0.18 <= min(hw_m, hh_m) <= 2.2
                                and 0.35 <= max(hw_m, hh_m) <= 5.0
                                and (hw_m * hh_m) <= 5.5
                            ):
                                _emit_rect_fixture((hx / rw_px) * width_m, (hy / rh_px) * height_m, hw_m, hh_m, 0.0, hx, hy, hbw, hbh)
                    else:
                        sub_h, sub_hier = cv2.findContours(cand_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
                        sh0 = sub_hier[0] if sub_hier is not None else None
                        emitted_inner = False
                        if sh0 is not None:
                            for s_idx, s_cnt in enumerate(sub_h):
                                if int(sh0[s_idx][3]) == -1:
                                    continue
                                hx, hy, hbw, hbh = cv2.boundingRect(s_cnt)
                                hw_m = (hbw / rw_px) * width_m
                                hh_m = (hbh / rh_px) * height_m
                                h_area = cv2.contourArea(s_cnt)
                                if (
                                    h_area / max(1.0, float(hbw * hbh)) >= 0.58
                                    and 0.18 <= min(hw_m, hh_m) <= 2.2
                                    and 0.35 <= max(hw_m, hh_m) <= 5.0
                                    and (hw_m * hh_m) <= 5.5
                                ):
                                    _emit_rect_fixture((hx / rw_px) * width_m, (hy / rh_px) * height_m, hw_m, hh_m, 0.0, hx, hy, hbw, hbh)
                                    emitted_inner = True
                        if not emitted_inner:
                            for oc_sub in open_cnts:
                                _, _, sbw, sbh = cv2.boundingRect(oc_sub)
                                sow, soh = (sbw / rw_px) * width_m, (sbh / rh_px) * height_m
                                if 0.24 <= min(sow, soh) <= 2.2 and 0.40 <= max(sow, soh) <= 5.0:
                                    contour_queue.append((oc_sub, -1, -2))
                    continue

                poly_cnt = best_open if (best_open is not None and open_area >= area * 0.35) else cnt
                px_b, py_b, pbw_b, pbh_b = cv2.boundingRect(poly_cnt)
                pox_m = (px_b / rw_px) * width_m
                poy_m = (py_b / rh_px) * height_m
                pow_m = (pbw_b / rw_px) * width_m
                poh_m = (pbh_b / rh_px) * height_m

                eps_obs = 0.010 * cv2.arcLength(poly_cnt, True)
                approx_obs = cv2.approxPolyDP(poly_cnt, eps_obs, True)
                if len(approx_obs) >= 4:
                    rel_poly = [
                        [_round2(((pt[0][0] - px_b) / rw_px) * width_m), _round2(((pt[0][1] - py_b) / rh_px) * height_m)]
                        for pt in approx_obs
                    ]
                    is_pos_poly = any(
                        (rx0 + px_b) <= pcx <= (rx0 + px_b + pbw_b) and (ry0 + py_b) <= pcy <= (ry0 + py_b + pbh_b)
                        for pcx, pcy in pos_centers
                    )
                    candidates.append((cv2.contourArea(poly_cnt) * (width_m / rw_px) * (height_m / rh_px) + 1.0, {
                        "type": "pos" if is_pos_poly else "shelf",
                        "fixture": "food-counter",
                        "x": pox_m,
                        "y": poy_m,
                        "w": pow_m,
                        "h": poh_m,
                        "polygon": rel_poly,
                        "elev": 1.05,
                        "angle": 0.0,
                    }))
                    if hier is not None and orig_idx >= 0:
                        for c_idx, c_cnt in enumerate(ext_contours):
                            if int(hier[c_idx][3]) != orig_idx:
                                continue
                            hx, hy, hbw, hbh = cv2.boundingRect(c_cnt)
                            h_area = cv2.contourArea(c_cnt)
                            hw_m = (hbw / rw_px) * width_m
                            hh_m = (hbh / rh_px) * height_m
                            if (
                                h_area / max(1.0, float(hbw * hbh)) >= 0.55
                                and 0.18 <= min(hw_m, hh_m)
                                and 0.35 <= max(hw_m, hh_m) <= 4.5
                                and (hw_m * hh_m) <= 5.5
                            ):
                                candidates.append((hw_m * hh_m, {
                                    "type": "shelf",
                                    "fixture": "gondola",
                                    "x": (hx / rw_px) * width_m,
                                    "y": (hy / rh_px) * height_m,
                                    "w": hw_m,
                                    "h": hh_m,
                                    "elev": 1.45,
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

        has_pos_rect = any((rx0 + x) <= pcx <= (rx0 + x + bw) and (ry0 + y) <= pcy <= (ry0 + y + bh) for pcx, pcy in pos_centers)
        ink_dens = float(np.mean(room_fixtures[y : y + bh, x : x + bw] > 0)) if bw > 0 and bh > 0 else 1.0
        if not has_pos_rect and min(eff_w, eff_h) >= 1.25 and max(eff_w, eff_h) >= 2.2 and ink_dens < 0.28:
            sub_roi = shelf_close[y : y + bh, x : x + bw]
            sub_h, sub_hier = cv2.findContours(sub_roi, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            sh0 = sub_hier[0] if sub_hier is not None else None
            inner_rects: list[tuple[int, int, int, int, float, float]] = []
            if sh0 is not None:
                for s_idx, s_cnt in enumerate(sub_h):
                    if int(sh0[s_idx][3]) == -1:
                        continue
                    hx, hy, hbw, hbh = cv2.boundingRect(s_cnt)
                    hw_m, hh_m = (hbw / rw_px) * width_m, (hbh / rh_px) * height_m
                    h_area = cv2.contourArea(s_cnt)
                    if h_area / max(1.0, float(hbw * hbh)) >= 0.72 and min(hw_m, hh_m) >= 0.28 and max(hw_m, hh_m) >= 0.45 and (hw_m * hh_m) >= 0.30:
                        inner_rects.append((x + hx, y + hy, hbw, hbh, hw_m, hh_m))
            if len(inner_rects) >= 2:
                for rx_i, ry_i, rw_i, rh_i, rwm_i, rhm_i in inner_rects:
                    _emit_rect_fixture((rx_i / rw_px) * width_m, (ry_i / rh_px) * height_m, rwm_i, rhm_i, 0.0, rx_i, ry_i, rw_i, rh_i)
                continue

        _emit_rect_fixture(ox, oy, ow, oh, ang, x, y, bw, bh, fill_ratio=rect_fill)

    # 4b. Extract enclosed perimeter cooler/counter & quarter-circle swing-door pockets
    pocket_fixtures = room_fixtures.copy()
    p_num, p_cc, p_stats, _ = cv2.connectedComponentsWithStats(pocket_fixtures, connectivity=8)
    for cid in range(1, p_num):
        cx = int(p_stats[cid, cv2.CC_STAT_LEFT])
        cy = int(p_stats[cid, cv2.CC_STAT_TOP])
        cw = int(p_stats[cid, cv2.CC_STAT_WIDTH])
        ch = int(p_stats[cid, cv2.CC_STAT_HEIGHT])
        ca = int(p_stats[cid, cv2.CC_STAT_AREA])
        if max(cw, ch) <= 18 and ca <= 140:
            pocket_fixtures[cy : cy + ch, cx : cx + cw][p_cc[cy : cy + ch, cx : cx + cw] == cid] = 0
    pocket_close = cv2.morphologyEx(pocket_fixtures, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    wall_sub_crop = wall_sub
    pocket_occ = cv2.bitwise_or(pocket_close, wall_sub_crop)
    pockets = cv2.bitwise_and(cv2.bitwise_not(pocket_occ), room_int)
    p_cnts, _ = cv2.findContours(pockets, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rim_k = max(13, perim_pad * 2 + 5) | 1
    room_rim = cv2.subtract(
        room_int,
        cv2.erode(room_int, cv2.getStructuringElement(cv2.MORPH_RECT, (rim_k, rim_k)), borderType=cv2.BORDER_CONSTANT, borderValue=0),
    )
    wall_touch_zone = cv2.bitwise_or(
        cv2.dilate(cv2.bitwise_or(wall_sub_crop, arch_crop_full), cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)), iterations=1),
        room_rim,
    )
    swing_pockets: list[dict[str, Any]] = []
    swing_door_zones: list[tuple[float, float, float, float]] = []
    for pc in p_cnts:
        parea = cv2.contourArea(pc)
        px, py, pbw, pbh = cv2.boundingRect(pc)
        if pbw < 8 or pbh < 8:
            continue
        pow_m = (pbw / rw_px) * width_m
        poh_m = (pbh / rh_px) * height_m
        parea_m = pow_m * poh_m
        p_fill = parea / max(1.0, float(pbw * pbh))
        roi_touch = wall_touch_zone[py : py + pbh, px : px + pbw]
        touch_px = int(np.count_nonzero(roi_touch))
        touch_ratio = float(touch_px) / max(1.0, float(pbw * pbh))
        pox_m = (px / rw_px) * width_m
        poy_m = (py / rh_px) * height_m

        is_pos_pocket = any(
            (rx0 + px) <= pcx <= (rx0 + px + pbw) and (ry0 + py) <= pcy <= (ry0 + py + pbh)
            for pcx, pcy in pos_centers
        )
        if is_pos_pocket and 0.20 <= p_fill <= 0.92 and parea_m >= 0.35 and max(pow_m, poh_m) <= 6.0 and touch_px >= 12:
            eps_pos = 0.012 * cv2.arcLength(pc, True)
            approx_pos = cv2.approxPolyDP(pc, eps_pos, True)
            pos_item: dict[str, Any] = {
                "type": "pos",
                "x": pox_m,
                "y": poy_m,
                "w": pow_m,
                "h": poh_m,
                "elev": 1.05,
                "angle": 0.0,
            }
            if p_fill < 0.68 and len(approx_pos) >= 4:
                pos_item["fixture"] = "food-counter"
                pos_item["polygon"] = [
                    [_round2(((pt[0][0] - px) / rw_px) * width_m), _round2(((pt[0][1] - py) / rh_px) * height_m)]
                    for pt in approx_pos
                ]
            candidates.append((parea_m + 3.0, pos_item))
            continue

        wall_dists = {
            "top": poy_m,
            "bottom": max(0.0, height_m - (poy_m + poh_m)),
            "left": pox_m,
            "right": max(0.0, width_m - (pox_m + pow_m)),
        }
        wall_side, min_wall_d = min(wall_dists.items(), key=lambda kv: kv[1])
        swing_aspect = max(pow_m, poh_m) / max(0.1, min(pow_m, poh_m))
        has_lbl_inside = any(
            (rx0 + px) <= lbl["cx"] <= (rx0 + px + pbw) and (ry0 + py) <= lbl["cy"] <= (ry0 + py + pbh)
            for lbl in ocr_labels
        )
        white_fill_ratio = float(np.mean(norm_gray_crop[py : py + pbh, px : px + pbw] > 225))
        approx_sw = cv2.approxPolyDP(pc, 0.018 * cv2.arcLength(pc, True), True)
        if (
            (min_wall_d <= 0.22 or (min_wall_d <= 0.35 and touch_ratio >= 0.02))
            and 0.38 <= min(pow_m, poh_m) <= 1.20
            and max(pow_m, poh_m) <= 1.30
            and swing_aspect <= 1.55
            and 0.48 <= p_fill <= 0.88
            and len(approx_sw) >= 5
            and not has_lbl_inside
            and white_fill_ratio >= 0.68
        ):
            swing_pockets.append({
                "wall": wall_side,
                "x0": pox_m,
                "y0": poy_m,
                "x1": pox_m + pow_m,
                "y1": poy_m + poh_m,
            })
            swing_door_zones.append((pox_m, poy_m, pox_m + pow_m, poy_m + poh_m))
            continue

        if parea_m > 5.5 or min(pow_m, poh_m) < 0.20 or min(pow_m, poh_m) > 1.25 or max(pow_m, poh_m) < 0.40 or max(pow_m, poh_m) > 4.5:
            continue
        if p_fill < 0.65:
            continue
        if touch_ratio < 0.04:
            continue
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

    swing_doors: list[dict[str, Any]] = []
    for side in ("top", "bottom", "left", "right"):
        side_sw = [s for s in swing_pockets if s["wall"] == side]
        if not side_sw:
            continue
        horiz = side in ("top", "bottom")
        side_sw.sort(key=lambda s: s["x0"] if horiz else s["y0"])
        groups: list[list[dict[str, Any]]] = []
        for sw in side_sw:
            if not groups:
                groups.append([sw])
                continue
            prev = groups[-1][-1]
            if horiz:
                gap = sw["x0"] - prev["x1"]
                perp_ov = min(prev["y1"], sw["y1"]) - max(prev["y0"], sw["y0"])
                span = sw["x1"] - groups[-1][0]["x0"]
            else:
                gap = sw["y0"] - prev["y1"]
                perp_ov = min(prev["x1"], sw["x1"]) - max(prev["x0"], sw["x0"])
                span = sw["y1"] - groups[-1][0]["y0"]
            if gap <= 0.35 and perp_ov >= 0.25 and span <= 2.6:
                groups[-1].append(sw)
            else:
                groups.append([sw])
        for grp in groups:
            mx0 = min(s["x0"] for s in grp)
            my0 = min(s["y0"] for s in grp)
            mx1 = max(s["x1"] for s in grp)
            my1 = max(s["y1"] for s in grp)
            if horiz:
                dw = max(0.75, min(2.6, mx1 - mx0))
                dh = 0.26
                dx = max(0.0, min(width_m - dw, mx0))
                dy = max(0.0, my0 - 0.14) if side == "top" else max(0.0, min(height_m - dh, my1 - 0.12))
            else:
                dw = 0.26
                dh = max(0.75, min(2.6, my1 - my0))
                dy = max(0.0, min(height_m - dh, my0))
                dx = max(0.0, mx0 - 0.14) if side == "left" else max(0.0, min(width_m - dw, mx1 - 0.12))
            swing_doors.append({
                "name": "Main Entrance" if len(grp) >= 2 else "Door",
                "type": "entrance",
                "x": dx,
                "y": dy,
                "w": dw,
                "h": dh,
                "elev": 2.2,
                "angle": 0.0,
            })

    if floor_poly and len(floor_poly) == 4 and wall_lines_mask.any():
        floor_poly = _carve_l_notch_if_present(
            floor_poly, thick_walls, room_walls, candidates, rx0, ry0, rw_px, rh_px, width_m, height_m
        )

    thin_ink = cv2.subtract(
        binary,
        cv2.dilate(cv2.bitwise_or(arch_walls, double_walls), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))),
    )
    for it in ocr_items:
        tx0 = max(0, int(it["x0"]) - 2)
        ty0 = max(0, int(it["y0"]) - 2)
        tx1 = min(iw, int(it["x1"]) + 2)
        ty1 = min(ih, int(it["y1"]) + 2)
        if tx1 > tx0 and ty1 > ty0 and (tx1 - tx0) < iw * 0.35 and (ty1 - ty0) < ih * 0.20:
            thin_ink[ty0:ty1, tx0:tx1] = 0

    dl_doors = predict_cad_doors_tiled(work_img, threshold=0.25, progress_cb=progress_cb, cancel_event=cancel_event)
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

    for gd in _detect_wall_gap_doors(arch_walls, thin_ink, rx0, ry0, rw_px, rh_px, width_m, height_m, floor_poly=floor_poly):
        detected_doors.append(gd)
        candidates.append((gd["w"] * gd["h"] + 7.5, gd))

    for sd in swing_doors:
        scx = sd["x"] + sd["w"] * 0.5
        scy = sd["y"] + sd["h"] * 0.5
        dup_door = any(
            abs((dd["x"] + dd["w"] * 0.5) - scx) < 0.90 and abs((dd["y"] + dd["h"] * 0.5) - scy) < 0.90
            for dd in detected_doors
        )
        if not dup_door:
            detected_doors.append(sd)
            candidates.append((sd["w"] * sd["h"] + 7.2, sd))

    fixture_boxes_m = [
        (float(o["x"]), float(o["y"]), float(o["x"]) + float(o["w"]), float(o["y"]) + float(o["h"]))
        for _, o in candidates
        if o.get("type") in ("shelf", "pos") and o.get("fixture") != "partition"
    ]
    pos_boxes_m = [
        (float(o["x"]), float(o["y"]), float(o["x"]) + float(o["w"]), float(o["y"]) + float(o["h"]))
        for _, o in candidates
        if o.get("type") == "pos"
    ]
    filtered_cands_sw: list[tuple[float, dict[str, Any]]] = []
    for score, cand in candidates:
        is_default_part = cand.get("fixture") == "partition" and (
            not cand.get("name") or cand.get("name") == "Partition Wall"
        )
        px0, py0, px1, py1 = cand["x"], cand["y"], cand["x"] + cand["w"], cand["y"] + cand["h"]
        pcx, pcy = (px0 + px1) * 0.5, (py0 + py1) * 0.5
        parea_c = max(1e-4, cand["w"] * cand["h"])

        if swing_door_zones and cand.get("type") != "entrance":
            is_door_artifact = (is_default_part and max(cand["w"], cand["h"]) <= 1.25) or (
                not cand.get("name") and cand.get("fixture") in ("column", "wall-shelf") and max(cand["w"], cand["h"]) <= 1.25
            )
            if is_door_artifact:
                inside_sw = False
                for zx0, zy0, zx1, zy1 in swing_door_zones:
                    ex0, ey0, ex1, ey1 = zx0 - 0.22, zy0 - 0.22, zx1 + 0.22, zy1 + 0.22
                    if ex0 <= pcx <= ex1 and ey0 <= pcy <= ey1:
                        inside_sw = True
                        break
                    ix = max(0.0, min(px1, ex1) - max(px0, ex0))
                    iy = max(0.0, min(py1, ey1) - max(py0, ey0))
                    if (ix * iy) / parea_c >= 0.35:
                        inside_sw = True
                        break
                if inside_sw:
                    continue

        if is_default_part and max(cand["w"], cand["h"]) <= 4.0 and min(cand["w"], cand["h"]) <= 0.25:
            ax0 = max(0, min(rw_px - 1, int((px0 / max(0.1, width_m)) * rw_px)))
            ay0 = max(0, min(rh_px - 1, int((py0 / max(0.1, height_m)) * rh_px)))
            ax1 = max(ax0 + 1, min(rw_px, int((px1 / max(0.1, width_m)) * rw_px)))
            ay1 = max(ay0 + 1, min(rh_px, int((py1 / max(0.1, height_m)) * rh_px)))
            arch_roi = room_walls[ay0:ay1, ax0:ax1]
            arch_fill = float(np.mean(arch_roi > 0)) if arch_roi.size else 0.0
            if arch_fill < 0.35:
                horiz_p = cand["w"] >= cand["h"]
                p_len = max(1e-4, cand["w"] if horiz_p else cand["h"])

                def _max_span(boxes: list[tuple[float, float, float, float]]) -> float:
                    best = 0.0
                    for fx0, fy0, fx1, fy1 in boxes:
                        if horiz_p:
                            if py0 <= fy1 + 0.20 and py1 >= fy0 - 0.20:
                                best = max(best, min(px1, fx1 + 0.20) - max(px0, fx0 - 0.20))
                        else:
                            if px0 <= fx1 + 0.20 and px1 >= fx0 - 0.20:
                                best = max(best, min(py1, fy1 + 0.20) - max(py0, fy0 - 0.20))
                    return best

                if (pos_boxes_m and (_max_span(pos_boxes_m) / p_len) >= 0.70) or (
                    max(cand["w"], cand["h"]) <= 1.25 and fixture_boxes_m and (_max_span(fixture_boxes_m) / p_len) >= 0.70
                ):
                    continue

        filtered_cands_sw.append((score, cand))
    candidates = filtered_cands_sw

    if progress_cb:
        progress_cb("rooms", 74, "Đang tách vùng phòng & phân loại không gian…")
    rooms = polygonize_rooms_from_wall_graph(
        wall_segments,
        floor_poly,
        detected_doors,
        raw_ocr_words,
        rx0,
        ry0,
        rw_px,
        rh_px,
        width_m,
        height_m,
    )
    if len(rooms) >= 2 and wall_segments and np.any(arch_crop_full):
        arch_tol = cv2.dilate(arch_crop_full, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)), iterations=1)
        room_bin_full = binary[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
        false_room_polys: list[list[list[float]]] = []
        max_r_area = max(float(r.get("areaM2", 0.0)) for r in rooms)
        for r in rooms:
            rpoly = r.get("polygon") or []
            r_area = float(r.get("areaM2", 0.0))
            if len(rpoly) < 3 or r_area >= max_r_area * 0.45:
                continue
            pts_px = np.array(
                [[int((p[0] / max(0.1, width_m)) * rw_px), int((p[1] / max(0.1, height_m)) * rh_px)] for p in rpoly],
                dtype=np.int32,
            )
            rmask = np.zeros((rh_px, rw_px), dtype=np.uint8)
            cv2.fillPoly(rmask, [pts_px], 255)
            ring = cv2.dilate(rmask, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))) - cv2.erode(
                rmask, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
            )
            ring_int = cv2.bitwise_and(ring, eroded_int_crop)
            ring_px = int(np.count_nonzero(ring_int))
            if ring_px < 20:
                continue
            arch_hit = float(np.count_nonzero(cv2.bitwise_and(ring_int, arch_tol))) / float(ring_px)
            if arch_hit < 0.40:
                fill_r = float(np.mean(room_bin_full[rmask > 0] > 0)) if np.any(rmask) else 0.0
                if r.get("kind") == "cashier" or (r_area < 12.0 and fill_r >= 0.30):
                    false_room_polys.append(rpoly)
        if false_room_polys:
            cleaned_segs: list[Any] = []
            for seg in wall_segments:
                if isinstance(seg, dict):
                    sx1, sy1, sx2, sy2 = float(seg["x1"]), float(seg["y1"]), float(seg["x2"]), float(seg["y2"])
                else:
                    (sx1, sy1), (sx2, sy2) = seg[0], seg[1]
                smx = 0.5 * (float(sx1) + float(sx2))
                smy = 0.5 * (float(sy1) + float(sy2))
                px_m = max(0, min(rw_px - 1, int((smx / max(0.1, width_m)) * rw_px)))
                py_m = max(0, min(rh_px - 1, int((smy / max(0.1, height_m)) * rh_px)))
                on_arch = bool(arch_tol[py_m, px_m] > 0)
                if not on_arch and any(_dist_point_to_poly_boundary(smx, smy, fp) <= 0.15 for fp in false_room_polys):
                    continue
                cleaned_segs.append(seg)
            if len(cleaned_segs) < len(wall_segments):
                rooms = polygonize_rooms_from_wall_graph(
                    cleaned_segs,
                    floor_poly,
                    detected_doors,
                    raw_ocr_words,
                    rx0,
                    ry0,
                    rw_px,
                    rh_px,
                    width_m,
                    height_m,
                )
    if not rooms:
        rooms = _extract_rooms_from_walls(
            room_int,
            wall_lines_mask,
            detected_doors,
            raw_ocr_words,
            rx0,
            ry0,
            rw_px,
            rh_px,
            width_m,
            height_m,
            floor_poly=floor_poly,
            partitions=raw_partitions,
        )

    restroom_polys = [r["polygon"] for r in rooms if r.get("kind") == "restroom"]
    if restroom_polys:
        filtered_cands: list[tuple[float, dict[str, Any]]] = []
        for score, cand in candidates:
            if cand.get("type") == "entrance" or cand.get("fixture") == "partition":
                filtered_cands.append((score, cand))
                continue
            cx_m = cand["x"] + cand["w"] * 0.5
            cy_m = cand["y"] + cand["h"] * 0.5
            if any(_point_in_poly(cx_m, cy_m, rp) for rp in restroom_polys):
                if cand.get("angle", 0.0) != 0.0 or max(cand["w"], cand["h"]) > 0.85:
                    continue
                if not cand.get("name"):
                    aspect_rr = max(cand["w"], cand["h"]) / max(0.1, min(cand["w"], cand["h"]))
                    cand["name"] = "Toilet" if aspect_rr >= 1.2 else "Sink"
                    cand["fixture"] = "food-counter"
                    cand["elev"] = 0.85
            filtered_cands.append((score, cand))
        candidates = filtered_cands

    for _, cand in candidates:
        if cand.get("type") == "entrance" or cand.get("fixture") == "partition":
            continue
        matched_texts: list[str] = []
        if cand.get("polygon") and len(cand["polygon"]) >= 3:
            abs_poly = [[cand["x"] + p[0], cand["y"] + p[1]] for p in cand["polygon"]]
            for lbl in ocr_labels:
                lx = ((lbl["cx"] - rx0) / rw_px) * width_m
                ly = ((lbl["cy"] - ry0) / rh_px) * height_m
                if _point_in_poly(lx, ly, abs_poly):
                    matched_texts.append(lbl["text"])
        else:
            cx0, cy0, cx1, cy1 = cand["x"] - 0.15, cand["y"] - 0.15, cand["x"] + cand["w"] + 0.15, cand["y"] + cand["h"] + 0.15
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
                    if not (cand.get("polygon") and cand.get("fixture") == "food-counter" and cls[1] == "gondola"):
                        cand["fixture"] = cls[1]
                    fix_key = cand.get("fixture") or cls[0]
                    cand["elev"] = ceiling_height if fix_key in ("partition", "column") else DEFAULT_ELEV.get(fix_key, 1.45)
                elif cls[0] == "pos":
                    cand.pop("fixture", None)
                    cand["elev"] = 1.1

    def _box_gap(a: dict[str, Any], b: dict[str, Any]) -> float:
        gx = max(0.0, max(a["x"], b["x"]) - min(a["x"] + a["w"], b["x"] + b["w"]))
        gy = max(0.0, max(a["y"], b["y"]) - min(a["y"] + a["h"], b["y"] + b["h"]))
        return math.hypot(gx, gy)

    seating_anchors = [o for _, o in candidates if o.get("fixture") in ("seating", "snack-bar", "food-counter")]
    pos_anchors = [o for _, o in candidates if o.get("type") == "pos"]
    gondola_anchors = [
        o for _, o in candidates if o.get("type") == "shelf" and o.get("fixture") == "gondola" and max(o["w"], o["h"]) >= 1.50
    ]
    for _, cand in candidates:
        if cand.get("name") or cand.get("type") != "shelf":
            continue
        fix = cand.get("fixture")
        if fix == "column" and seating_anchors:
            if any(_box_gap(cand, s) <= 0.45 for s in seating_anchors):
                cand["fixture"] = "chair"
                cand["elev"] = DEFAULT_ELEV["chair"]
                continue
        if fix in ("gondola", "wall-shelf") and min(cand["w"], cand["h"]) <= 0.55 and max(cand["w"], cand["h"]) <= 1.60 and pos_anchors:
            if any(_box_gap(cand, p) <= 0.40 for p in pos_anchors):
                cand["fixture"] = "checkout-rack"
                cand["elev"] = DEFAULT_ELEV["checkout-rack"]
                continue
        if fix == "gondola" and 0.30 <= min(cand["w"], cand["h"]) <= 0.70 and 0.65 <= max(cand["w"], cand["h"]) <= 1.60 and gondola_anchors:
            cand_horiz = cand["w"] >= cand["h"]
            for g in gondola_anchors:
                if g is cand:
                    continue
                g_horiz = g["w"] >= g["h"]
                if cand_horiz != g_horiz and _box_gap(cand, g) <= 0.25:
                    cand["fixture"] = "endcap"
                    cand["elev"] = DEFAULT_ELEV["endcap"]
                    break

    _FALLBACK_FIXTURE_DIMS: dict[str, tuple[float, float]] = {
        "gondola": (1.15, 0.55),
        "wall-shelf": (1.20, 0.45),
        "fridge": (1.20, 0.65),
        "freezer": (1.35, 0.75),
        "locked-cabinet": (1.00, 0.50),
        "endcap": (0.90, 0.50),
        "promo-island": (1.00, 1.00),
        "checkout-rack": (0.85, 0.38),
        "food-counter": (1.20, 0.60),
        "snack-bar": (1.30, 0.65),
        "bakery-case": (1.10, 0.60),
        "seating": (1.10, 0.75),
        "chair": (0.48, 0.48),
        "atm": (0.65, 0.60),
        "basket-stand": (0.55, 0.55),
        "locker": (1.00, 0.48),
        "stairs": (1.80, 1.00),
    }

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
        if _ZONE_HEADER_RE.search(lbl["text"]):
            if cls[0] == "pos":
                nearby = [
                    o for _, o in candidates
                    if o.get("fixture") != "partition"
                    and o.get("type") != "entrance"
                    and not o.get("name")
                    and o["w"] >= 1.2
                    and (o["x"] - 0.4) <= lx <= (o["x"] + o["w"] + 0.4)
                    and abs((o["y"] + o["h"] * 0.5) - ly) <= 1.25
                ]
                if nearby:
                    best_c = min(nearby, key=lambda o: abs((o["y"] + o["h"] * 0.5) - ly))
                    best_c["type"] = "pos"
                    best_c.pop("fixture", None)
                    best_c["name"] = lbl["text"][:40]
                    best_c["elev"] = 1.05
            elif cls[1] in ("seating", "snack-bar", "food-counter"):
                nearby_f = [
                    o for _, o in candidates
                    if o.get("fixture") not in ("partition", "column")
                    and o.get("type") != "entrance"
                    and not o.get("name")
                    and math.hypot((o["x"] + o["w"] * 0.5) - lx, (o["y"] + o["h"] * 0.5) - ly) <= 1.6
                ]
                if nearby_f:
                    best_f = min(nearby_f, key=lambda o: math.hypot((o["x"] + o["w"] * 0.5) - lx, (o["y"] + o["h"] * 0.5) - ly))
                    best_f["fixture"] = cls[1]
                    best_f["name"] = lbl["text"][:40]
                    best_f["elev"] = DEFAULT_ELEV.get(cls[1], 1.05)
            continue
        if cls[0] == "pos":
            nearby_pos = [
                o for _, o in candidates
                if o.get("fixture") != "partition"
                and o.get("type") != "entrance"
                and not o.get("name")
                and (o["x"] - 0.55) <= lx <= (o["x"] + o["w"] + 0.55)
                and (o["y"] - 0.85) <= ly <= (o["y"] + o["h"] + 0.85)
            ]
            if nearby_pos:
                best_p = min(
                    nearby_pos,
                    key=lambda o: math.hypot((o["x"] + o["w"] * 0.5) - lx, (o["y"] + o["h"] * 0.5) - ly),
                )
                best_p["type"] = "pos"
                best_p.pop("fixture", None)
                best_p["name"] = lbl["text"][:40]
                best_p["elev"] = 1.05
                continue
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
        elif cls[1] in _FALLBACK_FIXTURE_DIMS:
            sw, sh = _FALLBACK_FIXTURE_DIMS[cls[1]]
            candidates.append((sw * sh + 2.0, {
                "name": lbl["text"][:40],
                "type": "shelf",
                "fixture": cls[1],
                "x": max(0.0, min(width_m - sw, lx - sw * 0.5)),
                "y": max(0.0, min(height_m - sh, ly - sh * 0.5)),
                "w": sw,
                "h": sh,
                "elev": DEFAULT_ELEV.get(cls[1], 1.45),
                "angle": 0.0,
            }))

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
            if kept.get("polygon") and len(kept["polygon"]) >= 3 and not cand.get("polygon"):
                abs_poly = [[kept["x"] + p[0], kept["y"] + p[1]] for p in kept["polygon"]]
                hits = 0
                for gx in range(5):
                    sx = cx1 + cand["w"] * (gx + 0.5) / 5.0
                    for gy in range(5):
                        sy = cy1 + cand["h"] * (gy + 0.5) / 5.0
                        if _point_in_poly(sx, sy, abs_poly):
                            hits += 1
                if (hits / 25.0) > 0.55:
                    duplicate = True
                    break
                continue
            smaller = min(cand["w"] * cand["h"], kept["w"] * kept["h"])
            if inter / max(1e-6, smaller) > 0.55:
                duplicate = True
                break
        if not duplicate:
            obstacles.append(cand)

    obstacles = _align_and_validate_fixtures(obstacles, width_m, height_m, floor_poly=floor_poly)
    obstacles = _finalize_doors_and_furniture(
        obstacles, floor_poly, ocr_items, rx0, ry0, rw_px, rh_px, width_m, height_m, restroom_polys
    )

    if not obstacles:
        warnings.append("Chế độ OpenCV offline chỉ tách được đường bao chính; hãy bổ sung hoặc kiểm tra vật thể trên bản vẽ.")

    crop_img = img[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    ok_crop, enc_crop = cv2.imencode(".jpg", crop_img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    underlay_url = f"data:image/jpeg;base64,{base64.b64encode(enc_crop.tobytes()).decode('ascii')}" if ok_crop else None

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

    if not prefer_offline:
        vision_bytes = enc_crop.tobytes() if ok_crop else raw
        vision_mime = "image/jpeg" if ok_crop else mime_type
        refined = _try_cloud_vision_refine(
            vision_bytes,
            vision_mime,
            draft,
            ceiling_height,
            ink_mask=room_bin,
            scale_confident=scale_confident,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if refined:
            ref_w = float(refined.get("widthM") or draft["layout"]["widthM"])
            ref_h = float(refined.get("heightM") or draft["layout"]["heightM"])
            ref_poly = _heal_perimeter_door_notches(refined.get("floorPolygon") or draft["layout"].get("floorPolygon"))
            ref_rooms = refined.get("rooms") or draft["layout"].get("rooms")
            ref_restroom_polys = [
                r["polygon"]
                for r in (ref_rooms or [])
                if isinstance(r, dict) and r.get("kind") == "restroom" and isinstance(r.get("polygon"), list) and len(r["polygon"]) >= 3
            ]
            ref_obs = _finalize_doors_and_furniture(
                refined.get("obstacles", obstacles),
                ref_poly,
                ocr_items,
                rx0,
                ry0,
                rw_px,
                rh_px,
                ref_w,
                ref_h,
                ref_restroom_polys,
            )
            return normalize_layout_draft(
                name=name,
                width_m=ref_w,
                height_m=ref_h,
                ceiling_height=ceiling_height,
                floor_polygon=ref_poly,
                obstacles=ref_obs,
                mode="hybrid-cubicasa+vision" if used_cubicasa else "hybrid-opencv+vision",
                confidence=0.90,
                warnings=warnings,
                underlay_data_url=underlay_url,
                rooms=ref_rooms,
            )

    return draft
