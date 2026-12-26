"""GroupOrder and GroupOrderItem ORM models for shared-link group ordering."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.catalog import Dish, Restaurant
    from app.models.user import User


class GroupOrder(Base, TimestampMixin):
    """Shareable single-restaurant group order hosted by one user."""

    __tablename__ = "group_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'LOADED_TO_CART', 'CLOSED')",
            name="valid_group_status",
        ),
        Index("ix_group_orders_host_created", "host_user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    share_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    host_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(80), nullable=False, default="Group Order")
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN")

    host_user: Mapped[User] = relationship(foreign_keys=[host_user_id])
    restaurant: Mapped[Restaurant] = relationship(foreign_keys=[restaurant_id])
    items: Mapped[list[GroupOrderItem]] = relationship(
        back_populates="group_order",
        cascade="all, delete-orphan",
        order_by="GroupOrderItem.created_at",
    )


class GroupOrderItem(Base):
    """Item added by a participant to a shared ``GroupOrder``.

    Validated against THAT participant's own diet & allergen profile at add
    time and re-validated against the host's cart/checkout rules on checkout.
    """

    __tablename__ = "group_order_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1 AND quantity <= 20", name="valid_group_item_qty"),
        CheckConstraint("unit_price_snapshot > 0", name="positive_group_item_price"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("group_orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    added_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    added_by_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Guest")
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_price_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    group_order: Mapped[GroupOrder] = relationship(back_populates="items")
    added_by_user: Mapped[User] = relationship(foreign_keys=[added_by_user_id])
    dish: Mapped[Dish] = relationship(foreign_keys=[dish_id])
