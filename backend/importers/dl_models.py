"""Local PyTorch/Transformers floor-plan engines: CubiCasa5k wall segmentation & RT-DETRv2 CAD doors."""

from __future__ import annotations

import os
from typing import Any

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
