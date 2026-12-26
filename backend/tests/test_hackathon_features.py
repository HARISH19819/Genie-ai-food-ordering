"""Tests for hackathon G2 preference memory and Hinglish intent parsing."""

from __future__ import annotations

from decimal import Decimal
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.gemini_client import _translate_genai_error, is_retryable_gemini_error
from app.agent.intent_parser import (
    is_explicit_confirmation,
    is_explicit_decline,
)
import httpx
from app.core.database import Base
from app.models import Dish, Order, OrderItem, Restaurant, User, UserProfile
from app.services.memory_service import (
    compute_order_memory,
    format_memory_prompt_summary,
)


def test_hinglish_confirmation_and_decline_safety() -> None:
    assert is_explicit_confirmation("haan") is True
    assert is_explicit_confirmation("haanji") is True
    assert is_explicit_confirmation("order kar do") is True
    assert is_explicit_confirmation("pack kar do") is True
    assert is_explicit_decline("nahi ruko") is True
    assert is_explicit_decline("mat karo cancel") is True
    # Decline ALWAYS wins over affirmative words.
    assert is_explicit_confirmation("haan nahi abhi ruko") is False
    assert is_explicit_confirmation("yes but badal do") is False
    # Devanagari Hindi voice transcripts
    assert is_explicit_confirmation("हाँ") is True
    assert is_explicit_confirmation("ऑर्डर कर दो") is True
    assert is_explicit_decline("नहीं रुको") is True
    assert is_explicit_confirmation("हाँ नहीं रुको") is False


def test_order_memory_is_user_isolated_and_ignores_cancelled() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    try:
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
        dish = Dish(
            id="D0001",
            restaurant_id="R001",
            name="Medu Vada",
            veg_type="veg",
            jain_friendly=True,
            spice_level=2,
            allergens=[],
            price=Decimal("200.00"),
            prep_minutes=15,
            rating=Decimal("4.5"),
        )
        u1 = User(is_eval_user=True, is_active=True)
        u1.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
        u2 = User(is_eval_user=True, is_active=True)
        u2.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
        db.add_all([rest, dish, u1, u2])
        db.commit()

        # User 1 has 1 delivered order + 1 cancelled order; User 2 has 0.
        o_del = Order(
            order_number=f"GEN-MEM-{uuid.uuid4().hex[:6]}",
            user_id=u1.id,
            restaurant_id="R001",
            status="DELIVERED",
            subtotal_amount=Decimal("200.00"),
            delivery_fee=Decimal("40.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("250.00"),
            eta_minutes=30,
            delivery_lat=Decimal("12.9716"),
            delivery_lng=Decimal("77.5946"),
            delivery_source="eval_city_centroid",
        )
        o_del.items.append(
            OrderItem(
                dish_id="D0001",
                dish_name_snapshot="Medu Vada",
                veg_type_snapshot="veg",
                jain_friendly_snapshot=True,
                allergens_snapshot=[],
                quantity=2,
                unit_price=Decimal("200.00"),
                line_total=Decimal("400.00"),
            )
        )
        o_can = Order(
            order_number=f"GEN-MEM-{uuid.uuid4().hex[:6]}",
            user_id=u1.id,
            restaurant_id="R001",
            status="CANCELLED",
            subtotal_amount=Decimal("200.00"),
            delivery_fee=Decimal("40.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("250.00"),
            eta_minutes=30,
            delivery_lat=Decimal("12.9716"),
            delivery_lng=Decimal("77.5946"),
            delivery_source="eval_city_centroid",
        )
        db.add_all([o_del, o_can])
        db.commit()

        m1 = compute_order_memory(db, user_id=u1.id)
        assert m1.total_orders == 1
        assert m1.favorite_restaurants[0].restaurant_name == "Chaat Hub 1"
        assert m1.favorite_dishes[0].dish_name == "Medu Vada"
        assert m1.favorite_dishes[0].total_quantity == 2
        assert m1.usual_suggestion is not None and "Medu Vada" in m1.usual_suggestion

        summary = format_memory_prompt_summary(db, user_id=u1.id)
        assert summary is not None and "Chaat Hub 1" in summary

        # Strict isolation: User 2 sees zero memory.
        m2 = compute_order_memory(db, user_id=u2.id)
        assert m2.total_orders == 0
        assert m2.usual_suggestion is None
    finally:
        db.close()
        engine.dispose()


def test_httpx_transient_errors_map_to_retryable_gemini_codes() -> None:
    timeout_err = _translate_genai_error(httpx.ReadTimeout("timed out"))
    assert timeout_err.code == "gemini_timeout"
    assert is_retryable_gemini_error(timeout_err) is True

    conn_err = _translate_genai_error(httpx.ReadError("reset"))
    assert conn_err.code == "gemini_overloaded"
    assert is_retryable_gemini_error(conn_err) is True
