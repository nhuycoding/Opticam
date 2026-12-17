"""Comprehensive multi-archetype generalization regression tests for OptiCam blueprint importer."""

from __future__ import annotations

import io
import json
import math
import os
import sys
from pathlib import Path

import cv2
import ezdxf
import fitz
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import LayoutData, app  # noqa: E402
from greedy_optimizer import OptiCamGreedy, _distance_to_obstacle, _point_inside_obstacle, segment_hits_obstacle  # noqa: E402
from importers.blueprint import import_blueprint_bytes, normalize_layout_draft, preview_blueprint_bytes  # noqa: E402
from importers.classify import _classify_label, classify_room_zone, has_retail_cues, is_pos_label, is_restroom_label, is_wall_layer  # noqa: E402
from importers.dl_models import predict_cad_doors_tiled  # noqa: E402
from importers.normalize import sanitize_polygon  # noqa: E402
from importers.scale import _parse_dim_value, cluster_margin_dimension_chains, parse_scale_ratio  # noqa: E402

client = TestClient(app)


def test_vector_pdf_lshape_hatch_exclusion_and_calibration():
    doc = fitz.open()
    page = doc.new_page(width=800, height=600)
    # L-shaped architectural outer wall polygon (6 vertices)
    l_pts = [
        fitz.Point(80, 80),
        fitz.Point(460, 80),
        fitz.Point(460, 300),
        fitz.Point(700, 300),
        fitz.Point(700, 520),
        fitz.Point(80, 520),
    ]
    shape = page.new_shape()
    shape.draw_polyline(l_pts)
    shape.finish(closePath=True, width=2.5, color=(0, 0, 0))
    # Interior partition splitting left Office (x=80..260) and WC (y=80..220)
    shape.draw_line(fitz.Point(260, 80), fitz.Point(260, 520))
    shape.finish(width=2.0, color=(0, 0, 0))
    shape.draw_line(fitz.Point(80, 220), fitz.Point(260, 220))
    shape.finish(width=2.0, color=(0, 0, 0))
    # Dashed ceiling gridlines (must be ignored by dashed filter)
    shape.draw_line(fitz.Point(260, 380), fitz.Point(700, 380))
    shape.finish(width=0.8, color=(0.5, 0.5, 0.5), dashes="[4 4] 0")
    # Diagonal hatch lines in a dense cluster (must be ignored by hatch cluster filter)
    for k in range(14):
        x0 = 490 + k * 8
        shape.draw_line(fitz.Point(x0, 340), fitz.Point(x0 + 28, 368))
        shape.finish(width=0.6, color=(0.6, 0.6, 0.6))
    # Door Bezier swing arc at (260, 150)
    shape.draw_bezier(fitz.Point(260, 125), fitz.Point(295, 125), fitz.Point(295, 165), fitz.Point(260, 165))
    shape.finish(width=1.0, color=(0, 0, 0))
    shape.commit()

    page.insert_text((140, 150), "WC")
    page.insert_text((140, 360), "Office")
    page.insert_text((450, 420), "Corridor")

    pdf_bytes = doc.tobytes()
    # Calibrate total outer width (80..700 = 620 / 800 = 0.775) as 18.6 m
    cal = json.dumps({"x1": 80 / 800, "y1": 0.92, "x2": 700 / 800, "y2": 0.92, "meters": 18.6})
    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("lshape_office.pdf", pdf_bytes, "application/pdf")},
        data={"calibrationLine": cal, "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    lay = data["layout"]
    assert data["meta"]["mode"] == "local-vector-pdf"
    assert abs(lay["widthM"] - 18.6) <= 0.35
    assert len(lay.get("floorPolygon") or []) >= 6  # Concave L-shape preserved!
    rooms = lay.get("rooms") or []
    assert any(r["kind"] == "restroom" and r["monitor"] is False for r in rooms)
    assert any(r["kind"] == "office" for r in rooms)
    # Dense 14-stroke hatch must NOT spawn 14 partition obstacles
    partitions = [o for o in lay["obstacles"] if o.get("fixture") == "partition"]
    assert len(partitions) <= 6


def test_hybrid_pdf_routes_to_raster():
    img = np.full((520, 760, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (40, 40), (720, 480), (0, 0, 0), 10)
    cv2.rectangle(img, (220, 160), (340, 220), (30, 30, 30), -1)
    cv2.rectangle(img, (460, 140), (540, 340), (30, 30, 30), -1)
    ok, png_buf = cv2.imencode(".png", img)
    assert ok

    doc = fitz.open()
    page = doc.new_page(width=760, height=520)
    # Cover ~85% of page with raster image PLUS minor vector border
    page.insert_image(fitz.Rect(30, 30, 730, 490), stream=png_buf.tobytes())
    page.draw_rect(fitz.Rect(10, 10, 750, 510), width=1.0)
    for k in range(15):
        page.draw_line(fitz.Point(5, 5 + k), fitz.Point(25, 5 + k))

    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("hybrid_scan.pdf", doc.tobytes(), "application/pdf")},
        data={"widthM": "12", "heightM": "8", "preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["mode"] in ("local-opencv", "local-cubicasa+opencv")
    assert len(data["layout"]["obstacles"]) >= 2


def test_multipage_pdf_recommendation_preview_and_page_switch():
    doc = fitz.open()
    # Page 0: Text cover sheet / drawing list
    p0 = doc.new_page(width=600, height=800)
    p0.insert_text((72, 100), "TABLE OF CONTENTS\nGENERAL NOTES\nDRAWING LIST\n" + ("Project specification row\n" * 60))

    # Page 1: Architectural Floor Plan (lines + rects + keywords)
    p1 = doc.new_page(width=800, height=600)
    p1.draw_rect(fitz.Rect(60, 60, 740, 540), color=(0, 0, 0), width=2.5)
    p1.draw_line(fitz.Point(320, 60), fitz.Point(320, 540), color=(0, 0, 0), width=2.0)
    p1.draw_rect(fitz.Rect(420, 140, 560, 220), color=(0, 0, 0), width=1.5)
    p1.draw_rect(fitz.Rect(420, 300, 620, 400), color=(0, 0, 0), width=1.5)
    p1.insert_text((360, 40), "FLOOR PLAN - 16.0m")
    p1.insert_text((160, 280), "OFFICE")
    p1.insert_text((500, 260), "STORAGE")

    # Page 2: Schedule table
    p2 = doc.new_page(width=600, height=800)
    p2.insert_text((72, 100), "SCHEDULE\nINDEX OF SHEETS\n" + ("Schedule item row\n" * 55))

    pdf_bytes = doc.tobytes()
    prev_resp = client.post(
        "/api/v1/import/blueprint/preview",
        files={"file": ("multi_sheet.pdf", pdf_bytes, "application/pdf")},
    )
    assert prev_resp.status_code == 200
    prev = prev_resp.json()
    assert prev["pageCount"] == 3
    assert prev["recommendedPage"] == 1
    assert prev["pageIndex"] == 1
    assert prev["format"] == "pdf"
    assert prev["previewDataUrl"].startswith("data:image/jpeg;base64,")
    assert max(prev["widthPx"], prev["heightPx"]) <= 1280

    # Explicit switch to page 0 works cleanly
    prev0 = client.post(
        "/api/v1/import/blueprint/preview",
        files={"file": ("multi_sheet.pdf", pdf_bytes, "application/pdf")},
        data={"pageIndex": "0"},
    )
    assert prev0.status_code == 200
    assert prev0.json()["pageIndex"] == 0

    # Default import picks recommended page 1
    imp_resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("multi_sheet.pdf", pdf_bytes, "application/pdf")},
        data={"preferOffline": "true"},
    )
    assert imp_resp.status_code == 200
    lay = imp_resp.json()["layout"]
    assert abs(lay["widthM"] - 16.0) <= 0.3
    assert any(r["kind"] == "office" for r in (lay.get("rooms") or []))


