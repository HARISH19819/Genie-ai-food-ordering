"""Repository layer for Restaurant and Dish catalog queries (no N+1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Integer, case, func, or_, select
from sqlalchemy.orm import Session

from app.models import Dish, Restaurant


@dataclass(frozen=True)
class RestaurantAggregateRow:
    """Restaurant ORM model paired with aggregated menu statistics."""

    restaurant: Restaurant
    dish_count: int
    veg_dish_count: int
    jain_dish_count: int
    avg_prep_minutes: int
    min_price: Decimal | None
    max_price: Decimal | None = None


class CatalogRepository:
    """Encapsulates read queries for restaurants and menus."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_restaurant_by_id(self, restaurant_id: str) -> Restaurant | None:
        stmt = select(Restaurant).where(Restaurant.id == restaurant_id.strip().upper())
        return self._db.execute(stmt).scalar_one_or_none()

    def get_restaurant_with_stats(self, restaurant_id: str) -> RestaurantAggregateRow | None:
        agg = (
            select(
                Dish.restaurant_id,
                func.count(Dish.id).label("dish_count"),
                func.sum(case((Dish.veg_type == "veg", 1), else_=0)).cast(Integer).label("veg_dish_count"),
                func.sum(case((Dish.jain_friendly.is_(True), 1), else_=0)).cast(Integer).label("jain_dish_count"),
                func.coalesce(func.avg(Dish.prep_minutes), 15).label("avg_prep_minutes"),
                func.min(Dish.price).label("min_price"),
                func.max(Dish.price).label("max_price"),
            )
            .where(Dish.restaurant_id == restaurant_id.strip().upper())
            .group_by(Dish.restaurant_id)
            .subquery()
        )
        stmt = (
            select(
                Restaurant,
                func.coalesce(agg.c.dish_count, 0),
                func.coalesce(agg.c.veg_dish_count, 0),
                func.coalesce(agg.c.jain_dish_count, 0),
                func.coalesce(agg.c.avg_prep_minutes, 15),
                agg.c.min_price,
                agg.c.max_price,
            )
            .outerjoin(agg, Restaurant.id == agg.c.restaurant_id)
            .where(Restaurant.id == restaurant_id.strip().upper())
        )
        row = self._db.execute(stmt).one_or_none()
        if row is None:
            return None
        return RestaurantAggregateRow(
            restaurant=row[0],
            dish_count=int(row[1]),
            veg_dish_count=int(row[2]),
            jain_dish_count=int(row[3]),
            avg_prep_minutes=round(float(row[4])),
            min_price=row[5],
            max_price=row[6],
        )

    def list_restaurants_with_stats(
        self,
        *,
        city: str | None = None,
        cuisine: str | None = None,
        min_rating: Decimal | None = None,
        max_price_band: int | None = None,
        is_veg: bool | None = None,
        search: str | None = None,
    ) -> list[RestaurantAggregateRow]:
        """Fetch matching restaurants with dish aggregates in a single query."""
        agg = (
            select(
                Dish.restaurant_id,
                func.count(Dish.id).label("dish_count"),
                func.sum(case((Dish.veg_type == "veg", 1), else_=0)).cast(Integer).label("veg_dish_count"),
                func.sum(case((Dish.jain_friendly.is_(True), 1), else_=0)).cast(Integer).label("jain_dish_count"),
                func.coalesce(func.avg(Dish.prep_minutes), 15).label("avg_prep_minutes"),
                func.min(Dish.price).label("min_price"),
                func.max(Dish.price).label("max_price"),
            )
            .group_by(Dish.restaurant_id)
            .subquery()
        )
        stmt = select(
            Restaurant,
            func.coalesce(agg.c.dish_count, 0),
            func.coalesce(agg.c.veg_dish_count, 0),
            func.coalesce(agg.c.jain_dish_count, 0),
            func.coalesce(agg.c.avg_prep_minutes, 15),
            agg.c.min_price,
            agg.c.max_price,
        ).outerjoin(agg, Restaurant.id == agg.c.restaurant_id)

        if city:
            stmt = stmt.where(func.lower(Restaurant.city) == city.strip().lower())
        if cuisine:
            stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
        if min_rating is not None:
            stmt = stmt.where(Restaurant.rating >= min_rating)
        if max_price_band is not None:
            stmt = stmt.where(Restaurant.price_band <= max_price_band)
        if is_veg is True:
            stmt = stmt.where(func.coalesce(agg.c.veg_dish_count, 0) > 0)
        elif is_veg is False:
            stmt = stmt.where(
                func.coalesce(agg.c.dish_count, 0) > func.coalesce(agg.c.veg_dish_count, 0)
            )
        if search:
            pattern = f"%{search.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Restaurant.name).like(pattern),
                    func.lower(Restaurant.cuisine).like(pattern),
                    func.lower(Restaurant.description).like(pattern),
                )
            )

        rows = self._db.execute(stmt).all()
        return [
            RestaurantAggregateRow(
                restaurant=r[0],
                dish_count=int(r[1]),
                veg_dish_count=int(r[2]),
                jain_dish_count=int(r[3]),
                avg_prep_minutes=round(float(r[4])),
                min_price=r[5],
                max_price=r[6],
            )
            for r in rows
        ]

    def get_dish_with_restaurant(self, dish_id: str) -> tuple[Dish, Restaurant] | None:
        """Fetch a dish together with its parent restaurant."""
        stmt = (
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.id == dish_id.strip().upper())
        )
        row = self._db.execute(stmt).one_or_none()
        return (row[0], row[1]) if row is not None else None

    def list_dishes_for_restaurant(
        self,
        restaurant_id: str,
        *,
        veg_type: str | None = None,
        jain_only: bool = False,
        max_price: Decimal | None = None,
        max_spice_level: int | None = None,
    ) -> list[Dish]:
        """Fetch all dishes for a restaurant with optional DB filters."""
        stmt = select(Dish).where(Dish.restaurant_id == restaurant_id.strip().upper())
        if veg_type:
            stmt = stmt.where(Dish.veg_type == veg_type.strip().lower())
        if jain_only:
            stmt = stmt.where(Dish.jain_friendly.is_(True), Dish.veg_type == "veg")
        if max_price is not None:
            stmt = stmt.where(Dish.price <= max_price)
        if max_spice_level is not None:
            stmt = stmt.where(Dish.spice_level <= max_spice_level)
        stmt = stmt.order_by(Dish.id.asc())
        return list(self._db.execute(stmt).scalars().all())
