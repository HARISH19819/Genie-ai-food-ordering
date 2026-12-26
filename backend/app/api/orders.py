"""Order preview, placement, tracking, and cancellation HTTP routes (``/api/orders/*``)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_checkout_service,
    get_current_user,
    get_order_service,
)
from app.core.database import get_db
from app.core.exceptions import ConflictError
from app.models import User
from app.schemas.cart import AddCartItemRequest
from app.schemas.common import ErrorDetail
from app.schemas.group_order import ReorderRequest, ReorderResponse, ReorderSkippedItem
from app.schemas.order import (
    CancelOrderRequest,
    OrderListResponse,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    OrderTrackResponse,
    PlaceOrderRequest,
)
from app.services.cart_service import CartService
from app.services.checkout_service import CheckoutService
from app.services.order_service import OrderService

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Preview cart checkout and issue single-use confirmation",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        409: {"model": ErrorDetail, "description": "Restaurant is unavailable."},
        422: {"model": ErrorDetail, "description": "Empty cart or diet/allergen violation."},
    },
)
def preview_order(
    payload: OrderPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    checkout_service: Annotated[CheckoutService, Depends(get_checkout_service)],
) -> OrderPreviewResponse:
    """Revalidate cart rules, compute taxes/delivery/ETA, and persist a short-lived confirmation snapshot."""
    return checkout_service.preview_order(user=current_user, payload=payload)


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Place an order from a valid preview confirmation",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        403: {"model": ErrorDetail, "description": "Confirmation belongs to another user."},
        404: {"model": ErrorDetail, "description": "Confirmation not found."},
        409: {"model": ErrorDetail, "description": "Expired/consumed/invalidated confirmation, price change, unavailable restaurant, or missing high-value confirmation."},
        422: {"model": ErrorDetail, "description": "Updated profile diet/allergen violation."},
    },
)
def place_order(
    payload: PlaceOrderRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderResponse:
    """Atomically verify confirmation, create order snapshot, consume confirmation, and clear cart."""
    return order_service.place_order(user=current_user, payload=payload)


@router.get(
    "",
    response_model=OrderListResponse,
    status_code=status.HTTP_200_OK,
    summary="List the authenticated user's orders",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def list_orders(
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort: str = Query(default="newest", pattern="^(newest|oldest)$"),
) -> OrderListResponse:
    """Return paginated orders belonging exclusively to the authenticated user."""
    return order_service.list_orders(
        user=current_user,
        page=page,
        page_size=page_size,
        newest_first=(sort == "newest"),
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Get full details for a single order",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Order not found for this user."},
    },
)
def get_order(
    order_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderResponse:
    """Return an owned order with immutable items and status history."""
    return order_service.get_order(user=current_user, order_id=order_id)


@router.get(
    "/{order_id}/track",
    response_model=OrderTrackResponse,
    status_code=status.HTTP_200_OK,
    summary="Track an order's simulated lifecycle status",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Order not found for this user."},
    },
)
def track_order(
    order_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderTrackResponse:
    """Return current status, simulated progression history, ETA, and delivery coordinates."""
    return order_service.track_order(user=current_user, order_id=order_id)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel an order within permitted states and window",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Order not found for this user."},
        409: {"model": ErrorDetail, "description": "Order already cancelled, delivered, in preparation, or past cancellation cutoff."},
    },
)
def cancel_order(
    order_id: uuid.UUID,
    payload: CancelOrderRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderResponse:
    """Cancel an owned order while in PLACED or ACCEPTED status within the configured cutoff window."""
    return order_service.cancel_order(user=current_user, order_id=order_id, payload=payload)


@router.post(
    "/{order_id}/reorder",
    response_model=ReorderResponse,
    status_code=status.HTTP_200_OK,
    summary="Re-add items from a past order using live prices, open hours, and current diet/allergens",
)
def reorder_order(
    order_id: uuid.UUID,
    payload: ReorderRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
    db: Annotated[Session, Depends(get_db)],
) -> ReorderResponse:
    """Revalidate every historical dish against live catalog, open hours, city, diet, and allergens."""
    past = order_service.get_order(user=current_user, order_id=order_id)
    cart_svc = CartService(db)
    existing_cart = cart_svc.get_cart(user=current_user)

    if (
        existing_cart.restaurant_id is not None
        and existing_cart.restaurant_id != past.restaurant_id
    ):
        if not payload.replace_cart:
            raise ConflictError(
                "Your cart contains items from another restaurant. Clear it or pass replace_cart=true to reorder.",
                code="cross_restaurant_cart_conflict",
            )
        cart_svc.clear_cart(user=current_user)

    added_count = 0
    skipped: list[ReorderSkippedItem] = []
    for item in past.items:
        try:
            cart_svc.add_item(
                user=current_user,
                payload=AddCartItemRequest(dish_id=item.dish_id, quantity=item.quantity),
            )
            added_count += item.quantity
        except Exception as exc:
            skipped.append(
                ReorderSkippedItem(
                    dish_id=item.dish_id,
                    dish_name=item.dish_name_snapshot,
                    reason=getattr(exc, "message", str(exc)),
                )
            )

    return ReorderResponse(
        cart=cart_svc.get_cart(user=current_user),
        added_count=added_count,
        skipped=skipped,
    )
