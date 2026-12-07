"""Building-agnostic word-boundary semantic classification for floor-plan labels, rooms, and CAD layers."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Iterable

import cv2
import numpy as np

# kind -> (default_english_name, monitor, default_risk_weight, default_dori_target)
ROOM_PROFILES: dict[str, tuple[str, bool, float, str]] = {
    "retail": ("Sales Floor", True, 1.5, "recognize"),
    "cashier": ("Cashier", True, 3.5, "identify"),
    "lobby": ("Lobby", True, 2.5, "identify"),
    "corridor": ("Corridor", True, 2.0, "recognize"),
    "storage": ("Storage", True, 2.5, "recognize"),
    "backroom": ("Backroom", True, 2.0, "observe"),
    "office": ("Office", True, 1.5, "observe"),
    "restroom": ("Restroom", False, 0.0, "none"),
    "changing_room": ("Changing Room", False, 0.0, "none"),
    "other": ("Room", True, 1.0, "observe"),
}


def _strip_accents_upper(text: str) -> str:
    norm = unicodedata.normalize("NFKD", str(text).replace("Đ", "D").replace("đ", "d"))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).upper()


def _tok_text(text: str) -> str:
    """Normalize punctuation/underscores/hyphens to single spaces while preserving alphanumeric tokens."""
    u = _strip_accents_upper(text)
    return re.sub(r"[^A-Z0-9]+", " ", u).strip()


def _wb(*patterns: str) -> re.Pattern[str]:
    joined = "|".join(f"(?:{p})" for p in patterns)
    return re.compile(rf"(?<![A-Z0-9])(?:{joined})(?![A-Z0-9])")


_ACCESSIBILITY_IGNORE_RE = _wb(
    r"WHEEL\s*CHAIR(?:\s+TURNING(?:\s+RADIUS)?)?",
    r"TURNING\s+RADIUS",
    r"ADA\s+CIRCLE",
    r"ACCESSIBLE\s+TURNING",
)

_WINDOW_RE = _wb(r"WINDOW", r"CUA\s+SO", r"GLAZING")

_ATM_RE = _wb(r"ATM", r"MAY\s+ATM", r"CAY\s+ATM", r"RUT\s+TIEN", r"KIOSK\s+THANH\s+TOAN")
_CHECKOUT_RACK_RE = _wb(r"CHECKOUT\s+RACK", r"IMPULSE\s+RACK", r"IMPULSE", r"KE\s+THU\s+NGAN", r"KE\s+GAN\s+POS")

_BAKERY_RE = _wb(
    r"BAKERY(?:\s+CASE)?",
    r"PASTRY",
    r"CAKE(?:\s+CASE)?",
    r"CROISSANT",
    r"DONUT",
    r"BREAD\s+CASE",
    r"BAGUETTE",
    r"QUAY\s+BANH",
    r"TU\s+BANH",
    r"BANH\s+NGOT",
    r"BANH\s+MI",
)

_SNACK_BAR_RE = _wb(
    r"SNACK\s+BAR",
    r"SNACK\s+COUNTER",
    r"FAST\s+FOOD",
    r"COFFEE(?:\s+BAR|\s+COUNTER)?",
    r"ESPRESSO",
    r"CAFE",
    r"BARISTA",
    r"SLUSH",
    r"MICROWAVE",
    r"HOT\s+DOG",
    r"NACHO",
    r"FOUNTAIN",
    r"ROLLER\s+GRILL",
    r"NOODLE\s+BAR",
    r"HAM\s+NONG",
    r"PHA\s+MI",
    r"QUAY\s+CA\s+PHE",
    r"QUAY\s+AN\s+VAT",
    r"DO\s+AN\s+NONG",
)

_FREEZER_RE = _wb(
    r"FREEZER",
    r"FROZEN(?:\s+FOOD)?",
    r"ICE\s+CREAM",
    r"ICE\s+CHEST",
    r"ICE\s+BAG",
    r"ICE\s+MACHINE",
    r"ICE",
    r"GELATO",
    r"TU\s+DONG",
    r"DONG\s+LANH",
    r"NUOC\s+DA",
    r"QUAY\s+KEM",
    r"TU\s+KEM",
)

_POS_RE = _wb(
    r"POS",
    r"CASHIER",
    r"CHECKOUT",
    r"SELF\s+CHECKOUT",
    r"REGISTER",
    r"CASH\s+REGISTER",
    r"CASH\s+DESK",
    r"CASH\s+COUNTER",
    r"CASH",
    r"ORDERING(?:\s+COUNTER)?",
    r"ORDER\s+COUNTER",
    r"THU\s+NGAN",
    r"QUAY\s+THU(?:\s+NGAN)?",
    r"QUAY\s+TINH\s+TIEN",
    r"TINH\s+TIEN",
    r"PAYMENT\s+COUNTER",
    r"RECEPTION\s+DESK",
)

_ENTRANCE_RE = _wb(
    r"DOORS?",
    r"ENTRANCE",
    r"EXIT",
    r"MAIN\s+ENTRY",
    r"CUA\s+VAO",
    r"CUA\s+CHINH",
    r"LOI\s+VAO",
    r"LOI\s+RA",
    r"CUA",
)

_FRIDGE_RE = _wb(
    r"DRINKS?",
    r"SOFT\s+DRINKS?",
    r"BEVERAGES?",
    r"BEER",
    r"DAIRY",
    r"COOLER",
    r"CHILLER",
    r"FRIDGE",
    r"REFRIGERATOR",
    r"SHOWCASE",
    r"MILK",
    r"SODA",
    r"JUICE",
    r"YOGURT",
    r"HAI\s+SAN",
    r"TU\s+MAT",
    r"TU\s+LANH",
    r"DO\s+UONG",
    r"NUOC\s+NGOT",
)

_LOCKED_CABINET_RE = _wb(
    r"LOCKED(?:\s+CABINET)?",
    r"TOBACCO",
    r"CIGAR(?:ETTE)?",
    r"VAPE",
    r"LIQUOR",
    r"SPIRIT",
    r"GLASS\s+CABINET",
    r"VALUABLES?",
    r"JEWELRY",
    r"PHARMACY",
    r"NARCOTICS",
    r"SAFE",
    r"THUOC\s+LA",
    r"TU\s+KHOA",
    r"TU\s+KINH",
    r"RUOU",
)

_DRY_FOOD_GONDOLA_RE = _wb(
    r"CANNED\s+FOOD",
    r"INSTANT\s+FOOD",
    r"DRY\s+FOOD",
    r"PET\s+FOOD",
    r"SNACK\s+FOOD",
)

_FOOD_COUNTER_RE = _wb(
    r"TOILETS?",
    r"URINALS?",
    r"BIDET",
    r"DELI",
    r"FRUIT",
    r"COOKIE",
    r"LOTTO",
    r"FOOD\s+COUNTER",
    r"FOOD\s+PREP",
    r"FOOD",
    r"SANDWICH",
    r"SINK",
    r"LAVABO",
    r"VANITY",
    r"COUNTERTOP",
    r"KITCHEN\s+COUNTER",
    r"BAN\s+BEP",
    r"CHAU\s+RUA",
    r"BON\s+RUA",
    r"QUAY\s+PHA(?:\s+CHE)?",
    r"QUAY\s+BEP",
    r"QUAY\s+CHE\s+BIEN",
)

_SEATING_RE = _wb(
    r"SEATING(?:\s+AREA)?",
    r"DINING(?:\s+TABLE)?",
    r"CONFERENCE\s+TABLE",
    r"MEETING\s+TABLE",
    r"WORKSTATION",
    r"STUDY\s+TABLE",
    r"TABLE",
    r"DESK",
    r"BOOTH",
    r"SOFA",
    r"COUCH",
    r"BENCH",
    r"BED",
    r"SINGLE\s+BED",
    r"DOUBLE\s+BED",
    r"QUEEN\s+BED",
    r"KING\s+BED",
    r"LOUNGE",
    r"BAN\s+AN",
    r"BAN\s+GHE",
    r"BAN\s+LAM\s+VIEC",
    r"BAN\s+HOP",
    r"KHU\s+NGOI",
    r"BAN\s+CAFE",
    r"GIUONG",
)

_CHAIR_RE = _wb(
    r"CHAIRS?",
    r"STOOLS?",
    r"ARMCHAIRS?",
    r"BAR\s*STOOLS?",
    r"GHE\s+NGOI",
    r"GHE\s+CAO",
    r"GHE\s+DON",
    r"GHE",
)

_BASKET_STAND_RE = _wb(
    r"BASKET(?:\s+STAND)?",
    r"TROLLEY",
    r"SHOPPING\s+CART",
    r"CART",
    r"GIO\s+HANG",
    r"XE\s+DAY",
    r"KE\s+GIO",
)

_PROMO_ISLAND_RE = _wb(
    r"PROMO(?:\s+ISLAND)?",
    r"FEATURE\s+(?:DISPLAY|ISLAND|TABLE)",
    r"DUMP\s+BIN",
    r"KHUYEN\s+MAI",
    r"DAO\s+KHUYEN\s+MAI",
)

_ENDCAP_RE = _wb(r"ENDCAP", r"END\s+CAP", r"DAU\s+KE")

_STAIRS_RE = _wb(r"STAIRS?", r"STAIRCASE", r"STAIRWELL", r"ESCALATOR", r"CAU\s+THANG", r"THANG\s+BO")

_COLUMN_RE = _wb(r"COLUMN", r"PILLAR", r"ELEVATOR", r"LIFT", r"COT", r"THANG\s+MAY")

_LOCKER_RE = _wb(
    r"LOCKERS?",
    r"PARCEL\s+LOCKER",
    r"STORAGE\s+CABINET",
    r"FILING\s+CABINET",
    r"WARDROBE",
    r"CLOSET",
    r"SERVER\s+RACK",
    r"CABINET",
    r"TU\s+DO",
    r"TU\s+GUI\s+DO",
    r"TU\s+HO\s+SO",
    r"TU\s+QUAN\s+AO",
)

_WALL_SHELF_RE = _wb(r"WALL\s+SHELF", r"SAT\s+TUONG", r"KE\s+TUONG")

_GONDOLA_RE = _wb(
    r"GONDOLA",
    r"SHELF",
    r"SHELVING",
    r"RACK",
    r"PALLET\s+RACK",
    r"BOOKCASE",
    r"BOOKSHELF",
    r"NEW\s+PRODUCT",
    r"CEREAL",
    r"BREAD",
    r"CHIP",
    r"SNACKS?",
    r"CANDY",
    r"CANNED",
    r"CAR\s+CARE",
    r"FIRST\s+AID",
    r"TOILETRIES",
    r"HEALTH",
    r"BEAUTY",
    r"HOME\s+PRODUCT",
    r"COOKING",
    r"INSTANT",
    r"MAGAZINE",
    r"NEWSPAPER",
    r"KE\s+RAU",
    r"KE\s+HANG",
    r"KE\s+TRUNG\s+BAY",
    r"KE\s+DOI",
    r"TRAI\s+CAY",
    r"DO\s+KHO",
    r"BANH\s+KEO",
    r"TAP\s+HOA",
)

# Room classification patterns (all word-boundary bounded)
_ROOM_RESTROOM_RE = _wb(
    r"WC",
    r"TOILETS?",
    r"TOILETTE",
    r"REST\s*ROOMS?",
    r"BATHROOMS?",
    r"LAVATORY",
    r"WASHROOMS?",
    r"POWDER\s+ROOM",
    r"SHOWER",
    r"NHA\s+VE\s+SINH",
    r"PHONG\s+VE\s+SINH",
    r"VE\s+SINH",
)

_ROOM_CHANGING_RE = _wb(
    r"CHANGING\s+ROOM",
    r"FITTING\s+ROOM",
    r"DRESSING\s+ROOM",
    r"LOCKER\s+ROOM",
    r"PHONG\s+THU(?:\s+DO)?",
    r"THU\s+DO",
    r"PHONG\s+THAY\s+DO",
)

_ROOM_CASHIER_RE = _wb(
    r"CASHIER",
    r"CHECKOUT",
    r"POS",
    r"THU\s+NGAN",
    r"QUAY\s+TIEN",
    r"QUAY\s+THU\s+NGAN",
    r"TINH\s+TIEN",
)

_ROOM_LOBBY_RE = _wb(
    r"LOBBY",
    r"FOYER",
    r"RECEPTION",
    r"WAITING(?:\s+AREA|\s+ROOM)?",
    r"VESTIBULE",
    r"ATRIUM",
    r"ENTRY\s+HALL",
    r"SANH",
    r"LE\s+TAN",
    r"PHONG\s+CHO",
)

_ROOM_CORRIDOR_RE = _wb(
    r"CORRIDOR",
    r"HALLWAY",
    r"PASSAGE",
    r"BREEZEWAY",
    r"AISLE",
    r"HANH\s+LANG",
    r"LOI\s+DI",
)

_ROOM_STORAGE_RE = _wb(
    r"STORAGE",
    r"STORE\s*ROOM",
    r"STOCKROOM",
    r"STOCK\s+ROOM",
    r"WAREHOUSE",
    r"PANTRY",
    r"ARCHIVE",
    r"DEPOT",
    r"KHO(?:\s+HANG)?",
    r"NHA\s+KHO",
    r"CHUA\s+HANG",
)

_ROOM_BACKROOM_RE = _wb(
    r"BACK\s*ROOM",
    r"KITCHEN",
    r"PREP(?:\s+AREA|\s+ROOM)?",
    r"UTILITY",
    r"SERVER(?:\s+ROOM)?",
    r"MECHANICAL",
    r"BOILER",
    r"LAUNDRY",
    r"JANITOR",
    r"GARAGE",
    r"WORKSHOP",
    r"LAB(?:ORATORY)?",
    r"HAU\s+CAN",
    r"NHA\s+BEP",
    r"BEP",
    r"PHONG\s+KY\s+THUAT",
    r"KY\s+THUAT",
)

_ROOM_OFFICE_RE = _wb(
    r"OFFICE",
    r"STUDY",
    r"CONFERENCE(?:\s+ROOM)?",
    r"MEETING(?:\s+ROOM)?",
    r"BOARDROOM",
    r"CLASSROOM",
    r"LECTURE(?:\s+HALL)?",
    r"CLINIC",
    r"EXAM(?:\s+ROOM)?",
    r"CONSULTATION",
    r"MANAGER",
    r"VAN\s+PHONG",
    r"PHONG\s+HOP",
    r"PHONG\s+LAM\s+VIEC",
    r"PHONG\s+HOC",
    r"PHONG\s+KHAM",
)

_ROOM_RETAIL_RE = _wb(
    r"SALES\s+FLOOR",
    r"SALES",
    r"STORE",
    r"SHOP",
    r"SHOWROOM",
    r"RETAIL",
    r"MINI\s*MART",
    r"SUPERMARKET",
    r"CONVENIENCE",
    r"BAN\s+HANG",
    r"SIEU\s+THI",
)

_RETAIL_CUE_RE = _wb(
    r"RETAIL",
    r"SALES\s+FLOOR",
    r"MINI\s*MART",
    r"SUPERMARKET",
    r"CONVENIENCE",
    r"GONDOLA",
    r"CHECKOUT\s+RACK",
    r"IMPULSE",
    r"PROMO\s+ISLAND",
    r"ENDCAP",
    r"BASKET\s+STAND",
    r"CASHIER",
    r"THU\s+NGAN",
    r"SIEU\s+THI",
    r"TAP\s+HOA",
    r"KE\s+HANG",
)

_CAPTION_ONLY_RE = _wb(
    r"RETAIL",
    r"DISPLAY",
    r"AREA",
    r"LAYOUT",
    r"PLAN",
    r"FLOOR\s+PLAN",
    r"SCALE",
    r"SQM",
    r"SEATING",
    r"ORDERING",
    r"COUNTER",
    r"KITCHEN",
    r"STORAGE",
    r"TOILET",
    r"ENTRANCE",
    r"EXIT",
    r"FIRE",
    r"OFFICE",
    r"LOBBY",
    r"CORRIDOR",
    r"BEDROOM",
    r"LIVING",
    r"DINING",
)

_WALL_LAYER_RE = _wb(r"WALLS?", r"TUONG", r"VACH", r"PART(?:ITION)?", r"PERIM(?:ETER)?", r"EXTERIOR", r"BOUND(?:ARY)?", r"FLOOR", r"ARCH")
_PART_LAYER_RE = _wb(r"WALLS?", r"PART(?:ITION)?", r"TUONG", r"VACH")
_ANNO_LAYER_RE = _wb(r"DIM(?:S|ENSION)?", r"TEXT", r"ANNO(?:TATION)?", r"GRID", r"AXIS", r"HATCH", r"DEFPOINTS", r"FURN(?:ITURE)?", r"TITLE", r"BORDER", r"FRAME", r"LEGEND", r"NOTES?")
_ROOM_LAYER_RE = _wb(r"ROOMS?", r"ZONES?", r"AREAS?", r"SPACE")
_DOOR_LAYER_RE = _wb(r"DOORS?", r"CUA", r"ENTRANCE")


def is_accessibility_ignore(text: str) -> bool:
    return bool(_ACCESSIBILITY_IGNORE_RE.search(_tok_text(text)))


def is_pos_label(text: str) -> bool:
    t = _tok_text(text)
    if not t or is_accessibility_ignore(t):
        return False
    # Specific counter types beat generic POS (e.g. QUAY BANH / QUAY CA PHE / QUAY KEM / CHECKOUT RACK)
    if _CHECKOUT_RACK_RE.search(t) or _BAKERY_RE.search(t) or _SNACK_BAR_RE.search(t) or _FREEZER_RE.search(t):
        return False
    return bool(_POS_RE.search(t))


def is_door_label(text: str) -> bool:
    t = _tok_text(text)
    if not t or _WINDOW_RE.search(t):
        return False
    return bool(_ENTRANCE_RE.search(t))


def is_restroom_label(text: str) -> bool:
    t = _tok_text(text)
    if not t or is_accessibility_ignore(t):
        return False
    return bool(_ROOM_RESTROOM_RE.search(t))


def is_caption_only_label(text: str) -> bool:
    t = _tok_text(text)
    if not t:
        return False
    tokens = t.split()
    return bool(tokens) and all(_CAPTION_ONLY_RE.fullmatch(tok) for tok in tokens)


def is_wall_layer(layer: str) -> bool:
    u = _strip_accents_upper(layer).strip()
    if u == "0":
        return True
    return bool(_WALL_LAYER_RE.search(_tok_text(u)))


def is_partition_layer(layer: str) -> bool:
    return bool(_PART_LAYER_RE.search(_tok_text(layer)))


def is_annotation_layer(layer: str) -> bool:
    return bool(_ANNO_LAYER_RE.search(_tok_text(layer)))


def is_room_layer(layer: str) -> bool:
    return bool(_ROOM_LAYER_RE.search(_tok_text(layer)))


def is_door_layer(layer: str) -> bool:
    t = _tok_text(layer)
    if _WINDOW_RE.search(t):
        return False
    return bool(_DOOR_LAYER_RE.search(t))


def has_retail_cues(texts: Iterable[str], obstacles: Iterable[dict[str, Any]] | None = None) -> bool:
    for txt in texts:
        t = _tok_text(txt)
        if t and _RETAIL_CUE_RE.search(t):
            return True
    if obstacles:
        for o in obstacles:
            fix = o.get("fixture")
            if fix in ("gondola", "checkout-rack", "promo-island", "endcap", "basket-stand") and o.get("name"):
                return True
            if o.get("type") == "pos":
                return True
    return False


def _classify_label(text: str) -> tuple[str, str | None] | None:
    """Map recognized floor-plan text to OptiCam (type, fixture) using word-boundary regexes."""
    t = _tok_text(text)
    if not t or is_accessibility_ignore(t):
        return None
    if _WINDOW_RE.search(t) and not _ENTRANCE_RE.search(t):
        return None
    if _ATM_RE.search(t):
        return ("shelf", "atm")
    if _CHECKOUT_RACK_RE.search(t):
        return ("shelf", "checkout-rack")
    if _BAKERY_RE.search(t):
        return ("shelf", "bakery-case")
    if _SNACK_BAR_RE.search(t):
        return ("shelf", "snack-bar")
    if _FREEZER_RE.search(t):
        return ("shelf", "freezer")
    if _POS_RE.search(t):
        return ("pos", None)
    if _ENTRANCE_RE.search(t):
        return ("entrance", None)
    if _FRIDGE_RE.search(t):
        return ("shelf", "fridge")
    if _LOCKED_CABINET_RE.search(t):
        return ("shelf", "locked-cabinet")
    if _DRY_FOOD_GONDOLA_RE.search(t):
        return ("shelf", "gondola")
    if _FOOD_COUNTER_RE.search(t):
        return ("shelf", "food-counter")
    if _STAIRS_RE.search(t):
        return ("shelf", "stairs")
    if _SEATING_RE.search(t):
        return ("shelf", "seating")
    if _CHAIR_RE.search(t):
        return ("shelf", "chair")
    if _BASKET_STAND_RE.search(t):
        return ("shelf", "basket-stand")
    if _PROMO_ISLAND_RE.search(t):
        return ("shelf", "promo-island")
    if _ENDCAP_RE.search(t):
        return ("shelf", "endcap")
    if _LOCKER_RE.search(t):
        return ("shelf", "locker")
    if _WALL_SHELF_RE.search(t):
        return ("shelf", "wall-shelf")
    if _COLUMN_RE.search(t):
        return ("shelf", "column")
    if _GONDOLA_RE.search(t):
        return ("shelf", "gondola")
    return None


classify_label = _classify_label


def classify_dxf_layer_or_label(layer: str, label: str = "") -> tuple[str, str | None] | None:
    """Classify a DXF entity from its layer token and/or enclosed text label."""
    if label:
        res = _classify_label(label)
        if res:
            return res
    t = _tok_text(layer)
    if not t:
        return None
    if _ATM_RE.search(t):
        return ("shelf", "atm")
    if _POS_RE.search(t):
        return ("pos", None)
    if is_door_layer(t):
        return ("entrance", None)
    if _FREEZER_RE.search(t):
        return ("shelf", "freezer")
    if _FRIDGE_RE.search(t):
        return ("shelf", "fridge")
    if _LOCKED_CABINET_RE.search(t):
        return ("shelf", "locked-cabinet")
    if _BAKERY_RE.search(t):
        return ("shelf", "bakery-case")
    if _SNACK_BAR_RE.search(t):
        return ("shelf", "snack-bar")
    if _STAIRS_RE.search(t):
        return ("shelf", "stairs")
    if _SEATING_RE.search(t):
        return ("shelf", "seating")
    if _CHAIR_RE.search(t):
        return ("shelf", "chair")
    if _BASKET_STAND_RE.search(t):
        return ("shelf", "basket-stand")
    if _PROMO_ISLAND_RE.search(t):
        return ("shelf", "promo-island")
    if _ENDCAP_RE.search(t):
        return ("shelf", "endcap")
    if _LOCKER_RE.search(t):
        return ("shelf", "locker")
    if _COLUMN_RE.search(t):
        return ("shelf", "column")
    if _WALL_SHELF_RE.search(t):
        return ("shelf", "wall-shelf")
    if _GONDOLA_RE.search(t):
        return ("shelf", "gondola")
    return None


def classify_room_zone(
    poly_pts: list[list[float]],
    area_m2: float,
    texts_inside: list[str],
    adj_doors: int,
    total_area: float,
    has_retail_context: bool = False,
) -> tuple[str, list[float]]:
    """Classify a room polygon into one of 10 RoomKinds using word-boundary tokens & geometry."""
    joined = _tok_text(" ".join(texts_inside))
    is_minority = (area_m2 <= total_area * 0.55 and area_m2 <= max(80.0, total_area * 0.45)) or total_area <= 30.0
    if joined:
        if is_minority and _ROOM_RESTROOM_RE.search(joined) and not is_accessibility_ignore(joined):
            return "restroom", []
        if is_minority and _ROOM_CHANGING_RE.search(joined):
            return "changing_room", []
        if area_m2 <= max(38.0, total_area * 0.25) and (area_m2 <= total_area * 0.40 or total_area <= 30.0) and _ROOM_CASHIER_RE.search(joined):
            return "cashier", []
        if area_m2 <= max(65.0, total_area * 0.90) and _ROOM_LOBBY_RE.search(joined):
            return "lobby", []
        if area_m2 <= max(60.0, total_area * 0.90) and _ROOM_CORRIDOR_RE.search(joined):
            return "corridor", []
        is_dominant_retail = (area_m2 > total_area * 0.55) and (has_retail_context or bool(_ROOM_RETAIL_RE.search(joined)))
        if (not is_dominant_retail) and _ROOM_STORAGE_RE.search(joined):
            return "storage", []
        if (not is_dominant_retail) and area_m2 <= max(80.0, total_area * 0.90) and _ROOM_BACKROOM_RE.search(joined):
            return "backroom", []
        if (not is_dominant_retail) and _ROOM_OFFICE_RE.search(joined):
            return "office", []
        if _ROOM_RETAIL_RE.search(joined):
            return "retail", []

    if len(poly_pts) >= 3:
        pts_np = np.array(poly_pts, dtype=np.float32)
        (_, _), (rw, rh), _ = cv2.minAreaRect(pts_np)
        rect_aspect = max(rw, rh) / max(0.1, min(rw, rh))
        if rect_aspect >= 3.2 and adj_doors >= 2 and area_m2 <= total_area * 0.35:
            return "corridor", []

    if has_retail_context and area_m2 >= total_area * 0.40:
        return "retail", []
    return ("retail" if has_retail_context else "other"), []
