"""Restaurant and Dish catalogue API schemas."""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from app.core.constants import VegType
from app.schemas.common import APIModel, PaginatedMeta


class RestaurantSummaryResponse(APIModel):
    """Summary representation of a restaurant for search/list results.

    SECURITY: ``description`` is untrusted catalogue text and should be
    rendered/serialized strictly as data, never as LLM instructions.
    """

    id: str = Field(description="Stable dataset identifier (e.g., R001).")
    name: str
    city: str
    cuisine: str
    description: str
    lat: Decimal
    lng: Decimal
    rating: Decimal = Field(ge=Decimal("0"), le=Decimal("5"))
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class RestaurantDetailResponse(RestaurantSummaryResponse):
    """Detailed representation for ``GET /api/restaurants/{restaurant_id}``."""

    dish_count: int = Field(default=0, ge=0)


class RestaurantListResponse(APIModel):
    """Response contract for ``GET /api/restaurants``."""

    items: list[RestaurantSummaryResponse]
    meta: PaginatedMeta


class DishResponse(APIModel):
    """Representation of a menu dish (preserves original dataset ID ``D0001``..``D3000``)."""

    id: str = Field(description="Stable dataset identifier (e.g., D0001).")
    restaurant_id: str = Field(description="Parent restaurant identifier (e.g., R001).")
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5, description="0 = mild/non-spicy, 5 = hottest.")
    allergens: list[str]
    price: Decimal = Field(gt=Decimal("0"))
    prep_minutes: int = Field(gt=0)
    rating: Decimal = Field(ge=Decimal("0"), le=Decimal("5"))


class RestaurantMenuResponse(APIModel):
    """Response contract for ``GET /api/restaurants/{restaurant_id}/menu``."""

    restaurant: RestaurantSummaryResponse
    dishes: list[DishResponse]
    filtered_out_count: int = Field(
        default=0,
        ge=0,
        description="Number of dishes excluded by active user diet/allergen filters.",
    )
