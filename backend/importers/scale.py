"""Unified scale estimator: dimension parsing, parallel chain clustering, RANSAC, area & calibration."""

from __future__ import annotations

import math
import re
from typing import Any

import cv2
import numpy as np

from .classify import _strip_accents_upper

_THOUSANDS_RE = re.compile(r"\b(\d{1,3}),(\d{3})\b")
_FRAC_FEET_IN_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*'\s*-?\s*(\d+(?:\.\d+)?)(?:\s+(\d+)\s*/\s*(\d+)|\s*-\s*(\d+)\s*/\s*(\d+))?\s*(?:\"|in)?",
    flags=re.IGNORECASE,
)
_ONLY_FEET_FRAC_IN_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*'\s*-?\s*(\d+)\s*/\s*(\d+)\s*(?:\"|in)?",
    flags=re.IGNORECASE,
)
_FEET_ONLY_RE = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s+(\d+)\s*/\s*(\d+))?\s*(?:'|ft|feet)",
    flags=re.IGNORECASE,
)
_INCHES_ONLY_RE = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s+(\d+)\s*/\s*(\d+))?\s*(?:\"|in|inch|inches)",
    flags=re.IGNORECASE,
)
_METRIC_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm|m)?", flags=re.IGNORECASE)
_SCALE_BAR_RE = re.compile(r"(?:SCALE|TL|TY\s*LE)?\s*1\s*[:/]\s*(\d{2,4})\b", flags=re.IGNORECASE)
_AREA_RE = re.compile(r"(?:^|\b)(\d+(?:[.,]\d+)?)\s*(SQM|SQ\.?\s*M|M2|M²|SQFT|SQ\.?\s*FT)", re.IGNORECASE)
_TOTAL_AREA_TAG_RE = re.compile(r"(?:TOTAL|TONG\s*DIEN\s*TICH|FLOOR\s*AREA|GROSS\s*AREA|GFA|NET\s*AREA)", re.IGNORECASE)


def _normalize_dim_str(text: str) -> str:
    s = (
        str(text)
        .strip()
        .replace("’", "'")
        .replace("′", "'")
        .replace("”", '"')
        .replace("″", '"')
    )
    # Strip thousands comma separators iteratively: 1,200,000 -> 1200000, 8,500 -> 8500
    prev = None
    while prev != s:
        prev = s
        s = _THOUSANDS_RE.sub(r"\1\2", s)
    return s.replace(",", ".")


def _parse_dim_value(text: str, assume_cm: bool = False) -> float | None:
    """Parse CAD dimension text ('8,500 mm', '11.9m', '12\'-6 1/2\"', '39 ft', '120 in') into meters."""
    s = _normalize_dim_str(text)
    if not s or re.search(r"[xX×*:]", s):
        return None
    # Reject sheet / door / window tags (e.g. D1, W2, A-101)
    if re.search(r"^[A-Za-z]+\s*[-_]?\s*\d+", s):
        return None

    # Feet + inches (with optional fractional inches): 12'-6 1/2", 12'-6", 12' 6.5"
    m_fi = _FRAC_FEET_IN_RE.fullmatch(s)
    if m_fi:
        feet = float(m_fi.group(1))
        inches = float(m_fi.group(2))
        num = m_fi.group(3) or m_fi.group(5)
        den = m_fi.group(4) or m_fi.group(6)
        if num and den and int(den) > 0:
            inches += float(num) / float(den)
        val = feet * 0.3048 + inches * 0.0254
        return round(val, 4) if 0.5 <= val <= 150.0 else None

    m_ffi = _ONLY_FEET_FRAC_IN_RE.fullmatch(s)
    if m_ffi and int(m_ffi.group(3)) > 0:
        val = float(m_ffi.group(1)) * 0.3048 + (float(m_ffi.group(2)) / float(m_ffi.group(3))) * 0.0254
        return round(val, 4) if 0.5 <= val <= 150.0 else None

    # Feet only: 39', 39 ft, 12.5ft
    m_ft = _FEET_ONLY_RE.fullmatch(s)
    if m_ft:
        feet = float(m_ft.group(1))
        if m_ft.group(2) and m_ft.group(3) and int(m_ft.group(3)) > 0:
            feet += float(m_ft.group(2)) / float(m_ft.group(3))
        val = feet * 0.3048
        return round(val, 4) if 0.5 <= val <= 150.0 else None

    # Inches only: 120", 120 in, 36 1/2 in
    m_in = _INCHES_ONLY_RE.fullmatch(s)
    if m_in:
        inches = float(m_in.group(1))
        if m_in.group(2) and m_in.group(3) and int(m_in.group(3)) > 0:
            inches += float(m_in.group(2)) / float(m_in.group(3))
        val = inches * 0.0254
        return round(val, 4) if 0.5 <= val <= 150.0 else None

    m = _METRIC_RE.fullmatch(s)
    if not m:
        return None
    raw_num = m.group(1)
    val = float(raw_num)
    unit = (m.group(2) or "").lower()

    if not unit:
        is_int = "." not in raw_num
        # Reject years (1990..2099 without unit)
        if is_int and 1990 <= int(val) <= 2099:
            return None
        if assume_cm:
            if 10.0 <= val <= 15000.0:
                val *= 0.01
            else:
                return None
        else:
            # Reject ambiguous tiny integers (1, 2) without decimal or unit
            if is_int and val < 3.0:
                return None
            if 1000.0 <= val <= 150000.0:
                val *= 0.001
            elif is_int and val > 150.0:
                return None
    elif unit == "mm":
        val *= 0.001
    elif unit == "cm":
        val *= 0.01

    if unit and 0.5 <= val <= 150.0:
        return round(val, 4)
    if not unit and (0.15 if assume_cm else 1.0) <= val <= 150.0:
        return round(val, 4)
    return None


