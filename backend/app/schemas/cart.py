"""Shopping cart API request and response schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import ConfigDict, Field

from app.core.constants import VegType
from app.schemas.common import APIModel


class AddCartItemRequest(APIModel):
    """Request contract for ``POST /api/cart/items``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    dish_id: str = Field(min_length=2, max_length=16, description="Canonical dish ID (e.g., D0001).")
    quantity: int = Field(default=1, ge=1, le=50)


class UpdateCartItemRequest(APIModel):
    """Request contract for ``PATCH /api/cart/items/{item_id}``."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=1, le=50)


class CartItemResponse(APIModel):
    """Cart line item enriched with current database dish metadata."""

    id: uuid.UUID
    dish_id: str
    dish_name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    quantity: int = Field(ge=1, le=50)
    unit_price: Decimal = Field(gt=Decimal("0"))
    line_total: Decimal = Field(gt=Decimal("0"))
    prep_minutes: int = Field(gt=0)


class CartResponse(APIModel):
    """Response contract for cart read/write endpoints."""

    id: uuid.UUID
    user_id: uuid.UUID
    restaurant_id: str | None
    restaurant_name: str | None = None
    restaurant_is_available: bool | None = None
    version: int = Field(ge=1)
    currency: str = "INR"
    items: list[CartItemResponse]
    subtotal_amount: Decimal = Field(ge=Decimal("0"))
    delivery_fee: Decimal = Field(ge=Decimal("0"))
    tax_amount: Decimal = Field(ge=Decimal("0"))
    estimated_total: Decimal = Field(ge=Decimal("0"))
    item_count: int = Field(ge=0)
