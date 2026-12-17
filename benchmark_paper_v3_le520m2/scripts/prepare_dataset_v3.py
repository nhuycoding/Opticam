"""Prepare standardized Small-to-Medium Retail dataset (N = 200 stores, <= 520 m2) for Paper v3.

Reuses exact stores and deterministic perturbations from benchmark_2026-12-03/data/
with ZERO mutations to existing datasets or core algorithm files.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC_DATA = ROOT / "benchmark_2026-12-03" / "data"
V3_DIR = ROOT / "benchmark_paper_v3_le520m2"
V3_DATA = V3_DIR / "data"

MULTI_FLOOR_FILES = {
    "cstore_chamfer2_182m2_2floors.json",
    "cstore_polygon12_360m2_5floors.json",
}

SMOKE_KEYS = [
    "cstore_tube_28m2.json",
    "store_60m2.json",
    "vn_sieu_thi_chu_u_108m2.json",
    "cstore_chamfer2_182m2_2floors.json",
    "cstore_lshape_chamfer_350m2.json",
    "cstore_25x20_500m2.json",
]


def main() -> None:
    V3_DATA.mkdir(parents=True, exist_ok=True)
    src_manifest = json.loads((SRC_DATA / "dataset_manifest.json").read_text(encoding="utf-8"))
    src_layouts = json.loads((SRC_DATA / "layouts_all_236.json").read_text(encoding="utf-8"))

    src_layout_map = {item["meta"]["store_id"]: item for item in src_layouts}

    v3_stores_meta: list[dict[str, Any]] = []
    v3_layout_items: list[dict[str, Any]] = []

    for m in src_manifest["stores"]:
        area = float(m["area_m2"])
        if area > 520.0:
            continue
        sid = m["store_id"]
        m_new = copy.deepcopy(m)
        fname = m_new.get("filename", "")
        src_p = m_new.get("source_preset", "")
        is_multi = (fname in MULTI_FLOOR_FILES) or (src_p in MULTI_FLOOR_FILES) or (int(m_new.get("floor_count", 1)) > 1)
        m_new["evaluated_floor"] = "ground" if is_multi else "single"
        m_new["solver_mode_policy"] = "standard_non_sectored"
        m_new["run_papers"] = m_new["cohort_group"] in ("preset", "unseen")
        m_new["run_min_k"] = True
        k_orig = int(m_new["budget_k"])
        m_new["min_k_max"] = max(k_orig + 6, 12) if m_new["size_tier"] == "small" else max(k_orig + 10, 28)
        m_new["run_highs_kpi_constrained"] = m_new["cohort_group"] == "preset"

        v3_stores_meta.append(m_new)
        v3_layout_items.append({"meta": m_new, "raw": copy.deepcopy(src_layout_map[sid]["raw"])})

    # Verify exact stratified totals
    assert len(v3_stores_meta) == 200, f"Expected 200 stores, got {len(v3_stores_meta)}"
    cohort_counts: dict[str, int] = {}
    tier_counts: dict[str, int] = {}
    for m in v3_stores_meta:
        cohort_counts[m["cohort_group"]] = cohort_counts.get(m["cohort_group"], 0) + 1
        tier_counts[m["size_tier"]] = tier_counts.get(m["size_tier"], 0) + 1

    assert cohort_counts == {"preset": 30, "unseen": 80, "perturbation": 90}, f"Bad cohorts: {cohort_counts}"
    assert tier_counts == {"small": 146, "medium": 54}, f"Bad tiers: {tier_counts}"

    # Deterministic Exp 3 Anytime Medium subset (n = 20):
    # All 6 Medium presets + 14 evenly stratified Medium unseen stores across area_m2
    med_presets = sorted(
        [m for m in v3_stores_meta if m["cohort_group"] == "preset" and m["size_tier"] == "medium"],
        key=lambda r: (float(r["area_m2"]), r["store_id"]),
    )
    med_unseen = sorted(
        [m for m in v3_stores_meta if m["cohort_group"] == "unseen" and m["size_tier"] == "medium"],
        key=lambda r: (float(r["area_m2"]), r["store_id"]),
    )
    assert len(med_presets) == 6, f"Expected 6 medium presets, got {len(med_presets)}"
    assert len(med_unseen) >= 14, f"Expected >=14 medium unseen, got {len(med_unseen)}"

    # Evenly spaced indices across sorted med_unseen (e.g. 30 items -> 14 stratified)
    step_idx = [round(i * (len(med_unseen) - 1) / 13.0) for i in range(14)]
    chosen_unseen = [med_unseen[idx] for idx in step_idx]
    assert len({m["store_id"] for m in chosen_unseen}) == 14

    exp3_ids = [m["store_id"] for m in (med_presets + chosen_unseen)]
    exp3_set = set(exp3_ids)
    for m in v3_stores_meta:
        m["run_exp3_anytime"] = m["store_id"] in exp3_set

    # Map smoke test store_ids explicitly
    smoke_ids: list[str] = []
    for key in SMOKE_KEYS:
        matches = [m["store_id"] for m in v3_stores_meta if m["cohort_group"] == "preset" and m.get("filename") == key]
        assert len(matches) == 1, f"Smoke preset {key} matches={matches}"
        smoke_ids.append(matches[0])

    manifest_v3 = {
        "paper_scope": "Paper v3 - Small-to-Medium Retail Scope (<= 520 m2, non-sectored)",
        "n_total": len(v3_stores_meta),
        "cohort_counts": cohort_counts,
        "tier_counts": tier_counts,
        "smoke_store_ids": smoke_ids,
        "exp3_anytime_ids": exp3_ids,
        "exp3_anytime_details": [
            {
                "store_id": m["store_id"],
                "name": m["name"],
                "cohort_group": m["cohort_group"],
                "area_m2": m["area_m2"],
                "budget_k": m["budget_k"],
            }
            for m in sorted(med_presets + chosen_unseen, key=lambda r: (float(r["area_m2"]), r["store_id"]))
        ],
        "stores": v3_stores_meta,
    }

    (V3_DATA / "dataset_manifest_v3.json").write_text(json.dumps(manifest_v3, indent=2, ensure_ascii=False), encoding="utf-8")
    (V3_DATA / "layouts_v3_200.json").write_text(json.dumps(v3_layout_items, ensure_ascii=False), encoding="utf-8")

    print(
        f"Prepared Paper v3 dataset: N={len(v3_stores_meta)} | Cohorts={cohort_counts} | Tiers={tier_counts} | Exp3={len(exp3_ids)} | Smoke={len(smoke_ids)}"
    )


if __name__ == "__main__":
    main()
