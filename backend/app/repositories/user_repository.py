"""Repository layer for User, UserProfile, and initial Cart persistence."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Cart, User, UserProfile


class UserRepository:
    """Encapsulates SQLAlchemy queries for users, profiles, and user carts."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: uuid.UUID, *, include_profile: bool = False) -> User | None:
        """Fetch a user by primary key."""
        stmt = select(User).where(User.id == user_id)
        if include_profile:
            stmt = stmt.options(joinedload(User.profile))
        return self._db.execute(stmt).scalar_one_or_none()

    def get_by_email(self, email: str, *, include_profile: bool = False) -> User | None:
        """Fetch a user by normalized lowercase email address."""
        stmt = select(User).where(User.email == email.strip().lower())
        if include_profile:
            stmt = stmt.options(joinedload(User.profile))
        return self._db.execute(stmt).scalar_one_or_none()

    def create_user_with_profile_and_cart(
        self,
        *,
        email: str | None,
        password_hash: str | None,
        full_name: str | None,
        is_eval_user: bool,
        diet: str,
        allergens: list[str],
        city: str,
        default_budget: Decimal | None,
        address_line: str | None = None,
        delivery_lat: Decimal | None = None,
        delivery_lng: Decimal | None = None,
    ) -> User:
        """Persist a new User, UserProfile, and empty Cart in one transaction."""
        user = User(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            is_active=True,
            is_eval_user=is_eval_user,
        )
        profile = UserProfile(
            user=user,
            diet=diet,
            allergens=list(allergens),
            city=city,
            default_budget=default_budget,
            address_line=address_line,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
        )
        cart = Cart(user=user, version=1, currency="INR")

        self._db.add_all([user, profile, cart])
        self._db.flush()
        return user
