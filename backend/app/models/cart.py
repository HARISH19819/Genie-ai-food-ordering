"""Cart and CartItem ORM models with optimistic version tracking."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.catalog import Dish, Restaurant
    from app.models.order import OrderConfirmation
    from app.models.user import User


class Cart(Base, TimestampMixin):
    """Per-user active shopping cart.

    Every cart mutation (add, update quantity, remove, clear) must atomically
    increment ``version`` and mark all ``PENDING`` ``order_confirmations``
    for this cart as ``INVALIDATED``.

    The composite unique constraint ``(id, user_id)`` allows
    ``order_confirmations`` to enforce tenant ownership at the database level
    via a composite foreign key.
    """

    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint("version >= 1", name="positive_version"),
        UniqueConstraint("id", "user_id", name="uq_carts_id_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    user: Mapped[User] = relationship(back_populates="cart")
    restaurant: Mapped[Restaurant | None] = relationship(back_populates="carts")
    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart",
        cascade="all, delete-orphan",
    )
    confirmations: Mapped[list[OrderConfirmation]] = relationship(
        back_populates="cart",
        cascade="all, delete-orphan",
        foreign_keys="[OrderConfirmation.cart_id]",
    )


class CartItem(Base, TimestampMixin):
    """Line item inside a user's cart referencing a real dish record."""

    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="valid_quantity"),
        CheckConstraint("unit_price_snapshot > 0", name="positive_unit_price"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_price_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship(back_populates="cart_items")
