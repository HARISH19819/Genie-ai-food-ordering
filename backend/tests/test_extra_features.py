"""Tests for group orders, reorder re-validation, and weather suggestions."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.core.exceptions import DomainValidationError, ForbiddenError
from app.models import Dish, Restaurant, User, UserProfile
from app.schemas.group_order import AddGroupItemRequest, CreateGroupOrderRequest
from app.services import delivery_service
from app.services.group_order_service import GroupOrderService
from app.services.weather_service import _describe_weather

IST = ZoneInfo("Asia/Kolkata")


def _make_group_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        delivery_service,
        "get_current_ist_time",
        lambda: datetime(2026, 12, 26, 12, 30, 0, tzinfo=IST),
    )
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    rest = Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="Test",
        lat=Decimal("12.9716"),
        lng=Decimal("77.5946"),
        rating=Decimal("4.7"),
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    d_veg = Dish(
        id="D0001",
        restaurant_id="R001",
        name="Idli Sambar",
        veg_type="veg",
        jain_friendly=True,
        spice_level=2,
        allergens=[],
        price=Decimal("300.00"),
        prep_minutes=15,
        rating=Decimal("4.5"),
    )
    d_nv = Dish(
        id="D0002",
        restaurant_id="R001",
        name="Chicken Curry",
        veg_type="nonveg",
        jain_friendly=False,
        spice_level=3,
        allergens=["peanut"],
        price=Decimal("400.00"),
        prep_minutes=20,
        rating=Decimal("4.3"),
    )
    host = User(is_eval_user=True, is_active=True, full_name="Host")
    host.profile = UserProfile(city="Bengaluru", diet="nonveg", allergens=[])
    friend = User(is_eval_user=True, is_active=True, full_name="Friend")
    friend.profile = UserProfile(city="Bengaluru", diet="veg", allergens=["peanut"])
    db.add_all([rest, d_veg, d_nv, host, friend])
    db.commit()
    db.refresh(host)
    db.refresh(friend)
    return engine, db, host, friend


def test_group_order_enforces_participant_diet_and_host_only_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, db, host, friend = _make_group_env(monkeypatch)
    try:
        svc = GroupOrderService(db)
        g = svc.create_group(
            user=host,
            payload=CreateGroupOrderRequest(restaurant_id="R001", title="Team Lunch"),
        )
        assert g.share_code.startswith("GRP-")
        assert g.is_host is True

        # Friend (veg + peanut allergy) CANNOT add nonveg+peanut dish.
        with pytest.raises(DomainValidationError):
            svc.add_item(
                user=friend,
                code=g.share_code,
                payload=AddGroupItemRequest(dish_id="D0002", quantity=1),
            )

        # Friend CAN add Jain/veg dish.
        g = svc.add_item(
            user=friend,
            code=g.share_code,
            payload=AddGroupItemRequest(dish_id="D0001", quantity=3),
        )
        # Host adds 4x D0002 -> combined subtotal = 900 + 1600 = 2500 (> 2000!).
        g = svc.add_item(
            user=host,
            code=g.share_code,
            payload=AddGroupItemRequest(dish_id="D0002", quantity=4),
        )
        assert g.subtotal_amount == Decimal("2500.00")
        assert g.requires_high_value_confirm is True

        # Friend CANNOT trigger host checkout.
        with pytest.raises(ForbiddenError):
            svc.load_into_host_cart(user=friend, code=g.share_code)

        # Host loads combined group into cart cleanly.
        checkout = svc.load_into_host_cart(user=host, code=g.share_code)
        assert checkout.added_count == 7
        assert checkout.group_status == "LOADED_TO_CART"
        assert checkout.cart.item_count == 7

        # After loading to cart, edits/removals must be rejected cleanly.
        from app.core.exceptions import ConflictError
        with pytest.raises(ConflictError) as edit_exc:
            svc.remove_item(user=host, code=g.share_code, item_id=g.items[0].id)
        assert edit_exc.value.code == "group_order_closed"
    finally:
        db.close()
        engine.dispose()


def test_weather_mood_mapping() -> None:
    cond_r, _, _ = _describe_weather(24.0, 61)
    assert cond_r == "Rainy"
    cond_h, _, _ = _describe_weather(35.0, 0)
    assert cond_h == "Hot"
    cond_c, _, _ = _describe_weather(16.0, 1)
    assert cond_c == "Cool"
    cond_p, _, _ = _describe_weather(26.0, 0)
    assert cond_p == "Pleasant"
