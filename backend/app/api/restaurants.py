"""Restaurant discovery HTTP routes (``/api/restaurants``)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_current_user, get_restaurant_service
from app.models import User
from app.schemas.catalog import RestaurantDetailResponse, RestaurantListResponse
from app.schemas.common import ErrorDetail
from app.services.restaurant_service import RestaurantService, SortOption

router = APIRouter(prefix="/restaurants", tags=["restaurants"])


@router.get(
    "",
    response_model=RestaurantListResponse,
    status_code=status.HTTP_200_OK,
    summary="Search and filter restaurants",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def list_restaurants(
    current_user: Annotated[User, Depends(get_current_user)],
    restaurant_service: Annotated[RestaurantService, Depends(get_restaurant_service)],
    city: str | None = Query(default=None, min_length=2, max_length=64),
    cuisine: str | None = Query(default=None, min_length=2, max_length=64),
    min_rating: Decimal | None = Query(default=None, ge=Decimal("0"), le=Decimal("5")),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    is_veg: bool | None = Query(default=None),
    max_eta: int | None = Query(default=None, ge=1, le=240),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: SortOption = Query(default="rating"),
) -> RestaurantListResponse:
    """List DB-backed restaurants with IST availability (including overnight hours) and Haversine ETA."""
    return restaurant_service.list_restaurants(
        user=current_user,
        city=city,
        cuisine=cuisine,
        min_rating=min_rating,
        max_price_band=max_price_band,
        is_veg=is_veg,
        max_eta=max_eta,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
    )


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get restaurant details by ID",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Restaurant not found."},
    },
)
def get_restaurant(
    restaurant_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    restaurant_service: Annotated[RestaurantService, Depends(get_restaurant_service)],
) -> RestaurantDetailResponse:
    """Return full restaurant details, menu aggregates, availability, and estimated ETA."""
    return restaurant_service.get_restaurant_detail(
        restaurant_id=restaurant_id,
        user=current_user,
    )
