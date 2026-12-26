"""Free weather-aware suggestion helper backed by Open-Meteo (no API key needed).

Uses the dataset-derived city centroid coordinates so no private user address
leaves the server. Caches results in memory for 15 minutes per city and falls
back gracefully when the external service is unreachable.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.core.constants import EVAL_CITY_CENTROID_COORDS

_CACHE_TTL_SECONDS = 900
_weather_cache: dict[str, tuple[float, dict[str, Any]]] = {}

# Subset of WMO weather interpretation codes
_RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99})
_FOG_CODES = frozenset({45, 48})


def _describe_weather(temp_c: float, code: int) -> tuple[str, str, str]:
    """Return (condition_label, suggestion_text, recommended_prompt)."""
    if code in _RAIN_CODES:
        return (
            "Rainy",
            "Warm biryani, spicy chaat, or comfort food fits the rain.",
            "It's rainy right now — suggest something warm and spicy under ₹350",
        )
    if code in _FOG_CODES or temp_c < 20.0:
        return (
            "Cool",
            "Great weather for steaming hot soups, curries, or biryani.",
            "It's cool right now — find warm comfort food under ₹350",
        )
    if temp_c >= 32.0:
        return (
            "Hot",
            "Light South Indian meals, Jain dishes, or cool desserts beat the heat.",
            "It's hot outside — suggest something light and refreshing under ₹300",
        )
    return (
        "Pleasant",
        "Perfect weather to try a top-rated spot in your city.",
        "Find top-rated dishes in my city under ₹350",
    )


def get_city_weather_suggestion(city: str) -> dict[str, Any] | None:
    """Return cached weather + food-mood prompt for a supported city, or ``None``."""
    city_key = city.strip().title()
    coords = EVAL_CITY_CENTROID_COORDS.get(city_key)
    if coords is None:
        return None

    now = time.monotonic()
    cached = _weather_cache.get(city_key)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    lat, lng = coords
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lng}&current=temperature_2m,weather_code&timezone=Asia%2FKolkata"
    )
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
        current = data.get("current") or {}
        temp_c = float(current["temperature_2m"])
        code = int(current.get("weather_code", 0))
    except Exception:
        return None

    condition, suggestion, prompt = _describe_weather(temp_c, code)
    result = {
        "city": city_key,
        "temperature_c": round(temp_c, 1),
        "weather_code": code,
        "condition": condition,
        "suggestion": suggestion,
        "prompt": prompt,
    }
    _weather_cache[city_key] = (now, result)
    return result
