"""Authenticated user profile HTTP routes (``/api/profile``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_profile_service
from app.core.database import get_db
from app.models import User
from app.schemas.common import ErrorDetail
from app.schemas.group_order import WeatherSuggestionResponse
from app.schemas.profile import OrderMemoryResponse, ProfileResponse, ProfileUpdateRequest
from app.services.memory_service import compute_order_memory
from app.services.profile_service import ProfileService
from app.services.weather_service import get_city_weather_suggestion

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get(
    "",
    response_model=ProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the authenticated user's profile",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Profile not found."},
    },
)
def get_profile(
    current_user: Annotated[User, Depends(get_current_user)],
    profile_service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProfileResponse:
    """Return dietary preferences, allergens, city, default budget, and delivery address."""
    return profile_service.get_profile(user=current_user)


@router.patch(
    "",
    response_model=ProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update the authenticated user's profile",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        422: {"model": ErrorDetail, "description": "Validation error or unsupported city."},
    },
)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    profile_service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProfileResponse:
    """Update diet, allergens, city, budget, or delivery address/coordinates."""
    return profile_service.update_profile(user=current_user, payload=payload)


@router.get(
    "/memory",
    response_model=OrderMemoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get preference memory derived from the user's own past orders",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def get_order_memory(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> OrderMemoryResponse:
    """Return favorite restaurants, dishes, cuisines, and a 'your usual' prompt."""
    return compute_order_memory(db, user_id=current_user.id)


@router.get(
    "/weather",
    response_model=WeatherSuggestionResponse | None,
    status_code=status.HTTP_200_OK,
    summary="Get weather-aware food suggestion for the user's city (Open-Meteo)",
)
def get_weather_suggestion(
    current_user: Annotated[User, Depends(get_current_user)],
) -> WeatherSuggestionResponse | None:
    """Return current temperature, condition, and food-mood prompt for the user's city."""
    city = current_user.profile.city if current_user.profile else "Bengaluru"
    data = get_city_weather_suggestion(city)
    if data is None:
        return None
    return WeatherSuggestionResponse(**data)
