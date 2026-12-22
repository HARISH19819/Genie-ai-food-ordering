"""Order preview, confirmation, placement, tracking, and cancellation schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import AliasChoices, ConfigDict, Field, field_serializer, model_validator

from app.core.constants import DeliveryLocationSource, OrderActorType, OrderStatus, VegType
from app.schemas.common import APIModel, PaginatedMeta, TimestampedResponse


class OrderPreviewRequest(APIModel):
    """Request contract for ``POST /api/orders/preview``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    delivery_address: str | None = Field(default=None, max_length=255)
    delivery_lat: Decimal | None = Field(default=None, ge=Decimal("-90"), le=Decimal("90"))
    delivery_lng: Decimal | None = Field(default=None, ge=Decimal("-180"), le=Decimal("180"))

    @model_validator(mode="after")
    def validate_coord_pair(self) -> "OrderPreviewRequest":
        lat_set = self.delivery_lat is not None
        lng_set = self.delivery_lng is not None
        if lat_set != lng_set:
            raise ValueError("delivery_lat and delivery_lng must be provided together.")
        return self


class OrderPreviewItem(APIModel):
    """Validated line item summary included in an order preview."""

    dish_id: str
    dish_name: str
    veg_type: VegType
    jain_friendly: bool
    allergens: list[str]
    quantity: int = Field(ge=1, le=50)
    unit_price: Decimal = Field(gt=Decimal("0"))
    line_total: Decimal = Field(gt=Decimal("0"))
    prep_minutes: int = Field(gt=0)


class OrderPreviewResponse(APIModel):
    """Response contract for ``POST /api/orders/preview``.

    Returns an unpredictable single-use ``confirmation_id`` bound to the
    authenticated user, cart version, and price snapshot. Any subsequent
    cart mutation invalidates the confirmation server-side.
    """

    confirmation_id: str
    cart_id: uuid.UUID
    cart_version: int = Field(ge=1)
    restaurant_id: str
    restaurant_name: str
    currency: str = "INR"
    items: list[OrderPreviewItem]
    subtotal_amount: Decimal = Field(gt=Decimal("0"))
    delivery_fee: Decimal = Field(ge=Decimal("0"))
    tax_amount: Decimal = Field(ge=Decimal("0"))
    total_amount: Decimal = Field(gt=Decimal("0"))
    eta_minutes: int = Field(gt=0)
    delivery_address: str | None = None
    delivery_lat: Decimal
    delivery_lng: Decimal
    delivery_source: DeliveryLocationSource
    requires_high_value_confirm: bool
    warnings: list[str] = Field(default_factory=list)
    expires_at: datetime

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return value.isoformat()


class PlaceOrderRequest(APIModel):
    """Request contract for ``POST /api/orders``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    confirmation_id: str = Field(
        min_length=16,
        max_length=256,
        validation_alias=AliasChoices("confirmation_id", "confirmation_token"),
    )
    high_value_confirmed: bool = Field(
        default=False,
        description="Must be True when preview total exceeds INR 2,000.",
    )


class CancelOrderRequest(APIModel):
    """Request contract for ``POST /api/orders/{order_id}/cancel``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str | None = Field(default=None, max_length=255)


class OrderItemResponse(APIModel):
    """Immutable dish snapshot inside a placed order."""

    id: uuid.UUID
    dish_id: str
    dish_name_snapshot: str
    veg_type_snapshot: VegType
    jain_friendly_snapshot: bool
    allergens_snapshot: list[str]
    quantity: int = Field(ge=1, le=50)
    unit_price: Decimal = Field(gt=Decimal("0"))
    line_total: Decimal = Field(gt=Decimal("0"))


class OrderStatusEventResponse(APIModel):
    """Single lifecycle transition entry in an order audit trail."""

    id: uuid.UUID
    from_status: OrderStatus | None
    to_status: OrderStatus
    actor_type: OrderActorType
    note: str | None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_dt(self, value: datetime) -> str:
        return value.isoformat()


class OrderResponse(TimestampedResponse):
    """Response contract for ``POST /api/orders``, ``GET /api/orders/{order_id}``, and cancel."""

    id: uuid.UUID
    order_number: str
    user_id: uuid.UUID
    restaurant_id: str
    restaurant_name: str | None = None
    status: OrderStatus
    currency: str = "INR"
    subtotal_amount: Decimal = Field(gt=Decimal("0"))
    delivery_fee: Decimal = Field(ge=Decimal("0"))
    tax_amount: Decimal = Field(ge=Decimal("0"))
    total_amount: Decimal = Field(gt=Decimal("0"))
    eta_minutes: int = Field(gt=0)
    delivery_address: str | None
    delivery_lat: Decimal
    delivery_lng: Decimal
    delivery_source: DeliveryLocationSource
    high_value_confirmed: bool
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    items: list[OrderItemResponse]
    status_events: list[OrderStatusEventResponse]

    @field_serializer("cancelled_at")
    def serialize_cancelled_at(self, value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None


class OrderTrackResponse(APIModel):
    """Response contract for ``GET /api/orders/{order_id}/track``."""

    order_id: uuid.UUID
    order_number: str
    restaurant_id: str
    restaurant_name: str | None = None
    current_status: OrderStatus
    latest_update_at: datetime
    eta_minutes: int = Field(gt=0)
    delivery_address: str | None = None
    delivery_lat: Decimal
    delivery_lng: Decimal
    delivery_source: DeliveryLocationSource
    is_simulated: bool = True
    status_history: list[OrderStatusEventResponse]

    @field_serializer("latest_update_at")
    def serialize_latest_update(self, value: datetime) -> str:
        return value.isoformat()


class OrderListResponse(APIModel):
    """Response contract for ``GET /api/orders``."""

    items: list[OrderResponse]
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    total_pages: int = Field(default=0, ge=0)
    meta: PaginatedMeta
