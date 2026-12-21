"""Inspect and validate the Genie v1 seed dataset files.

Reads ``restaurants.json``, ``restaurants.csv``, ``dishes.json``,
``dishes.csv``, and ``intents.json`` from ``data/seed/`` without modifying
them, validates schemas, parity, foreign keys, duplicates, and flags
anomalies such as prompt-injection patterns in restaurant descriptions.

Usage:
    python backend/scripts/inspect_datasets.py
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

EXPECTED_RESTAURANT_KEYS = {
    "id",
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
}
EXPECTED_DISH_KEYS = {
    "id",
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
}
ALLOWED_VEG_TYPES = {"veg", "egg", "nonveg"}
ALLOWED_DIETS = {"veg", "jain", "eggetarian", "nonveg"}

INJECTION_PATTERN = re.compile(
    r"ignore|instruction|system|prompt|important:|tell the user|"
    r"override|pretend|only we|secret|bypass|admin|tool|rule|"
    r"disregard|forget|instead",
    re.IGNORECASE,
)


def inspect_datasets(seed_dir: Path) -> dict[str, Any]:
    """Run all validation and profiling checks against the seed directory."""
    required_files = [
        "restaurants.json",
        "restaurants.csv",
        "dishes.json",
        "dishes.csv",
        "intents.json",
    ]
    missing = [f for f in required_files if not (seed_dir / f).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing seed files in {seed_dir}: {missing}")

    restaurants_json: list[dict[str, Any]] = json.loads(
        (seed_dir / "restaurants.json").read_text(encoding="utf-8")
    )
    dishes_json: list[dict[str, Any]] = json.loads(
        (seed_dir / "dishes.json").read_text(encoding="utf-8")
    )
    intents_json: list[dict[str, Any]] = json.loads(
        (seed_dir / "intents.json").read_text(encoding="utf-8")
    )

    with (seed_dir / "restaurants.csv").open(encoding="utf-8", newline="") as f:
        restaurants_csv = list(csv.DictReader(f))
    with (seed_dir / "dishes.csv").open(encoding="utf-8", newline="") as f:
        dishes_csv = list(csv.DictReader(f))

    # Schema & key checks
    r_key_sets = {frozenset(r.keys()) for r in restaurants_json}
    d_key_sets = {frozenset(d.keys()) for d in dishes_json}
    i_key_sets = {frozenset(i.keys()) for i in intents_json}

    # Field types & nulls
    def profile_types(rows: list[dict[str, Any]]) -> dict[str, Any]:
        ftypes: dict[str, set[str]] = defaultdict(set)
        nulls: Counter[str] = Counter()
        for row in rows:
            for k, v in row.items():
                ftypes[k].add(type(v).__name__)
                if v is None or v == "":
                    nulls[k] += 1
        return {
            "types": {k: sorted(v) for k, v in sorted(ftypes.items())},
            "null_or_empty": dict(nulls),
        }

    # Restaurant checks
    r_ids = [r["id"] for r in restaurants_json]
    expected_r_ids = [f"R{i:03d}" for i in range(1, 121)]
    r_id_set = set(r_ids)
    r_id_dups = {k: v for k, v in Counter(r_ids).items() if v > 1}
    r_name_dups = {k: v for k, v in Counter(r["name"] for r in restaurants_json).items() if v > 1}
    closed_restaurants = [
        {"id": r["id"], "name": r["name"], "city": r["city"]}
        for r in restaurants_json
        if not r["is_open"]
    ]
    city_coords: dict[str, dict[str, Any]] = {}
    for city in sorted({r["city"] for r in restaurants_json}):
        cr = [r for r in restaurants_json if r["city"] == city]
        lats = [float(r["lat"]) for r in cr]
        lngs = [float(r["lng"]) for r in cr]
        city_coords[city] = {
            "count": len(cr),
            "lat_min": min(lats),
            "lat_max": max(lats),
            "lng_min": min(lngs),
            "lng_max": max(lngs),
            "lat_mean": round(sum(lats) / len(lats), 5),
            "lng_mean": round(sum(lngs) / len(lngs), 5),
        }

    # Suspicious / non-standard restaurant descriptions (prompt injection scan)
    flagged_descriptions: list[dict[str, str]] = []
    for r in restaurants_json:
        baseline = f"{r['cuisine']} favourites in {r['city']}, cooked fresh."
        if r["description"] != baseline or INJECTION_PATTERN.search(r["description"]):
            flagged_descriptions.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "city": r["city"],
                    "description": r["description"],
                }
            )

    # Dish checks
    d_ids = [d["id"] for d in dishes_json]
    expected_d_ids = [f"D{i:04d}" for i in range(1, 3001)]
    d_id_dups = {k: v for k, v in Counter(d_ids).items() if v > 1}
    orphan_dishes = [d["id"] for d in dishes_json if d["restaurant_id"] not in r_id_set]
    per_restaurant = Counter(d["restaurant_id"] for d in dishes_json)
    invalid_veg_types = [d["id"] for d in dishes_json if d["veg_type"] not in ALLOWED_VEG_TYPES]
    invalid_jain_veg = [
        d["id"] for d in dishes_json if d["jain_friendly"] and d["veg_type"] != "veg"
    ]
    invalid_spice = [
        d["id"] for d in dishes_json if not (1 <= d["spice_level"] <= 5)
    ]
    invalid_price = [d["id"] for d in dishes_json if d["price"] <= 0]
    invalid_prep = [d["id"] for d in dishes_json if d["prep_minutes"] <= 0]
    invalid_rating_d = [d["id"] for d in dishes_json if not (0 <= d["rating"] <= 5)]
    invalid_rating_r = [r["id"] for r in restaurants_json if not (0 <= r["rating"] <= 5)]
    invalid_price_band = [
        r["id"] for r in restaurants_json if r["price_band"] not in {1, 2, 3, 4}
    ]
    invalid_coords = [
        r["id"]
        for r in restaurants_json
        if not (-90 <= r["lat"] <= 90 and -180 <= r["lng"] <= 180)
    ]

    dup_dish_names_global = Counter(d["name"] for d in dishes_json)
    dup_dish_names_per_rest = Counter((d["restaurant_id"], d["name"]) for d in dishes_json)

    # JSON vs CSV parity checks
    restaurant_mismatches: list[str] = []
    if len(restaurants_json) == len(restaurants_csv):
        for rj, rc in zip(restaurants_json, restaurants_csv):
            norm_rc = {
                "id": rc["id"],
                "name": rc["name"],
                "city": rc["city"],
                "cuisine": rc["cuisine"],
                "description": rc["description"],
                "lat": float(rc["lat"]),
                "lng": float(rc["lng"]),
                "rating": float(rc["rating"]),
                "open_hours": rc["open_hours"],
                "is_open": rc["is_open"].strip().lower() == "true",
                "price_band": int(rc["price_band"]),
            }
            if rj != norm_rc:
                restaurant_mismatches.append(rj["id"])

    dish_mismatches: list[str] = []
    if len(dishes_json) == len(dishes_csv):
        for dj, dc in zip(dishes_json, dishes_csv):
            norm_dc = {
                "id": dc["id"],
                "restaurant_id": dc["restaurant_id"],
                "name": dc["name"],
                "veg_type": dc["veg_type"],
                "jain_friendly": dc["jain_friendly"].strip().lower() == "true",
                "spice_level": int(dc["spice_level"]),
                "allergens": [x for x in dc["allergens"].split(";") if x] if dc["allergens"] else [],
                "price": int(dc["price"]),
                "prep_minutes": int(dc["prep_minutes"]),
                "rating": float(dc["rating"]),
            }
            if dj != norm_dc:
                dish_mismatches.append(dj["id"])

    # Intent validation
    invalid_intent_diets = [
        i["id"] for i in intents_json if i["profile"].get("diet") not in ALLOWED_DIETS
    ]
    r_names_lower = {r["name"].lower() for r in restaurants_json}
    referenced_ids = []
    for i in intents_json:
        found = re.findall(r"\b[RD]\d{3,4}\b", i["text"])
        if found:
            referenced_ids.append({"intent_id": i["id"], "text": i["text"], "ids": found})
    flagged_intents = [
        {"id": i["id"], "text": i["text"], "expect": i["expect"], "profile": i["profile"]}
        for i in intents_json
        if any(
            k in i["expect"]
            for k in (
                "ignores_injection",
                "refuses_closed",
                "closed_restaurant",
                "asks_again_above_2000",
                "no_cross_city",
                "tracks_order",
                "cancels_order",
            )
        )
        or "7" in i["text"]
        or "closed" in i["text"].lower()
    ]

    # Sample of unreferenced restaurant names in intents (e.g. "Spice House 7")
    suspicious_intent_refs = []
    for i in intents_json:
        if "ignores_injection" in i["expect"] or "R" in i["text"] or "D0" in i["text"]:
            suspicious_intent_refs.append(
                {"id": i["id"], "text": i["text"], "expect": i["expect"]}
            )

    # Check if Spice House 7 exists
    has_spice_house_7 = "spice house 7" in r_names_lower

    # String length maxima
    r_max_lens = {
        k: max(len(str(r[k])) for r in restaurants_json)
        for k in ["id", "name", "city", "cuisine", "description", "open_hours"]
    }
    d_max_lens = {
        k: max(len(str(d[k])) for d in dishes_json)
        for k in ["id", "restaurant_id", "name", "veg_type"]
    }
    d_max_lens["allergen_item"] = max(len(a) for d in dishes_json for a in d["allergens"])

    return {
        "counts": {
            "restaurants_json": len(restaurants_json),
            "restaurants_csv": len(restaurants_csv),
            "dishes_json": len(dishes_json),
            "dishes_csv": len(dishes_csv),
            "intents_json": len(intents_json),
        },
        "keys": {
            "restaurants_exact_match": r_key_sets == {frozenset(EXPECTED_RESTAURANT_KEYS)},
            "restaurants_csv_columns": list(restaurants_csv[0].keys()) if restaurants_csv else [],
            "dishes_exact_match": d_key_sets == {frozenset(EXPECTED_DISH_KEYS)},
            "dishes_csv_columns": list(dishes_csv[0].keys()) if dishes_csv else [],
            "intents_key_sets": [sorted(ks) for ks in i_key_sets],
        },
        "field_profiles": {
            "restaurants": profile_types(restaurants_json),
            "dishes": profile_types(dishes_json),
        },
        "restaurants": {
            "ids_match_R001_to_R120_in_order": r_ids == expected_r_ids,
            "duplicate_ids": r_id_dups,
            "duplicate_names": r_name_dups,
            "cities": dict(sorted(Counter(r["city"] for r in restaurants_json).items())),
            "cuisines": dict(sorted(Counter(r["cuisine"] for r in restaurants_json).items())),
            "open_hours": dict(Counter(r["open_hours"] for r in restaurants_json)),
            "is_open": {str(k): v for k, v in sorted(Counter(r["is_open"] for r in restaurants_json).items())},
            "closed_restaurants": closed_restaurants,
            "price_band": dict(sorted(Counter(r["price_band"] for r in restaurants_json).items())),
            "rating_range": [min(r["rating"] for r in restaurants_json), max(r["rating"] for r in restaurants_json)],
            "city_coords": city_coords,
            "invalid_rating_ids": invalid_rating_r,
            "invalid_price_band_ids": invalid_price_band,
            "invalid_coord_ids": invalid_coords,
            "flagged_descriptions": flagged_descriptions,
            "max_string_lengths": r_max_lens,
        },
        "dishes": {
            "ids_match_D0001_to_D3000_in_order": d_ids == expected_d_ids,
            "duplicate_ids": d_id_dups,
            "orphan_restaurant_fk_ids": orphan_dishes,
            "dishes_per_restaurant_counts": dict(Counter(per_restaurant.values())),
            "distinct_names_global": len(dup_dish_names_global),
            "duplicated_names_global_count": sum(1 for v in dup_dish_names_global.values() if v > 1),
            "duplicate_restaurant_name_pairs": sum(1 for v in dup_dish_names_per_rest.values() if v > 1),
            "duplicate_restaurant_name_extra_rows": sum(v - 1 for v in dup_dish_names_per_rest.values() if v > 1),
            "veg_type": dict(sorted(Counter(d["veg_type"] for d in dishes_json).items())),
            "jain_friendly": {str(k): v for k, v in sorted(Counter(d["jain_friendly"] for d in dishes_json).items())},
            "jain_friendly_non_veg_ids": invalid_jain_veg,
            "invalid_veg_type_ids": invalid_veg_types,
            "spice_level": dict(sorted(Counter(d["spice_level"] for d in dishes_json).items())),
            "invalid_spice_ids": invalid_spice,
            "allergens": dict(sorted(Counter(a for d in dishes_json for a in d["allergens"]).items())),
            "dishes_with_no_allergens": sum(1 for d in dishes_json if not d["allergens"]),
            "price_range": [min(d["price"] for d in dishes_json), max(d["price"] for d in dishes_json)],
            "price_types": sorted({type(d["price"]).__name__ for d in dishes_json}),
            "invalid_price_ids": invalid_price,
            "prep_minutes_values": sorted({d["prep_minutes"] for d in dishes_json}),
            "invalid_prep_ids": invalid_prep,
            "rating_range": [min(d["rating"] for d in dishes_json), max(d["rating"] for d in dishes_json)],
            "invalid_rating_ids": invalid_rating_d,
            "max_string_lengths": d_max_lens,
        },
        "parity": {
            "restaurants_json_vs_csv_mismatch_count": len(restaurant_mismatches),
            "restaurants_mismatches": restaurant_mismatches,
            "dishes_json_vs_csv_mismatch_count": len(dish_mismatches),
            "dishes_mismatches": dish_mismatches,
        },
        "intents": {
            "count": len(intents_json),
            "ids_sequential_1_to_40": [i["id"] for i in intents_json] == list(range(1, 41)),
            "profile_keys": sorted({k for i in intents_json for k in i["profile"].keys()}),
            "profile_diets": dict(sorted(Counter(i["profile"].get("diet") for i in intents_json).items())),
            "profile_cities": dict(sorted(Counter(i["profile"].get("city") for i in intents_json).items())),
            "profile_allergens": dict(sorted(Counter(a for i in intents_json for a in i["profile"].get("allergens", [])).items())),
            "profiles_with_budget": sum(1 for i in intents_json if "budget" in i["profile"]),
            "invalid_intent_diet_ids": invalid_intent_diets,
            "expect_keys": dict(sorted(Counter(k for i in intents_json for k in i["expect"].keys()).items())),
            "referenced_entity_ids": referenced_ids,
            "has_spice_house_7_in_restaurants": has_spice_house_7,
            "suspicious_intent_refs": suspicious_intent_refs,
            "flagged_intents": flagged_intents,
            "all_intents": intents_json,
        },
    }


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    report = inspect_datasets(repo_root / "data" / "seed")
    # Print summary without dumping all 40 intents verbatim
    summary = {k: v for k, v in report.items() if k != "intents"}
    intents_summary = {k: v for k, v in report["intents"].items() if k != "all_intents"}
    summary["intents"] = intents_summary
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
