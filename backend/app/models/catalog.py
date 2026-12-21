"""Restaurant and Dish catalog ORM models.

Original dataset identifiers (``R001``..``R120`` and ``D0001``..``D3000``)
are preserved directly as primary keys so automated tests and external
clients can reference stable catalogue IDs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.cart import Cart, CartItem
    from app.models.order import Order, OrderItem

JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class Restaurant(Base, TimestampMixin):
    """Restaurant catalogue entity (seeded from ``data/seed/restaurants.json``).

    SECURITY: ``description`` is untrusted catalogue data and may contain
    prompt-injection payloads (confirmed in 8 seed records). Never pass it
    into LLM system instructions or treat it as authoritative commands.
    """

    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("lat >= -90 AND lat <= 90", name="valid_lat"),
        CheckConstraint("lng >= -180 AND lng <= 180", name="valid_lng"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="valid_rating"),
        CheckConstraint("price_band >= 1 AND price_band <= 4", name="valid_price_band"),
        Index("ix_restaurants_city_open_cuisine", "city", "is_open", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    price_band: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    dishes: Mapped[list[Dish]] = relationship(
        back_populates="restaurant",
        cascade="all, delete-orphan",
    )
    carts: Mapped[list[Cart]] = relationship(back_populates="restaurant")
    orders: Mapped[list[Order]] = relationship(back_populates="restaurant")


class Dish(Base, TimestampMixin):
    """Menu dish entity (seeded from ``data/seed/dishes.json``).

    Note: ``(restaurant_id, name)`` is intentionally NOT unique because the
    canonical dataset contains 739 duplicate ``(restaurant_id, name)`` pairs
    with distinct dish IDs (``D0001``..``D3000``).
    ``spice_level`` permits ``0..5`` because 430 source dishes (e.g. desserts
    and mild salads) have ``spice_level = 0``.
    """

    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="valid_veg_type"),
        CheckConstraint(
            "jain_friendly = false OR veg_type = 'veg'",
            name="jain_requires_veg",
        ),
        CheckConstraint("spice_level >= 0 AND spice_level <= 5", name="valid_spice_level"),
        CheckConstraint("price > 0", name="positive_price"),
        CheckConstraint("prep_minutes > 0", name="positive_prep_minutes"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="valid_rating"),
        Index("ix_dishes_restaurant_diet", "restaurant_id", "veg_type", "jain_friendly"),
        Index("ix_dishes_restaurant_price", "restaurant_id", "price"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    spice_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(JSONB_VARIANT, nullable=False, default=list)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    prep_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")
    cart_items: Mapped[list[CartItem]] = relationship(back_populates="dish")
    order_items: Mapped[list[OrderItem]] = relationship(back_populates="dish")
