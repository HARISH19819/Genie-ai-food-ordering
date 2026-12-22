"""Order preview, placement, tracking, and cancellation HTTP routes (``/api/orders/*``)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import (
    get_checkout_service,
    get_current_user,
    get_order_service,
)
from app.models import User
from app.schemas.common import ErrorDetail
from app.schemas.order import (
    CancelOrderRequest,
    OrderListResponse,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    OrderTrackResponse,
    PlaceOrderRequest,
)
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
