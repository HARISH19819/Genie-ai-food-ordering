"""Deterministic delivery-location fallback service for evaluation users.

Real user addresses and coordinates are always stored on ``user_profiles``.
When a user (such as an automated evaluation user created via
``POST /api/eval/token``) has no saved coordinates, this service resolves
the deterministic dataset-derived city centroid without ever falling back
to a developer's real location.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.core.constants import (
    EVAL_CITY_CENTROID_COORDS,
    DeliveryLocationSource,
)
from app.core.exceptions import DomainValidationError

_CITY_LOOKUP_CASEFOLD: dict[str, tuple[str, tuple[float, float]]] = {
    city.casefold(): (city, coords) for city, coords in EVAL_CITY_CENTROID_COORDS.items()
}


@dataclass(frozen=True)
class ResolvedDeliveryLocation:
    """Resolved delivery coordinates with explicit provenance."""

    lat: Decimal
    lng: Decimal
    source: DeliveryLocationSource
    city: str


def normalize_supported_city(city: str) -> str:
    """Return canonical city casing if supported, else raise ``DomainValidationError``."""
    match = _CITY_LOOKUP_CASEFOLD.get(city.strip().casefold())
    if match is None:
        supported = ", ".join(sorted(EVAL_CITY_CENTROID_COORDS.keys()))
        raise DomainValidationError(
            f"Unsupported city '{city}'. Supported cities: {supported}.",
            code="unsupported_city",
        )
    return match[0]


def get_eval_city_centroid(city: str) -> ResolvedDeliveryLocation:
    """Return the deterministic dataset-derived centroid for a supported city."""
    canonical_city = normalize_supported_city(city)
    lat, lng = EVAL_CITY_CENTROID_COORDS[canonical_city]
    return ResolvedDeliveryLocation(
        lat=Decimal(f"{lat:.6f}"),
        lng=Decimal(f"{lng:.6f}"),
        source=DeliveryLocationSource.EVAL_CITY_CENTROID,
        city=canonical_city,
    )


def resolve_user_delivery_location(
    *,
    city: str,
    delivery_lat: Decimal | None,
    delivery_lng: Decimal | None,
) -> ResolvedDeliveryLocation:
    """Use saved user coordinates when present, else fall back to city centroid."""
    if delivery_lat is not None and delivery_lng is not None:
        return ResolvedDeliveryLocation(
            lat=delivery_lat,
            lng=delivery_lng,
            source=DeliveryLocationSource.USER_ADDRESS,
            city=city,
        )
    return get_eval_city_centroid(city)
