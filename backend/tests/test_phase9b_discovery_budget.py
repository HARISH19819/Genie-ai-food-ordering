"""Phase 9B regression tests: per-turn discovery budget and final no-tools synthesis."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import GenieAgentService, reset_chat_concurrency_state
from app.agent.conversation_manager import ConversationManager
from app.agent.gemini_client import ModelFunctionCall, ModelStreamChunk, ModelTurnResult
from app.agent.mcp_client import MCPToolCallResult, MCPToolDefinition
from app.agent.schemas import ChatRequest
from app.agent.tool_executor import MCPToolExecutor
from app.core.database import Base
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
    user.profile = UserProfile(city="Bengaluru", diet="nonveg", allergens=[])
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


def _tools() -> list[MCPToolDefinition]:
    return [
        MCPToolDefinition(
            name="search_restaurants",
            description="Search restaurants",
            input_schema={"type": "object", "properties": {"city": {"type": "string"}, "search": {"type": "string"}}},
        ),
        MCPToolDefinition(
            name="get_menu",
            description="Get menu",
            input_schema={"type": "object", "properties": {"restaurant_id": {"type": "string"}}},
        ),
        MCPToolDefinition(
            name="add_to_cart",
            description="Add dish",
            input_schema={"type": "object", "properties": {"dish_id": {"type": "string"}}},
        ),
        MCPToolDefinition(
            name="view_cart",
            description="View cart",
            input_schema={"type": "object", "properties": {}},
        ),
    ]


def test_discovery_budget_caps_varied_searches_and_menus_and_resets_next_turn() -> None:
    engine, db, user = _make_sqlite_db()
    try:
        conv = Conversation(user_id=user.id, title="t", checkout_state="DISCOVERY")
        db.add(conv)
        db.commit()
        db.refresh(conv)
        mcp_calls: list[tuple[str, dict[str, Any]]] = []

        class CountingMCP:
            async def call_tool(self, name: str, args: dict[str, Any]):
                mcp_calls.append((name, dict(args)))
                if name == "search_restaurants":
                    return MCPToolCallResult(name, False, {"items": [], "meta": {"total": 0}})
                if name == "get_menu":
                    return MCPToolCallResult(name, False, {"restaurant": {"name": "R"}, "dishes": []})
                return MCPToolCallResult(name, False, {"item_count": 1, "estimated_total": "100.00"})

        allowed = {"search_restaurants", "get_menu", "add_to_cart", "view_cart"}
        ex = MCPToolExecutor(
            mcp_client=CountingMCP(),  # type: ignore[arg-type]
            allowed_tool_names=allowed,
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )

        # 3 distinct searches allowed; 4th distinct search blocked with search_budget_reached.
        s1 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru", "search": "briyani"}))
        s2 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru", "search": "biryani"}))
        s3 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru", "cuisine": "North Indian"}))
        s4 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru"}))
        assert [x.activity.status for x in (s1, s2, s3)] == ["success", "success", "success"]
        assert s4.activity.status == "blocked"
        assert s4.response_payload["code"] == "search_budget_reached"

        # 2 distinct menu calls allowed; 3rd blocked with menu_budget_reached.
        m1 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R031"}))
        m2 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R073"}))
        m3 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R001"}))
        assert [x.activity.status for x in (m1, m2)] == ["success", "success"]
        assert m3.activity.status == "blocked"
        assert m3.response_payload["code"] == "menu_budget_reached"

        # Mutating / cart tools unaffected by discovery budget.
        assert asyncio.run(ex.execute("add_to_cart", {"dish_id": "D0001"})).activity.status == "success"
        assert asyncio.run(ex.execute("view_cart", {})).activity.status == "success"
        assert len(mcp_calls) == 7  # 3 searches + 2 menus + 1 add + 1 view

        # New user turn resets budgets cleanly.
        ex2 = MCPToolExecutor(
            mcp_client=CountingMCP(),  # type: ignore[arg-type]
            allowed_tool_names=allowed,
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )
        assert asyncio.run(ex2.execute("search_restaurants", {"city": "Bengaluru"})).activity.status == "success"
        assert len(mcp_calls) == 8
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_runs_no_tools_synthesis_on_varied_biryani_crawl() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        mcp_calls: list[str] = []
        seen_tools_per_call: list[list[str]] = []

        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _tools()

                async def call_tool(self, name: str, _args: dict[str, Any]):
                    mcp_calls.append(name)
                    if name == "search_restaurants":
                        return MCPToolCallResult(name, False, {"items": [], "meta": {"total": 20}})
                    return MCPToolCallResult(name, False, {"restaurant": {"name": "R"}, "dishes": []})

            yield FakeMCP()

        # Simulate Gemini always requesting a distinct search_restaurants call until tools=[].
        class EndlessSearchGemini:
            def __init__(self) -> None:
                self.n = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, *, tools, **_kw):
                seen_tools_per_call.append([t.name for t in tools])
                if not tools:
                    yield ModelStreamChunk(
                        text_delta=(
                            "No biryani restaurants are available in Bengaluru right now "
                            "(restaurants open at 10:00 AM IST). Would you like to check back later?"
                        )
                    )
                    return
                self.n += 1
                yield ModelStreamChunk(
                    function_calls=[
                        ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": f"q{self.n}"})
                    ]
                )

        svc = GenieAgentService(db, gemini_client=EndlessSearchGemini(), mcp_client_factory=mcp_factory)

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="i am craving of eating briyani"),
                )
            ]

        frames = asyncio.run(_run())
        events = _parse_sse(frames)

        # Only 3 real MCP search calls ever ran; iterations 4..8 were blocked by search_budget_reached.
        assert len(mcp_calls) == 3
        tool_events = [d for n, d in events if n == "tool_completed"]
        assert len(tool_events) == 8
        assert [t["status"] for t in tool_events[:3]] == ["success", "success", "success"]
        assert all(t["error_code"] == "search_budget_reached" for t in tool_events[3:])

        # Final synthesis call received tools=[] and produced a real grounded answer (status=completed).
        assert seen_tools_per_call[-1] == []
        assert dict(events)["done"]["status"] == "completed"
        assert "No biryani restaurants are available in Bengaluru" in dict(events)["assistant_message"]["response"]
        assert "maximum number of tool steps" not in dict(events)["assistant_message"]["response"]
    finally:
        db.close()
        engine.dispose()


def test_run_chat_synthesis_and_stream_chat_synthesis_failure_fallback() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _tools()

                async def call_tool(self, name: str, _args: dict[str, Any]):
                    return MCPToolCallResult(name, False, {"items": [], "meta": {"total": 0}})

            yield FakeMCP()

        class RunChatEndlessGemini:
            def __init__(self) -> None:
                self.n = 0

            async def generate_turn(self, *, tools, **_kw):
                if not tools:
                    return ModelTurnResult(text="No matching restaurants found in Bengaluru.")
                self.n += 1
                return ModelTurnResult(
                    function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": f"v{self.n}"})]
                )

            async def stream_turn(self, *, tools, **_kw):
                if not tools:
                    raise RuntimeError("synthesis failed")
                self.n += 1
                yield ModelStreamChunk(
                    function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": f"s{self.n}"})]
                )

        svc = GenieAgentService(db, gemini_client=RunChatEndlessGemini(), mcp_client_factory=mcp_factory)
        resp = asyncio.run(svc.run_chat(user=user, bearer_token="tok", payload=ChatRequest(message="biryani")))
        assert resp.status == "completed"
        assert "No matching restaurants found in Bengaluru." in resp.response

        async def _run() -> list[str]:
            return [
                f
                async for f in svc.stream_chat(
                    user=user,
                    bearer_token="tok",
                    payload=ChatRequest(message="biryani"),
                )
            ]

        frames = asyncio.run(_run())
        events = _parse_sse(frames)
        assert dict(events)["done"]["status"] == "limit_reached"
        assert "maximum number of tool steps" in dict(events)["assistant_message"]["response"]
    finally:
        db.close()
        engine.dispose()
