"""Business service for shared-link Group Orders (``/api/groups/*``).

Enforces strict single-restaurant scope, open hours, same-city delivery, and
per-participant diet/allergen eligibility using existing commerce rules.
"""

from __future__ import annotations

from decimal import Decimal
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.commerce.eligibility import check_dish_model_eligibility
from app.commerce.pricing import quantize_money
from app.core.config import get_settings
from app.core.exceptions import (
    ConflictError,
    DomainValidationError,
    ForbiddenError,
    NotFoundError,
)
from app.models import Dish, GroupOrder, GroupOrderItem, Restaurant, User
from app.schemas.cart import AddCartItemRequest
from app.schemas.group_order import (
    AddGroupItemRequest,
    CreateGroupOrderRequest,
    GroupCheckoutResponse,
    GroupCheckoutSkippedItem,
    GroupOrderItemResponse,
    GroupOrderResponse,
)
from app.services.cart_service import CartService
from app.services.delivery_service import check_restaurant_availability, is_same_delivery_city

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_share_code() -> str:
    return "GRP-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))


def _display_name_for(user: User, override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()[:80]
    if user.full_name and user.full_name.strip():
        return user.full_name.strip()[:80]
    if user.email:
        return user.email.split("@", 1)[0][:80]
    return "Guest"


class GroupOrderService:
    """Manage shareable group orders and safe loading into the host's cart."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def _to_response(self, group: GroupOrder, *, viewer: User) -> GroupOrderResponse:
        settings = get_settings()
        subtotal = Decimal("0.00")
        item_count = 0
        resp_items: list[GroupOrderItemResponse] = []
        for item in group.items:
            unit = quantize_money(item.unit_price_snapshot)
            line = quantize_money(unit * item.quantity)
            subtotal += line
            item_count += item.quantity
            resp_items.append(
                GroupOrderItemResponse(
                    id=item.id,
                    added_by_user_id=item.added_by_user_id,
                    added_by_name=item.added_by_name,
                    dish_id=item.dish_id,
                    dish_name=item.dish.name if item.dish else item.dish_id,
                    veg_type=item.dish.veg_type if item.dish else "veg",
                    jain_friendly=bool(item.dish.jain_friendly) if item.dish else False,
                    quantity=item.quantity,
                    unit_price=unit,
                    line_total=line,
                )
            )
        subtotal = quantize_money(subtotal)
        delivery_fee = quantize_money(settings.default_delivery_fee_inr) if resp_items else Decimal("0.00")
        tax_amount = quantize_money(subtotal * settings.gst_tax_rate) if resp_items else Decimal("0.00")
        total = quantize_money(subtotal + delivery_fee + tax_amount)
        return GroupOrderResponse(
            id=group.id,
            share_code=group.share_code,
            host_user_id=group.host_user_id,
            host_name=_display_name_for(group.host_user),
            restaurant_id=group.restaurant_id,
            restaurant_name=group.restaurant.name if group.restaurant else group.restaurant_id,
            city=group.city,
            title=group.title,
            status=group.status,
            is_host=(group.host_user_id == viewer.id),
            items=resp_items,
            item_count=item_count,
            subtotal_amount=subtotal,
            delivery_fee=delivery_fee,
            tax_amount=tax_amount,
            total_amount=total,
            requires_high_value_confirm=(total > settings.high_value_order_threshold_inr),
            created_at=group.created_at,
            updated_at=group.updated_at,
        )

    def _load_group_by_code(self, code: str) -> GroupOrder:
        group = (
            self._db.execute(
                select(GroupOrder)
                .where(GroupOrder.share_code == code.strip().upper())
                .options(
                    joinedload(GroupOrder.host_user),
                    joinedload(GroupOrder.restaurant),
                    joinedload(GroupOrder.items).joinedload(GroupOrderItem.dish),
                )
            )
            .unique()
            .scalar_one_or_none()
        )
        if group is None:
            raise NotFoundError("Group order not found.", code="group_order_not_found")
        return group

    def create_group(self, *, user: User, payload: CreateGroupOrderRequest) -> GroupOrderResponse:
        restaurant = self._db.execute(
            select(Restaurant).where(Restaurant.id == payload.restaurant_id)
        ).scalar_one_or_none()
        if restaurant is None:
            raise NotFoundError("Restaurant not found.", code="restaurant_not_found")

        availability = check_restaurant_availability(
            is_open=restaurant.is_open,
            open_hours=restaurant.open_hours,
        )
        if not availability.is_available:
            raise ConflictError(
                f"Restaurant '{restaurant.name}' is currently unavailable ({availability.reason}).",
                code="restaurant_unavailable",
            )
        if user.profile is not None and not is_same_delivery_city(restaurant.city, user.profile.city):
            raise ConflictError(
                f"Restaurant '{restaurant.name}' in {restaurant.city} is outside your delivery city ({user.profile.city}).",
                code="outside_delivery_area",
            )

        share_code = _generate_share_code()
        while self._db.execute(select(GroupOrder.id).where(GroupOrder.share_code == share_code)).scalar_one_or_none():
            share_code = _generate_share_code()

        group = GroupOrder(
            share_code=share_code,
            host_user_id=user.id,
            restaurant_id=restaurant.id,
            city=restaurant.city,
            title=payload.title.strip() or f"{restaurant.name} Group Order",
            status="OPEN",
        )
        self._db.add(group)
        self._db.commit()
        return self._to_response(self._load_group_by_code(share_code), viewer=user)

    def list_groups(self, *, user: User) -> list[GroupOrderResponse]:
        hosted = set(
            self._db.execute(
                select(GroupOrder.id).where(GroupOrder.host_user_id == user.id)
            ).scalars().all()
        )
        joined = set(
            self._db.execute(
                select(GroupOrderItem.group_order_id).where(GroupOrderItem.added_by_user_id == user.id)
            ).scalars().all()
        )
        ids = hosted | joined
        if not ids:
            return []
        groups = (
            self._db.execute(
                select(GroupOrder)
                .where(GroupOrder.id.in_(ids))
                .options(
                    joinedload(GroupOrder.host_user),
                    joinedload(GroupOrder.restaurant),
                    joinedload(GroupOrder.items).joinedload(GroupOrderItem.dish),
                )
                .order_by(GroupOrder.created_at.desc())
                .limit(20)
            )
            .unique()
            .scalars()
            .all()
        )
        return [self._to_response(g, viewer=user) for g in groups]

    def get_group(self, *, user: User, code: str) -> GroupOrderResponse:
        return self._to_response(self._load_group_by_code(code), viewer=user)

    def add_item(
        self,
        *,
        user: User,
        code: str,
        payload: AddGroupItemRequest,
    ) -> GroupOrderResponse:
        group = self._load_group_by_code(code)
        if group.status != "OPEN":
            raise ConflictError("This group order is no longer open for new items.", code="group_order_closed")

        dish = self._db.execute(select(Dish).where(Dish.id == payload.dish_id)).scalar_one_or_none()
        if dish is None or dish.restaurant_id != group.restaurant_id:
            raise DomainValidationError(
                "Only dishes from this group order's restaurant can be added.",
                code="group_restaurant_mismatch",
            )
        availability = check_restaurant_availability(
            is_open=group.restaurant.is_open,
            open_hours=group.restaurant.open_hours,
        )
        if not availability.is_available:
            raise ConflictError(
                f"Restaurant '{group.restaurant.name}' is currently unavailable ({availability.reason}).",
                code="restaurant_unavailable",
            )

        # Validate strictly against the participant's OWN diet and allergens.
        if user.profile is not None:
            eligibility = check_dish_model_eligibility(
                dish,
                user_diet=user.profile.diet,
                user_allergens=user.profile.allergens,
            )
            if not eligibility.eligible:
                raise DomainValidationError(
                    eligibility.message or "Dish violates your dietary or allergen preferences.",
                    code=eligibility.reason_code or "diet_or_allergen_violation",
                    details={"conflicting_allergens": list(eligibility.conflicting_allergens)},
                )

        existing = next(
            (i for i in group.items if i.added_by_user_id == user.id and i.dish_id == dish.id),
            None,
        )
        if existing is not None:
            next_qty = existing.quantity + payload.quantity
            if next_qty > 20:
                raise DomainValidationError("Maximum quantity per dish in a group order is 20.", code="invalid_quantity")
            existing.quantity = next_qty
            existing.unit_price_snapshot = dish.price
        else:
            self._db.add(
                GroupOrderItem(
                    group_order_id=group.id,
                    added_by_user_id=user.id,
                    added_by_name=_display_name_for(user, payload.display_name),
                    dish_id=dish.id,
                    quantity=payload.quantity,
                    unit_price_snapshot=dish.price,
                )
            )
        self._db.commit()
        return self._to_response(self._load_group_by_code(code), viewer=user)

    def remove_item(self, *, user: User, code: str, item_id: uuid.UUID) -> GroupOrderResponse:
        group = self._load_group_by_code(code)
        if group.status != "OPEN":
            raise ConflictError("This group order is no longer open for edits.", code="group_order_closed")
        item = next((i for i in group.items if i.id == item_id), None)
        if item is None:
            raise NotFoundError("Group order item not found.", code="group_item_not_found")
        if item.added_by_user_id != user.id and group.host_user_id != user.id:
            raise ForbiddenError("Only the item owner or group host can remove this item.", code="forbidden")
        self._db.delete(item)
        self._db.commit()
        return self._to_response(self._load_group_by_code(code), viewer=user)

    def load_into_host_cart(self, *, user: User, code: str) -> GroupCheckoutResponse:
        group = self._load_group_by_code(code)
        if group.host_user_id != user.id:
            raise ForbiddenError("Only the group order host can load items into checkout.", code="forbidden")
        if not group.items:
            raise DomainValidationError("Cannot checkout an empty group order.", code="empty_group_order")

        cart_svc = CartService(self._db)
        cart_svc.clear_cart(user=user)

        added_count = 0
        skipped: list[GroupCheckoutSkippedItem] = []
        for item in group.items:
            try:
                cart_svc.add_item(
                    user=user,
                    payload=AddCartItemRequest(dish_id=item.dish_id, quantity=item.quantity),
                )
                added_count += item.quantity
            except Exception as exc:
                skipped.append(
                    GroupCheckoutSkippedItem(
                        dish_id=item.dish_id,
                        dish_name=item.dish.name if item.dish else item.dish_id,
                        added_by_name=item.added_by_name,
                        reason=getattr(exc, "message", str(exc)),
                    )
                )

        if added_count > 0:
            group.status = "LOADED_TO_CART"
            self._db.commit()

        return GroupCheckoutResponse(
            group_status=group.status,
            cart=cart_svc.get_cart(user=user),
            added_count=added_count,
            skipped=skipped,
        )
