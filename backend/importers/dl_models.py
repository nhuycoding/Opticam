"""Local PyTorch/Transformers floor-plan engines: CubiCasa5k wall segmentation & RT-DETRv2 CAD doors."""

from __future__ import annotations

import os
from typing import Any, Callable

import cv2
import numpy as np

_WALL_PROC: Any = None
_WALL_MODEL: Any = None
_DOOR_PROC: Any = None
_DOOR_MODEL: Any = None
_DL_INIT_FAILED = False


def _dl_enabled() -> bool:
    return os.getenv("OPTICAM_DISABLE_LOCAL_DL", "").strip() not in ("1", "true", "yes")


def _load_wall_model() -> tuple[Any, Any]:
    global _WALL_PROC, _WALL_MODEL, _DL_INIT_FAILED
    if _WALL_MODEL is not None:
        return _WALL_PROC, _WALL_MODEL
    if _DL_INIT_FAILED or not _dl_enabled():
        return None, None
    try:
        from transformers import AutoImageProcessor, Mask2FormerForUniversalSegmentation

        repo = "phungpx/mask2former-swin-base-cubicassa"
        _WALL_PROC = AutoImageProcessor.from_pretrained(repo)
        _WALL_MODEL = Mask2FormerForUniversalSegmentation.from_pretrained(repo)
        _WALL_MODEL.eval()
        return _WALL_PROC, _WALL_MODEL
    except Exception:
        _DL_INIT_FAILED = True
        return None, None


def _load_door_model() -> tuple[Any, Any]:
    global _DOOR_PROC, _DOOR_MODEL, _DL_INIT_FAILED
    if _DOOR_MODEL is not None:
        return _DOOR_PROC, _DOOR_MODEL
    if _DL_INIT_FAILED or not _dl_enabled():
        return None, None
    try:
        from transformers import AutoImageProcessor, AutoModelForObjectDetection

        repo = "joshlyman/rtdetrv2-floorplancad-doors"
        _DOOR_PROC = AutoImageProcessor.from_pretrained(repo)
        _DOOR_MODEL = AutoModelForObjectDetection.from_pretrained(repo)
        _DOOR_MODEL.eval()
        return _DOOR_PROC, _DOOR_MODEL
    except Exception:
        return None, None


def predict_cubicasa_wall_mask(img_bgr: np.ndarray) -> np.ndarray | None:
    """Return a crisp 0/255 architectural wall mask using Mask2Former trained on CubiCasa5k."""
    proc, model = _load_wall_model()
    if proc is None or model is None:
        return None
    try:
        import torch
        from PIL import Image

        ih, iw = img_bgr.shape[:2]
        pil_img = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
        inputs = proc(images=pil_img, return_tensors="pt")
        with torch.no_grad():
            outputs = model(**inputs)
        seg = proc.post_process_instance_segmentation(outputs, threshold=0.5, target_sizes=[(ih, iw)])[0]
        seg_np = seg["segmentation"].cpu().numpy()
        # Instance segmentation marks background as -1 and detected wall instances as >= 0
        mask = np.where(seg_np >= 0, np.uint8(255), np.uint8(0))
        if np.mean(mask > 0) < 0.005 or np.mean(mask > 0) > 0.45:
            return None
        return mask
    except Exception:
        return None


def predict_cad_doors(img_bgr: np.ndarray, threshold: float = 0.45) -> list[dict[str, Any]]:
    """Detect single_door, double_door, sliding_door bounding boxes in pixel coordinates."""
    proc, model = _load_door_model()
    if proc is None or model is None:
        return []
    try:
        import torch
        from PIL import Image

        ih, iw = img_bgr.shape[:2]
        pil_img = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
        inputs = proc(images=pil_img, return_tensors="pt")
        with torch.no_grad():
            outputs = model(**inputs)
        target_sizes = torch.tensor([[ih, iw]])
        res = proc.post_process_object_detection(outputs, target_sizes=target_sizes, threshold=threshold)[0]
        doors: list[dict[str, Any]] = []
        id2label = getattr(model.config, "id2label", {})
        for score, label_id, box in zip(res["scores"], res["labels"], res["boxes"]):
            x0, y0, x1, y1 = [float(v) for v in box.tolist()]
            doors.append({
                "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "label": str(id2label.get(int(label_id), "door")),
                "score": float(score),
            })
        return doors
    except Exception:
        return []


def _compute_tile_boxes(iw: int, ih: int, tile_size: int = 1024, overlap: float = 0.22) -> list[tuple[int, int, int, int]]:
    """Compute overlapping (x0, y0, x1, y1) sliding-window tile boxes capped at ~12 tiles for CPU budget."""
    eff_tile = tile_size
    while True:
        step = max(128, int(round(eff_tile * (1.0 - overlap))))
        xs = [0]
        while xs[-1] + eff_tile < iw:
            xs.append(min(iw - eff_tile, xs[-1] + step))
            if xs[-1] == xs[-2]:
                break
        ys = [0]
        while ys[-1] + eff_tile < ih:
            ys.append(min(ih - eff_tile, ys[-1] + step))
            if ys[-1] == ys[-2]:
                break
        if len(xs) * len(ys) <= 12 or eff_tile >= max(iw, ih):
            break
        eff_tile = int(eff_tile * 1.35)
    boxes: list[tuple[int, int, int, int]] = []
    for y0 in ys:
        y1 = min(ih, y0 + eff_tile)
        for x0 in xs:
            x1 = min(iw, x0 + eff_tile)
            boxes.append((x0, y0, x1, y1))
    return boxes


