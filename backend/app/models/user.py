"""User and UserProfile ORM models."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.cart import Cart
    from app.models.order import Order, OrderConfirmation

JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class User(Base, TimestampMixin):
    """Authenticated user account (standard signup or ephemeral eval user).

    Evaluation users created via ``POST /api/eval/token`` set
    ``is_eval_user=True`` and do not require an email or password hash,
    preventing password-based login against ephemeral eval accounts.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "is_eval_user = true OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="standard_user_credentials",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_eval_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    profile: Mapped[UserProfile | None] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    cart: Mapped[Cart | None] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    orders: Mapped[list[Order]] = relationship(back_populates="user")
    confirmations: Mapped[list[OrderConfirmation]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserProfile(Base, TimestampMixin):
    """Dietary, allergen, budget, city, and optional delivery address profile."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="valid_diet",
        ),
        CheckConstraint(
            "default_budget IS NULL OR default_budget > 0",
            name="positive_budget",
        ),
        CheckConstraint(
            "(delivery_lat IS NULL) = (delivery_lng IS NULL)",
            name="delivery_coords_pair",
        ),
        CheckConstraint(
            "delivery_lat IS NULL OR (delivery_lat >= -90 AND delivery_lat <= 90)",
            name="valid_delivery_lat",
        ),
        CheckConstraint(
            "delivery_lng IS NULL OR (delivery_lng >= -180 AND delivery_lng <= 180)",
            name="valid_delivery_lng",
        ),
        Index("ix_user_profiles_city", "city"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    diet: Mapped[str] = mapped_column(String(20), nullable=False)
    allergens: Mapped[list[str]] = mapped_column(JSONB_VARIANT, nullable=False, default=list)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    default_budget: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    address_line: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    delivery_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)

    user: Mapped[User] = relationship(back_populates="profile")
