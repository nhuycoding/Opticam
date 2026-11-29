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



def test_import_multi_room_angled_wall_raster():
    import cv2
    import numpy as np

    img = np.full((800, 1200, 3), 255, dtype=np.uint8)
    # Outer wall perimeter: (100,100)..(1100,700) -> 15m x 9m
    cv2.rectangle(img, (100, 100), (1100, 700), (0, 0, 0), 14)
    # 45-degree diagonal wall + horizontal spur isolating top-left wing
    cv2.line(img, (600, 100), (320, 380), (0, 0, 0), 12)
    cv2.line(img, (320, 380), (100, 380), (0, 0, 0), 12)
    # One retail fixture inside main area
    cv2.rectangle(img, (650, 420), (880, 520), (40, 40, 40), -1)

    ok, buf = cv2.imencode(".png", img)
    assert ok
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("angled_multi.png", buf.tobytes(), "image/png")},
        data={"widthM": "15", "heightM": "9", "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    lay = data["layout"]
    rooms = lay.get("rooms") or []
    assert len(rooms) >= 2
    assert any(
        o.get("fixture") == "partition" and 10.0 <= (abs(float(o.get("angle", 0.0))) % 180.0) <= 170.0
        for o in lay["obstacles"]
    )


def test_import_multi_room_dxf_wall_graph():
    import io
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (16, 0), (16, 10), (0, 10)], close=True)
    # Interior walls dividing Restroom (24m2), Storage (36m2), Cashier (30m2), and Sales Floor (70m2)
    msp.add_line((6, 0), (6, 10))
    msp.add_line((0, 4), (6, 4))
    msp.add_line((6, 5), (12, 5))
    msp.add_line((12, 0), (12, 5))
    msp.add_text("Restroom", dxfattribs={"height": 0.4}).set_placement((2.0, 2.0))
    msp.add_text("Storage", dxfattribs={"height": 0.4}).set_placement((2.0, 7.0))
    msp.add_text("Cashier", dxfattribs={"height": 0.4}).set_placement((8.5, 2.5))
    msp.add_text("Sales Floor", dxfattribs={"height": 0.4}).set_placement((11.0, 7.5))
    stream = io.StringIO()
    doc.write(stream)
    raw = stream.getvalue().encode("utf-8")

    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("multi_room.dxf", raw, "application/dxf")},
        data={"preferOffline": "true"},
    )
    assert resp.status_code == 200
    rooms = resp.json()["layout"].get("rooms") or []
    assert len(rooms) >= 3
    assert any(r.get("kind") == "restroom" and r.get("monitor") is False for r in rooms)
    assert any(r.get("kind") == "storage" and r.get("monitor") is True and (r.get("riskWeight") or 0) >= 2.0 for r in rooms)
    assert any(r.get("kind") == "cashier" and r.get("monitor") is True and (r.get("riskWeight") or 0) >= 3.0 for r in rooms)


def test_import_blueprint_stream_ndjson():
    png_bytes = _make_raster_blueprint_bytes()
    cal = json.dumps({"x1": 0.05, "y1": 0.5, "x2": 0.95, "y2": 0.5, "meters": 9.0})
    resp = client.post(
        "/api/v1/import/blueprint/stream",
        files={"file": ("stream_test.png", png_bytes, "image/png")},
        data={"calibrationLine": cal, "preferOffline": "true"},
    )
    assert resp.status_code == 200
    events = [json.loads(line) for line in resp.text.splitlines() if line.strip()]
    assert any(ev.get("type") == "progress" and 0 <= ev.get("pct", -1) <= 100 for ev in events)
    assert events[-1].get("type") == "result"
    result_layout = events[-1]["data"]["layout"]
    assert result_layout["widthM"] > 3.0
    assert len(result_layout["obstacles"]) >= 1


def test_optimize_respects_room_risk_weight_and_unmonitored():
    from backend.greedy_optimizer import OptiCamGreedy

    rooms = [
        {
            "id": "RM-REST",
            "name": "Restroom",
            "kind": "restroom",
            "polygon": [[0.0, 0.0], [3.0, 0.0], [3.0, 3.0], [0.0, 3.0]],
            "monitor": False,
            "riskWeight": 0.0,
            "doriTarget": "none",
        },
        {
            "id": "RM-CASH",
            "name": "Cashier",
            "kind": "cashier",
            "polygon": [[6.0, 2.0], [10.0, 2.0], [10.0, 6.0], [6.0, 6.0]],
            "monitor": True,
            "riskWeight": 4.0,
            "doriTarget": "identify",
        },
    ]
    uniform_risk = [[1.0] * 10 for _ in range(6)]
    all_open = [[0] * 10 for _ in range(6)]
    opt = OptiCamGreedy(10.0, 6.0, [], 1.6, (), {}, None, rooms)
    cells = opt.generate_grid(1.0, uniform_risk, all_open)
    assert all(not (x < 3.0 and y < 3.0) for x, y, _ in cells)
    cashier_weights = [w for x, y, w in cells if x > 6.0 and y > 2.0]
    assert cashier_weights and all(w >= 4.0 for w in cashier_weights)

    payload = {
        "cameraBudgetK": 1,
        "layout": {
            "version": "1.0",
            "name": "Room Weight Test",
            "widthM": 10.0,
            "heightM": 6.0,
            "gridM": 1.0,
            "targetHeight": 1.6,
            "ceilingHeight": 3.2,
            "optimization": {"algorithm": "kpi_hybrid", "mounts": "mixed"},
            "obstacles": [],
            "rooms": rooms,
            "risk": {},
            "riskStrokes": [],
            "cameras": [],
        },
        "grid": {"rows": 6, "cols": 10, "cellSizeM": 1.0},
        "riskMatrix": uniform_risk,
        "blockedMatrix": all_open,
    }
    resp = client.post("/api/v1/optimize", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["cameras"]) == 1


