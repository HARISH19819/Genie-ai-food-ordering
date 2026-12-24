"""Phase 8A-5/8A-6 regression tests: ExceptionGroup unwrapping, bounded retry, and partial-output recovery."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from google.genai import errors as genai_errors
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import (
    GenieAgentService,
    _unwrap_single_app_error,
    reset_chat_concurrency_state,
)
from app.agent.gemini_client import (
    ModelFunctionCall,
    ModelStreamChunk,
    ModelTurnResult,
    _translate_genai_error,
)
from app.agent.mcp_client import MCPToolCallResult, MCPToolDefinition
from app.agent.schemas import ChatRequest, CheckoutState
from app.core.database import Base
from app.core.exceptions import AuthenticationError, ServiceUnavailableError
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


def _mcp_factory(tools: list[MCPToolDefinition] | None = None):
    tool_list = tools or []

    @asynccontextmanager
    async def _factory(_token: str):
        class FakeMCP:
            async def discover_tools(self) -> list[MCPToolDefinition]:
                return tool_list

            async def call_tool(self, name: str, _args: dict[str, Any]) -> MCPToolCallResult:
                if name == "search_restaurants":
                    return MCPToolCallResult(
                        tool_name=name,
                        is_error=False,
                        payload={"items": [], "meta": {"total": 5}},
                    )
                return MCPToolCallResult(
                    tool_name="add_to_cart",
                    is_error=False,
                    payload={"item_count": 1, "estimated_total": "279.40"},
                )

        yield FakeMCP()

    return _factory


def test_unwrap_single_app_error_handles_nested_and_rejects_mixed_groups() -> None:
    leaf = ServiceUnavailableError("Gemini API is temporarily unavailable.", code="gemini_overloaded")
    nested = ExceptionGroup("outer", [ExceptionGroup("inner", [leaf])])
    assert _unwrap_single_app_error(nested) is leaf

    # Same error code across multiple leaves still unwraps cleanly.
    dup = ExceptionGroup(
        "outer",
        [
            leaf,
            ServiceUnavailableError("Gemini API is temporarily unavailable.", code="gemini_overloaded"),
        ],
    )
    assert _unwrap_single_app_error(dup) is leaf

    # Mixed ExceptionGroup with unrelated exception MUST return None.
    mixed = ExceptionGroup("outer", [ExceptionGroup("inner", [leaf, RuntimeError("bug")])])
    assert _unwrap_single_app_error(mixed) is None

    # Conflicting AppError codes MUST return None.
    conflict = ExceptionGroup(
        "outer",
        [leaf, AuthenticationError("bad token", code="invalid_token")],
    )
    assert _unwrap_single_app_error(conflict) is None


def test_stream_chat_retries_transient_error_before_output_and_succeeds() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class FlakyThenOkGemini:
            def __init__(self) -> None:
                self.attempts = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.attempts += 1
                if self.attempts < 3:
                    raise ServiceUnavailableError(
                        "Gemini API is temporarily unavailable.",
                        code="gemini_overloaded",
                    )
                yield ModelStreamChunk(text_delta="Here are ")
                yield ModelStreamChunk(text_delta="5 open restaurants.")

        gemini = FlakyThenOkGemini()
        svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=_mcp_factory())

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="find biryani"),
                )
            ]

        with patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            frames = asyncio.run(_run())

        assert gemini.attempts == 3
        assert mock_sleep.await_count == 2
        events = _parse_sse(frames)
        names = [n for n, _ in events]
        assert "error" not in names
        assert names[-2:] == ["assistant_message", "done"]
        assert dict(events)["assistant_message"]["response"] == "Here are 5 open restaurants."
        assert dict(events)["done"]["status"] == "completed"
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_retry_exhaustion_reports_gemini_error_and_releases_slot() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class AlwaysOverloadedGemini:
            def __init__(self) -> None:
                self.attempts = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.attempts += 1
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )
                yield  # pragma: no cover

        gemini = AlwaysOverloadedGemini()
        svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=_mcp_factory())

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="find biryani"),
                )
            ]

        with patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            frames = asyncio.run(_run())

        assert gemini.attempts == 3
        assert mock_sleep.await_count == 2
        events = _parse_sse(frames)
        assert [n for n, _ in events].count("done") == 1
        assert dict(events)["error"]["code"] == "gemini_overloaded"
        assert dict(events)["done"]["status"] == "error"

        # Concurrency slot must be released immediately after exhaustion.
        class OkGemini:
            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="ok")

            async def stream_turn(self, **_kw):
                yield ModelStreamChunk(text_delta="Ready!")

        svc_next = GenieAgentService(db, gemini_client=OkGemini(), mcp_client_factory=_mcp_factory())
        frames_next = asyncio.run(
            _collect_stream(svc_next, user, "follow up")
        )
        assert dict(_parse_sse(frames_next))["done"]["status"] == "completed"
    finally:
        db.close()
        engine.dispose()


async def _collect_stream(svc: GenieAgentService, user: User, message: str) -> list[str]:
    return [
        f
        async for f in svc.stream_chat(
            user=user,
            bearer_token="tok",
            payload=ChatRequest(message=message),
        )
    ]


def test_stream_chat_partial_output_error_does_not_retry_and_preserves_text() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class PartialThenOverloadedGemini:
            def __init__(self) -> None:
                self.stream_calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.stream_calls += 1
                if self.stream_calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall(name="search_restaurants", args={"city": "Chennai"})]
                    )
                    return
                yield ModelStreamChunk(text_delta="Here are some ")
                yield ModelStreamChunk(text_delta="biryani spots:")
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )

        gemini = PartialThenOverloadedGemini()
        tools = [
            MCPToolDefinition(
                name="search_restaurants",
                description="Search restaurants",
                input_schema={"type": "object", "properties": {"city": {"type": "string"}}},
            )
        ]
        svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=_mcp_factory(tools))

        with patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            frames = asyncio.run(_collect_stream(svc, user, "find biryani"))

        # Must NOT retry after partial assistant_delta output.
        assert gemini.stream_calls == 2
        assert mock_sleep.await_count == 0

        events = _parse_sse(frames)
        names = [n for n, _ in events]
        assert names[-3:] == ["assistant_message", "error", "done"]
        assert names.count("done") == 1

        asst_evt = dict(events)["assistant_message"]
        assert asst_evt["response"].startswith("Here are some biryani spots:")
        assert "temporary issue" in asst_evt["response"].lower()
        assert len(asst_evt["tool_activity"]) == 1
        assert asst_evt["tool_activity"][0]["tool_name"] == "search_restaurants"

        err_evt = dict(events)["error"]
        assert err_evt["code"] == "gemini_overloaded"
        assert err_evt["message"] != asst_evt["response"]
        assert dict(events)["done"]["status"] == "error"

        msgs = list(
            db.scalars(select(ConversationMessage).order_by(ConversationMessage.created_at.asc())).all()
        )
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[1].content.startswith("Here are some biryani spots:")
        assert msgs[1].tool_activity[0]["tool_name"] == "search_restaurants"
    finally:
        db.close()
        engine.dispose()


def test_nested_exception_group_service_unavailable_is_unwrapped_in_stream_and_run_chat(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        @asynccontextmanager
        async def nested_group_mcp(_token: str):
            class FakeMCP:
                async def discover_tools(self) -> list[MCPToolDefinition]:
                    return []

            try:
                yield FakeMCP()
            except Exception as exc:
                raise ExceptionGroup("outer", [ExceptionGroup("inner", [exc])]) from None

        class BoomGemini:
            async def generate_turn(self, **_kw):
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )

            async def stream_turn(self, **_kw):
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )
                yield  # pragma: no cover

        svc = GenieAgentService(db, gemini_client=BoomGemini(), mcp_client_factory=nested_group_mcp)

        with (
            patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock),
            caplog.at_level(logging.WARNING, logger="app.agent.agent_service"),
        ):
            frames = asyncio.run(_collect_stream(svc, user, "hi"))

        events = _parse_sse(frames)
        assert dict(events)["error"]["code"] == "gemini_overloaded"
        assert dict(events)["error"]["code"] != "internal_server_error"
        assert dict(events)["done"]["status"] == "error"
        assert [n for n, _ in events].count("done") == 1
        assert "Stream chat unwrapped AppError" in " ".join(r.getMessage() for r in caplog.records)

        # Verify run_chat also unwraps the nested ExceptionGroup into ServiceUnavailableError.
        with pytest.raises(ServiceUnavailableError) as exc_info:
            asyncio.run(
                svc.run_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="hi"),
                )
            )
        assert exc_info.value.code == "gemini_overloaded"
    finally:
        db.close()
        engine.dispose()


def test_mixed_exception_group_remains_internal_server_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        @asynccontextmanager
        async def mixed_group_mcp(_token: str):
            class FakeMCP:
                async def discover_tools(self) -> list[MCPToolDefinition]:
                    return []

            try:
                yield FakeMCP()
            except Exception as exc:
                raise ExceptionGroup("outer", [exc, RuntimeError("unrelated bug")]) from None

        class BoomGemini:
            async def generate_turn(self, **_kw):
                raise ServiceUnavailableError("down", code="gemini_overloaded")

            async def stream_turn(self, **_kw):
                raise ServiceUnavailableError("down", code="gemini_overloaded")
                yield  # pragma: no cover

        svc = GenieAgentService(db, gemini_client=BoomGemini(), mcp_client_factory=mixed_group_mcp)
        with (
            patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock),
            caplog.at_level(logging.ERROR, logger="app.agent.agent_service"),
        ):
            frames = asyncio.run(_collect_stream(svc, user, "hi"))

        events = _parse_sse(frames)
        assert dict(events)["error"]["code"] == "internal_server_error"
        assert dict(events)["done"]["status"] == "error"
        assert "Unhandled stream_chat error" in " ".join(r.getMessage() for r in caplog.records)
    finally:
        db.close()
        engine.dispose()


def test_post_add_to_cart_partial_output_gemini_error_prioritizes_cart_recovery() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class AddThenPartialErrorGemini:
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
                yield ModelStreamChunk(text_delta="Adding your dish...")
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )

        tools = [
            MCPToolDefinition(
                name="add_to_cart",
                description="Add dish",
                input_schema={"type": "object", "properties": {"dish_id": {"type": "string"}}},
            )
        ]
        svc = GenieAgentService(
            db,
            gemini_client=AddThenPartialErrorGemini(),
            mcp_client_factory=_mcp_factory(tools),
        )

        with patch("app.agent.agent_service.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            frames = asyncio.run(_collect_stream(svc, user, "1"))

        assert mock_sleep.await_count == 0
        events = _parse_sse(frames)
        asst_evt = dict(events)["assistant_message"]
        assert asst_evt["checkout_state"] == CheckoutState.CART_UPDATED.value
        assert "Adding your dish..." in asst_evt["response"]
        assert "Your cart was updated" in asst_evt["response"]
        assert "INR 279.40" in asst_evt["response"]
        assert dict(events)["error"]["code"] == "gemini_overloaded"
        assert dict(events)["done"]["status"] == "error"

        conv = db.scalars(select(Conversation)).one()
        assert conv.checkout_state == CheckoutState.CART_UPDATED.value
    finally:
        db.close()
        engine.dispose()


def test_partial_output_recovery_persistence_failure_after_rollback_no_lazy_reload() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        class PartialBoomGemini:
            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                yield ModelStreamChunk(text_delta="Partial reply ")
                raise ServiceUnavailableError(
                    "Gemini API is temporarily unavailable.",
                    code="gemini_overloaded",
                )

        svc = GenieAgentService(db, gemini_client=PartialBoomGemini(), mcp_client_factory=_mcp_factory())
        commit_calls = {"count": 0}
        rollback_calls = {"count": 0}
        queries_after_rollback: list[str] = []
        orig_commit = db.commit
        orig_rollback = db.rollback

        @event.listens_for(engine, "before_cursor_execute")
        def _track(_conn, _cursor, stmt, _params, _ctx, _many):
            if rollback_calls["count"] > 0:
                queries_after_rollback.append(stmt)

        def flaky_commit() -> None:
            commit_calls["count"] += 1
            if commit_calls["count"] == 2:
                raise RuntimeError("Neon down on recovery commit")
            orig_commit()

        def tracked_rollback() -> None:
            rollback_calls["count"] += 1
            orig_rollback()

        with (
            patch.object(db, "commit", side_effect=flaky_commit),
            patch.object(db, "rollback", side_effect=tracked_rollback),
        ):
            frames = asyncio.run(_collect_stream(svc, user, "hi"))

        events = _parse_sse(frames)
        assert rollback_calls["count"] == 1
        assert queries_after_rollback == []
        assert [n for n, _ in events][-3:] == ["assistant_message", "error", "done"]
        assert "Partial reply" in dict(events)["assistant_message"]["response"]
        assert dict(events)["error"]["code"] == "gemini_overloaded"
        assert dict(events)["done"]["status"] == "error"
    finally:
        db.close()
        engine.dispose()


def test_translate_genai_error_logs_safe_diagnostics_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_key = "AIzaSySuperSecretKeyValue1234567890"
    secret_prompt = "PRIVATE_USER_PROMPT_8A6"
    api_err = genai_errors.APIError(
        503,
        {"error": {"message": f"overloaded {secret_key} {secret_prompt}", "status": "UNAVAILABLE"}},
    )
    with caplog.at_level(logging.WARNING, logger="app.agent.gemini_client"):
        translated = _translate_genai_error(api_err)

    assert translated.code == "gemini_overloaded"
    log_text = " ".join(r.getMessage() for r in caplog.records)
    assert "code=gemini_overloaded" in log_text
    assert "status_code=503" in log_text
    assert "exc=APIError" in log_text
    assert secret_key not in log_text
    assert secret_prompt not in log_text
