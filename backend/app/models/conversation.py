"""Conversation and ConversationMessage ORM models for multi-turn Genie chat.

Stores only user-isolated conversation continuity, safe tool-activity metadata,
and server-side checkout confirmation state machine fields. Never stores JWT
bearer tokens or Gemini API keys.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")

CHECKOUT_STATES = (
    "DISCOVERY",
    "MENU_SELECTION",
    "CART_UPDATED",
    "ORDER_PREVIEWED",
    "AWAITING_CONFIRMATION",
    "ORDER_PLACED",
    "CANCELLED",
)


class Conversation(Base, TimestampMixin):
    """User-owned multi-turn conversation and checkout confirmation state."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "checkout_state IN ("
            "'DISCOVERY', 'MENU_SELECTION', 'CART_UPDATED', "
            "'ORDER_PREVIEWED', 'AWAITING_CONFIRMATION', 'ORDER_PLACED', 'CANCELLED'"
            ")",
            name="valid_checkout_state",
        ),
        CheckConstraint(
            "pending_total_amount IS NULL OR pending_total_amount > 0",
            name="positive_pending_total",
        ),
        Index("ix_conversations_user_archived_updated", "user_id", "is_archived", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    checkout_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="DISCOVERY",
        server_default="DISCOVERY",
    )
    # Server-side pending checkout confirmation state (cleared after placement/decline/expiry).
    pending_confirmation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pending_confirmation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pending_cart_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_total_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    pending_requires_high_value_confirm: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    pending_user_approved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    pending_high_value_approved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    messages: Mapped[list[ConversationMessage]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.created_at",
    )


class ConversationMessage(Base):
    """Single user or assistant turn persisted inside a conversation."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="valid_role"),
        Index("ix_conversation_messages_conv_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_activity: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default="[]",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
