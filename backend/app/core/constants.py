"""Canonical domain enumerations and constants for Genie.

All diet, allergen, status transition, and evaluation fallback rules are
defined here as a single source of truth shared across ORM models, Pydantic
schemas, and future commerce services / MCP tools.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Final


class DietType(StrEnum):
    """Supported user dietary preferences."""

    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    """Dish dietary classification from the canonical dataset."""

    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class OrderStatus(StrEnum):
    """Order lifecycle states.

    Standard progression:
        PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    Cancellation is permitted before preparation begins (PLACED, ACCEPTED).
    """

    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class ConfirmationStatus(StrEnum):
    """Lifecycle states for an order preview confirmation record."""

    PENDING = "PENDING"
    CONSUMED = "CONSUMED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


class DeliveryLocationSource(StrEnum):
    """Provenance of delivery coordinates used for ETA calculation."""

    USER_ADDRESS = "user_address"
    EVAL_CITY_CENTROID = "eval_city_centroid"


class OrderActorType(StrEnum):
    """Actor responsible for an order status event."""

    USER = "user"
    SYSTEM = "system"
    RESTAURANT = "restaurant"
    EVAL_HARNESS = "eval_harness"


# Canonical diet -> allowed dish veg_type mapping.
# Note: DietType.JAIN additionally requires dish.jain_friendly == True.
DIET_ALLOWED_VEG_TYPES: Final[dict[DietType, frozenset[VegType]]] = {
    DietType.VEG: frozenset({VegType.VEG}),
    DietType.JAIN: frozenset({VegType.VEG}),
    DietType.EGGETARIAN: frozenset({VegType.VEG, VegType.EGG}),
    DietType.NONVEG: frozenset({VegType.VEG, VegType.EGG, VegType.NONVEG}),
}

# Canonical order state machine transitions.
ALLOWED_ORDER_TRANSITIONS: Final[dict[OrderStatus, frozenset[OrderStatus]]] = {
    OrderStatus.PLACED: frozenset({OrderStatus.ACCEPTED, OrderStatus.CANCELLED}),
    OrderStatus.ACCEPTED: frozenset({OrderStatus.PREPARING, OrderStatus.CANCELLED}),
    OrderStatus.PREPARING: frozenset({OrderStatus.OUT_FOR_DELIVERY}),
    OrderStatus.OUT_FOR_DELIVERY: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

# Standard Indian Rupee threshold requiring additional explicit confirmation.
HIGH_VALUE_CONFIRMATION_THRESHOLD_INR: Final[Decimal] = Decimal("2000.00")

# Known allergens observed in data/seed/dishes.json (lowercased).
KNOWN_ALLERGENS: Final[frozenset[str]] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

# Supported cities in data/seed/restaurants.json.
SUPPORTED_CITIES: Final[tuple[str, ...]] = (
    "Bengaluru",
    "Chennai",
    "Delhi",
    "Hyderabad",
    "Mumbai",
    "Pune",
)

# Deterministic delivery-location fallback coordinates for evaluation users
# created via POST /api/eval/token without a saved delivery address.
# Values are the exact arithmetic mean (lat, lng) of the 20 restaurants in
# each city from data/seed/restaurants.json — never a developer's real location.
EVAL_CITY_CENTROID_COORDS: Final[dict[str, tuple[float, float]]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Chennai": (13.06893, 80.27467),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai": (19.05897, 72.87822),
    "Pune": (18.51159, 73.87447),
}

# Required exact MCP tool names for Phase 2.
MCP_TOOL_NAMES: Final[tuple[str, ...]] = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
)
