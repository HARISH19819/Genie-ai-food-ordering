"""Phase 7C-6 regression tests: diagnostic logging, DB rollback, and MCP teardown safety."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import anyio
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import GenieAgentService, _format_exc_types, reset_chat_concurrency_state
from app.agent.conversation_manager import ConversationManager
from app.agent.gemini_client import ModelStreamChunk, ModelTurnResult
from app.agent.mcp_client import MCPToolDefinition, open_mcp_client
from app.agent.schemas import ChatRequest
from app.agent.tool_executor import MCPToolExecutor
from app.core.database import Base
from app.core.exceptions import ServiceUnavailableError
from app.models import Conversation, User, UserProfile


def _make_sqlite_db() -> tuple[Any, Session, User]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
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


def test_format_exc_types_handles_nested_exception_group_safely() -> None:
    inner = ExceptionGroup(
        "sensitive secret prompt inside message",
        [anyio.ClosedResourceError("secret jwt"), ValueError("AIzaSySecretKey123")],
    )
    formatted = _format_exc_types(inner)
    assert formatted == "ExceptionGroup[ClosedResourceError,ValueError]"
    assert "sensitive" not in formatted
    assert "AIzaSy" not in formatted


def test_stream_chat_logs_exc_class_without_secrets_or_prompt(caplog: pytest.LogCaptureFixture) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    secret_jwt = "eyJhbGciOiJIUzI1NiJ9.supersecretjwt.sig123456"
    secret_prompt = "MY_PRIVATE_USER_PROMPT_XYZ"
    try:
        @asynccontextmanager
        async def failing_discover(_token: str):
            async def _boom():
                raise ExceptionGroup(
                    f"boom {secret_jwt} {secret_prompt}",
                    [anyio.ClosedResourceError("drop"), RuntimeError("bad")],
                )

            yield SimpleNamespace(discover_tools=_boom)

        class DummyGemini:
            async def generate_turn(self, **_kw):
                raise AssertionError("not called")

            async def stream_turn(self, **_kw):
                yield ModelStreamChunk(text_delta="")

        svc = GenieAgentService(db, gemini_client=DummyGemini(), mcp_client_factory=failing_discover)

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token=secret_jwt,
                    payload=ChatRequest(message=secret_prompt),
                )
            ]

        with caplog.at_level(logging.ERROR, logger="app.agent.agent_service"):
            frames = asyncio.run(_run())

        events = _parse_sse(frames)
        assert [n for n, _ in events][-2:] == ["error", "done"]
        assert events[-2][1]["code"] == "internal_server_error"
        assert events[-1][1]["status"] == "error"

        log_text = " ".join(rec.getMessage() for rec in caplog.records)
        assert "ExceptionGroup[ClosedResourceError,RuntimeError]" in log_text
        assert "iteration=" in log_text
        assert "tool_count=" in log_text
        assert secret_jwt not in log_text
        assert secret_prompt not in log_text
    finally:
        db.close()
        engine.dispose()


def test_run_chat_logs_unexpected_error_safely(caplog: pytest.LogCaptureFixture) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    secret_prompt = "PRIVATE_RUN_CHAT_PROMPT_999"
    try:
        @asynccontextmanager
        async def boom_mcp(_token: str):
            async def _boom():
                raise ValueError(f"internal detail {secret_prompt}")

            yield SimpleNamespace(discover_tools=_boom)

        class DummyGemini:
            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="ok")

            async def stream_turn(self, **_kw):
                yield ModelStreamChunk(text_delta="")

        svc = GenieAgentService(db, gemini_client=DummyGemini(), mcp_client_factory=boom_mcp)

        with caplog.at_level(logging.ERROR, logger="app.agent.agent_service"):
            with pytest.raises(ValueError):
                asyncio.run(
                    svc.run_chat(
                        user=user,
                        bearer_token="tok-secret-value",
                        payload=ChatRequest(message=secret_prompt),
                    )
                )

        log_text = " ".join(rec.getMessage() for rec in caplog.records)
        assert "Unhandled run_chat error" in log_text
        assert "exc=ValueError" in log_text
        assert secret_prompt not in log_text
        assert "tok-secret-value" not in log_text
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_commit_failure_rolls_back_and_emits_single_terminal_done(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        @asynccontextmanager
        async def ok_mcp(_token: str):
            async def _discover():
                return []

            yield SimpleNamespace(discover_tools=_discover)

        class DummyGemini:
            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="Hello!")

            async def stream_turn(self, **_kw):
                yield ModelStreamChunk(text_delta="Hello!")

        svc = GenieAgentService(db, gemini_client=DummyGemini(), mcp_client_factory=ok_mcp)

        commit_calls = {"count": 0}
        rollback_calls = {"count": 0}
        orig_commit = db.commit
        orig_rollback = db.rollback

        def flaky_commit() -> None:
            commit_calls["count"] += 1
            if commit_calls["count"] == 2:
                raise RuntimeError("simulated DB commit failure")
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
                    payload=ChatRequest(message="hi"),
                )
            ]

        with (
            patch.object(db, "commit", side_effect=flaky_commit),
            patch.object(db, "rollback", side_effect=tracked_rollback),
            caplog.at_level(logging.ERROR, logger="app.agent.agent_service"),
        ):
            frames = asyncio.run(_run())

        events = _parse_sse(frames)
        names = [n for n, _ in events]
        assert rollback_calls["count"] == 1
        assert names.count("done") == 1
        assert "assistant_message" not in names
        assert events[-2][0] == "error"
        assert events[-2][1]["code"] == "internal_server_error"
        assert events[-1][0] == "done"
        assert events[-1][1]["status"] == "error"
        assert "Failed persisting stream_chat response" in " ".join(r.getMessage() for r in caplog.records)
        assert "exc=RuntimeError" in " ".join(r.getMessage() for r in caplog.records)
    finally:
        db.close()
        engine.dispose()


def test_tool_executor_logs_tool_and_exc_without_arguments(caplog: pytest.LogCaptureFixture) -> None:
    engine, db, user = _make_sqlite_db()
    secret_arg = "SECRET_ADDRESS_VALUE_123"
    try:
        conv = Conversation(user_id=user.id, title="t", checkout_state="DISCOVERY")
        db.add(conv)
        db.commit()
        db.refresh(conv)

        class BrokenMCP:
            async def call_tool(self, _name: str, _args: dict[str, Any]):
                raise TimeoutError(f"failed with {secret_arg}")

        executor = MCPToolExecutor(
            mcp_client=BrokenMCP(),  # type: ignore[arg-type]
            allowed_tool_names={"search_restaurants"},
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )

        with caplog.at_level(logging.WARNING, logger="app.agent.tool_executor"):
            outcome = asyncio.run(executor.execute("search_restaurants", {"search": secret_arg}))

        assert outcome.activity.status == "error"
        assert outcome.activity.error_code == "mcp_invocation_error"
        log_text = " ".join(r.getMessage() for r in caplog.records)
        assert "tool=search_restaurants" in log_text
        assert "exc=TimeoutError" in log_text
        assert secret_arg not in log_text
    finally:
        db.close()
        engine.dispose()


def test_open_mcp_client_ignores_only_pure_closed_resource_on_teardown() -> None:
    @asynccontextmanager
    async def _stream_ctx_closed_on_exit(*_args, **_kwargs):
        try:
            yield ("r", "w", lambda: "sid")
        finally:
            raise ExceptionGroup("teardown", [anyio.ClosedResourceError()])

    @asynccontextmanager
    async def _session_ctx(_r, _w):
        yield SimpleNamespace(initialize=lambda: asyncio.sleep(0))

    async def _run_harmless() -> bool:
        with (
            patch("app.agent.mcp_client.streamable_http_client", _stream_ctx_closed_on_exit),
            patch("app.agent.mcp_client.ClientSession", _session_ctx),
        ):
            async with open_mcp_client(bearer_token="tok", mcp_server_url="http://example.invalid/mcp"):
                return True

    assert asyncio.run(_run_harmless()) is True


def test_open_mcp_client_preserves_mixed_teardown_and_body_errors() -> None:
    # 1. Mixed ExceptionGroup during teardown must NOT be suppressed
    @asynccontextmanager
    async def _stream_ctx_mixed(*_args, **_kwargs):
        try:
            yield ("r", "w", lambda: "sid")
        finally:
            raise ExceptionGroup("mixed", [anyio.ClosedResourceError(), RuntimeError("real failure")])

    @asynccontextmanager
    async def _session_ctx(_r, _w):
        yield SimpleNamespace(initialize=lambda: asyncio.sleep(0))

    async def _run_mixed() -> None:
        with (
            patch("app.agent.mcp_client.streamable_http_client", _stream_ctx_mixed),
            patch("app.agent.mcp_client.ClientSession", _session_ctx),
        ):
            async with open_mcp_client(bearer_token="tok", mcp_server_url="http://example.invalid/mcp"):
                pass

    with pytest.raises(ServiceUnavailableError) as exc_info:
        asyncio.run(_run_mixed())
    assert exc_info.value.code == "mcp_connection_error"

    # 2. Genuine body error (ClosedResourceError inside caller block) must NOT be suppressed
    @asynccontextmanager
    async def _stream_ctx_ok(*_args, **_kwargs):
        yield ("r", "w", lambda: "sid")

    async def _run_body_error() -> None:
        with (
            patch("app.agent.mcp_client.streamable_http_client", _stream_ctx_ok),
            patch("app.agent.mcp_client.ClientSession", _session_ctx),
        ):
            async with open_mcp_client(bearer_token="tok", mcp_server_url="http://example.invalid/mcp"):
                raise anyio.ClosedResourceError("mid-call disconnect")

    with pytest.raises(anyio.ClosedResourceError):
        asyncio.run(_run_body_error())
