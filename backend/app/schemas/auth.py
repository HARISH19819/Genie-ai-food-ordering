"""Authentication and automated evaluation token API schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator

from app.core.constants import DietType
from app.schemas.common import APIModel, normalize_allergens


class SignupRequest(APIModel):
    """Request contract for ``POST /api/auth/signup``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    diet: DietType = DietType.VEG
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=2, max_length=64)
    default_budget: Decimal | None = Field(default=None, gt=Decimal("0"))
    address_line: str | None = Field(default=None, max_length=255)

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        lowered = value.lower()
        if "@" not in lowered or "." not in lowered.split("@", 1)[-1]:
            raise ValueError("Must be a valid email address.")
        return lowered

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)


class LoginRequest(APIModel):
    """Request contract for ``POST /api/auth/login``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class AuthTokenResponse(APIModel):
    """Response contract for ``POST /api/auth/signup`` and ``POST /api/auth/login``."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(gt=0)


class AuthMeResponse(APIModel):
    """Response contract for ``GET /api/auth/me``."""

    id: uuid.UUID
    email: str | None
    full_name: str | None
    is_active: bool
    is_eval_user: bool


class EvalTokenRequest(APIModel):
    """EXACT contract for ``POST /api/eval/token`` used by the hackathon evaluator.

    Address is intentionally NOT required. Evaluation users without a saved
    address receive the deterministic city-centroid delivery fallback
    documented in ``ARCHITECTURE.md``.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=2, max_length=64)
    budget: Decimal | None = Field(default=None, gt=Decimal("0"))

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)


class EvalTokenResponse(APIModel):
    """EXACT response contract for ``POST /api/eval/token``."""

    token: str = Field(min_length=1)
