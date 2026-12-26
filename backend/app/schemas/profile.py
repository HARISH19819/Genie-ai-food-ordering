"""User profile API schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.core.constants import DietType
from app.schemas.common import APIModel, TimestampedResponse, normalize_allergens


class ProfileResponse(TimestampedResponse):
    """Response contract for ``GET /api/profile`` and ``PATCH /api/profile``."""

    id: uuid.UUID
    user_id: uuid.UUID
    diet: DietType
    allergens: list[str]
    city: str
    default_budget: Decimal | None
    address_line: str | None
    delivery_lat: Decimal | None
    delivery_lng: Decimal | None


class ProfileUpdateRequest(APIModel):
    """Request contract for ``PATCH /api/profile``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    diet: DietType | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=2, max_length=64)
    default_budget: Decimal | None = Field(default=None, gt=Decimal("0"))
    address_line: str | None = Field(default=None, max_length=255)
    delivery_lat: Decimal | None = Field(default=None, ge=Decimal("-90"), le=Decimal("90"))
    delivery_lng: Decimal | None = Field(default=None, ge=Decimal("-180"), le=Decimal("180"))

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_allergens(value)

    @model_validator(mode="after")
    def validate_coord_pair(self) -> "ProfileUpdateRequest":
        lat_set = self.delivery_lat is not None
        lng_set = self.delivery_lng is not None
        if lat_set != lng_set:
            raise ValueError("delivery_lat and delivery_lng must be provided together.")
        return self


class OrderMemoryRestaurant(APIModel):
    """Frequently ordered restaurant derived from the user's own order history."""

    restaurant_id: str
    restaurant_name: str
    cuisine: str
    order_count: int = Field(ge=1)


class OrderMemoryDish(APIModel):
    """Frequently ordered dish derived from the user's own order history."""

    dish_id: str
    dish_name: str
    restaurant_id: str
    restaurant_name: str
    total_quantity: int = Field(ge=1)


class OrderMemoryResponse(APIModel):
    """Response contract for ``GET /api/profile/memory`` (G2 preference memory)."""

    total_orders: int = Field(default=0, ge=0)
    favorite_restaurants: list[OrderMemoryRestaurant] = Field(default_factory=list)
    favorite_dishes: list[OrderMemoryDish] = Field(default_factory=list)
    top_cuisines: list[str] = Field(default_factory=list)
    usual_suggestion: str | None = None
