"""Menu retrieval service with DB filtering and diet/allergen safety."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.commerce.eligibility import check_dish_model_eligibility
from app.core.constants import VegType
from app.core.exceptions import NotFoundError
from app.models import User
from app.repositories.catalog_repository import CatalogRepository
from app.schemas.catalog import DishResponse, RestaurantMenuResponse
from app.services.delivery_service import check_restaurant_availability
from app.services.restaurant_service import RestaurantService


class MenuService:
    """Retrieves real restaurant menus with optional profile/query filtering."""

    def __init__(self, db: Session) -> None:
        self._repo = CatalogRepository(db)
        self._restaurant_service = RestaurantService(db)

    def get_menu(
        self,
        *,
        restaurant_id: str,
        user: User,
        veg_type: VegType | None = None,
        jain_only: bool = False,
        max_price: Decimal | None = None,
        max_spice_level: int | None = None,
        available_only: bool = False,
        apply_profile_filters: bool = False,
        now: datetime | None = None,
    ) -> RestaurantMenuResponse:
        row = self._repo.get_restaurant_with_stats(restaurant_id)
        if row is None:
            raise NotFoundError(
                f"Restaurant '{restaurant_id}' not found.",
                code="restaurant_not_found",
            )

        restaurant_summary = self._restaurant_service._build_summary(row, user=user, now=now)
        availability = check_restaurant_availability(
            is_open=row.restaurant.is_open,
            open_hours=row.restaurant.open_hours,
            now=now,
        )

        all_dishes = self._repo.list_dishes_for_restaurant(restaurant_id)
        filtered = self._repo.list_dishes_for_restaurant(
            restaurant_id,
            veg_type=veg_type.value if veg_type is not None else None,
            jain_only=jain_only,
            max_price=max_price,
            max_spice_level=max_spice_level,
        )

        if available_only and not availability.is_available:
            filtered = []

        if apply_profile_filters and user.profile is not None:
            profile = user.profile
            filtered = [
                d
                for d in filtered
                if check_dish_model_eligibility(
                    d,
                    user_diet=profile.diet,
                    user_allergens=profile.allergens,
                ).eligible
            ]

        dish_responses = [
            DishResponse(
                id=d.id,
                restaurant_id=d.restaurant_id,
                name=d.name,
                description=None,  # Not present in canonical v1 dataset.
                category=None,  # Not present in canonical v1 dataset.
                veg_type=VegType(d.veg_type),
                jain_friendly=d.jain_friendly,
                spice_level=d.spice_level,
                allergens=list(d.allergens),
                price=d.price,
                prep_minutes=d.prep_minutes,
                rating=d.rating,
                is_available=availability.is_available,
            )
            for d in filtered
        ]

        return RestaurantMenuResponse(
            restaurant=restaurant_summary,
            dishes=dish_responses,
            filtered_out_count=max(0, len(all_dishes) - len(filtered)),
        )
