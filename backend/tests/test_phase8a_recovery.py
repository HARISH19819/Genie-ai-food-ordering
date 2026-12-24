"""Phase 8A regression tests: post-mutation recovery and truthful SSE error handling."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import (
    GenieAgentService,
    _build_post_mutation_recovery_message,
    reset_chat_concurrency_state,
)
from app.agent.gemini_client import ModelFunctionCall, ModelStreamChunk, ModelTurnResult
from app.agent.mcp_client import MCPToolCallResult, MCPToolDefinition
from app.agent.schemas import ChatRequest, CheckoutState, ToolActivityItem
from app.core.database import Base
from app.core.exceptions import ServiceUnavailableError
from app.models import Conversation, ConversationMessage, User, UserProfile


def _make_sqlite_db() -> tuple[Any, Session, User]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city="Chennai", diet="nonveg", allergens=[])
    db.add(user)
    db.commit()
    db.refresh(user)
    return engine, db, user


def _parse_sse(frames: list[str]) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for raw in frames:
        ev, data = "", ""
        for line in raw.strip().splitlines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if ev and data:
            events.append((ev, json.loads(data)))
    return events


def _add_to_cart_mcp_factory():
    @asynccontextmanager
    async def _factory(_token: str):
        class FakeMCP:
            async def discover_tools(self) -> list[MCPToolDefinition]:
                return [
                    MCPToolDefinition(
                        name="add_to_cart",
                        description="Add dish to cart",
                        input_schema={"type": "object", "properties": {"dish_id": {"type": "string"}}},
                    )
                ]

            async def call_tool(self, name: str, _args: dict[str, Any]) -> MCPToolCallResult:
                assert name == "add_to_cart"
                return MCPToolCallResult(
                    tool_name="add_to_cart",
                    is_error=False,
                    payload={"item_count": 1, "estimated_total": "279.40"},
                )

        yield FakeMCP()

    return _factory


def test_build_post_mutation_recovery_message_variants() -> None:
    read_only = [
        ToolActivityItem(tool_name="search_restaurants", status="success", duration_ms=10, summary="Found 2"),
        ToolActivityItem(tool_name="get_menu", status="success", duration_ms=10, summary="Loaded 5"),
    ]
    assert _build_post_mutation_recovery_message(read_only) is None

    failed_add = [
        ToolActivityItem(tool_name="add_to_cart", status="error", duration_ms=10, summary="Failed", error_code="diet_violation"),
    ]
    assert _build_post_mutation_recovery_message(failed_add) is None

    ok_add = [
        ToolActivityItem(
            tool_name="add_to_cart",
            status="success",
            duration_ms=25,
            summary="Cart updated (1 item(s), est. INR 279.40).",
        )
    ]
    msg = _build_post_mutation_recovery_message(ok_add)
    assert msg is not None
    assert "Cart updated (1 item(s), est. INR 279.40)." in msg
    assert "check your cart" in msg.lower()

    ok_order = [
        ToolActivityItem(
            tool_name="place_order",
            status="success",
            duration_ms=50,
            summary="Order placed (ORD-123).",
        )
    ]
    order_msg = _build_post_mutation_recovery_message(ok_order)
    assert order_msg is not None
    assert "already placed" in order_msg.lower()
    assert "ORD-123" in order_msg


def test_stream_chat_unexpected_error_after_add_to_cart_preserves_recovery_and_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class FailOnSecondTurnGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.calls += 1
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2697"})]
                    )
                    return
                raise RuntimeError("boom after cart mutation")

        svc = GenieAgentService(
            db,
            gemini_client=FailOnSecondTurnGemini(),
            mcp_client_factory=_add_to_cart_mcp_factory(),
        )

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok-secret",
                    payload=ChatRequest(message="1"),
                )
            ]

        with caplog.at_level(logging.ERROR, logger="app.agent.agent_service"):
            frames = asyncio.run(_run())

        events = _parse_sse(frames)
        names = [n for n, _ in events]
        assert names == [
            "conversation_started",
            "tool_started",
            "tool_completed",
            "assistant_message",
            "error",
            "done",
        ]

        tool_evt = dict(events)["tool_completed"]
        assert tool_evt["status"] == "success"
        assert "INR 279.40" in tool_evt["summary"]

        asst_evt = dict(events)["assistant_message"]
        assert asst_evt["checkout_state"] == CheckoutState.CART_UPDATED.value
        assert "Your cart was updated" in asst_evt["response"]
        assert "INR 279.40" in asst_evt["response"]

        err_evt = dict(events)["error"]
        assert err_evt["code"] == "internal_server_error"
        assert err_evt["message"] != asst_evt["response"]

        assert dict(events)["done"]["status"] == "error"

        # Verify persisted conversation kept CART_UPDATED state and recovery message.
        conv = db.scalars(select(Conversation)).one()
        assert conv.checkout_state == CheckoutState.CART_UPDATED.value
        msgs = list(
            db.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conv.id)
                .order_by(ConversationMessage.created_at.asc())
            ).all()
        )
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert "Your cart was updated" in msgs[1].content
        assert len(msgs[1].tool_activity) == 1
        assert msgs[1].tool_activity[0]["tool_name"] == "add_to_cart"

        log_text = " ".join(r.getMessage() for r in caplog.records)
        assert "Unhandled stream_chat error" in log_text
        assert "exc=RuntimeError" in log_text
        assert "tok-secret" not in log_text
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_app_error_after_add_to_cart_warns_user_cart_updated() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class RateLimitedOnSecondTurnGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.calls += 1
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2697"})]
                    )
                    return
                raise ServiceUnavailableError("Gemini rate limited", code="gemini_rate_limited")

        svc = GenieAgentService(
            db,
            gemini_client=RateLimitedOnSecondTurnGemini(),
            mcp_client_factory=_add_to_cart_mcp_factory(),
        )

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="1"),
                )
            ]

        frames = asyncio.run(_run())
        events = _parse_sse(frames)
        names = [n for n, _ in events]
        assert "assistant_message" in names
        assert dict(events)["assistant_message"]["checkout_state"] == CheckoutState.CART_UPDATED.value
        assert "Your cart was updated" in dict(events)["assistant_message"]["response"]
        assert dict(events)["error"]["code"] == "gemini_rate_limited"
        assert dict(events)["done"]["status"] == "error"
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_commit_failure_after_add_to_cart_reports_cart_was_updated(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class TwoTurnGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.calls += 1
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2697"})]
                    )
                    return
                yield ModelStreamChunk(text_delta="Added to your cart!")

        svc = GenieAgentService(
            db,
            gemini_client=TwoTurnGemini(),
            mcp_client_factory=_add_to_cart_mcp_factory(),
        )

        commit_calls = {"count": 0}
        rollback_calls = {"count": 0}
        orig_commit = db.commit
        orig_rollback = db.rollback

        def flaky_commit() -> None:
            commit_calls["count"] += 1
            if commit_calls["count"] == 2:
                raise RuntimeError("Neon connection dropped on final commit")
            orig_commit()

        def tracked_rollback() -> None:
            rollback_calls["count"] += 1
            orig_rollback()

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="1"),
                )
            ]

        with (
            patch.object(db, "commit", side_effect=flaky_commit),
            patch.object(db, "rollback", side_effect=tracked_rollback),
            caplog.at_level(logging.ERROR, logger="app.agent.agent_service"),
        ):
            frames = asyncio.run(_run())

        events = _parse_sse(frames)
        assert rollback_calls["count"] == 1
        assert [n for n, _ in events].count("done") == 1
        assert dict(events)["error"]["code"] == "internal_server_error"
        assert "Your cart was updated" in dict(events)["error"]["message"]
        assert "INR 279.40" in dict(events)["error"]["message"]
        assert "Failed persisting stream_chat response" in " ".join(r.getMessage() for r in caplog.records)
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_recovery_persistence_failure_after_rollback_avoids_lazy_reload(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """After rollback() expires ORM state, emitting SSE frames must not touch DB."""
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class FailOnSecondTurnGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.calls += 1
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2697"})]
                    )
                    return
                raise RuntimeError("Gemini failed after add_to_cart")

        svc = GenieAgentService(
            db,
            gemini_client=FailOnSecondTurnGemini(),
            mcp_client_factory=_add_to_cart_mcp_factory(),
        )

        commit_calls = {"count": 0}
        rollback_calls = {"count": 0}
        queries_after_rollback: list[str] = []
        orig_commit = db.commit
        orig_rollback = db.rollback

        @event.listens_for(engine, "before_cursor_execute")
        def _track_sql(_conn, _cursor, statement, _params, _ctx, _many):
            if rollback_calls["count"] > 0:
                queries_after_rollback.append(statement)

        def flaky_commit() -> None:
            commit_calls["count"] += 1
            if commit_calls["count"] == 2:
                raise RuntimeError("Neon down during recovery commit")
            orig_commit()

        def tracked_rollback() -> None:
            rollback_calls["count"] += 1
            orig_rollback()

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok-secret-2",
                    payload=ChatRequest(message="1"),
                )
            ]

        with (
            patch.object(db, "commit", side_effect=flaky_commit),
            patch.object(db, "rollback", side_effect=tracked_rollback),
            caplog.at_level(logging.ERROR, logger="app.agent.agent_service"),
        ):
            frames = asyncio.run(_run())

        events = _parse_sse(frames)
        assert [n for n, _ in events] == [
            "conversation_started",
            "tool_started",
            "tool_completed",
            "assistant_message",
            "error",
            "done",
        ]
        assert rollback_calls["count"] == 1
        assert queries_after_rollback == []

        conv_id = dict(events)["conversation_started"]["conversation_id"]
        asst_evt = dict(events)["assistant_message"]
        assert asst_evt["conversation_id"] == conv_id
        assert asst_evt["checkout_state"] == CheckoutState.CART_UPDATED.value
        assert "Your cart was updated" in asst_evt["response"]
        assert "INR 279.40" in asst_evt["response"]

        err_evt = dict(events)["error"]
        assert err_evt["code"] == "internal_server_error"
        assert err_evt["message"] != asst_evt["response"]

        done_evt = dict(events)["done"]
        assert done_evt["status"] == "error"
        assert done_evt["conversation_id"] == conv_id

        log_text = " ".join(r.getMessage() for r in caplog.records)
        assert "Unhandled stream_chat error" in log_text
        assert "Failed persisting post-mutation recovery message" in log_text
        assert "exc=RuntimeError" in log_text
        assert "tok-secret-2" not in log_text
    finally:
        db.close()
        engine.dispose()