def test_area_sqm_scaling_short_stubs_and_interior_door_risk():
    import cv2
    import numpy as np
    from backend.importers.blueprint import (
        _extract_area_m2_from_ocr,
        _finalize_doors_and_furniture,
        _heal_perimeter_door_notches,
        normalize_layout_draft,
    )

    # 1. Area extraction from adjacent OCR tokens ("50" + "SQM")
    area = _extract_area_m2_from_ocr(
        [{"text": "50 SQM TEA LAYOUT", "x0": 200, "y0": 900, "x1": 520, "y1": 940}],
        [(220.0, 920.0, "50"), (280.0, 920.0, "SQM")],
    )
    assert area == 50.0

    # 2. V-notch perimeter healing removes shallow doorway indent along outer edge
    healed = _heal_perimeter_door_notches([[0.0, 0.0], [7.0, 0.0], [7.0, 7.0], [4.2, 7.0], [3.5, 6.3], [2.8, 7.0], [0.0, 7.0]])
    assert healed is not None and len(healed) == 4

    # 3. Short stub (~0.75 m) attached to perimeter splits top-left restroom without manual width/height
    img = np.full((900, 900, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (80, 60), (820, 800), (0, 0, 0), 14)
    # Restroom at top-left: vertical wall at x=340 from y=60 to y=300; horizontal stub from x=80..175 & 265..340 at y=300
    cv2.line(img, (340, 60), (340, 300), (0, 0, 0), 12)
    cv2.line(img, (80, 300), (175, 300), (0, 0, 0), 12)
    cv2.line(img, (265, 300), (340, 300), (0, 0, 0), 12)
    # One interior dining table block
    cv2.rectangle(img, (480, 350), (620, 440), (40, 40, 40), -1)

    ok, buf = cv2.imencode(".png", img)
    assert ok
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("tea_stub.png", buf.tobytes(), "image/png")},
        data={"widthM": "7.0", "heightM": "7.0", "preferOffline": "true"},
    )
    assert resp.status_code == 200
    lay = resp.json()["layout"]
    assert any(o.get("fixture") == "partition" and max(o["w"], o["h"]) < 1.15 for o in lay["obstacles"])
    assert len(lay.get("rooms") or []) >= 2

    # 4. Interior doors vs exterior entrance risk + café Table normalization
    final_obs = _finalize_doors_and_furniture(
        [
            {"type": "entrance", "name": "Door", "x": 2.0, "y": 2.5, "w": 0.7, "h": 0.25, "elev": 2.2, "angle": 0.0},
            {"type": "entrance", "name": "Main Entrance", "x": 3.0, "y": 6.75, "w": 1.2, "h": 0.25, "elev": 2.2, "angle": 0.0},
            {"type": "shelf", "fixture": "gondola", "name": "Table", "x": 4.5, "y": 3.0, "w": 1.1, "h": 0.75, "elev": 1.45, "angle": 0.0},
            {"type": "shelf", "fixture": "wall-shelf", "name": "Wall Shelf", "x": 2.0, "y": 0.02, "w": 1.4, "h": 0.24, "elev": 1.8, "angle": 0.0},
        ],
        [[0.0, 0.0], [7.0, 0.0], [7.0, 7.0], [0.0, 7.0]],
        [],
        0,
        0,
        700,
        700,
        7.0,
        7.0,
        [],
    )
    norm = normalize_layout_draft(
        name="Tea",
        width_m=7.0,
        height_m=7.0,
        ceiling_height=3.2,
        floor_polygon=None,
        obstacles=final_obs,
        mode="local-opencv",
        confidence=0.8,
        warnings=[],
    )["layout"]["obstacles"]
    by_name = {o.get("name"): o for o in norm}
    assert by_name["Door"]["riskWmax"] == 1.0
    assert by_name["Main Entrance"]["riskWmax"] == 5
    assert by_name["Table"]["elev"] <= 0.75 and by_name["Table"]["riskWmax"] == 1.5
    assert "Wall Shelf" not in by_name
