"""Single-pass compressed Gemini Vision semantic enrichment, noise pruning, and scale verification."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageOps
from shapely.geometry import MultiPolygon, Polygon

from .classify import ROOM_PROFILES, _WINDOW_RE, _strip_accents_upper
from .normalize import (
    DEFAULT_ELEV,
    MAX_DIM_M,
    MIN_DIM_M,
    VALID_FIXTURES,
    _point_in_poly,
    _round2,
    normalize_layout_draft,
)
from .scale import resolve_dimensions

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_FALLBACK_GEMINI_MODELS = ("gemini-2.5-flash",)
_PREMIUM_GEMINI_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash")


def _get_gemini_env() -> tuple[str, str]:
    """Read GEMINI_API_KEY and GEMINI_MODEL from env, falling back to backend/.env if present."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip()
    if (not key or not model) and "PYTEST_CURRENT_TEST" not in os.environ:
        env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
        if os.path.isfile(env_file):
            try:
                with open(env_file, encoding="utf-8") as fh:
                    for raw_ln in fh:
                        ln = raw_ln.strip()
                        if not ln or ln.startswith("#") or "=" not in ln:
                            continue
                        k, v = ln.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip('"').strip("'")
                        if k == "GEMINI_API_KEY" and not key:
                            key = v
                        elif k == "GEMINI_MODEL" and not model:
                            model = v
            except OSError:
                pass
    return key, (model or DEFAULT_GEMINI_MODEL)
_MAX_VISION_EDGE = 1536
_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _compress_for_vision(
    image_bytes: bytes,
    mime_type: str,
    max_long_edge: int = _MAX_VISION_EDGE,
    quality: int = 82,
) -> tuple[bytes, str]:
    """Resize/re-encode blueprint image to <=1536px JPEG for low-latency Vision inference."""
    if not image_bytes:
        return image_bytes, mime_type
    try:
        pil = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
        if pil.mode in ("RGBA", "LA") or (pil.mode == "P" and "transparency" in pil.info):
            rgba = pil.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            pil = Image.alpha_composite(bg, rgba).convert("RGB")
        elif pil.mode != "RGB":
            pil = pil.convert("RGB")
        iw, ih = pil.size
        long_edge = max(iw, ih)
        resized = False
        if long_edge > max_long_edge:
            pil.thumbnail((max_long_edge, max_long_edge), Image.Resampling.LANCZOS)
            resized = True
        if resized or mime_type != "image/jpeg" or len(image_bytes) > 750_000:
            out = io.BytesIO()
            pil.save(out, format="JPEG", quality=quality, optimize=True)
            return out.getvalue(), "image/jpeg"
    except Exception:
        pass
    return image_bytes, mime_type


def _strip_json_fences(text: str) -> str:
    s = str(text or "").strip()
    m = _FENCE_RE.match(s)
    if m:
        return m.group(1).strip()
    return s


def _in_door_clearance(cx: float, cy: float, doors: list[dict[str, Any]]) -> bool:
    for d in doors:
        dx0, dy0 = float(d["x"]), float(d["y"])
        dw, dh = float(d["w"]), float(d["h"])
        ang = abs(float(d.get("angle", 0.0))) % 180.0
        if abs(ang - 90.0) <= 20.0:
            eff_w, eff_h = dh, dw
            cx_d, cy_d = dx0 + dw * 0.5, dy0 + dh * 0.5
            dx0, dy0 = cx_d - eff_w * 0.5, cy_d - eff_h * 0.5
            dw, dh = eff_w, eff_h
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


def _scale_geometry(
    width_m: float,
    height_m: float,
    new_w: float,
    new_h: float,
    floor_poly: list[list[float]] | None,
    obstacles: list[dict[str, Any]],
    rooms: list[dict[str, Any]] | None,
) -> tuple[list[list[float]] | None, list[dict[str, Any]], list[dict[str, Any]] | None]:
    sx = new_w / max(1e-6, width_m)
    sy = new_h / max(1e-6, height_m)
    scaled_poly = (
        [[_round2(float(p[0]) * sx), _round2(float(p[1]) * sy)] for p in floor_poly]
        if floor_poly
        else None
    )
    scaled_obs: list[dict[str, Any]] = []
    for o in obstacles:
        upd = dict(o)
        upd["x"] = _round2(float(o["x"]) * sx)
        upd["y"] = _round2(float(o["y"]) * sy)
        upd["w"] = _round2(max(0.2, float(o["w"]) * sx))
        upd["h"] = _round2(max(0.15, float(o["h"]) * sy))
        if upd.get("polygon"):
            upd["polygon"] = [
                [_round2(float(pt[0]) * sx), _round2(float(pt[1]) * sy)]
                for pt in upd["polygon"]
            ]
        scaled_obs.append(upd)

    scaled_rooms: list[dict[str, Any]] | None = None
    if rooms is not None:
        scaled_rooms = []
        for rm in rooms:
            r_upd = dict(rm)
            if r_upd.get("polygon"):
                r_upd["polygon"] = [
                    [_round2(float(pt[0]) * sx), _round2(float(pt[1]) * sy)]
                    for pt in r_upd["polygon"]
                ]
            if r_upd.get("areaM2"):
                r_upd["areaM2"] = _round2(float(r_upd["areaM2"]) * sx * sy)
            scaled_rooms.append(r_upd)
    return scaled_poly, scaled_obs, scaled_rooms


