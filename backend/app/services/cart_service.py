"""Per-user shopping cart service with strict guardrails and confirmation invalidation."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.commerce.eligibility import check_dish_model_eligibility, find_safe_alternatives
from app.commerce.pricing import calculate_price_breakdown, quantize_money
from app.core.constants import VegType
from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models import Cart, CartItem, User
from app.repositories.cart_repository import CartRepository
from app.repositories.catalog_repository import CatalogRepository
from app.schemas.cart import (
    AddCartItemRequest,
    CartItemResponse,
    CartResponse,
    UpdateCartItemRequest,
)
from app.services.delivery_service import (
    check_restaurant_availability,
    is_same_delivery_city,
)


class CartService:
    """Manages authenticated user carts using authoritative DB prices."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._carts = CartRepository(db)
        self._catalog = CatalogRepository(db)

    def _serialize_cart(self, cart: Cart, *, now: datetime | None = None) -> CartResponse:
        items_resp: list[CartItemResponse] = []
        subtotal = Decimal("0.00")
        total_count = 0

        for item in sorted(cart.items, key=lambda ci: (ci.created_at, ci.dish_id)):
            dish = item.dish
            unit_price = quantize_money(Decimal(dish.price))
            line_total = quantize_money(unit_price * item.quantity)
            subtotal += line_total
            total_count += item.quantity
            items_resp.append(
                CartItemResponse(
                    id=item.id,
                    dish_id=dish.id,
                    dish_name=dish.name,
                    veg_type=VegType(dish.veg_type),
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=list(dish.allergens),
                    quantity=item.quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                    prep_minutes=dish.prep_minutes,
                )
            )

        pricing = calculate_price_breakdown(subtotal=subtotal)
        rest = cart.restaurant
        rest_available: bool | None = None
        if rest is not None:
            rest_available = check_restaurant_availability(
                is_open=rest.is_open,
                open_hours=rest.open_hours,
                now=now,
            ).is_available

        return CartResponse(
            id=cart.id,
            user_id=cart.user_id,
            restaurant_id=cart.restaurant_id,
            restaurant_name=rest.name if rest is not None else None,
            restaurant_is_available=rest_available,
            version=cart.version,
            currency=cart.currency,
            items=items_resp,
            subtotal_amount=pricing.subtotal_amount,
            delivery_fee=pricing.delivery_fee if total_count > 0 else Decimal("0.00"),
            tax_amount=pricing.tax_amount,
            estimated_total=pricing.total_amount,
            item_count=total_count,
        )

    def get_cart(self, *, user: User, now: datetime | None = None) -> CartResponse:
        cart = self._carts.get_or_create_user_cart(user.id)
        return self._serialize_cart(cart, now=now)

    def add_item(
        self,
        *,
        user: User,
        payload: AddCartItemRequest,
        now: datetime | None = None,
    ) -> CartResponse:
        dish_pair = self._catalog.get_dish_with_restaurant(payload.dish_id)
        if dish_pair is None:
            raise NotFoundError(
                f"Dish '{payload.dish_id}' not found.",
                code="dish_not_found",
            )
        dish, restaurant = dish_pair

        availability = check_restaurant_availability(
            is_open=restaurant.is_open,
            open_hours=restaurant.open_hours,
            now=now,
        )
        if not availability.is_available:
            raise ConflictError(
                f"Restaurant '{restaurant.name}' is currently unavailable ({availability.reason}).",
                code="restaurant_unavailable",
                details={"restaurant_id": restaurant.id, "reason": availability.reason},
            )

        if user.profile is not None and not is_same_delivery_city(restaurant.city, user.profile.city):
            raise ConflictError(
                f"Restaurant '{restaurant.name}' in {restaurant.city} does not deliver "
                f"to your city ({user.profile.city}).",
                code="outside_delivery_area",
                details={
                    "restaurant_id": restaurant.id,
                    "restaurant_city": restaurant.city,
                    "user_city": user.profile.city,
                },
            )

        if user.profile is not None:
            eligibility = check_dish_model_eligibility(
                dish,
                user_diet=user.profile.diet,
                user_allergens=user.profile.allergens,
            )
            if not eligibility.eligible:
                candidates = self._catalog.list_dishes_for_restaurant(restaurant.id)
                alternatives = find_safe_alternatives(
                    candidates,
                    exclude_dish_id=dish.id,
                    user_diet=user.profile.diet,
                    user_allergens=user.profile.allergens,
                )
                raise DomainValidationError(
                    eligibility.message or "Dish violates your dietary preferences.",
                    code=eligibility.reason_code or "diet_or_allergen_violation",
                    details={
                        "dish_id": dish.id,
                        "conflicting_allergens": list(eligibility.conflicting_allergens),
                        "safe_alternatives": alternatives,
                    },
                )

        cart = self._carts.get_or_create_user_cart(user.id)
        if cart.restaurant_id is not None and cart.items and cart.restaurant_id != restaurant.id:
            raise ConflictError(
                "Cart already contains items from a different restaurant. "
                "Clear your cart before adding items from another restaurant.",
                code="cross_restaurant_cart_conflict",
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )

        existing = next((ci for ci in cart.items if ci.dish_id == dish.id), None)
        if existing is not None:
            new_qty = existing.quantity + payload.quantity
            if new_qty > 50:
                raise DomainValidationError(
                    "Maximum quantity per dish in cart is 50.",
                    code="max_quantity_exceeded",
                )
            existing.quantity = new_qty
            existing.unit_price_snapshot = quantize_money(Decimal(dish.price))
        else:
            cart.restaurant_id = restaurant.id
            new_item = CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=payload.quantity,
                unit_price_snapshot=quantize_money(Decimal(dish.price)),
            )
            self._db.add(new_item)

        self._carts.bump_version_and_invalidate_confirmations(cart, reason="cart_item_added")
        self._db.commit()

        self._db.expire_all()
        refreshed = self._carts.get_or_create_user_cart(user.id)
        return self._serialize_cart(refreshed, now=now)

    def update_item(
        self,
        *,
        user: User,
        item_id: uuid.UUID,
        payload: UpdateCartItemRequest,
        now: datetime | None = None,
    ) -> CartResponse:
        item = self._carts.get_cart_item_for_user(user_id=user.id, item_id=item_id)
        if item is None:
            raise NotFoundError("Cart item not found.", code="cart_item_not_found")

        cart = self._carts.get_or_create_user_cart(user.id)
        item.quantity = payload.quantity
        item.unit_price_snapshot = quantize_money(Decimal(item.dish.price))
        self._carts.bump_version_and_invalidate_confirmations(cart, reason="cart_item_updated")
        self._db.commit()

        self._db.expire_all()
        refreshed = self._carts.get_or_create_user_cart(user.id)
        return self._serialize_cart(refreshed, now=now)

    def remove_item(
        self,
        *,
        user: User,
        item_id: uuid.UUID,
        now: datetime | None = None,
    ) -> CartResponse:
        item = self._carts.get_cart_item_for_user(user_id=user.id, item_id=item_id)
        if item is None:
            raise NotFoundError("Cart item not found.", code="cart_item_not_found")

        cart = self._carts.get_or_create_user_cart(user.id)
        self._db.delete(item)
        self._db.flush()

        remaining = [ci for ci in cart.items if ci.id != item_id]
        if not remaining:
            cart.restaurant_id = None

        self._carts.bump_version_and_invalidate_confirmations(cart, reason="cart_item_removed")
        self._db.commit()

        self._db.expire_all()
        refreshed = self._carts.get_or_create_user_cart(user.id)
        return self._serialize_cart(refreshed, now=now)

    def clear_cart(self, *, user: User, now: datetime | None = None) -> CartResponse:
        cart = self._carts.get_or_create_user_cart(user.id)
        if cart.items or cart.restaurant_id is not None:
            self._carts.clear_items(cart)
            self._carts.bump_version_and_invalidate_confirmations(cart, reason="cart_cleared")
            self._db.commit()

        self._db.expire_all()
        refreshed = self._carts.get_or_create_user_cart(user.id)
        return self._serialize_cart(refreshed, now=now)
