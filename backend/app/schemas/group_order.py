"""Pydantic v2 contracts for shared-link Group Orders (``/api/groups/*``)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import ConfigDict, Field

from app.schemas.cart import CartResponse
from app.schemas.common import APIModel, TimestampedResponse


class CreateGroupOrderRequest(APIModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    restaurant_id: str = Field(min_length=1, max_length=16)
    title: str = Field(default="Group Order", min_length=1, max_length=80)


class AddGroupItemRequest(APIModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=20)
    display_name: str | None = Field(default=None, max_length=80)


class GroupOrderItemResponse(APIModel):
    id: uuid.UUID
    added_by_user_id: uuid.UUID
    added_by_name: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class GroupOrderResponse(TimestampedResponse):
    id: uuid.UUID
    share_code: str
    host_user_id: uuid.UUID
    host_name: str
    restaurant_id: str
    restaurant_name: str
    city: str
    title: str
    status: str
    is_host: bool
    items: list[GroupOrderItemResponse]
    item_count: int
    subtotal_amount: Decimal
    delivery_fee: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    requires_high_value_confirm: bool


class GroupCheckoutSkippedItem(APIModel):
    dish_id: str
    dish_name: str
    added_by_name: str
    reason: str


class GroupCheckoutResponse(APIModel):
    group_status: str
    cart: CartResponse
    added_count: int
    skipped: list[GroupCheckoutSkippedItem]


class ReorderRequest(APIModel):
    model_config = ConfigDict(extra="forbid")

    replace_cart: bool = False


class ReorderSkippedItem(APIModel):
    dish_id: str
    dish_name: str
    reason: str


class ReorderResponse(APIModel):
    cart: CartResponse
    added_count: int
    skipped: list[ReorderSkippedItem]


class WeatherSuggestionResponse(APIModel):
    city: str
    temperature_c: float
    weather_code: int
    condition: str
    suggestion: str
    prompt: str
