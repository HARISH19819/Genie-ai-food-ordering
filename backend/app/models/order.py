"""OrderConfirmation, Order, OrderItem, and OrderStatusEvent ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import ConfirmationStatus, OrderStatus
from app.core.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.cart import Cart
    from app.models.catalog import Dish, Restaurant
    from app.models.user import User

JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class OrderConfirmation(Base):
    """Server-side order preview confirmation bound to user, cart, and version.

    Stores only the SHA-256 hash of the opaque confirmation token so a
    database leak cannot expose active confirmation tokens. Any mutation to
    the referenced cart bumps ``carts.version`` and marks ``PENDING``
    confirmations as ``INVALIDATED``. Orders above INR 2,000 additionally
    require ``high_value_confirmed_at`` / explicit user re-confirmation.
    """

    __tablename__ = "order_confirmations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name="fk_order_confirmations_cart_user",
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "user_id", name="uq_order_confirmations_id_user_id"),
        CheckConstraint("cart_version >= 1", name="positive_cart_version"),
        CheckConstraint("subtotal_amount > 0", name="positive_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="non_negative_delivery_fee"),
        CheckConstraint("tax_amount >= 0", name="non_negative_tax"),
        CheckConstraint("total_amount > 0", name="positive_total"),
        CheckConstraint("eta_minutes > 0", name="positive_eta"),
        CheckConstraint(
            "delivery_lat >= -90 AND delivery_lat <= 90",
            name="valid_delivery_lat",
        ),
        CheckConstraint(
            "delivery_lng >= -180 AND delivery_lng <= 180",
            name="valid_delivery_lng",
        ),
        CheckConstraint(
            "delivery_source IN ('user_address', 'eval_city_centroid')",
            name="valid_delivery_source",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'INVALIDATED', 'EXPIRED')",
            name="valid_status",
        ),
        Index(
            "ix_order_confirmations_lookup",
            "user_id",
            "cart_id",
            "cart_version",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    delivery_lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    delivery_source: Mapped[str] = mapped_column(String(32), nullable=False)
    items_snapshot: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default="[]",
    )
    warnings: Mapped[list[str]] = mapped_column(
        JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default="[]",
    )
    requires_high_value_confirm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    high_value_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ConfirmationStatus.PENDING.value,
    )
    invalidated_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(
        back_populates="confirmations",
        foreign_keys=[user_id],
        overlaps="cart,confirmations",
    )
    cart: Mapped[Cart] = relationship(
        back_populates="confirmations",
        foreign_keys=[cart_id],
        primaryjoin="OrderConfirmation.cart_id == Cart.id",
        overlaps="user,confirmations",
    )
    order: Mapped[Order | None] = relationship(
        back_populates="confirmation",
        uselist=False,
        foreign_keys="[Order.confirmation_id]",
    )


class Order(Base, TimestampMixin):
    """Placed food order owned by exactly one authenticated user."""

    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["confirmation_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
            name="fk_orders_confirmation_user",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="valid_status",
        ),
        CheckConstraint("subtotal_amount > 0", name="positive_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="non_negative_delivery_fee"),
        CheckConstraint("tax_amount >= 0", name="non_negative_tax"),
        CheckConstraint("total_amount > 0", name="positive_total"),
        CheckConstraint("eta_minutes > 0", name="positive_eta"),
        CheckConstraint(
            "delivery_lat >= -90 AND delivery_lat <= 90",
            name="valid_delivery_lat",
        ),
        CheckConstraint(
            "delivery_lng >= -180 AND delivery_lng <= 180",
            name="valid_delivery_lng",
        ),
        CheckConstraint(
            "delivery_source IN ('user_address', 'eval_city_centroid')",
            name="valid_delivery_source",
        ),
        Index("ix_orders_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    confirmation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        unique=True,
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=OrderStatus.PLACED.value,
        index=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    delivery_lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    delivery_source: Mapped[str] = mapped_column(String(32), nullable=False)
    high_value_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship(
        back_populates="orders",
        foreign_keys=[user_id],
        overlaps="confirmation,order",
    )
    restaurant: Mapped[Restaurant] = relationship(back_populates="orders")
    confirmation: Mapped[OrderConfirmation | None] = relationship(
        back_populates="order",
        foreign_keys=[confirmation_id],
        primaryjoin="Order.confirmation_id == OrderConfirmation.id",
        overlaps="user,orders",
    )
    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )
    status_events: Mapped[list[OrderStatusEvent]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusEvent.created_at",
    )


class OrderItem(Base):
    """Immutable snapshot of a dish ordered inside an ``Order``."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("veg_type_snapshot IN ('veg', 'egg', 'nonveg')", name="valid_veg_type"),
        CheckConstraint(
            "jain_friendly_snapshot = false OR veg_type_snapshot = 'veg'",
            name="jain_requires_veg",
        ),
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="valid_quantity"),
        CheckConstraint("unit_price > 0", name="positive_unit_price"),
        CheckConstraint("line_total > 0", name="positive_line_total"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    veg_type_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    jain_friendly_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False)
    allergens_snapshot: Mapped[list[str]] = mapped_column(JSONB_VARIANT, nullable=False, default=list)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    order: Mapped[Order] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship(back_populates="order_items")


class OrderStatusEvent(Base):
    """Append-only audit trail of order lifecycle state transitions."""

    __tablename__ = "order_status_events"
    __table_args__ = (
        CheckConstraint(
            "from_status IS NULL OR from_status IN "
            "('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="valid_from_status",
        ),
        CheckConstraint(
            "to_status IN "
            "('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="valid_to_status",
        ),
        CheckConstraint(
            "actor_type IN ('user', 'system', 'restaurant', 'eval_harness')",
            name="valid_actor_type",
        ),
        Index("ix_order_status_events_order_created", "order_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    order: Mapped[Order] = relationship(back_populates="status_events")
