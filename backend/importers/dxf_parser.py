"""Robust DXF parser: binary & codepage loading, spatial clustering, double-wall pairing, open-wall polygonize."""

from __future__ import annotations

import math
import os
import tempfile
from typing import Any, Callable

import cv2
import ezdxf
from ezdxf import path as ezdxf_path
from ezdxf import recover as ezdxf_recover
import numpy as np
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import polygonize, unary_union

from .classify import (
    classify_dxf_layer_or_label,
    classify_room_zone,
    is_annotation_layer,
    is_door_layer,
    is_partition_layer,
    is_room_layer,
    is_wall_layer,
)
from .ingest import encode_preview_jpeg
from .normalize import DEFAULT_ELEV, _round2, normalize_layout_draft
from .scale import resolve_dimensions
from .wall_graph import polygonize_rooms_from_wall_graph


def _dxf_unit_scale(doc: ezdxf.document.Drawing, raw_pts: list[tuple[float, float]]) -> float:
    units = int(doc.header.get("$INSUNITS", 0))
    if units == 1:
        return 0.0254  # inches -> m
    if units == 2:
        return 0.3048  # feet -> m
    if units == 4:
        return 0.001   # mm -> m
    if units == 5:
        return 0.01    # cm -> m
    if units == 6:
        return 1.0     # m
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


def _load_dxf_document(raw: bytes) -> ezdxf.document.Drawing:
    if not raw:
        raise ValueError("File DXF rỗng.")
    is_binary = raw.lstrip().startswith(b"AutoCAD Binary DXF")
    if not is_binary:
        for enc in ("utf-8", "cp1252", "cp1251", "latin-1"):
            try:
                text = raw.decode(enc)
                return ezdxf.read(ezdxf.io.StringIO(text) if hasattr(ezdxf, "io") else __import__("io").StringIO(text))
            except UnicodeDecodeError:
                continue
            except ezdxf.DXFError:
                break
            except Exception:
                break

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as tf:
            tf.write(raw)
            tmp_path = tf.name
        try:
            return ezdxf.readfile(tmp_path)
        except ezdxf.DXFError:
            doc, _ = ezdxf_recover.readfile(tmp_path)
            return doc
    except Exception as exc:
        raise ValueError("File DXF không hợp lệ hoặc bị hỏng.") from exc
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _pop_closing_vertex(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = list(pts)
    while len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) < 1e-3:
        out.pop()
    return out


