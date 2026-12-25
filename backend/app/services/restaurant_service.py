"""Restaurant discovery business service."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models import User
from app.repositories.catalog_repository import CatalogRepository, RestaurantAggregateRow
from app.schemas.catalog import (
    RestaurantDetailResponse,
    RestaurantListResponse,
    RestaurantSummaryResponse,
)
from app.schemas.common import PaginatedMeta
from app.services.delivery_service import (
    calculate_eta,
    check_restaurant_availability,
    is_same_delivery_city,
)
from app.services.location_service import resolve_user_delivery_location

SortOption = Literal["rating", "price", "eta"]


class RestaurantService:
    """Provides DB-backed restaurant discovery with IST availability and ETA."""

    def __init__(self, db: Session) -> None:
        self._repo = CatalogRepository(db)

    def _build_summary(
        self,
        row: RestaurantAggregateRow,
        *,
        user: User,
        now: datetime | None = None,
    ) -> RestaurantSummaryResponse:
        restaurant = row.restaurant
        availability = check_restaurant_availability(
            is_open=restaurant.is_open,
            open_hours=restaurant.open_hours,
            now=now,
        )

        distance_km: float | None = None
        eta_minutes: int | None = None
        delivery_source = None

        profile = user.profile
        deliverable = is_same_delivery_city(
            restaurant.city,
            profile.city if profile is not None else None,
        )
        if deliverable and profile is not None:
            try:
                loc = resolve_user_delivery_location(
                    city=profile.city,
                    delivery_lat=profile.delivery_lat,
                    delivery_lng=profile.delivery_lng,
                )
                eta = calculate_eta(
                    restaurant_lat=restaurant.lat,
                    restaurant_lng=restaurant.lng,
                    delivery_lat=loc.lat,
                    delivery_lng=loc.lng,
                    prep_minutes=row.avg_prep_minutes,
                )
                distance_km = eta.distance_km
                eta_minutes = eta.eta_minutes
                delivery_source = loc.source
            except Exception:
                # If a profile has no supported centroid or coordinates, omit ETA rather than inventing one.
                distance_km = None
                eta_minutes = None
                delivery_source = None

        return RestaurantSummaryResponse(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            description=restaurant.description,  # Untrusted catalog text, returned strictly as data.
            lat=restaurant.lat,
            lng=restaurant.lng,
            rating=restaurant.rating,
            open_hours=restaurant.open_hours,
            is_open=restaurant.is_open,
            is_available=availability.is_available,
            unavailable_reason=availability.reason,
            price_band=restaurant.price_band,
            veg_available=row.veg_dish_count > 0,
            jain_available=row.jain_dish_count > 0,
            dish_count=row.dish_count,
            min_dish_price=row.min_price,
            max_dish_price=row.max_price,
            deliverable_to_user=deliverable,
            distance_km=distance_km,
            eta_minutes=eta_minutes,
            delivery_source=delivery_source,
        )

    def list_restaurants(
        self,
        *,
        user: User,
        city: str | None = None,
        cuisine: str | None = None,
        min_rating: Decimal | None = None,
        max_price_band: int | None = None,
        is_veg: bool | None = None,
        max_eta: int | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: SortOption = "rating",
        now: datetime | None = None,
    ) -> RestaurantListResponse:
        rows = self._repo.list_restaurants_with_stats(
            city=city,
            cuisine=cuisine,
            min_rating=min_rating,
            max_price_band=max_price_band,
            is_veg=is_veg,
            search=search,
        )

        summaries = [self._build_summary(row, user=user, now=now) for row in rows]
        if max_eta is not None:
            summaries = [
                item
                for item in summaries
                if item.eta_minutes is not None and item.eta_minutes <= max_eta
            ]

        if sort_by == "price":
            summaries.sort(key=lambda r: (r.price_band, -float(r.rating), r.id))
        elif sort_by == "eta":
            summaries.sort(
                key=lambda r: (
                    r.eta_minutes is None,
                    r.eta_minutes if r.eta_minutes is not None else 10**9,
                    -float(r.rating),
                    r.id,
                )
            )
        else:
            summaries.sort(key=lambda r: (-float(r.rating), r.id))

        total = len(summaries)
        offset = (page - 1) * page_size
        page_items = summaries[offset : offset + page_size]
        total_pages = math.ceil(total / page_size) if total > 0 else 0

        return RestaurantListResponse(
            items=page_items,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            meta=PaginatedMeta(total=total, limit=page_size, offset=offset),
        )

    def get_restaurant_detail(
        self,
        *,
        restaurant_id: str,
        user: User,
        now: datetime | None = None,
    ) -> RestaurantDetailResponse:
        row = self._repo.get_restaurant_with_stats(restaurant_id)
        if row is None:
            raise NotFoundError(
                f"Restaurant '{restaurant_id}' not found.",
                code="restaurant_not_found",
            )
        summary = self._build_summary(row, user=user, now=now)
        return RestaurantDetailResponse(
            **summary.model_dump(),
            avg_prep_minutes=row.avg_prep_minutes,
        )