def detect_unitless_cm_drawing(texts: list[str]) -> bool:
    """Return True when margin/drawing numeric tokens are predominantly unitless 3-digit centimeters (151..999)."""
    has_explicit_unit = False
    cm_like = 0
    mm_like = 0
    for raw in texts:
        s = _normalize_dim_str(raw)
        if not s:
            continue
        m = _METRIC_RE.fullmatch(s)
        if not m:
            continue
        unit = (m.group(2) or "").lower()
        if unit in ("m", "mm"):
            has_explicit_unit = True
        elif unit == "cm":
            cm_like += 2
        else:
            if "." not in m.group(1):
                v = float(m.group(1))
                if 151.0 <= v <= 999.0:
                    cm_like += 1
                elif 1000.0 <= v <= 150000.0 and not (1990 <= int(v) <= 2099):
                    mm_like += 1
    return (not has_explicit_unit) and cm_like >= 2 and cm_like >= mm_like


def parse_scale_ratio(text: str) -> float | None:
    m = _SCALE_BAR_RE.search(str(text))
    if not m:
        return None
    ratio = float(m.group(1))
    return ratio if 10.0 <= ratio <= 2000.0 else None


def cluster_margin_dimension_chains(
    entries: list[tuple[float, float, float]],
    perp_span_px: float,
    along_span_px: float,
    prefer_outer: str | None = None,
) -> float | None:
    """Cluster margin dims by perpendicular band so parallel outer+inner chains are NEVER summed together."""
    if not entries:
        return None
    perp_tol = max(8.0, min(13.0, perp_span_px * 0.015))
    along_dup_tol = max(18.0, along_span_px * 0.02)

    sorted_e = sorted(entries, key=lambda e: e[1])
    chains: list[list[tuple[float, float, float]]] = [[sorted_e[0]]]
    for item in sorted_e[1:]:
        chain_perp = sum(e[1] for e in chains[-1]) / len(chains[-1])
        if abs(item[1] - chain_perp) <= perp_tol:
            chains[-1].append(item)
        else:
            chains.append([item])

    chain_info: list[tuple[float, int, float]] = []
    for ch in chains:
        ch_sorted = sorted(ch, key=lambda e: e[0])
        dedup: list[tuple[float, float]] = []
        for along, _, val in ch_sorted:
            if dedup and abs(along - dedup[-1][0]) <= along_dup_tol and abs(val - dedup[-1][1]) <= 0.05:
                continue
            dedup.append((along, val))
        total = sum(v for _, v in dedup)
        if 3.0 <= total <= 150.0:
            mean_perp = sum(e[1] for e in ch) / len(ch)
            chain_info.append((mean_perp, len(dedup), round(total, 3)))
    if not chain_info:
        return None

    # When an explicit outer overall dimension line (single spanning value) sits outside an inner sub-dimension chain,
    # prefer the outer overall dimension so duplicate/mismatched sub-spans never inflate total width/height.
    if len(chain_info) >= 2 and prefer_outer in ("min", "max"):
        outer_chain = min(chain_info, key=lambda c: c[0]) if prefer_outer == "min" else max(chain_info, key=lambda c: c[0])
        if outer_chain[1] == 1 and outer_chain[2] >= 3.0:
            return outer_chain[2]

    return max(c[2] for c in chain_info)