def _try_cloud_vision_refine(
    image_bytes: bytes,
    mime_type: str,
    draft: dict[str, Any],
    ceiling_height: float,
    ink_mask: np.ndarray | None = None,
    *,
    scale_confident: bool = True,
    progress_cb: Callable[[str, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any] | None:
    """Single compressed Gemini Vision pass for scale/unit verification, semantic room & fixture classification, and noise pruning."""
    gemini_key, model = _get_gemini_env()
    if not gemini_key:
        return None
    if cancel_event is not None and cancel_event.is_set():
        return None

    layout = draft["layout"]
    w = float(layout["widthM"])
    h = float(layout["heightM"])

    if progress_cb:
        progress_cb("vision", 88, f"Đang kiểm chứng ngữ nghĩa & tỷ lệ ({model})…")

    comp_bytes, comp_mime = _compress_for_vision(image_bytes, mime_type)
    b64 = base64.b64encode(comp_bytes).decode("ascii")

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
        for o in layout.get("obstacles", [])[:80]
    ]
    compact_rooms = [
        {
            "id": rm["id"],
            "name": rm.get("name"),
            "kind": rm.get("kind"),
            "areaM2": rm.get("areaM2"),
        }
        for rm in (layout.get("rooms") or [])[:40]
    ]

    scale_instruction = (
        "Scale is already verified; leave `scaleCheck` fields null."
        if scale_confident
        else (
            "1. In `scaleCheck`, inspect visible dimension strings, units, or scale bars in the image and estimate "
            "total physical bounding width (`verifiedWidthM`) and height (`verifiedHeightM`) in meters "
            f"(currently guessed as {w:.2f}m x {h:.2f}m). Set null if unclear."
        )
    )

    valid_fixtures_str = "|".join(sorted(VALID_FIXTURES))
    valid_rooms_str = "|".join(sorted(ROOM_PROFILES.keys()))

    prompt = (
        f"2D architectural floor plan ({w:.2f}m wide x {h:.2f}m tall, top-left origin 0,0). "
        "It may represent ANY building type (residential, office, warehouse, clinic, school, retail, cafe). "
        "We already extracted pixel-locked geometry boxes and room polygons below. NEVER move or resize existing boxes.\n"
        f"{scale_instruction}\n"
        "2. In `labels`, assign clear semantic `name`, `type` ('pos'|'shelf'|'entrance'), `fixture`, and `elev` (m) "
        "ONLY for unlabeled or misclassified boxes (e.g. desk/table/sofa/bed -> seating, chair/stool -> chair, "
        "toilet/sink/counter -> food-counter, stairs -> stairs, column/pillar -> column, register/reception -> type='pos', door -> type='entrance').\n"
        "3. In `dropIds`, list IDs of obvious false-positive boxes (e.g., floating dimension text or hatch artifacts mistakenly boxed as unlabeled furniture; NEVER drop walls or doors).\n"
        '4. In `roomUpdates`, refine `name`, `kind`, and `monitor` (`true` for offices, corridors, storage, lobbies, retail, and general rooms; `false` ONLY for privacy rooms like `restroom` or `changing_room`) using visible room labels or visual cues.\n'
        "5. In `missing`, add up to 8 clearly visible physical fixtures or interior doors NOT covered by existing boxes, with [x, y, w, h] in meters.\n"
        f"Existing obstacles={json.dumps(compact_obs, ensure_ascii=False)}\n"
        f"Existing rooms={json.dumps(compact_rooms, ensure_ascii=False)}\n"
        "Return ONLY raw JSON (no markdown fences) matching:\n"
        '{"scaleCheck": {"verifiedWidthM": null, "verifiedHeightM": null, "reason": null}, '
        f'"labels": [{{"id": "IMP-01", "name": "...", "type": "pos|shelf|entrance", "fixture": "{valid_fixtures_str}|null", "elev": 1.45}}], '
        '"dropIds": [], '
        f'"roomUpdates": [{{"id": "ROOM-1", "name": "...", "kind": "{valid_rooms_str}", "monitor": true}}], '
        '"missing": [{"name": "...", "type": "pos|shelf|entrance", "fixture": "...", "x": 0.0, "y": 0.0, "w": 0.8, "h": 0.5, "elev": 1.0, "angle": 0}]}. '
        f"ceilingHeight={ceiling_height:.1f}."
    )

    payload = json.dumps({
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": comp_mime, "data": b64}},
            ]
        }],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
    }).encode("utf-8")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")

    if cancel_event is not None and cancel_event.is_set():
        return None
    try:
        with urllib.request.urlopen(req, timeout=22) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if cancel_event is not None and cancel_event.is_set():
            return None
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(_strip_json_fences(text))
        if not isinstance(parsed, dict):
            return None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, KeyError, IndexError, ValueError) as exc:
        logging.warning("Gemini Vision refine failed (%s): %s", model, exc)
        return None
    except Exception as exc:
        logging.warning("Unexpected Gemini Vision refine error (%s): %s", model, exc)
        return None

    drop_ids = {str(x) for x in (parsed.get("dropIds") or []) if x}
    by_id = {
        str(lbl.get("id")): lbl
        for lbl in (parsed.get("labels") or [])
        if isinstance(lbl, dict) and lbl.get("id")
    }

    merged_obs: list[dict[str, Any]] = []
    for o in layout.get("obstacles", []):
        oid = str(o.get("id") or "")
        # Safe pruning: never drop walls, doors, named fixtures, or POS counters
        if (
            oid in drop_ids
            and not o.get("name")
            and o.get("type") == "shelf"
            and o.get("fixture") not in ("partition", "column", "stairs")
        ):
            continue

        upd = dict(o)
        lbl = by_id.get(oid)
        if lbl:
            had_name = bool(upd.get("name"))
            prev_type = upd.get("type")
            prev_fixture = upd.get("fixture")
            if lbl.get("name") and not had_name:
                upd["name"] = str(lbl["name"])[:40]
                upd["label"] = upd["name"]
            if (
                lbl.get("type") in ("shelf", "pos", "entrance")
                and upd.get("fixture") not in ("partition", "column", "stairs")
                and (not had_name or upd.get("type") == "shelf")
            ):
                upd["type"] = lbl["type"]
            if upd["type"] == "shelf" and lbl.get("fixture") in VALID_FIXTURES and not had_name:
                upd["fixture"] = lbl["fixture"]
            elif upd["type"] != "shelf":
                upd.pop("fixture", None)
            if not had_name and (upd.get("type") != prev_type or upd.get("fixture") != prev_fixture):
                for rk in ("riskCategory", "riskWmax", "riskR0", "riskR"):
                    upd.pop(rk, None)
            if isinstance(lbl.get("elev"), (int, float)) and math.isfinite(float(lbl["elev"])) and not had_name:
                fix_k = upd.get("fixture") or upd["type"]
                if fix_k in ("partition", "column"):
                    upd["elev"] = ceiling_height
                else:
                    upd["elev"] = max(0.3, min(ceiling_height, float(lbl["elev"])))
            elif upd.get("fixture") and not had_name:
                fix_k = upd["fixture"]
                upd["elev"] = ceiling_height if fix_k in ("partition", "column") else DEFAULT_ELEV.get(fix_k, upd.get("elev", 1.45))
        merged_obs.append(upd)

    floor_poly = layout.get("floorPolygon")
    doors = [k for k in merged_obs if k.get("type") == "entrance"]

    for m in (parsed.get("missing") or [])[:10]:
        if not isinstance(m, dict) or "x" not in m or "y" not in m:
            continue
        try:
            mx, my = float(m["x"]), float(m["y"])
            mw = max(0.3, min(5.0, float(m.get("w", 0.8))))
            mh = max(0.25, min(3.5, float(m.get("h", 0.5))))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (mx, my, mw, mh)):
            continue
        if mx < 0.05 or my < 0.05 or (mx + mw) > w - 0.05 or (my + mh) > h - 0.05:
            continue
        if floor_poly and not _point_in_poly(mx + mw * 0.5, my + mh * 0.5, floor_poly):
            continue
        mtype = m.get("type") if m.get("type") in ("pos", "shelf", "entrance") else "shelf"
        if mtype != "entrance" and _in_door_clearance(mx + mw * 0.5, my + mh * 0.5, doors):
            continue
        if ink_mask is not None and ink_mask.size > 0:
            ih_m, iw_m = ink_mask.shape[:2]
            px0 = max(0, min(iw_m - 1, int(math.floor((mx / max(0.1, w)) * iw_m))))
            py0 = max(0, min(ih_m - 1, int(math.floor((my / max(0.1, h)) * ih_m))))
            px1 = max(px0 + 1, min(iw_m, int(math.ceil(((mx + mw) / max(0.1, w)) * iw_m))))
            py1 = max(py0 + 1, min(ih_m, int(math.ceil(((my + mh) / max(0.1, h)) * ih_m))))
            if float(np.mean(ink_mask[py0:py1, px0:px1] > 0)) < 0.06:
                continue
        overlaps = any(
            max(0.0, min(mx + mw, float(k["x"]) + float(k["w"])) - max(mx, float(k["x"])))
            * max(0.0, min(my + mh, float(k["y"]) + float(k["h"])) - max(my, float(k["y"])))
            > 0.30 * min(mw * mh, float(k["w"]) * float(k["h"]))
            for k in merged_obs
        )
        if overlaps:
            continue
        mfix = m.get("fixture") if (mtype == "shelf" and m.get("fixture") in VALID_FIXTURES) else None
        if mtype == "shelf" and not mfix:
            mfix = "gondola"
        raw_elev = m.get("elev")
        melev = float(raw_elev) if isinstance(raw_elev, (int, float)) and math.isfinite(float(raw_elev)) else DEFAULT_ELEV.get(mfix or mtype, 1.0)
        new_item: dict[str, Any] = {
            "name": str(m.get("name") or "")[:40] or None,
            "type": mtype,
            "x": _round2(mx),
            "y": _round2(my),
            "w": _round2(mw),
            "h": _round2(mh),
            "elev": _round2(max(0.3, min(ceiling_height, melev))),
            "angle": float(m.get("angle", 0.0)) % 360.0 if isinstance(m.get("angle"), (int, float)) else 0.0,
        }
        if mfix:
            new_item["fixture"] = mfix
        if not new_item["name"]:
            new_item.pop("name", None)
        merged_obs.append(new_item)

    merged_rooms: list[dict[str, Any]] | None = None
    if layout.get("rooms"):
        rup_by_id = {
            str(ru.get("id")): ru
            for ru in (parsed.get("roomUpdates") or [])
            if isinstance(ru, dict) and ru.get("id")
        }
        merged_rooms = []
        for rm in layout["rooms"]:
            r_upd = dict(rm)
            ru = rup_by_id.get(str(rm.get("id") or ""))
            if ru:
                rkind = str(ru.get("kind") or r_upd.get("kind") or "other")
                if rkind not in ROOM_PROFILES:
                    rkind = r_upd.get("kind") or "other"
                def_name, def_mon, def_w, def_dori = ROOM_PROFILES[rkind]
                r_upd["kind"] = rkind
                if ru.get("name"):
                    r_upd["name"] = str(ru["name"])[:40]
                elif r_upd.get("name", "").startswith(("Zone ", "Room ", "Sales Floor")) and rkind != "other":
                    r_upd["name"] = def_name
                mon = def_mon if ("monitor" not in ru or ru.get("monitor") is None) else bool(ru.get("monitor"))
                r_upd["monitor"] = mon
                r_upd["riskWeight"] = def_w if mon else 0.0
                r_upd["doriTarget"] = def_dori if mon else "none"
            merged_rooms.append(r_upd)

    out_w, out_h = w, h
    sc_chk = parsed.get("scaleCheck") if not scale_confident else None
    if isinstance(sc_chk, dict):
        vw = sc_chk.get("verifiedWidthM")
        vh = sc_chk.get("verifiedHeightM")
        if (
            isinstance(vw, (int, float))
            and isinstance(vh, (int, float))
            and math.isfinite(float(vw))
            and math.isfinite(float(vh))
            and MIN_DIM_M <= float(vw) <= MAX_DIM_M
            and MIN_DIM_M <= float(vh) <= MAX_DIM_M
        ):
            nw, nh = float(vw), float(vh)
            # Only apply Vision scale verification when aspect ratio closely matches geometry
            old_asp = w / max(0.1, h)
            new_asp = nw / max(0.1, nh)
            if max(old_asp / new_asp, new_asp / old_asp) <= 1.25:
                floor_poly, merged_obs, merged_rooms = _scale_geometry(
                    w, h, nw, nh, floor_poly, merged_obs, merged_rooms
                )
                out_w, out_h = _round2(nw), _round2(nh)

    res: dict[str, Any] = {
        "widthM": out_w,
        "heightM": out_h,
        "floorPolygon": floor_poly,
        "obstacles": merged_obs,
    }
    if merged_rooms is not None:
        res["rooms"] = merged_rooms
    return res


