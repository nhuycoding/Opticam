"""Construction drawing (DXF, Vector/Scanned PDF, PNG/JPG) -> OptiCam Layout JSON."""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import unicodedata
import urllib.request
from typing import Any, Callable

import cv2
import ezdxf
import fitz  # PyMuPDF
import numpy as np

from .dl_models import (
    _compute_tile_boxes,
    predict_cad_doors,
    predict_cad_doors_tiled,
    predict_cubicasa_wall_mask,
    predict_cubicasa_wall_mask_tiled,
)
from .wall_graph import (
    ROOM_PROFILES,
    extract_wall_segments_from_mask,
    polygonize_rooms_from_wall_graph,
)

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


def _run_multi_angle_ocr(
    img: np.ndarray,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    """Unified multi-angle RapidOCR (with overlapping tiles on large drawings):
    1) Upright pass on full image + overlapping tiles when max(iw, ih) > 1250.
    2) 180-deg flip re-check on low-confidence or unclassified text crops (upscaled + padded).
    3) 90-deg rotated passes on outer left/right 12% margin strips when vertical dimensions weren't read upright.
    """
    empty: dict[str, Any] = {
        "ocr_w": None, "ocr_h": None, "trim_box": None,
        "pos_centers": [], "items": [], "labels": [], "raw_words": [],
    }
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
            if progress_cb:
                progress_cb("ocr", 12 + int(round(((idx + 0.5) / max(1, len(tiles))) * 10)), f"Đang đọc OCR chi tiết (ô {idx + 1}/{len(tiles)})…")
            try:
                tr, _ = ocr(img[ty0:ty1, tx0:tx1])
            except Exception:
                tr = None
            for entry in tr or []:
                box, text, score = entry
                xs = [float(p[0]) + tx0 for p in box]
                ys = [float(p[1]) + ty0 for p in box]
                raw_entries.append((min(xs), min(ys), max(xs), max(ys), str(text).strip(), float(score)))

    # Deduplicate overlapping OCR detections across full image & tiles via box IoU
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

    top_dims: list[float] = []
    bot_dims: list[float] = []
    left_dims: list[float] = []
    right_dims: list[float] = []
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
            or (len(txt) >= 5 and any(c.islower() for c in txt) and any(c.isupper() for c in txt) and " " in txt and _classify_label(txt) is None)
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

        upper = txt.upper()
        if any(k in upper for k in ("THU NGAN", "THU NGÂN", "THU NG", "KVTHU", "QUAY", "QUẦY", "POS", "CASH")):
            pos_centers.append((cx, cy))

        val = _parse_dim_value(txt)
        is_dim = val is not None or bool(re.fullmatch(r"\d{3,5}", txt))
        items.append({
            "x0": bx0, "y0": by0, "x1": bx1, "y1": by1,
            "cx": cx, "cy": cy, "text": txt, "score": sc, "is_dim": is_dim,
        })

        if val is None:
            continue

        # Outer margin bands (top / bottom / left / right 14% strips)
        if cy < ih * 0.14 and bw_px >= bh_px * 0.7:
            top_dims.append(val)
            trim_top = max(trim_top, min(int(ih * 0.2), int(by1) + pad))
        elif cy > ih * 0.86 and bw_px >= bh_px * 0.7:
            bot_dims.append(val)
            trim_bot = min(trim_bot, max(int(ih * 0.8), int(by0) - pad))
        elif cx < iw * 0.14:
            left_dims.append(val)
            trim_left = max(trim_left, min(int(iw * 0.2), int(bx1) + pad))
        elif cx > iw * 0.86:
            right_dims.append(val)
            trim_right = min(trim_right, max(int(iw * 0.8), int(bx0) - pad))

    # 90-deg rotated OCR on outer left/right 18% margin strips AND tall-narrow interior crops when vertical dimensions weren't read upright
    if not left_dims and not right_dims and iw >= 120 and ih >= 120:
        strip_w = max(24, int(iw * 0.18))
        for side, x_off, strip in (
            ("left", 0, img[:, :strip_w]),
            ("right", iw - strip_w, img[:, iw - strip_w :]),
        ):
            best_vals: list[float] = []
            best_boxes: list[tuple[float, float, float, float]] = []
            for rot_code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
                try:
                    r_rot, _ = ocr(cv2.rotate(strip, rot_code))
                except Exception:
                    r_rot = None
                vals: list[float] = []
                rboxes: list[tuple[float, float, float, float]] = []
                sh_s, sw_s = strip.shape[:2]
                for entry in r_rot or []:
                    rbox, rtxt, rsc = entry
                    if float(rsc) < 0.55:
                        continue
                    v = _parse_dim_value(str(rtxt))
                    if v is not None:
                        vals.append(v)
                        # Map rotated strip box back to original image x-coordinates for trim_box
                        pts_orig = []
                        for rx, ry in rbox:
                            if rot_code == cv2.ROTATE_90_CLOCKWISE:
                                ox, oy = float(ry), float(sh_s - 1 - rx)
                            else:
                                ox, oy = float(sw_s - 1 - ry), float(rx)
                            pts_orig.append((ox + x_off, oy))
                        oxs = [p[0] for p in pts_orig]
                        oys = [p[1] for p in pts_orig]
                        rboxes.append((min(oxs), min(oys), max(oxs), max(oys)))
                if sum(vals) > sum(best_vals):
                    best_vals = vals
                    best_boxes = rboxes
            if best_vals:
                if side == "left":
                    left_dims = best_vals
                    for rx0_b, _, rx1_b, _ in best_boxes:
                        trim_left = max(trim_left, min(int(iw * 0.2), int(rx1_b) + pad))
                else:
                    right_dims = best_vals
                    for rx0_b, _, rx1_b, _ in best_boxes:
                        trim_right = min(trim_right, max(int(iw * 0.8), int(rx0_b) - pad))

    # Re-read tall-narrow interior OCR boxes rotated 90 deg so vertical CAD dimensions inside the plan are captured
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
                    if v90 is not None:
                        if it["cx"] < iw * 0.14:
                            left_dims.append(v90)
                        elif it["cx"] > iw * 0.86:
                            right_dims.append(v90)

    ocr_w = max((sum(top_dims) if top_dims else 0.0), (sum(bot_dims) if bot_dims else 0.0))
    ocr_h = max((sum(left_dims) if left_dims else 0.0), (sum(right_dims) if right_dims else 0.0))
    w_est = round(ocr_w, 2) if 3.0 <= ocr_w <= 40.0 else None
    h_est = round(ocr_h, 2) if 3.0 <= ocr_h <= 40.0 else None
    trim_box = (trim_left, trim_top, trim_right, trim_bot) if (trim_right > trim_left + 40 and trim_bot > trim_top + 40) else None

    labels: list[dict[str, Any]] = []
    raw_words: list[tuple[float, float, str]] = []
    for it in items:
        raw_words.append((it["cx"], it["cy"], it["text"]))
        txt = it["text"]
        if not txt or len(txt) < 2 or it["score"] < 0.55 or _parse_dim_value(txt) is not None:
            continue
        upper = txt.upper()
        if any(skip in upper for skip in ("WHEEL", "CHAIR", "TURNING", "RADIUS", "CONVENIENCE")):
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


def _analyze_ocr_dimensions(
    img: np.ndarray,
) -> tuple[float | None, float | None, tuple[int, int, int, int] | None, list[tuple[float, float]]]:
    """Read dimension numbers via multi-angle RapidOCR, compute outer margin trim box, and locate POS text."""
    res = _run_multi_angle_ocr(img)
    return res["ocr_w"], res["ocr_h"], res["trim_box"], res["pos_centers"]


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
})

