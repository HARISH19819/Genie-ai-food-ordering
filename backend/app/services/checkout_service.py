"""Checkout preview and confirmation creation service."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.commerce.eligibility import check_dish_model_eligibility
from app.commerce.pricing import calculate_price_breakdown, quantize_money
from app.core.config import get_settings
from app.core.constants import ConfirmationStatus, DeliveryLocationSource, VegType
from app.core.exceptions import ConflictError, DomainValidationError
from app.models import OrderConfirmation, User
from app.repositories.cart_repository import CartRepository
from app.schemas.order import OrderPreviewItem, OrderPreviewRequest, OrderPreviewResponse
from app.services.delivery_service import (
    calculate_eta,
    check_restaurant_availability,
    is_same_delivery_city,
)
from app.services.location_service import resolve_user_delivery_location


def hash_confirmation_id(raw_confirmation_id: str) -> str:
    """Return the SHA-256 hex digest stored in ``order_confirmations.token_hash``."""
    return hashlib.sha256(raw_confirmation_id.encode("utf-8")).hexdigest()


class CheckoutService:
    """Builds validated order previews and persists single-use confirmations."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._carts = CartRepository(db)

    def preview_order(
        self,
        *,
        user: User,
        payload: OrderPreviewRequest,
        now: datetime | None = None,
    ) -> OrderPreviewResponse:
        settings = get_settings()
        current_time = now or datetime.now(timezone.utc)

        cart = self._carts.get_or_create_user_cart(user.id)
        if not cart.items or cart.restaurant is None:
            raise DomainValidationError("Cannot preview an empty cart.", code="empty_cart")

        restaurant = cart.restaurant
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

        profile = user.profile
        if profile is not None and not is_same_delivery_city(restaurant.city, profile.city):
            raise ConflictError(
                f"Restaurant '{restaurant.name}' in {restaurant.city} does not deliver "
                f"to your city ({profile.city}).",
                code="outside_delivery_area",
                details={
                    "restaurant_id": restaurant.id,
                    "restaurant_city": restaurant.city,
                    "user_city": profile.city,
                },
            )

        preview_items: list[OrderPreviewItem] = []
        items_snapshot: list[dict[str, object]] = []
        subtotal = Decimal("0.00")
        max_prep = 1

        for item in sorted(cart.items, key=lambda ci: (ci.created_at, ci.dish_id)):
            dish = item.dish
            if dish.restaurant_id != restaurant.id:
                raise ConflictError(
                    "Cart contains inconsistent restaurant items.",
                    code="cart_inconsistent",
                )

            if profile is not None:
                eligibility = check_dish_model_eligibility(
                    dish,
                    user_diet=profile.diet,
                    user_allergens=profile.allergens,
                )
                if not eligibility.eligible:
                    raise DomainValidationError(
                        eligibility.message or "Cart item violates your updated profile preferences.",
                        code=eligibility.reason_code or "diet_or_allergen_violation",
                        details={
                            "dish_id": dish.id,
                            "conflicting_allergens": list(eligibility.conflicting_allergens),
                        },
                    )

            unit_price = quantize_money(Decimal(dish.price))
            line_total = quantize_money(unit_price * item.quantity)
            subtotal += line_total
            max_prep = max(max_prep, dish.prep_minutes)

            preview_items.append(
                OrderPreviewItem(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    veg_type=VegType(dish.veg_type),
                    jain_friendly=dish.jain_friendly,
                    allergens=list(dish.allergens),
                    quantity=item.quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                    prep_minutes=dish.prep_minutes,
                )
            )
            items_snapshot.append(
                {
                    "dish_id": dish.id,
                    "dish_name": dish.name,
                    "veg_type": dish.veg_type,
                    "jain_friendly": dish.jain_friendly,
                    "allergens": list(dish.allergens),
                    "quantity": item.quantity,
                    "unit_price": str(unit_price),
                    "line_total": str(line_total),
                }
            )

        # Resolve delivery location (request override -> user profile -> deterministic eval centroid)
        city = profile.city if profile is not None else restaurant.city
        if payload.delivery_lat is not None and payload.delivery_lng is not None:
            resolved_loc = resolve_user_delivery_location(
                city=city,
                delivery_lat=payload.delivery_lat,
                delivery_lng=payload.delivery_lng,
            )
            delivery_address = payload.delivery_address or (
                profile.address_line if profile is not None else None
            )
        else:
            resolved_loc = resolve_user_delivery_location(
                city=city,
                delivery_lat=profile.delivery_lat if profile is not None else None,
                delivery_lng=profile.delivery_lng if profile is not None else None,
            )
            delivery_address = payload.delivery_address or (
                profile.address_line if profile is not None else None
            )

        eta = calculate_eta(
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            delivery_lat=resolved_loc.lat,
            delivery_lng=resolved_loc.lng,
            prep_minutes=max_prep,
        )
        pricing = calculate_price_breakdown(subtotal=subtotal)

        warnings: list[str] = []
        if resolved_loc.source == DeliveryLocationSource.EVAL_CITY_CENTROID:
            warnings.append(
                f"Using deterministic city-centroid delivery fallback for {resolved_loc.city} "
                "because no saved delivery coordinates are configured."
            )
        if profile is not None and profile.default_budget is not None:
            if pricing.total_amount > profile.default_budget:
                warnings.append(
                    f"Order total (INR {pricing.total_amount}) exceeds your default budget "
                    f"(INR {quantize_money(Decimal(profile.default_budget))})."
                )
        if pricing.requires_high_value_confirm:
            warnings.append(
                f"Order total (INR {pricing.total_amount}) exceeds "
                f"INR {quantize_money(settings.high_value_order_threshold_inr)}. "
                "Explicit high-value confirmation (high_value_confirmed=true) is required to place this order."
            )

        raw_confirmation_id = secrets.token_urlsafe(32)
        expires_at = current_time + timedelta(seconds=settings.order_confirmation_ttl_seconds)

        confirmation = OrderConfirmation(
            token_hash=hash_confirmation_id(raw_confirmation_id),
            user_id=user.id,
            cart_id=cart.id,
            cart_version=cart.version,
            restaurant_id=restaurant.id,
            subtotal_amount=pricing.subtotal_amount,
            delivery_fee=pricing.delivery_fee,
            tax_amount=pricing.tax_amount,
            total_amount=pricing.total_amount,
            eta_minutes=eta.eta_minutes,
            delivery_address=delivery_address,
            delivery_lat=resolved_loc.lat,
            delivery_lng=resolved_loc.lng,
            delivery_source=resolved_loc.source.value,
            items_snapshot=items_snapshot,
            warnings=warnings,
            requires_high_value_confirm=pricing.requires_high_value_confirm,
            status=ConfirmationStatus.PENDING.value,
            expires_at=expires_at,
        )
        self._db.add(confirmation)
        self._db.commit()

        return OrderPreviewResponse(
            confirmation_id=raw_confirmation_id,
            cart_id=cart.id,
            cart_version=cart.version,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            currency=cart.currency,
            items=preview_items,
            subtotal_amount=pricing.subtotal_amount,
            delivery_fee=pricing.delivery_fee,
            tax_amount=pricing.tax_amount,
            total_amount=pricing.total_amount,
            eta_minutes=eta.eta_minutes,
            delivery_address=delivery_address,
            delivery_lat=resolved_loc.lat,
            delivery_lng=resolved_loc.lng,
            delivery_source=resolved_loc.source,
            requires_high_value_confirm=pricing.requires_high_value_confirm,
            warnings=warnings,
            expires_at=expires_at,
        )
