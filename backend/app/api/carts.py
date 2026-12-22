"""Authenticated shopping cart HTTP routes (``/api/cart/*``)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_cart_service, get_current_user
from app.models import User
from app.schemas.cart import AddCartItemRequest, CartResponse, UpdateCartItemRequest
from app.schemas.common import ErrorDetail
from app.services.cart_service import CartService

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get(
    "",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
    summary="View the authenticated user's cart",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def get_cart(
    current_user: Annotated[User, Depends(get_current_user)],
    cart_service: Annotated[CartService, Depends(get_cart_service)],
) -> CartResponse:
    """Return the user's cart with authoritative DB prices, charges, and estimated total."""
    return cart_service.get_cart(user=current_user)


@router.post(
    "/items",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
    summary="Add a dish to the cart",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Dish not found."},
        409: {"model": ErrorDetail, "description": "Cross-restaurant conflict or unavailable restaurant."},
        422: {"model": ErrorDetail, "description": "Diet/allergen violation (includes safe alternatives) or invalid quantity."},
    },
)
def add_cart_item(
    payload: AddCartItemRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    cart_service: Annotated[CartService, Depends(get_cart_service)],
) -> CartResponse:
    """Validate eligibility, availability, and single-restaurant cart rules; increment quantity if dish already present."""
    return cart_service.add_item(user=current_user, payload=payload)


@router.patch(
    "/items/{item_id}",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
    summary="Update cart item quantity",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Cart item not found for this user."},
    },
)
def update_cart_item(
    item_id: uuid.UUID,
    payload: UpdateCartItemRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    cart_service: Annotated[CartService, Depends(get_cart_service)],
) -> CartResponse:
    """Update quantity of an owned cart item and invalidate pending confirmations."""
    return cart_service.update_item(user=current_user, item_id=item_id, payload=payload)


@router.delete(
    "/items/{item_id}",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
    summary="Remove an item from the cart",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Cart item not found for this user."},
    },
)
def remove_cart_item(
    item_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    cart_service: Annotated[CartService, Depends(get_cart_service)],
) -> CartResponse:
    """Remove an owned cart item and invalidate pending confirmations."""
    return cart_service.remove_item(user=current_user, item_id=item_id)


@router.delete(
    "",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
    summary="Clear the authenticated user's cart",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def clear_cart(
    current_user: Annotated[User, Depends(get_current_user)],
    cart_service: Annotated[CartService, Depends(get_cart_service)],
) -> CartResponse:
    """Remove all items from the user's cart and invalidate pending confirmations."""
    return cart_service.clear_cart(user=current_user)
