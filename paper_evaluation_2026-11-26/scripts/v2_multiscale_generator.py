"""Multi-scale unseen retail generator (50-2000 m2) and 5-seed preset perturbation builder."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

from synthetic_layouts import (
    _clamp,
    _obs_poly,
    _place_obstacle,
    _round2,
    _sat_collide,
    _snap,
    mulberry32,
    random_layout_dict,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_SAMPLES = ROOT / "data_samples"


def all_preset_files() -> list[str]:
    return sorted(p.name for p in DATA_SAMPLES.glob("*.json"))


def load_all_24_presets() -> list[tuple[str, dict[str, Any]]]:
    out = []
    for fname in all_preset_files():
        raw = json.loads((DATA_SAMPLES / fname).read_text(encoding="utf-8"))
        out.append((fname, raw))
    return out


def default_preset_k(fname: str, raw: dict[str, Any]) -> int:
    area = float(raw["widthM"]) * float(raw["heightM"])
    cams = raw.get("cameras") or []
    if len(cams) > 0:
        return len(cams)
    if area <= 65:
        return 4
    if area <= 90:
        return 4
    if area <= 150:
        return 5
    return max(6, round(area / 35.0))


def default_eval_ks(fname: str, raw: dict[str, Any]) -> tuple[list[int], bool, int]:
    """Return (explicit_ks, compute_min_k_range, min_k_max)."""
    area = float(raw["widthM"]) * float(raw["heightM"])
    pk = default_preset_k(fname, raw)
    if area >= 1000:
        return [20, 40, 60, 100], False, 100
    if area >= 400:
        return sorted({max(6, pk // 2), pk, min(40, pk * 2)}), False, min(40, pk * 2)
    if area >= 150:
        mmax = max(12, pk + 4)
        return sorted({3, 4, 5, pk, mmax}), True, mmax
    mmax = max(8, pk + 3)
    return sorted({3, 4, pk}), True, mmax


def perturb_preset_layout(fname: str, raw: dict[str, Any], fold: int, seed: int) -> dict[str, Any]:
    """Create a realistic architectural perturbation fold (1..5) of a real store preset."""
    r = mulberry32(seed)
    d = copy.deepcopy(raw)
    d["name"] = f"{raw.get('name', fname)} [Fold {fold}]"

    # Perturb ceiling height subtly within [2.6, 5.5]
    ch = float(d.get("ceilingHeight", 3.2))
    delta_ch = (r() - 0.5) * 0.40
    d["ceilingHeight"] = _round2(_clamp(ch + delta_ch, 2.6, 5.5))

    W = float(d["widthM"])
    H = float(d["heightM"])
    area = W * H
    obstacles = d.get("obstacles", [])

    # Perturb shelf elevations slightly & riskWmax within +-0.30, and small safe XY shifts for larger stores
    cat_pool = ["high", "standard", "standard", "bulky"]
    for idx, obs in enumerate(obstacles):
        otype = obs.get("type", "shelf")
        if otype == "entrance":
            continue
        if otype == "shelf":
            elev = float(obs.get("elev", 1.8))
            if elev >= 1.2:
                obs["elev"] = _round2(_clamp(elev + (r() - 0.5) * 0.20, 1.35, min(2.3, d["ceilingHeight"] - 0.5)))
            if "riskWmax" in obs and obs["riskWmax"] is not None:
                obs["riskWmax"] = _round2(_clamp(float(obs["riskWmax"]) + (r() - 0.5) * 0.5, 1.2, 5.0))
            elif fold >= 3 and obs.get("fixture") in ("gondola", "wall-shelf", "endcap", None):
                if r() < 0.25:
                    obs["riskCategory"] = cat_pool[math.floor(r() * len(cat_pool))]

        # Attempt tiny grid-safe shift on non-edge shelves when fold changes spatial phase
        if area <= 300 and otype == "shelf" and obs.get("fixture") in ("gondola", "promo-island", None) and abs(float(obs.get("angle", 0.0))) < 1e-6:
            shift = (-0.25 if fold % 2 == 1 else 0.25) * (1 if r() < 0.5 else 0)
            if shift != 0.0 and obs["x"] + shift >= 0.4 and obs["x"] + obs["w"] + shift <= W - 0.4:
                cand = {**obs, "x": _round2(obs["x"] + shift)}
                cpoly = _obs_poly(cand)
                if not any(i != idx and _sat_collide(cpoly, _obs_poly(o2)) for i, o2 in enumerate(obstacles)):
                    obs["x"] = cand["x"]

    # Vary camera optics on fold 4 and fold 5 (e.g., 78-95 deg FOV, 9-12m range) while keeping count
    if fold in (4, 5):
        fov_opt = 78 if fold == 4 else 95
        range_opt = 9.0 if fold == 4 else 12.0
        for cam in d.get("cameras", []):
            cam["fov"] = fov_opt
            cam["range"] = range_opt
    return d


def _point_in_poly(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_int = x1 + (y - y1) * (x2 - x1) / ((y2 - y1) or 1e-12)
            if x < x_int:
                inside = not inside
    return inside


def _poly_contains_rect(ox: float, oy: float, ow: float, oh: float, poly: list[tuple[float, float]], margin: float = 0.2) -> bool:
    for px, py in ((ox + margin, oy + margin), (ox + ow - margin, oy + margin), (ox + ow - margin, oy + oh - margin), (ox + margin, oy + oh - margin)):
        if not _point_in_poly(px, py, poly):
            return False
    return True


def generate_small_variant(seed: int) -> dict[str, Any]:
    """50-120 m2 unseen c-store with chamfered/L-shape/rect footprint and CRAVED tiers."""
    r = mulberry32(seed)
    shape = seed % 3
    if shape == 0:
        # Standard c-store 50-110 m2 with optional tall 1.8m parallel aisles + CRAVED mix
        d = random_layout_dict(seed, assign_risk_profiles=True)
        d["ceilingHeight"] = _round2(2.8 + r() * 0.8)
        return d

    W = float([9.0, 10.0, 11.0, 12.0][math.floor(r() * 4)])
    H = float([6.5, 7.5, 8.5, 9.5][math.floor(r() * 4)])
    if shape == 1:
        # Chamfered corner store
        cut = _snap(1.5 + r() * 1.5, 0.5)
        fp = [(0.0, 0.0), (W - cut, 0.0), (W, cut), (W, H), (0.0, H)]
    else:
        # L-shaped corner store
        cw = _snap(2.5 + r() * 2.0, 0.5)
        ch = _snap(2.0 + r() * 1.5, 0.5)
        fp = [(0.0, 0.0), (W - cw, 0.0), (W - cw, ch), (W, ch), (W, H), (0.0, H)]

    obs: list[dict[str, Any]] = []

    def try_add(o: dict[str, Any], pad: float = 0.4) -> bool:
        if not _poly_contains_rect(o["x"], o["y"], o["w"], o["h"], fp, margin=0.05):
            return False
        inf = {**o, "x": o["x"] - pad, "y": o["y"] - pad, "w": o["w"] + 2 * pad, "h": o["h"] + 2 * pad}
        ip = _obs_poly(inf)
        if any(_sat_collide(ip, _obs_poly(q)) for q in obs):
            return False
        obs.append(o)
        return True

    # POS in safe bottom-left
    try_add({"id": "pos_1", "type": "pos", "label": "Quầy POS", "x": 1.0, "y": _round2(H - 1.8), "w": 2.0, "h": 0.9, "elev": 1.1, "angle": 0.0}, pad=0.2)
    # Entrance on left wall or bottom
    obs.append({"id": "ent_1", "type": "entrance", "label": "Cửa chính", "x": 0.0, "y": 1.0, "w": 0.2, "h": 1.6, "elev": 2.2, "angle": 0.0})

    # Add 2-4 parallel aisles + optional cooler
    n_aisles = 2 + (seed % 3)
    for idx in range(n_aisles):
        gx = _snap(3.5 + idx * (1.7 + (seed % 2) * 0.3), 0.5)
        if gx + 0.8 >= W - 0.5:
            break
        gh = _snap(min(4.0, H - 2.5), 0.5)
        cat = ["high", "standard", "bulky"][idx % 3]
        try_add({"id": f"sh_{idx+1}", "type": "shelf", "fixture": "gondola", "label": f"Kệ {idx+1}", "x": gx, "y": 1.5, "w": 0.8, "h": gh, "elev": 1.75 if idx % 2 == 0 else 1.55, "angle": 0.0, "riskCategory": cat}, pad=0.35)

    return {
        "version": "1.0",
        "name": f"unseen_small_{seed}",
        "widthM": W,
        "heightM": H,
        "gridM": 0.5,
        "ceilingHeight": _round2(3.0 + r() * 0.6),
        "pixelsPerMeter": 68,
        "floorPolygon": fp,
        "obstacles": obs,
        "risk": {},
        "riskStrokes": [],
        "targetHeight": 1.6,
        "cameras": [],
    }


def generate_mid_minimart(seed: int) -> dict[str, Any]:
    """150-360 m2 multi-room mini-mart with chamfer/L-cut, backroom/WC, and dense aisles."""
    r = mulberry32(seed)
    W = float([15.0, 16.0, 18.0, 20.0][math.floor(r() * 4)])
    H = float([10.0, 12.0, 14.0, 16.0][math.floor(r() * 4)])
    cut_w = _snap(3.0 + r() * 2.0, 0.5)
    cut_h = _snap(2.5 + r() * 1.5, 0.5)
    fp = [(0.0, 0.0), (W - cut_w, 0.0), (W - cut_w, cut_h), (W, cut_h), (W, H), (0.0, H)]

    # Unmonitored storage room at top-left
    st_w = _snap(3.5 + r() * 1.5, 0.5)
    st_h = _snap(3.0 + r() * 1.0, 0.5)
    rooms = [
        {"id": "rm_retail", "name": "Khu bán hàng", "kind": "retail", "monitor": True, "polygon": fp},
        {"id": "rm_storage", "name": "Kho sau", "kind": "storage", "monitor": False, "polygon": [(0.0, 0.0), (st_w, 0.0), (st_w, st_h), (0.0, st_h)]},
    ]

    obs: list[dict[str, Any]] = [
        {"id": "ent_1", "type": "entrance", "label": "Cửa chính", "x": _round2(st_w + 1.5), "y": 0.0, "w": 2.0, "h": 0.2, "elev": 2.3, "angle": 0.0},
        {"id": "pos_1", "type": "pos", "label": "Quầy POS 1", "x": 1.0, "y": _round2(H - 2.2), "w": 2.4, "h": 0.9, "elev": 1.1, "angle": 0.0},
        {"id": "pos_2", "type": "pos", "label": "Quầy POS 2", "x": 4.2, "y": _round2(H - 2.2), "w": 2.0, "h": 0.9, "elev": 1.1, "angle": 0.0},
    ]

    aisle_step = 2.0 if seed % 2 == 0 else 2.4
    x_cur = st_w + 1.0
    idx = 0
    while x_cur + 1.0 < W - 1.2 and idx < 8:
        gy = _snap(max(cut_h + 1.0, 2.0), 0.5)
        gh = _snap(max(2.5, H - gy - 3.2), 0.5)
        if _poly_contains_rect(x_cur, gy, 0.9, gh, fp, margin=0.2):
            cat = ["high", "standard", "standard", "bulky"][idx % 4]
            obs.append({"id": f"sh_{idx+1}", "type": "shelf", "fixture": "gondola", "label": f"Dãy kệ {idx+1}", "x": _round2(x_cur), "y": _round2(gy), "w": 0.9, "h": _round2(gh), "elev": 1.8 if idx % 2 == 0 else 1.55, "angle": 0.0, "riskCategory": cat})
            idx += 1
        x_cur += aisle_step

    return {
        "version": "1.0",
        "name": f"unseen_mid_{seed}",
        "widthM": W,
        "heightM": H,
        "gridM": 0.5,
        "ceilingHeight": _round2(3.4 + r() * 0.8),
        "pixelsPerMeter": 48,
        "floorPolygon": fp,
        "rooms": rooms,
        "obstacles": obs,
        "risk": {},
        "riskStrokes": [],
        "targetHeight": 1.6,
        "cameras": [],
    }


def generate_large_supermarket(seed: int, mega_variant: bool = False) -> dict[str, Any]:
    """600-2000 m2 unseen multi-room supermarket testing high-K (24..100 cameras)."""
    r = mulberry32(seed)
    if mega_variant:
        W = float([48.0, 52.0, 56.0][math.floor(r() * 3)])
        H = float([32.0, 36.0, 40.0][math.floor(r() * 3)])
    else:
        W = float([28.0, 32.0, 36.0][math.floor(r() * 3)])
        H = float([22.0, 24.0, 28.0][math.floor(r() * 3)])

    cut = _snap(4.0 + r() * 3.0, 1.0)
    fp = [(0.0, 0.0), (W - cut, 0.0), (W, cut), (W, H), (0.0, H)]

    back_w = _snap(W * 0.16, 1.0)
    back_h = _snap(H * 0.35, 1.0)
    rooms = [
        {"id": "rm_main", "name": "Sàn bán lẻ", "kind": "retail", "monitor": True, "polygon": fp},
        {"id": "rm_back", "name": "Kho hậu cần", "kind": "storage", "monitor": False, "polygon": [(0.0, 0.0), (back_w, 0.0), (back_w, back_h), (0.0, back_h)]},
        {"id": "rm_wc", "name": "WC & Kỹ thuật", "kind": "restroom", "monitor": False, "polygon": [(0.0, back_h), (back_w, back_h), (back_w, back_h + 4.0), (0.0, back_h + 4.0)]},
    ]

    obs: list[dict[str, Any]] = [
        {"id": "ent_main", "type": "entrance", "label": "Cửa chính", "x": _round2(W * 0.45), "y": _round2(H - 0.2), "w": 3.5, "h": 0.2, "elev": 2.4, "angle": 0.0},
    ]

    # Checkout row near bottom
    n_pos = 5 if mega_variant else 3
    for p_idx in range(n_pos):
        px = _round2(back_w + 2.0 + p_idx * 4.0)
        if px + 2.5 < W - 3.0:
            obs.append({"id": f"pos_{p_idx+1}", "type": "pos", "label": f"Thu ngân {p_idx+1}", "x": px, "y": _round2(H - 4.0), "w": 2.2, "h": 1.0, "elev": 1.1, "angle": 0.0})

    # Dense parallel gondolas in two bays
    g_start_x = back_w + 2.5
    bay_gap = 2.6 if mega_variant else 2.4
    bay_y0, bay_y1 = 3.0, _round2(H - 8.5)
    mid_y = _round2((bay_y0 + bay_y1) * 0.5)
    bay_len = _round2(max(3.0, (bay_y1 - bay_y0 - 2.5) * 0.5))

    idx = 0
    x_cur = g_start_x
    while x_cur + 1.2 < W - cut - 1.5:
        for row_y in (bay_y0, mid_y + 1.2):
            if row_y + bay_len < H - 6.0 and _poly_contains_rect(x_cur, row_y, 1.1, bay_len, fp, margin=0.3):
                cat = ["high", "standard", "standard", "bulky"][idx % 4]
                obs.append({"id": f"g_{idx+1}", "type": "shelf", "fixture": "gondola", "label": f"Kệ {idx+1}", "x": _round2(x_cur), "y": row_y, "w": 1.1, "h": bay_len, "elev": 1.85 if idx % 3 != 2 else 1.5, "angle": 0.0, "riskCategory": cat})
                idx += 1
        x_cur += bay_gap

    return {
        "version": "1.0",
        "name": f"unseen_large_{seed}",
        "widthM": W,
        "heightM": H,
        "gridM": 1.0,
        "ceilingHeight": _round2(4.2 + r() * 1.0),
        "pixelsPerMeter": 32,
        "floorPolygon": fp,
        "rooms": rooms,
        "obstacles": obs,
        "risk": {},
        "riskStrokes": [],
        "targetHeight": 1.6,
        "cameras": [],
    }


def generate_unseen_cohort(cohort_idx: int, seed0: int, n_stores: int = 50) -> list[tuple[str, dict[str, Any], int, list[int], bool, int]]:
    """
    Generate 50 multi-scale unseen layouts:
      - 36 small c-stores (50-120 m2)
      - 8 mid-size mini-marts (150-360 m2)
      - 6 large supermarkets (600-2000 m2, including 2 mega stores testing K up to 60-100)
    """
    out = []
    for i in range(n_stores):
        seed = seed0 + i
        if i < 36:
            raw = generate_small_variant(seed)
            area = raw["widthM"] * raw["heightM"]
            pk = 4 if area <= 90 else 5
            ks = [3, 4, 5]
            comp_min = True
            mmax = 7
        elif i < 44:
            raw = generate_mid_minimart(seed)
            pk = 8
            ks = [6, 8, 10]
            comp_min = True
            mmax = 12
        else:
            mega = (i >= 48)
            raw = generate_large_supermarket(seed, mega_variant=mega)
            if mega:
                pk = 60 if i == 48 else 100
                ks = [40, pk]
                comp_min = False
                mmax = pk
            else:
                pk = 24
                ks = [16, 24]
                comp_min = False
                mmax = 24
        out.append((f"cohort{cohort_idx}_{raw['name']}.json", raw, pk, ks, comp_min, mmax))
    return out
