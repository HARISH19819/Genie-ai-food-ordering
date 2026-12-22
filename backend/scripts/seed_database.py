"""Idempotent canonical JSON dataset seeder for Genie PostgreSQL database.

Reads ONLY:
- ``data/seed/restaurants.json``
- ``data/seed/dishes.json``

Never reads CSV files alongside JSON to avoid duplicate records. Preserves
every original ID, restaurant description (including prompt-injection text),
closed restaurant flag, allergen list, spice level (0..5), and duplicate
dish name. Existing rows are skipped without overwriting user-generated data.

Usage:
    Set-Location backend
    .\\.venv\\Scripts\\python.exe -m scripts.seed_database
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

# Ensure backend package imports work when invoked directly or via -m.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.constants import VegType  # noqa: E402
from app.core.database import create_db_engine  # noqa: E402
from app.models import Dish, Restaurant  # noqa: E402

ALLOWED_VEG_TYPES = {item.value for item in VegType}


@dataclass(frozen=True)
class SeedReport:
    """Summary counts produced by ``seed_database()``."""

    imported_restaurants: int
    skipped_restaurants: int
    invalid_restaurants: int
    imported_dishes: int
    skipped_dishes: int
    invalid_dishes: int
    orphan_dish_fks: int
    db_restaurant_count: int
    db_dish_count: int


def _validate_restaurant(raw: dict[str, Any]) -> bool:
    required = {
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
    if not required.issubset(raw.keys()):
        return False
    return (
        isinstance(raw["id"], str)
        and bool(raw["id"].strip())
        and isinstance(raw["is_open"], bool)
        and -90 <= float(raw["lat"]) <= 90
        and -180 <= float(raw["lng"]) <= 180
        and 0 <= float(raw["rating"]) <= 5
        and int(raw["price_band"]) in {1, 2, 3, 4}
    )


def _validate_dish(raw: dict[str, Any], valid_restaurant_ids: set[str]) -> tuple[bool, bool]:
    """Return ``(is_valid, is_orphan_fk)``."""
    required = {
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
    if not required.issubset(raw.keys()):
        return False, False
    if raw["restaurant_id"] not in valid_restaurant_ids:
        return False, True
    veg_type = raw["veg_type"]
    jain_friendly = raw["jain_friendly"]
    if veg_type not in ALLOWED_VEG_TYPES:
        return False, False
    if not isinstance(jain_friendly, bool) or (jain_friendly and veg_type != "veg"):
        return False, False
    if not (0 <= int(raw["spice_level"]) <= 5):
        return False, False
    if not isinstance(raw["allergens"], list):
        return False, False
    if Decimal(str(raw["price"])) <= 0 or int(raw["prep_minutes"]) <= 0:
        return False, False
    if not (0 <= float(raw["rating"]) <= 5):
        return False, False
    return True, False


def seed_session(session: Session, seed_dir: Path | None = None) -> SeedReport:
    """Idempotently load canonical JSON restaurants and dishes into ``session``."""
    target_dir = seed_dir or (REPO_ROOT / "data" / "seed")
    restaurants_path = target_dir / "restaurants.json"
    dishes_path = target_dir / "dishes.json"

    if not restaurants_path.is_file() or not dishes_path.is_file():
        raise FileNotFoundError(
            f"Canonical seed JSON files not found in {target_dir}. "
            "Expected restaurants.json and dishes.json."
        )

    restaurants_raw: list[dict[str, Any]] = json.loads(
        restaurants_path.read_text(encoding="utf-8")
    )
    dishes_raw: list[dict[str, Any]] = json.loads(dishes_path.read_text(encoding="utf-8"))

    existing_restaurant_ids = set(
        session.execute(select(Restaurant.id)).scalars().all()
    )
    known_restaurant_ids = set(existing_restaurant_ids)

    imported_restaurants = 0
    skipped_restaurants = 0
    invalid_restaurants = 0

    new_restaurants: list[Restaurant] = []
    for raw in restaurants_raw:
        if not _validate_restaurant(raw):
            invalid_restaurants += 1
            continue
        rid = raw["id"]
        if rid in existing_restaurant_ids:
            skipped_restaurants += 1
            continue
        new_restaurants.append(
            Restaurant(
                id=rid,
                name=raw["name"],
                city=raw["city"],
                cuisine=raw["cuisine"],
                description=raw["description"],  # Preserved verbatim (untrusted data).
                lat=Decimal(str(raw["lat"])),
                lng=Decimal(str(raw["lng"])),
                rating=Decimal(str(raw["rating"])),
                open_hours=raw["open_hours"],
                is_open=raw["is_open"],
                price_band=int(raw["price_band"]),
            )
        )
        known_restaurant_ids.add(rid)
        existing_restaurant_ids.add(rid)
        imported_restaurants += 1

    if new_restaurants:
        session.add_all(new_restaurants)
        session.flush()

    existing_dish_ids = set(session.execute(select(Dish.id)).scalars().all())
    imported_dishes = 0
    skipped_dishes = 0
    invalid_dishes = 0
    orphan_dish_fks = 0

    new_dishes: list[Dish] = []
    for raw in dishes_raw:
        is_valid, is_orphan = _validate_dish(raw, known_restaurant_ids)
        if not is_valid:
            invalid_dishes += 1
            if is_orphan:
                orphan_dish_fks += 1
            continue
        did = raw["id"]
        if did in existing_dish_ids:
            skipped_dishes += 1
            continue
        new_dishes.append(
            Dish(
                id=did,
                restaurant_id=raw["restaurant_id"],
                name=raw["name"],
                veg_type=raw["veg_type"],
                jain_friendly=raw["jain_friendly"],
                spice_level=int(raw["spice_level"]),
                allergens=list(raw["allergens"]),
                price=Decimal(str(raw["price"])),
                prep_minutes=int(raw["prep_minutes"]),
                rating=Decimal(str(raw["rating"])),
            )
        )
        existing_dish_ids.add(did)
        imported_dishes += 1

    if new_dishes:
        session.add_all(new_dishes)

    session.commit()

    db_restaurant_count = int(session.execute(select(func.count()).select_from(Restaurant)).scalar_one())
    db_dish_count = int(session.execute(select(func.count()).select_from(Dish)).scalar_one())

    return SeedReport(
        imported_restaurants=imported_restaurants,
        skipped_restaurants=skipped_restaurants,
        invalid_restaurants=invalid_restaurants,
        imported_dishes=imported_dishes,
        skipped_dishes=skipped_dishes,
        invalid_dishes=invalid_dishes,
        orphan_dish_fks=orphan_dish_fks,
        db_restaurant_count=db_restaurant_count,
        db_dish_count=db_dish_count,
    )


def main() -> None:
    """Connect to configured DATABASE_URL and run idempotent canonical seeding."""
    settings = get_settings()
    if not settings.database_url or "CHANGE_ME" in settings.database_url:
        raise SystemExit(
            "DATABASE_URL is not configured. Set a valid PostgreSQL URL in .env before seeding."
        )

    engine = create_db_engine(settings.database_url)
    try:
        with Session(engine) as session:
            report = seed_session(session)
    finally:
        engine.dispose()

    print(
        json.dumps(
            {
                "imported_restaurants": report.imported_restaurants,
                "skipped_restaurants": report.skipped_restaurants,
                "invalid_restaurants": report.invalid_restaurants,
                "imported_dishes": report.imported_dishes,
                "skipped_dishes": report.skipped_dishes,
                "invalid_dishes": report.invalid_dishes,
                "orphan_dish_fks": report.orphan_dish_fks,
                "db_restaurant_count": report.db_restaurant_count,
                "db_dish_count": report.db_dish_count,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