DEFAULT_ELEV = {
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
        lbl_raw = obs.get("name") or obs.get("label")
        lbl_lower = str(lbl_raw or "").lower()
        has_wheel_turn = "wheel" in lbl_lower or "turning" in lbl_lower
        is_seating_table = (
            otype != "entrance"
            and fixture not in ("partition", "column")
            and not has_wheel_turn
            and (
                fixture == "seating"
                or any(
                    k in lbl_lower
                    for k in ("table", "seating", "booth", "dining", "lounge", "ban an", "bàn ăn", "ban ghe", "bàn ghế", "khu ngoi", "khu ngồi")
                )
            )
        )
        is_chair = (
            otype != "entrance"
            and fixture not in ("partition", "column")
            and not has_wheel_turn
            and not is_seating_table
            and (
                fixture == "chair"
                or any(k in lbl_lower for k in ("chair", "stool", "ghế", "ghe ngoi", "ghế ngồi"))
            )
        )
        if otype != "entrance" and any(k in lbl_lower for k in ("ordering", "order counter")):
            otype = "pos"
            fixture = None
        elif is_seating_table:
            otype = "shelf"
            fixture = "seating"
        elif is_chair:
            otype = "shelf"
            fixture = "chair"
        elev_default = ceil_h if fixture in ("partition", "column") else DEFAULT_ELEV.get(fixture or otype, 1.45)
        elev = max(0.3, min(ceil_h, float(obs.get("elev", elev_default))))
        if is_seating_table:
            elev = min(elev, 0.75)
        elif is_chair:
            elev = min(elev, 0.60)
        elif otype == "pos" and "ordering" in lbl_lower:
            elev = min(max(elev, 0.95), 1.15)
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
        if lbl_raw:
            lbl_str = str(lbl_raw)[:40]
            item["name"] = lbl_str
            item["label"] = lbl_str
        else:
            item["label"] = "POS" if otype == "pos" else "Cửa" if otype == "entrance" else "Kệ"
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
        elif is_seating_table or is_chair or fixture == "basket-stand":
            item.update({"riskCategory": "bulky", "riskWmax": 1.5, "riskR0": 0.4, "riskR": 1.0})
        else:
            item.update({"riskCategory": "standard", "riskWmax": 3, "riskR0": 1, "riskR": 2})
        clean_obs.append(item)

    clean_rooms: list[dict[str, Any]] | None = None
    if rooms:
        clean_rooms = []
        for idx, rm in enumerate(rooms[:32]):
            rpoly = rm.get("polygon") or []
            if len(rpoly) < 3:
                continue
            rkind = str(rm.get("kind") or "retail")
            if rkind not in ROOM_PROFILES:
                rkind = "other"
            _, def_mon, def_w, def_dori = ROOM_PROFILES[rkind]
            rm_mon = bool(rm.get("monitor", def_mon))
            clean_rooms.append({
                "id": str(rm.get("id") or f"ROOM-{idx + 1}"),
                "name": str(rm.get("name") or f"Room {idx + 1}")[:40],
                "kind": rkind,
                "polygon": [[_round2(pt[0]), _round2(pt[1])] for pt in rpoly[:32]],
                "monitor": rm_mon,
                **({"areaM2": _round2(float(rm["areaM2"]))} if rm.get("areaM2") and float(rm["areaM2"]) > 0 else {}),
                "riskWeight": float(rm["riskWeight"]) if rm.get("riskWeight") is not None else (def_w if rm_mon else 0.0),
                "doriTarget": str(rm.get("doriTarget") or (def_dori if rm_mon else "none")),
            })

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
            **({"rooms": clean_rooms} if clean_rooms else {}),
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
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    if progress_cb:
        progress_cb("parse", 15, "Đang đọc thực thể CAD từ file DXF…")
    doc = ezdxf.read(io.StringIO(raw.decode("utf-8", errors="replace")))
    msp = doc.modelspace()
    warnings: list[str] = []

    closed_loops: list[tuple[str, list[tuple[float, float]]]] = []
    segments: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    door_pts: list[tuple[float, float]] = []
    text_ents: list[tuple[tuple[float, float], str]] = []
    all_pts: list[tuple[float, float]] = []
    virtual_budget = [2000]

    def _collect_dxf_entity(ent: Any, layer_override: str | None = None, depth: int = 0) -> None:
        etype = ent.dxftype()
        layer = (layer_override or getattr(ent.dxf, "layer", "") or "").upper()
        if etype == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
            if len(pts) >= 2:
                all_pts.extend(pts)
                if ent.closed or (len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3):
                    closed_loops.append((layer, pts))
                else:
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))
        elif etype == "POLYLINE":
            try:
                pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in ent.vertices]
            except Exception:
                pts = []
            if len(pts) >= 2:
                all_pts.extend(pts)
                if getattr(ent, "is_closed", False) or (len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3):
                    closed_loops.append((layer, pts))
                else:
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))
        elif etype == "LINE":
            p1 = (float(ent.dxf.start.x), float(ent.dxf.start.y))
            p2 = (float(ent.dxf.end.x), float(ent.dxf.end.y))
            all_pts.extend([p1, p2])
            segments.append((layer, p1, p2))
        elif etype == "CIRCLE":
            c = ent.dxf.center
            r = float(ent.dxf.radius)
            if r > 0:
                cx_c, cy_c = float(c.x), float(c.y)
                pts = [(cx_c - r, cy_c - r), (cx_c + r, cy_c - r), (cx_c + r, cy_c + r), (cx_c - r, cy_c + r)]
                all_pts.extend(pts)
                closed_loops.append((layer, pts))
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
            elif depth < 2 and virtual_budget[0] > 0:
                try:
                    sub_layer = f"{layer} {bname}".strip()
                    for sub in ent.virtual_entities():
                        if virtual_budget[0] <= 0:
                            break
                        virtual_budget[0] -= 1
                        _collect_dxf_entity(sub, layer_override=sub_layer, depth=depth + 1)
                except Exception:
                    pass
        elif etype in ("TEXT", "MTEXT"):
            try:
                ins = ent.dxf.insert
                txt_val = ent.dxf.text if etype == "TEXT" else ent.plain_text()
                if txt_val and str(txt_val).strip():
                    text_ents.append(((float(ins.x), float(ins.y)), str(txt_val).strip()))
            except Exception:
                pass

    for ent in msp:
        _collect_dxf_entity(ent)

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

    if progress_cb:
        progress_cb("rooms", 55, "Đang dựng đồ thị tường & tách phòng từ DXF…")

    floor_poly: list[list[float]] | None = None
    outer_idx = -1
    if closed_loops:
        wall_loops = [(i, lp) for i, (lyr, lp) in enumerate(closed_loops) if any(k in lyr for k in ("WALL", "TUONG", "BOUND", "FLOOR", "0"))]
        pool = wall_loops if wall_loops else list(enumerate([lp for _, lp in closed_loops]))
        outer_idx, outer_lp = max(pool, key=lambda pair: _poly_area(pair[1]))
        if len(outer_lp) >= 3:
            floor_poly = [to_opticam(p) for p in outer_lp]

    obstacles: list[dict[str, Any]] = []
    dxf_doors: list[dict[str, Any]] = []
    dxf_wall_segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    text_ents_m = [(to_opticam(pt), txt) for pt, txt in text_ents]

    for i, (lyr, lp) in enumerate(closed_loops):
        if i == outer_idx:
            continue
        pts_m = [to_opticam(p) for p in lp]
        xs = [p[0] for p in pts_m]
        ys = [p[1] for p in pts_m]
        ox0_m, oy0_m, ox1_m, oy1_m = min(xs), min(ys), max(xs), max(ys)
        ow = max(0.2, ox1_m - ox0_m)
        oh = max(0.2, oy1_m - oy0_m)
        if ow > target_w * 0.85 and oh > target_h * 0.85:
            continue
        matched_lbls = [txt for (tx, ty), txt in text_ents_m if (ox0_m - 0.15) <= tx <= (ox1_m + 0.15) and (oy0_m - 0.15) <= ty <= (oy1_m + 0.15)]
        lbl_str = " / ".join(dict.fromkeys(matched_lbls)) if matched_lbls else ""
        lbl_cls = _classify_label(lbl_str) if lbl_str else None
        if any(k in lyr for k in ("POS", "CASH", "QUAY")) or (lbl_cls and lbl_cls[0] == "pos"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "pos", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": 1.1})
        elif any(k in lyr for k in ("DOOR", "CUA", "ENTRANCE")) or (lbl_cls and lbl_cls[0] == "entrance"):
            d_obj = {**({"name": lbl_str[:40]} if lbl_str else {}), "type": "entrance", "x": ox0_m, "y": oy0_m, "w": max(0.9, ow), "h": max(0.2, oh), "elev": 2.2}
            obstacles.append(d_obj)
            dxf_doors.append(d_obj)
        elif any(k in lyr for k in ("ATM",)) or (lbl_cls and lbl_cls[1] == "atm"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "atm", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["atm"]})
        elif any(k in lyr for k in ("FREEZ", "DONG")) or (lbl_cls and lbl_cls[1] == "freezer"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "freezer", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["freezer"]})
        elif any(k in lyr for k in ("FRIDGE", "COOLER", "LANH")) or (lbl_cls and lbl_cls[1] == "fridge"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "fridge", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["fridge"]})
        elif any(k in lyr for k in ("LOCKED", "TOBAC", "VALUAB")) or (lbl_cls and lbl_cls[1] == "locked-cabinet"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "locked-cabinet", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["locked-cabinet"]})
        elif any(k in lyr for k in ("BAKER", "PASTRY", "CAKE")) or (lbl_cls and lbl_cls[1] == "bakery-case"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "bakery-case", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["bakery-case"]})
        elif any(k in lyr for k in ("SNACK", "COFFEE", "CAFE")) or (lbl_cls and lbl_cls[1] == "snack-bar"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "snack-bar", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["snack-bar"]})
        elif any(k in lyr for k in ("CHAIR", "STOOL", "GHE")) or (lbl_cls and lbl_cls[1] == "chair"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "chair", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["chair"]})
        elif any(k in lyr for k in ("SEAT", "DINING", "TABLE", "LOUNGE")) or (lbl_cls and lbl_cls[1] == "seating"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "seating", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["seating"]})
        elif any(k in lyr for k in ("BASKET", "CART", "GIO")) or (lbl_cls and lbl_cls[1] == "basket-stand"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "basket-stand", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["basket-stand"]})
        elif any(k in lyr for k in ("PROMO", "ISLAND")) or (lbl_cls and lbl_cls[1] == "promo-island"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "promo-island", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["promo-island"]})
        elif any(k in lyr for k in ("ENDCAP",)) or (lbl_cls and lbl_cls[1] == "endcap"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "endcap", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["endcap"]})
        elif any(k in lyr for k in ("LOCKER",)) or (lbl_cls and lbl_cls[1] == "locker"):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "locker", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV["locker"]})
        elif any(k in lyr for k in ("COL", "COT")) or (ow <= 0.7 and oh <= 0.7 and not lbl_cls):
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "column", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": ceiling_height})
        else:
            fix_kind = (lbl_cls[1] if lbl_cls and lbl_cls[1] else "gondola")
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": fix_kind, "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": DEFAULT_ELEV.get(fix_kind, 1.45)})

    has_explicit_walls = any(any(k in lyr for k in ("WALL", "PART", "TUONG", "VACH")) or lyr in ("", "0") for lyr, _, _ in segments)
    for lyr, p1, p2 in segments:
        is_wall_layer = any(k in lyr for k in ("WALL", "PART", "TUONG", "VACH"))
        is_anno_layer = any(k in lyr for k in ("DIM", "TEXT", "ANNO", "GRID", "AXIS", "HATCH", "DEFPOINTS", "FURN"))
        a, b = to_opticam(p1), to_opticam(p2)
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if not is_wall_layer and not (lyr in ("", "0") and length >= 0.8) and (has_explicit_walls or is_anno_layer or length < 0.8):
            continue
        if length < 0.4:
            continue
        # Skip outer perimeter segments when they hug the room bounds
        if (abs(dx) < 0.05 and (abs(a[0]) < 0.1 or abs(a[0] - target_w) < 0.1)) or (
            abs(dy) < 0.05 and (abs(a[1]) < 0.1 or abs(a[1] - target_h) < 0.1)
        ):
            continue
        dxf_wall_segs.append(((a[0], a[1]), (b[0], b[1]), 0.15))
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

    if floor_poly is None and dxf_wall_segs:
        floor_poly = [[0.0, 0.0], [_round2(target_w), 0.0], [_round2(target_w), _round2(target_h)], [0.0, _round2(target_h)]]

    for dp in door_pts:
        p = to_opticam(dp)
        d_obj = {"type": "entrance", "x": p[0] - 0.5, "y": p[1] - 0.1, "w": 1.0, "h": 0.2, "elev": 2.2}
        obstacles.append(d_obj)
        dxf_doors.append(d_obj)

    dxf_rooms: list[dict[str, Any]] | None = None
    if dxf_wall_segs:
        dxf_rw = max(1, int(round(target_w * 100.0)))
        dxf_rh = max(1, int(round(target_h * 100.0)))
        dxf_words = [(to_opticam(pt)[0] * 100.0, to_opticam(pt)[1] * 100.0, txt) for pt, txt in text_ents]
        dxf_rooms = polygonize_rooms_from_wall_graph(
            dxf_wall_segs,
            floor_poly,
            dxf_doors,
            dxf_words,
            0,
            0,
            dxf_rw,
            dxf_rh,
            target_w,
            target_h,
        )

    if not obstacles:
        warnings.append("DXF chỉ có đường bao tường; hãy bổ sung quầy POS, cửa và kệ trong giao diện 2.5D.")

    if progress_cb:
        progress_cb("finalize", 100, "Hoàn tất chuyển đổi bản vẽ DXF.")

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
        rooms=dxf_rooms,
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
        '"rotatedOrIconLabels": [{"name": "Register / POS", "type": "pos|shelf|entrance", "fixture": "gondola|wall-shelf|fridge|freezer|locked-cabinet|endcap|promo-island|checkout-rack|food-counter|snack-bar|bakery-case|seating|chair|atm|basket-stand|locker|null", "region": "top-left|top-right|bottom-left|bottom-right|center"}]}. '
        "Include upside-down/rotated text or icon-only items (e.g. Chair, Stool, Dining Table, Snack Bar, Bakery Case, ATM, Basket Stand, Tobacco/Locked Cabinet, Promo Island, Endcap, Checkout Rack, Freezer, Cooler, Locker, Toilet, Sink, Register/POS, Hot Dogs/Nacho, Tủ hải sản, Bàn bếp)."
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
    floor_poly: list[list[float]] | None = None,
    partitions: list[dict[str, Any]] | None = None,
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
            (ox_px - rx0, txt.upper())
            for (ox_px, oy_px, txt) in raw_ocr_words
            if cv2.pointPolygonTest(cnt, (ox_px - rx0, oy_px - ry0), False) >= 0
        ]
        joined = " ".join(t for _, t in texts_in_room)
        if area_m2 <= 22.0 and any(k in joined for k in ("WHEEL", "CHAIR", "TURNING", "RESTROOM", "TOILET", "WC", "NHA VE SINH")):
            kind = "restroom"
            rr_xs = sorted([px for px, t in texts_in_room if any(k in t for k in ("WHEEL", "CHAIR", "TURNING", "RESTROOM", "TOILET", "WC", "NHA VE SINH"))])
        elif area_m2 <= 35.0 and any(k in joined for k in ("STORAGE", "KHO", "STOCK")):
            kind = "storage"
            rr_xs = []
        elif area_m2 <= 35.0 and any(k in joined for k in ("OFFICE", "VAN PHONG", "VĂN PHÒNG")):
            kind = "office"
            rr_xs = []
        else:
            kind = "retail"
            rr_xs = []
        rooms_raw.append((area_m2, {"kind": kind, "polygon": poly, "areaM2": _round2(area_m2), "rr_xs": rr_xs}))

    rooms_raw.sort(key=lambda pair: pair[0], reverse=True)
    # Split combined restroom zone when either online structure plan OR multiple separated OCR restroom clusters exist
    expected_restrooms = sum(
        1 for er in (structure_plan or {}).get("expectedRooms", [])
        if isinstance(er, dict) and er.get("kind") == "restroom"
    )
    split_rooms: list[tuple[float, dict[str, Any]]] = []
    for area_m2, rm in rooms_raw:
        rr_xs = rm.pop("rr_xs", [])
        has_two_ocr_clusters = len(rr_xs) >= 2 and ((max(rr_xs) - min(rr_xs)) / max(1, rw_px)) * width_m >= 1.5
        if rm["kind"] == "restroom" and area_m2 >= 7.0 and (expected_restrooms >= 2 or has_two_ocr_clusters):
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
                v_cands = [
                    c for c in v_lines
                    if c[1] - 0.25 <= py <= c[2] + 0.25 and abs(px - c[0]) <= 0.28
                ]
                if v_cands:
                    px = _round2(min(v_cands, key=lambda c: (c[3], abs(px - c[0])))[0])
                h_cands = [
                    c for c in h_lines
                    if c[1] - 0.25 <= px <= c[2] + 0.25 and abs(py - c[0]) <= 0.28
                ]
                if h_cands:
                    py = _round2(min(h_cands, key=lambda c: (c[3], abs(py - c[0])))[0])
                snapped_poly.append([px, py])
            rm["polygon"] = snapped_poly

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


