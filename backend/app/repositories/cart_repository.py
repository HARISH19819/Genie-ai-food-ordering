"""Repository layer for per-user shopping carts and cart-item persistence."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, joinedload

from app.core.constants import ConfirmationStatus
from app.models import Cart, CartItem, OrderConfirmation


class CartRepository:
    """Encapsulates SQLAlchemy queries for user-scoped carts."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_user_cart(self, user_id: uuid.UUID, *, for_update: bool = False) -> Cart | None:
        """Load the authenticated user's cart with restaurant, items, and dishes."""
        stmt = (
            select(Cart)
            .where(Cart.user_id == user_id)
            .options(
                joinedload(Cart.restaurant),
                joinedload(Cart.items).joinedload(CartItem.dish),
            )
        )
        if for_update and self._db.bind is not None and self._db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(of=Cart)
        return self._db.execute(stmt).unique().scalar_one_or_none()

    def get_or_create_user_cart(self, user_id: uuid.UUID) -> Cart:
        """Return the user's cart, creating an empty one if missing."""
        cart = self.get_user_cart(user_id)
        if cart is None:
            cart = Cart(user_id=user_id, version=1, currency="INR")
            self._db.add(cart)
            self._db.flush()
            cart = self.get_user_cart(user_id)
        assert cart is not None
        return cart

    def get_cart_item_for_user(
        self,
        *,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
    ) -> CartItem | None:
        """Fetch a cart item ONLY if it belongs to the authenticated user's cart."""
        stmt = (
            select(CartItem)
            .join(Cart, CartItem.cart_id == Cart.id)
            .where(CartItem.id == item_id, Cart.user_id == user_id)
            .options(joinedload(CartItem.dish))
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def bump_version_and_invalidate_confirmations(
        self,
        cart: Cart,
        *,
        reason: str = "cart_modified",
    ) -> None:
        """Increment ``carts.version`` and invalidate all PENDING confirmations."""
        cart.version += 1
        self._db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.cart_id == cart.id,
                OrderConfirmation.user_id == cart.user_id,
                OrderConfirmation.status == ConfirmationStatus.PENDING.value,
            )
            .values(
                status=ConfirmationStatus.INVALIDATED.value,
                invalidated_reason=reason,
            )
        )

    def clear_items(self, cart: Cart) -> None:
        """Delete all line items from ``cart`` and detach its restaurant."""
        self._db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.items.clear()
