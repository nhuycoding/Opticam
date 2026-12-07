"""Safe SVG vector floor-plan parser: XML bomb defense, transforms, paths, embedded image routing, underlay."""

from __future__ import annotations

import base64
import math
import os
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable

import cv2
import fitz
import numpy as np
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box as shapely_box
from shapely.ops import polygonize, unary_union

from .classify import _classify_label, classify_room_zone
from .ingest import encode_preview_jpeg
from .normalize import DEFAULT_ELEV, _round2, normalize_layout_draft
from .scale import (
    _extract_area_m2_from_ocr,
    _parse_dim_value,
    cluster_margin_dimension_chains,
    resolve_dimensions,
)
from .vision import _try_cloud_vision_refine
from .wall_graph import polygonize_rooms_from_wall_graph

_UNIT_TO_PX = {
    "": 1.0,
    "px": 1.0,
    "pt": 96.0 / 72.0,
    "pc": 16.0,
    "mm": 96.0 / 25.4,
    "cm": 96.0 / 2.54,
    "m": 96.0 / 0.0254,
    "in": 96.0,
}

_UNIT_TO_M = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
    "in": 0.0254,
}

_LEN_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(px|pt|pc|mm|cm|m|in|%)?\s*$", re.IGNORECASE)
_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_PATH_TOKEN_RE = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")