def _nms_door_boxes(doors: list[dict[str, Any]], iou_thresh: float = 0.45) -> list[dict[str, Any]]:
    ordered = sorted(doors, key=lambda d: float(d.get("score", 0.0)), reverse=True)
    kept: list[dict[str, Any]] = []
    for d in ordered:
        ax0, ay0, ax1, ay1 = float(d["x0"]), float(d["y0"]), float(d["x1"]), float(d["y1"])
        area_a = max(1e-6, (ax1 - ax0) * (ay1 - ay0))
        dup = False
        for k in kept:
            if k.get("label") != d.get("label"):
                continue
            bx0, by0, bx1, by1 = float(k["x0"]), float(k["y0"]), float(k["x1"]), float(k["y1"])
            ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
            iy = max(0.0, min(ay1, by1) - max(ay0, by0))
            inter = ix * iy
            if inter <= 0:
                continue
            area_b = max(1e-6, (bx1 - bx0) * (by1 - by0))
            iou = inter / (area_a + area_b - inter)
            if iou >= iou_thresh or (inter / min(area_a, area_b)) >= 0.70:
                dup = True
                break
        if not dup:
            kept.append(d)
    return kept


def predict_cubicasa_wall_mask_tiled(
    img_bgr: np.ndarray,
    tile_size: int = 1024,
    overlap: float = 0.22,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> np.ndarray | None:
    """Sliding-window Mask2Former wall segmentation with 2D Hann feathering + global context fusion."""
    if not _dl_enabled():
        return None
    ih, iw = img_bgr.shape[:2]
    if max(iw, ih) <= 950:
        if progress_cb:
            progress_cb("walls", 38, "Đang tách tường kiến trúc (CubiCasa5k)…")
        return predict_cubicasa_wall_mask(img_bgr)

    if progress_cb:
        progress_cb("walls", 28, "Đang phân tích khung tường tổng thể…")
    global_mask = predict_cubicasa_wall_mask(img_bgr)
    tiles = _compute_tile_boxes(iw, ih, tile_size=tile_size, overlap=overlap)
    acc_prob = np.zeros((ih, iw), dtype=np.float32)
    acc_wt = np.zeros((ih, iw), dtype=np.float32)
    n_tiles = max(1, len(tiles))

    for idx, (tx0, ty0, tx1, ty1) in enumerate(tiles):
        if progress_cb:
            pct = 32 + int(round(((idx + 0.5) / n_tiles) * 20))
            progress_cb("walls", pct, f"Đang tách tường kiến trúc (ô {idx + 1}/{n_tiles})…")
        tile_mask = predict_cubicasa_wall_mask(img_bgr[ty0:ty1, tx0:tx1])
        if tile_mask is None:
            continue
        th, tw = ty1 - ty0, tx1 - tx0
        wy = np.hanning(th) if th >= 4 else np.ones(th, dtype=np.float32)
        wx = np.hanning(tw) if tw >= 4 else np.ones(tw, dtype=np.float32)
        weight = np.outer(wy, wx).astype(np.float32) + 0.05
        acc_prob[ty0:ty1, tx0:tx1] += (tile_mask > 0).astype(np.float32) * weight
        acc_wt[ty0:ty1, tx0:tx1] += weight

    has_tiled = np.any(acc_wt > 0)
    if not has_tiled:
        return global_mask
    tiled_prob = np.where(acc_wt > 0, acc_prob / np.maximum(1e-6, acc_wt), 0.0)
    if global_mask is not None:
        global_prob = (global_mask > 0).astype(np.float32)
        fused = 0.35 * global_prob + 0.65 * tiled_prob
    else:
        fused = tiled_prob
    out = np.where(fused >= 0.45, np.uint8(255), np.uint8(0))
    if np.mean(out > 0) < 0.005:
        return global_mask
    return out


def predict_cad_doors_tiled(
    img_bgr: np.ndarray,
    threshold: float = 0.30,
    tile_size: int = 1024,
    overlap: float = 0.22,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> list[dict[str, Any]]:
    """Tiled + global RT-DETRv2 door detection merged via class-aware NMS."""
    if not _dl_enabled():
        return []
    ih, iw = img_bgr.shape[:2]
    if max(iw, ih) <= 950:
        if progress_cb:
            progress_cb("doors", 62, "Đang nhận diện cửa & lối vào…")
        return predict_cad_doors(img_bgr, threshold=threshold)

    all_doors = list(predict_cad_doors(img_bgr, threshold=threshold))
    tiles = _compute_tile_boxes(iw, ih, tile_size=tile_size, overlap=overlap)
    n_tiles = max(1, len(tiles))
    for idx, (tx0, ty0, tx1, ty1) in enumerate(tiles):
        if progress_cb:
            pct = 57 + int(round(((idx + 0.5) / n_tiles) * 12))
            progress_cb("doors", pct, f"Đang quét cửa trên ô {idx + 1}/{n_tiles}…")
        td = predict_cad_doors(img_bgr[ty0:ty1, tx0:tx1], threshold=threshold)
        for d in td:
            all_doors.append({
                "x0": float(d["x0"]) + tx0,
                "y0": float(d["y0"]) + ty0,
                "x1": float(d["x1"]) + tx0,
                "y1": float(d["y1"]) + ty0,
                "label": d["label"],
                "score": float(d["score"]),
            })
    return _nms_door_boxes(all_doors)
