"""Authentication HTTP routes (``/api/auth/*``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_auth_service, get_current_user
from app.models import User
from app.schemas.auth import (
    AuthMeResponse,
    AuthTokenResponse,
    LoginRequest,
    SignupRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/signup",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account and profile",
)
def signup(
    payload: SignupRequest,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthTokenResponse:
    """Create a standard user account, profile, and cart, returning a bearer JWT."""
    return auth_service.signup(payload)


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate with email and password",
)
def login(
    payload: LoginRequest,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthTokenResponse:
    """Verify credentials and return a bearer JWT."""
    return auth_service.login(payload)


@router.get(
    "/me",
    response_model=AuthMeResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the currently authenticated user",
)
def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> AuthMeResponse:
    """Return safe identity metadata for the authenticated bearer token."""
    return AuthService.to_me_response(current_user)