def _extend_partition_walls(
    partitions: list[dict[str, Any]],
    floor_poly: list[list[float]] | None,
    ink_crop: np.ndarray,
    rw_px: int,
    rh_px: int,
    width_m: float,
    height_m: float,
) -> list[dict[str, Any]]:
    """Extend interior partition walls along ink in ink_crop and snap flush to perimeter & intersecting walls."""
    if not partitions or rw_px <= 0 or rh_px <= 0 or width_m <= 0 or height_m <= 0:
        return partitions

    poly = floor_poly if floor_poly and len(floor_poly) >= 3 else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    perim_edges = [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]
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

    # Step 2: Snap flush to perimeter floor_poly edges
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

    def _gap_has_ink(gx0: float, gy0: float, gx1: float, gy1: float) -> bool:
        px0 = max(0, min(rw_px - 1, int(math.floor((min(gx0, gx1) / width_m) * rw_px))))
        py0 = max(0, min(rh_px - 1, int(math.floor((min(gy0, gy1) / height_m) * rh_px))))
        px1 = max(px0 + 1, min(rw_px, int(math.ceil((max(gx0, gx1) / width_m) * rw_px))))
        py1 = max(py0 + 1, min(rh_px, int(math.ceil((max(gy0, gy1) / height_m) * rh_px))))
        roi = ink_crop[py0:py1, px0:px1]
        return bool(roi.size and float(np.mean(roi > 0)) >= 0.25)

    # Step 3: Flush snap to perpendicular interior partition walls (T-junctions & L-corners)
    h_boxes = [b for b in boxes if b["is_horiz"]]
    v_boxes = [b for b in boxes if not b["is_horiz"]]
    for hb in h_boxes:
        hym = (hb["y0"] + hb["y1"]) * 0.5
        for vb in v_boxes:
            vxm = (vb["x0"] + vb["x1"]) * 0.5
            if vb["y0"] - 0.25 <= hym <= vb["y1"] + 0.25:
                gap_l = hb["x0"] - vb["x1"]
                if 0.0 <= gap_l <= 0.25 and (gap_l <= 0.10 or _gap_has_ink(vb["x1"], hb["y0"], hb["x0"], hb["y1"])):
                    hb["x0"] = vb["x0"]
                gap_r = vb["x0"] - hb["x1"]
                if 0.0 <= gap_r <= 0.25 and (gap_r <= 0.10 or _gap_has_ink(hb["x1"], hb["y0"], vb["x0"], hb["y1"])):
                    hb["x1"] = vb["x1"]
            if hb["x0"] - 0.25 <= vxm <= hb["x1"] + 0.25:
                gap_t = vb["y0"] - hb["y1"]
                if 0.0 <= gap_t <= 0.25 and (gap_t <= 0.10 or _gap_has_ink(vb["x0"], hb["y1"], vb["x1"], vb["y0"])):
                    vb["y0"] = hb["y0"]
                gap_b = hb["y0"] - vb["y1"]
                if 0.0 <= gap_b <= 0.25 and (gap_b <= 0.10 or _gap_has_ink(vb["x0"], vb["y1"], vb["x1"], hb["y0"])):
                    vb["y1"] = hb["y1"]

    # Step 4: Clamp and update partition dimensions preserving min 0.15 m thickness
    updated: list[dict[str, Any]] = []
    for b in boxes:
        p = dict(b["src"])
        x0 = max(0.0, min(width_m, b["x0"]))
        y0 = max(0.0, min(height_m, b["y0"]))
        x1 = max(0.0, min(width_m, b["x1"]))
        y1 = max(0.0, min(height_m, b["y1"]))
        if b["is_horiz"]:
            nh = max(0.15, y1 - y0)
            nw = max(0.15, x1 - x0)
        else:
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


def _strip_accents_upper(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.replace("Đ", "D").replace("đ", "d"))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).upper()


