"""Tests for blueprint (DXF, PDF, PNG/JPG) and multi-photo importers."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OPTICAM_DISABLE_LOCAL_DL", "1")

import cv2
import ezdxf
import fitz
import numpy as np
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app  # noqa: E402

client = TestClient(app)


def _make_dxf_bytes() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # meters
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 6), (0, 6)], close=True, dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline([(1, 1), (3, 1), (3, 2), (1, 2)], close=True, dxfattribs={"layer": "POS"})
    msp.add_lwpolyline([(5, 2), (7, 2), (7, 2.8), (5, 2.8)], close=True, dxfattribs={"layer": "SHELF"})
    msp.add_arc((5, 0), radius=0.9, start_angle=0, end_angle=90, dxfattribs={"layer": "DOOR"})
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_raster_blueprint_bytes() -> bytes:
    img = np.full((480, 800, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (40, 40), (760, 440), (0, 0, 0), 8)
    cv2.rectangle(img, (260, 160), (420, 220), (0, 0, 0), -1)
    cv2.rectangle(img, (500, 140), (540, 320), (0, 0, 0), -1)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    return enc.tobytes()


def _make_vector_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    page.draw_rect(fitz.Rect(50, 50, 550, 350), color=(0, 0, 0), width=2)
    page.draw_rect(fitz.Rect(150, 120, 230, 180), color=(0, 0, 0), width=1.5)
    page.draw_rect(fitz.Rect(300, 100, 340, 260), color=(0, 0, 0), width=1.5)
    page.draw_rect(fitz.Rect(420, 100, 460, 260), color=(0, 0, 0), width=1.5)
    page.draw_rect(fitz.Rect(90, 240, 140, 300), color=(0, 0, 0), width=1.5)
    page.insert_text((270, 35), "10.0m")
    return doc.tobytes()


def _make_photo_bytes(seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    img = rng.integers(140, 220, size=(360, 480, 3), dtype=np.uint8)
    cv2.rectangle(img, (60, 140), (200, 320), (50, 70, 90), -1)
    cv2.rectangle(img, (260, 120), (420, 330), (80, 60, 40), -1)
    ok, enc = cv2.imencode(".jpg", img)
    assert ok
    return enc.tobytes()


def test_import_dxf_blueprint():
    dxf_bytes = _make_dxf_bytes()
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("store_plan.dxf", dxf_bytes, "application/dxf")},
        data={"ceilingHeight": "3.4"},
    )
    assert resp.status_code == 200
    data = resp.json()
    layout = data["layout"]
    assert data["meta"]["mode"] == "local-dxf"
    assert abs(layout["widthM"] - 10.0) < 0.2
    assert abs(layout["heightM"] - 6.0) < 0.2
    assert layout["ceilingHeight"] == 3.4
    assert len(layout["floorPolygon"]) == 4
    types = {o["type"] for o in layout["obstacles"]}
    assert "pos" in types and "shelf" in types and "entrance" in types


def test_import_raster_blueprint_with_calibration():
    png_bytes = _make_raster_blueprint_bytes()
    cal = json.dumps({"x1": 0.05, "y1": 0.5, "x2": 0.95, "y2": 0.5, "meters": 9.0})
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("scan.png", png_bytes, "image/png")},
        data={"calibrationLine": cal, "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["mode"] == "local-opencv"
    assert 8.8 <= data["layout"]["widthM"] <= 9.3
    assert len(data["layout"]["obstacles"]) >= 1
    assert data["meta"]["underlayDataUrl"].startswith("data:image/jpeg;base64,")


def test_import_vector_pdf_blueprint():
    pdf_bytes = _make_vector_pdf_bytes()
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("plan.pdf", pdf_bytes, "application/pdf")},
        data={"preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["mode"] == "local-vector-pdf"
    assert data["layout"]["widthM"] == 10.0
    assert len(data["layout"]["obstacles"]) >= 3


def test_import_photos_cpu_fallback_and_scale_line():
    p1 = _make_photo_bytes(1)
    p2 = _make_photo_bytes(2)
    scale_line = json.dumps({"imageIndex": 0, "x1": 0.1, "y1": 0.8, "x2": 0.6, "y2": 0.8, "meters": 4.5})
    resp = client.post(
        "/api/v1/import/photos",
        files=[
            ("files", ("corner1.jpg", p1, "image/jpeg")),
            ("files", ("corner2.jpg", p2, "image/jpeg")),
        ],
        data={"photoScaleLine": scale_line, "ceilingHeight": "3.2", "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["mode"] == "local-cpu-approx"
    layout = data["layout"]
    assert 3.0 <= layout["widthM"] <= 40.0
    assert any(o["type"] == "pos" for o in layout["obstacles"])
    assert any(o["type"] == "entrance" for o in layout["obstacles"])


def test_parse_dim_value_imperial_and_metric():
    from importers.blueprint import _parse_dim_value

    assert abs(_parse_dim_value("12'-6\"") - 3.81) < 1e-3
    assert abs(_parse_dim_value("39 ft") - 11.887) < 1e-3
    assert abs(_parse_dim_value("120 in") - 3.048) < 1e-3
    assert _parse_dim_value("8000") == 8.0
    assert _parse_dim_value("11.9m") == 11.9
    assert _parse_dim_value("1200x400") is None


def test_import_l_shape_blueprint_with_interior_room():
    img = np.full((500, 600, 3), 255, dtype=np.uint8)
    # L-shaped outer wall (top-right notch removed)
    l_pts = np.array([[50, 50], [320, 50], [320, 180], [550, 180], [550, 450], [50, 450]], dtype=np.int32)
    cv2.polylines(img, [l_pts], True, (0, 0, 0), 8)
    # Interior restroom partition wall
    cv2.line(img, (180, 50), (180, 180), (0, 0, 0), 6)
    cv2.line(img, (50, 180), (180, 180), (0, 0, 0), 6)
    # Blue dimension line in notch (should be ignored by max_ch < 165)
    cv2.line(img, (320, 50), (550, 50), (220, 120, 80), 2)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("lshape.png", enc.tobytes(), "image/png")},
        data={"widthM": "12", "heightM": "9", "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    poly = data["layout"]["floorPolygon"]
    assert len(poly) >= 6  # L-shape preserved, not collapsed to a 4-point rectangle
    assert any(o.get("fixture") == "partition" for o in data["layout"]["obstacles"])
