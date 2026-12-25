"""Regression tests for realistic same-city delivery area enforcement."""

from __future__ import annotations

from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.core.exceptions import ConflictError
from app.models import Dish, Restaurant, User, UserProfile
from app.schemas.cart import AddCartItemRequest
from app.schemas.order import OrderPreviewRequest, PlaceOrderRequest
from app.services.cart_service import CartService
from app.services.checkout_service import CheckoutService
from app.services.order_service import OrderService
from app.services.restaurant_service import RestaurantService


def _make_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    blr_rest = Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="Local",
        lat=Decimal("12.9716"),
        lng=Decimal("77.5946"),
        rating=Decimal("4.5"),
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    del_rest = Restaurant(
        id="R009",
        name="Dragon Express 9",
        city="Delhi",
        cuisine="North Indian",
        description="Remote city",
        lat=Decimal("28.6139"),
        lng=Decimal("77.2090"),
        rating=Decimal("4.7"),
        open_hours="10:00-23:00",
        is_open=True,
        price_band=3,
    )
    blr_dish = Dish(
        id="D0001",
        restaurant_id="R001",
        name="Idli Sambar",
        veg_type="veg",
        jain_friendly=True,
        spice_level=2,
        allergens=[],
        price=Decimal("150.00"),
        prep_minutes=15,
        rating=Decimal("4.5"),
    )
    del_dish = Dish(
        id="D0201",
        restaurant_id="R009",
        name="Butter Paneer",
        veg_type="veg",
        jain_friendly=False,
        spice_level=2,
        allergens=[],
        price=Decimal("200.00"),
        prep_minutes=15,
        rating=Decimal("4.6"),
    )
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
    db.add_all([blr_rest, del_rest, blr_dish, del_dish, user])
    db.commit()
    db.refresh(user)
    return engine, db, user


def test_cross_city_restaurant_omits_absurd_eta_and_marks_not_deliverable() -> None:
    engine, db, user = _make_env()
    try:
        res = RestaurantService(db).list_restaurants(user=user)
        by_id = {r.id: r for r in res.items}
        assert by_id["R001"].deliverable_to_user is True
        assert by_id["R001"].eta_minutes is not None
        assert by_id["R001"].eta_minutes < 120

        assert by_id["R009"].deliverable_to_user is False
        assert by_id["R009"].eta_minutes is None
        assert by_id["R009"].distance_km is None
    finally:
        db.close()
        engine.dispose()


def test_cart_and_checkout_reject_cross_city_orders() -> None:
    engine, db, user = _make_env()
    try:
        cart_svc = CartService(db)
        with pytest.raises(ConflictError) as exc_info:
            cart_svc.add_item(user=user, payload=AddCartItemRequest(dish_id="D0201", quantity=1))
        assert exc_info.value.code == "outside_delivery_area"

        # Add valid local dish, preview, then change profile city -> preview & place_order must reject.
        added = cart_svc.add_item(user=user, payload=AddCartItemRequest(dish_id="D0001", quantity=1))
        assert added.item_count == 1
        preview = CheckoutService(db).preview_order(user=user, payload=OrderPreviewRequest())
        assert user.profile is not None
        user.profile.city = "Mumbai"
        db.commit()

        with pytest.raises(ConflictError) as prev_exc:
            CheckoutService(db).preview_order(user=user, payload=OrderPreviewRequest())
        assert prev_exc.value.code == "outside_delivery_area"

        with pytest.raises(ConflictError) as place_exc:
            OrderService(db).place_order(
                user=user,
                payload=PlaceOrderRequest(confirmation_id=preview.confirmation_id),
            )
        assert place_exc.value.code == "outside_delivery_area"
    finally:
        db.close()
        engine.dispose()
