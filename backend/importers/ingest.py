"""Blueprint ingestion: safe raster decoding, PDF page scoring, preview, crop/ROI, polarity, illumination, deskew."""

from __future__ import annotations

import base64
import io
import math
import os
from typing import Any

import cv2
import fitz  # PyMuPDF
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .classify import _strip_accents_upper

MAX_PREVIEW_LONG_EDGE = 1280
MAX_RASTER_LONG_EDGE = 3200


def decode_raster_bgr(raw: bytes) -> np.ndarray:
    """Decode PNG/JPG/WebP/TIFF/BMP via Pillow with EXIF transpose and white alpha compositing."""
    if not raw:
        raise ValueError("File ảnh bản vẽ rỗng.")
    try:
        with Image.open(io.BytesIO(raw)) as pil_raw:
            pil = ImageOps.exif_transpose(pil_raw)
            pil.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise ValueError("Không thể giải mã file ảnh bản vẽ.") from exc

    # Handle 16-bit grayscale cleanly before RGB conversion
    if pil.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
        arr16 = np.asarray(pil, dtype=np.float32)
        hi = float(np.max(arr16)) if arr16.size else 255.0
        scale = 255.0 / hi if hi > 255.0 else 1.0
        arr8 = np.clip(arr16 * scale, 0, 255).astype(np.uint8)
        pil = Image.fromarray(arr8, mode="L").convert("RGB")
    elif pil.mode in ("RGBA", "LA", "PA") or (pil.mode == "P" and "transparency" in pil.info):
        rgba = pil.convert("RGBA")
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        pil = Image.alpha_composite(white_bg, rgba).convert("RGB")
    elif pil.mode != "RGB":
        pil = pil.convert("RGB")

    w, h = pil.size
    if w < 8 or h < 8:
        raise ValueError("Ảnh bản vẽ quá nhỏ hoặc không hợp lệ.")
    if max(w, h) > MAX_RASTER_LONG_EDGE:
        ratio = MAX_RASTER_LONG_EDGE / float(max(w, h))
        pil = pil.resize((max(8, int(round(w * ratio))), max(8, int(round(h * ratio)))), Image.Resampling.LANCZOS)

    rgb = np.asarray(pil, dtype=np.uint8)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def normalize_crop_box(crop_box: dict[str, Any] | None) -> dict[str, float] | None:
    if not crop_box:
        return None
    if not isinstance(crop_box, dict):
        raise ValueError("cropBox phải là JSON object {x0, y0, x1, y1}.")
    try:
        x0 = float(crop_box["x0"])
        y0 = float(crop_box["y0"])
        x1 = float(crop_box["x1"])
        y1 = float(crop_box["y1"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("cropBox thiếu tọa độ x0, y0, x1, y1 hợp lệ.") from exc
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        raise ValueError("Tọa độ cropBox phải là số hữu hạn.")
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError("cropBox phải nằm trong [0, 1] và thỏa x0 < x1, y0 < y1.")
    if (x1 - x0) < 0.02 or (y1 - y0) < 0.02:
        raise ValueError("Vùng cắt cropBox quá nhỏ (tối thiểu 2% kích thước bản vẽ).")
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def remap_calibration_line(
    calibration_line: dict[str, float] | None,
    crop_box: dict[str, float] | None,
) -> dict[str, float] | None:
    if not calibration_line:
        return None
    if not crop_box:
        return dict(calibration_line)
    cw = max(1e-6, crop_box["x1"] - crop_box["x0"])
    ch = max(1e-6, crop_box["y1"] - crop_box["y0"])
    return {
        **calibration_line,
        "x1": (float(calibration_line["x1"]) - crop_box["x0"]) / cw,
        "y1": (float(calibration_line["y1"]) - crop_box["y0"]) / ch,
        "x2": (float(calibration_line["x2"]) - crop_box["x0"]) / cw,
        "y2": (float(calibration_line["y2"]) - crop_box["y0"]) / ch,
    }


def crop_raster_bgr(img_bgr: np.ndarray, crop_box: dict[str, float] | None) -> np.ndarray:
    if not crop_box:
        return img_bgr
    ih, iw = img_bgr.shape[:2]
    x0 = max(0, min(iw - 2, int(round(crop_box["x0"] * iw))))
    y0 = max(0, min(ih - 2, int(round(crop_box["y0"] * ih))))
    x1 = max(x0 + 2, min(iw, int(round(crop_box["x1"] * iw))))
    y1 = max(y0 + 2, min(ih, int(round(crop_box["y1"] * ih))))
    return img_bgr[y0:y1, x0:x1].copy()


def normalize_polarity_and_illumination(
    img_bgr: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool, bool]:
    """Detect dark-mode vs white-card-on-dark-slide vs shadowed photos cleanly.

    Returns (display_img_bgr, work_img_bgr, illum_gray, is_dark_mode, uneven_lighting).
    """
    ih, iw = img_bgr.shape[:2]
    gray0 = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # 1. Check for white floor-plan card sitting on a dark slide/viewport
    border_w = max(4, int(min(iw, ih) * 0.05))
    border_vals = np.concatenate([
        gray0[:border_w, :].ravel(),
        gray0[-border_w:, :].ravel(),
        gray0[:, :border_w].ravel(),
        gray0[:, -border_w:].ravel(),
    ])
    border_med = float(np.median(border_vals)) if border_vals.size else 255.0

    if border_med < 110.0:
        bright_raw = np.where(gray0 > 165, np.uint8(255), np.uint8(0))
        k_card = max(7, min(19, int(min(iw, ih) * 0.02))) | 1
        bright_closed = cv2.morphologyEx(bright_raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_card, k_card)))
        num_c, cc_lbl, cc_stats, _ = cv2.connectedComponentsWithStats(bright_closed, connectivity=8)
        best_cid = -1
        best_area = 0
        for cid in range(1, num_c):
            ca = int(cc_stats[cid, cv2.CC_STAT_AREA])
            cw = int(cc_stats[cid, cv2.CC_STAT_WIDTH])
            ch = int(cc_stats[cid, cv2.CC_STAT_HEIGHT])
            if ca >= iw * ih * 0.12 and cw >= iw * 0.25 and ch >= ih * 0.25:
                fill = ca / max(1.0, float(cw * ch))
                if fill >= 0.45 and ca > best_area:
                    best_area = ca
                    best_cid = cid
        if best_cid != -1:
            card_mask = np.where(cc_lbl == best_cid, np.uint8(255), np.uint8(0))
            card_mask = cv2.dilate(card_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)), iterations=1)
            # Verify card interior has dark architectural ink
            cx = int(cc_stats[best_cid, cv2.CC_STAT_LEFT])
            cy = int(cc_stats[best_cid, cv2.CC_STAT_TOP])
            cw = int(cc_stats[best_cid, cv2.CC_STAT_WIDTH])
            ch = int(cc_stats[best_cid, cv2.CC_STAT_HEIGHT])
            card_roi = gray0[cy : cy + ch, cx : cx + cw]
            if float(np.mean(card_roi < 120)) >= 0.004:
                clean_bgr = img_bgr.copy()
                clean_bgr[card_mask == 0] = (255, 255, 255)
                clean_gray = cv2.cvtColor(clean_bgr, cv2.COLOR_BGR2GRAY)
                return clean_bgr, clean_bgr, clean_gray, False, False

    # 2. ROI-aware dark-mode polarity detection (compare stroke brightness vs local background)
    ds = max(1, min(4, min(iw, ih) // 200))
    small = cv2.resize(gray0, (max(16, iw // ds), max(16, ih // ds)), interpolation=cv2.INTER_AREA)
    k_bg = max(15, (min(small.shape) // 8) | 1)
    bg_small = cv2.medianBlur(small, min(31, k_bg))
    local_bg = cv2.resize(bg_small, (iw, ih), interpolation=cv2.INTER_LINEAR)

    edges = cv2.Canny(gray0, 45, 135) > 0
    is_dark_mode = False
    if np.any(edges):
        # Evaluate dark-mode polarity inside active edge ROI so wide white margins don't hide dark CAD canvases
        dil_e = cv2.dilate(edges.astype(np.uint8) * 255, np.ones((3, 3), np.uint8)) > 0
        roi_bg = local_bg[dil_e]
        dark_bg_ratio = float(np.mean(roi_bg < 125)) if roi_bg.size else 0.0
        if float(np.median(gray0)) < 115.0 or dark_bg_ratio >= 0.35:
            vote_mask = (dil_e & (local_bg < 130)) if dark_bg_ratio >= 0.35 else dil_e
            if not np.any(vote_mask):
                vote_mask = dil_e
            bright_strokes = int(np.count_nonzero(vote_mask & (gray0.astype(np.int16) > local_bg.astype(np.int16) + 20)))
            dark_strokes = int(np.count_nonzero(vote_mask & (gray0.astype(np.int16) < local_bg.astype(np.int16) - 20)))
            is_dark_mode = bright_strokes >= dark_strokes and bright_strokes > 0
    elif float(np.median(gray0)) < 115.0:
        is_dark_mode = True

    if is_dark_mode:
        work_bgr = 255 - img_bgr
        work_gray = 255 - gray0
        local_bg_work = 255 - local_bg
        if border_med >= 175.0:
            # Dark-mode CAD viewport embedded inside a wide light sheet margin: keep outer margin white!
            dark_raw = np.where(gray0 < 140, np.uint8(255), np.uint8(0))
            k_dcard = max(7, min(19, int(min(iw, ih) * 0.02))) | 1
            dark_closed = cv2.morphologyEx(dark_raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k_dcard, k_dcard)))
            n_dc, dc_lbl, dc_stats, _ = cv2.connectedComponentsWithStats(dark_closed, connectivity=8)
            best_dc = -1
            best_dca = 0
            for cid in range(1, n_dc):
                ca = int(dc_stats[cid, cv2.CC_STAT_AREA])
                cw = int(dc_stats[cid, cv2.CC_STAT_WIDTH])
                ch = int(dc_stats[cid, cv2.CC_STAT_HEIGHT])
                if ca >= iw * ih * 0.08 and cw >= iw * 0.20 and ch >= ih * 0.20 and ca > best_dca:
                    best_dca = ca
                    best_dc = cid
            if best_dc != -1:
                dcard_mask = np.where(dc_lbl == best_dc, np.uint8(255), np.uint8(0))
                dcard_mask = cv2.erode(dcard_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
                work_bgr[dcard_mask == 0] = (255, 255, 255)
                work_gray = cv2.cvtColor(work_bgr, cv2.COLOR_BGR2GRAY)
                local_bg_work[dcard_mask == 0] = 255
    else:
        work_bgr = img_bgr
        work_gray = gray0
        local_bg_work = local_bg

    # 3. Local background illumination normalization for shadowed photos
    bg_p10, bg_p90 = np.percentile(local_bg_work, [10, 90])
    uneven = bool((bg_p90 - bg_p10) > 28.0 and bg_p10 < 205.0)
    if uneven:
        k_close = max(11, (min(small.shape) // 10) | 1)
        bg_closed = cv2.morphologyEx(
            cv2.resize(work_gray, (max(16, iw // ds), max(16, ih // ds)), interpolation=cv2.INTER_AREA),
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (min(35, k_close), min(35, k_close))),
        )
        bg_smooth = cv2.GaussianBlur(
            cv2.resize(bg_closed, (iw, ih), interpolation=cv2.INTER_LINEAR), (0, 0), sigmaX=max(3.0, min(iw, ih) * 0.015)
        )
        illum_gray = np.clip(
            (work_gray.astype(np.float32) / np.maximum(24.0, bg_smooth.astype(np.float32))) * 245.0,
            0.0,
            255.0,
        ).astype(np.uint8)
    else:
        illum_gray = work_gray

    return img_bgr, work_bgr, illum_gray, is_dark_mode, uneven


def deskew_blueprint(
    img_bgr: np.ndarray,
    work_bgr: np.ndarray,
    illum_gray: np.ndarray,
    is_dark_mode: bool,
    calibration_line: dict[str, float] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, float] | None, float]:
    """Rotate blueprint by dominant architectural skew angle (0.5..15 deg) and update calibration_line."""
    ih, iw = illum_gray.shape[:2]
    min_len = max(32.0, min(iw, ih) * 0.06)
    try:
        edges = cv2.Canny(illum_gray, 50, 150)
        lines = cv2.HoughLinesP(
            edges,
            rho=1.0,
            theta=np.pi / 360.0,
            threshold=max(30, int(min_len * 0.45)),
            minLineLength=int(min_len),
            maxLineGap=max(4, int(min_len * 0.12)),
        )
    except Exception:
        lines = None

    if lines is None or len(lines) < 3:
        return img_bgr, work_bgr, illum_gray, calibration_line, 0.0

    angles_w: list[tuple[float, float]] = []
    for row in np.asarray(lines).reshape(-1, 4):
        x0, y0, x1, y1 = [float(v) for v in row]
        dx, dy = x1 - x0, y1 - y0
        slen = math.hypot(dx, dy)
        if slen < min_len:
            continue
        ang = ((math.degrees(math.atan2(dy, dx)) + 45.0) % 90.0) - 45.0
        if abs(ang) <= 15.0:
            angles_w.append((ang, slen))

    if len(angles_w) < 3:
        return img_bgr, work_bgr, illum_gray, calibration_line, 0.0

    total_w = sum(w for _, w in angles_w)
    # Find weighted dominant mode within +/- 1.2 degrees
    best_ang = 0.0
    best_score = 0.0
    for cand_a, _ in angles_w:
        inliers = [(a, w) for a, w in angles_w if abs(a - cand_a) <= 1.2]
        sc = sum(w for _, w in inliers)
        if sc > best_score:
            best_score = sc
            best_ang = sum(a * w for a, w in inliers) / max(1e-6, sc)

    if best_score < total_w * 0.42 or not (0.5 <= abs(best_ang) <= 15.0):
        return img_bgr, work_bgr, illum_gray, calibration_line, 0.0

    # Rotate image + work image + illum_gray by +best_ang in OpenCV image coordinates
    mat = cv2.getRotationMatrix2D((iw * 0.5, ih * 0.5), best_ang, 1.0)
    cos_a = abs(mat[0, 0])
    sin_a = abs(mat[0, 1])
    new_w = int(math.ceil(ih * sin_a + iw * cos_a))
    new_h = int(math.ceil(ih * cos_a + iw * sin_a))
    mat[0, 2] += (new_w * 0.5) - (iw * 0.5)
    mat[1, 2] += (new_h * 0.5) - (ih * 0.5)

    img_border = (0, 0, 0) if is_dark_mode else (255, 255, 255)
    rot_img = cv2.warpAffine(img_bgr, mat, (new_w, new_h), flags=cv2.INTER_LINEAR, borderValue=img_border)
    rot_work = cv2.warpAffine(work_bgr, mat, (new_w, new_h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))
    rot_gray = cv2.warpAffine(illum_gray, mat, (new_w, new_h), flags=cv2.INTER_LINEAR, borderValue=255)

    cal_out = calibration_line
    if calibration_line:
        px1, py1 = float(calibration_line["x1"]) * iw, float(calibration_line["y1"]) * ih
        px2, py2 = float(calibration_line["x2"]) * iw, float(calibration_line["y2"]) * ih
        nx1 = (mat[0, 0] * px1 + mat[0, 1] * py1 + mat[0, 2]) / max(1, new_w)
        ny1 = (mat[1, 0] * px1 + mat[1, 1] * py1 + mat[1, 2]) / max(1, new_h)
        nx2 = (mat[0, 0] * px2 + mat[0, 1] * py2 + mat[0, 2]) / max(1, new_w)
        ny2 = (mat[1, 0] * px2 + mat[1, 1] * py2 + mat[1, 2]) / max(1, new_h)
        cal_out = {**calibration_line, "x1": nx1, "y1": ny1, "x2": nx2, "y2": ny2}

    return rot_img, rot_work, rot_gray, cal_out, best_ang


def score_pdf_page(page: fitz.Page) -> float:
    """Score a PDF page by likelihood of being an architectural floor plan (higher = better)."""
    pr = page.rect
    pw = max(1.0, float(pr.width))
    ph = max(1.0, float(pr.height))
    page_area = pw * ph

    drawings = page.get_drawings()
    n_lines = 0
    n_rects = 0
    for d in drawings[:3000]:
        for it in d.get("items") or ():
            if not it:
                continue
            if it[0] == "l":
                n_lines += 1
            elif it[0] in ("re", "qu"):
                n_rects += 1

    img_cov = 0.0
    try:
        for img in page.get_images(full=True):
            xref = img[0]
            for rect in page.get_image_rects(xref):
                inter = rect & pr
                if not inter.is_empty:
                    img_cov += (inter.width * inter.height) / page_area
    except Exception:
        pass

    text = page.get_text("text") or ""
    u_text = _strip_accents_upper(text)
    words = text.split()
    n_words = len(words)

    score = 0.0
    score += min(18.0, math.log1p(n_lines + n_rects * 2) * 3.0)
    if 0.12 <= img_cov <= 1.25:
        score += 10.0

    arch_hits = sum(
        1 for kw in (
            "FLOOR PLAN", "GROUND FLOOR", "LEVEL", "MAT BANG", "TANG",
            "RESTROOM", "TOILET", "WC", "OFFICE", "STORAGE", "KITCHEN",
            "LIVING", "BEDROOM", "CORRIDOR", "LOBBY", "SCALE", "SQM", "M2",
        )
        if kw in u_text
    )
    score += min(16.0, arch_hits * 2.5)

    # Reasonable plan aspect ratio
    asp = max(pw, ph) / min(pw, ph)
    if asp <= 2.4:
        score += 2.0

    # Penalize pure text schedules, cover sheets, or specification pages
    cover_penalties = sum(
        1 for kw in ("TABLE OF CONTENTS", "SPECIFICATION", "GENERAL NOTES", "DRAWING LIST", "INDEX", "SCHEDULE")
        if kw in u_text
    )
    score -= cover_penalties * 6.0
    if n_words > 260 and n_lines < 20 and img_cov < 0.15:
        score -= 10.0
    if n_lines == 0 and n_rects == 0 and img_cov < 0.05:
        score -= 12.0

    return score


def recommend_pdf_page(doc: fitz.Document) -> int:
    count = min(25, doc.page_count)
    if count <= 1:
        return 0
    best_idx = 0
    best_score = float("-inf")
    for idx in range(count):
        sc = score_pdf_page(doc[idx])
        if sc > best_score:
            best_score = sc
            best_idx = idx
    return best_idx


def adaptive_pdf_dpi(page_rect: fitz.Rect, target_long_px: int = 1650, min_dpi: int = 72, max_dpi: int = 300) -> int:
    long_pt = max(1.0, float(max(page_rect.width, page_rect.height)))
    dpi = int(round((float(target_long_px) * 72.0) / long_pt))
    return max(min_dpi, min(max_dpi, dpi))


def encode_preview_jpeg(img_bgr: np.ndarray, max_long_edge: int = MAX_PREVIEW_LONG_EDGE, quality: int = 82) -> tuple[str, int, int]:
    ih, iw = img_bgr.shape[:2]
    if max(iw, ih) > max_long_edge:
        ratio = max_long_edge / float(max(iw, ih))
        nw = max(1, int(round(iw * ratio)))
        nh = max(1, int(round(ih * ratio)))
        img_bgr = cv2.resize(img_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    ph, pw = img_bgr.shape[:2]
    ok, enc = cv2.imencode(".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise ValueError("Không thể nén ảnh xem trước bản vẽ.")
    b64 = base64.b64encode(enc.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", pw, ph


def preview_blueprint_bytes(
    filename: str,
    raw: bytes,
    page_index: int | None = None,
) -> dict[str, Any]:
    """Return normalized <=1280px preview metadata & data URL for PDF, Raster, SVG, and DXF."""
    ext = os.path.splitext(filename.lower())[1]
    if ext == ".pdf":
        try:
            with fitz.open(stream=raw, filetype="pdf") as doc:
                if doc.page_count == 0:
                    raise ValueError("File PDF rỗng.")
                rec_page = recommend_pdf_page(doc)
                idx = rec_page if page_index is None else int(page_index)
                if idx < 0 or idx >= doc.page_count:
                    raise ValueError(f"Trang PDF {idx + 1} không tồn tại (tài liệu có {doc.page_count} trang).")
                page = doc[idx]
                dpi = adaptive_pdf_dpi(page.rect, target_long_px=MAX_PREVIEW_LONG_EDGE, min_dpi=36, max_dpi=180)
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                img_bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
                url, pw, ph = encode_preview_jpeg(img_bgr)
                return {
                    "pageCount": doc.page_count,
                    "recommendedPage": rec_page,
                    "pageIndex": idx,
                    "widthPx": pw,
                    "heightPx": ph,
                    "previewDataUrl": url,
                    "format": "pdf",
                }
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("File PDF không hợp lệ hoặc bị hỏng.") from exc

    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
        img_bgr = decode_raster_bgr(raw)
        url, pw, ph = encode_preview_jpeg(img_bgr)
        return {
            "pageCount": 1,
            "recommendedPage": 0,
            "pageIndex": 0,
            "widthPx": pw,
            "heightPx": ph,
            "previewDataUrl": url,
            "format": "raster",
        }

    if ext == ".svg":
        from .svg_parser import render_svg_preview_bgr

        img_bgr = render_svg_preview_bgr(raw, max_long_edge=MAX_PREVIEW_LONG_EDGE)
        url, pw, ph = encode_preview_jpeg(img_bgr)
        return {
            "pageCount": 1,
            "recommendedPage": 0,
            "pageIndex": 0,
            "widthPx": pw,
            "heightPx": ph,
            "previewDataUrl": url,
            "format": "svg",
        }

    if ext == ".dxf":
        from .dxf_parser import render_dxf_preview_bgr

        img_bgr = render_dxf_preview_bgr(raw, max_long_edge=MAX_PREVIEW_LONG_EDGE)
        url, pw, ph = encode_preview_jpeg(img_bgr)
        return {
            "pageCount": 1,
            "recommendedPage": 0,
            "pageIndex": 0,
            "widthPx": pw,
            "heightPx": ph,
            "previewDataUrl": url,
            "format": "dxf",
        }

    raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Hỗ trợ: PNG, JPG, WebP, PDF, DXF, SVG.")