def _extract_area_m2_from_ocr(
    ocr_items: list[dict[str, Any]],
    raw_ocr_words: list[tuple[float, float, str]],
) -> float | None:
    """Parse floor area mentions ('50 SQM', '50 m2', '550 SQFT'); prefer Total mentions, else max()."""
    tagged_totals: list[float] = []
    candidates: list[float] = []
    texts: list[str] = [str(it.get("text") or "") for it in ocr_items]
    sorted_words = sorted(raw_ocr_words, key=lambda t: (round(t[1] / 14.0), t[0]))
    for idx, (x1, y1, w1) in enumerate(sorted_words):
        texts.append(w1)
        if idx + 1 < len(sorted_words):
            x2, y2, w2 = sorted_words[idx + 1]
            if abs(y2 - y1) <= 18.0 and 0.0 <= (x2 - x1) <= 160.0:
                texts.append(f"{w1} {w2}")
        if idx + 2 < len(sorted_words):
            x3, y3, w3 = sorted_words[idx + 2]
            if abs(y3 - y1) <= 18.0 and 0.0 <= (x3 - x1) <= 280.0:
                texts.append(f"{w1} {w2} {w3}")

    for txt in texts:
        upper_t = _strip_accents_upper(txt)
        is_total = bool(_TOTAL_AREA_TAG_RE.search(upper_t))
        for m in _AREA_RE.finditer(txt):
            val = float(m.group(1).replace(",", "."))
            unit = m.group(2).upper().replace(".", "").replace(" ", "")
            if "FT" in unit:
                val *= 0.092903
            if 9.0 <= val <= 22500.0:
                candidates.append(val)
                if is_total:
                    tagged_totals.append(val)

    if tagged_totals:
        return float(max(tagged_totals))
    if candidates:
        return float(max(candidates))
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
    has_explicit_unit = any(
        bool(
            re.search(
                r"\b\d+(?:[.,]\d+)?\s*(?:mm|cm|m|ft|feet|in|inch|inches|['\"])(?![a-zA-Z0-9²³])",
                str(it.get("text") or ""),
                re.IGNORECASE,
            )
        )
        for it in ocr_items
    )
    for it in ocr_items:
        raw_t = str(it.get("text") or "").strip()
        v = _parse_dim_value(raw_t)
        if v is None or not (0.8 <= v <= 150.0):
            continue
        # Reject uncorroborated unitless large values (e.g. bare '50' cm or OCR'd '52,081' area) in RANSAC
        if not has_explicit_unit and v >= 20.0:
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

    h_segs: list[tuple[float, float, float, float]] = []
    v_segs: list[tuple[float, float, float, float]] = []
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
                    if 0.002 <= r <= 0.25:
                        ratios.append(r)
        else:
            for sx, sy0, sy1, slen in v_segs:
                if abs(cx - sx) <= 45.0 and (sy0 - 35.0) <= cy <= (sy1 + 35.0):
                    r = val_m / slen
                    if 0.002 <= r <= 0.25:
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


def resolve_dimensions(
    span_w: float,
    span_h: float,
    width_override: float | None = None,
    height_override: float | None = None,
    m_per_unit: float | None = None,
    ocr_w: float | None = None,
    ocr_h: float | None = None,
    area_m2: float | None = None,
    footprint_fill: float = 1.0,
    default_width_m: float = 10.0,
    trust_ocr_pair: bool = False,
) -> tuple[float, float, bool, list[str]]:
    """Uniformly resolve metric (width_m, height_m) preserving aspect ratio on single-axis overrides.

    Returns (width_m, height_m, scale_is_confident, warnings).
    """
    sw = max(1e-6, float(span_w))
    sh = max(1e-6, float(span_h))
    aspect = sh / sw
    warnings: list[str] = []

    if width_override and height_override:
        return float(width_override), float(height_override), True, warnings

    if width_override and not height_override:
        w = float(width_override)
        return w, max(3.0, w * aspect), True, warnings

    if height_override and not width_override:
        h = float(height_override)
        return max(3.0, h / max(1e-6, aspect)), h, True, warnings

    if m_per_unit is not None and m_per_unit > 0:
        return sw * m_per_unit, sh * m_per_unit, True, warnings

    if ocr_w and ocr_h:
        img_asp = sw / sh
        ocr_asp = ocr_w / max(0.1, ocr_h)
        if trust_ocr_pair and max(img_asp / ocr_asp, ocr_asp / img_asp) <= 1.38:
            return ocr_w, ocr_h, True, warnings
        if ocr_h < (ocr_w * aspect) * 0.85:
            return ocr_w, ocr_w * aspect, True, warnings
        if ocr_w < (ocr_h / max(1e-6, aspect)) * 0.85:
            return ocr_h / max(1e-6, aspect), ocr_h, True, warnings
        if max(img_asp / ocr_asp, ocr_asp / img_asp) <= 1.45:
            return ocr_w, ocr_h, True, warnings
        return ocr_w, ocr_w * aspect, True, warnings

    if ocr_w:
        return ocr_w, max(3.0, ocr_w * aspect), True, warnings

    if ocr_h:
        return max(3.0, ocr_h / max(1e-6, aspect)), ocr_h, True, warnings

    if area_m2 is not None and area_m2 > 0:
        fill = max(0.25, min(1.0, float(footprint_fill)))
        bbox_area_m2 = float(area_m2) / fill
        w = max(3.0, min(150.0, math.sqrt(bbox_area_m2 / max(1e-6, aspect))))
        h = max(3.0, min(150.0, bbox_area_m2 / w))
        warnings.append(f"Ước lượng tỷ lệ theo diện tích {area_m2:g} m² trên bản vẽ ({w:.2f} × {h:.2f} m).")
        return w, h, True, warnings

    w = float(default_width_m)
    h = max(3.0, min(150.0, w * aspect))
    warnings.append("Chưa có tỷ lệ kích thước chuẩn — dùng mặc định ngang 10 m. Hãy dùng Đo 2 điểm hoặc nhập Rộng/Dài để khớp thực tế.")
    return w, h, False, warnings
