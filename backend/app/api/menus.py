"""Restaurant menu HTTP route (``GET /api/restaurants/{restaurant_id}/menu``)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_current_user, get_menu_service
from app.core.constants import VegType
from app.models import User
from app.schemas.catalog import RestaurantMenuResponse
from app.schemas.common import ErrorDetail
from app.services.menu_service import MenuService

router = APIRouter(prefix="/restaurants", tags=["menus"])


@router.get(
    "/{restaurant_id}/menu",
    response_model=RestaurantMenuResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a restaurant's menu",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Restaurant not found."},
    },
)
def get_restaurant_menu(
    restaurant_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    menu_service: Annotated[MenuService, Depends(get_menu_service)],
    veg_type: VegType | None = Query(default=None),
    jain_only: bool = Query(default=False),
    max_price: Decimal | None = Query(default=None, gt=Decimal("0")),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    available_only: bool = Query(default=False),
    apply_profile_filters: bool = Query(
        default=False,
        description="When True, exclude dishes violating the authenticated user's diet/allergens.",
    ),
    category: str | None = Query(
        default=None,
        description="Accepted for forward compatibility; canonical v1 dataset has no dish category column.",
    ),
) -> RestaurantMenuResponse:
    """Return dishes belonging exclusively to ``restaurant_id``, preserving duplicate dish names."""
    _ = category
    return menu_service.get_menu(
        restaurant_id=restaurant_id,
        user=current_user,
        veg_type=veg_type,
        jain_only=jain_only,
        max_price=max_price,
        max_spice_level=max_spice_level,
        available_only=available_only,
        apply_profile_filters=apply_profile_filters,
    )