def test_svg_import_preview_and_xxe_rejection():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 600" width="1000" height="600">
      <rect x="50" y="50" width="900" height="500" fill="none" stroke="#111" stroke-width="6"/>
      <line x1="350" y1="50" x2="350" y2="550" stroke="#111" stroke-width="4"/>
      <rect x="500" y="150" width="160" height="80" fill="#ddd" stroke="#111" stroke-width="2"/>
      <rect x="500" y="310" width="200" height="70" fill="#ddd" stroke="#111" stroke-width="2"/>
      <text x="150" y="280" font-size="24">Office</text>
      <text x="480" y="30" font-size="24">12.0m</text>
    </svg>""".encode("utf-8")

    prev = client.post(
        "/api/v1/import/blueprint/preview",
        files={"file": ("office.svg", svg, "image/svg+xml")},
    )
    assert prev.status_code == 200
    assert prev.json()["format"] == "svg"
    assert prev.json()["previewDataUrl"].startswith("data:image/jpeg;base64,")

    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("office.svg", svg, "image/svg+xml")},
        data={"preferOffline": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["mode"] == "local-svg"
    assert abs(data["layout"]["widthM"] - 12.0) <= 0.2
    assert len(data["layout"]["obstacles"]) >= 2

    xxe_svg = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg viewBox="0 0 100 100"><text>&xxe;</text></svg>'
    bad = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("evil.svg", xxe_svg, "image/svg+xml")},
    )
    assert bad.status_code == 422


def test_dxf_units_layer_boundaries_open_wall_graph_and_clustering():
    assert is_wall_layer("0") is True
    assert is_wall_layer("A-WALL") is True
    assert is_wall_layer("A-101") is False  # '0' substring bug regression guard

    # Open LINE walls (mm units, double cavity walls, 90-deg rotated INSERT door, far legend 500000mm away)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    door_blk = doc.blocks.new(name="DOOR_SINGLE")
    door_blk.add_line((0, 0), (0, 900))
    door_blk.add_arc((0, 0), radius=900, start_angle=0, end_angle=90)

    msp = doc.modelspace()
    # 12m x 8m building using open LINE cavity wall pairs (200mm gap) + partition
    outer_lines = [
        ((0, 0), (12000, 0)),
        ((0, 200), (12000, 200)),
        ((12000, 0), (12000, 8000)),
        ((11800, 0), (11800, 8000)),
        ((12000, 8000), (0, 8000)),
        ((12000, 7800), (0, 7800)),
        ((0, 8000), (0, 0)),
        ((200, 8000), (200, 0)),
        ((4500, 200), (4500, 7800)),
    ]
    for a, b in outer_lines:
        msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    msp.add_blockref("DOOR_SINGLE", (4500, 3500), dxfattribs={"layer": "DOOR", "rotation": 90})
    msp.add_text("Lobby", dxfattribs={"height": 300}).set_placement((2000, 4000))
    msp.add_text("Office", dxfattribs={"height": 300}).set_placement((8000, 4000))
    # Distant title legend box 500m away (must be excluded by spatial clustering!)
    msp.add_lwpolyline([(500000, 500000), (508000, 500000), (508000, 504000), (500000, 504000)], close=True)

    stream = io.StringIO()
    doc.write(stream)
    dxf_bytes = stream.getvalue().encode("utf-8")

    resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("open_mm_plan.dxf", dxf_bytes, "application/dxf")},
        data={"preferOffline": "true"},
    )
    assert resp.status_code == 200
    lay = resp.json()["layout"]
    assert 11.5 <= lay["widthM"] <= 12.5
    assert 7.5 <= lay["heightM"] <= 8.5
    assert len(lay.get("floorPolygon") or []) >= 4
    assert any(o.get("type") == "entrance" for o in lay["obstacles"])
    assert any(r["kind"] == "lobby" for r in (lay.get("rooms") or []))
    assert any(r["kind"] == "office" for r in (lay.get("rooms") or []))

    # Corrupt DXF returns clean HTTP 422
    bad_dxf = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("corrupt.dxf", b"NOT A VALID DXF FILE @@@", "application/dxf")},
    )
    assert bad_dxf.status_code == 422


def test_raster_rgba_exif_pastel_tile_grid_white_card_and_u_shape():
    # 1. RGBA transparent PNG -> composited onto white, NOT black
    rgba = np.zeros((500, 700, 4), dtype=np.uint8)
    rgba[:, :, 3] = 0  # fully transparent canvas
    cv2.rectangle(rgba, (50, 50), (650, 450), (0, 0, 0, 255), 10)
    cv2.rectangle(rgba, (220, 170), (380, 250), (20, 20, 20, 255), -1)
    ok_r, png_rgba = cv2.imencode(".png", rgba)
    assert ok_r
    r_rgba = import_blueprint_bytes("transparent.png", png_rgba.tobytes(), width_m=10.0, height_m=7.0, prefer_offline=True)
    assert len(r_rgba["layout"].get("floorPolygon") or []) >= 4
    assert len(r_rgba["layout"]["obstacles"]) >= 1

    # 2. EXIF Rotate-90 JPEG (raw image portrait 600x900 rotated 90 deg CW -> upright landscape 900x600)
    upright = np.full((600, 900, 3), 255, dtype=np.uint8)
    cv2.rectangle(upright, (60, 60), (840, 540), (0, 0, 0), 10)
    cv2.rectangle(upright, (300, 200), (500, 280), (20, 20, 20), -1)
    raw_rot90 = np.rot90(upright, 1)  # stored rotated 90 CCW; EXIF Orientation=6 rotates 90 CW back to 900x600
    pil = Image.fromarray(cv2.cvtColor(raw_rot90, cv2.COLOR_BGR2RGB))
    exif = Image.Exif()
    exif[0x0112] = 6
    j_buf = io.BytesIO()
    pil.save(j_buf, format="JPEG", exif=exif)
    prev_ex = preview_blueprint_bytes("rotated.jpg", j_buf.getvalue())
    assert prev_ex["widthPx"] > prev_ex["heightPx"]
    r_ex = import_blueprint_bytes("rotated.jpg", j_buf.getvalue(), width_m=15.0, prefer_offline=True)
    assert r_ex["layout"]["widthM"] == 15.0 and r_ex["layout"]["heightM"] < 12.0

    # 3. Pastel room fills + light-gray 1px tile grid + dark walls & solid fixtures
    pastel = np.full((600, 800, 3), 255, dtype=np.uint8)
    pastel[60:540, 60:400] = (210, 232, 245)  # light warm peach fill (BGR)
    pastel[60:540, 400:740] = (225, 242, 220)  # light mint fill
    for gx in range(80, 730, 30):
        cv2.line(pastel, (gx, 60), (gx, 540), (195, 195, 195), 1)
    for gy in range(80, 530, 30):
        cv2.line(pastel, (60, gy), (740, gy), (195, 195, 195), 1)
    cv2.rectangle(pastel, (50, 50), (750, 550), (0, 0, 0), 10)
    cv2.rectangle(pastel, (200, 200), (340, 290), (25, 25, 25), -1)
    ok_p, buf_p = cv2.imencode(".png", pastel)
    assert ok_p
    r_p = import_blueprint_bytes("pastel_grid.png", buf_p.tobytes(), width_m=12.0, height_m=8.0, prefer_offline=True)
    obs_p = [o for o in r_p["layout"]["obstacles"] if o.get("type") == "shelf"]
    assert 1 <= len(obs_p) <= 6

    # 4. White plan card centered on dark slide + skewed 4 deg
    card_slide = np.full((700, 1000, 3), 25, dtype=np.uint8)
    cv2.rectangle(card_slide, (180, 110), (820, 590), (252, 252, 252), -1)
    cv2.rectangle(card_slide, (230, 150), (770, 550), (0, 0, 0), 10)
    cv2.rectangle(card_slide, (410, 270), (590, 350), (25, 25, 25), -1)
    ok_c, buf_c = cv2.imencode(".png", card_slide)
    assert ok_c
    r_c = import_blueprint_bytes("slide_card.png", buf_c.tobytes(), width_m=12.0, prefer_offline=True)
    assert len(r_c["layout"].get("floorPolygon") or []) >= 4
    assert len(r_c["layout"]["obstacles"]) >= 1

    # 5. Narrow U-shaped concave footprint must NOT bridge top courtyard notch
    u_img = np.full((600, 800, 3), 255, dtype=np.uint8)
    u_pts = np.array([
        [60, 60], [260, 60], [260, 340], [540, 340], [540, 60], [740, 60], [740, 540], [60, 540]
    ], dtype=np.int32)
    cv2.polylines(u_img, [u_pts], True, (0, 0, 0), 12)
    ok_u, buf_u = cv2.imencode(".png", u_img)
    assert ok_u
    r_u = import_blueprint_bytes("u_shape.png", buf_u.tobytes(), width_m=16.0, height_m=12.0, prefer_offline=True)
    poly_u = r_u["layout"].get("floorPolygon") or []
    assert len(poly_u) >= 8


def test_word_boundary_semantics_dim_parsing_and_neutral_defaults():
    # Reject retail brand hacks & false substrings
    assert _classify_label("Aice") is None
    assert _classify_label("Rak Rokok") is None
    assert is_pos_label("Deposit Box") is False
    assert is_pos_label("Post Office") is False
    assert is_pos_label("Quầy bánh ngọt") is False
    assert is_pos_label("Quầy cà phê") is False
    assert is_pos_label("Cashier Register") is True
    assert is_restroom_label("Wheelchair Turning Radius") is False
    assert is_restroom_label("Nha ve sinh") is True
    assert _classify_label("Chair") == ("shelf", "chair")
    assert _classify_label("Stairs") == ("shelf", "stairs")
    assert _classify_label("Cau thang") == ("shelf", "stairs")
    assert has_retail_cues(["Living Room", "Bedroom", "Kitchen"]) is False
    assert has_retail_cues(["Gondola Aisle", "Cashier"]) is True

    # Dimension parsing fixes & parallel chain clustering
    assert _parse_dim_value("8,500 mm") == 8.5
    assert abs(_parse_dim_value("12'-6 1/2\"") - 3.8227) < 0.01
    assert _parse_dim_value("2024") is None
    assert _parse_dim_value("D1") is None
    assert _parse_dim_value("2") is None
    assert _parse_dim_value("120.5m") == 120.5
    # Two parallel dim chains (outer total 12.0 at y=20 vs inner segments 4+4+4 at y=70) -> 12.0 NOT 24.0!
    clustered = cluster_margin_dimension_chains(
        [(400.0, 20.0, 12.0), (150.0, 72.0, 4.0), (400.0, 74.0, 4.0), (650.0, 71.0, 4.0)],
        perp_span_px=800.0,
        along_span_px=800.0,
    )
    assert clustered == 12.0

    # Unlabeled raster building defaults to neutral 'other' room & 'Furniture' label (not 'Sales Floor')
    plain = np.full((480, 640, 3), 255, dtype=np.uint8)
    cv2.rectangle(plain, (40, 40), (600, 440), (0, 0, 0), 10)
    cv2.rectangle(plain, (220, 180), (360, 250), (30, 30, 30), -1)
    ok_pl, buf_pl = cv2.imencode(".png", plain)
    assert ok_pl
    res = import_blueprint_bytes("plain_plan.png", buf_pl.tobytes(), width_m=10.0, height_m=7.5, prefer_offline=True)
    lay = res["layout"]
    assert all(r["kind"] == "other" for r in (lay.get("rooms") or []))
    assert any(o.get("label") == "Furniture" for o in lay["obstacles"] if o.get("type") == "shelf")


def test_large_buildings_cropbox_calibration_422_and_greedy_polygon_parity():
    # 1. 80m x 50m building (>40m old limit) + dynamic gridM <= 12000 cells + 180m auto-downscale
    for w_m, h_m, exp_w, exp_h in ((80.0, 50.0, 80.0, 50.0), (180.0, 120.0, 150.0, 100.0)):
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 6
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (w_m, 0), (w_m, h_m), (0, h_m)], close=True, dxfattribs={"layer": "A-WALL"})
        msp.add_lwpolyline([(w_m * 0.3, h_m * 0.3), (w_m * 0.3 + 2.0, h_m * 0.3), (w_m * 0.3 + 2.0, h_m * 0.3 + 1.0), (w_m * 0.3, h_m * 0.3 + 1.0)], close=True)
        s = io.StringIO()
        doc.write(s)
        res = import_blueprint_bytes(f"big_{int(w_m)}.dxf", s.getvalue().encode("utf-8"))
        lay = res["layout"]
        LayoutData.parse_obj(lay)
        assert abs(lay["widthM"] - exp_w) < 0.5
        assert abs(lay["heightM"] - exp_h) < 0.5
        assert math.ceil(lay["widthM"] / lay["gridM"]) * math.ceil(lay["heightM"] / lay["gridM"]) <= 12000

    # 2. Multi-plan sheet cropBox + calibrationLine remapping across preview -> crop
    sheet = np.full((600, 1000, 3), 255, dtype=np.uint8)
    # Left half: unrelated annex
    cv2.rectangle(sheet, (40, 60), (420, 540), (0, 0, 0), 10)
    # Right half [x=0.50..1.00]: target building occupying x=540..940 (width=400px -> 0.40 of full sheet)
    cv2.rectangle(sheet, (540, 80), (940, 520), (0, 0, 0), 10)
    cv2.rectangle(sheet, (680, 220), (800, 300), (20, 20, 20), -1)
    ok_s, buf_s = cv2.imencode(".png", sheet)
    assert ok_s
    # Crop strictly right half [0.50, 0.05, 0.98, 0.95] while calibrationLine is given in FULL preview normalized coords (0.54 -> 0.94 = 14.0m)
    res_crop = import_blueprint_bytes(
        "multi_wing.png",
        buf_s.tobytes(),
        calibration_line={"x1": 0.54, "y1": 0.5, "x2": 0.94, "y2": 0.5, "meters": 14.0},
        crop_box={"x0": 0.50, "y0": 0.05, "x1": 0.98, "y1": 0.95},
        prefer_offline=True,
    )
    assert abs(res_crop["layout"]["widthM"] - 14.0) <= 0.6

    # 3. Invalid inputs return clean HTTP 422
    bad_cal = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("a.png", buf_s.tobytes(), "image/png")},
        data={"calibrationLine": json.dumps({"x1": 0.5, "y1": 0.5, "x2": 0.5, "y2": 0.5, "meters": 5.0})},
    )
    assert bad_cal.status_code == 422
    bad_crop = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("a.png", buf_s.tobytes(), "image/png")},
        data={"cropBox": json.dumps({"x0": 0.8, "y0": 0.1, "x1": 0.2, "y1": 0.9})},
    )
    assert bad_crop.status_code == 422
    bad_ext = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("model.xyz", b"1234", "application/octet-stream")},
    )
    assert bad_ext.status_code == 422

    # 4. greedy_optimizer.py L-shaped polygon obstacle parity (concave notch stays unblocked!)
    l_obs = {
        "id": "L-1",
        "type": "shelf",
        "fixture": "food-counter",
        "x": 2.0,
        "y": 2.0,
        "w": 4.0,
        "h": 4.0,
        "elev": 2.2,
        "angle": 0.0,
        "polygon": [[0.0, 0.0], [1.0, 0.0], [1.0, 3.0], [4.0, 3.0], [4.0, 4.0], [0.0, 4.0]],
    }
    # Point at (4.5, 3.0) sits in empty top-right notch -> MUST NOT collide or block!
    assert _point_inside_obstacle((4.5, 3.0), l_obs) is False
    assert _distance_to_obstacle((4.5, 3.0), l_obs) >= 1.4
    assert _point_inside_obstacle((2.5, 5.5), l_obs) is True
    assert segment_hits_obstacle((5.5, 1.5), (3.8, 3.8), l_obs, camera_height=2.5, target_height=1.6) is False
    assert segment_hits_obstacle((1.0, 5.5), (4.5, 5.5), l_obs, camera_height=2.5, target_height=1.6) is True

    opt = OptiCamGreedy(10.0, 8.0, [l_obs], 1.6)
    assert len(opt.obstacles) == 1


def test_reviewer_regression_fixes_across_formats(monkeypatch):
    # 1. Large-building room zone classification (>120 m2) + STORE ROOM token
    assert classify_room_zone([[0, 0], [20, 0], [20, 15], [0, 15]], 300.0, ["STORAGE"], 1, 1000.0)[0] == "storage"
    assert classify_room_zone([[0, 0], [10, 0], [10, 8], [0, 8]], 80.0, ["STORE ROOM"], 1, 1000.0)[0] == "storage"
    assert classify_room_zone([[0, 0], [20, 0], [20, 10], [0, 10]], 200.0, ["OFFICE"], 1, 1000.0)[0] == "office"
    assert classify_room_zone([[0, 0], [10, 0], [10, 6], [0, 6]], 60.0, ["RESTROOM"], 1, 1000.0)[0] == "restroom"

    # 2. normalize: 270deg horizontal door preservation, rotated concave polygon nudge, >32 vertex DP
    d_door = normalize_layout_draft(
        "Door270",
        10.0,
        10.0,
        3.2,
        None,
        [{"type": "entrance", "x": 3.0, "y": 0.0, "w": 0.25, "h": 1.2, "elev": 2.2, "angle": 270.0}],
        mode="test",
        confidence=0.9,
        warnings=[],
    )
    door270 = d_door["layout"]["obstacles"][0]
    assert door270["angle"] == 270.0 and door270["w"] == 0.25 and door270["h"] == 1.2

    cx_rot = 5.0 + math.sqrt(0.5) + 0.001
    d_nudge = normalize_layout_draft(
        "RotNudge",
        10.0,
        10.0,
        3.2,
        [[0, 0], [10, 0], [10, 10], [5, 10], [5, 5], [0, 5]],
        [{"type": "shelf", "x": cx_rot - 0.5, "y": 7.0, "w": 1.0, "h": 1.0, "angle": 45.0, "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]]}],
        mode="test",
        confidence=0.9,
        warnings=[],
    )
    obs_rot = d_nudge["layout"]["obstacles"][0]
    assert obs_rot["angle"] == 45.0 and obs_rot["polygon"][0][0] < 0.1 and max(p[1] for p in obs_rot["polygon"]) > 0.9

    pts48 = [[5.0 + 4.0 * math.cos(2 * math.pi * k / 48), 5.0 + 4.0 * math.sin(2 * math.pi * k / 48)] for k in range(48)]
    sp = sanitize_polygon(pts48, 10.0, 10.0, max_vertices=32)
    assert sp and 8 <= len(sp) <= 32

    obs40 = [[1.0 + 0.9 * math.cos(2 * math.pi * k / 40), 1.0 + 0.9 * math.sin(2 * math.pi * k / 40)] for k in range(40)]
    d_poly = normalize_layout_draft(
        "Poly40",
        10.0,
        10.0,
        3.2,
        None,
        [{"type": "shelf", "x": 2.0, "y": 2.0, "w": 2.0, "h": 2.0, "polygon": obs40}],
        mode="test",
        confidence=0.9,
        warnings=[],
    )
    assert 8 <= len(d_poly["layout"]["obstacles"][0]["polygon"]) <= 32

    # 3. Scale ratio parsing + default RT-DETR door detector disabled
    assert parse_scale_ratio("SCALE 1:100") == 100.0
    assert parse_scale_ratio("1 : 50") == 50.0
    monkeypatch.delenv("OPTICAM_ENABLE_RTDETR_DOORS", raising=False)
    assert predict_cad_doors_tiled(np.full((64, 64, 3), 255, dtype=np.uint8)) == []

    # 4. DXF 900mm INSERT door width (not doubled 1.8m), closed wall strip, & closed room shell splitting
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    doc.layers.add("A-WALL")
    doc.layers.add("A-DOOR")
    msp.add_lwpolyline([(0, 0), (12000, 0), (12000, 8000), (0, 8000)], close=True, dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline([(5000, 0), (5200, 0), (5200, 8000), (5000, 8000)], close=True, dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline([(5200, 4000), (12000, 4000), (12000, 8000), (5200, 8000)], close=True, dxfattribs={"layer": "A-WALL"})
    msp.add_text("Office", dxfattribs={"insert": (8500, 6000), "height": 300})
    blk = doc.blocks.new("DOOR900")
    blk.add_line((0, 0), (0, 900), dxfattribs={"layer": "A-DOOR"})
    blk.add_arc((0, 0), radius=900, start_angle=0, end_angle=90, dxfattribs={"layer": "A-DOOR"})
    msp.add_blockref("DOOR900", (5100, 1500), dxfattribs={"layer": "A-DOOR"})
    s_buf = io.StringIO()
    doc.write(s_buf)
    dxf_res = import_blueprint_bytes("p.dxf", s_buf.getvalue().encode("utf-8"))
    dxf_doors = [o for o in dxf_res["layout"]["obstacles"] if o["type"] == "entrance"]
    assert any(abs(o["w"] - 0.9) <= 0.15 for o in dxf_doors)
    assert not any(o.get("fixture") == "gondola" for o in dxf_res["layout"]["obstacles"])
    assert len(dxf_res["layout"]["rooms"]) >= 3

    # 5. SVG <defs> skipped & <use href> resolved
    svg = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 800" width="10m" height="8m">
      <defs>
        <g id="desk"><rect x="0" y="0" width="180" height="80"/></g>
        <rect id="should_skip" x="10" y="10" width="150" height="150"/>
      </defs>
      <rect x="0" y="0" width="1000" height="800" fill="none" stroke="#000" stroke-width="8"/>
      <use href="#desk" x="300" y="300"/>
      <text x="390" y="340">Desk</text>
    </svg>'''
    svg_res = import_blueprint_bytes("plan.svg", svg)
    assert len(svg_res["layout"]["obstacles"]) == 1

    # 6. Vector PDF room <rect> splitting + crossing line crop_box preservation
    pdf_doc = fitz.open()
    pg = pdf_doc.new_page(width=600, height=500)
    sh = pg.new_shape()
    sh.draw_rect(fitz.Rect(50, 50, 550, 450))
    sh.draw_rect(fitz.Rect(300, 50, 550, 450))
    sh.draw_line(fitz.Point(50, 250), fitz.Point(550, 250))
    sh.finish(color=(0, 0, 0), width=2)
    sh.commit()
    pg.insert_text((400, 150), "Office", fontsize=14)
    pg.insert_text((400, 350), "Storage", fontsize=14)
    pdf_res = import_blueprint_bytes("p.pdf", pdf_doc.tobytes(), width_m=12.0, height_m=10.0)
    assert not any(o.get("fixture") == "gondola" for o in pdf_res["layout"]["obstacles"])
    assert len(pdf_res["layout"]["rooms"]) >= 3
    crop_res = import_blueprint_bytes(
        "p.pdf", pdf_doc.tobytes(), width_m=6.0, height_m=10.0, crop_box={"x0": 0.25, "y0": 0.0, "x1": 0.75, "y1": 1.0}
    )
    assert len(crop_res["layout"]["rooms"]) >= 2

    # 7. Dark-mode CAD viewport surrounded by 60% light margin + 5px diagonal interior wall
    dm = np.full((800, 1200, 3), 255, dtype=np.uint8)
    dm[220:580, 260:940] = (20, 20, 20)
    cv2.rectangle(dm, (280, 240), (920, 560), (240, 240, 240), 6)
    cv2.line(dm, (600, 240), (600, 560), (240, 240, 240), 6)
    ok_dm, buf_dm = cv2.imencode(".png", dm)
    assert ok_dm
    dm_res = import_blueprint_bytes("dark_margin.png", buf_dm.tobytes(), prefer_offline=True)
    assert len(dm_res["layout"]["rooms"]) == 2

    dg = np.full((800, 1200, 3), 255, dtype=np.uint8)
    cv2.rectangle(dg, (80, 80), (1120, 720), (15, 15, 15), 14)
    cv2.line(dg, (80, 80), (600, 400), (15, 15, 15), 5)
    cv2.line(dg, (600, 400), (1120, 400), (15, 15, 15), 5)
    ok_dg, buf_dg = cv2.imencode(".png", dg)
    assert ok_dg
    dg_res = import_blueprint_bytes("diag5.png", buf_dg.tobytes(), width_m=12.0, height_m=8.0, prefer_offline=True)
    assert len(dg_res["layout"]["rooms"]) >= 2


def test_http_422_form_overrides_malformed_inputs_and_diagonal_calibration():
    valid_png = np.full((320, 480, 3), 255, dtype=np.uint8)
    cv2.rectangle(valid_png, (30, 30), (450, 290), (0, 0, 0), 8)
    ok, png_buf = cv2.imencode(".png", valid_png)
    assert ok
    png_bytes = png_buf.tobytes()

    # 1. Invalid Form overrides must return HTTP 422 (NOT silent clamping) on both standard & stream endpoints
    invalid_cases = [
        {"widthM": "1.0", "preferOffline": "true"},
        {"widthM": "250.0", "preferOffline": "true"},
        {"heightM": "1.0", "preferOffline": "true"},
        {"heightM": "250.0", "preferOffline": "true"},
        {"ceilingHeight": "1.0", "preferOffline": "true"},
        {"ceilingHeight": "7.5", "preferOffline": "true"},
        {"widthM": "nan", "preferOffline": "true"},
    ]
    for endpoint in ("/api/v1/import/blueprint", "/api/v1/import/blueprint/stream"):
        for data in invalid_cases:
            resp = client.post(
                endpoint,
                files={"file": ("plan.png", png_bytes, "image/png")},
                data=data,
            )
            assert resp.status_code == 422, f"{endpoint} failed for {data}: {resp.status_code} {resp.text}"

    # 2. Malformed inputs across preview, blueprint, and photos must return HTTP 422 (never HTTP 500)
    for bad_name, bad_bytes, bad_mime in (
        ("broken.pdf", b"%PDF-1.4\nnot-a-valid-xref", "application/pdf"),
        ("broken.svg", b"<svg><unclosed>", "image/svg+xml"),
        ("broken.png", b"not-an-image-payload", "image/png"),
        ("broken.dxf", b"0\nSECTION\n2\nENTITIES\nGARBAGE", "application/dxf"),
    ):
        prev_r = client.post("/api/v1/import/blueprint/preview", files={"file": (bad_name, bad_bytes, bad_mime)})
        assert prev_r.status_code == 422, f"preview {bad_name}: {prev_r.status_code}"
        imp_r = client.post(
            "/api/v1/import/blueprint",
            files={"file": (bad_name, bad_bytes, bad_mime)},
            data={"preferOffline": "true"},
        )
        assert imp_r.status_code == 422, f"import {bad_name}: {imp_r.status_code}"

    bad_photo = client.post(
        "/api/v1/import/photos",
        files=[("files", ("bad.jpg", b"corrupt-jpeg", "image/jpeg"))],
        data={"preferOffline": "true"},
    )
    assert bad_photo.status_code == 422

    bad_photo_dims = client.post(
        "/api/v1/import/photos",
        files=[("files", ("ok.png", png_bytes, "image/png"))],
        data={"widthM": "1.0", "preferOffline": "true"},
    )
    assert bad_photo_dims.status_code == 422

    # 3. Diagonal calibrationLine up to 500 m (e.g. 210 m across a 148m x 148m warehouse) accepted cleanly
    sq_img = np.full((600, 600, 3), 255, dtype=np.uint8)
    cv2.rectangle(sq_img, (30, 30), (570, 570), (0, 0, 0), 10)
    cv2.rectangle(sq_img, (220, 220), (340, 280), (20, 20, 20), -1)
    ok_sq, sq_buf = cv2.imencode(".png", sq_img)
    assert ok_sq
    diag_cal = json.dumps({"x1": 0.05, "y1": 0.05, "x2": 0.95, "y2": 0.95, "meters": 210.0})
    cal_resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("mega_warehouse.png", sq_buf.tobytes(), "image/png")},
        data={"calibrationLine": diag_cal, "preferOffline": "true"},
    )
    assert cal_resp.status_code == 200
    cal_lay = cal_resp.json()["layout"]
    LayoutData.parse_obj(cal_lay)
    assert 140.0 <= cal_lay["widthM"] <= 150.0
    assert 140.0 <= cal_lay["heightM"] <= 150.0

    # Calibration > 500 m still returns HTTP 422
    too_long_cal = json.dumps({"x1": 0.1, "y1": 0.5, "x2": 0.9, "y2": 0.5, "meters": 500.1})
    bad_cal_resp = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("mega_warehouse.png", sq_buf.tobytes(), "image/png")},
        data={"calibrationLine": too_long_cal, "preferOffline": "true"},
    )
    assert bad_cal_resp.status_code == 422


def test_vector_pdf_and_svg_hybrid_vision_enrichment(monkeypatch):
    import urllib.request

    # Vector PDF with unlabeled furniture block, unlabeled room, and NO scale dimensions
    pdf_doc = fitz.open()
    pg = pdf_doc.new_page(width=800, height=600)
    sh = pg.new_shape()
    sh.draw_rect(fitz.Rect(50, 50, 750, 550))
    sh.draw_line(fitz.Point(350, 50), fitz.Point(350, 550))
    # Unlabeled furniture block on right side (x=450..570, y=180..250 -> ~9..11m x 3.6..5m after 16x12 scale)
    sh.draw_rect(fitz.Rect(450, 180, 570, 250))
    sh.finish(color=(0, 0, 0), width=2)
    sh.commit()
    pdf_bytes = pdf_doc.tobytes()

    # SVG with unlabeled block, generic room, and NO scale dimensions
    svg_bytes = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600" width="800" height="600">
      <rect x="40" y="40" width="720" height="520" fill="none" stroke="#111" stroke-width="6"/>
      <line x1="360" y1="40" x2="360" y2="560" stroke="#111" stroke-width="4"/>
      <rect x="480" y="160" width="140" height="80" fill="#ddd" stroke="#111" stroke-width="2"/>
    </svg>"""

    # 1. With GEMINI_API_KEY unset (or preferOffline=True), vector parsers stay local and make zero HTTP calls
    called_urls: list[str] = []

    class _FakeResp:
        def __init__(self, payload: dict):
            self._raw = json.dumps({
                "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}],
            }).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self) -> bytes:
            return self._raw

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=22: (called_urls.append(req.full_url), _FakeResp({}))[1])
    local_pdf = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("unlabeled.pdf", pdf_bytes, "application/pdf")},
    )
    assert local_pdf.status_code == 200
    assert local_pdf.json()["meta"]["mode"] == "local-vector-pdf"
    local_svg = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("unlabeled.svg", svg_bytes, "image/svg+xml")},
    )
    assert local_svg.status_code == 200
    assert local_svg.json()["meta"]["mode"] == "local-svg"
    assert called_urls == []

    # 2. With GEMINI_API_KEY set and preferOffline=False, Vision enriches vector PDF -> hybrid-vector-pdf+vision
    monkeypatch.setenv("GEMINI_API_KEY", "test-vision-key")
    # Also ensure preferOffline=true bypasses Vision even when GEMINI_API_KEY is set
    offline_pdf = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("unlabeled.pdf", pdf_bytes, "application/pdf")},
        data={"preferOffline": "true"},
    )
    assert offline_pdf.status_code == 200
    assert offline_pdf.json()["meta"]["mode"] == "local-vector-pdf"
    assert called_urls == []

    def _mock_urlopen_pdf(req, timeout=22):
        called_urls.append(req.full_url)
        body = json.loads(req.data.decode("utf-8"))
        prompt_text = body["contents"][0]["parts"][0]["text"]
        # Locate the unlabeled gondola obstacle ID sent to Vision
        obs_json_line = [ln for ln in prompt_text.splitlines() if ln.startswith("Existing obstacles=")][0]
        obs_list = json.loads(obs_json_line.split("=", 1)[1])
        unlabeled_id = next(o["id"] for o in obs_list if not o.get("name") and o.get("fixture") != "partition")
        rooms_json_line = [ln for ln in prompt_text.splitlines() if ln.startswith("Existing rooms=")][0]
        rooms_list = json.loads(rooms_json_line.split("=", 1)[1])
        first_room_id = rooms_list[0]["id"]
        return _FakeResp({
            "scaleCheck": {"verifiedWidthM": 16.0, "verifiedHeightM": 12.0, "reason": "matched aspect"},
            "labels": [{"id": unlabeled_id, "name": "Reception Desk", "type": "pos", "fixture": None, "elev": 1.1}],
            "dropIds": [],
            "roomUpdates": [{"id": first_room_id, "name": "Main Lobby", "kind": "lobby", "monitor": True}],
            # Phantom box in blank white area must be filtered by ink_mask
            "missing": [{"name": "Ghost Box", "type": "shelf", "fixture": "gondola", "x": 1.2, "y": 1.2, "w": 1.0, "h": 0.6, "elev": 1.4}],
        })

    monkeypatch.setattr(urllib.request, "urlopen", _mock_urlopen_pdf)
    hyb_pdf = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("unlabeled.pdf", pdf_bytes, "application/pdf")},
    )
    assert hyb_pdf.status_code == 200
    pdf_data = hyb_pdf.json()
    assert pdf_data["meta"]["mode"] == "hybrid-vector-pdf+vision"
    assert pdf_data["layout"]["widthM"] == 16.0
    assert pdf_data["layout"]["heightM"] == 12.0
    assert any(o.get("name") == "Reception Desk" and o.get("type") == "pos" and o.get("riskWmax") == 5 for o in pdf_data["layout"]["obstacles"])
    assert not any(o.get("name") == "Ghost Box" for o in pdf_data["layout"]["obstacles"])
    assert any(rm.get("name") == "Main Lobby" and rm.get("kind") == "lobby" for rm in pdf_data["layout"]["rooms"])

    # 3. With GEMINI_API_KEY set and preferOffline=False, Vision enriches SVG -> hybrid-svg+vision
    def _mock_urlopen_svg(req, timeout=22):
        called_urls.append(req.full_url)
        body = json.loads(req.data.decode("utf-8"))
        prompt_text = body["contents"][0]["parts"][0]["text"]
        obs_json_line = [ln for ln in prompt_text.splitlines() if ln.startswith("Existing obstacles=")][0]
        obs_list = json.loads(obs_json_line.split("=", 1)[1])
        unlabeled_id = next(o["id"] for o in obs_list if not o.get("name") and o.get("fixture") != "partition")
        rooms_json_line = [ln for ln in prompt_text.splitlines() if ln.startswith("Existing rooms=")][0]
        rooms_list = json.loads(rooms_json_line.split("=", 1)[1])
        first_room_id = rooms_list[0]["id"]
        return _FakeResp({
            "scaleCheck": {"verifiedWidthM": 14.0, "verifiedHeightM": 10.0, "reason": "matched aspect"},
            "labels": [{"id": unlabeled_id, "name": "Storage Rack", "type": "shelf", "fixture": "wall-shelf", "elev": 1.8}],
            "dropIds": [],
            "roomUpdates": [{"id": first_room_id, "name": "Office", "kind": "office", "monitor": True}],
            "missing": [],
        })

    monkeypatch.setattr(urllib.request, "urlopen", _mock_urlopen_svg)
    hyb_svg = client.post(
        "/api/v1/import/blueprint",
        files={"file": ("unlabeled.svg", svg_bytes, "image/svg+xml")},
    )
    assert hyb_svg.status_code == 200
    svg_data = hyb_svg.json()
    assert svg_data["meta"]["mode"] == "hybrid-svg+vision"
    assert svg_data["layout"]["widthM"] == 14.0
    assert svg_data["layout"]["heightM"] == 10.0
    assert any(o.get("name") == "Storage Rack" and o.get("fixture") == "wall-shelf" for o in svg_data["layout"]["obstacles"])
    assert any(rm.get("name") == "Office" and rm.get("kind") == "office" for rm in svg_data["layout"]["rooms"])
    assert len(called_urls) == 2


