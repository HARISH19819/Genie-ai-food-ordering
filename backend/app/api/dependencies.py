"""Reusable FastAPI dependencies for database sessions, auth, and services."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import AuthenticationError
from app.models import User
from app.services.auth_service import AuthService
from app.services.cart_service import CartService
from app.services.checkout_service import CheckoutService
from app.services.menu_service import MenuService
from app.services.order_service import OrderService
from app.services.profile_service import ProfileService
from app.services.restaurant_service import RestaurantService

bearer_scheme = HTTPBearer(auto_error=False)


def get_auth_service(db: Annotated[Session, Depends(get_db)]) -> AuthService:
    return AuthService(db)


def get_profile_service(db: Annotated[Session, Depends(get_db)]) -> ProfileService:
    return ProfileService(db)


def get_restaurant_service(db: Annotated[Session, Depends(get_db)]) -> RestaurantService:
    return RestaurantService(db)


def get_menu_service(db: Annotated[Session, Depends(get_db)]) -> MenuService:
    return MenuService(db)


def get_cart_service(db: Annotated[Session, Depends(get_db)]) -> CartService:
    return CartService(db)


def get_checkout_service(db: Annotated[Session, Depends(get_db)]) -> CheckoutService:
    return CheckoutService(db)


def get_order_service(db: Annotated[Session, Depends(get_db)]) -> OrderService:
    return OrderService(db)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> User:
    """Validate the Authorization Bearer JWT and return the active user."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Missing bearer authorization token.", code="missing_token")
    return auth_service.get_user_from_token(credentials.credentials)