def _safe_parse_svg_xml(raw: bytes) -> ET.Element:
    if not raw:
        raise ValueError("File SVG rỗng.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise ValueError("Không thể đọc mã ký tự trong file SVG.") from exc

    # Defend against XML External Entity / Billion Laughs attacks
    if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", text, flags=re.IGNORECASE):
        raise ValueError("File SVG chứa khai báo DTD/ENTITY không được phép.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError("File SVG không hợp lệ.") from exc
    if not root.tag.lower().endswith("svg"):
        raise ValueError("File XML không phải định dạng SVG.")
    return root


def _parse_svg_length(val: str | None, ref_px: float = 1000.0) -> tuple[float | None, str]:
    if not val:
        return None, ""
    m = _LEN_RE.match(val)
    if not m:
        return None, ""
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit == "%":
        return num * 0.01 * ref_px, "%"
    return num * _UNIT_TO_PX.get(unit, 1.0), unit


def _mul_mat(m1: tuple[float, ...], m2: tuple[float, ...]) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_mat(m: tuple[float, ...], pt: tuple[float, float]) -> tuple[float, float]:
    a, b, c, d, e, f = m
    x, y = pt
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(tstr: str | None) -> tuple[float, float, float, float, float, float]:
    mat = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not tstr:
        return mat
    for cmd, args_str in _TRANSFORM_RE.findall(tstr):
        vals = [float(x) for x in _NUM_RE.findall(args_str)]
        cur = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        if cmd == "matrix" and len(vals) >= 6:
            cur = tuple(vals[:6])  # type: ignore[assignment]
        elif cmd == "translate" and len(vals) >= 1:
            cur = (1.0, 0.0, 0.0, 1.0, vals[0], vals[1] if len(vals) >= 2 else 0.0)
        elif cmd == "scale" and len(vals) >= 1:
            sx = vals[0]
            sy = vals[1] if len(vals) >= 2 else sx
            cur = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif cmd == "rotate" and len(vals) >= 1:
            ang = math.radians(vals[0])
            ca, sa = math.cos(ang), math.sin(ang)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                cur = _mul_mat(_mul_mat((1.0, 0.0, 0.0, 1.0, cx, cy), (ca, sa, -sa, ca, 0.0, 0.0)), (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            else:
                cur = (ca, sa, -sa, ca, 0.0, 0.0)
        elif cmd == "skewX" and len(vals) >= 1:
            cur = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif cmd == "skewY" and len(vals) >= 1:
            cur = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        mat = _mul_mat(mat, cur)
    return mat


def _arc_to_points(
    p0: tuple[float, float],
    rx: float,
    ry: float,
    phi_deg: float,
    large_arc: bool,
    sweep: bool,
    p1: tuple[float, float],
    steps: int = 12,
) -> list[tuple[float, float]]:
    if rx <= 1e-6 or ry <= 1e-6 or math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1e-6:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx2 = (p0[0] - p1[0]) * 0.5
    dy2 = (p0[1] - p1[1]) * 0.5
    x1p = cp * dx2 + sp * dy2
    y1p = -sp * dx2 + cp * dy2
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = max(0.0, rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p)
    den = max(1e-9, rx * rx * y1p * y1p + ry * ry * x1p * x1p)
    factor = math.sqrt(num / den) * (-1.0 if large_arc == sweep else 1.0)
    cxp = factor * (rx * y1p) / ry
    cyp = factor * (-ry * x1p) / rx
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) * 0.5
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) * 0.5

    def vec_ang(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = max(-1.0, min(1.0, (ux * vx + uy * vy) / max(1e-9, math.hypot(ux, uy) * math.hypot(vx, vy))))
        ang = math.acos(dot)
        return -ang if (ux * vy - uy * vx) < 0 else ang

    theta1 = vec_ang(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = vec_ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dtheta > 0:
        dtheta -= 2.0 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2.0 * math.pi

    out: list[tuple[float, float]] = []
    for k in range(1, steps + 1):
        t = theta1 + dtheta * (k / steps)
        xt = rx * math.cos(t)
        yt = ry * math.sin(t)
        out.append((cp * xt - sp * yt + cx, sp * xt + cp * yt + cy))
    return out


def _parse_svg_path(d_str: str) -> tuple[list[tuple[list[tuple[float, float]], bool]], list[tuple[float, float, float, float]]]:
    """Parse SVG <path> d into subpaths (pts, is_closed) and curved arc bounding boxes."""
    tokens = _PATH_TOKEN_RE.findall(d_str or "")
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    arc_boxes: list[tuple[float, float, float, float]] = []

    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    pts: list[tuple[float, float]] = []
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    i = 0
    cmd = ""

    def flush(closed: bool = False) -> None:
        nonlocal pts
        if len(pts) >= 2:
            subpaths.append((pts, closed))
        pts = []

    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ("Z", "z"):
                if pts:
                    pts.append(start)
                    flush(closed=True)
                cur = start
                last_ctrl = None
                last_cmd = cmd
                continue
            if i >= len(tokens):
                break
        if not cmd:
            break

        is_rel = cmd.islower()
        ucmd = cmd.upper()

        def next_num() -> float:
            nonlocal i
            v = float(tokens[i])
            i += 1
            return v

        try:
            if ucmd == "M":
                flush(False)
                x, y = next_num(), next_num()
                if is_rel:
                    x += cur[0]
                    y += cur[1]
                cur = (x, y)
                start = cur
                pts = [cur]
                cmd = "l" if is_rel else "L"
                last_ctrl = None
            elif ucmd == "L":
                x, y = next_num(), next_num()
                if is_rel:
                    x += cur[0]
                    y += cur[1]
                cur = (x, y)
                pts.append(cur)
                last_ctrl = None
            elif ucmd == "H":
                x = next_num()
                if is_rel:
                    x += cur[0]
                cur = (x, cur[1])
                pts.append(cur)
                last_ctrl = None
            elif ucmd == "V":
                y = next_num()
                if is_rel:
                    y += cur[1]
                cur = (cur[0], y)
                pts.append(cur)
                last_ctrl = None
            elif ucmd == "C":
                x1, y1, x2, y2, x, y = next_num(), next_num(), next_num(), next_num(), next_num(), next_num()
                if is_rel:
                    x1, y1 = cur[0] + x1, cur[1] + y1
                    x2, y2 = cur[0] + x2, cur[1] + y2
                    x, y = cur[0] + x, cur[1] + y
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1.0 - t
                    bx = mt**3 * cur[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                    by = mt**3 * cur[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                    pts.append((bx, by))
                arc_boxes.append((min(cur[0], x), min(cur[1], y), max(cur[0], x), max(cur[1], y)))
                last_ctrl = (x2, y2)
                cur = (x, y)
            elif ucmd == "S":
                x2, y2, x, y = next_num(), next_num(), next_num(), next_num()
                if is_rel:
                    x2, y2 = cur[0] + x2, cur[1] + y2
                    x, y = cur[0] + x, cur[1] + y
                x1, y1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_cmd in ("C", "c", "S", "s") and last_ctrl) else cur
                for k in range(1, 9):
                    t = k / 8.0
                    mt = 1.0 - t
                    bx = mt**3 * cur[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                    by = mt**3 * cur[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                    pts.append((bx, by))
                last_ctrl = (x2, y2)
                cur = (x, y)
            elif ucmd == "Q":
                x1, y1, x, y = next_num(), next_num(), next_num(), next_num()
                if is_rel:
                    x1, y1 = cur[0] + x1, cur[1] + y1
                    x, y = cur[0] + x, cur[1] + y
                for k in range(1, 7):
                    t = k / 6.0
                    mt = 1.0 - t
                    pts.append((mt**2 * cur[0] + 2 * mt * t * x1 + t**2 * x, mt**2 * cur[1] + 2 * mt * t * y1 + t**2 * y))
                last_ctrl = (x1, y1)
                cur = (x, y)
            elif ucmd == "T":
                x, y = next_num(), next_num()
                if is_rel:
                    x, y = cur[0] + x, cur[1] + y
                x1, y1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_cmd in ("Q", "q", "T", "t") and last_ctrl) else cur
                for k in range(1, 7):
                    t = k / 6.0
                    mt = 1.0 - t
                    pts.append((mt**2 * cur[0] + 2 * mt * t * x1 + t**2 * x, mt**2 * cur[1] + 2 * mt * t * y1 + t**2 * y))
                last_ctrl = (x1, y1)
                cur = (x, y)
            elif ucmd == "A":
                rx, ry, rot, la, sw, x, y = next_num(), next_num(), next_num(), next_num(), next_num(), next_num(), next_num()
                if is_rel:
                    x, y = cur[0] + x, cur[1] + y
                apts = _arc_to_points(cur, rx, ry, rot, bool(int(la)), bool(int(sw)), (x, y))
                pts.extend(apts)
                all_a = [cur] + apts
                axs = [p[0] for p in all_a]
                ays = [p[1] for p in all_a]
                arc_boxes.append((min(axs), min(ays), max(axs), max(ays)))
                cur = (x, y)
                last_ctrl = None
            else:
                i += 1
            last_cmd = cmd
        except (IndexError, ValueError):
            break

    flush(False)
    return subpaths, arc_boxes


def _extract_svg_scene(root: ET.Element) -> dict[str, Any]:
    vb_attr = root.get("viewBox") or root.get("viewbox")
    w_px, w_unit = _parse_svg_length(root.get("width"))
    h_px, h_unit = _parse_svg_length(root.get("height"))

    if vb_attr:
        nums = [float(x) for x in _NUM_RE.findall(vb_attr)]
        if len(nums) >= 4 and nums[2] > 0 and nums[3] > 0:
            vx0, vy0, vw, vh = nums[0], nums[1], nums[2], nums[3]
        else:
            vx0, vy0, vw, vh = 0.0, 0.0, w_px or 1000.0, h_px or 800.0
    else:
        vx0, vy0, vw, vh = 0.0, 0.0, w_px or 1000.0, h_px or 800.0

    phys_w_m: float | None = None
    phys_h_m: float | None = None
    if w_unit in _UNIT_TO_M and h_unit in _UNIT_TO_M and w_px and h_px:
        raw_w_val = float(_LEN_RE.match(root.get("width", "")).group(1))  # type: ignore[union-attr]
        raw_h_val = float(_LEN_RE.match(root.get("height", "")).group(1))  # type: ignore[union-attr]
        cand_wm = raw_w_val * _UNIT_TO_M[w_unit]
        cand_hm = raw_h_val * _UNIT_TO_M[h_unit]
        if 3.0 <= cand_wm <= 150.0 and 3.0 <= cand_hm <= 150.0:
            phys_w_m, phys_h_m = cand_wm, cand_hm

    rects: list[tuple[float, float, float, float, float, bool]] = []
    lines: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    closed_polys: list[list[tuple[float, float]]] = []
    arc_boxes: list[tuple[float, float, float, float]] = []
    texts: list[tuple[float, float, str]] = []
    embedded_images: list[tuple[float, float, float, float, bytes]] = []

    id_map: dict[str, ET.Element] = {}
    for node in root.iter():
        nid = node.get("id")
        if nid:
            id_map[nid] = node

    _skip_containers = {
        "defs", "clippath", "mask", "symbol", "pattern", "marker",
        "title", "desc", "metadata", "style", "lineargradient", "radialgradient",
    }

    def _walk(
        elem: ET.Element,
        mat: tuple[float, float, float, float, float, float],
        allow_def: bool = False,
        use_depth: int = 0,
    ) -> None:
        tag = elem.tag.split("}")[-1].lower()
        if tag in _skip_containers and not allow_def:
            return
        local_mat = _parse_transform(elem.get("transform"))
        cur_mat = _mul_mat(mat, local_mat)
        sw = 1.0
        try:
            sw_raw = elem.get("stroke-width")
            if sw_raw:
                sw_v, _ = _parse_svg_length(sw_raw)
                if sw_v is not None:
                    sw = sw_v
        except Exception:
            pass
        fill_attr = (elem.get("fill") or "").strip().lower()
        has_fill = bool(fill_attr and fill_attr != "none" and fill_attr != "transparent")

        if tag == "use":
            if use_depth < 8:
                href = (elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href") or "").strip()
                if href.startswith("#") and href[1:] in id_map:
                    target = id_map[href[1:]]
                    ux = _parse_svg_length(elem.get("x"), vw)[0] or 0.0
                    uy = _parse_svg_length(elem.get("y"), vh)[0] or 0.0
                    use_mat = _mul_mat(cur_mat, (1.0, 0.0, 0.0, 1.0, ux, uy))
                    if target.tag.split("}")[-1].lower() == "symbol":
                        for child in target:
                            _walk(child, use_mat, allow_def=True, use_depth=use_depth + 1)
                    else:
                        _walk(target, use_mat, allow_def=True, use_depth=use_depth + 1)
            return

        if tag == "rect":
            x = _parse_svg_length(elem.get("x"), vw)[0] or 0.0
            y = _parse_svg_length(elem.get("y"), vh)[0] or 0.0
            rw = _parse_svg_length(elem.get("width"), vw)[0] or 0.0
            rh = _parse_svg_length(elem.get("height"), vh)[0] or 0.0
            if rw > 0 and rh > 0:
                corners = [_apply_mat(cur_mat, p) for p in ((x, y), (x + rw, y), (x + rw, y + rh), (x, y + rh))]
                xs = [p[0] for p in corners]
                ys = [p[1] for p in corners]
                rects.append((min(xs), min(ys), max(xs), max(ys), sw, has_fill))

        elif tag == "line":
            x1 = _parse_svg_length(elem.get("x1"), vw)[0] or 0.0
            y1 = _parse_svg_length(elem.get("y1"), vh)[0] or 0.0
            x2 = _parse_svg_length(elem.get("x2"), vw)[0] or 0.0
            y2 = _parse_svg_length(elem.get("y2"), vh)[0] or 0.0
            p1 = _apply_mat(cur_mat, (x1, y1))
            p2 = _apply_mat(cur_mat, (x2, y2))
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1.0:
                lines.append((p1, p2, sw))

        elif tag in ("polygon", "polyline"):
            nums = [float(v) for v in _NUM_RE.findall(elem.get("points") or "")]
            pts = [_apply_mat(cur_mat, (nums[k], nums[k + 1])) for k in range(0, len(nums) - 1, 2)]
            if len(pts) >= 3 and (tag == "polygon" or math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1.0):
                closed_polys.append(pts)
            elif len(pts) >= 2:
                for k in range(len(pts) - 1):
                    lines.append((pts[k], pts[k + 1], sw))

        elif tag in ("circle", "ellipse"):
            cx = _parse_svg_length(elem.get("cx"), vw)[0] or 0.0
            cy = _parse_svg_length(elem.get("cy"), vh)[0] or 0.0
            if tag == "circle":
                rx = ry = _parse_svg_length(elem.get("r"), vw)[0] or 0.0
            else:
                rx = _parse_svg_length(elem.get("rx"), vw)[0] or 0.0
                ry = _parse_svg_length(elem.get("ry"), vh)[0] or 0.0
            if rx > 0 and ry > 0:
                pts = [_apply_mat(cur_mat, (cx + rx * math.cos(2 * math.pi * k / 12), cy + ry * math.sin(2 * math.pi * k / 12))) for k in range(12)]
                closed_polys.append(pts)

        elif tag == "path":
            subpaths, aboxes = _parse_svg_path(elem.get("d") or "")
            for spts, is_closed in subpaths:
                tpts = [_apply_mat(cur_mat, p) for p in spts]
                if is_closed and len(tpts) >= 3:
                    closed_polys.append(tpts)
                else:
                    for k in range(len(tpts) - 1):
                        lines.append((tpts[k], tpts[k + 1], sw))
            for bx0, by0, bx1, by1 in aboxes:
                c1 = _apply_mat(cur_mat, (bx0, by0))
                c2 = _apply_mat(cur_mat, (bx1, by1))
                arc_boxes.append((min(c1[0], c2[0]), min(c1[1], c2[1]), max(c1[0], c2[0]), max(c1[1], c2[1])))

        elif tag == "text":
            tx = _parse_svg_length(elem.get("x"), vw)[0] or 0.0
            ty = _parse_svg_length(elem.get("y"), vh)[0] or 0.0
            tspans = [ch for ch in elem if ch.tag.split("}")[-1].lower() == "tspan"]
            has_pos_tspan = any(ch.get("x") is not None or ch.get("y") is not None for ch in tspans)
            if has_pos_tspan:
                head_txt = (elem.text or "").strip()
                if head_txt:
                    px, py = _apply_mat(cur_mat, (tx, ty))
                    texts.append((px, py, head_txt))
                for ch in tspans:
                    ch_txt = "".join(ch.itertext()).strip()
                    if ch_txt:
                        ctx = _parse_svg_length(ch.get("x"), vw)[0] if ch.get("x") is not None else tx
                        cty = _parse_svg_length(ch.get("y"), vh)[0] if ch.get("y") is not None else ty
                        px, py = _apply_mat(cur_mat, (ctx or 0.0, cty or 0.0))
                        texts.append((px, py, ch_txt))
            else:
                txt = "".join(elem.itertext()).strip()
                if txt:
                    px, py = _apply_mat(cur_mat, (tx, ty))
                    texts.append((px, py, txt))

        elif tag == "image":
            x = _parse_svg_length(elem.get("x"), vw)[0] or 0.0
            y = _parse_svg_length(elem.get("y"), vh)[0] or 0.0
            iw_i = _parse_svg_length(elem.get("width"), vw)[0] or vw
            ih_i = _parse_svg_length(elem.get("height"), vh)[0] or vh
            href = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href") or ""
            m_data = re.match(r"^data:image/[^;]+;base64,(.+)$", href.strip(), flags=re.IGNORECASE | re.DOTALL)
            if m_data:
                try:
                    raw_img = base64.b64decode(m_data.group(1))
                    c1 = _apply_mat(cur_mat, (x, y))
                    c2 = _apply_mat(cur_mat, (x + iw_i, y + ih_i))
                    embedded_images.append((min(c1[0], c2[0]), min(c1[1], c2[1]), max(c1[0], c2[0]), max(c1[1], c2[1]), raw_img))
                except Exception:
                    pass

        for child in elem:
            _walk(child, cur_mat, allow_def=allow_def, use_depth=use_depth)

    try:
        _walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"File SVG chứa thuộc tính hoặc tọa độ không hợp lệ: {exc}") from exc
    return {
        "viewBox": (vx0, vy0, vw, vh),
        "phys_size_m": (phys_w_m, phys_h_m),
        "rects": rects,
        "lines": lines,
        "closed_polys": closed_polys,
        "arc_boxes": arc_boxes,
        "texts": texts,
        "embedded_images": embedded_images,
    }


def _render_svg_opencv_fallback(scene: dict[str, Any], bounds: tuple[float, float, float, float], max_long_edge: int = 1280) -> np.ndarray:
    bx0, by0, bx1, by1 = bounds
    span_x = max(1.0, bx1 - bx0)
    span_y = max(1.0, by1 - by0)
    if span_x >= span_y:
        iw = max_long_edge
        ih = max(160, int(round(max_long_edge * (span_y / span_x))))
    else:
        ih = max_long_edge
        iw = max(160, int(round(max_long_edge * (span_x / span_y))))
    canvas = np.full((ih, iw, 3), 255, dtype=np.uint8)

    def to_px(pt: tuple[float, float]) -> tuple[int, int]:
        return (
            int(round(((pt[0] - bx0) / span_x) * (iw - 1))),
            int(round(((pt[1] - by0) / span_y) * (ih - 1))),
        )

    for rx0, ry0, rx1, ry1, _, _ in scene["rects"]:
        cv2.rectangle(canvas, to_px((rx0, ry0)), to_px((rx1, ry1)), (30, 30, 30), 2)
    for p1, p2, _ in scene["lines"]:
        cv2.line(canvas, to_px(p1), to_px(p2), (30, 30, 30), 2, lineType=cv2.LINE_AA)
    for poly in scene["closed_polys"]:
        pts = np.array([to_px(p) for p in poly], dtype=np.int32)
        cv2.polylines(canvas, [pts], True, (30, 30, 30), 2, lineType=cv2.LINE_AA)
    return canvas


def render_svg_preview_bgr(raw: bytes, max_long_edge: int = 1280, clip_box_vb: tuple[float, float, float, float] | None = None) -> np.ndarray:
    root = _safe_parse_svg_xml(raw)
    scene = _extract_svg_scene(root)
    vx0, vy0, vw, vh = scene["viewBox"]
    try:
        with fitz.open(stream=raw, filetype="svg") as doc:
            page = doc[0]
            pr = page.rect
            clip_r = pr
            if clip_box_vb is not None:
                cx0, cy0, cx1, cy1 = clip_box_vb
                fx0 = pr.x0 + ((cx0 - vx0) / max(1e-6, vw)) * pr.width
                fy0 = pr.y0 + ((cy0 - vy0) / max(1e-6, vh)) * pr.height
                fx1 = pr.x0 + ((cx1 - vx0) / max(1e-6, vw)) * pr.width
                fy1 = pr.y0 + ((cy1 - vy0) / max(1e-6, vh)) * pr.height
                cand = fitz.Rect(fx0, fy0, fx1, fy1) & pr
                if not cand.is_empty and cand.width >= 2 and cand.height >= 2:
                    clip_r = cand
            long_pt = max(1.0, float(max(clip_r.width, clip_r.height)))
            zoom = min(4.0, float(max_long_edge) / long_pt)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip_r, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    except Exception:
        bounds = clip_box_vb if clip_box_vb else (vx0, vy0, vx0 + vw, vy0 + vh)
        return _render_svg_opencv_fallback(scene, bounds, max_long_edge=max_long_edge)


def _parse_svg(
    raw: bytes,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    prefer_offline: bool = False,
    crop_box: dict[str, float] | None = None,
    vision_tier: str = "standard",
    cancel_event: Any = None,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    if progress_cb:
        progress_cb("parse", 15, "Đang đọc đồ họa vector từ file SVG…")
    root = _safe_parse_svg_xml(raw)
    scene = _extract_svg_scene(root)
    vx0, vy0, vw, vh = scene["viewBox"]

    if crop_box:
        ax0 = vx0 + crop_box["x0"] * vw
        ay0 = vy0 + crop_box["y0"] * vh
        ax1 = vx0 + crop_box["x1"] * vw
        ay1 = vy0 + crop_box["y1"] * vh
    else:
        ax0, ay0, ax1, ay1 = vx0, vy0, vx0 + vw, vy0 + vh
    aw = max(1.0, ax1 - ax0)
    ah = max(1.0, ay1 - ay0)
    active_area = aw * ah

    # Route SVG with large embedded raster <image> to raster pipeline
    img_cov = 0.0
    best_emb_bytes: bytes | None = None
    best_emb_area = 0.0
    for ix0, iy0, ix1, iy1, raw_img in scene["embedded_images"]:
        ox = max(0.0, min(ax1, ix1) - max(ax0, ix0))
        oy = max(0.0, min(ay1, iy1) - max(ay0, iy0))
        ia = ox * oy
        img_cov += ia / active_area
        if ia > best_emb_area:
            best_emb_area = ia
            best_emb_bytes = raw_img

    clip_geom = shapely_box(ax0, ay0, ax1, ay1)
    rects = [r for r in scene["rects"] if not (r[2] < ax0 or r[0] > ax1 or r[3] < ay0 or r[1] > ay1)]
    lines: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for seg_p1, seg_p2, seg_sw in scene["lines"]:
        if (ax0 <= seg_p1[0] <= ax1 and ay0 <= seg_p1[1] <= ay1) and (ax0 <= seg_p2[0] <= ax1 and ay0 <= seg_p2[1] <= ay1):
            lines.append((seg_p1, seg_p2, seg_sw))
        else:
            inter = LineString([seg_p1, seg_p2]).intersection(clip_geom)
            if not inter.is_empty and inter.geom_type == "LineString" and inter.length > 1.0:
                cs = list(inter.coords)
                lines.append(((float(cs[0][0]), float(cs[0][1])), (float(cs[-1][0]), float(cs[-1][1])), seg_sw))
    closed_polys = [p for p in scene["closed_polys"] if any(ax0 <= pt[0] <= ax1 and ay0 <= pt[1] <= ay1 for pt in p)]
    arc_boxes = [ab for ab in scene["arc_boxes"] if not (ab[2] < ax0 or ab[0] > ax1 or ab[3] < ay0 or ab[1] > ay1)]
    texts = [(tx, ty, txt) for tx, ty, txt in scene["texts"] if ax0 <= tx <= ax1 and ay0 <= ty <= ay1]

    if img_cov >= 0.35 or (not rects and len(lines) < 4 and not closed_polys):
        from .raster import _parse_raster_image

        if best_emb_bytes is not None and not crop_box and len(scene["embedded_images"]) == 1 and img_cov >= 0.65:
            return _parse_raster_image(
                best_emb_bytes,
                "image/png",
                name,
                width_override,
                height_override,
                ceiling_height,
                calibration_line=calibration_line,
                prefer_offline=prefer_offline,
                vision_tier=vision_tier,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )
        img_bgr = render_svg_preview_bgr(raw, max_long_edge=1650, clip_box_vb=(ax0, ay0, ax1, ay1) if crop_box else None)
        ok, enc = cv2.imencode(".png", img_bgr)
        if ok:
            return _parse_raster_image(
                enc.tobytes(),
                "image/png",
                name,
                width_override,
                height_override,
                ceiling_height,
                calibration_line=calibration_line,
                prefer_offline=prefer_offline,
                vision_tier=vision_tier,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )

    if progress_cb:
        progress_cb("parse", 30, "Đang trích xuất tường & phòng từ SVG…")

    non_frame_rects = [
        r for r in rects if not ((r[2] - r[0]) >= aw * 0.92 and (r[3] - r[1]) >= ah * 0.92)
    ]
    building_rects = (
        non_frame_rects
        if any((r[2] - r[0]) * (r[3] - r[1]) >= aw * ah * 0.12 for r in non_frame_rects)
        else rects
    )

    poly_lines_vb: list[LineString] = []
    for x0, y0, x1, y1, _, _ in building_rects:
        if (x1 - x0) * (y1 - y0) >= aw * ah * 0.04:
            poly_lines_vb.append(LineString([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]))
    for p in closed_polys:
        poly_lines_vb.append(LineString(p + [p[0]]))
    for a, b, _ in lines:
        if math.hypot(b[0] - a[0], b[1] - a[1]) >= min(aw, ah) * 0.06:
            poly_lines_vb.append(LineString([a, b]))

    outer_poly_vb: list[tuple[float, float]] | None = None
    if poly_lines_vb:
        try:
            faces = list(polygonize(unary_union(poly_lines_vb)))
            big_faces = [f for f in faces if f.area >= aw * ah * 0.05]
            if big_faces:
                merged = unary_union(big_faces)
                if isinstance(merged, MultiPolygon) and merged.geoms:
                    merged = max(merged.geoms, key=lambda g: g.area)
                if isinstance(merged, Polygon) and not merged.is_empty:
                    outer_poly_vb = [(float(x), float(y)) for x, y in list(merged.exterior.coords)[:-1]]
        except Exception:
            outer_poly_vb = None

    outer_rect: tuple[float, float, float, float] | None = None
    if outer_poly_vb and len(outer_poly_vb) >= 3:
        ox0 = min(p[0] for p in outer_poly_vb)
        oy0 = min(p[1] for p in outer_poly_vb)
        ox1 = max(p[0] for p in outer_poly_vb)
        oy1 = max(p[1] for p in outer_poly_vb)
        if building_rects:
            cand_r = max(building_rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
            if abs((cand_r[2] - cand_r[0]) * (cand_r[3] - cand_r[1]) - Polygon(outer_poly_vb).area) < 0.05 * aw * ah:
                outer_rect = cand_r[:4]
    elif building_rects:
        outer_r = max(building_rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        ox0, oy0, ox1, oy1 = outer_r[:4]
        outer_rect = (ox0, oy0, ox1, oy1)
        outer_poly_vb = [(ox0, oy0), (ox1, oy0), (ox1, oy1), (ox0, oy1)]
    else:
        all_pts = [pt for a, b, _ in lines for pt in (a, b)] + [pt for p in closed_polys for pt in p]
        if not all_pts:
            raise ValueError("File SVG không chứa hình học 2D hợp lệ.")
        ox0 = min(p[0] for p in all_pts)
        oy0 = min(p[1] for p in all_pts)
        ox1 = max(p[0] for p in all_pts)
        oy1 = max(p[1] for p in all_pts)
        outer_poly_vb = [(ox0, oy0), (ox1, oy0), (ox1, oy1), (ox0, oy1)]

    span_w = max(1.0, ox1 - ox0)
    span_h = max(1.0, oy1 - oy0)

    # Dimensions from text & optional calibrationLine / physical SVG units
    top_e: list[tuple[float, float, float]] = []
    bot_e: list[tuple[float, float, float]] = []
    left_e: list[tuple[float, float, float]] = []
    right_e: list[tuple[float, float, float]] = []
    all_dims: list[float] = []
    ocr_like: list[dict[str, Any]] = []
    for tx, ty, txt in texts:
        ocr_like.append({"text": txt, "x0": tx - 5, "y0": ty - 5, "x1": tx + 5, "y1": ty + 5, "cx": tx, "cy": ty})
        val = _parse_dim_value(txt)
        if val is None or not (1.0 <= val <= 150.0):
            continue
        all_dims.append(val)
        if ty < oy0 + span_h * 0.14:
            top_e.append((tx, ty, val))
        elif ty > oy1 - span_h * 0.14:
            bot_e.append((tx, ty, val))
        elif tx < ox0 + span_w * 0.14:
            left_e.append((ty, tx, val))
        elif tx > ox1 - span_w * 0.14:
            right_e.append((ty, tx, val))

    h_cands = [v for v in (cluster_margin_dimension_chains(top_e, span_h, span_w), cluster_margin_dimension_chains(bot_e, span_h, span_w)) if v is not None]
    v_cands = [v for v in (cluster_margin_dimension_chains(left_e, span_w, span_h), cluster_margin_dimension_chains(right_e, span_w, span_h)) if v is not None]
    ocr_w = max(h_cands) if h_cands else (max(all_dims) if all_dims and not v_cands else None)
    ocr_h = max(v_cands) if v_cands else None

    phys_w_m, phys_h_m = scene["phys_size_m"]
    m_per_vb: float | None = None
    if calibration_line and float(calibration_line.get("meters", 0)) > 0:
        dx_vb = (float(calibration_line["x2"]) - float(calibration_line["x1"])) * aw
        dy_vb = (float(calibration_line["y2"]) - float(calibration_line["y1"])) * ah
        vb_dist = max(1.0, math.hypot(dx_vb, dy_vb))
        m_per_vb = float(calibration_line["meters"]) / vb_dist
    elif phys_w_m and phys_h_m and not ocr_w and not ocr_h:
        m_per_vb = phys_w_m / max(1.0, vw)

    area_m2 = _extract_area_m2_from_ocr(ocr_like, texts)
    poly_fill = (Polygon(outer_poly_vb).area / max(1.0, span_w * span_h)) if outer_poly_vb and len(outer_poly_vb) >= 3 else 1.0
    width_m, height_m, scale_ok, dim_warnings = resolve_dimensions(
        span_w=span_w,
        span_h=span_h,
        width_override=width_override,
        height_override=height_override,
        m_per_unit=m_per_vb,
        ocr_w=ocr_w,
        ocr_h=ocr_h,
        area_m2=area_m2,
        footprint_fill=poly_fill,
        default_width_m=10.0,
    )

    floor_poly: list[list[float]] | None = None
    if outer_poly_vb and len(outer_poly_vb) >= 3:
        floor_poly = [[_round2(((px - ox0) / span_w) * width_m), _round2(((py - oy0) / span_h) * height_m)] for px, py in outer_poly_vb]

    obstacles: list[dict[str, Any]] = []
    svg_wall_segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    outer_m = floor_poly if floor_poly else [[0.0, 0.0], [width_m, 0.0], [width_m, height_m], [0.0, height_m]]
    outer_edges_m = [(outer_m[i], outer_m[(i + 1) % len(outer_m)]) for i in range(len(outer_m))]

    def _svg_on_outer(ax: float, ay: float, bx: float, by: float) -> bool:
        dx, dy = bx - ax, by - ay
        slen = math.hypot(dx, dy)
        if slen < 1e-6:
            return True
        ux, uy = dx / slen, dy / slen
        mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
        return any(
            abs(ux * ((eb[0] - ea[0]) / max(1e-6, math.hypot(eb[0] - ea[0], eb[1] - ea[1]))) + uy * ((eb[1] - ea[1]) / max(1e-6, math.hypot(eb[0] - ea[0], eb[1] - ea[1])))) >= 0.96
            and LineString([ea, eb]).distance(LineString([(ax, ay), (bx, by)])) <= 0.08
            and -0.05 <= ((mx - ea[0]) * ((eb[0] - ea[0]) / max(1e-6, math.hypot(eb[0] - ea[0], eb[1] - ea[1]))) + (my - ea[1]) * ((eb[1] - ea[1]) / max(1e-6, math.hypot(eb[0] - ea[0], eb[1] - ea[1])))) / max(1e-6, math.hypot(eb[0] - ea[0], eb[1] - ea[1])) <= 1.05
            for ea, eb in outer_edges_m
        )

    def _append_svg_wall_edge(ax: float, ay: float, bx: float, by: float) -> None:
        seg_len = math.hypot(bx - ax, by - ay)
        if seg_len < 0.60 or _svg_on_outer(ax, ay, bx, by):
            return
        mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
        ux, uy = (bx - ax) / seg_len, (by - ay) / seg_len
        for wa, wb, _ in svg_wall_segs:
            wlen = math.hypot(wb[0] - wa[0], wb[1] - wa[1])
            if wlen >= 1e-4 and abs(ux * ((wb[0] - wa[0]) / wlen) + uy * ((wb[1] - wa[1]) / wlen)) >= 0.96:
                if LineString([wa, wb]).distance(Point(mx, my)) <= 0.12:
                    return
        svg_wall_segs.append(((ax, ay), (bx, by), 0.15))
        obstacles.append({
            "name": "Partition Wall",
            "type": "shelf",
            "fixture": "partition",
            "x": mx - seg_len * 0.5,
            "y": my - 0.075,
            "w": seg_len,
            "h": 0.15,
            "elev": ceiling_height,
            "angle": math.degrees(math.atan2(by - ay, bx - ax)) % 360.0,
        })

    for idx_r, (rx0_p, ry0_p, rx1_p, ry1_p, _, has_fill) in enumerate(building_rects):
        if outer_rect and (rx0_p, ry0_p, rx1_p, ry1_p) == outer_rect:
            continue
        ow = ((rx1_p - rx0_p) / span_w) * width_m
        oh = ((ry1_p - ry0_p) / span_h) * height_m
        if (ow < 0.20 and oh < 0.20) or (ow > width_m * 0.85 and oh > height_m * 0.85):
            continue
        ox = ((rx0_p - ox0) / span_w) * width_m
        oy = ((ry0_p - oy0) / span_h) * height_m
        if ox < -0.1 or oy < -0.1 or (ox + ow) > width_m + 0.1 or (oy + oh) > height_m + 0.1:
            continue
        if max(ow, oh) >= 0.85 and min(ow, oh) <= 0.35:
            obstacles.append({"name": "Partition Wall", "type": "shelf", "fixture": "partition", "x": ox, "y": oy, "w": ow, "h": oh, "elev": ceiling_height})
            if ow >= oh:
                svg_wall_segs.append(((ox, oy + oh * 0.5), (ox + ow, oy + oh * 0.5), max(0.15, oh)))
            else:
                svg_wall_segs.append(((ox + ow * 0.5, oy), (ox + ow * 0.5, oy + oh), max(0.15, ow)))
        else:
            inside_txts = [
                txt for tx, ty, txt in texts
                if (rx0_p - 4.0) <= tx <= (rx1_p + 4.0) and (ry0_p - 4.0) <= ty <= (ry1_p + 4.0) and _parse_dim_value(txt) is None
            ]
            lbl_str = " / ".join(dict.fromkeys(inside_txts)) if inside_txts else ""
            cls = _classify_label(lbl_str) if lbl_str else None
            room_hint = (
                classify_room_zone([], ow * oh, inside_txts, 0, max(1.0, width_m * height_m))[0]
                if inside_txts
                else "other"
            )
            area_r_vb = max(1e-6, (rx1_p - rx0_p) * (ry1_p - ry0_p))
            inner_count = sum(
                1 for j_r, (jx0, jy0, jx1, jy1, _, _) in enumerate(building_rects)
                if j_r != idx_r
                and (jx1 - jx0) * (jy1 - jy0) < 0.7 * area_r_vb
                and (jx0 >= rx0_p - 2.0 and jx1 <= rx1_p + 2.0 and jy0 >= ry0_p - 2.0 and jy1 <= ry1_p + 2.0)
                and (jx1 - jx0) > 4.0 and (jy1 - jy0) > 4.0
            )
            is_room_rect = (
                (min(ow, oh) >= 1.2 and ow * oh >= 2.0 and room_hint != "other")
                or (min(ow, oh) >= 1.5 and ow * oh >= 4.0 and inner_count >= 1)
                or (not has_fill and cls is None and not lbl_str and min(ow, oh) >= 1.8 and ow * oh >= 6.0)
            )
            if is_room_rect:
                corners_m = [(ox, oy), (ox + ow, oy), (ox + ow, oy + oh), (ox, oy + oh)]
                for k_c in range(4):
                    _append_svg_wall_edge(
                        corners_m[k_c][0], corners_m[k_c][1],
                        corners_m[(k_c + 1) % 4][0], corners_m[(k_c + 1) % 4][1],
                    )
            elif cls and cls[0] == "pos":
                obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "pos", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.1})
            elif cls and cls[1]:
                obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": cls[1], "x": ox, "y": oy, "w": ow, "h": oh, "elev": DEFAULT_ELEV.get(cls[1], 1.45)})
            else:
                obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "gondola", "x": ox, "y": oy, "w": ow, "h": oh, "elev": 1.45})

    for (lx0, ly0), (lx1, ly1), _ in lines:
        ax, ay = ((lx0 - ox0) / span_w) * width_m, ((ly0 - oy0) / span_h) * height_m
        bx, by = ((lx1 - ox0) / span_w) * width_m, ((ly1 - oy0) / span_h) * height_m
        if max(ax, bx) < -0.05 or min(ax, bx) > width_m + 0.05 or max(ay, by) < -0.05 or min(ay, by) > height_m + 0.05:
            continue
        _append_svg_wall_edge(ax, ay, bx, by)

    svg_doors: list[dict[str, Any]] = []
    wall_targets = outer_edges_m + [(a, b) for a, b, _ in svg_wall_segs]
    for cx0, cy0, cx1, cy1 in arc_boxes:
        ax0, ay0 = ((cx0 - ox0) / span_w) * width_m, ((cy0 - oy0) / span_h) * height_m
        ax1, ay1 = ((cx1 - ox0) / span_w) * width_m, ((cy1 - oy0) / span_h) * height_m
        dw_m, dh_m = abs(ax1 - ax0), abs(ay1 - ay0)
        if not (0.55 <= max(dw_m, dh_m) <= 2.2):
            continue
        mcx, mcy = (ax0 + ax1) * 0.5, (ay0 + ay1) * 0.5
        best_wall = None
        best_d = 0.65
        for ea, eb in wall_targets:
            d = LineString([ea, eb]).distance(Point(mcx, mcy))
            if d < best_d:
                best_d = d
                best_wall = (ea, eb)
        if best_wall is None:
            continue
        ea, eb = best_wall
        is_horiz = abs(eb[0] - ea[0]) >= abs(eb[1] - ea[1])
        leaf = max(dw_m, dh_m)
        if any(math.hypot((d["x"] + d["w"] * 0.5) - mcx, (d["y"] + d["h"] * 0.5) - mcy) < 0.8 for d in svg_doors):
            continue
        if is_horiz:
            ey = (ea[1] + eb[1]) * 0.5
            d_obj = {"name": "Door", "type": "entrance", "x": mcx - leaf * 0.5, "y": ey - 0.1, "w": leaf, "h": 0.2, "elev": 2.2, "angle": 0.0}
        else:
            ex = (ea[0] + eb[0]) * 0.5
            d_obj = {"name": "Door", "type": "entrance", "x": ex - leaf * 0.5, "y": mcy - 0.1, "w": leaf, "h": 0.2, "elev": 2.2, "angle": 90.0}
        obstacles.append(d_obj)
        svg_doors.append(d_obj)

    svg_rooms: list[dict[str, Any]] | None = None
    if svg_wall_segs or floor_poly:
        svg_rw = max(1, int(round(width_m * 100.0)))
        svg_rh = max(1, int(round(height_m * 100.0)))
        svg_words = [
            (((tx - ox0) / span_w) * width_m * 100.0, ((ty - oy0) / span_h) * height_m * 100.0, txt)
            for tx, ty, txt in texts
        ]
        svg_rooms = polygonize_rooms_from_wall_graph(
            svg_wall_segs, floor_poly, svg_doors, svg_words, 0, 0, svg_rw, svg_rh, width_m, height_m
        )

    underlay_bgr = render_svg_preview_bgr(raw, max_long_edge=1500, clip_box_vb=(ox0, oy0, ox1, oy1))
    underlay_url, u_w, u_h = encode_preview_jpeg(underlay_bgr, max_long_edge=1500, quality=82)

    warnings = list(dim_warnings) if not scale_ok else []
    draft = normalize_layout_draft(
        name=name,
        width_m=width_m,
        height_m=height_m,
        ceiling_height=ceiling_height,
        floor_polygon=floor_poly,
        obstacles=obstacles,
        mode="local-svg",
        confidence=0.84,
        warnings=warnings,
        underlay_data_url=underlay_url,
        rooms=svg_rooms,
    )

    needs_vision = (
        not scale_ok
        or any(not o.get("name") for o in draft["layout"].get("obstacles", []))
        or any(
            rm.get("kind") == "other" or str(rm.get("name") or "").startswith("Room ")
            for rm in (draft["layout"].get("rooms") or [])
        )
    )
    if not prefer_offline and os.getenv("GEMINI_API_KEY", "").strip() and needs_vision:
        underlay_jpeg = base64.b64decode(underlay_url.split(",", 1)[1])
        gray_u = cv2.cvtColor(underlay_bgr, cv2.COLOR_BGR2GRAY)
        if gray_u.shape[1] != u_w or gray_u.shape[0] != u_h:
            gray_u = cv2.resize(gray_u, (u_w, u_h), interpolation=cv2.INTER_AREA)
        bg_med = float(np.median(gray_u)) if gray_u.size else 255.0
        if bg_med < 120.0:
            ink_mask = np.where(gray_u > bg_med + 25.0, np.uint8(255), np.uint8(0))
        else:
            ink_mask = np.where(gray_u < 235, np.uint8(255), np.uint8(0))
        for tx, ty, txt in texts:
            px = int(round(((tx - ox0) / span_w) * u_w))
            py = int(round(((ty - oy0) / span_h) * u_h))
            half_w = max(14, len(txt) * 7)
            half_h = 16
            x0_t, y0_t = max(0, px - half_w), max(0, py - half_h)
            x1_t, y1_t = min(u_w, px + half_w), min(u_h, py + half_h)
            if x1_t > x0_t and y1_t > y0_t:
                ink_mask[y0_t:y1_t, x0_t:x1_t] = 0
        ink_mask = cv2.dilate(ink_mask, np.ones((3, 3), np.uint8), iterations=1)

        refined = _try_cloud_vision_refine(
            underlay_jpeg,
            "image/jpeg",
            draft,
            ceiling_height,
            ink_mask=ink_mask,
            scale_confident=scale_ok,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if refined:
            ref_w = float(refined.get("widthM") or draft["layout"]["widthM"])
            ref_h = float(refined.get("heightM") or draft["layout"]["heightM"])
            ref_poly = refined.get("floorPolygon") or draft["layout"].get("floorPolygon")
            ref_obs = refined.get("obstacles", draft["layout"].get("obstacles", []))
            ref_rooms = refined.get("rooms", draft["layout"].get("rooms"))
            ref_warnings = list(warnings)
            if not scale_ok and (abs(ref_w - width_m) > 0.05 or abs(ref_h - height_m) > 0.05):
                ref_warnings = [
                    f"Đã ước lượng tỷ lệ qua Gemini Vision ({ref_w:.2f} × {ref_h:.2f} m)."
                ]
            if progress_cb:
                progress_cb("finalize", 100, "Hoàn tất chuyển đổi bản vẽ SVG + Vision.")
            return normalize_layout_draft(
                name=name,
                width_m=ref_w,
                height_m=ref_h,
                ceiling_height=ceiling_height,
                floor_polygon=ref_poly,
                obstacles=ref_obs,
                mode="hybrid-svg+vision",
                confidence=0.90,
                warnings=ref_warnings,
                underlay_data_url=underlay_url,
                rooms=ref_rooms,
            )

    if progress_cb:
        progress_cb("finalize", 100, "Hoàn tất chuyển đổi bản vẽ SVG.")
    return draft
