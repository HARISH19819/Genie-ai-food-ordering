"""Restaurant availability (IST + overnight hours) and Haversine ETA service.

ETA policy (deterministic, no fabricated live traffic):
- Great-circle distance in km via Haversine formula between restaurant and
  delivery coordinates.
- Travel time = ``max(min_travel_minutes, ceil((distance_km / speed_kmph) * 60))``
  plus ``delivery_buffer_minutes``.
- Total ETA = ``prep_minutes + travel_minutes``.

Availability policy (evaluated in ``Asia/Kolkata``):
- If ``restaurant.is_open`` is ``False``, the restaurant is ALWAYS unavailable
  regardless of ``open_hours``.
- Same-day ``open_hours`` (e.g. ``10:00-23:00``): open when
  ``open_time <= current_ist_time < close_time``.
- Overnight ``open_hours`` (e.g. ``18:00-02:00``): open when
  ``current_ist_time >= open_time OR current_ist_time < close_time``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.config import get_settings

IST_TZ = ZoneInfo("Asia/Kolkata")
EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class AvailabilityStatus:
    """Computed availability of a restaurant at a specific instant."""

    is_available: bool
    reason: str | None = None
    evaluated_at_ist: datetime | None = None


@dataclass(frozen=True)
class ETAEstimate:
    """Deterministic delivery ETA and distance breakdown."""

    distance_km: float
    prep_minutes: int
    travel_minutes: int
    buffer_minutes: int
    eta_minutes: int


def parse_open_hours(open_hours: str) -> tuple[time, time] | None:
    """Parse ``HH:MM-HH:MM`` opening hours string into ``(open_time, close_time)``."""
    parts = open_hours.strip().split("-")
    if len(parts) != 2:
        return None
    try:
        start_h, start_m = (int(x) for x in parts[0].strip().split(":"))
        end_h, end_m = (int(x) for x in parts[1].strip().split(":"))
        return time(start_h, start_m), time(end_h, end_m)
    except (ValueError, TypeError):
        return None


def is_within_open_hours(open_hours: str, current_time: time) -> bool:
    """Return True if ``current_time`` falls inside same-day or overnight hours."""
    parsed = parse_open_hours(open_hours)
    if parsed is None:
        return False
    open_time, close_time = parsed
    if open_time == close_time:
        return True  # 24-hour window
    if open_time < close_time:
        return open_time <= current_time < close_time
    # Overnight window (e.g., 18:00-02:00)
    return current_time >= open_time or current_time < close_time


def is_same_delivery_city(restaurant_city: str, user_city: str | None) -> bool:
    """Return True when the restaurant is in the user's delivery city (or no user city is set)."""
    if not user_city or not user_city.strip():
        return True
    return restaurant_city.strip().lower() == user_city.strip().lower()


def get_current_ist_time() -> datetime:
    """Return the current ``Asia/Kolkata`` wall-clock timestamp.

    Centralized so automated tests can inject a deterministic IST clock
    without modifying production opening-hours behavior.
    """
    return datetime.now(IST_TZ)


def check_restaurant_availability(
    *,
    is_open: bool,
    open_hours: str,
    now: datetime | None = None,
) -> AvailabilityStatus:
    """Evaluate restaurant availability in ``Asia/Kolkata`` local time."""
    ist_now = now.astimezone(IST_TZ) if now is not None else get_current_ist_time()
    if not is_open:
        return AvailabilityStatus(
            is_available=False,
            reason="restaurant_closed",
            evaluated_at_ist=ist_now,
        )
    if not is_within_open_hours(open_hours, ist_now.timetz().replace(tzinfo=None)):
        return AvailabilityStatus(
            is_available=False,
            reason="outside_open_hours",
            evaluated_at_ist=ist_now,
        )
    return AvailabilityStatus(is_available=True, evaluated_at_ist=ist_now)


def haversine_distance_km(
    lat1: Decimal | float,
    lng1: Decimal | float,
    lat2: Decimal | float,
    lng2: Decimal | float,
) -> float:
    """Compute great-circle distance in kilometers using the Haversine formula."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lng2) - float(lng1))

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(EARTH_RADIUS_KM * c, 2)


def calculate_eta(
    *,
    restaurant_lat: Decimal | float,
    restaurant_lng: Decimal | float,
    delivery_lat: Decimal | float,
    delivery_lng: Decimal | float,
    prep_minutes: int,
) -> ETAEstimate:
    """Calculate deterministic delivery ETA from coordinates and prep time."""
    settings = get_settings()
    distance_km = haversine_distance_km(
        restaurant_lat,
        restaurant_lng,
        delivery_lat,
        delivery_lng,
    )
    raw_travel = math.ceil((distance_km / settings.estimated_delivery_speed_kmph) * 60.0)
    travel_minutes = max(settings.min_travel_minutes, raw_travel)
    buffer_minutes = settings.delivery_buffer_minutes
    prep = max(1, int(prep_minutes))
    return ETAEstimate(
        distance_km=distance_km,
        prep_minutes=prep,
        travel_minutes=travel_minutes,
        buffer_minutes=buffer_minutes,
        eta_minutes=prep + travel_minutes + buffer_minutes,
    )
