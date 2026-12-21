"""Pydantic API schema contract and domain constant tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.constants import (
    ALLOWED_ORDER_TRANSITIONS,
    DIET_ALLOWED_VEG_TYPES,
    MCP_TOOL_NAMES,
    DietType,
    OrderStatus,
    VegType,
)
from app.schemas import (
    AddCartItemRequest,
    DishResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    OrderPreviewRequest,
    ProfileUpdateRequest,
    SignupRequest,
)


def test_eval_token_exact_contract_without_address() -> None:
    req = EvalTokenRequest(
        diet="veg",
        allergens=["Peanut", "  dairy ", "peanut"],
        city="Bengaluru",
        budget=500,
    )
    assert req.diet == DietType.VEG
    assert req.allergens == ["dairy", "peanut"]
    assert req.city == "Bengaluru"
    assert req.budget == Decimal("500")

    resp = EvalTokenResponse(token="abc.def.ghi")
    assert resp.model_dump() == {"token": "abc.def.ghi"}


def test_eval_token_accepts_all_required_diets_and_optional_budget() -> None:
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        req = EvalTokenRequest(diet=diet, allergens=[], city="Mumbai")
        assert req.diet.value == diet
        assert req.budget is None


def test_eval_token_rejects_invalid_diet_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        EvalTokenRequest(diet="vegan", allergens=[], city="Pune")

    with pytest.raises(ValidationError):
        EvalTokenRequest(diet="veg", allergens=[], city="Pune", address="123 Main St")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        EvalTokenRequest(diet="veg", allergens=[], city="Pune", budget=0)


def test_profile_update_requires_lat_lng_pair() -> None:
    with pytest.raises(ValidationError, match="together"):
        ProfileUpdateRequest(delivery_lat=Decimal("12.97"))

    valid = ProfileUpdateRequest(
        delivery_lat=Decimal("12.97"),
        delivery_lng=Decimal("77.59"),
    )
    assert valid.delivery_lat == Decimal("12.97")


def test_signup_normalizes_email_and_allergens() -> None:
    req = SignupRequest(
        email="  User@Example.COM ",
        password="strong-password-123",
        diet="jain",
        allergens=["Soy", "soy"],
        city="Delhi",
    )
    assert req.email == "user@example.com"
    assert req.allergens == ["soy"]


def test_dish_schema_accepts_spice_level_zero() -> None:
    dish = DishResponse(
        id="D0010",
        restaurant_id="R001",
        name="Gulab Jamun",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=["dairy"],
        price=Decimal("150.00"),
        prep_minutes=10,
        rating=Decimal("4.5"),
    )
    assert dish.spice_level == 0


def test_cart_quantity_bounds() -> None:
    with pytest.raises(ValidationError):
        AddCartItemRequest(dish_id="D0001", quantity=0)
    with pytest.raises(ValidationError):
        AddCartItemRequest(dish_id="D0001", quantity=51)


def test_order_preview_requires_lat_lng_pair() -> None:
    with pytest.raises(ValidationError, match="together"):
        OrderPreviewRequest(delivery_lat=Decimal("12.97"))

    valid = OrderPreviewRequest(
        delivery_lat=Decimal("12.97"),
        delivery_lng=Decimal("77.59"),
    )
    assert valid.delivery_lng == Decimal("77.59")
    assert OrderPreviewRequest().delivery_lat is None


def test_domain_constants_match_spec() -> None:
    assert DIET_ALLOWED_VEG_TYPES[DietType.VEG] == frozenset({VegType.VEG})
    assert DIET_ALLOWED_VEG_TYPES[DietType.JAIN] == frozenset({VegType.VEG})
    assert DIET_ALLOWED_VEG_TYPES[DietType.EGGETARIAN] == frozenset({VegType.VEG, VegType.EGG})
    assert DIET_ALLOWED_VEG_TYPES[DietType.NONVEG] == frozenset(
        {VegType.VEG, VegType.EGG, VegType.NONVEG}
    )

    assert OrderStatus.ACCEPTED in ALLOWED_ORDER_TRANSITIONS[OrderStatus.PLACED]
    assert OrderStatus.PREPARING in ALLOWED_ORDER_TRANSITIONS[OrderStatus.ACCEPTED]
    assert OrderStatus.OUT_FOR_DELIVERY in ALLOWED_ORDER_TRANSITIONS[OrderStatus.PREPARING]
    assert OrderStatus.DELIVERED in ALLOWED_ORDER_TRANSITIONS[OrderStatus.OUT_FOR_DELIVERY]
    assert ALLOWED_ORDER_TRANSITIONS[OrderStatus.DELIVERED] == frozenset()

    assert MCP_TOOL_NAMES == (
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    )
