"""Phase 9C regression tests: preserve approval on unchanged re-preview and block false order claims."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import _guard_unplaced_order_claim
from app.agent.conversation_manager import ConversationManager
from app.agent.mcp_client import MCPToolCallResult
from app.agent.schemas import CheckoutState, ToolActivityItem
from app.agent.system_prompt import build_system_prompt
from app.agent.tool_executor import MCPToolExecutor
from app.core.database import Base
from app.models import Conversation, User, UserProfile


def _make_sqlite_db() -> tuple[Any, Session, User, Conversation]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city="Bengaluru", diet="jain", allergens=[])
    db.add(user)
    db.commit()
    db.refresh(user)
    conv = Conversation(
        user_id=user.id,
        title="order medu vada",
        checkout_state=CheckoutState.AWAITING_CONFIRMATION.value,
        pending_confirmation_id="conf-old-1234567890",
        pending_confirmation_expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        pending_cart_version=2,
        pending_total_amount=Decimal("340.30"),
        pending_requires_high_value_confirm=False,
        pending_user_approved=True,
        pending_high_value_approved=False,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return engine, db, user, conv


def test_repreview_with_same_snapshot_preserves_approval_and_places_order() -> None:
    engine, db, _user, conv = _make_sqlite_db()
    try:
        placed_with: list[dict[str, Any]] = []

        class FakeMCP:
            async def call_tool(self, name: str, args: dict[str, Any]):
                if name == "preview_order":
                    return MCPToolCallResult(
                        tool_name=name,
                        is_error=False,
                        payload={
                            "confirmation_id": "conf-new-1234567890",
                            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
                            "cart_version": 2,
                            "total_amount": "340.30",
                            "requires_high_value_confirm": False,
                        },
                    )
                placed_with.append(dict(args))
                return MCPToolCallResult(
                    tool_name="place_order",
                    is_error=False,
                    payload={"order_number": "ORD-999", "status": "PLACED"},
                )

        ex = MCPToolExecutor(
            mcp_client=FakeMCP(),  # type: ignore[arg-type]
            allowed_tool_names={"preview_order", "place_order"},
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )

        # Redundant re-preview with unchanged cart_version/total/hv flag MUST keep approval.
        prev_res = asyncio.run(ex.execute("preview_order", {}))
        assert prev_res.activity.status == "success"
        assert conv.pending_user_approved is True
        assert conv.pending_confirmation_id == "conf-new-1234567890"

        place_res = asyncio.run(ex.execute("place_order", {}))
        assert place_res.activity.status == "success"
        assert placed_with == [
            {"confirmation_id": "conf-new-1234567890", "high_value_confirmed": False}
        ]
        assert conv.checkout_state == CheckoutState.ORDER_PLACED.value
    finally:
        db.close()
        engine.dispose()


def test_repreview_with_changed_total_or_expired_resets_approval() -> None:
    engine, db, _user, conv = _make_sqlite_db()
    try:
        class ChangedTotalMCP:
            async def call_tool(self, name: str, _args: dict[str, Any]):
                return MCPToolCallResult(
                    tool_name=name,
                    is_error=False,
                    payload={
                        "confirmation_id": "conf-changed-1234567890",
                        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
                        "cart_version": 2,
                        "total_amount": "399.00",
                        "requires_high_value_confirm": False,
                    },
                )

        ex = MCPToolExecutor(
            mcp_client=ChangedTotalMCP(),  # type: ignore[arg-type]
            allowed_tool_names={"preview_order", "place_order"},
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )
        asyncio.run(ex.execute("preview_order", {}))
        assert conv.pending_user_approved is False
        blocked = asyncio.run(ex.execute("place_order", {}))
        assert blocked.activity.status == "blocked"
        assert blocked.response_payload["code"] == "explicit_confirmation_required"

        # Expired previous confirmation must also reset approval even if total/version match.
        conv.pending_user_approved = True
        conv.pending_confirmation_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        conv.pending_total_amount = Decimal("340.30")

        class SameSnapshotMCP:
            async def call_tool(self, name: str, _args: dict[str, Any]):
                return MCPToolCallResult(
                    tool_name=name,
                    is_error=False,
                    payload={
                        "confirmation_id": "conf-fresh-1234567890",
                        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
                        "cart_version": 2,
                        "total_amount": "340.30",
                        "requires_high_value_confirm": False,
                    },
                )

        ex2 = MCPToolExecutor(
            mcp_client=SameSnapshotMCP(),  # type: ignore[arg-type]
            allowed_tool_names={"preview_order", "place_order"},
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )
        asyncio.run(ex2.execute("preview_order", {}))
        assert conv.pending_user_approved is False
    finally:
        db.close()
        engine.dispose()


def test_guard_unplaced_order_claim_blocks_hallucination_only_when_not_placed() -> None:
    fake_claim = "Your order for Medu Vada from Chaat Hub 1 (Total: ₹340.30) has been received and is being prepared!"
    blocked_activity = [
        ToolActivityItem(
            tool_name="place_order",
            status="blocked",
            duration_ms=0,
            summary="Waiting for explicit user confirmation of the order preview before calling place_order.",
            error_code="explicit_confirmation_required",
        )
    ]
    guarded = _guard_unplaced_order_claim(fake_claim, blocked_activity)
    assert "NOT been placed yet" in guarded
    assert "explicit user confirmation" in guarded

    succeeded_activity = [
        ToolActivityItem(
            tool_name="place_order",
            status="success",
            duration_ms=420,
            summary="Order placed (ORD-123).",
        )
    ]
    assert _guard_unplaced_order_claim(fake_claim, succeeded_activity) == fake_claim


def test_system_prompt_exposes_approval_flags_and_no_false_claim_rule() -> None:
    prompt = build_system_prompt(
        user_city="Bengaluru",
        user_diet="jain",
        checkout_state="AWAITING_CONFIRMATION",
        has_pending_confirmation=True,
        pending_user_approved=True,
        pending_high_value_approved=False,
    )
    assert "User already explicitly approved pending preview: True" in prompt
    assert "call place_order directly" in prompt
    assert "NEVER claim an order was placed" in prompt
