"""Deterministic restaurant availability & ordering boundary tests (Phase 7C-7)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import app
from app.models import Dish, Restaurant
from app.services.delivery_service import check_restaurant_availability
from scripts.seed_database import seed_session

IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.parametrize(
    ("dt", "expected_available", "expected_reason"),
    [
        (datetime(2026, 12, 22, 9, 59, 59, tzinfo=IST), False, "outside_open_hours"),
        (datetime(2026, 12, 22, 10, 0, 0, tzinfo=IST), True, None),  # exact open boundary
        (datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST), True, None),  # midday open
        (datetime(2026, 12, 22, 22, 59, 59, tzinfo=IST), True, None),
        (datetime(2026, 12, 22, 23, 0, 0, tzinfo=IST), False, "outside_open_hours"),  # exact close boundary
        (datetime(2026, 12, 22, 23, 30, 0, tzinfo=IST), False, "outside_open_hours"),
    ],
)
def test_standard_hours_boundaries(dt: datetime, expected_available: bool, expected_reason: str | None) -> None:
    res = check_restaurant_availability(is_open=True, open_hours="10:00-23:00", now=dt)
    assert res.is_available is expected_available
    assert res.reason == expected_reason


@pytest.mark.parametrize(
    ("dt", "expected_available", "expected_reason"),
    [
        (datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST), False, "outside_open_hours"),
        (datetime(2026, 12, 22, 17, 59, 59, tzinfo=IST), False, "outside_open_hours"),
        (datetime(2026, 12, 22, 18, 0, 0, tzinfo=IST), True, None),  # exact open boundary
        (datetime(2026, 12, 22, 23, 59, 59, tzinfo=IST), True, None),  # before midnight
        (datetime(2026, 12, 23, 0, 0, 0, tzinfo=IST), True, None),  # exact midnight
        (datetime(2026, 12, 23, 1, 59, 59, tzinfo=IST), True, None),  # after midnight
        (datetime(2026, 12, 23, 2, 0, 0, tzinfo=IST), False, "outside_open_hours"),  # exact close boundary
    ],
)
def test_overnight_hours_boundaries(dt: datetime, expected_available: bool, expected_reason: str | None) -> None:
    res = check_restaurant_availability(is_open=True, open_hours="18:00-02:00", now=dt)
    assert res.is_available is expected_available
    assert res.reason == expected_reason


def test_is_open_false_overrides_open_hours() -> None:
    res = check_restaurant_availability(
        is_open=False,
        open_hours="10:00-23:00",
        now=datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST),
    )
    assert res.is_available is False
    assert res.reason == "restaurant_closed"


def test_ordering_rejected_when_closed_and_succeeds_when_open(
    monkeypatch: pytest.MonkeyPatch,
    set_ist_clock,
) -> None:
    monkeypatch.setattr(get_settings(), "jwt_secret_key", "test-secret-for-deterministic-clock-tests-123456")

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(conn, _rec) -> None:
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        seed_session(db)
        rest = db.execute(
            select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.open_hours == "10:00-23:00")
        ).scalars().first()
        assert rest is not None
        dish = db.execute(
            select(Dish).where(Dish.restaurant_id == rest.id, Dish.veg_type == "veg")
        ).scalars().first()
        assert dish is not None
        dish_id = dish.id

    def _override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            tok = client.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            # 1. Before opening (09:15 AM IST): add_to_cart rejected cleanly
            set_ist_clock(datetime(2026, 12, 22, 9, 15, 0, tzinfo=IST))
            closed_add = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 1}, headers=headers)
            assert closed_add.status_code == 409
            assert closed_add.json()["code"] == "restaurant_unavailable"
            assert closed_add.json()["details"]["reason"] == "outside_open_hours"

            # 2. During open hours (12:00 PM IST): add -> preview succeeds
            set_ist_clock(datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST))
            open_add = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 1}, headers=headers)
            assert open_add.status_code == 200
            prev = client.post("/api/orders/preview", json={}, headers=headers)
            assert prev.status_code == 200
            conf_id = prev.json()["confirmation_id"]
            hv = bool(prev.json().get("requires_high_value_confirm", False))

            # 3. Restaurant closes before place_order (23:10 IST): place_order rejected
            set_ist_clock(datetime(2026, 12, 22, 23, 10, 0, tzinfo=IST))
            closed_place = client.post(
                "/api/orders",
                json={"confirmation_id": conf_id, "high_value_confirmed": hv},
                headers=headers,
            )
            assert closed_place.status_code == 409
            assert closed_place.json()["code"] == "restaurant_unavailable"

            # 4. Back inside open hours (12:00 PM IST): place_order succeeds
            set_ist_clock(datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST))
            placed = client.post(
                "/api/orders",
                json={"confirmation_id": conf_id, "high_value_confirmed": hv},
                headers=headers,
            )
            assert placed.status_code == 201
            assert placed.json()["status"] == "PLACED"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
