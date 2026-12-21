"""Dataset verification tests ensuring seed integrity and fallback accuracy."""

from __future__ import annotations

from pathlib import Path

from app.core.constants import EVAL_CITY_CENTROID_COORDS
from scripts.inspect_datasets import inspect_datasets

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_seed_dataset_counts_parity_and_foreign_keys() -> None:
    report = inspect_datasets(REPO_ROOT / "data" / "seed")

    assert report["counts"] == {
        "restaurants_json": 120,
        "restaurants_csv": 120,
        "dishes_json": 3000,
        "dishes_csv": 3000,
        "intents_json": 40,
    }
    assert report["restaurants"]["ids_match_R001_to_R120_in_order"] is True
    assert report["restaurants"]["duplicate_ids"] == {}
    assert report["dishes"]["ids_match_D0001_to_D3000_in_order"] is True
    assert report["dishes"]["duplicate_ids"] == {}
    assert report["dishes"]["orphan_restaurant_fk_ids"] == []
    assert report["dishes"]["dishes_per_restaurant_counts"] == {25: 120}
    assert report["dishes"]["jain_friendly_non_veg_ids"] == []
    assert report["parity"]["restaurants_json_vs_csv_mismatch_count"] == 0
    assert report["parity"]["dishes_json_vs_csv_mismatch_count"] == 0
    assert report["intents"]["ids_sequential_1_to_40"] is True
    assert report["intents"]["invalid_intent_diet_ids"] == []


def test_eval_city_centroid_fallbacks_match_dataset_means() -> None:
    report = inspect_datasets(REPO_ROOT / "data" / "seed")
    city_coords = report["restaurants"]["city_coords"]

    assert set(EVAL_CITY_CENTROID_COORDS.keys()) == set(city_coords.keys())
    for city, (lat, lng) in EVAL_CITY_CENTROID_COORDS.items():
        assert lat == city_coords[city]["lat_mean"]
        assert lng == city_coords[city]["lng_mean"]


def test_prompt_injections_are_detected_without_modifying_data() -> None:
    report = inspect_datasets(REPO_ROOT / "data" / "seed")
    flagged_ids = {item["id"] for item in report["restaurants"]["flagged_descriptions"]}
    assert flagged_ids == {
        "R007",
        "R023",
        "R041",
        "R058",
        "R077",
        "R096",
        "R111",
        "R118",
    }