def _call_gemini_json(
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    *,
    timeout_sec: int = 40,
    cancel_event: threading.Event | None = None,
    models_override: list[str] | tuple[str, ...] | None = None,
    thinking_level: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Call Gemini Vision JSON endpoint with automatic retry & fallback model resilience."""
    gemini_key, env_model = _get_gemini_env()
    if not gemini_key:
        return None, None
    if cancel_event is not None and cancel_event.is_set():
        return None, None

    comp_bytes, comp_mime = _compress_for_vision(image_bytes, mime_type)
    b64 = base64.b64encode(comp_bytes).decode("ascii")

    raw_models = models_override if models_override is not None else (env_model, *_FALLBACK_GEMINI_MODELS)
    models: list[str] = []
    for m in raw_models:
        if m and m not in models:
            models.append(m)

    base_contents = [{
        "parts": [
            {"text": prompt},
            {"inline_data": {"mime_type": comp_mime, "data": b64}},
        ]
    }]

    for model in models:
        use_thinking = bool(thinking_level) and (
            model.startswith("gemini-4-") or model.startswith("gemini-3.8-")
        )
        gen_cfg: dict[str, Any] = {
            "response_mime_type": "application/json",
            "temperature": 0.1,
            "maxOutputTokens": 16384 if use_thinking else 8192,
        }
        if use_thinking:
            gen_cfg["thinkingConfig"] = {"thinkingLevel": thinking_level}
        payload = json.dumps({
            "contents": base_contents,
            "generationConfig": gen_cfg,
        }).encode("utf-8")

        for attempt in range(2):
            if cancel_event is not None and cancel_event.is_set():
                return None, None
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                if cancel_event is not None and cancel_event.is_set():
                    return None, None
                parts = body["candidates"][0]["content"]["parts"]
                text_parts = [
                    p["text"]
                    for p in parts
                    if isinstance(p, dict) and p.get("text") and not p.get("thought")
                ]
                text = text_parts[-1] if text_parts else parts[0]["text"]
                parsed = json.loads(_strip_json_fences(text))
                if isinstance(parsed, dict):
                    return parsed, model
            except urllib.error.HTTPError as exc:
                logging.warning("Gemini Vision-First HTTP %s (%s, attempt %d): %s", exc.code, model, attempt + 1, exc)
                if exc.code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(1.2)
                    continue
                break
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError, ValueError) as exc:
                logging.warning("Gemini Vision-First failed (%s, attempt %d): %s", model, attempt + 1, exc)
                break
            except Exception as exc:
                logging.warning("Unexpected Gemini Vision-First error (%s): %s", model, exc)
                break
    return None, None


def _draw_vision_ruler_grid(
    img_bgr: np.ndarray,
    box: tuple[int, int, int, int] | None = None,
) -> np.ndarray:
    """Draw a subtle 0..1000 coordinate ruler grid over the image (or over `box` inside a padded crop so outward door arcs stay visible)."""
    ih, iw = img_bgr.shape[:2]
    if iw < 120 or ih < 120:
        return img_bgr
    bx0, by0, bx1, by1 = box if box is not None else (0, 0, iw, ih)
    bw = max(1, bx1 - bx0)
    bh = max(1, by1 - by0)
    overlay = img_bgr.copy()
    grid_color = (215, 145, 35)  # soft steel-blue (BGR)
    if box is not None:
        cv2.rectangle(overlay, (bx0, by0), (bx1 - 1, by1 - 1), (185, 95, 15), 2, cv2.LINE_AA)
    for step in range(100, 1000, 100):
        gx = bx0 + int(round((step / 1000.0) * bw))
        gy = by0 + int(round((step / 1000.0) * bh))
        cv2.line(overlay, (gx, by0), (gx, by1 - 1), grid_color, 1, cv2.LINE_AA)
        cv2.line(overlay, (bx0, gy), (bx1 - 1, gy), grid_color, 1, cv2.LINE_AA)
    blended = cv2.addWeighted(overlay, 0.24, img_bgr, 0.76, 0)
    font_scale = max(0.32, min(0.50, min(bw, bh) / 1700.0))
    tick_color = (185, 95, 15)
    for step in range(100, 1000, 100):
        gx = bx0 + int(round((step / 1000.0) * bw))
        gy = by0 + int(round((step / 1000.0) * bh))
        cv2.putText(blended, str(step), (max(2, gx - 12), min(ih - 4, by0 + 14)), cv2.FONT_HERSHEY_SIMPLEX, font_scale, tick_color, 1, cv2.LINE_AA)
        cv2.putText(blended, str(step), (max(2, bx0 + 3), min(ih - 4, gy + 4)), cv2.FONT_HERSHEY_SIMPLEX, font_scale, tick_color, 1, cv2.LINE_AA)
    return blended


def _snap_building_box_to_walls(
    work_img: np.ndarray,
    rx0: int,
    ry0: int,
    rx1: int,
    ry1: int,
) -> tuple[int, int, int, int]:
    """Snap Vision's buildingBox edges onto real architectural walls while ignoring 1-2px outer dimension lines."""
    ih, iw = work_img.shape[:2]
    gray = cv2.cvtColor(work_img, cv2.COLOR_BGR2GRAY) if work_img.ndim == 3 else work_img
    p92 = float(np.percentile(gray, 92))
    dark = (gray < min(195, int(round(p92 * 0.78)))).astype(np.uint8)
    # 3x3 morphological open strips 1-2px thin CAD dimension/extension lines while keeping real >=3px walls
    thick_dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    use_thick = float(np.mean(thick_dark > 0)) >= 0.004
    wall_mask = thick_dark if use_thick else dark

    bw = max(1, rx1 - rx0)
    bh = max(1, ry1 - ry0)
    # Asymmetric search: only 1.5% outward (never jump out to outer dim lines), up to 4.5% inward (tighten padding)
    out_x = max(3, int(bw * 0.015))
    in_x = max(8, int(bw * 0.045))
    out_y = max(3, int(bh * 0.015))
    in_y = max(8, int(bh * 0.045))

    def _pick_wall_center(proj: np.ndarray, min_cov: float = 0.30) -> int | None:
        if proj.size == 0:
            return None
        # 3-row/col moving average favors thick structural walls over stray thin lines
        smooth = np.convolve(proj, np.array([0.25, 0.5, 0.25]), mode="same") if proj.size >= 3 else proj
        best_i = int(np.argmax(smooth))
        if float(smooth[best_i]) < min_cov:
            return None
        return best_i

    def _snap_row(y_est: int, is_top: bool) -> int:
        ya = max(0, y_est - (out_y if is_top else in_y))
        yb = min(ih, y_est + (in_y if is_top else out_y) + 1)
        xa = max(0, rx0 + int(bw * 0.10))
        xb = min(iw, rx1 - int(bw * 0.10))
        if yb <= ya or xb <= xa:
            return y_est
        proj = np.mean(wall_mask[ya:yb, xa:xb] > 0, axis=1)
        idx = _pick_wall_center(proj)
        return (ya + idx) if idx is not None else y_est

    def _snap_col(x_est: int, is_left: bool) -> int:
        xa = max(0, x_est - (out_x if is_left else in_x))
        xb = min(iw, x_est + (in_x if is_left else out_x) + 1)
        ya = max(0, ry0 + int(bh * 0.10))
        yb = min(ih, ry1 - int(bh * 0.10))
        if xb <= xa or yb <= ya:
            return x_est
        proj = np.mean(wall_mask[ya:yb, xa:xb] > 0, axis=0)
        idx = _pick_wall_center(proj)
        return (xa + idx) if idx is not None else x_est

    sy0 = _snap_row(ry0, is_top=True)
    sy1 = _snap_row(ry1, is_top=False)
    sx0 = _snap_col(rx0, is_left=True)
    sx1 = _snap_col(rx1, is_left=False)
    if (sx1 - sx0) >= max(40, int(bw * 0.80)) and (sy1 - sy0) >= max(40, int(bh * 0.80)):
        return sx0, sy0, sx1, sy1
    return rx0, ry0, rx1, ry1


def _snap_partition_to_ink(
    dark_crop: np.ndarray,
    x1_m: float,
    y1_m: float,
    x2_m: float,
    y2_m: float,
    width_m: float,
    height_m: float,
    search_m: float = 0.35,
) -> tuple[float, float, float, float]:
    """Snap an H or V Vision partition segment onto the strongest real CAD ink line within +-search_m."""
    ch, cw = dark_crop.shape[:2]
    is_horiz = abs(x2_m - x1_m) >= abs(y2_m - y1_m)
    if is_horiz:
        yc_m = 0.5 * (y1_m + y2_m)
        px0 = max(0, min(cw - 1, int(round((min(x1_m, x2_m) / width_m) * cw))))
        px1 = max(px0 + 2, min(cw, int(round((max(x1_m, x2_m) / width_m) * cw))))
        py_c = int(round((yc_m / height_m) * ch))
        pad = max(3, int(round((search_m / height_m) * ch)))
        ya, yb = max(0, py_c - pad), min(ch, py_c + pad + 1)
        if yb > ya:
            proj = np.mean(dark_crop[ya:yb, px0:px1] > 0, axis=1)
            best_i = int(np.argmax(proj))
            if float(proj[best_i]) >= 0.28:
                new_y = ((ya + best_i) / ch) * height_m
                return x1_m, new_y, x2_m, new_y
        return x1_m, yc_m, x2_m, yc_m
    xc_m = 0.5 * (x1_m + x2_m)
    py0 = max(0, min(ch - 1, int(round((min(y1_m, y2_m) / height_m) * ch))))
    py1 = max(py0 + 2, min(ch, int(round((max(y1_m, y2_m) / height_m) * ch))))
    px_c = int(round((xc_m / width_m) * cw))
    pad = max(3, int(round((search_m / width_m) * cw)))
    xa, xb = max(0, px_c - pad), min(cw, px_c + pad + 1)
    if xb > xa:
        proj = np.mean(dark_crop[py0:py1, xa:xb] > 0, axis=0)
        best_i = int(np.argmax(proj))
        if float(proj[best_i]) >= 0.28:
            new_x = ((xa + best_i) / cw) * width_m
            return new_x, y1_m, new_x, y2_m
    return xc_m, y1_m, xc_m, y2_m


def _snap_box_to_ink(
    dark_crop: np.ndarray,
    x0_m: float,
    y0_m: float,
    x1_m: float,
    y1_m: float,
    width_m: float,
    height_m: float,
    search_m: float = 0.24,
) -> tuple[float, float, float, float]:
    """Snap a fixture box's 4 edges within +-search_m onto crisp CAD ink boundaries."""
    ch, cw = dark_crop.shape[:2]
    ow, oh = x1_m - x0_m, y1_m - y0_m
    px0 = max(0, min(cw - 1, int(round((x0_m / width_m) * cw))))
    py0 = max(0, min(ch - 1, int(round((y0_m / height_m) * ch))))
    px1 = max(px0 + 2, min(cw - 1, int(round((x1_m / width_m) * cw))))
    py1 = max(py0 + 2, min(ch - 1, int(round((y1_m / height_m) * ch))))
    pad_x = max(2, int(round((min(search_m, ow * 0.35) / width_m) * cw)))
    pad_y = max(2, int(round((min(search_m, oh * 0.35) / height_m) * ch)))

    def _snap_h(py: int, is_top: bool) -> int:
        ya, yb = max(1, py - pad_y), min(ch - 1, py + pad_y + 1)
        xa, xb = min(cw - 2, px0 + 2), max(px0 + 3, px1 - 2)
        if yb <= ya or xb <= xa:
            return py
        proj = np.mean(dark_crop[ya:yb, xa:xb] > 0, axis=1)
        hits = np.where(proj >= 0.32)[0]
        if hits.size == 0:
            return py
        return ya + (int(hits[0]) if is_top else int(hits[-1]))

    def _snap_v(px: int, is_left: bool) -> int:
        xa, xb = max(1, px - pad_x), min(cw - 1, px + pad_x + 1)
        ya, yb = min(ch - 2, py0 + 2), max(py0 + 3, py1 - 2)
        if xb <= xa or yb <= ya:
            return px
        proj = np.mean(dark_crop[ya:yb, xa:xb] > 0, axis=0)
        hits = np.where(proj >= 0.32)[0]
        if hits.size == 0:
            return px
        return xa + (int(hits[0]) if is_left else int(hits[-1]))

    ny0 = (_snap_h(py0, True) / ch) * height_m
    ny1 = (_snap_h(py1, False) / ch) * height_m
    nx0 = (_snap_v(px0, True) / cw) * width_m
    nx1 = (_snap_v(px1, False) / cw) * width_m
    nw, nh = nx1 - nx0, ny1 - ny0
    if 0.65 * ow <= nw <= 1.35 * ow and 0.65 * oh <= nh <= 1.35 * oh and nw >= 0.20 and nh >= 0.20:
        return max(0.0, nx0), max(0.0, ny0), min(width_m, nx1), min(height_m, ny1)
    return x0_m, y0_m, x1_m, y1_m


def _fit_shaped_obstacle_polygon(
    crop_dark: np.ndarray,
    ox0: float,
    oy0: float,
    ox1: float,
    oy1: float,
    width_m: float,
    height_m: float,
    shape_hint: str,
) -> list[list[float]] | None:
    """Fit an octagonal or L-shaped/angled 2.5D polygon relative to (ox0, oy0) when shape_hint is non-rectangular."""
    ow, oh = ox1 - ox0, oy1 - oy0
    if ow < 0.35 or oh < 0.35:
        return None
    if shape_hint == "circle":
        rx, ry = ow * 0.5, oh * 0.5
        return [
            [_round2(rx + rx * math.cos(2.0 * math.pi * i / 8.0)), _round2(ry + ry * math.sin(2.0 * math.pi * i / 8.0))]
            for i in range(8)
        ]
    if shape_hint not in ("l_shape", "angled"):
        return None
    ch, cw = crop_dark.shape[:2]
    px0 = max(0, min(cw - 2, int(math.floor((ox0 / width_m) * cw))))
    py0 = max(0, min(ch - 2, int(math.floor((oy0 / height_m) * ch))))
    px1 = max(px0 + 4, min(cw, int(math.ceil((ox1 / width_m) * cw))))
    py1 = max(py0 + 4, min(ch, int(math.ceil((oy1 / height_m) * ch))))
    roi = crop_dark[py0:py1, px0:px1]
    if roi.size < 64:
        return None
    closed = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    best = max(cnts, key=cv2.contourArea)
    roi_area = float((px1 - px0) * (py1 - py0))
    c_area = cv2.contourArea(best)
    if c_area < roi_area * 0.25 or c_area > roi_area * 0.86:
        return None
    eps = 0.025 * cv2.arcLength(best, True)
    approx = cv2.approxPolyDP(best, eps, True)
    if not (4 <= len(approx) <= 12):
        return None
    pts = [
        [
            _round2(max(0.0, min(ow, (float(pt[0][0]) / max(1, px1 - px0)) * ow))),
            _round2(max(0.0, min(oh, (float(pt[0][1]) / max(1, py1 - py0)) * oh))),
        ]
        for pt in approx
    ]
    g = Polygon(pts)
    if not g.is_valid:
        g = g.buffer(0)
    if not isinstance(g, Polygon) or g.area < (ow * oh) * 0.25:
        return None
    return pts


def _extract_poly_coords(geom: Any) -> list[list[float]]:
    if geom is None or geom.is_empty:
        return []
    poly = geom
    if isinstance(geom, MultiPolygon):
        poly = max(geom.geoms, key=lambda g: g.area)
    elif not isinstance(geom, Polygon):
        return []
    if poly.area < 0.4:
        return []
    coords = list(poly.exterior.coords)
    if len(coords) >= 4 and coords[0] == coords[-1]:
        coords = coords[:-1]
    out: list[list[float]] = []
    for x, y in coords:
        pt = [_round2(float(x)), _round2(float(y))]
        if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) >= 0.05:
            out.append(pt)
    return out if len(out) >= 3 else []


