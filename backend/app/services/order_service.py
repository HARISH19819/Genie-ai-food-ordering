"""Order placement, tracking, cancellation, and internal lifecycle simulator."""

from __future__ import annotations

import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.commerce.eligibility import check_dish_model_eligibility
from app.commerce.pricing import quantize_money
from app.core.config import get_settings
from app.core.constants import (
    ALLOWED_ORDER_TRANSITIONS,
    ConfirmationStatus,
    DeliveryLocationSource,
    OrderActorType,
    OrderStatus,
    VegType,
)
from app.core.exceptions import (
    ConflictError,
    DomainValidationError,
    ForbiddenError,
    NotFoundError,
)
from app.models import Order, OrderItem, OrderStatusEvent, User
from app.repositories.cart_repository import CartRepository
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.order_repository import OrderRepository
from app.schemas.common import PaginatedMeta
from app.schemas.order import (
    CancelOrderRequest,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
    OrderStatusEventResponse,
    OrderTrackResponse,
    PlaceOrderRequest,
)
from app.services.checkout_service import hash_confirmation_id
from app.services.delivery_service import (
    check_restaurant_availability,
    is_same_delivery_city,
)

CANCELLABLE_STATUSES = frozenset({OrderStatus.PLACED, OrderStatus.ACCEPTED})
SIMULATOR_NEXT_STATUS: dict[OrderStatus, OrderStatus] = {
    OrderStatus.PLACED: OrderStatus.ACCEPTED,
    OrderStatus.ACCEPTED: OrderStatus.PREPARING,
    OrderStatus.PREPARING: OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.OUT_FOR_DELIVERY: OrderStatus.DELIVERED,
}
_SIMULATED_MILESTONES: tuple[tuple[OrderStatus, float, str], ...] = (
    (OrderStatus.ACCEPTED, 0.10, "Simulated update: Restaurant accepted your order."),
    (OrderStatus.PREPARING, 0.25, "Simulated update: Kitchen is preparing your order."),
    (OrderStatus.OUT_FOR_DELIVERY, 0.65, "Simulated update: Order is out for delivery."),
    (OrderStatus.DELIVERED, 1.00, "Simulated update: Order delivered at expected delivery time."),
)
_LIFECYCLE_INDEX: dict[OrderStatus, int] = {
    OrderStatus.PLACED: 0,
    OrderStatus.ACCEPTED: 1,
    OrderStatus.PREPARING: 2,
    OrderStatus.OUT_FOR_DELIVERY: 3,
    OrderStatus.DELIVERED: 4,
}


def compute_simulated_milestones(
    created_at: datetime,
    eta_minutes: int,
) -> list[tuple[OrderStatus, datetime, str]]:
    """Return deterministic, monotonically ordered simulated status milestones from ETA."""
    base = _as_utc(created_at)
    total_seconds = max(60.0, float(max(eta_minutes, 1)) * 60.0)
    prev_ts = base
    milestones: list[tuple[OrderStatus, datetime, str]] = []
    for status, fraction, note in _SIMULATED_MILESTONES:
        ts = base + timedelta(seconds=total_seconds * fraction)
        if ts <= prev_ts:
            ts = prev_ts + timedelta(seconds=1)
        prev_ts = ts
        milestones.append((status, ts, note))
    return milestones


def _as_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive datetimes back to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _generate_order_number(now: datetime) -> str:
    stamp = now.strftime("%Y%m%d")
    suffix = secrets.token_hex(3).upper()
    return f"GEN-{stamp}-{suffix}"


