"""Authentication and automated evaluation-token business service."""

from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AuthenticationError, ConflictError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.models import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    AuthMeResponse,
    AuthTokenResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    SignupRequest,
)
from app.services.location_service import normalize_supported_city


class AuthService:
    """Handles user signup, login, JWT verification, and eval user creation."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    def signup(self, payload: SignupRequest) -> AuthTokenResponse:
        """Register a standard user account, profile, and cart, returning a JWT."""
        validate_password_strength(payload.password)
        canonical_city = normalize_supported_city(payload.city)

        if self._users.get_by_email(payload.email) is not None:
            raise ConflictError(
                "An account with this email already exists.",
                code="email_already_exists",
            )

        password_hash = hash_password(payload.password)
        try:
            user = self._users.create_user_with_profile_and_cart(
                email=payload.email,
                password_hash=password_hash,
                full_name=payload.full_name,
                is_eval_user=False,
                diet=payload.diet.value,
                allergens=payload.allergens,
                city=canonical_city,
                default_budget=payload.default_budget,
                address_line=payload.address_line,
            )
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise ConflictError(
                "An account with this email already exists.",
                code="email_already_exists",
            ) from exc

        token, expires_in = create_access_token(user_id=user.id, is_eval_user=False)
        return AuthTokenResponse(access_token=token, token_type="bearer", expires_in=expires_in)

    def login(self, payload: LoginRequest) -> AuthTokenResponse:
        """Authenticate a standard user by email and password and return a JWT."""
        user = self._users.get_by_email(payload.email)
        if user is None or user.is_eval_user or not user.password_hash:
            raise AuthenticationError(
                "Invalid email or password.",
                code="invalid_credentials",
            )
        if not user.is_active:
            raise AuthenticationError(
                "Account is inactive.",
                code="account_inactive",
            )
        if not verify_password(payload.password, user.password_hash):
            raise AuthenticationError(
                "Invalid email or password.",
                code="invalid_credentials",
            )

        token, expires_in = create_access_token(user_id=user.id, is_eval_user=False)
        return AuthTokenResponse(access_token=token, token_type="bearer", expires_in=expires_in)

    def create_eval_token(self, payload: EvalTokenRequest) -> EvalTokenResponse:
        """Create a fresh ephemeral evaluation user + profile and return a bearer JWT.

        Evaluation users intentionally omit email, password, and delivery address.
        They receive the deterministic city-centroid fallback when ETA calculation
        runs in the commerce backend.
        """
        canonical_city = normalize_supported_city(payload.city)
        user = self._users.create_user_with_profile_and_cart(
            email=None,
            password_hash=None,
            full_name=None,
            is_eval_user=True,
            diet=payload.diet.value,
            allergens=payload.allergens,
            city=canonical_city,
            default_budget=payload.budget,
            address_line=None,
            delivery_lat=None,
            delivery_lng=None,
        )
        self._db.commit()

        token, _expires_in = create_access_token(user_id=user.id, is_eval_user=True)
        return EvalTokenResponse(token=token)

    def get_user_from_token(self, token: str) -> User:
        """Decode a bearer JWT and return the active backing ``User`` record."""
        claims = decode_access_token(token)
        user = self._users.get_by_id(claims.user_id, include_profile=True)
        if user is None or not user.is_active:
            raise AuthenticationError(
                "User associated with token was not found or is inactive.",
                code="invalid_token_user",
            )
        return user

    @staticmethod
    def to_me_response(user: User) -> AuthMeResponse:
        """Serialize a ``User`` ORM model without sensitive fields."""
        return AuthMeResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            is_active=user.is_active,
            is_eval_user=user.is_eval_user,
        )


def resolve_user_id_from_token(token: str) -> uuid.UUID:
    """Helper returning only the verified user UUID from a bearer JWT."""
    return decode_access_token(token).user_id
