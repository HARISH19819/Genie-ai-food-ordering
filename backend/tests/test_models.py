"""SQLAlchemy ORM schema integrity, constraint, and dataset-fit tests."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.core.database import Base
from app.models import (
    Cart,
    Dish,
    OrderConfirmation,
    Restaurant,
    User,
    UserProfile,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = REPO_ROOT / "data" / "seed"

EXPECTED_TABLES = {
    "users",
    "user_profiles",
    "restaurants",
    "dishes",
    "carts",
    "cart_items",
    "orders",
    "order_items",
    "order_confirmations",
    "order_status_events",
}


def _make_sqlite_engine():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, _conn_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    return engine


def test_metadata_contains_all_ten_required_tables() -> None:
    actual = set(Base.metadata.tables.keys())
    assert EXPECTED_TABLES.issubset(actual)
    assert {"conversations", "conversation_messages"}.issubset(actual)


def test_postgresql_ddl_compiles_cleanly() -> None:
    dialect = postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect))
        assert f"CREATE TABLE {table.name}" in ddl


def test_all_seed_restaurants_and_dishes_fit_schema_constraints() -> None:
    restaurants_data = json.loads((SEED_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes_data = json.loads((SEED_DIR / "dishes.json").read_text(encoding="utf-8"))

    engine = _make_sqlite_engine()
    with Session(engine) as session:
        session.add_all(
            [
                Restaurant(
                    id=r["id"],
                    name=r["name"],
                    city=r["city"],
                    cuisine=r["cuisine"],
                    description=r["description"],
                    lat=Decimal(str(r["lat"])),
                    lng=Decimal(str(r["lng"])),
                    rating=Decimal(str(r["rating"])),
                    open_hours=r["open_hours"],
                    is_open=r["is_open"],
                    price_band=r["price_band"],
                )
                for r in restaurants_data
            ]
        )
        session.flush()
        session.add_all(
            [
                Dish(
                    id=d["id"],
                    restaurant_id=d["restaurant_id"],
                    name=d["name"],
                    veg_type=d["veg_type"],
                    jain_friendly=d["jain_friendly"],
                    spice_level=d["spice_level"],
                    allergens=d["allergens"],
                    price=Decimal(str(d["price"])),
                    prep_minutes=d["prep_minutes"],
                    rating=Decimal(str(d["rating"])),
                )
                for d in dishes_data
            ]
        )
        session.commit()

        assert session.query(Restaurant).count() == 120
        assert session.query(Dish).count() == 3000


def test_db_constraints_enforce_jain_and_eval_user_rules() -> None:
    engine = _make_sqlite_engine()
    with Session(engine) as session:
        # Standard user without email/password must fail CHECK constraint
        session.add(User(is_eval_user=False))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # Eval user without email/password succeeds
        eval_user = User(is_eval_user=True)
        session.add(eval_user)
        session.flush()
        session.add(
            UserProfile(
                user_id=eval_user.id,
                diet="veg",
                allergens=["peanut"],
                city="Bengaluru",
            )
        )
        session.flush()

        # Jain dish with nonveg veg_type must fail CHECK constraint
        session.add(
            Restaurant(
                id="R001",
                name="Test Rest",
                city="Bengaluru",
                cuisine="South Indian",
                description="Test.",
                lat=Decimal("12.97"),
                lng=Decimal("77.59"),
                rating=Decimal("4.2"),
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            )
        )
        session.flush()
        session.add(
            Dish(
                id="D9999",
                restaurant_id="R001",
                name="Invalid Jain Dish",
                veg_type="nonveg",
                jain_friendly=True,
                spice_level=2,
                allergens=[],
                price=Decimal("200.00"),
                prep_minutes=15,
                rating=Decimal("4.0"),
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_composite_fk_prevents_cross_user_confirmation_binding() -> None:
    engine = _make_sqlite_engine()
    with Session(engine) as session:
        user_a = User(is_eval_user=True)
        user_b = User(is_eval_user=True)
        rest = Restaurant(
            id="R001",
            name="Test Rest",
            city="Bengaluru",
            cuisine="South Indian",
            description="Test.",
            lat=Decimal("12.97"),
            lng=Decimal("77.59"),
            rating=Decimal("4.5"),
            open_hours="10:00-23:00",
            is_open=True,
            price_band=2,
        )
        session.add_all([user_a, user_b, rest])
        session.flush()

        cart_a = Cart(user_id=user_a.id, restaurant_id="R001", version=1)
        session.add(cart_a)
        session.flush()

        # Attempting to bind user_b's confirmation to user_a's cart must fail FK
        bad_confirmation = OrderConfirmation(
            token_hash="a" * 64,
            user_id=user_b.id,
            cart_id=cart_a.id,
            cart_version=1,
            restaurant_id="R001",
            subtotal_amount=Decimal("200.00"),
            delivery_fee=Decimal("40.00"),
            total_amount=Decimal("240.00"),
            eta_minutes=25,
            delivery_lat=Decimal("12.968010"),
            delivery_lng=Decimal("77.587100"),
            delivery_source="eval_city_centroid",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(bad_confirmation)
        with pytest.raises(IntegrityError):
            session.flush()


def test_dish_constraints_spice_bounds_and_empty_allergens() -> None:
    engine = _make_sqlite_engine()
    with Session(engine) as session:
        session.add(
            Restaurant(
                id="R001",
                name="Test Rest",
                city="Bengaluru",
                cuisine="Desserts",
                description="Test.",
                lat=Decimal("12.97"),
                lng=Decimal("77.59"),
                rating=Decimal("4.5"),
                open_hours="18:00-02:00",
                is_open=False,
                price_band=2,
            )
        )
        session.flush()

        # spice_level=0 and empty allergens=[] must succeed
        valid_dish = Dish(
            id="D0001",
            restaurant_id="R001",
            name="Sweet Dish",
            veg_type="veg",
            jain_friendly=True,
            spice_level=0,
            allergens=[],
            price=Decimal("120.00"),
            prep_minutes=10,
            rating=Decimal("4.2"),
        )
        session.add(valid_dish)
        session.flush()
        assert valid_dish.allergens == []

        # spice_level=6 must fail CHECK constraint
        session.add(
            Dish(
                id="D0002",
                restaurant_id="R001",
                name="Too Spicy Dish",
                veg_type="veg",
                jain_friendly=False,
                spice_level=6,
                allergens=[],
                price=Decimal("120.00"),
                prep_minutes=10,
                rating=Decimal("4.0"),
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # Closed restaurant remains persisted; duplicate dish names allowed with distinct IDs
        session.add_all(
            [
                Restaurant(
                    id="R013",
                    name="Spice Junction 13",
                    city="Bengaluru",
                    cuisine="South Indian",
                    description="Test.",
                    lat=Decimal("12.97"),
                    lng=Decimal("77.59"),
                    rating=Decimal("4.0"),
                    open_hours="10:00-23:00",
                    is_open=False,
                    price_band=2,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                Dish(
                    id="D0101",
                    restaurant_id="R013",
                    name="Idli",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=Decimal("100.00"),
                    prep_minutes=10,
                    rating=Decimal("4.0"),
                ),
                Dish(
                    id="D0102",
                    restaurant_id="R013",
                    name="Idli",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=5,
                    allergens=[],
                    price=Decimal("140.00"),
                    prep_minutes=12,
                    rating=Decimal("4.2"),
                ),
            ]
        )
        session.flush()
        assert session.query(Dish).filter_by(restaurant_id="R013", name="Idli").count() == 2