def _classify_label(text: str) -> tuple[str, str | None] | None:
    """Map recognized floor-plan text to OptiCam (type, fixture)."""
    u = _strip_accents_upper(text)
    u_nospace = re.sub(r"[^A-Z0-9]+", "", u)
    # 1. ATM kiosk (distinct convenience-store fixture, high risk)
    if re.search(r"\bATM\b", u) or any(k in u for k in ("MAY ATM", "CAY ATM", "RUT TIEN")):
        return ("shelf", "atm")
    # 2. Checkout impulse racks must beat generic CHECKOUT -> pos
    if any(k in u for k in ("CHECKOUT RACK", "IMPULSE RACK", "IMPULSE", "KE THU NGAN", "KE GAN POS")) or any(
        k in u_nospace for k in ("CHECKOUTRACK", "IMPULSERACK")
    ):
        return ("shelf", "checkout-rack")
    # 3. Cashier / POS registers
    if any(k in u for k in ("ORDERING", "ORDER COUNTER", "REG", "POS", "CASH", "CHECKOUT", "SELF CHECKOUT", "THU NGAN", "THU NG", "KVTHU", "TINH TIEN")) or any(
        k in u_nospace for k in ("THUNGAN", "QUAYTHU", "TINHTIEN")
    ):
        return ("pos", None)
    # 4. Entrances / exits
    if any(k in u for k in ("DOOR", "ENTRANCE", "EXIT", "CUA VAO", "CUA CHINH", "LOI VAO", "CUA")) or any(
        k in u_nospace for k in ("LOIVAO", "CUAVAO", "CUACHINH")
    ):
        return ("entrance", None)
    # 5. Freezers MUST run before generic FOOD/COOLER so "FROZEN FOOD" -> freezer
    if (
        re.search(r"\bICE\b", u)
        or any(k in u for k in ("FREEZER", "FROZEN", "ICE CREAM", "ICE CHEST", "ICE BAG", "GELATO", "AICE", "WALLS", "ES KRIM", "TU DONG", "DONG LANH", "NUOC DA", "QUAY KEM"))
        or any(k in u_nospace for k in ("TUDONG", "DONGLANH", "ICECREAM", "FROZENFOOD", "ESKRIM"))
    ):
        return ("shelf", "freezer")
    # 6. Refrigerated drink / dairy / fresh coolers
    if any(k in u for k in ("DRINK", "BEVERAGE", "BEER", "DAIRY", "COOLER", "CHILLER", "FRIDGE", "SHOWCASE", "MILK", "SODA", "SOFT", "JUICE", "YOGURT", "HAI SAN", "TU MAT", "TU LANH", "DO UONG", "NUOC NGOT")) or any(
        k in u_nospace for k in ("TUMAT", "TULANH", "HAISAN", "DOUONG", "NUOCNGOT", "SHOWCASE")
    ):
        return ("shelf", "fridge")
    # 7. Locked high-value cabinets (tobacco, alcohol, liquor, electronics, pharmacy)
    if any(k in u for k in ("LOCKED", "TOBACCO", "CIGAR", "VAPE", "ROKOK", "LIQUOR", "SPIRIT", "GLASS CABINET", "VALUABLE", "PHARMACY", "THUOC LA", "TU KHOA", "TU KINH", "RUOU")) or any(
        k in u_nospace for k in ("TUKHOA", "THUOCLA", "TUKINH", "RAKROKOK")
    ):
        return ("shelf", "locked-cabinet")
    # 8. Bakery & pastry glass cases
    if any(k in u for k in ("BAKERY", "PASTRY", "CAKE", "CROISSANT", "DONUT", "BREAD CASE", "BAGUETTE", "QUAY BANH", "TU BANH", "BANH NGOT", "BANH MI")) or any(
        k in u_nospace for k in ("QUAYBANH", "TUBANH", "BANHNGOT", "BANHMI", "BAKERYCASE")
    ):
        return ("shelf", "bakery-case")
    # 9. Convenience-store snack / hot-food / coffee bar
    if any(k in u for k in (
        "SNACK BAR", "SNACK COUNTER", "FAST FOOD", "COFFEE", "ESPRESSO", "CAFE", "BARISTA",
        "SLUSH", "MICRO", "HOT DOG", "NACHO", "FOUNTAIN", "ROLLER GRILL", "NOODLE BAR",
        "HAM NONG", "PHA MI", "QUAY CA PHE", "QUAY AN VAT", "DO AN NONG",
    )) or any(k in u_nospace for k in ("SNACKBAR", "HAMNONG", "PHAMI", "QUAYCAPHE", "QUAYANVAT")):
        return ("shelf", "snack-bar")
    # 9b. Grocery dry-aisle "FOOD" terms (canned/instant/pet/dry) must stay gondola rather than hot-food counter
    if any(k in u for k in ("CANNED FOOD", "CANNEDFOOD", "INSTANT FOOD", "INSTANTFOOD", "DRY FOOD", "PET FOOD", "SNACK FOOD")):
        return ("shelf", "gondola")
    # 10. Food prep counter / deli / restroom sink & toilet (word boundary on TOILET so TOILETRIES -> gondola)
    if re.search(r"\bTOILETS?\b", u) or any(k in u for k in (
        "DELI", "FRUIT", "COOKIE", "CUP", "LOTTO", "FOOD", "SANDWICH", "SINK", "LAVABO",
        "BAN BEP", "CHAU RUA", "QUAY PHA", "QUAY BEP", "QUAY CHE BIEN",
    )) or any(k in u_nospace for k in ("QUAYPHA", "QUAYBEP", "BANBEP", "CHAURUA")):
        return ("shelf", "food-counter")
    # 11. Seating / dining tables (checked before single chairs so "BAN GHE" -> seating; ignore wheelchair turning radius)
    if not any(k in u for k in ("WHEEL", "TURNING", "RADIUS")):
        if any(k in u for k in ("SEATING", "DINING", "TABLE", "BOOTH", "LOUNGE", "BAN AN", "BAN GHE", "KHU NGOI", "BAN CAFE")) or any(
            k in u_nospace for k in ("BANAN", "BANGHE", "KHUNGOI")
        ):
            return ("shelf", "seating")
        if re.search(r"\bGHE\b", u) or any(k in u for k in ("CHAIR", "STOOL", "ARMCHAIR", "BARSTOOL", "BAR STOOL", "GHE NGOI", "GHE CAO", "GHE DON")):
            return ("shelf", "chair")
    # 12. Basket & trolley stands
    if any(k in u for k in ("BASKET", "TROLLEY", "CART", "GIO HANG", "XE DAY", "KE GIO")) or any(
        k in u_nospace for k in ("BASKETSTAND", "GIOHANG", "XEDAY", "KEGIO")
    ):
        return ("shelf", "basket-stand")
    # 13. Promotional island displays / dump bins
    if any(k in u for k in ("PROMO", "ISLAND", "FEATURE", "DUMP BIN", "KHUYEN MAI", "DAO KHUYEN MAI")) or any(
        k in u_nospace for k in ("PROMOISLAND", "KHUYENMAI", "DAOKHUYENMAI")
    ):
        return ("shelf", "promo-island")
    # 14. Endcaps
    if any(k in u for k in ("ENDCAP", "END CAP", "DAU KE")) or any(k in u_nospace for k in ("ENDCAP", "DAUKE")):
        return ("shelf", "endcap")
    # 15. Lockers / storage cabinets
    if re.search(r"\bTU\s+DO\b", u) or any(k in u for k in ("LOCKER", "PARCEL", "STORAGE CABINET", "TU GUI DO")) or "TUGUIDO" in u_nospace:
        return ("shelf", "locker")
    # 16. Perimeter wall shelves
    if any(k in u for k in ("SAT TUONG", "KE TUONG", "WALL SHELF")) or any(k in u_nospace for k in ("SATTUONG", "KETUONG", "WALLSHELF")):
        return ("shelf", "wall-shelf")
    # 17. Standard gondola aisles / general retail categories
    if any(k in u for k in (
        "NEW PRODUCT", "CEREAL", "BREAD", "CHIP", "SNACK", "CANDY", "CANNED", "CAR CARE",
        "FIRST AID", "TOILETR", "HEALTH", "BEAUTY", "HOME PRODUCT", "COOKING", "INSTANT",
        "MAGAZINE", "NEWSPAPER", "KE RAU", "KE HANG", "KE TRUNG BAY", "KE DOI", "TRAI CAY",
        "DO KHO", "BANH KEO", "TAP HOA",
    )) or any(k in u_nospace for k in ("KEHANG", "KERAU", "KETRUNGBAY", "KEDOI", "TRAICAY", "NEWPRODUCT")):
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
    """Find doors geometrically where thick H/V architectural walls have a 0.38-2.35m gap with thin door-swing ink."""
    crop_w = arch_walls[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
    crop_thin = thin_ink[ry0 : ry0 + rh_px, rx0 : rx0 + rw_px]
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
            if row_proj[y] < 0.26:
                y += 1
                continue
            y_end = y
            while y_end + 1 < cross_px and row_proj[y_end + 1] >= 0.26:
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
                if max(mean_a, mean_b) >= 0.026:
                    strong_arc = arc_a if mean_a >= mean_b else arc_b
                    n_ac, _, st_ac, _ = cv2.connectedComponentsWithStats(strong_arc, connectivity=8)
                    max_ac_span = max(
                        (max(int(st_ac[ci, cv2.CC_STAT_WIDTH]), int(st_ac[ci, cv2.CC_STAT_HEIGHT])) for ci in range(1, n_ac)),
                        default=0,
                    )
                    if max_ac_span < max(10, int(gw * 0.38)):
                        continue
                    gap_len_m = (gw / span_px) * span_m
                    pos_along_m = (gx0 / span_px) * span_m
                    pos_cross_m = max(0.0, (yc / cross_px) * cross_m - 0.14)
                    is_perim = pos_cross_m <= 0.35 or pos_cross_m >= (cross_m - 0.55)
                    mid_x = (gx0 + gx1) // 2
                    has_mid_wall = (not is_perim) and np.any(
                        cw_mat[max(0, yc - arc_reach) : max(1, yc - 2), max(0, mid_x - 8) : min(span_px, mid_x + 8)] > 0
                    )

                    def _make_door(p_along: float, d_len: float, d_name: str) -> dict[str, Any]:
                        if is_vert:
                            return {"name": d_name, "type": "entrance", "x": pos_cross_m, "y": p_along, "w": 0.28, "h": d_len, "elev": 2.2, "angle": 0.0}
                        return {"name": d_name, "type": "entrance", "x": p_along, "y": pos_cross_m, "w": d_len, "h": 0.28, "elev": 2.2, "angle": 0.0}

                    if gap_len_m >= 1.45 and has_mid_wall:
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
    """Erase connected text glyphs strictly inside valid OCR boxes without breaching closed fixture borders."""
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

        # Skip OCR hallucinations on isolated geometric CAD icons (e.g. stools/chairs read as 'O'/'o·'/'oo' or boxes read as '口')
        it_text = str(it.get("text") or "").strip()
        ascii_alnum = sum(ch.isascii() and ch.isalnum() for ch in it_text)
        uniq_chars = {ch.lower() for ch in it_text if not ch.isspace()}
        if max(bw, bh) >= 22 and (
            (ascii_alnum < 2 and len(it_text) <= 2)
            or (bool(uniq_chars) and uniq_chars <= {"o", "0", "口", "□", "○", "·", "."})
        ):
            continue
        # Never erase inside thick architectural walls or solid shaded gray counters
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
    """Remove dimension-only pockets, validate explicit WxH CAD sizes, align collinear shelves, and snap perimeter fixtures & doors."""
    filtered: list[dict[str, Any]] = []
    for o in obstacles:
        nm = str(o.get("name") or "").strip()
        # Drop pure dimension-number pockets (e.g. "800 / 740") with no retail meaning
        if nm and re.fullmatch(r"\d+(?:\s*/\s*\d+)*", nm) and _classify_label(nm) is None:
            continue
        # Snap rectangular shelf dimensions to printed mm CAD sizes (e.g. 1200X920, 1200X490) when close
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

    # Align nearly-collinear edges (within 0.06 m) for axis-aligned rectangular shelves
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
        snap_map: list[tuple[float, float]] = [(c[-1] + 0.001, _round2(sum(c) / len(c))) for c in clusters if len(c) >= 2]
        if snap_map:
            for o in rect_shelves:
                v = float(o[axis_key])
                for c in clusters:
                    if len(c) >= 2 and c[0] - 1e-4 <= v <= c[-1] + 1e-4:
                        aligned = _round2(sum(c) / len(c))
                        o[axis_key] = _round2(max(0.0, min(limit - float(o[size_key]), aligned)))
                        break

    # Perimeter-wall flush snap for fixtures sitting close to floor_poly edges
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

    # Mullion bridge & interior door-to-wall alignment (axis-aligned partitions only)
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
    for d in filtered:
        if d.get("type") != "entrance" or float(d["w"]) <= float(d["h"]):
            continue
        dx0 = float(d["x"])
        dx1 = dx0 + float(d["w"])
        d_ym = float(d["y"]) + float(d["h"]) * 0.5
        adj_h = None
        for h in h_parts:
            h_ym = float(h["y"]) + float(h["h"]) * 0.5
            hx0 = float(h["x"])
            hx1 = hx0 + float(h["w"])
            if abs(h_ym - d_ym) <= 0.20 and (abs(hx1 - dx0) <= 0.15 or abs(hx0 - dx1) <= 0.15):
                adj_h = h_ym
                break
        if adj_h is not None:
            d["y"] = _round2(max(0.0, min(height_m - float(d["h"]), adj_h - float(d["h"]) * 0.5)))
            dy0 = float(d["y"])
            dy1 = dy0 + float(d["h"])
            new_x0, new_x1 = dx0, dx1
            for pt in all_parts:
                px0 = float(pt["x"])
                px1 = px0 + float(pt["w"])
                py0 = float(pt["y"])
                py1 = py0 + float(pt["h"])
                if py1 < dy0 - 0.15 or py0 > dy1 + 0.15:
                    continue
                if abs(px1 - dx0) <= 0.12:
                    new_x0 = px1
                if abs(px0 - dx1) <= 0.12:
                    new_x1 = px0
            if new_x1 - new_x0 >= 0.45:
                d["x"] = _round2(new_x0)
                d["w"] = _round2(new_x1 - new_x0)

    # Filter compact unlabeled/generic phantom boxes inside doorway clearance zones (signage icons, swing arcs)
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


def _in_door_clearance(cx: float, cy: float, doors: list[dict[str, Any]]) -> bool:
    for d in doors:
        dx0, dy0 = float(d["x"]), float(d["y"])
        dw, dh = float(d["w"]), float(d["h"])
        dx1, dy1 = dx0 + dw, dy0 + dh
        if dw > dh:
            dy_mid = dy0 + dh * 0.5
            if dx0 - 0.10 <= cx <= dx1 + 0.10 and dy_mid - 0.90 <= cy <= dy_mid + 0.90:
                return True
        else:
            dx_mid = dx0 + dw * 0.5
            if dx_mid - 0.90 <= cx <= dx_mid + 0.90 and dy0 - 0.10 <= cy <= dy1 + 0.10:
                return True
    return False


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
    ink_mask: np.ndarray | None = None,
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
        "(e.g. 'Register / POS' -> type='pos', 'Chair'/'Stool' -> fixture='chair', 'Dining Table'/'Seating' -> fixture='seating', "
        "'Snack Bar'/'Coffee Bar'/'Hot Dogs Counter' -> fixture='snack-bar', 'Bakery Case' -> fixture='bakery-case', "
        "'ATM' -> fixture='atm', 'Basket Stand' -> fixture='basket-stand', 'Tobacco'/'Locked Cabinet' -> fixture='locked-cabinet', "
        "'Promo Island' -> fixture='promo-island', 'Endcap' -> fixture='endcap', 'Checkout Rack' -> fixture='checkout-rack', "
        "'Locker' -> fixture='locker', 'Freezer'/'Frozen Food' -> fixture='freezer', 'Soft Drinks Cooler' -> fixture='fridge', "
        "'Toilet'/'Sink' -> fixture='food-counter', 'Restroom Door'/'Main Entrance' -> type='entrance').\n"
        "2. In `missing`, add ONLY clearly visible small semantic fixtures NOT already covered by any existing box (such as 'Chair', 'Stool', 'Dining Table', 'Snack Bar', 'Bakery Case', 'ATM', 'Basket Stand', 'Locked Cabinet', 'Toilet', 'Sink', 'Register / POS', or 'Door') with accurate [x, y, w, h] in meters.\n"
        f"Existing boxes={json.dumps(compact_obs)}\n"
        'Return ONLY valid JSON: {"labels": [{"id": "IMP-01", "name": "...", "type": "pos|shelf|entrance", "fixture": "gondola|wall-shelf|fridge|freezer|locked-cabinet|endcap|promo-island|checkout-rack|food-counter|snack-bar|bakery-case|seating|chair|atm|basket-stand|locker|partition|column|null", "elev": 1.45}], "missing": [{"name": "...", "type": "...", "fixture": "...", "x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5, "elev": 1.0, "angle": 0}]}. '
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
                if lbl.get("fixture") in VALID_FIXTURES and not upd.get("name"):
                    upd["fixture"] = lbl["fixture"]
                elif upd["type"] != "shelf":
                    upd.pop("fixture", None)
                if isinstance(lbl.get("elev"), (int, float)) and not upd.get("name"):
                    upd["elev"] = float(lbl["elev"])
            merged_obs.append(upd)
        floor_poly = layout.get("floorPolygon")
        doors = [k for k in merged_obs if k.get("type") == "entrance"]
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
            if _in_door_clearance(mx + mw * 0.5, my + mh * 0.5, doors):
                continue
            if ink_mask is not None and ink_mask.size > 0:
                ih_m, iw_m = ink_mask.shape[:2]
                px0 = max(0, min(iw_m - 1, int(math.floor((mx / w) * iw_m))))
                py0 = max(0, min(ih_m - 1, int(math.floor((my / h) * ih_m))))
                px1 = max(px0 + 1, min(iw_m, int(math.ceil(((mx + mw) / w) * iw_m))))
                py1 = max(py0 + 1, min(ih_m, int(math.ceil(((my + mh) / h) * ih_m))))
                if float(np.mean(ink_mask[py0:py1, px0:px1] > 0)) < 0.08:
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


def _estimate_scale_ransac(
    ocr_items: list[dict[str, Any]],
    binary_mask: np.ndarray,
    rx0: int,
    ry0: int,
    rw_px: int,
    rh_px: int,
) -> float | None:
    """Match interior & margin dimension strings against nearby parallel line spans and pick 1D RANSAC consensus."""
    dim_tokens: list[tuple[float, float, float, float, float]] = []
    for it in ocr_items:
        v = _parse_dim_value(str(it.get("text") or ""))
        if v is None or not (0.8 <= v <= 30.0):
            continue
        dim_tokens.append((float(it["cx"]), float(it["cy"]), float(v), float(it["x1"] - it["x0"]), float(it["y1"] - it["y0"])))
    if len(dim_tokens) < 2:
        return None

    try:
        lsd = cv2.createLineSegmentDetector(0)
        lines, _, _, _ = lsd.detect(binary_mask)
    except Exception:
        lines = None
    if lines is None or len(lines) == 0:
        return None

    h_segs: list[tuple[float, float, float, float]] = []  # (y_abs, x0_abs, x1_abs, len_px)
    v_segs: list[tuple[float, float, float, float]] = []  # (x_abs, y0_abs, y1_abs, len_px)
    for row in np.asarray(lines).reshape(-1, 4):
        lx0, ly0, lx1, ly1 = [float(val) for val in row]
        dx, dy = lx1 - lx0, ly1 - ly0
        slen = math.hypot(dx, dy)
        if slen < 30.0:
            continue
        ang = abs(math.degrees(math.atan2(dy, dx))) % 180.0
        if ang <= 6.0 or ang >= 174.0:
            h_segs.append(((ly0 + ly1) * 0.5, min(lx0, lx1), max(lx0, lx1), slen))
        elif abs(ang - 90.0) <= 6.0:
            v_segs.append(((lx0 + lx1) * 0.5, min(ly0, ly1), max(ly0, ly1), slen))

    ratios: list[float] = []
    for cx, cy, val_m, bw, bh in dim_tokens:
        if bw >= bh:
            for sy, sx0, sx1, slen in h_segs:
                if abs(cy - sy) <= 45.0 and (sx0 - 35.0) <= cx <= (sx1 + 35.0):
                    r = val_m / slen
                    if 0.003 <= r <= 0.12:
                        ratios.append(r)
        else:
            for sx, sy0, sy1, slen in v_segs:
                if abs(cx - sx) <= 45.0 and (sy0 - 35.0) <= cy <= (sy1 + 35.0):
                    r = val_m / slen
                    if 0.003 <= r <= 0.12:
                        ratios.append(r)

    if len(ratios) < 2:
        return None

    best_inliers: list[float] = []
    for r0 in ratios:
        inliers = [r for r in ratios if abs(r - r0) <= 0.08 * r0]
        if len(inliers) > len(best_inliers):
            best_inliers = inliers
    min_req = 2 if len(ratios) <= 4 else max(3, len(ratios) // 3)
    if len(best_inliers) >= min_req:
        return float(np.median(best_inliers))
    return None


_AREA_RE = re.compile(r"(?:^|\b)(\d+(?:[.,]\d+)?)\s*(SQM|SQ\.?\s*M|M2|M²|SQFT|SQ\.?\s*FT)", re.IGNORECASE)
_ZONE_HEADER_RE = re.compile(r"(ORDERING|SEATING|DINING|LOUNGE|AREA)", re.IGNORECASE)
_CAPTION_ONLY_RE = re.compile(
    r"^(RETAIL|RETALL|DISPLAY|AREA|LAYOUT|SQM|SEATING|ORDERING|COUNTER|KITCHEN|STORAGE|TOILET|PWD|ENTRANCE|EXIT|FIRE|KINH|LOIDI|LO1DI)$"
)


def _extract_area_m2_from_ocr(
    ocr_items: list[dict[str, Any]],
    raw_ocr_words: list[tuple[float, float, str]],
) -> float | None:
    """Parse total floor area mentions such as '50 SQM', '50 m2', or '550 SQFT'."""
    candidates: list[float] = []
    texts: list[str] = [str(it.get("text") or "") for it in ocr_items]
    # Combine horizontally adjacent words (e.g. '50' + 'SQM')
    sorted_words = sorted(raw_ocr_words, key=lambda t: (round(t[1] / 14.0), t[0]))
    for idx, (x1, y1, w1) in enumerate(sorted_words):
        texts.append(w1)
        if idx + 1 < len(sorted_words):
            x2, y2, w2 = sorted_words[idx + 1]
            if abs(y2 - y1) <= 18.0 and 0.0 <= (x2 - x1) <= 140.0:
                texts.append(f"{w1} {w2}")

    for txt in texts:
        for m in _AREA_RE.finditer(txt):
            val = float(m.group(1).replace(",", "."))
            unit = m.group(2).upper().replace(".", "").replace(" ", "")
            if "FT" in unit:
                val *= 0.092903
            if 9.0 <= val <= 1200.0:
                candidates.append(val)
    if not candidates:
        return None
    return float(candidates[0])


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


def _heal_perimeter_door_notches(poly: list[list[float]] | None) -> list[list[float]] | None:
    """Flatten narrow 1-3 vertex inward indentations on outer walls caused by open single/double door leaves."""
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
    # Prune now-collinear perimeter points left after removing the V-notch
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
    """Differentiate interior vs. exterior door risk and remove thin perimeter slivers and floating caption text boxes."""
    outer = floor_poly if floor_poly and len(floor_poly) >= 3 else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    caption_boxes_m: list[tuple[float, float, float, float]] = []
    for it in ocr_items:
        raw_t = str(it.get("text") or "").strip().upper()
        words_u = [tok for tok in re.split(r"[\s/]+", raw_t) if tok]
        if words_u and all(_CAPTION_ONLY_RE.match(tok) for tok in words_u):
            bx0 = ((float(it["x0"]) - rx0) / max(1, rw_px)) * width_m
            by0 = ((float(it["y0"]) - ry0) / max(1, rh_px)) * height_m
            bx1 = ((float(it["x1"]) - rx0) / max(1, rw_px)) * width_m
            by1 = ((float(it["y1"]) - ry0) / max(1, rh_px)) * height_m
            if bx1 > bx0 and by1 > by0:
                caption_boxes_m.append((bx0, by0, bx1, by1))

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

        nm_l = str(o.get("name") or o.get("label") or "").strip().lower()
        short_s, long_s = min(ow, oh), max(ow, oh)
        if o.get("fixture") == "partition":
            # Drop unlabeled outer-wall residue emitted as partition slivers
            if not o.get("name") and short_s <= 0.28 and edge_min_d <= 0.14:
                continue
            cleaned.append(o)
            continue

        # Drop thin perimeter window frames / wall-hugging residual slivers
        if short_s <= 0.34 and (long_s / max(0.05, short_s)) >= 2.8 and edge_min_d <= 0.14:
            if not nm_l or nm_l in ("wall shelf", "display", "retall", "retail", "kệ"):
                continue
        # Drop small floating OCR caption words misdetected as shelves
        if ow <= 1.25 and oh <= 0.65 and not o.get("polygon") and caption_boxes_m:
            box_area = max(1e-4, ow * oh)
            covered = 0.0
            for bx0, by0, bx1, by1 in caption_boxes_m:
                ix = max(0.0, min(ox + ow, bx1) - max(ox, bx0))
                iy = max(0.0, min(oy + oh, by1) - max(oy, by0))
                covered += ix * iy
            if covered / box_area >= 0.52 and (not nm_l or any(k in nm_l for k in ("retall", "retail", "display"))):
                continue
        # Drop spurious perimeter-hugging shelf/display inside restrooms
        if restroom_polys and any(_point_in_poly(cx, cy, rp) for rp in restroom_polys):
            if nm_l in ("wall shelf", "display", "retall", "retail") and any(
                _dist_point_to_poly_boundary(cx, cy, rp) <= 0.28 for rp in restroom_polys
            ):
                continue
        cleaned.append(o)
    return cleaned


def _apply_trim_box(mask: np.ndarray, trim_box: tuple[int, int, int, int] | None, border_px: int = 4) -> np.ndarray:
    """Zero out outer image border and OCR margin trim bands on a binary mask."""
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
    """Keep connected components whose bounding span >= min_span_px without filling enclosed room loops."""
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
    """Detect gray-filled double-line walls and hollow parallel double-line/glazing walls."""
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
        # Require dark outline contact so plain light-gray background smudges are ignored
        if np.any(outline_dil[sy : sy + sh, sx : sx + sw] > 0):
            shaded_walls[sy : sy + sh, sx : sx + sw][s_lbl[sy : sy + sh, sx : sx + sw] == sid] = 255

    # Suppress text blocks before closing parallel lines so labels like '60m2' or '6m' don't bridge into blobs
    wall_for_dbl = wall_input.copy()
    for it in ocr_items or []:
        bx0 = max(0, int(it["x0"]) - 3)
        by0 = max(0, int(it["y0"]) - 3)
        bx1 = min(iw, int(it["x1"]) + 3)
        by1 = min(ih, int(it["y1"]) + 3)
        if bx1 > bx0 and by1 > by0 and (bx1 - bx0) < iw * 0.40 and (by1 - by0) < ih * 0.25:
            wall_for_dbl[by0:by1, bx0:bx1] = 0

    # Bridge narrow gaps between parallel thin dark strokes (hollow CAD double-line/hatched walls)
    k_dbl = max(5, min(15, int(min(iw, ih) * 0.018))) | 1
    dbl_v = cv2.morphologyEx(wall_for_dbl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_dbl, 1)))
    dbl_h = cv2.morphologyEx(wall_for_dbl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, k_dbl)))
    dbl_raw = cv2.morphologyEx(cv2.bitwise_or(dbl_v, dbl_h), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)))
    wide_dbl = cv2.morphologyEx(dbl_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_thick, k_thick)), iterations=1)
    dbl_thin = cv2.subtract(dbl_raw, cv2.dilate(cv2.bitwise_or(wide_blocks, wide_dbl), cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))))
    double_walls = _filter_components_by_span(dbl_thin, min_span)

    return shaded_walls, double_walls