class OrderService:
    """Executes atomic order placement, tracking, cancellation, and simulation."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._orders = OrderRepository(db)
        self._carts = CartRepository(db)
        self._catalog = CatalogRepository(db)

    @staticmethod
    def _serialize_order(order: Order) -> OrderResponse:
        return OrderResponse(
            id=order.id,
            order_number=order.order_number,
            user_id=order.user_id,
            restaurant_id=order.restaurant_id,
            restaurant_name=order.restaurant.name if order.restaurant is not None else None,
            status=OrderStatus(order.status),
            currency=order.currency,
            subtotal_amount=order.subtotal_amount,
            delivery_fee=order.delivery_fee,
            tax_amount=order.tax_amount,
            total_amount=order.total_amount,
            eta_minutes=order.eta_minutes,
            delivery_address=order.delivery_address,
            delivery_lat=order.delivery_lat,
            delivery_lng=order.delivery_lng,
            delivery_source=DeliveryLocationSource(order.delivery_source),
            high_value_confirmed=order.high_value_confirmed,
            cancelled_at=_as_utc(order.cancelled_at) if order.cancelled_at is not None else None,
            cancellation_reason=order.cancellation_reason,
            created_at=_as_utc(order.created_at),
            updated_at=_as_utc(order.updated_at),
            items=[
                OrderItemResponse(
                    id=i.id,
                    dish_id=i.dish_id,
                    dish_name_snapshot=i.dish_name_snapshot,
                    veg_type_snapshot=VegType(i.veg_type_snapshot),
                    jain_friendly_snapshot=i.jain_friendly_snapshot,
                    allergens_snapshot=list(i.allergens_snapshot),
                    quantity=i.quantity,
                    unit_price=i.unit_price,
                    line_total=i.line_total,
                )
                for i in order.items
            ],
            status_events=[
                OrderStatusEventResponse(
                    id=ev.id,
                    from_status=OrderStatus(ev.from_status) if ev.from_status else None,
                    to_status=OrderStatus(ev.to_status),
                    actor_type=OrderActorType(ev.actor_type),
                    note=ev.note,
                    created_at=_as_utc(ev.created_at),
                )
                for ev in sorted(order.status_events, key=lambda e: _as_utc(e.created_at))
            ],
        )

    def place_order(
        self,
        *,
        user: User,
        payload: PlaceOrderRequest,
        now: datetime | None = None,
    ) -> OrderResponse:
        current_time = now or datetime.now(timezone.utc)
        token_hash = hash_confirmation_id(payload.confirmation_id)

        confirmation = self._orders.get_confirmation_by_token_hash(token_hash, for_update=True)
        if confirmation is None:
            raise NotFoundError("Order confirmation not found.", code="confirmation_not_found")
        if confirmation.user_id != user.id:
            raise ForbiddenError(
                "Order confirmation does not belong to the authenticated user.",
                code="confirmation_forbidden",
            )
        if confirmation.status == ConfirmationStatus.CONSUMED.value:
            raise ConflictError(
                "Order confirmation has already been used.",
                code="confirmation_consumed",
            )
        if confirmation.status == ConfirmationStatus.INVALIDATED.value:
            raise ConflictError(
                "Order confirmation was invalidated because your cart changed. Please preview again.",
                code="confirmation_invalidated",
            )
        if confirmation.status == ConfirmationStatus.EXPIRED.value or current_time >= _as_utc(confirmation.expires_at):
            confirmation.status = ConfirmationStatus.EXPIRED.value
            self._db.commit()
            raise ConflictError(
                "Order confirmation has expired. Please preview your order again.",
                code="confirmation_expired",
            )

        if confirmation.requires_high_value_confirm and not payload.high_value_confirmed:
            raise ConflictError(
                "This order exceeds INR 2,000.00 and requires explicit confirmation "
                "(high_value_confirmed=true).",
                code="high_value_confirmation_required",
                details={"total_amount": str(confirmation.total_amount)},
            )

        cart = self._carts.get_user_cart(user.id, for_update=True)
        if cart is None or not cart.items:
            raise ConflictError("Cart is empty. Cannot place order.", code="empty_cart")
        if cart.id != confirmation.cart_id or cart.version != confirmation.cart_version:
            confirmation.status = ConfirmationStatus.INVALIDATED.value
            confirmation.invalidated_reason = "cart_version_mismatch"
            self._db.commit()
            raise ConflictError(
                "Cart has changed since order preview. Please preview your order again.",
                code="confirmation_invalidated",
            )

        restaurant = self._catalog.get_restaurant_by_id(confirmation.restaurant_id)
        if restaurant is None:
            raise ConflictError("Restaurant no longer exists.", code="restaurant_unavailable")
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

        # Verify current DB prices match confirmed snapshot (never silently charge a changed price).
        snapshot_by_dish = {
            str(entry["dish_id"]): entry for entry in (confirmation.items_snapshot or [])
        }
        order_items: list[OrderItem] = []

        for cart_item in cart.items:
            dish = cart_item.dish
            if dish.restaurant_id != restaurant.id:
                raise ConflictError("Cart restaurant mismatch.", code="cart_inconsistent")

            if profile is not None:
                eligibility = check_dish_model_eligibility(
                    dish,
                    user_diet=profile.diet,
                    user_allergens=profile.allergens,
                )
                if not eligibility.eligible:
                    raise DomainValidationError(
                        eligibility.message or "Dish violates your dietary preferences.",
                        code=eligibility.reason_code or "diet_or_allergen_violation",
                        details={
                            "dish_id": dish.id,
                            "conflicting_allergens": list(eligibility.conflicting_allergens),
                        },
                    )

            snap = snapshot_by_dish.get(dish.id)
            if snap is None:
                raise ConflictError(
                    "Order preview snapshot does not match current cart items.",
                    code="confirmation_invalidated",
                )

            current_price = quantize_money(Decimal(dish.price))
            snapshot_price = quantize_money(Decimal(str(snap["unit_price"])))
            if current_price != snapshot_price:
                confirmation.status = ConfirmationStatus.INVALIDATED.value
                confirmation.invalidated_reason = "price_changed"
                self._db.commit()
                raise ConflictError(
                    f"Price for '{dish.name}' changed since preview "
                    f"(preview INR {snapshot_price}, current INR {current_price}). "
                    "Please preview your order again.",
                    code="price_changed",
                    details={"dish_id": dish.id},
                )

            line_total = quantize_money(snapshot_price * int(snap["quantity"]))
            order_items.append(
                OrderItem(
                    dish_id=dish.id,
                    dish_name_snapshot=str(snap["dish_name"]),
                    veg_type_snapshot=str(snap["veg_type"]),
                    jain_friendly_snapshot=bool(snap["jain_friendly"]),
                    allergens_snapshot=list(snap["allergens"]),  # type: ignore[arg-type]
                    quantity=int(snap["quantity"]),
                    unit_price=snapshot_price,
                    line_total=line_total,
                    created_at=current_time,
                )
            )

        if confirmation.requires_high_value_confirm and payload.high_value_confirmed:
            confirmation.high_value_confirmed_at = current_time

        confirmation.status = ConfirmationStatus.CONSUMED.value
        confirmation.consumed_at = current_time

        order = Order(
            order_number=_generate_order_number(current_time),
            user_id=user.id,
            restaurant_id=restaurant.id,
            confirmation_id=confirmation.id,
            status=OrderStatus.PLACED.value,
            currency="INR",
            subtotal_amount=confirmation.subtotal_amount,
            delivery_fee=confirmation.delivery_fee,
            tax_amount=confirmation.tax_amount,
            total_amount=confirmation.total_amount,
            eta_minutes=confirmation.eta_minutes,
            delivery_address=confirmation.delivery_address,
            delivery_lat=confirmation.delivery_lat,
            delivery_lng=confirmation.delivery_lng,
            delivery_source=confirmation.delivery_source,
            high_value_confirmed=bool(confirmation.requires_high_value_confirm and payload.high_value_confirmed),
            created_at=current_time,
            updated_at=current_time,
        )
        initial_event = OrderStatusEvent(
            from_status=None,
            to_status=OrderStatus.PLACED.value,
            actor_type=OrderActorType.USER.value,
            note="Order placed from verified confirmation snapshot.",
            created_at=current_time,
        )

        try:
            self._orders.create_order_with_items_and_event(
                order=order,
                items=order_items,
                initial_event=initial_event,
            )
            self._carts.clear_items(cart)
            self._carts.bump_version_and_invalidate_confirmations(cart, reason="order_placed")
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise ConflictError(
                "Duplicate or concurrent order placement detected for this confirmation.",
                code="duplicate_order_attempt",
            ) from exc

        placed = self._orders.get_order_by_id_for_user(order_id=order.id, user_id=user.id)
        assert placed is not None
        return self._serialize_order(placed)

    def _sync_simulated_progress(self, orders: list[Order], *, now: datetime | None = None) -> bool:
        """Advance active orders through any due ETA-based simulated milestones.

        Never touches ``CANCELLED`` or ``DELIVERED`` orders. Returns True when at
        least one order was updated and committed.
        """
        current_time = _as_utc(now) if now is not None else datetime.now(timezone.utc)
        changed = False
        for order in orders:
            current_status = OrderStatus(order.status)
            if current_status in {OrderStatus.CANCELLED, OrderStatus.DELIVERED}:
                continue
            current_idx = _LIFECYCLE_INDEX[current_status]
            milestones = compute_simulated_milestones(order.created_at, order.eta_minutes)
            for target_status, due_at, note in milestones:
                if _LIFECYCLE_INDEX[target_status] <= current_idx:
                    continue
                if current_time < due_at:
                    break
                if target_status not in ALLOWED_ORDER_TRANSITIONS[current_status]:
                    break
                ev = OrderStatusEvent(
                    order_id=order.id,
                    from_status=current_status.value,
                    to_status=target_status.value,
                    actor_type=OrderActorType.SYSTEM.value,
                    note=note,
                    created_at=due_at,
                )
                self._db.add(ev)
                order.status_events.append(ev)
                order.status = target_status.value
                order.updated_at = due_at
                current_status = target_status
                current_idx = _LIFECYCLE_INDEX[target_status]
                changed = True
        if changed:
            self._db.commit()
        return changed

    def list_orders(
        self,
        *,
        user: User,
        page: int = 1,
        page_size: int = 20,
        newest_first: bool = True,
        now: datetime | None = None,
    ) -> OrderListResponse:
        offset = (page - 1) * page_size
        orders, total = self._orders.list_orders_for_user(
            user_id=user.id,
            limit=page_size,
            offset=offset,
            newest_first=newest_first,
        )
        if self._sync_simulated_progress(orders, now=now):
            orders, total = self._orders.list_orders_for_user(
                user_id=user.id,
                limit=page_size,
                offset=offset,
                newest_first=newest_first,
            )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return OrderListResponse(
            items=[self._serialize_order(o) for o in orders],
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            meta=PaginatedMeta(total=total, limit=page_size, offset=offset),
        )

    def get_order(
        self,
        *,
        user: User,
        order_id: uuid.UUID,
        now: datetime | None = None,
    ) -> OrderResponse:
        order = self._orders.get_order_by_id_for_user(order_id=order_id, user_id=user.id)
        if order is None:
            raise NotFoundError("Order not found.", code="order_not_found")
        if self._sync_simulated_progress([order], now=now):
            order = self._orders.get_order_by_id_for_user(order_id=order_id, user_id=user.id)
            assert order is not None
        return self._serialize_order(order)

    def track_order(
        self,
        *,
        user: User,
        order_id: uuid.UUID,
        now: datetime | None = None,
    ) -> OrderTrackResponse:
        order = self._orders.get_order_by_id_for_user(order_id=order_id, user_id=user.id)
        if order is None:
            raise NotFoundError("Order not found.", code="order_not_found")
        if self._sync_simulated_progress([order], now=now):
            order = self._orders.get_order_by_id_for_user(order_id=order_id, user_id=user.id)
            assert order is not None
        resp = self._serialize_order(order)
        latest = (
            resp.status_events[-1].created_at if resp.status_events else resp.updated_at
        )
        return OrderTrackResponse(
            order_id=resp.id,
            order_number=resp.order_number,
            restaurant_id=resp.restaurant_id,
            restaurant_name=resp.restaurant_name,
            current_status=resp.status,
            latest_update_at=latest,
            eta_minutes=resp.eta_minutes,
            delivery_address=resp.delivery_address,
            delivery_lat=resp.delivery_lat,
            delivery_lng=resp.delivery_lng,
            delivery_source=resp.delivery_source,
            is_simulated=True,
            status_history=resp.status_events,
        )

    def cancel_order(
        self,
        *,
        user: User,
        order_id: uuid.UUID,
        payload: CancelOrderRequest,
        now: datetime | None = None,
    ) -> OrderResponse:
        settings = get_settings()
        current_time = now or datetime.now(timezone.utc)

        order = self._orders.get_order_by_id_for_user(
            order_id=order_id,
            user_id=user.id,
            for_update=True,
        )
        if order is None:
            raise NotFoundError("Order not found.", code="order_not_found")

        current_status = OrderStatus(order.status)
        if current_status == OrderStatus.CANCELLED:
            raise ConflictError("Order is already cancelled.", code="already_cancelled")
        if current_status == OrderStatus.DELIVERED:
            raise ConflictError(
                "Delivered orders cannot be cancelled.",
                code="cannot_cancel_delivered",
            )
        if current_status not in CANCELLABLE_STATUSES:
            raise ConflictError(
                f"Orders in '{current_status.value}' status cannot be cancelled. "
                "Cancellation is allowed only while PLACED or ACCEPTED.",
                code="cancellation_not_allowed",
            )

        cutoff = _as_utc(order.created_at) + timedelta(minutes=settings.order_cancel_cutoff_minutes)
        if current_time > cutoff:
            raise ConflictError(
                f"Cancellation window ({settings.order_cancel_cutoff_minutes} minutes) has expired.",
                code="cancellation_window_expired",
            )

        reason = payload.reason or "Cancelled by user."
        order.status = OrderStatus.CANCELLED.value
        order.cancelled_at = current_time
        order.cancellation_reason = reason
        order.updated_at = current_time

        event = OrderStatusEvent(
            order_id=order.id,
            from_status=current_status.value,
            to_status=OrderStatus.CANCELLED.value,
            actor_type=OrderActorType.USER.value,
            note=reason,
            created_at=current_time,
        )
        self._db.add(event)
        self._db.commit()

        refreshed = self._orders.get_order_by_id_for_user(order_id=order.id, user_id=user.id)
        assert refreshed is not None
        return self._serialize_order(refreshed)

    def advance_order_status_simulated(
        self,
        *,
        order_id: uuid.UUID,
        actor_type: OrderActorType = OrderActorType.SYSTEM,
        note: str | None = None,
        now: datetime | None = None,
    ) -> OrderResponse:
        """Internal/test-only deterministic lifecycle simulator (one forward step).

        Never exposed directly to customer-facing APIs. Enforces strictly valid
        transitions along PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.
        """
        current_time = now or datetime.now(timezone.utc)
        order = self._orders.get_order_by_id_internal(order_id, for_update=True)
        if order is None:
            raise NotFoundError("Order not found.", code="order_not_found")

        current_status = OrderStatus(order.status)
        next_status = SIMULATOR_NEXT_STATUS.get(current_status)
        if next_status is None or next_status not in ALLOWED_ORDER_TRANSITIONS[current_status]:
            raise ConflictError(
                f"Order in terminal status '{current_status.value}' cannot advance further.",
                code="invalid_order_transition",
            )

        order.status = next_status.value
        order.updated_at = current_time
        self._db.add(
            OrderStatusEvent(
                order_id=order.id,
                from_status=current_status.value,
                to_status=next_status.value,
                actor_type=actor_type.value,
                note=note or f"Simulated transition to {next_status.value}.",
                created_at=current_time,
            )
        )
        self._db.commit()

        refreshed = self._orders.get_order_by_id_internal(order.id)
        assert refreshed is not None
        return self._serialize_order(refreshed)
