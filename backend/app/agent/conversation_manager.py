"""Database-backed conversation persistence and checkout state machine manager."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.schemas import (
    CheckoutState,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessageResponse,
    ConversationSummaryResponse,
    ToolActivityItem,
)
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models import Conversation, ConversationMessage
from app.schemas.common import PaginatedMeta


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class ConversationManager:
    """Manages user-isolated conversations, bounded history, and checkout state."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_or_create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        initial_title: str | None = None,
    ) -> Conversation:
        """Load an owned active conversation or create a new one."""
        if conversation_id is not None:
            conv = self._db.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                    Conversation.is_archived.is_(False),
                )
            ).scalar_one_or_none()
            if conv is None:
                raise NotFoundError(
                    "Conversation not found.",
                    code="conversation_not_found",
                )
            return conv

        title = (initial_title or "").strip()[:120] or None
        conv = Conversation(
            user_id=user_id,
            title=title,
            checkout_state=CheckoutState.DISCOVERY.value,
        )
        self._db.add(conv)
        self._db.flush()
        return conv

    def load_recent_messages(
        self,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        limit: int | None = None,
    ) -> list[ConversationMessage]:
        """Load bounded chronological message history scoped to ``user_id``."""
        max_msgs = limit or get_settings().genie_max_history_messages
        rows = list(
            self._db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conversation_id,
                    ConversationMessage.user_id == user_id,
                )
                .order_by(ConversationMessage.created_at.desc(), ConversationMessage.id.desc())
                .limit(max_msgs)
            )
            .scalars()
            .all()
        )
        rows.reverse()
        return rows

    def append_message(
        self,
        *,
        conversation: Conversation,
        role: str,
        content: str,
        tool_activity: list[ToolActivityItem] | None = None,
    ) -> ConversationMessage:
        """Persist a single user or assistant turn with safe tool activity."""
        now = datetime.now(timezone.utc)
        msg = ConversationMessage(
            conversation_id=conversation.id,
            user_id=conversation.user_id,
            role=role,
            content=content,
            tool_activity=[item.model_dump() for item in (tool_activity or [])],
            created_at=now,
        )
        conversation.updated_at = now
        self._db.add(msg)
        self._db.flush()
        return msg

    def set_pending_confirmation(
        self,
        *,
        conversation: Conversation,
        confirmation_id: str,
        expires_at: datetime,
        cart_version: int | None,
        total_amount: Decimal,
        requires_high_value_confirm: bool,
    ) -> None:
        conversation.pending_confirmation_id = confirmation_id
        conversation.pending_confirmation_expires_at = _as_utc(expires_at)
        conversation.pending_cart_version = cart_version
        conversation.pending_total_amount = total_amount
        conversation.pending_requires_high_value_confirm = requires_high_value_confirm
        conversation.pending_user_approved = False
        conversation.pending_high_value_approved = False
        conversation.checkout_state = CheckoutState.AWAITING_CONFIRMATION.value

    def clear_pending_confirmation(
        self,
        *,
        conversation: Conversation,
        new_state: CheckoutState,
    ) -> None:
        conversation.pending_confirmation_id = None
        conversation.pending_confirmation_expires_at = None
        conversation.pending_cart_version = None
        conversation.pending_total_amount = None
        conversation.pending_requires_high_value_confirm = False
        conversation.pending_user_approved = False
        conversation.pending_high_value_approved = False
        conversation.checkout_state = new_state.value

    def is_pending_confirmation_expired(
        self,
        conversation: Conversation,
        *,
        now: datetime | None = None,
    ) -> bool:
        if not conversation.pending_confirmation_id or not conversation.pending_confirmation_expires_at:
            return True
        ref = now or datetime.now(timezone.utc)
        return ref >= _as_utc(conversation.pending_confirmation_expires_at)

    def list_conversations(
        self,
        *,
        user_id: uuid.UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> ConversationListResponse:
        base_filter = (
            Conversation.user_id == user_id,
            Conversation.is_archived.is_(False),
        )
        total = int(
            self._db.execute(
                select(func.count()).select_from(Conversation).where(*base_filter)
            ).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = list(
            self._db.execute(
                select(Conversation)
                .where(*base_filter)
                .order_by(Conversation.updated_at.desc(), Conversation.id.asc())
                .limit(page_size)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return ConversationListResponse(
            items=[
                ConversationSummaryResponse(
                    id=c.id,
                    title=c.title,
                    checkout_state=CheckoutState(c.checkout_state),
                    pending_requires_high_value_confirm=c.pending_requires_high_value_confirm,
                    created_at=_as_utc(c.created_at),
                    updated_at=_as_utc(c.updated_at),
                )
                for c in rows
            ],
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            meta=PaginatedMeta(total=total, limit=page_size, offset=offset),
        )

    def get_conversation_detail(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> ConversationDetailResponse:
        conv = self.get_or_create_conversation(user_id=user_id, conversation_id=conversation_id)
        msgs = list(
            self._db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.user_id == user_id,
                )
                .order_by(ConversationMessage.created_at.asc(), ConversationMessage.id.asc())
            )
            .scalars()
            .all()
        )
        return ConversationDetailResponse(
            id=conv.id,
            title=conv.title,
            checkout_state=CheckoutState(conv.checkout_state),
            pending_requires_high_value_confirm=conv.pending_requires_high_value_confirm,
            messages=[
                ConversationMessageResponse(
                    id=m.id,
                    role=m.role,  # type: ignore[arg-type]
                    content=m.content,
                    tool_activity=[ToolActivityItem(**item) for item in (m.tool_activity or [])],
                    created_at=_as_utc(m.created_at),
                )
                for m in msgs
            ],
            created_at=_as_utc(conv.created_at),
            updated_at=_as_utc(conv.updated_at),
        )

    def archive_conversation(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> None:
        conv = self.get_or_create_conversation(user_id=user_id, conversation_id=conversation_id)
        conv.is_archived = True
        conv.pending_confirmation_id = None
        conv.pending_user_approved = False
        conv.pending_high_value_approved = False
        conv.updated_at = datetime.now(timezone.utc)
        self._db.commit()