def _extract_dxf_geometry(doc: ezdxf.document.Drawing) -> dict[str, Any]:
    msp = doc.modelspace()
    closed_loops: list[tuple[str, list[tuple[float, float]]]] = []
    segments: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    door_arcs: list[dict[str, Any]] = []
    door_inserts: list[dict[str, Any]] = []
    text_ents: list[tuple[tuple[float, float], str]] = []
    all_pts: list[tuple[float, float]] = []
    virtual_budget = [3500]

    def _flatten_entity(ent: Any) -> list[tuple[float, float]]:
        try:
            p = ezdxf_path.make_path(ent)
            bb = p.control_vertices()
            if not bb:
                return []
            xs = [float(v.x) for v in bb]
            ys = [float(v.y) for v in bb]
            span = max(1e-3, max(max(xs) - min(xs), max(ys) - min(ys)))
            sag = max(1e-3, span * 0.015)
            pts = [(float(v.x), float(v.y)) for v in p.flattening(sag)]
            if len(pts) > 96:
                step = len(pts) / 96.0
                pts = [pts[int(i * step)] for i in range(96)]
            return pts
        except Exception:
            return []

    def _collect_entity(ent: Any, layer_override: str | None = None, depth: int = 0) -> None:
        etype = ent.dxftype()
        layer = (layer_override or getattr(ent.dxf, "layer", "") or "").upper()

        if etype == "LWPOLYLINE":
            has_bulge = False
            try:
                raw_pts_b = list(ent.get_points("xyb"))
                has_bulge = any(abs(float(p[2])) > 1e-4 for p in raw_pts_b)
                pts = _flatten_entity(ent) if has_bulge else [(float(p[0]), float(p[1])) for p in raw_pts_b]
            except Exception:
                pts = []
            is_closed = bool(ent.closed or (len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3))
            pts = _pop_closing_vertex(pts)
            if len(pts) >= 2:
                all_pts.extend(pts)
                if is_closed and len(pts) >= 3:
                    closed_loops.append((layer, pts))
                else:
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))

        elif etype == "POLYLINE":
            try:
                pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in ent.vertices]
            except Exception:
                pts = []
            is_closed = bool(getattr(ent, "is_closed", False) or (len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3))
            pts = _pop_closing_vertex(pts)
            if len(pts) >= 2:
                all_pts.extend(pts)
                if is_closed and len(pts) >= 3:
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
                pts = [
                    (cx_c + r * math.cos(2.0 * math.pi * k / 16.0), cy_c + r * math.sin(2.0 * math.pi * k / 16.0))
                    for k in range(16)
                ]
                all_pts.extend(pts)
                closed_loops.append((layer, pts))

        elif etype == "ARC":
            c = ent.dxf.center
            r = float(ent.dxf.radius)
            cx_a, cy_a = float(c.x), float(c.y)
            sa = float(getattr(ent.dxf, "start_angle", 0.0))
            ea = float(getattr(ent.dxf, "end_angle", 90.0))
            if is_door_layer(layer) and r > 0:
                door_arcs.append({
                    "cx": cx_a, "cy": cy_a, "radius": r, "start_angle": sa, "end_angle": ea, "layer": layer
                })
                all_pts.append((cx_a, cy_a))
            else:
                pts = _flatten_entity(ent)
                if len(pts) >= 2:
                    all_pts.extend(pts)
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))

        elif etype in ("SPLINE", "ELLIPSE"):
            pts = _flatten_entity(ent)
            if len(pts) >= 2:
                is_closed = len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-3
                pts = _pop_closing_vertex(pts)
                all_pts.extend(pts)
                if is_closed and len(pts) >= 3:
                    closed_loops.append((layer, pts))
                else:
                    for i in range(len(pts) - 1):
                        segments.append((layer, pts[i], pts[i + 1]))

        elif etype == "INSERT":
            bname = (ent.dxf.name or "").upper()
            ins = ent.dxf.insert
            pt = (float(ins.x), float(ins.y))
            all_pts.append(pt)
            comb_layer = f"{layer} {bname}".strip()
            if is_door_layer(comb_layer):
                rot = float(getattr(ent.dxf, "rotation", 0.0))
                xs_b: list[float] = []
                ys_b: list[float] = []
                try:
                    for sub in ent.virtual_entities():
                        st = sub.dxftype()
                        if st == "LINE":
                            xs_b.extend([float(sub.dxf.start.x), float(sub.dxf.end.x)])
                            ys_b.extend([float(sub.dxf.start.y), float(sub.dxf.end.y)])
                        elif st == "ARC":
                            r_a = float(sub.dxf.radius)
                            acx = float(sub.dxf.center.x)
                            acy = float(sub.dxf.center.y)
                            sa = float(getattr(sub.dxf, "start_angle", 0.0))
                            ea = float(getattr(sub.dxf, "end_angle", 90.0))
                            if ea <= sa:
                                ea += 360.0
                            for k in range(9):
                                ang_k = math.radians(sa + (ea - sa) * (k / 8.0))
                                xs_b.append(acx + r_a * math.cos(ang_k))
                                ys_b.append(acy + r_a * math.sin(ang_k))
                except Exception:
                    pass
                door_inserts.append({
                    "cx": (min(xs_b) + max(xs_b)) * 0.5 if xs_b else pt[0],
                    "cy": (min(ys_b) + max(ys_b)) * 0.5 if ys_b else pt[1],
                    "span_x": (max(xs_b) - min(xs_b)) if xs_b else 0.0,
                    "span_y": (max(ys_b) - min(ys_b)) if ys_b else 0.0,
                    "xscale": abs(float(getattr(ent.dxf, "xscale", 1.0))),
                    "rotation": rot,
                    "layer": comb_layer,
                })
            elif depth < 2 and virtual_budget[0] > 0:
                try:
                    for sub in ent.virtual_entities():
                        if virtual_budget[0] <= 0:
                            break
                        virtual_budget[0] -= 1
                        _collect_entity(sub, layer_override=comb_layer, depth=depth + 1)
                except Exception:
                    pass

        elif etype in ("TEXT", "MTEXT"):
            try:
                ins = ent.dxf.insert
                txt_val = ent.dxf.text if etype == "TEXT" else ent.plain_text()
                if txt_val and str(txt_val).strip():
                    pt = (float(ins.x), float(ins.y))
                    text_ents.append((pt, str(txt_val).strip()))
                    all_pts.append(pt)
            except Exception:
                pass

    for ent in msp:
        _collect_entity(ent)

    return {
        "closed_loops": closed_loops,
        "segments": segments,
        "door_arcs": door_arcs,
        "door_inserts": door_inserts,
        "text_ents": text_ents,
        "all_pts": all_pts,
    }