def test_real_world_generalization_fixes():
    from backend.importers.classify import classify_room_zone
    from backend.importers.raster import _extract_outer_interior, _prepare_raster_masks, _seal_and_flood_with_fallback
    from backend.importers.scale import cluster_margin_dimension_chains, detect_unitless_cm_drawing

    # 1. Parallel outer-total (12.0m) vs inner sub-dim chain (8.0+8.0+8.0m) separated by 15px must prefer outer 12.0m
    bot_entries = [(488.0, 678.0, 12.0), (318.0, 663.0, 8.0), (510.0, 663.0, 8.0), (680.0, 663.0, 8.0)]
    assert cluster_margin_dimension_chains(bot_entries, 764.0, 1024.0, prefer_outer="max") == 12.0
    assert detect_unitless_cm_drawing(["903", "650", "691", "200", "300", "50"]) is True
    assert detect_unitless_cm_drawing(["10m", "6m", "60m2"]) is False

    # 2. Room classification dominance guard: corner KHO inside a dominant retail floor must not turn whole store into Storage
    poly_big = [[0.0, 0.0], [10.0, 0.0], [10.0, 6.0], [0.0, 6.0]]
    kind_big, _ = classify_room_zone(poly_big, 58.0, ["KHO", "KE HANG", "QUAY THU NGAN"], 0, 60.0, has_retail_context=True)
    assert kind_big == "retail"
    poly_small = [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
    kind_small, _ = classify_room_zone(poly_small, 4.0, ["KHO"], 1, 60.0, has_retail_context=True)
    assert kind_small == "storage"

    # 3. Colored/beige floor fill excluded from binary AND bright white fixtures extracted cleanly
    beige_img = np.full((560, 740, 3), 255, dtype=np.uint8)
    beige_img[40:520, 40:700] = (174, 212, 217)  # beige floor (BGR)
    cv2.rectangle(beige_img, (40, 40), (700, 520), (40, 40, 40), 10)
    # Two white vertical gondolas on the beige floor
    cv2.rectangle(beige_img, (210, 130), (265, 360), (255, 255, 255), -1)
    cv2.rectangle(beige_img, (210, 130), (265, 360), (80, 80, 80), 2)
    cv2.rectangle(beige_img, (380, 130), (435, 360), (255, 255, 255), -1)
    cv2.rectangle(beige_img, (380, 130), (435, 360), (80, 80, 80), 2)
    _, _, bin_mask, _, _, _, _ = _prepare_raster_masks(beige_img)
    assert float(np.mean(bin_mask > 0)) < 0.18
    ok_b, buf_b = cv2.imencode(".png", beige_img)
    assert ok_b
    res_b = import_blueprint_bytes("beige_floor.png", buf_b.tobytes(), width_m=9.0, height_m=6.5, prefer_offline=True)
    assert len(res_b["layout"]["obstacles"]) >= 2

    # 4. Wide open perimeter exit gaps (15% of side) must be sealed by directional closing instead of leaking interior
    exit_mask = np.zeros((600, 500), dtype=np.uint8)
    cv2.rectangle(exit_mask, (40, 60), (460, 540), 255, 10)
    # Carve two wide open exits (top-right 70px, bottom-left 85px) + interior divider
    exit_mask[50:75, 340:410] = 0
    exit_mask[530:555, 130:215] = 0
    cv2.rectangle(exit_mask, (40, 60), (190, 220), 255, 8)
    _, _, _, wc_e, area_e = _seal_and_flood_with_fallback(exit_mask, 500, 600, 5)
    assert wc_e and area_e >= 420 * 480 * 0.85

    # 5. Framed architectural sheet + right-side title block stripped via trim_box so inner building locks cleanly
    sheet_mask = np.zeros((760, 1020), dtype=np.uint8)
    cv2.rectangle(sheet_mask, (30, 20), (990, 740), 255, 6)  # outer A3 border
    cv2.line(sheet_mask, (860, 20), (860, 740), 255, 4)  # right title-block divider
    cv2.rectangle(sheet_mask, (180, 110), (770, 640), 255, 10)  # inner building
    _, _, _, wc_s, stripped = _extract_outer_interior(sheet_mask, 1020, 760, False, raw_trim_box=(120, 80, 1020, 660))
    assert stripped is not None and wc_s
    ix, iy, ibw, ibh = cv2.boundingRect(max(wc_s, key=cv2.contourArea))
    assert 550 <= ibw <= 640 and 490 <= ibh <= 570


def test_vision_first_raster_extraction_and_shapely_room_partition(monkeypatch):
    import json
    import urllib.request

    # Synthetic 10m x 6m retail floor plan with outer margin space (simulating dimension lines)
    img = np.full((600, 1000, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (150, 90), (850, 510), (30, 30, 30), 8)
    # Draw interior vertical partition wall and a shelf rectangle inside the building
    cv2.line(img, (325, 90), (325, 230), (30, 30, 30), 6)
    cv2.rectangle(img, (500, 250), (700, 310), (30, 30, 30), 3)
    ok_i, png_bytes = cv2.imencode(".png", img)
    assert ok_i

    pass1_payload = {
        "buildingBox": [150, 150, 850, 850],
        "floorPolygon": None,
        "widthM": 10.0,
        "heightM": 6.0,
    }
    pass2_payload = {
        "rooms": [
            {"name": "Sales Floor", "kind": "retail", "monitor": True, "box": [0, 0, 1000, 1000]},
            {"name": "KHO", "kind": "storage", "monitor": True, "box": [0, 0, 330, 250]},
            {"name": "WC", "kind": "restroom", "monitor": False, "box": [0, 250, 330, 420]},
        ],
        "partitions": [
            {"x1": 0, "y1": 330, "x2": 420, "y2": 330},
            {"x1": 250, "y1": 0, "x2": 250, "y2": 330},
        ],
        "doors": [
            {"name": "LỐI VÀO", "box": [940, 160, 1000, 340], "isExterior": True, "wallAxis": "horizontal"},
            # Swing-arc box is slightly wider than tall, yet sits on the vertical partition at x=250 -> must snap vertical!
            {"name": "Kho Door", "box": [120, 190, 250, 320], "isExterior": False, "wallAxis": "vertical"},
            # Glass window must be strictly excluded from doors
            {"name": "KÍNH", "box": [950, 20, 1000, 140], "isExterior": True, "wallAxis": "horizontal"},
        ],
        "windows": [
            {"label": "Storefront Glass", "x1": 450, "y1": 1000, "x2": 820, "y2": 1000, "sillM": 0.4, "heightM": 2.0},
        ],
        "obstacles": [
            {"name": "QUẦY THU NGÂN", "type": "pos", "fixture": None, "box": [780, 360, 960, 520], "elev": 1.05},
            {"name": "KỆ HÀNG", "type": "shelf", "fixture": "gondola", "box": [380, 500, 520, 780], "elev": 1.45},
        ],
    }

    pass3_payload = {
        "missingPartitions": [
            {"x1": 700, "y1": 0, "x2": 700, "y2": 220},
        ],
        "missingDoors": [],
        "missingObstacles": [
            {"name": "Bàn tròn", "type": "shelf", "fixture": "seating", "shape": "circle", "box": [600, 620, 750, 740], "elev": 0.78},
        ],
    }

    call_idx = {"n": 0}

    class _FakeResp:
        def __init__(self, data):
            self._data = data
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(self._data)}]}}]}).encode("utf-8")

    def _mock_urlopen(req, timeout=45):
        call_idx["n"] += 1
        if call_idx["n"] == 1:
            return _FakeResp(pass1_payload)
        if call_idx["n"] == 2:
            return _FakeResp(pass2_payload)
        return _FakeResp(pass3_payload)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(urllib.request, "urlopen", _mock_urlopen)

    res = import_blueprint_bytes("retail_10x6.png", png_bytes.tobytes(), prefer_offline=False)
    assert call_idx["n"] == 3
    assert res["meta"]["mode"].startswith("vision-first")
    lay = res["layout"]
    assert lay["widthM"] == 10.0
    assert lay["heightM"] == 6.0
    assert len(lay["floorPolygon"]) == 4
    rooms = lay["rooms"]
    assert len(rooms) == 3
    by_kind = {r["kind"]: r for r in rooms}
    assert by_kind["restroom"]["monitor"] is False
    assert by_kind["storage"]["monitor"] is True
    assert by_kind["retail"]["monitor"] is True
    assert 58.0 <= sum(r["areaM2"] for r in rooms) <= 61.0
    doors = [o for o in lay["obstacles"] if o["type"] == "entrance"]
    assert not any("KÍNH" in (d.get("name") or "") for d in doors)
    kho_door = next(d for d in doors if d.get("name") == "Kho Door")
    assert kho_door["angle"] == 90.0  # canonical vertical door orientation inherited from vertical partition wall
    assert any(o["type"] == "pos" and o.get("name") == "QUẦY THU NGÂN" for o in lay["obstacles"])
    round_table = next(o for o in lay["obstacles"] if o.get("name") == "Bàn tròn")
    assert len(round_table.get("polygon") or []) == 8
    assert round_table["elev"] <= 0.85
    wins = lay.get("windows") or []
    assert len(wins) == 1
    assert wins[0]["y1"] == 6.0 and wins[0]["y2"] == 6.0
    from backend.main import _wall_anchors

    anchors_with_win = _wall_anchors(10.0, 6.0, 1.0, None, wins)
    assert not any(y == 6.0 and 4.8 <= x <= 8.0 for x, y in anchors_with_win)

    # When user provides a cropBox, Pass 1 is skipped automatically (only Pass 2 + Pass 3 run -> 2 calls)
    call_idx["n"] = 0

    def _mock_urlopen_cropped(req, timeout=45):
        call_idx["n"] += 1
        return _FakeResp(pass2_payload if call_idx["n"] == 1 else pass3_payload)

    monkeypatch.setattr(urllib.request, "urlopen", _mock_urlopen_cropped)
    res_crop = import_blueprint_bytes(
        "retail_10x6_crop.png",
        png_bytes.tobytes(),
        width_m=10.0,
        height_m=6.0,
        crop_box={"x0": 0.14, "y0": 0.14, "x1": 0.86, "y1": 0.86},
        prefer_offline=False,
    )
    assert call_idx["n"] == 2
    assert res_crop["meta"]["mode"].startswith("vision-first")

    # _snap_building_box_to_walls must ignore 1px outer dimension lines and snap onto the thick >=6px building wall
    from backend.importers.vision import _snap_building_box_to_walls

    dim_img = np.full((600, 1000, 3), 255, dtype=np.uint8)
    cv2.rectangle(dim_img, (180, 120), (880, 520), (25, 25, 25), 8)  # thick architectural wall
    cv2.line(dim_img, (150, 120), (150, 520), (40, 40, 40), 1)       # 1px left dimension line
    cv2.line(dim_img, (180, 95), (880, 95), (40, 40, 40), 1)         # 1px top dimension line
    sx0, sy0, sx1, sy1 = _snap_building_box_to_walls(dim_img, 165, 105, 882, 522)
    assert abs(sx0 - 180) <= 6
    assert abs(sy0 - 120) <= 6


