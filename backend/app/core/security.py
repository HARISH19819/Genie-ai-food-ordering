"""Password hashing (Argon2id), password policy, and JWT utilities.

Uses ``argon2-cffi`` for OWASP-recommended Argon2id password hashing and
``PyJWT`` for signed bearer tokens shared by standard users, automated
evaluation tokens, and future MCP requests.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, DomainValidationError

_password_hasher = PasswordHasher()


@dataclass(frozen=True)
class TokenPayload:
    """Verified bearer JWT claims."""

    user_id: uuid.UUID
    is_eval_user: bool
    token_type: str
    issued_at: datetime
    expires_at: datetime


def validate_password_strength(password: str) -> None:
    """Enforce baseline strong-password requirements on signup."""
    errors: list[str] = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if not any(ch.isalpha() for ch in password):
        errors.append("Password must contain at least one letter.")
    if not any(ch.isdigit() for ch in password):
        errors.append("Password must contain at least one digit.")
    if errors:
        raise DomainValidationError(
            "Password does not meet strength requirements.",
            code="weak_password",
            details={"requirements": errors},
        )


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password with Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _get_signing_secret() -> str:
    secret = get_settings().jwt_secret_key
    if not secret or len(secret) < 16 or secret.startswith("CHANGE_ME"):
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured securely. Set a strong secret in .env."
        )
    return secret


def create_access_token(
    *,
    user_id: uuid.UUID,
    is_eval_user: bool = False,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    """Create a signed JWT bearer token and return ``(token, expires_in_seconds)``."""
    settings = get_settings()
    secret = _get_signing_secret()

    ttl_minutes = (
        expires_minutes
        if expires_minutes is not None
        else (
            settings.eval_token_expire_minutes
            if is_eval_user
            else settings.jwt_access_token_expire_minutes
        )
    )
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ttl_minutes)

    claims = {
        "sub": str(user_id),
        "is_eval": is_eval_user,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    encoded = jwt.encode(claims, secret, algorithm=settings.jwt_algorithm)
    return encoded, ttl_minutes * 60


def decode_access_token(token: str) -> TokenPayload:
    """Verify signature, expiration, and required claims of a bearer JWT."""
    settings = get_settings()
    secret = _get_signing_secret()

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Access token has expired.", code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid access token.", code="invalid_token") from exc

    if payload.get("typ") != "access":
        raise AuthenticationError("Invalid token type.", code="invalid_token_type")

    raw_sub = payload.get("sub")
    try:
        user_id = uuid.UUID(str(raw_sub))
    except (ValueError, TypeError) as exc:
        raise AuthenticationError("Invalid token subject.", code="invalid_token") from exc

    return TokenPayload(
        user_id=user_id,
        is_eval_user=bool(payload.get("is_eval", False)),
        token_type="access",
        issued_at=datetime.fromtimestamp(int(payload["iat"]), tz=timezone.utc),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc),
    )