def _dxf_preview_bounds(all_pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    pad_x = max(1e-3, (max_x - min_x) * 0.03)
    pad_y = max(1e-3, (max_y - min_y) * 0.03)
    return min_x - pad_x, min_y - pad_y, max_x + pad_x, max_y + pad_y


def _render_dxf_canvas(
    geom: dict[str, Any],
    bounds: tuple[float, float, float, float],
    max_long_edge: int = 1280,
) -> np.ndarray:
    min_x, min_y, max_x, max_y = bounds
    span_x = max(1e-3, max_x - min_x)
    span_y = max(1e-3, max_y - min_y)
    if span_x >= span_y:
        iw = max_long_edge
        ih = max(160, int(round(max_long_edge * (span_y / span_x))))
    else:
        ih = max_long_edge
        iw = max(160, int(round(max_long_edge * (span_x / span_y))))

    canvas = np.full((ih, iw, 3), 255, dtype=np.uint8)

    def to_px(pt: tuple[float, float]) -> tuple[int, int]:
        px = int(round(((pt[0] - min_x) / span_x) * (iw - 1)))
        py = int(round(((max_y - pt[1]) / span_y) * (ih - 1)))
        return px, py

    for lyr, lp in geom["closed_loops"]:
        pts = np.array([to_px(p) for p in lp], dtype=np.int32)
        thick = 2 if is_wall_layer(lyr) else 1
        col = (25, 25, 25) if is_wall_layer(lyr) else (105, 115, 100)
        cv2.polylines(canvas, [pts], True, col, thick, lineType=cv2.LINE_AA)

    for lyr, p1, p2 in geom["segments"]:
        if is_annotation_layer(lyr):
            continue
        thick = 2 if is_wall_layer(lyr) else 1
        col = (25, 25, 25) if is_wall_layer(lyr) else (130, 130, 130)
        cv2.line(canvas, to_px(p1), to_px(p2), col, thick, lineType=cv2.LINE_AA)

    for da in geom["door_arcs"]:
        cpx = to_px((da["cx"], da["cy"]))
        rpx = max(3, int(round((da["radius"] / span_x) * (iw - 1))))
        cv2.circle(canvas, cpx, rpx, (60, 130, 80), 1, lineType=cv2.LINE_AA)

    for di in geom["door_inserts"]:
        cv2.circle(canvas, to_px((di["cx"], di["cy"])), 5, (60, 130, 80), -1)

    return canvas


def render_dxf_preview_bgr(raw: bytes, max_long_edge: int = 1280) -> np.ndarray:
    doc = _load_dxf_document(raw)
    geom = _extract_dxf_geometry(doc)
    if not geom["all_pts"]:
        raise ValueError("File DXF không chứa hình học 2D hợp lệ.")
    bounds = _dxf_preview_bounds(geom["all_pts"])
    return _render_dxf_canvas(geom, bounds, max_long_edge=max_long_edge)


def _isolate_primary_cluster(
    geom: dict[str, Any],
    scale: float,
) -> dict[str, Any]:
    """Spatially cluster DXF entities and isolate the main architectural floor plan from distant title blocks/legends."""
    items: list[tuple[float, float, float, float, float]] = []  # (cx, cy, w, h, score)
    for lyr, lp in geom["closed_loops"]:
        xs = [p[0] * scale for p in lp]
        ys = [p[1] * scale for p in lp]
        w_m = max(xs) - min(xs)
        h_m = max(ys) - min(ys)
        area = _poly_area(lp) * scale * scale
        wt = max(1.0, area) * (2.5 if is_wall_layer(lyr) else 1.0)
        items.append(((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, w_m, h_m, wt))

    for lyr, p1, p2 in geom["segments"]:
        if is_annotation_layer(lyr):
            continue
        x0, y0 = p1[0] * scale, p1[1] * scale
        x1, y1 = p2[0] * scale, p2[1] * scale
        slen = math.hypot(x1 - x0, y1 - y0)
        if slen < 0.15:
            continue
        wt = slen * (2.5 if is_wall_layer(lyr) else 1.0)
        items.append(((x0 + x1) * 0.5, (y0 + y1) * 0.5, abs(x1 - x0), abs(y1 - y0), wt))

    if len(items) < 2:
        return geom

    # Union-find items whose expanded bounding boxes (by 4.0m gap) intersect
    gap = 4.0
    n = len(items)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    boxes = [
        (cx - w * 0.5 - gap, cy - h * 0.5 - gap, cx + w * 0.5 + gap, cy + h * 0.5 + gap)
        for cx, cy, w, h, _ in items
    ]
    for i in range(n):
        ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, n):
            bx0, by0, bx1, by1 = boxes[j]
            if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
                union(i, j)

    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    if len(clusters) <= 1:
        return geom

    best_cid = max(clusters.keys(), key=lambda c: sum(items[i][4] for i in clusters[c]))
    best_idxs = clusters[best_cid]
    xs_c = [items[i][0] - items[i][2] * 0.5 for i in best_idxs] + [items[i][0] + items[i][2] * 0.5 for i in best_idxs]
    ys_c = [items[i][1] - items[i][3] * 0.5 for i in best_idxs] + [items[i][1] + items[i][3] * 0.5 for i in best_idxs]
    bx0_m, bx1_m = min(xs_c) - 1.0, max(xs_c) + 1.0
    by0_m, by1_m = min(ys_c) - 1.0, max(ys_c) + 1.0

    def in_cluster(pt: tuple[float, float]) -> bool:
        return bx0_m <= pt[0] * scale <= bx1_m and by0_m <= pt[1] * scale <= by1_m

    filtered_loops = [(lyr, lp) for lyr, lp in geom["closed_loops"] if any(in_cluster(p) for p in lp)]
    filtered_segs = [(lyr, p1, p2) for lyr, p1, p2 in geom["segments"] if in_cluster(p1) or in_cluster(p2)]
    filtered_arcs = [da for da in geom["door_arcs"] if in_cluster((da["cx"], da["cy"]))]
    filtered_ins = [di for di in geom["door_inserts"] if in_cluster((di["cx"], di["cy"]))]
    filtered_txt = [(pt, txt) for pt, txt in geom["text_ents"] if in_cluster(pt)]
    filtered_pts = [p for lyr, lp in filtered_loops for p in lp] + [p for _, p1, p2 in filtered_segs for p in (p1, p2)]
    if not filtered_pts:
        return geom
    return {
        "closed_loops": filtered_loops,
        "segments": filtered_segs,
        "door_arcs": filtered_arcs,
        "door_inserts": filtered_ins,
        "text_ents": filtered_txt,
        "all_pts": filtered_pts,
    }


def _pair_double_cavity_walls(
    segs: list[tuple[tuple[float, float], tuple[float, float], float]],
) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    """Pair parallel double-line cavity wall strokes (0.08..0.38m apart) into single centerline partitions."""
    if len(segs) <= 1:
        return segs
    used = [False] * len(segs)
    out: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for i, (a1, b1, t1) in enumerate(segs):
        if used[i]:
            continue
        dx1, dy1 = b1[0] - a1[0], b1[1] - a1[1]
        l1 = math.hypot(dx1, dy1)
        if l1 < 0.25:
            continue
        ux1, uy1 = dx1 / l1, dy1 / l1
        nx1, ny1 = -uy1, ux1
        best_j = -1
        best_sep = 0.0
        best_ov = 0.0
        for j in range(i + 1, len(segs)):
            if used[j]:
                continue
            a2, b2, _ = segs[j]
            dx2, dy2 = b2[0] - a2[0], b2[1] - a2[1]
            l2 = math.hypot(dx2, dy2)
            if l2 < 0.25:
                continue
            if abs(ux1 * (dx2 / l2) + uy1 * (dy2 / l2)) < 0.992:
                continue
            perp_a = (a2[0] - a1[0]) * nx1 + (a2[1] - a1[1]) * ny1
            perp_b = (b2[0] - a1[0]) * nx1 + (b2[1] - a1[1]) * ny1
            if abs(perp_a - perp_b) > 0.08:
                continue
            sep = abs(0.5 * (perp_a + perp_b))
            if not (0.08 <= sep <= 0.38):
                continue
            p_a2 = (a2[0] - a1[0]) * ux1 + (a2[1] - a1[1]) * uy1
            p_b2 = (b2[0] - a1[0]) * ux1 + (b2[1] - a1[1]) * uy1
            ov = min(l1, max(p_a2, p_b2)) - max(0.0, min(p_a2, p_b2))
            if ov >= 0.55 * min(l1, l2) and ov > best_ov:
                best_ov = ov
                best_j = j
                best_sep = sep
        if best_j != -1:
            used[i] = True
            used[best_j] = True
            a2, b2, _ = segs[best_j]
            p_a2 = (a2[0] - a1[0]) * ux1 + (a2[1] - a1[1]) * uy1
            p_b2 = (b2[0] - a1[0]) * ux1 + (b2[1] - a1[1]) * uy1
            mid_perp = 0.5 * ((a2[0] - a1[0]) * nx1 + (a2[1] - a1[1]) * ny1)
            lo_t = min(0.0, p_a2, p_b2)
            hi_t = max(l1, p_a2, p_b2)
            ca = (a1[0] + ux1 * lo_t + nx1 * mid_perp, a1[1] + uy1 * lo_t + ny1 * mid_perp)
            cb = (a1[0] + ux1 * hi_t + nx1 * mid_perp, a1[1] + uy1 * hi_t + ny1 * mid_perp)
            out.append((ca, cb, max(0.15, min(0.35, best_sep))))
        else:
            used[i] = True
            out.append((a1, b1, t1))
    return out


def _parse_dxf(
    raw: bytes,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    calibration_line: dict[str, float] | None = None,
    crop_box: dict[str, float] | None = None,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> dict[str, Any]:
    if progress_cb:
        progress_cb("parse", 15, "Đang đọc thực thể CAD từ file DXF…")
    doc = _load_dxf_document(raw)
    geom = _extract_dxf_geometry(doc)
    if not geom["all_pts"]:
        raise ValueError("File DXF không chứa hình học 2D hợp lệ.")

    preview_bounds = _dxf_preview_bounds(geom["all_pts"])
    pmin_x, pmin_y, pmax_x, pmax_y = preview_bounds
    pspan_x = max(1e-6, pmax_x - pmin_x)
    pspan_y = max(1e-6, pmax_y - pmin_y)

    scale = _dxf_unit_scale(doc, geom["all_pts"])
    warnings: list[str] = []

    if crop_box:
        cx0 = pmin_x + crop_box["x0"] * pspan_x
        cx1 = pmin_x + crop_box["x1"] * pspan_x
        cy_top = pmax_y - crop_box["y0"] * pspan_y
        cy_bot = pmax_y - crop_box["y1"] * pspan_y

        def in_crop(pt: tuple[float, float]) -> bool:
            return cx0 <= pt[0] <= cx1 and cy_bot <= pt[1] <= cy_top

        geom = {
            "closed_loops": [(lyr, lp) for lyr, lp in geom["closed_loops"] if any(in_crop(p) for p in lp)],
            "segments": [(lyr, p1, p2) for lyr, p1, p2 in geom["segments"] if in_crop(p1) or in_crop(p2)],
            "door_arcs": [da for da in geom["door_arcs"] if in_crop((da["cx"], da["cy"]))],
            "door_inserts": [di for di in geom["door_inserts"] if in_crop((di["cx"], di["cy"]))],
            "text_ents": [(pt, txt) for pt, txt in geom["text_ents"] if in_crop(pt)],
            "all_pts": [],
        }
        geom["all_pts"] = [p for _, lp in geom["closed_loops"] for p in lp] + [
            p for _, p1, p2 in geom["segments"] for p in (p1, p2)
        ]
        if not geom["all_pts"]:
            raise ValueError("Vùng cắt DXF không chứa hình học hợp lệ.")
    else:
        geom = _isolate_primary_cluster(geom, scale)

    all_pts = geom["all_pts"]
    min_x = min(p[0] for p in all_pts)
    max_x = max(p[0] for p in all_pts)
    min_y = min(p[1] for p in all_pts)
    max_y = max(p[1] for p in all_pts)

    span_raw_x = max(0.5 / max(1e-6, scale), max_x - min_x)
    span_raw_y = max(0.5 / max(1e-6, scale), max_y - min_y)

    # Compute calibration meters-per-DXF-unit if calibrationLine was provided in cropped/preview coords
    cal_m_per_raw = None
    if calibration_line and float(calibration_line.get("meters", 0)) > 0:
        if crop_box:
            # calibration_line was already remapped to crop_box [0,1] relative to preview_bounds
            cw_dxf = max(1e-6, (crop_box["x1"] - crop_box["x0"]) * pspan_x)
            ch_dxf = max(1e-6, (crop_box["y1"] - crop_box["y0"]) * pspan_y)
            dx_dxf = (float(calibration_line["x2"]) - float(calibration_line["x1"])) * cw_dxf
            dy_dxf = (float(calibration_line["y2"]) - float(calibration_line["y1"])) * ch_dxf
        else:
            dx_dxf = (float(calibration_line["x2"]) - float(calibration_line["x1"])) * pspan_x
            dy_dxf = (float(calibration_line["y2"]) - float(calibration_line["y1"])) * pspan_y
        dist_dxf = max(1e-6, math.hypot(dx_dxf, dy_dxf))
        cal_m_per_raw = float(calibration_line["meters"]) / dist_dxf

    eff_scale = cal_m_per_raw if cal_m_per_raw is not None else scale
    raw_w = span_raw_x * eff_scale
    raw_h = span_raw_y * eff_scale

    target_w, target_h, _, dim_warnings = resolve_dimensions(
        span_w=raw_w,
        span_h=raw_h,
        width_override=width_override,
        height_override=height_override,
        m_per_unit=1.0,
    )
    warnings.extend(dim_warnings)
    sx = target_w / max(1e-6, max_x - min_x) if (max_x - min_x) > 1e-6 else eff_scale
    sy = target_h / max(1e-6, max_y - min_y) if (max_y - min_y) > 1e-6 else eff_scale

    # Flip Y from CAD (+Y up) to OptiCam (+Y down)
    def to_opticam(pt: tuple[float, float]) -> list[float]:
        return [_round2((pt[0] - min_x) * sx), _round2((max_y - pt[1]) * sy)]

    if progress_cb:
        progress_cb("rooms", 55, "Đang dựng đồ thị tường & tách phòng từ DXF…")

    closed_loops = geom["closed_loops"]
    segments = geom["segments"]
    text_ents_m = [(to_opticam(pt), txt) for pt, txt in geom["text_ents"]]

    floor_poly: list[list[float]] | None = None
    outer_idx = -1
    if closed_loops:
        wall_loops = [(i, lp) for i, (lyr, lp) in enumerate(closed_loops) if is_wall_layer(lyr)]
        pool = wall_loops if wall_loops else list(enumerate([lp for _, lp in closed_loops]))
        outer_idx, outer_lp = max(pool, key=lambda pair: _poly_area(pair[1]))
        if len(outer_lp) >= 3 and (_poly_area(outer_lp) * sx * sy) >= 0.25 * target_w * target_h:
            floor_poly = [to_opticam(p) for p in outer_lp]
        else:
            outer_idx = -1

    # Collect interior & structural wall segments first (needed both for open-wall floorPolygon & partitions)
    has_explicit_walls = any(is_partition_layer(lyr) or is_wall_layer(lyr) for lyr, _, _ in segments)
    raw_wall_segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for lyr, p1, p2 in segments:
        is_w = is_partition_layer(lyr) or is_wall_layer(lyr)
        is_anno = is_annotation_layer(lyr)
        a, b = to_opticam(p1), to_opticam(p2)
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if is_anno:
            continue
        if not is_w and (has_explicit_walls or length < 0.75):
            continue
        if length < 0.35:
            continue
        raw_wall_segs.append(((a[0], a[1]), (b[0], b[1]), 0.15))

    paired_wall_segs = _pair_double_cavity_walls(raw_wall_segs)

    # Reconstruct concave floorPolygon from open LINE/LWPOLYLINE/ARC wall graphs if no closed outer loop covered it
    if floor_poly is None and paired_wall_segs:
        try:
            lines = [LineString([a, b]) for a, b, _ in paired_wall_segs]
            faces = list(polygonize(unary_union(lines)))
            if faces:
                merged_floor = unary_union([f for f in faces if f.area >= 0.8])
                if isinstance(merged_floor, MultiPolygon) and merged_floor.geoms:
                    merged_floor = max(merged_floor.geoms, key=lambda g: g.area)
                if isinstance(merged_floor, Polygon) and not merged_floor.is_empty and merged_floor.area >= 2.0:
                    floor_poly = [[_round2(px), _round2(py)] for px, py in list(merged_floor.exterior.coords)[:-1]]
        except Exception:
            pass

    if floor_poly is None:
        floor_poly = [[0.0, 0.0], [_round2(target_w), 0.0], [_round2(target_w), _round2(target_h)], [0.0, _round2(target_h)]]

    floor_geom = Polygon(floor_poly)
    if not floor_geom.is_valid:
        floor_geom = floor_geom.buffer(0)
    if isinstance(floor_geom, MultiPolygon) and floor_geom.geoms:
        floor_geom = max(floor_geom.geoms, key=lambda g: g.area)
    floor_area_m2 = float(floor_geom.area) if isinstance(floor_geom, Polygon) and not floor_geom.is_empty else target_w * target_h

    obstacles: list[dict[str, Any]] = []
    dxf_doors: list[dict[str, Any]] = []
    dxf_wall_segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    # Separate interior wall segments from outer floor boundary edges
    perim_edges = [(floor_poly[i], floor_poly[(i + 1) % len(floor_poly)]) for i in range(len(floor_poly))]

    def _lies_on_perimeter(sa: tuple[float, float], sb: tuple[float, float]) -> bool:
        mx, my = (sa[0] + sb[0]) * 0.5, (sa[1] + sb[1]) * 0.5
        dx, dy = sb[0] - sa[0], sb[1] - sa[1]
        slen = max(1e-6, math.hypot(dx, dy))
        ux, uy = dx / slen, dy / slen
        for (ea, eb) in perim_edges:
            edx, edy = eb[0] - ea[0], eb[1] - ea[1]
            elen = max(1e-6, math.hypot(edx, edy))
            eux, euy = edx / elen, edy / elen
            if abs(ux * eux + uy * euy) < 0.96:
                continue
            if LineString([ea, eb]).distance(LineString([sa, sb])) <= 0.14:
                # Check midpoint projection onto edge
                t = ((mx - ea[0]) * eux + (my - ea[1]) * euy) / elen
                if -0.05 <= t <= 1.05:
                    return True
        return False

    for sa, sb, thick in paired_wall_segs:
        if _lies_on_perimeter(sa, sb):
            continue
        dx, dy = sb[0] - sa[0], sb[1] - sa[1]
        length = math.hypot(dx, dy)
        if length < 0.40:
            continue
        dxf_wall_segs.append((sa, sb, thick))
        cx, cy = (sa[0] + sb[0]) * 0.5, (sa[1] + sb[1]) * 0.5
        ang = math.degrees(math.atan2(dy, dx)) % 360.0
        obstacles.append({
            "name": "Partition Wall",
            "type": "shelf",
            "fixture": "partition",
            "x": cx - length * 0.5,
            "y": cy - thick * 0.5,
            "w": length,
            "h": thick,
            "elev": ceiling_height,
            "angle": ang,
        })

    # Process closed loops (distinguish room loops & inner double-wall loops from furniture blocks)
    loop_entries = []
    for i, (lyr, lp) in enumerate(closed_loops):
        if i == outer_idx:
            continue
        pts_m = [to_opticam(p) for p in lp]
        xs = [p[0] for p in pts_m]
        ys = [p[1] for p in pts_m]
        ox0_m, oy0_m, ox1_m, oy1_m = min(xs), min(ys), max(xs), max(ys)
        ow = max(0.2, ox1_m - ox0_m)
        oh = max(0.2, oy1_m - oy0_m)
        l_area = _poly_area([(p[0], p[1]) for p in pts_m])
        loop_entries.append((i, lyr, pts_m, ox0_m, oy0_m, ox1_m, oy1_m, ow, oh, l_area))

    def _append_loop_wall_edges(poly_pts: list[list[float]], emit_partitions: bool = True) -> None:
        n_pts = len(poly_pts)
        for k_e in range(n_pts):
            ea = (float(poly_pts[k_e][0]), float(poly_pts[k_e][1]))
            eb = (float(poly_pts[(k_e + 1) % n_pts][0]), float(poly_pts[(k_e + 1) % n_pts][1]))
            edx, edy = eb[0] - ea[0], eb[1] - ea[1]
            elen = math.hypot(edx, edy)
            if elen < 0.40:
                continue
            if _lies_on_perimeter(ea, eb):
                continue
            eux, euy = edx / elen, edy / elen
            emx, emy = (ea[0] + eb[0]) * 0.5, (ea[1] + eb[1]) * 0.5
            dup_wall = False
            for wa, wb, _ in dxf_wall_segs:
                wdx, wdy = wb[0] - wa[0], wb[1] - wa[1]
                wlen = math.hypot(wdx, wdy)
                if wlen < 1e-4:
                    continue
                if abs(eux * (wdx / wlen) + euy * (wdy / wlen)) < 0.96:
                    continue
                if LineString([wa, wb]).distance(Point(emx, emy)) <= 0.14:
                    dup_wall = True
                    break
            if dup_wall:
                continue
            dxf_wall_segs.append((ea, eb, 0.15))
            if emit_partitions:
                ang_e = math.degrees(math.atan2(edy, edx)) % 360.0
                obstacles.append({
                    "name": "Partition Wall",
                    "type": "shelf",
                    "fixture": "partition",
                    "x": emx - elen * 0.5,
                    "y": emy - 0.075,
                    "w": elen,
                    "h": 0.15,
                    "elev": ceiling_height,
                    "angle": ang_e,
                })

    for i, lyr, pts_m, ox0_m, oy0_m, ox1_m, oy1_m, ow, oh, l_area in loop_entries:
        if is_annotation_layer(lyr):
            continue
        # Skip inner concentric double-wall outline
        if l_area >= 0.72 * floor_area_m2 or (ow > target_w * 0.85 and oh > target_h * 0.85):
            continue
        if is_room_layer(lyr):
            _append_loop_wall_edges(pts_m, emit_partitions=True)
            continue
        matched_lbls = [
            txt for (tx, ty), txt in text_ents_m
            if (ox0_m - 0.15) <= tx <= (ox1_m + 0.15) and (oy0_m - 0.15) <= ty <= (oy1_m + 0.15)
        ]
        lbl_str = " / ".join(dict.fromkeys(matched_lbls)) if matched_lbls else ""
        enclosed = sum(
            1 for j, _, _, jx0, jy0, jx1, jy1, _, _, ja in loop_entries
            if j != i and ja < l_area * 0.6 and ox0_m <= jx0 and ox1_m >= jx1 and oy0_m <= jy0 and oy1_m >= jy1
        )
        cls = classify_dxf_layer_or_label(lyr, lbl_str)

        # Narrow closed-loop wall strip on wall/partition layer -> partition wall + wall graph segment
        if max(ow, oh) >= 0.65 and min(ow, oh) <= 0.40 and not is_door_layer(lyr) and (
            is_wall_layer(lyr) or is_partition_layer(lyr) or (cls is None and not lbl_str) or (cls and cls[1] == "partition")
        ):
            obstacles.append({
                "name": "Partition Wall",
                "type": "shelf",
                "fixture": "partition",
                "x": ox0_m,
                "y": oy0_m,
                "w": ow,
                "h": oh,
                "elev": ceiling_height,
            })
            if ow >= oh:
                sa_s, sb_s = (ox0_m, oy0_m + oh * 0.5), (ox1_m, oy0_m + oh * 0.5)
                thick_s = max(0.15, oh)
            else:
                sa_s, sb_s = (ox0_m + ow * 0.5, oy0_m), (ox0_m + ow * 0.5, oy1_m)
                thick_s = max(0.15, ow)
            if not _lies_on_perimeter(sa_s, sb_s):
                dxf_wall_segs.append((sa_s, sb_s, thick_s))
            continue

        room_kind_hint = (
            classify_room_zone(pts_m, l_area, matched_lbls, 0, max(1.0, floor_area_m2))[0]
            if matched_lbls
            else "other"
        )
        lyr_up = lyr.strip().upper()
        is_room_shell = (
            (is_wall_layer(lyr) and lyr_up != "0" and l_area >= 4.0 and min(ow, oh) >= 2.0 and not is_door_layer(lyr))
            or (
                cls is None
                and (
                    (is_wall_layer(lyr) and lyr_up != "0" and l_area >= 2.5)
                    or (min(ow, oh) >= 1.2 and l_area >= 2.5 and room_kind_hint != "other")
                    or (l_area >= 4.0 and min(ow, oh) >= 1.5 and enclosed >= 1)
                )
            )
        )
        if is_room_shell:
            _append_loop_wall_edges(pts_m, emit_partitions=True)
            continue

        if cls and cls[0] == "pos":
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "pos", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": 1.1})
        elif cls and cls[0] == "entrance":
            d_obj = {**({"name": lbl_str[:40]} if lbl_str else {}), "type": "entrance", "x": ox0_m, "y": oy0_m, "w": max(0.85, ow), "h": max(0.2, oh), "elev": 2.2}
            obstacles.append(d_obj)
            dxf_doors.append(d_obj)
        elif cls and cls[1]:
            fix_kind = cls[1]
            obstacles.append({
                **({"name": lbl_str[:40]} if lbl_str else {}),
                "type": "shelf",
                "fixture": fix_kind,
                "x": ox0_m,
                "y": oy0_m,
                "w": ow,
                "h": oh,
                "elev": ceiling_height if fix_kind in ("partition", "column") else DEFAULT_ELEV.get(fix_kind, 1.45),
            })
        elif ow <= 0.7 and oh <= 0.7:
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "column", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": ceiling_height})
        else:
            obstacles.append({**({"name": lbl_str[:40]} if lbl_str else {}), "type": "shelf", "fixture": "gondola", "x": ox0_m, "y": oy0_m, "w": ow, "h": oh, "elev": 1.45})

    # Emit ARC & INSERT doors preserving rotation and width
    wall_and_perim_segs = [(sa, sb) for sa, sb, _ in paired_wall_segs] + [
        ((float(ea[0]), float(ea[1])), (float(eb[0]), float(eb[1]))) for ea, eb in perim_edges
    ]
    for da in geom["door_arcs"]:
        p = to_opticam((da["cx"], da["cy"]))
        leaf_w = max(0.65, min(2.4, float(da["radius"]) * eff_scale * (sx / max(1e-6, eff_scale))))
        mid_ang = 0.5 * (float(da["start_angle"]) + float(da["end_angle"])) % 360.0
        is_vert_door = 45.0 < (mid_ang % 180.0) < 135.0
        # Check nearest outer perimeter or interior wall segment orientation
        best_wall_horiz: bool | None = None
        best_wd = 0.55
        pt_geom = Point(p[0], p[1])
        for sa, sb in wall_and_perim_segs:
            d_seg = LineString([sa, sb]).distance(pt_geom)
            if d_seg < best_wd:
                best_wd = d_seg
                best_wall_horiz = abs(sb[0] - sa[0]) >= abs(sb[1] - sa[1])
        if best_wall_horiz is not None:
            is_vert_door = not best_wall_horiz
        if is_vert_door:
            d_obj = {"type": "entrance", "x": p[0] - leaf_w * 0.5, "y": p[1] - 0.1, "w": leaf_w, "h": 0.2, "elev": 2.2, "angle": 90.0}
        else:
            d_obj = {"type": "entrance", "x": p[0] - leaf_w * 0.5, "y": p[1] - 0.1, "w": leaf_w, "h": 0.2, "elev": 2.2, "angle": 0.0}
        obstacles.append(d_obj)
        dxf_doors.append(d_obj)

    avg_s = 0.5 * (sx + sy)
    for di in geom["door_inserts"]:
        p = to_opticam((di["cx"], di["cy"]))
        raw_span = max(float(di["span_x"]), float(di["span_y"]))
        leaf_w = max(0.7, min(2.4, raw_span * avg_s if raw_span > 0 else 0.95 * max(0.5, min(2.0, di["xscale"]))))
        ang_opt = (-float(di["rotation"])) % 360.0
        d_obj = {
            "type": "entrance",
            "x": p[0] - leaf_w * 0.5,
            "y": p[1] - 0.1,
            "w": leaf_w,
            "h": 0.2,
            "elev": 2.2,
            "angle": ang_opt,
        }
        obstacles.append(d_obj)
        dxf_doors.append(d_obj)

    dxf_rooms: list[dict[str, Any]] | None = None
    if dxf_wall_segs or floor_poly:
        dxf_rw = max(1, int(round(target_w * 100.0)))
        dxf_rh = max(1, int(round(target_h * 100.0)))
        dxf_words = [(to_opticam(pt)[0] * 100.0, to_opticam(pt)[1] * 100.0, txt) for pt, txt in geom["text_ents"]]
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
        warnings.append("DXF chỉ có đường bao tường; hãy bổ sung cửa và nội thất trong giao diện 2.5D.")

    # Generate clean underlay aligned 1:1 with the extracted OptiCam frame
    crop_bounds = (min_x, min_y, max_x, max_y)
    underlay_bgr = _render_dxf_canvas(geom, crop_bounds, max_long_edge=1280)
    underlay_url, _, _ = encode_preview_jpeg(underlay_bgr, max_long_edge=1280, quality=82)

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
        underlay_data_url=underlay_url,
        rooms=dxf_rooms,
    )
