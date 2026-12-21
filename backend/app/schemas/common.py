"""Shared Pydantic schema base classes, validators, and error models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_serializer

MoneyAmount = Annotated[Decimal, Field(decimal_places=2, max_digits=12)]


class APIModel(BaseModel):
    """Base schema with strict defaults and ORM serialization support."""

    model_config = ConfigDict(
        from_attributes=True,
        str_strip_whitespace=True,
        populate_by_name=True,
    )


class ErrorDetail(APIModel):
    """Standardized API error payload (never leaks stack traces or secrets)."""

    code: str
    message: str
    details: dict[str, object] | None = None


class PaginatedMeta(APIModel):
    """Pagination metadata for list responses."""

    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


class TimestampedResponse(APIModel):
    """Mixin for API responses exposing UTC audit timestamps."""

    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_dt(self, value: datetime) -> str:
        return value.isoformat()


def normalize_allergens(values: list[str] | None) -> list[str]:
    """Lowercase, trim, deduplicate, and sort allergen names deterministically."""
    if not values:
        return []
    cleaned = {item.strip().lower() for item in values if item and item.strip()}
    return sorted(cleaned)