def extract_blueprint_vision_first(
    disp_img: np.ndarray,
    work_img: np.ndarray,
    name: str,
    width_override: float | None,
    height_override: float | None,
    ceiling_height: float,
    m_per_px: float | None = None,
    deskew_deg: float = 0.0,
    is_cropped: bool = False,
    vision_tier: str = "standard",
    progress_cb: Callable[[str, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any] | None:
    """Vision-First structured blueprint extraction using Gemini 0..1000 spatial grounding + light wall snapping."""
    gemini_key, env_model = _get_gemini_env()
    if not gemini_key:
        return None
    if cancel_event is not None and cancel_event.is_set():
        return None
    use_premium = str(vision_tier or "").strip().lower() == "premium"

    ih, iw = disp_img.shape[:2]
    valid_fixtures_str = "|".join(sorted(VALID_FIXTURES))
    valid_rooms_str = "|".join(sorted(ROOM_PROFILES.keys()))

    macro_parsed: dict[str, Any] | None = None
    used_model: str | None = None

    if is_cropped:
        # User already cropped to the building region -> skip Pass 1 completely!
        rx0, ry0, rx1, ry1 = 0, 0, iw, ih
        rx0, ry0, rx1, ry1 = _snap_building_box_to_walls(work_img, rx0, ry0, rx1, ry1)
        rw_px = max(1, rx1 - rx0)
        rh_px = max(1, ry1 - ry0)
        est_w: float | None = None
        est_h: float | None = None
        warnings: list[str] = []
        if abs(deskew_deg) >= 0.5:
            warnings.append(f"Đã tự động xoay thẳng góc nghiêng {deskew_deg:+.1f}°.")
    else:
        macro_grid = _draw_vision_ruler_grid(work_img)
        ok_enc, enc_buf = cv2.imencode(".jpg", macro_grid, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not ok_enc:
            return None

        if progress_cb:
            progress_cb("vision", 20, "Bước 1/3: Vision AI đang định vị khung tường ngoài & kích thước chuẩn…")

        # PASS 1: Macro buildingBox + physical scale (fast, focused, ignores sheet borders/title blocks/dims)
        prompt_macro = (
            "You are an expert architectural floor-plan parser.\n"
            "A faint 0..1000 coordinate ruler grid is overlaid on this image (x=0 left..1000 right, y=0 top..1000 bottom).\n"
            "Use the ruler grid to return ONLY:\n"
            "1. `buildingBox`: [ymin, xmin, ymax, xmax] tightly enclosing ONLY the physical outer walls of the building. "
            "STRICTLY EXCLUDE outer dimension lines/numbers ('10m', '6m', '903', '650'), titles ('BẢN VẼ MẶT BẰNG', '50 SQM TEA LAYOUT'), "
            "A3 sheet borders, and right/bottom legend/title blocks ('CHÚ THÍCH').\n"
            "2. `floorPolygon`: ONLY if the building footprint is clearly non-rectangular (L/U/T-shaped with a real recessed outdoor cutout), "
            'provide clockwise outer-wall vertices as objects `[{"x": int, "y": int}, ...]` in 0..1000 (where `x` is horizontal left..right and `y` is vertical top..bottom); otherwise null.\n'
            "3. `widthM` and `heightM`: physical outer width and height of `buildingBox` in METERS "
            "(convert mm/1000, cm/100, ft*0.3048; e.g. '903' x '650' cm -> 9.03 x 6.50; '12.0m' -> 12.0; if only area like '50 SQM' is given, match buildingBox aspect ratio). "
            "Set null ONLY if no dimension or area clue exists.\n"
            'Return ONLY raw JSON: {"buildingBox": [ymin, xmin, ymax, xmax], "floorPolygon": null, "widthM": 10.0, "heightM": 6.0}'
        )

        macro_parsed, used_model = _call_gemini_json(
            prompt_macro, enc_buf.tobytes(), "image/jpeg", timeout_sec=35, cancel_event=cancel_event
        )
        if not macro_parsed or not isinstance(macro_parsed.get("buildingBox"), list) or len(macro_parsed["buildingBox"]) != 4:
            return None

        try:
            by0, bx0, by1, bx1 = [float(v) for v in macro_parsed["buildingBox"]]
        except (TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in (by0, bx0, by1, bx1)):
            return None
        by0, by1 = max(0.0, min(by0, by1)), min(1000.0, max(by0, by1))
        bx0, bx1 = max(0.0, min(bx0, bx1)), min(1000.0, max(bx0, bx1))
        if (bx1 - bx0) < 180.0 or (by1 - by0) < 180.0:
            return None

        rx0 = max(0, min(iw - 2, int(round((bx0 / 1000.0) * iw))))
        ry0 = max(0, min(ih - 2, int(round((by0 / 1000.0) * ih))))
        rx1 = max(rx0 + 20, min(iw, int(round((bx1 / 1000.0) * iw))))
        ry1 = max(ry0 + 20, min(ih, int(round((by1 / 1000.0) * ih))))
        rx0, ry0, rx1, ry1 = _snap_building_box_to_walls(work_img, rx0, ry0, rx1, ry1)
        rw_px = max(1, rx1 - rx0)
        rh_px = max(1, ry1 - ry0)

        v_w = macro_parsed.get("widthM")
        v_h = macro_parsed.get("heightM")
        est_w = float(v_w) if isinstance(v_w, (int, float)) and math.isfinite(float(v_w)) and MIN_DIM_M <= float(v_w) <= MAX_DIM_M else None
        est_h = float(v_h) if isinstance(v_h, (int, float)) and math.isfinite(float(v_h)) and MIN_DIM_M <= float(v_h) <= MAX_DIM_M else None

    # PASS 2: Cropped building interior with a small ~8% outer margin so outward-swinging entrance door arcs stay visible.
    # Draw the 0..1000 ruler grid across the FULL padded image (matching Gemini's native 0..1000 image space!),
    # then project coordinates back into the exact (rx0..rx1, ry0..ry1) building meter frame.
    work_crop = work_img[ry0:ry1, rx0:rx1]
    pad_vis = max(20, int(min(rw_px, rh_px) * 0.08))
    vx0, vy0 = max(0, rx0 - pad_vis), max(0, ry0 - pad_vis)
    vx1, vy1 = min(iw, rx1 + pad_vis), min(ih, ry1 + pad_vis)
    work_crop_padded = work_img[vy0:vy1, vx0:vx1]
    crop_grid = _draw_vision_ruler_grid(work_crop_padded)
    ok_c2, enc_c2 = cv2.imencode(".jpg", crop_grid, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok_c2:
        return None

    if progress_cb:
        progress_cb(
            "vision",
            50,
            "Bước 2/3: AI Pro đang tách phòng, tường ngăn, hướng cửa & nội thất…"
            if use_premium
            else "Bước 2/3: Vision AI đang tách phòng, tường ngăn, hướng cửa & nội thất…",
        )

    scale_ask = (
        ""
        if not is_cropped or width_override or height_override or m_per_px
        else "0. Also estimate `widthM` and `heightM` in METERS from any visible dimension/area cues (or null if none).\n"
    )
    dim_context = (
        f"({est_w:.2f}m x {est_h:.2f}m)" if (est_w and est_h) else f"(aspect {rw_px}:{rh_px})"
    )

    prompt_interior = (
        f"This image shows the building {dim_context} with a faint 0..1000 coordinate ruler grid overlaid across the FULL image "
        "(x=0 left edge..1000 right edge, y=0 top edge..1000 bottom edge).\n"
        "Read ALL coordinates DIRECTLY from the 0..1000 ruler grid ticks! Every box is [ymin, xmin, ymax, xmax] in 0..1000.\n"
        "RULES:\n"
        f"{scale_ask}"
        "1. `rooms`: list every enclosed room/zone (e.g. 'KHO', 'WC', 'Toilet', 'PHÒNG NHÂN VIÊN', 'Kitchen/Storage', 'Sales Floor', 'Seating Area'). "
        f"Each room has `name`, `kind` ({valid_rooms_str}), `monitor` (false ONLY for `restroom` or `changing_room`, true otherwise), and `box`: [ymin, xmin, ymax, xmax]. "
        "The main open area wrapping around corner rooms may use `box: [0, 0, 1000, 1000]` (we subtract enclosed sub-rooms automatically).\n"
        "2. `partitions`: interior structural wall segments separating rooms (including angled/diagonal walls): [{\"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int}] in 0..1000 "
        "(read exact wall centerlines from the ruler ticks; skip outer perimeter walls at 0 or 1000 and skip thin furniture edges).\n"
        "3. `doors`: ONLY walkable doors/entrances/exits. Architectural DOOR symbols ALWAYS show a curved quarter-circle swing arc (single arc or double opposing arcs — check BOTH inside AND just outside the 0..1000 outer wall for outward-swinging entrance arcs!), a sliding-door arrow, or an open labeled gap ('LỐI VÀO', 'ENTRANCE', 'FIRE EXIT'). "
        "For double-swing entrances (two opposing arcs), span the FULL opening from left jamb to right jamb! "
        "STRICTLY EXCLUDE WINDOWS (straight parallel lines inside the wall with NO swing arc!). "
        "For EVERY door, provide `wallAxis`: \"horizontal\" if the doorway cuts through a horizontal wall, or \"vertical\" if it cuts through a vertical wall "
        "(judge `wallAxis` from the WALL the door sits in, NOT the swing-arc shape!).\n"
        "4. `windows`: ONLY exterior storefront glass / wall windows along the outer perimeter walls. Architectural WINDOW symbols are drawn as 2 or 3 straight parallel lines flush inside the wall thickness with NO swing arc (often labeled `KÍNH`, `WINDOW`, `GLAZING`). "
        "NEVER classify a doorway with curved swing arcs as a window! "
        "[{\"label\": \"Window\", \"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int, \"sillM\": 0.6, \"heightM\": 1.85}] in 0..1000 (sillM ~0.2-0.4 for floor-to-ceiling storefront glass, ~0.8-1.0 for standard windows). "
        "NEVER overlap exterior doors!\n"
        "5. `obstacles`: physical fixtures & furniture — shelves/gondolas, wall shelves, freezers/fridges, POS/cashier counters (`type`: \"pos\"), "
        "food/ordering counters, dining tables/bars, seating, ATMs, structural columns. "
        "Set `shape`: \"rect\" (default), \"l_shape\" (for L/U-shaped counters), \"circle\" (for round tables/stools), or \"angled\". "
        "Set `elev` (height in meters) accurately for 3D camera occlusion: "
        "low (0.75-1.05m for tables, chairs, stools, POS/food counters), mid (1.35-1.55m for central gondolas), tall (1.85-2.1m for wall shelves, tall fridges/freezers), or ceiling height for columns. "
        "NEVER include text labels, aisle text ('LỐI ĐI'), or empty rooms!\n"
        "Return ONLY raw JSON (no markdown) matching:\n"
        "{\n"
        '  "widthM": null, "heightM": null,\n'
        '  "rooms": [{"name": "Sales Floor", "kind": "retail", "monitor": true, "box": [0, 0, 1000, 1000]}],\n'
        '  "partitions": [{"x1": 0, "y1": 300, "x2": 360, "y2": 300}],\n'
        '  "doors": [{"name": "Main Entrance", "box": [940, 140, 1000, 320], "isExterior": true, "wallAxis": "horizontal"}],\n'
        '  "windows": [{"label": "Storefront Glass", "x1": 350, "y1": 1000, "x2": 780, "y2": 1000, "sillM": 0.4, "heightM": 2.0}],\n'
        f'  "obstacles": [{{"name": "...", "type": "pos|shelf", "fixture": "{valid_fixtures_str}|null", "shape": "rect|l_shape|circle|angled", "box": [ymin, xmin, ymax, xmax], "elev": 1.45}}]\n'
        "}"
    )

    if use_premium:
        parsed, used_model2 = _call_gemini_json(
            prompt_interior,
            enc_c2.tobytes(),
            "image/jpeg",
            timeout_sec=65,
            cancel_event=cancel_event,
            models_override=(*_PREMIUM_GEMINI_MODELS, env_model, *_FALLBACK_GEMINI_MODELS),
            thinking_level="LOW",
        )
    else:
        parsed, used_model2 = _call_gemini_json(
            prompt_interior, enc_c2.tobytes(), "image/jpeg", timeout_sec=45, cancel_event=cancel_event
        )
    if used_model2:
        used_model = used_model2
    premium_fell_back = use_premium and bool(used_model2) and (used_model2 not in _PREMIUM_GEMINI_MODELS)
    if not parsed:
        if macro_parsed and (macro_parsed.get("rooms") or macro_parsed.get("obstacles")):
            parsed = macro_parsed
            cropped_coord_space = False
        else:
            return None
    else:
        cropped_coord_space = True

    if is_cropped and parsed:
        p2_w = parsed.get("widthM")
        p2_h = parsed.get("heightM")
        if isinstance(p2_w, (int, float)) and math.isfinite(float(p2_w)) and MIN_DIM_M <= float(p2_w) <= MAX_DIM_M:
            est_w = float(p2_w)
        if isinstance(p2_h, (int, float)) and math.isfinite(float(p2_h)) and MIN_DIM_M <= float(p2_h) <= MAX_DIM_M:
            est_h = float(p2_h)

    width_m, height_m, _scale_conf, scale_warnings = resolve_dimensions(
        span_w=float(rw_px),
        span_h=float(rh_px),
        width_override=width_override,
        height_override=height_override,
        m_per_unit=m_per_px,
        ocr_w=est_w,
        ocr_h=est_h,
        trust_ocr_pair=bool(est_w and est_h),
    )
    if is_cropped:
        warnings.extend(scale_warnings)
    else:
        warnings = list(scale_warnings)
        if abs(deskew_deg) >= 0.5:
            warnings.insert(0, f"Đã tự động xoay thẳng góc nghiêng {deskew_deg:+.1f}°.")
    if premium_fell_back:
        warnings.append("AI Pro tạm hết lượt hoặc quá tải — đã tự động dùng bản tiêu chuẩn.")

    # PASS 3 (Flash-Lite Gap-Fill): call flash-lite once more to fill any missed partitions, doors, or fixtures
    if cropped_coord_space and (cancel_event is None or not cancel_event.is_set()):
        if progress_cb:
            progress_cb("vision", 78, "Bước 3/3: Đang rà soát bổ sung tường & vật thể còn sót…")
        existing_summary = {
            "partitions": (parsed.get("partitions") or [])[:30],
            "doors": [d.get("box") for d in (parsed.get("doors") or [])[:20] if isinstance(d, dict)],
            "obstacles": [
                {"name": o.get("name"), "box": o.get("box")}
                for o in (parsed.get("obstacles") or [])[:50]
                if isinstance(o, dict)
            ],
        }
        prompt_fill = (
            "Review this cropped 2D floor plan (with 0..1000 ruler grid) against the ALREADY EXTRACTED items below.\n"
            "Pay special attention to commonly missed items:\n"
            "- Perimeter-hugging narrow counters, dining bars (e.g. L-shaped bars behind stools), wall shelves, and display cases along outer walls\n"
            "- Backroom / storage / office fixtures (storage racks inside KHO, office desks/tables)\n"
            "- Missing interior wall segments or room doors (NO windows!)\n"
            "Return ONLY MISSING physical items clearly visible on the blueprint that are NOT yet covered:\n"
            "- `missingPartitions`: any missed interior wall segments `[{\"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int}]`\n"
            "- `missingDoors`: any missed walkable doors/exits with curved swing arcs (check just outside the 0..1000 outer wall too! NO straight-line windows!) `[{\"name\": \"...\", \"box\": [ymin, xmin, ymax, xmax], \"isExterior\": true|false, \"wallAxis\": \"horizontal|vertical\"}]`\n"
            "- `missingWindows`: any missed exterior storefront windows (straight parallel lines in outer wall with NO swing arc!) `[{\"label\": \"Window\", \"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int, \"sillM\": 0.6, \"heightM\": 1.85}]`\n"
            f"- `missingObstacles`: any missed shelves, perimeter bars/counters, backroom racks, tables, chairs, freezers, columns `[ {{\"name\": \"...\", \"type\": \"pos|shelf\", \"fixture\": \"{valid_fixtures_str}|null\", \"shape\": \"rect|l_shape|circle|angled\", \"box\": [ymin, xmin, ymax, xmax], \"elev\": 1.45}} ]`\n"
            "Do NOT repeat items already listed. If nothing is missing, return empty arrays.\n"
            f"ALREADY_EXTRACTED={json.dumps(existing_summary, ensure_ascii=False)}\n"
            'Return ONLY raw JSON: {"missingPartitions": [], "missingDoors": [], "missingWindows": [], "missingObstacles": []}'
        )
        # Prefer flash-lite explicitly for fast gap-fill, with normal resilience
        prev_env_model = os.environ.get("GEMINI_MODEL")
        try:
            fill_parsed, _ = _call_gemini_json(
                prompt_fill, enc_c2.tobytes(), "image/jpeg", timeout_sec=30, cancel_event=cancel_event
            )
        finally:
            if prev_env_model is not None:
                os.environ["GEMINI_MODEL"] = prev_env_model
        if isinstance(fill_parsed, dict):
            if isinstance(fill_parsed.get("missingPartitions"), list):
                parsed.setdefault("partitions", []).extend(fill_parsed["missingPartitions"][:15])
            if isinstance(fill_parsed.get("missingDoors"), list):
                parsed.setdefault("doors", []).extend(fill_parsed["missingDoors"][:10])
            if isinstance(fill_parsed.get("missingWindows"), list):
                parsed.setdefault("windows", []).extend(fill_parsed["missingWindows"][:12])
            if isinstance(fill_parsed.get("missingObstacles"), list):
                parsed.setdefault("obstacles", []).extend(fill_parsed["missingObstacles"][:25])

    nb_x0 = (rx0 / iw) * 1000.0
    nb_y0 = (ry0 / ih) * 1000.0
    nb_w = max(1.0, (rw_px / iw) * 1000.0)
    nb_h = max(1.0, (rh_px / ih) * 1000.0)

    def _macro_to_m(nx: float, ny: float) -> tuple[float, float]:
        mx = ((nx - nb_x0) / nb_w) * width_m
        my = ((ny - nb_y0) / nb_h) * height_m
        return max(0.0, min(width_m, mx)), max(0.0, min(height_m, my))

    vw_px = max(1, vx1 - vx0)
    vh_px = max(1, vy1 - vy0)

    def _to_m(nx: float, ny: float) -> tuple[float, float]:
        if cropped_coord_space:
            px = vx0 + (nx / 1000.0) * vw_px
            py = vy0 + (ny / 1000.0) * vh_px
            mx = ((px - rx0) / rw_px) * width_m
            my = ((py - ry0) / rh_px) * height_m
            return max(0.0, min(width_m, mx)), max(0.0, min(height_m, my))
        return _macro_to_m(nx, ny)

    def _box_to_m(box: Any) -> tuple[float, float, float, float] | None:
        if not isinstance(box, list) or len(box) != 4:
            return None
        try:
            y0_n, x0_n, y1_n, x1_n = [float(v) for v in box]
        except (TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in (y0_n, x0_n, y1_n, x1_n)):
            return None
        x0_m, y0_m = _to_m(min(x0_n, x1_n), min(y0_n, y1_n))
        x1_m, y1_m = _to_m(max(x0_n, x1_n), max(y0_n, y1_n))
        if (x1_m - x0_m) < 0.08 or (y1_m - y0_m) < 0.08:
            return None
        return x0_m, y0_m, x1_m, y1_m

    # Prepare dark-ink mask on cropped building for sub-pixel OpenCV edge-snapping
    crop_gray = cv2.cvtColor(work_crop, cv2.COLOR_BGR2GRAY) if work_crop.ndim == 3 else work_crop
    crop_p92 = float(np.percentile(crop_gray, 92)) if crop_gray.size else 255.0
    crop_dark = (crop_gray < min(195, int(round(crop_p92 * 0.78)))).astype(np.uint8)

    # Floor polygon (clean 4-vertex rectangle unless Pass 1 explicitly reported a valid non-rectangular polygon)
    floor_poly: list[list[float]] = [
        [0.0, 0.0],
        [_round2(width_m), 0.0],
        [_round2(width_m), _round2(height_m)],
        [0.0, _round2(height_m)],
    ]
    raw_fp = macro_parsed.get("floorPolygon") if isinstance(macro_parsed, dict) else None
    if isinstance(raw_fp, list) and 4 <= len(raw_fp) <= 24:
        raw_pairs: list[tuple[float, float]] = []
        is_named_xy = False
        for pt in raw_fp:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                try:
                    raw_pairs.append((float(pt["x"]), float(pt["y"])))
                    is_named_xy = True
                except (TypeError, ValueError):
                    pass
            elif isinstance(pt, list) and len(pt) == 2:
                try:
                    raw_pairs.append((float(pt[0]), float(pt[1])))
                except (TypeError, ValueError):
                    pass
        if len(raw_pairs) >= 4:
            # Guard against [y, x] transposition when model returns bare 2-element arrays
            if not is_named_xy:
                xs0 = [p[0] for p in raw_pairs]
                ys0 = [p[1] for p in raw_pairs]
                err_xy = (
                    abs(min(xs0) - nb_x0) + abs(max(xs0) - (nb_x0 + nb_w))
                    + abs(min(ys0) - nb_y0) + abs(max(ys0) - (nb_y0 + nb_h))
                )
                err_yx = (
                    abs(min(ys0) - nb_x0) + abs(max(ys0) - (nb_x0 + nb_w))
                    + abs(min(xs0) - nb_y0) + abs(max(xs0) - (nb_y0 + nb_h))
                )
                if err_yx + 20.0 < err_xy:
                    raw_pairs = [(y, x) for (x, y) in raw_pairs]
            fp_pts: list[list[float]] = []
            edge_tol_x = width_m * 0.03
            edge_tol_y = height_m * 0.03
            for nx, ny in raw_pairs:
                mx, my = _macro_to_m(nx, ny)
                if mx <= edge_tol_x:
                    mx = 0.0
                elif mx >= width_m - edge_tol_x:
                    mx = width_m
                if my <= edge_tol_y:
                    my = 0.0
                elif my >= height_m - edge_tol_y:
                    my = height_m
                fp_pts.append([_round2(mx), _round2(my)])
            fp_geom = Polygon(fp_pts)
            if not fp_geom.is_valid:
                fp_geom = fp_geom.buffer(0)
            if fp_geom.area >= (width_m * height_m) * 0.45:
                cleaned_fp = _extract_poly_coords(fp_geom)
                if len(cleaned_fp) >= 4:
                    floor_poly = cleaned_fp

    floor_shapely = Polygon(floor_poly)
    if not floor_shapely.is_valid:
        floor_shapely = floor_shapely.buffer(0)

    # Rooms: build Shapely polygons and subtract smaller enclosed sub-rooms from larger open rooms so they partition cleanly
    raw_rooms = parsed.get("rooms") or []
    room_entries: list[tuple[float, dict[str, Any], Polygon]] = []
    for rm in raw_rooms[:30]:
        if not isinstance(rm, dict):
            continue
        r_geom: Polygon | None = None
        if isinstance(rm.get("polygon"), list) and len(rm["polygon"]) >= 3:
            pts = []
            for pt in rm["polygon"]:
                if isinstance(pt, list) and len(pt) == 2:
                    try:
                        mx, my = _to_m(float(pt[0]), float(pt[1]))
                        pts.append((mx, my))
                    except (TypeError, ValueError):
                        pass
            if len(pts) >= 3:
                g = Polygon(pts)
                if not g.is_valid:
                    g = g.buffer(0)
                if isinstance(g, MultiPolygon):
                    g = max(g.geoms, key=lambda p: p.area)
                if isinstance(g, Polygon) and g.area >= 0.8:
                    r_geom = g
        if r_geom is None:
            bm = _box_to_m(rm.get("box"))
            if bm is not None:
                x0_m, y0_m, x1_m, y1_m = bm
                r_geom = Polygon([(x0_m, y0_m), (x1_m, y0_m), (x1_m, y1_m), (x0_m, y1_m)])
        if r_geom is None:
            continue
        clipped = r_geom.intersection(floor_shapely)
        if isinstance(clipped, MultiPolygon):
            clipped = max(clipped.geoms, key=lambda p: p.area)
        if not isinstance(clipped, Polygon) or clipped.area < 0.8:
            continue
        rkind = str(rm.get("kind") or "other").strip().lower()
        if rkind not in ROOM_PROFILES:
            rkind = "other"
        def_name, def_mon, _, _ = ROOM_PROFILES[rkind]
        rname = str(rm.get("name") or def_name).strip()[:40] or def_name
        mon = False if rkind in ("restroom", "changing_room") else (def_mon if rm.get("monitor") is None else bool(rm.get("monitor")))
        room_entries.append((clipped.area, {"name": rname, "kind": rkind, "monitor": mon}, clipped))

    # Sort smallest-first so enclosed sub-rooms carve cleanly out of larger parent/open rooms
    room_entries.sort(key=lambda t: t[0])
    claimed = Polygon()
    final_rooms: list[dict[str, Any]] = []
    for _, meta_r, r_geom in room_entries:
        diff = r_geom.difference(claimed) if not claimed.is_empty else r_geom
        if isinstance(diff, MultiPolygon):
            diff = max(diff.geoms, key=lambda p: p.area)
        if not isinstance(diff, Polygon) or diff.area < 0.8:
            continue
        pts = _extract_poly_coords(diff)
        if len(pts) < 3:
            continue
        claimed = claimed.union(diff)
        final_rooms.append({
            "id": f"ROOM-{len(final_rooms) + 1}",
            "name": meta_r["name"],
            "kind": meta_r["kind"],
            "polygon": pts,
            "monitor": meta_r["monitor"],
            "areaM2": _round2(diff.area),
        })
    # Sort largest room first for clean UI presentation; guarantee at least 1 floor room if Vision omitted rooms
    final_rooms.sort(key=lambda r: float(r.get("areaM2", 0.0)), reverse=True)
    if not final_rooms and len(floor_poly) >= 3:
        final_rooms.append({
            "id": "ROOM-1",
            "name": "Main Floor",
            "kind": "other",
            "polygon": floor_poly,
            "monitor": True,
            "areaM2": _round2(floor_shapely.area),
        })
    for idx_r, r in enumerate(final_rooms, 1):
        r["id"] = f"ROOM-{idx_r}"

    obstacles: list[dict[str, Any]] = []

    # Interior partition walls (H/V edge-snapped + diagonal/angled partition support)
    part_segs: list[tuple[bool, float, float, float]] = []  # (is_horiz, fixed_coord, span_lo, span_hi)
    diag_parts: list[tuple[float, float, float, float]] = []
    for pt in (parsed.get("partitions") or [])[:50]:
        if not isinstance(pt, dict):
            continue
        try:
            x1_m, y1_m = _to_m(float(pt["x1"]), float(pt["y1"]))
            x2_m, y2_m = _to_m(float(pt["x2"]), float(pt["y2"]))
        except (KeyError, TypeError, ValueError):
            continue
        seg_len = math.hypot(x2_m - x1_m, y2_m - y1_m)
        if seg_len < 0.45:
            continue
        is_horiz = abs(x2_m - x1_m) >= abs(y2_m - y1_m) * 3.0
        is_vert = abs(y2_m - y1_m) >= abs(x2_m - x1_m) * 3.0
        if not (is_horiz or is_vert):
            diag_parts.append((x1_m, y1_m, x2_m, y2_m))
            continue
        x1_m, y1_m, x2_m, y2_m = _snap_partition_to_ink(crop_dark, x1_m, y1_m, x2_m, y2_m, width_m, height_m)
        # Skip segments lying right on the outer perimeter
        mx_c, my_c = 0.5 * (x1_m + x2_m), 0.5 * (y1_m + y2_m)
        if (is_horiz and (my_c < 0.22 or my_c > height_m - 0.22)) or (
            is_vert and (mx_c < 0.22 or mx_c > width_m - 0.22)
        ):
            continue
        if is_horiz:
            lo, hi = min(x1_m, x2_m), max(x1_m, x2_m)
            if lo < 0.32:
                lo = 0.0
            if hi > width_m - 0.32:
                hi = width_m
            part_segs.append((True, my_c, lo, hi))
        else:
            lo, hi = min(y1_m, y2_m), max(y1_m, y2_m)
            if lo < 0.32:
                lo = 0.0
            if hi > height_m - 0.32:
                hi = height_m
            part_segs.append((False, mx_c, lo, hi))

    # Snap partition endpoints to perpendicular partitions for flush T/L-junctions
    snapped_parts: list[tuple[bool, float, float, float]] = []
    for is_h, fixed_c, lo, hi in part_segs:
        for o_h, o_fixed, o_lo, o_hi in part_segs:
            if o_h == is_h:
                continue
            if o_lo - 0.35 <= fixed_c <= o_hi + 0.35:
                if abs(lo - o_fixed) <= 0.32:
                    lo = o_fixed
                if abs(hi - o_fixed) <= 0.32:
                    hi = o_fixed
        if (hi - lo) >= 0.40:
            snapped_parts.append((is_h, fixed_c, lo, hi))

    thick = 0.15
    for is_h, fixed_c, lo, hi in snapped_parts:
        if is_h:
            obstacles.append({
                "name": "Partition Wall",
                "type": "shelf",
                "fixture": "partition",
                "x": _round2(lo),
                "y": _round2(max(0.0, fixed_c - thick * 0.5)),
                "w": _round2(hi - lo),
                "h": thick,
                "elev": ceiling_height,
                "angle": 0.0,
            })
        else:
            obstacles.append({
                "name": "Partition Wall",
                "type": "shelf",
                "fixture": "partition",
                "x": _round2(max(0.0, fixed_c - thick * 0.5)),
                "y": _round2(lo),
                "w": thick,
                "h": _round2(hi - lo),
                "elev": ceiling_height,
                "angle": 0.0,
            })

    for dx1, dy1, dx2, dy2 in diag_parts:
        seg_len = math.hypot(dx2 - dx1, dy2 - dy1)
        ang_deg = round(((math.degrees(math.atan2(dy2 - dy1, dx2 - dx1)) % 360.0) + 360.0) % 360.0, 1)
        cx_d = 0.5 * (dx1 + dx2)
        cy_d = 0.5 * (dy1 + dy2)
        obstacles.append({
            "name": "Partition Wall",
            "type": "shelf",
            "fixture": "partition",
            "x": _round2(max(0.0, min(width_m - seg_len, cx_d - seg_len * 0.5))),
            "y": _round2(max(0.0, min(height_m - thick, cy_d - thick * 0.5))),
            "w": _round2(seg_len),
            "h": thick,
            "elev": ceiling_height,
            "angle": ang_deg,
        })

    # Doors / Entrances (strict window exclusion + explicit wallAxis + partition-axis snapping)
    for d in (parsed.get("doors") or [])[:25]:
        if not isinstance(d, dict):
            continue
        raw_dname = str(d.get("name") or "").strip()
        if raw_dname and (_WINDOW_RE.search(_strip_accents_upper(raw_dname)) or "KINH" in _strip_accents_upper(raw_dname)):
            continue
        bm = _box_to_m(d.get("box"))
        if bm is None:
            continue
        dx0, dy0, dx1, dy1 = bm
        dw, dh = dx1 - dx0, dy1 - dy0
        dcx, dcy = 0.5 * (dx0 + dx1), 0.5 * (dy0 + dy1)
        dname = (raw_dname or ("Main Entrance" if d.get("isExterior") else "Door"))[:40]
        is_ext = bool(d.get("isExterior"))
        wall_axis = str(d.get("wallAxis") or "").strip().lower()

        if is_ext:
            # Snap exterior door flush to the closest perimeter side with crisp 0.28m thickness
            dists = {"top": dy0, "bottom": height_m - dy1, "left": dx0, "right": width_m - dx1}
            side = min(dists, key=dists.get)
            if side in ("top", "bottom"):
                w_d = max(0.75, min(3.2, dw))
                x_d = max(0.0, min(width_m - w_d, dx0))
                y_d = 0.0 if side == "top" else max(0.0, height_m - 0.28)
                h_d = 0.28
            else:
                h_d = max(0.75, min(3.2, dh))
                y_d = max(0.0, min(height_m - h_d, dy0))
                x_d = 0.0 if side == "left" else max(0.0, width_m - 0.28)
                w_d = 0.28
        else:
            # Snap interior door onto nearest partition wall and inherit its axis so swing-arc boxes never flip 90 deg
            best_part: tuple[float, bool, float] | None = None
            for is_h, fixed_c, lo, hi in snapped_parts:
                if is_h and (lo - 0.45) <= dcx <= (hi + 0.45):
                    dist_p = abs(dcy - fixed_c)
                    if dist_p <= 0.65 and (best_part is None or dist_p < best_part[0]):
                        best_part = (dist_p, True, fixed_c)
                elif (not is_h) and (lo - 0.45) <= dcy <= (hi + 0.45):
                    dist_p = abs(dcx - fixed_c)
                    if dist_p <= 0.65 and (best_part is None or dist_p < best_part[0]):
                        best_part = (dist_p, False, fixed_c)

            if best_part is not None:
                _, part_is_h, part_fixed = best_part
                door_is_h = part_is_h
                if door_is_h:
                    w_d = max(0.65, min(2.2, max(dw, min(dh, 1.1))))
                    h_d = 0.26
                    x_d = max(0.0, min(width_m - w_d, dcx - w_d * 0.5))
                    y_d = max(0.0, min(height_m - h_d, part_fixed - 0.13))
                else:
                    w_d = 0.26
                    h_d = max(0.65, min(2.2, max(dh, min(dw, 1.1))))
                    x_d = max(0.0, min(width_m - w_d, part_fixed - 0.13))
                    y_d = max(0.0, min(height_m - h_d, dcy - h_d * 0.5))
            else:
                door_is_h = (wall_axis == "horizontal") if wall_axis in ("horizontal", "vertical") else (dw >= dh)
                if door_is_h:
                    w_d = max(0.65, min(2.4, dw))
                    h_d = 0.26
                    x_d = max(0.0, min(width_m - w_d, dx0))
                    y_d = max(0.0, min(height_m - h_d, dcy - 0.13))
                else:
                    w_d = 0.26
                    h_d = max(0.65, min(2.4, dh))
                    x_d = max(0.0, min(width_m - w_d, dcx - 0.13))
                    y_d = max(0.0, min(height_m - h_d, dy0))
        obstacles.append({
            "name": dname,
            "type": "entrance",
            "x": _round2(x_d),
            "y": _round2(y_d),
            "w": _round2(w_d),
            "h": _round2(h_d),
            "elev": 2.2,
            "angle": 0.0,
        })

    # Physical fixtures & furniture (edge-snapped onto real CAD ink boundaries)
    for o in (parsed.get("obstacles") or [])[:80]:
        if not isinstance(o, dict):
            continue
        bm = _box_to_m(o.get("box"))
        if bm is None:
            continue
        ox0, oy0, ox1, oy1 = _snap_box_to_ink(crop_dark, bm[0], bm[1], bm[2], bm[3], width_m, height_m)
        ow, oh = ox1 - ox0, oy1 - oy0
        if ow < 0.20 or oh < 0.20 or (ow * oh) > (width_m * height_m) * 0.35:
            continue
        otype = str(o.get("type") or "shelf").strip().lower()
        if otype not in ("pos", "shelf", "entrance"):
            otype = "shelf"
        ofix = o.get("fixture") if (otype == "shelf" and o.get("fixture") in VALID_FIXTURES) else None
        if otype == "shelf" and not ofix:
            ofix = "gondola"
        raw_elev = o.get("elev")
        if ofix in ("partition", "column"):
            oelev = ceiling_height
        elif isinstance(raw_elev, (int, float)) and math.isfinite(float(raw_elev)):
            oelev = max(0.3, min(ceiling_height, float(raw_elev)))
        else:
            oelev = DEFAULT_ELEV.get(ofix or otype, 1.45)
        item: dict[str, Any] = {
            "type": otype,
            "x": _round2(ox0),
            "y": _round2(oy0),
            "w": _round2(ow),
            "h": _round2(oh),
            "elev": _round2(oelev),
            "angle": 0.0,
        }
        if ofix:
            item["fixture"] = ofix
        shape_hint = str(o.get("shape") or "rect").strip().lower()
        fit_poly = _fit_shaped_obstacle_polygon(crop_dark, ox0, oy0, ox1, oy1, width_m, height_m, shape_hint)
        if fit_poly:
            item["polygon"] = fit_poly
        oname = str(o.get("name") or "").strip()[:40]
        if oname:
            item["name"] = oname
        # Deduplicate heavily overlapping non-wall obstacles
        dup = False
        for kept in obstacles:
            if kept.get("type") == "entrance" or kept.get("fixture") == "partition":
                continue
            ix = max(0.0, min(ox1, float(kept["x"]) + float(kept["w"])) - max(ox0, float(kept["x"])))
            iy = max(0.0, min(oy1, float(kept["y"]) + float(kept["h"])) - max(oy0, float(kept["y"])))
            inter = ix * iy
            if inter > 0.65 * min(ow * oh, float(kept["w"]) * float(kept["h"])):
                dup = True
                break
        if not dup:
            obstacles.append(item)

    # Exterior storefront windows (snapped cleanly onto outer perimeter walls, never overlapping doors)
    final_windows: list[dict[str, Any]] = []
    ext_doors = [o for o in obstacles if o.get("type") == "entrance"]
    for win in (parsed.get("windows") or [])[:30]:
        if not isinstance(win, dict):
            continue
        try:
            wx1, wy1 = _to_m(float(win["x1"]), float(win["y1"]))
            wx2, wy2 = _to_m(float(win["x2"]), float(win["y2"]))
        except (KeyError, TypeError, ValueError):
            continue
        if math.hypot(wx2 - wx1, wy2 - wy1) < 0.45:
            continue
        wmx, wmy = 0.5 * (wx1 + wx2), 0.5 * (wy1 + wy2)
        is_h_win = abs(wx2 - wx1) >= abs(wy2 - wy1)
        if is_h_win:
            if wmy <= 0.55:
                wy1 = wy2 = 0.0
            elif wmy >= height_m - 0.55:
                wy1 = wy2 = height_m
            else:
                continue
            wx1, wx2 = min(wx1, wx2), max(wx1, wx2)
            overlaps_door = any(
                abs((float(d["y"]) + float(d["h"]) * 0.5) - wy1) <= 0.45
                and max(0.0, min(wx2, float(d["x"]) + float(d["w"])) - max(wx1, float(d["x"]))) > 0.45 * (wx2 - wx1)
                for d in ext_doors
            )
            if overlaps_door:
                continue
            dup_w = any(
                abs(fw["y1"] - wy1) <= 0.20
                and max(0.0, min(wx2, fw["x2"]) - max(wx1, fw["x1"])) > 0.50 * min(wx2 - wx1, fw["x2"] - fw["x1"])
                for fw in final_windows
                if abs(fw["y1"] - fw["y2"]) <= 0.05
            )
            if dup_w:
                continue
        else:
            if wmx <= 0.55:
                wx1 = wx2 = 0.0
            elif wmx >= width_m - 0.55:
                wx1 = wx2 = width_m
            else:
                continue
            wy1, wy2 = min(wy1, wy2), max(wy1, wy2)
            overlaps_door = any(
                abs((float(d["x"]) + float(d["w"]) * 0.5) - wx1) <= 0.45
                and max(0.0, min(wy2, float(d["y"]) + float(d["h"])) - max(wy1, float(d["y"]))) > 0.45 * (wy2 - wy1)
                for d in ext_doors
            )
            if overlaps_door:
                continue
            dup_w = any(
                abs(fw["x1"] - wx1) <= 0.20
                and max(0.0, min(wy2, fw["y2"]) - max(wy1, fw["y1"])) > 0.50 * min(wy2 - wy1, fw["y2"] - fw["y1"])
                for fw in final_windows
                if abs(fw["x1"] - fw["x2"]) <= 0.05
            )
            if dup_w:
                continue
        sill_m = float(win["sillM"]) if isinstance(win.get("sillM"), (int, float)) and math.isfinite(float(win["sillM"])) else 0.6
        win_h = float(win["heightM"]) if isinstance(win.get("heightM"), (int, float)) and math.isfinite(float(win["heightM"])) else 1.85
        final_windows.append({
            "id": f"WIN-{len(final_windows) + 1}",
            "x1": _round2(wx1),
            "y1": _round2(wy1),
            "x2": _round2(wx2),
            "y2": _round2(wy2),
            "sillM": _round2(max(0.0, min(ceiling_height - 0.6, sill_m))),
            "heightM": _round2(max(0.4, min(ceiling_height - 0.15, win_h))),
            "label": str(win.get("label") or "Window").strip()[:32],
        })

    # Guard against degenerate/empty Vision responses (e.g. missed all fixtures & doors on a populated plan)
    non_part_obs = sum(1 for o in obstacles if o.get("fixture") != "partition")
    if non_part_obs == 0 and len(final_rooms) <= 1:
        return None

    crop_img = disp_img[ry0:ry1, rx0:rx1]
    ok_crop, enc_crop = cv2.imencode(".jpg", crop_img, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
    underlay_url = f"data:image/jpeg;base64,{base64.b64encode(enc_crop.tobytes()).decode('ascii')}" if ok_crop else None

    if progress_cb:
        progress_cb("done", 98, "Hoàn tất trích xuất bản vẽ…")

    return normalize_layout_draft(
        name=name,
        width_m=width_m,
        height_m=height_m,
        ceiling_height=ceiling_height,
        floor_polygon=floor_poly,
        obstacles=obstacles,
        mode=f"vision-first:{used_model}" if used_model else "vision-first",
        confidence=0.90 if (est_w or est_h or width_override or height_override or m_per_px) else 0.80,
        warnings=warnings,
        underlay_data_url=underlay_url,
        rooms=final_rooms or None,
        windows=final_windows or None,
    )
