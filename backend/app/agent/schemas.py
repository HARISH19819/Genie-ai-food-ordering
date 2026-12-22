"""Pydantic schemas for Genie AI Agent, conversations, tool activity, and SSE events."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_serializer

from app.schemas.common import APIModel, PaginatedMeta


class CheckoutState(StrEnum):
    """Server-side checkout confirmation state machine states."""

    DISCOVERY = "DISCOVERY"
    MENU_SELECTION = "MENU_SELECTION"
    CART_UPDATED = "CART_UPDATED"
    ORDER_PREVIEWED = "ORDER_PREVIEWED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    ORDER_PLACED = "ORDER_PLACED"
    CANCELLED = "CANCELLED"


class ToolActivityItem(APIModel):
    """Safe, non-sensitive summary of a single MCP tool execution."""

    tool_name: str
    status: Literal["success", "error", "blocked"]
    duration_ms: int = Field(ge=0)
    summary: str
    error_code: str | None = None


class ChatRequest(APIModel):
    """Request contract for ``POST /api/chat`` and ``POST /api/chat/stream``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    conversation_id: uuid.UUID | None = Field(
        default=None,
        description="Existing conversation UUID owned by the authenticated user; omit to start a new conversation.",
    )
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(APIModel):
    """Response contract for ``POST /api/chat``."""

    conversation_id: uuid.UUID
    response: str
    status: Literal["completed", "awaiting_confirmation", "limit_reached", "error"]
    checkout_state: CheckoutState
    requires_high_value_confirm: bool = False
    tool_activity: list[ToolActivityItem] = Field(default_factory=list)


class ConversationMessageResponse(APIModel):
    """Serialized conversation turn returned by history endpoints."""

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    tool_activity: list[ToolActivityItem] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at")
    def serialize_dt(self, value: datetime) -> str:
        return value.isoformat()


class ConversationSummaryResponse(APIModel):
    """Summary entry for ``GET /api/chat/conversations``."""

    id: uuid.UUID
    title: str | None
    checkout_state: CheckoutState
    pending_requires_high_value_confirm: bool = False
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_dt(self, value: datetime) -> str:
        return value.isoformat()


class ConversationListResponse(APIModel):
    """Response contract for ``GET /api/chat/conversations``."""

    items: list[ConversationSummaryResponse]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
    meta: PaginatedMeta


class ConversationDetailResponse(APIModel):
    """Response contract for ``GET /api/chat/conversations/{conversation_id}``."""

    id: uuid.UUID
    title: str | None
    checkout_state: CheckoutState
    pending_requires_high_value_confirm: bool = False
    messages: list[ConversationMessageResponse]
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_dt(self, value: datetime) -> str:
        return value.isoformat()


class SSEEvent(APIModel):
    """Structured Server-Sent Event payload for ``POST /api/chat/stream``."""

    event: Literal[
        "conversation_started",
        "assistant_delta",
        "tool_started",
        "tool_completed",
        "assistant_message",
        "error",
        "done",
    ]
    data: dict[str, Any]