def _prepare_raster_masks(
    img: np.ndarray,
    ocr_items: list[dict[str, Any]] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Normalize dark-mode polarity, low contrast, and colored CAD ink into consistent masks.

    Returns (work_img, norm_gray, binary, wall_input, black_ink, shaded_walls, double_walls).
    """
    ih, iw = img.shape[:2]
    gray0 = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Invert dark-mode / blueprint-negative images (light lines on dark background)
    if float(np.median(gray0)) < 110.0:
        work_img = 255 - img
        work_gray = 255 - gray0
    else:
        work_img = img
        work_gray = gray0

    p2, p95 = np.percentile(work_gray, [2, 95])
    if (p95 - p2) < 160.0 and (p95 - p2) > 15.0:
        lo = max(0.0, float(p2) - 8.0)
        hi = max(lo + 1.0, float(p95))
        norm_gray = np.clip((work_gray.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    else:
        norm_gray = work_gray

    bg_ref = float(np.percentile(norm_gray, 92))
    bin_thresh = min(220, int(round(bg_ref - 35)))
    wall_thresh = min(155, int(round(bg_ref * 0.60)))
    black_thresh = min(115, int(round(bg_ref * 0.44)))

    max_ch = np.max(work_img, axis=2)
    min_ch = np.min(work_img, axis=2)
    sat = max_ch.astype(np.int16) - min_ch.astype(np.int16)

    # Keep colored CAD dimension suppression only when neutral dark ink already carries the structure;
    # otherwise (e.g. all-blue/sepia/colored CAD drawings) preserve chromatic lines as walls & fixtures.
    has_neutral_dark = float(np.mean((norm_gray < wall_thresh) & (sat < 45))) >= 0.003

    block_sz = max(15, min(61, (min(iw, ih) // 24) | 1))
    adapt = cv2.adaptiveThreshold(
        norm_gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block_sz, 14
    )
    adapt_gated = (adapt > 0) & (norm_gray < min(232, int(round(bg_ref - 12))))

    if has_neutral_dark:
        neutral_bin = np.where(((norm_gray < bin_thresh) | adapt_gated) & (sat < 45), np.uint8(255), np.uint8(0))
        # Preserve >=3px thick/filled colored fixtures (e.g. cyan/yellow CAD blocks) while dropping 1-2px colored dim lines
        all_dark = np.where((norm_gray < bin_thresh) | (min_ch < min(180, int(round(bg_ref * 0.72)))), np.uint8(255), np.uint8(0))
        colored_solid = cv2.morphologyEx(all_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
        binary = cv2.bitwise_or(neutral_bin, colored_solid)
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


def _eval_flood_from_sealed(wall_sealed: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], float]:
    padded = cv2.copyMakeBorder(wall_sealed, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    ff_mask = np.zeros((padded.shape[0] + 2, padded.shape[1] + 2), dtype=np.uint8)
    cv2.floodFill(padded, ff_mask, (0, 0), 128)
    interior_mask = np.where(padded[2:-2, 2:-2] != 128, np.uint8(255), np.uint8(0))
    poly_mask = cv2.morphologyEx(interior_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    wall_contours, _ = cv2.findContours(poly_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not wall_contours:
        wall_contours, _ = cv2.findContours(wall_sealed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    fill_ratio = 0.0
    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        cnt_area = cv2.contourArea(outer_cnt)
        if cnt_area > 1.0:
            _, _, cbw, cbh = cv2.boundingRect(outer_cnt)
            bbox_fill = cnt_area / max(1.0, float(cbw * cbh))
            cnt_mask = np.zeros_like(interior_mask)
            cv2.drawContours(cnt_mask, [outer_cnt], -1, 255, -1)
            mask_fill = float(np.count_nonzero(cv2.bitwise_and(interior_mask, cnt_mask))) / cnt_area
            fill_ratio = min(mask_fill, bbox_fill)
    return wall_sealed, interior_mask, poly_mask, list(wall_contours), fill_ratio


def _seal_and_flood_with_fallback(
    wall_union: np.ndarray,
    iw: int,
    ih: int,
    base_k: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], float]:
    wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio = _flood_interior_from_walls(wall_union, base_k)
    min_area = iw * ih * 0.08
    max_area = max((cv2.contourArea(c) for c in wall_contours), default=0.0)
    best_score = max_area * fill_ratio if fill_ratio >= 0.42 else 0.0

    if max_area < min_area or fill_ratio < 0.42:
        for mult in (0.025, 0.05):
            alt_k = max(base_k + 4, int(min(iw, ih) * mult)) | 1
            ws, im, pm, wc, fr = _flood_interior_from_walls(wall_union, alt_k)
            alt_area = max((cv2.contourArea(c) for c in wc), default=0.0)
            cand_score = alt_area * fr if fr >= 0.42 else alt_area * fr * 0.25
            if cand_score > best_score and alt_area >= min_area:
                wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio = ws, im, pm, wc, fr
                max_area = alt_area
                best_score = cand_score
            if max_area >= min_area and fill_ratio >= 0.42:
                break

    # Directional H/V closing to bridge wide doorway / open storefront gaps without smudging interior rooms
    if max_area < min_area or fill_ratio < 0.68:
        for mult in (0.14, 0.24, 0.38):
            k_dir = max(25, int(min(iw, ih) * mult)) | 1
            # Zero-pad before MORPH_CLOSE so OpenCV's erode border doesn't extend walls out to image borders
            padded_u = cv2.copyMakeBorder(wall_union, k_dir, k_dir, k_dir, k_dir, cv2.BORDER_CONSTANT, value=0)
            h_sealed = cv2.morphologyEx(padded_u, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_dir, 3)))[k_dir:-k_dir, k_dir:-k_dir]
            v_sealed = cv2.morphologyEx(padded_u, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, k_dir)))[k_dir:-k_dir, k_dir:-k_dir]
            ws, im, pm, wc, fr = _eval_flood_from_sealed(cv2.bitwise_or(h_sealed, v_sealed))
            alt_area = max((cv2.contourArea(c) for c in wc), default=0.0)
            cand_score = alt_area * fr if fr >= 0.42 else 0.0
            if cand_score > best_score and alt_area >= min_area:
                wall_sealed, interior_mask, poly_mask, wall_contours, fill_ratio = ws, im, pm, wc, fr
                max_area = alt_area
                best_score = cand_score
            if max_area >= min_area and fill_ratio >= 0.72:
                break

    return wall_sealed, interior_mask, poly_mask, wall_contours, max_area if fill_ratio >= 0.42 else 0.0


def _extract_outer_interior(
    wall_union: np.ndarray,
    iw: int,
    ih: int,
    used_cubicasa: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[Any], np.ndarray | None]:
    """Flood-fill outer perimeter with progressive gap sealing and thin sheet-border rejection."""
    base_k = 7 if used_cubicasa else 5
    min_area = iw * ih * 0.08
    wall_sealed, interior_mask, poly_mask, wall_contours, _ = _seal_and_flood_with_fallback(
        wall_union, iw, ih, base_k
    )

    # If the outer contour hugs nearly the whole sheet (>84% area), check if it's a thin page/CAD border frame
    stripped_frame_mask: np.ndarray | None = None
    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        outer_area = cv2.contourArea(outer_cnt)
        _, _, obw, obh = cv2.boundingRect(outer_cnt)
        if obw >= iw * 0.82 and obh >= ih * 0.82 and (outer_area / max(1.0, float(obw * obh))) >= 0.82:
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
                    if min_area <= inner_area < outer_area * 0.90 and wc:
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

    return wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame_mask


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
    """When an outer contour collapses to a 4-pt box across an L-notch, carve the empty corner quadrant."""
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


def _parse_raster_image(
    raw: bytes,
    mime_type: str,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
    progress_cb: Callable[[str, int, str], None] | None = None,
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

    # Normalize dark-mode polarity before OCR; then extract masks using OCR text suppression on double-line walls
    gray0 = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    work_img = (255 - img) if float(np.median(gray0)) < 110.0 else img

    # Step 1: Run Local tiled multi-angle OCR + OpenCV/CubiCasa geometry (pixel-locked to drawing)
    ocr_data = _run_multi_angle_ocr(work_img, progress_cb=progress_cb)
    ocr_w = ocr_data["ocr_w"]
    ocr_h = ocr_data["ocr_h"]
    trim_box = ocr_data["trim_box"]
    pos_centers = ocr_data["pos_centers"]
    ocr_items = ocr_data["items"]
    ocr_labels = ocr_data["labels"]
    raw_ocr_words = ocr_data["raw_words"]

    _, norm_gray, binary, wall_input_raw, black_ink_raw, shaded_walls_raw, double_walls_raw = _prepare_raster_masks(
        img, ocr_items=ocr_items
    )

    # 1b. Read OCR words + Online Structure Plan so we know what rooms & fixtures to expect before segmenting geometry
    expectations = _build_ocr_expectations(raw_ocr_words)
    if structure_plan and structure_plan.get("storeName") and name in ("Bản vẽ nhập", "Mặt bằng từ bản vẽ"):
        name = str(structure_plan["storeName"])[:40]
    elif expectations["store_title"] and name in ("Bản vẽ nhập", "Mặt bằng từ bản vẽ"):
        name = expectations["store_title"][:40]

    wall_input = _apply_trim_box(wall_input_raw, trim_box, border_px=4)
    shaded_walls = _apply_trim_box(shaded_walls_raw, trim_box, border_px=4)
    double_walls = _apply_trim_box(double_walls_raw, trim_box, border_px=4)

    # 2. Isolate thick architectural walls: tiled CubiCasa5k Mask2Former wall segmentation, fallback to OpenCV ink mask
    dl_walls = predict_cubicasa_wall_mask_tiled(work_img, progress_cb=progress_cb)
    used_cubicasa = dl_walls is not None
    if used_cubicasa:
        thick_walls = _apply_trim_box(dl_walls, trim_box, border_px=0)
    else:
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
        else:
            solid_walls = open3
        # Augment sparse dark walls with gray-filled CAD walls (and double-line walls if both solid & shaded are empty)
        if float(np.mean(solid_walls > 0)) < 0.012:
            if float(np.mean(shaded_walls > 0)) >= 0.008:
                thick_walls = cv2.bitwise_or(solid_walls, shaded_walls)
            else:
                thick_walls = cv2.bitwise_or(solid_walls, double_walls)
        else:
            thick_walls = solid_walls

    # Intersect CubiCasa5k with thick dark OR gray-filled wall bands when that preserves structure;
    # otherwise trust CubiCasa5k directly (prevents faint/gray/colored walls from erasing DL masks).
    if used_cubicasa:
        black_ink = _apply_trim_box(black_ink_raw, trim_box, border_px=4)
        erode2 = cv2.erode(black_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
        if min(iw, ih) >= 650:
            erode4 = cv2.erode(black_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)), iterations=1)
            erode3 = cv2.erode(black_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
            if int(np.count_nonzero(erode4)) >= max(200, int(np.count_nonzero(erode2) * 0.22)):
                thick_black = erode4
            elif int(np.count_nonzero(erode3)) >= max(200, int(np.count_nonzero(erode2) * 0.25)):
                thick_black = erode3
            else:
                thick_black = erode2
        else:
            thick_black = erode2
        thick_black_dil = cv2.dilate(thick_black, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
        structural_ink = cv2.bitwise_or(thick_black_dil, shaded_walls)
        inter_walls = cv2.bitwise_and(thick_walls, structural_ink)
        tw_nz = max(1, int(np.count_nonzero(thick_walls)))
        arch_walls_raw = inter_walls if int(np.count_nonzero(inter_walls)) >= max(300, int(tw_nz * 0.06)) else thick_walls
        # Augment with shaded_walls components that are long or touch existing walls (ignores isolated furniture endcaps)
        if float(np.mean(shaded_walls > 0)) >= 0.008:
            wall_touch = cv2.dilate(cv2.bitwise_or(arch_walls_raw, thick_walls), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
            long_min = max(30, int(min(iw, ih) * 0.14))
            num_s, s_lbl, s_stats, _ = cv2.connectedComponentsWithStats(shaded_walls, connectivity=8)
            for sid in range(1, num_s):
                sx = int(s_stats[sid, cv2.CC_STAT_LEFT])
                sy = int(s_stats[sid, cv2.CC_STAT_TOP])
                sw = int(s_stats[sid, cv2.CC_STAT_WIDTH])
                sh = int(s_stats[sid, cv2.CC_STAT_HEIGHT])
                if max(sw, sh) >= long_min or np.any(wall_touch[sy : sy + sh, sx : sx + sw] > 0):
                    arch_walls_raw[sy : sy + sh, sx : sx + sw][s_lbl[sy : sy + sh, sx : sx + sw] == sid] = 255
        min_wall_px = max(20, int(min(iw, ih) * 0.06))
        arch_walls = _filter_components_by_span(arch_walls_raw, min_wall_px)
    else:
        long_min = max(30, int(min(iw, ih) * 0.14))
        arch_walls = _filter_components_by_span(thick_walls, long_min)
        if not np.any(arch_walls):
            arch_walls = thick_walls

    # Prefer thick/shaded/double-line walls for outer perimeter flood-fill so 1px outer dimension lines don't warp floorPolygon;
    # fall back to including raw wall_input only if thick walls alone fail to enclose a solid interior.
    wall_union_clean = cv2.bitwise_or(thick_walls, cv2.bitwise_or(shaded_walls, double_walls))
    wall_sealed, interior_mask, poly_mask, wall_contours, stripped_frame = _extract_outer_interior(
        wall_union_clean, iw, ih, used_cubicasa
    )
    cnt_ok = bool(wall_contours) and cv2.contourArea(max(wall_contours, key=cv2.contourArea)) >= iw * ih * 0.08
    if cnt_ok:
        oc = max(wall_contours, key=cv2.contourArea)
        _, _, ocbw, ocbh = cv2.boundingRect(oc)
        cnt_ok = (cv2.contourArea(oc) / max(1.0, float(ocbw * ocbh))) >= 0.42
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
            wall_union, iw, ih, used_cubicasa
        )
    if stripped_frame is not None:
        frame_dil = cv2.dilate(stripped_frame, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
        binary = cv2.subtract(binary, frame_dil)
        arch_walls = cv2.subtract(arch_walls, frame_dil)
        thick_walls = cv2.subtract(thick_walls, frame_dil)

    floor_poly: list[list[float]] | None = None
    rx0, ry0, rw_px, rh_px = 0, 0, iw, ih

    if wall_contours:
        outer_cnt = max(wall_contours, key=cv2.contourArea)
        if cv2.contourArea(outer_cnt) > iw * ih * 0.08:
            rx0, ry0, rw_px, rh_px = cv2.boundingRect(outer_cnt)
            rw_px = max(1, rw_px)
            rh_px = max(1, rh_px)

    # Compute exact room dimensions using cropped room bounds (priority: user override > calibrationLine > OCR > RANSAC > default)
    if m_per_px is None:
        need_ransac = (not ocr_w or not ocr_h)
        if not need_ransac and ocr_w and ocr_h:
            img_asp = rw_px / max(1, rh_px)
            ocr_asp = ocr_w / max(0.1, ocr_h)
            if max(img_asp / ocr_asp, ocr_asp / img_asp) > 1.45:
                need_ransac = True
        if need_ransac:
            ransac_mpp = _estimate_scale_ransac(ocr_items, binary, rx0, ry0, rw_px, rh_px)
            if ransac_mpp is not None:
                rw_cand, rh_cand = rw_px * ransac_mpp, rh_px * ransac_mpp
                if 3.0 <= rw_cand <= 40.0 and 3.0 <= rh_cand <= 40.0:
                    m_per_px = ransac_mpp

    if width_override and height_override:
        width_m, height_m = width_override, height_override
    elif m_per_px is not None:
        width_m = width_override or (rw_px * m_per_px)
        height_m = height_override or (rh_px * m_per_px)
    elif ocr_w and ocr_h:
        aspect_h = ocr_w * (rh_px / max(1, rw_px))
        aspect_w = ocr_h * (rw_px / max(1, rh_px))
        if height_override is None and ocr_h < aspect_h * 0.85:
            width_m = width_override or ocr_w
            height_m = aspect_h
        elif width_override is None and ocr_w < aspect_w * 0.85:
            width_m = aspect_w
            height_m = height_override or ocr_h
        else:
            width_m = width_override or ocr_w
            height_m = height_override or ocr_h
    elif width_override or ocr_w:
        width_m = width_override or ocr_w or 10.0
        height_m = height_override or (width_m * (rh_px / max(1, rw_px)))
    else:
        area_m2 = _extract_area_m2_from_ocr(ocr_items, raw_ocr_words)
        if area_m2 is not None:
            aspect = rw_px / max(1, rh_px)
            width_m = max(3.0, min(40.0, math.sqrt(area_m2 * aspect)))
            height_m = max(3.0, min(40.0, area_m2 / width_m))
            warnings.append(f"Ước lượng tỷ lệ theo diện tích {area_m2:g} m² trên bản vẽ ({width_m:.2f} × {height_m:.2f} m).")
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
                floor_poly = _heal_perimeter_door_notches(_snap_orthogonal_polygon([
                    [
                        _round2(max(0.0, min(width_m, ((pt[0][0] - rx0) / rw_px) * width_m))),
                        _round2(max(0.0, min(height_m, ((pt[0][1] - ry0) / rh_px) * height_m))),
                    ]
                    for pt in approx
                ]))

    # 3. Extract planar interior wall graph (H/V + diagonal walls) using dark-ink arch_walls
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

    # 4. Inside the room crop, subtract ONLY perimeter wall band + thin interior partition lines (never erase interior shelves!)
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
        """Split abutting gray-shaded CAD shelves that welded across dark divider lines."""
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
        # Skip inner holes of normal-sized fixtures (prevents gondola sub-cell fragmentation);
        # ONLY process holes when their parent outer contour is an oversized web (e.g. shelves linked by 1px CAD dimension lines).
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
            # Break 1-2px CAD leader/dimension lines or dark dividers merging shaded fixtures into one giant web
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
            # Recover open-bordered wireframe CAD fixtures (1-2px border with small gaps)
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
            # Bent / L-shaped counter -> split abutting shaded perimeter shelves first, else emit single polygon obstacle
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
                    # Hollow wireframe web linked by thin dimension lines (not a solid L-shaped counter):
                    # extract clean inner shelf holes / solid sub-blocks instead of emitting a giant polygon.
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
                    # Extract enclosed hollow child cabinets attached to this bent contour (e.g. Magazines, Lotto)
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

    # 4b. Extract enclosed perimeter cooler/counter pockets bounded by wall_sub on 1 side & fixture lines on 3 sides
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

        # Recover white-filled angled/L-shaped POS counters enclosed against perimeter wall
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

        # Detect quarter-circle white door-swing pockets flush against continuous solid perimeter walls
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
        # Must touch a wall on at least one edge (distinguishes perimeter coolers/counters from empty floor bays)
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

    # 5. If outer contour still collapsed to a 4-point rectangle (e.g. dimension frame bridging an L-notch),
    # check all 4 corner quadrants symmetrically and carve a 6-point L-shape if enclosed by interior walls.
    if floor_poly and len(floor_poly) == 4 and wall_lines_mask.any():
        floor_poly = _carve_l_notch_if_present(
            floor_poly, thick_walls, room_walls, candidates, rx0, ry0, rw_px, rh_px, width_m, height_m
        )

    # 5b. Add CAD doors detected by tiled RT-DETRv2 + geometric wall-gap/swing-arc fallback
    thin_ink = cv2.subtract(
        binary,
        cv2.dilate(cv2.bitwise_or(arch_walls, double_walls), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))),
    )
    # Erase recognized OCR text glyphs from thin_ink so shelf/room labels never mimic door swing arcs
    for it in ocr_items:
        tx0 = max(0, int(it["x0"]) - 2)
        ty0 = max(0, int(it["y0"]) - 2)
        tx1 = min(iw, int(it["x1"]) + 2)
        ty1 = min(ih, int(it["y1"]) + 2)
        if tx1 > tx0 and ty1 > ty0 and (tx1 - tx0) < iw * 0.35 and (ty1 - ty0) < ih * 0.20:
            thin_ink[ty0:ty1, tx0:tx1] = 0
    dl_doors = predict_cad_doors_tiled(work_img, threshold=0.25, progress_cb=progress_cb)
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

    # Append quarter-circle perimeter swing doors not already covered by DL or wall-gap detection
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

    # Suppress short door-leaf partitions and phantom door-arc column/shelf boxes overlapping swing zones,
    # as well as thin (non-structural) short partition stubs that merely trace shelf dividers or POS counter edges.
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

    # 5b2. Segment enclosed multi-room zones via planar wall-graph polygonize (fallback to mask flood segmentation)
    if progress_cb:
        progress_cb("rooms", 74, "Đang tách vùng phòng & phân loại không gian thương mại…")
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
        structure_plan=structure_plan,
    )
    # Drop false sub-rooms enclosed only by thin non-structural lines around counters/furniture (e.g. 4px CASHIER outline)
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
            # Only measure interior boundary segments (erode perimeter outer rim away)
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
                    structure_plan=structure_plan,
                )
    if not rooms:
        rooms = _extract_rooms_from_walls(room_int, wall_lines_mask, detected_doors, raw_ocr_words, rx0, ry0, rw_px, rh_px, width_m, height_m, structure_plan=structure_plan, floor_poly=floor_poly, partitions=raw_partitions)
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

    # 5c-spatial. Promote unlabeled geometric fixtures using convenience-store spatial context
    def _box_gap(a: dict[str, Any], b: dict[str, Any]) -> float:
        gx = max(0.0, max(a["x"], b["x"]) - min(a["x"] + a["w"], b["x"] + b["w"]))
        gy = max(0.0, max(a["y"], b["y"]) - min(a["y"] + a["h"], b["y"] + b["h"]))
        return math.hypot(gx, gy)

    seating_anchors = [o for _, o in candidates if o.get("fixture") in ("seating", "snack-bar", "food-counter")]
    pos_anchors = [o for _, o in candidates if o.get("type") == "pos"]
    gondola_anchors = [o for _, o in candidates if o.get("type") == "shelf" and o.get("fixture") == "gondola" and max(o["w"], o["h"]) >= 1.50]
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
    }

    # 5d. Ensure critical POS & retail fixture anchors seen by OCR (e.g. ATM, SNACK BAR, BAKERY, CHAIR, KỆ RAU) are recovered offline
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
        # Zone headers printed in open floor (e.g. 'Ordering Counter', 'Seating Area') should promote nearby unlabeled items rather than spawning phantom boxes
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
        refined = _try_cloud_vision_refine(crop_img_bytes := (enc_crop.tobytes() if ok_crop else raw), "image/jpeg" if ok_crop else mime_type, draft, ceiling_height, ink_mask=room_bin)
        if refined:
            ref_poly = _heal_perimeter_door_notches(refined.get("floorPolygon") or floor_poly)
            ref_obs = _finalize_doors_and_furniture(
                refined.get("obstacles", obstacles),
                ref_poly,
                ocr_items,
                rx0,
                ry0,
                rw_px,
                rh_px,
                width_m,
                height_m,
                restroom_polys,
            )
            return normalize_layout_draft(
                name=name,
                width_m=width_m,
                height_m=height_m,
                ceiling_height=ceiling_height,
                floor_polygon=ref_poly,
                obstacles=ref_obs,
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
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    doc = fitz.open(stream=raw, filetype="pdf")
    if doc.page_count == 0:
        raise ValueError("File PDF rỗng.")
    page = doc[0]
    drawings = page.get_drawings()

    pr = page.rect
    pw = max(1.0, float(pr.width))
    ph = max(1.0, float(pr.height))

    # Check if vector PDF has meaningful architectural geometry
    rect_items: list[tuple[float, float, float, float]] = []
    line_items: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for d in drawings:
        r = d.get("rect")
        items_list = d.get("items") or []
        is_box_shape = any(it and it[0] in ("re", "qu") for it in items_list) or len(items_list) >= 3
        if r and is_box_shape and (r.width > 5 and r.height > 5):
            rect_items.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1)))
        for item in items_list:
            if item and item[0] == "l" and len(item) >= 3:
                p1, p2 = item[1], item[2]
                if math.hypot(float(p2.x) - float(p1.x), float(p2.y) - float(p1.y)) > 6.0:
                    line_items.append(((float(p1.x), float(p1.y)), (float(p2.x), float(p2.y))))

    if (len(rect_items) >= 3 or len(line_items) >= 12) and not calibration_line:
        if progress_cb:
            progress_cb("parse", 25, "Đang trích xuất hình học vector từ PDF…")

        # Exclude full-page sheet border frames when an inner building footprint exists
        non_frame_rects = [
            r for r in rect_items if not ((r[2] - r[0]) >= pw * 0.92 and (r[3] - r[1]) >= ph * 0.92)
        ]
        building_rects = non_frame_rects if any(
            (r[2] - r[0]) * (r[3] - r[1]) >= pw * ph * 0.12 for r in non_frame_rects
        ) else rect_items

        if building_rects:
            outer = max(building_rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
            ox0, oy0, ox1, oy1 = outer
        else:
            all_lpts = [pt for seg in line_items for pt in seg]
            ox0 = min(p[0] for p in all_lpts)
            oy0 = min(p[1] for p in all_lpts)
            ox1 = max(p[0] for p in all_lpts)
            oy1 = max(p[1] for p in all_lpts)
            outer = (ox0, oy0, ox1, oy1)

        span_w = max(1.0, ox1 - ox0)
        span_h = max(1.0, oy1 - oy0)

        # Extract dimension numbers from vector PDF text words using unified _parse_dim_value
        words = page.get_text("words")
        h_dims: list[float] = []
        v_dims: list[float] = []
        all_dims: list[float] = []
        for w in words:
            val = _parse_dim_value(str(w[4]))
            if val is None or not (3.0 <= val <= 40.0):
                continue
            wx = (float(w[0]) + float(w[2])) * 0.5
            wy = (float(w[1]) + float(w[3])) * 0.5
            all_dims.append(val)
            if wy < oy0 + span_h * 0.15 or wy > oy1 - span_h * 0.15:
                h_dims.append(val)
            elif wx < ox0 + span_w * 0.15 or wx > ox1 - span_w * 0.15:
                v_dims.append(val)

        width_m = width_override or (max(h_dims) if h_dims else (max(all_dims) if all_dims else 10.0))
        height_m = height_override or (max(v_dims) if v_dims else (width_m * (span_h / span_w)))

        obstacles: list[dict[str, Any]] = []
        pdf_wall_segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
        for rx0, ry0, rx1, ry1 in building_rects:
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
            if ox < -0.1 or oy < -0.1 or (ox + ow) > width_m + 0.1 or (oy + oh) > height_m + 0.1:
                continue
            if max(ow, oh) >= 1.15 and min(ow, oh) <= 0.35:
                obstacles.append({
                    "name": "Partition Wall",
                    "type": "shelf",
                    "fixture": "partition",
                    "x": ox,
                    "y": oy,
                    "w": ow,
                    "h": oh,
                    "elev": ceiling_height,
                })
                if ow >= oh:
                    pdf_wall_segs.append(((ox, oy + oh * 0.5), (ox + ow, oy + oh * 0.5), max(0.15, oh)))
                else:
                    pdf_wall_segs.append(((ox + ow * 0.5, oy), (ox + ow * 0.5, oy + oh), max(0.15, ow)))
            else:
                obstacles.append({"type": "shelf", "fixture": "gondola", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.45})

        for (lx0, ly0), (lx1, ly1) in line_items:
            ax, ay = ((lx0 - ox0) / span_w) * width_m, ((ly0 - oy0) / span_h) * height_m
            bx, by = ((lx1 - ox0) / span_w) * width_m, ((ly1 - oy0) / span_h) * height_m
            if not (0.05 < ax < width_m - 0.05 and 0.05 < ay < height_m - 0.05 and 0.05 < bx < width_m - 0.05 and 0.05 < by < height_m - 0.05):
                continue
            seg_len = math.hypot(bx - ax, by - ay)
            if seg_len >= 0.80:
                pdf_wall_segs.append(((ax, ay), (bx, by), 0.15))
                if len(building_rects) < 5:
                    cx, cy = (ax + bx) * 0.5, (ay + by) * 0.5
                    ang = math.degrees(math.atan2(by - ay, bx - ax))
                    obstacles.append({
                        "name": "Partition Wall",
                        "type": "shelf",
                        "fixture": "partition",
                        "x": cx - seg_len * 0.5,
                        "y": cy - 0.075,
                        "w": seg_len,
                        "h": 0.15,
                        "elev": ceiling_height,
                        "angle": ang,
                    })

        pdf_rooms: list[dict[str, Any]] | None = None
        if pdf_wall_segs:
            if progress_cb:
                progress_cb("rooms", 70, "Đang tách phòng từ đồ thị tường PDF…")
            pdf_rw = max(1, int(round(width_m * 100.0)))
            pdf_rh = max(1, int(round(height_m * 100.0)))
            pdf_words = [
                (((float(w[0]) + float(w[2])) * 0.5 - ox0) / span_w * width_m * 100.0, ((float(w[1]) + float(w[3])) * 0.5 - oy0) / span_h * height_m * 100.0, str(w[4]).strip())
                for w in words
                if str(w[4]).strip()
            ]
            pdf_rooms = polygonize_rooms_from_wall_graph(
                pdf_wall_segs,
                None,
                [],
                pdf_words,
                0,
                0,
                pdf_rw,
                pdf_rh,
                width_m,
                height_m,
            )

        pix = page.get_pixmap(dpi=150)
        underlay = f"data:image/png;base64,{base64.b64encode(pix.tobytes('png')).decode('ascii')}"
        if progress_cb:
            progress_cb("finalize", 100, "Hoàn tất chuyển đổi PDF vector.")
        return normalize_layout_draft(
            name=name,
            width_m=width_m,
            height_m=height_m,
            ceiling_height=ceiling_height,
            floor_polygon=None,
            obstacles=obstacles,
            mode="local-vector-pdf",
            confidence=0.82,
            warnings=[] if width_override or all_dims else ["PDF vector chưa rõ tỷ lệ; hãy kiểm tra lại Rộng/Dài."],
            underlay_data_url=underlay,
            rooms=pdf_rooms,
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
        progress_cb=progress_cb,
    )


def import_blueprint_bytes(
    filename: str,
    raw: bytes,
    width_m: float | None = None,
    height_m: float | None = None,
    ceiling_height: float = 3.2,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    """Dispatch DXF, PDF, or raster image blueprint into normalized OptiCam Layout JSON."""
    ext = os.path.splitext(filename.lower())[1]
    base_name = os.path.splitext(os.path.basename(filename))[0] or "Bản vẽ nhập"
    if progress_cb:
        progress_cb("init", 5, f"Đang khởi tạo bộ chuyển đổi cho {filename}…")
    if ext == ".dxf":
        return _parse_dxf(raw, base_name, width_m, height_m, ceiling_height, progress_cb=progress_cb)
    if ext == ".pdf":
        return _parse_pdf(raw, base_name, width_m, height_m, ceiling_height, calibration_line, prefer_offline, progress_cb=progress_cb)
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        mime = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        return _parse_raster_image(raw, mime, base_name, width_m, height_m, ceiling_height, calibration_line, prefer_offline, progress_cb=progress_cb)
    raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: PNG, JPG, PDF, DXF.")
