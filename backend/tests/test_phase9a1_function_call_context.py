"""Phase 9A-1 regression tests: function-call context preservation and discovery dedupe."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any

from google.genai import types
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import GenieAgentService, reset_chat_concurrency_state
from app.agent.conversation_manager import ConversationManager
from app.agent.gemini_client import ModelFunctionCall, ModelStreamChunk, ModelTurnResult
from app.agent.mcp_client import MCPToolCallResult, MCPToolDefinition
from app.agent.schemas import ChatRequest
from app.agent.system_prompt import build_system_prompt
from app.agent.tool_executor import MCPToolExecutor
from app.core.database import Base
from app.models import Conversation, User, UserProfile


def _make_sqlite_db(*, city: str = "Bengaluru", diet: str = "nonveg") -> tuple[Any, Session, User]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city=city, diet=diet, allergens=[])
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


def _discovery_tools() -> list[MCPToolDefinition]:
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
            input_schema={"type": "object", "properties": {"dish_id": {"type": "string"}, "quantity": {"type": "integer"}}},
        ),
        MCPToolDefinition(
            name="view_cart",
            description="View cart",
            input_schema={"type": "object", "properties": {}},
        ),
    ]


def test_stream_chat_preserves_original_function_call_content_and_thought_signature() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        sig = b"\x01\x02\x03thought-sig"
        fc_part = types.Part(
            function_call=types.FunctionCall(
                name="search_restaurants",
                args={"city": "Bengaluru", "search": "biryani"},
            ),
            thought_signature=sig,
        )
        original_model_content = types.Content(role="model", parts=[fc_part])

        seen_contents: list[list[Any]] = []
        mcp_calls: list[tuple[str, dict[str, Any]]] = []

        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _discovery_tools()

                async def call_tool(self, name: str, args: dict[str, Any]):
                    mcp_calls.append((name, dict(args)))
                    return MCPToolCallResult(
                        tool_name=name,
                        is_error=False,
                        payload={"items": [{"id": "R031", "name": "Biryani Express 31"}], "meta": {"total": 1}},
                    )

            yield FakeMCP()

        class InspectingGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, *, contents, **_kw):
                self.calls += 1
                seen_contents.append(list(contents))
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[
                            ModelFunctionCall(
                                name="search_restaurants",
                                args={"city": "Bengaluru", "search": "biryani"},
                            )
                        ],
                        raw_parts=[fc_part],
                        raw_content=original_model_content,
                    )
                    return
                yield ModelStreamChunk(text_delta="Found Biryani Express 31.")

        svc = GenieAgentService(db, gemini_client=InspectingGemini(), mcp_client_factory=mcp_factory)
        frames = asyncio.run(_collect_stream(svc, user, "find biryani"))
        events = _parse_sse(frames)
        assert dict(events)["done"]["status"] == "completed"
        assert len(mcp_calls) == 1

        # Second Gemini iteration must receive original model Content BEFORE function_response Content.
        iter2_contents = seen_contents[1]
        assert iter2_contents[-2] is original_model_content
        assert iter2_contents[-2].role == "model"
        assert iter2_contents[-2].parts[0].function_call.name == "search_restaurants"
        assert iter2_contents[-2].parts[0].thought_signature == sig
        assert iter2_contents[-1].role == "user"
        assert iter2_contents[-1].parts[0].function_response.name == "search_restaurants"
    finally:
        db.close()
        engine.dispose()


def test_stream_chat_preserves_multiple_function_calls_and_thought_signatures_across_chunks() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        p1 = types.Part(
            function_call=types.FunctionCall(name="search_restaurants", args={"city": "Bengaluru", "search": "biryani"}),
            thought_signature=b"sig-1",
        )
        p2 = types.Part(
            function_call=types.FunctionCall(name="get_menu", args={"restaurant_id": "R031"}),
            thought_signature=b"sig-2",
        )
        seen_contents: list[list[Any]] = []
        mcp_calls: list[tuple[str, dict[str, Any]]] = []

        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _discovery_tools()

                async def call_tool(self, name: str, args: dict[str, Any]):
                    mcp_calls.append((name, dict(args)))
                    return MCPToolCallResult(
                        tool_name=name,
                        is_error=False,
                        payload={"items": [], "meta": {"total": 0}} if name == "search_restaurants" else {"restaurant": {"name": "Biryani Express 31"}, "dishes": []},
                    )

            yield FakeMCP()

        class MultiCallGemini:
            def __init__(self) -> None:
                self.calls = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, *, contents, **_kw):
                self.calls += 1
                seen_contents.append(list(contents))
                if self.calls == 1:
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": "biryani"})],
                        raw_parts=[p1],
                        raw_content=types.Content(role="model", parts=[p1]),
                    )
                    yield ModelStreamChunk(
                        function_calls=[ModelFunctionCall("get_menu", {"restaurant_id": "R031"})],
                        raw_parts=[p2],
                        raw_content=types.Content(role="model", parts=[p2]),
                    )
                    return
                yield ModelStreamChunk(text_delta="Done checking both.")

        svc = GenieAgentService(db, gemini_client=MultiCallGemini(), mcp_client_factory=mcp_factory)
        frames = asyncio.run(_collect_stream(svc, user, "check biryani"))
        assert dict(_parse_sse(frames))["done"]["status"] == "completed"
        assert len(mcp_calls) == 2

        iter2_contents = seen_contents[1]
        model_turn = iter2_contents[-2]
        fn_resp_turn = iter2_contents[-1]
        assert model_turn.role == "model"
        assert len(model_turn.parts) == 2
        assert model_turn.parts[0].thought_signature == b"sig-1"
        assert model_turn.parts[1].thought_signature == b"sig-2"
        assert fn_resp_turn.role == "user"
        assert [p.function_response.name for p in fn_resp_turn.parts] == ["search_restaurants", "get_menu"]
    finally:
        db.close()
        engine.dispose()


def test_tool_executor_dedupes_discovery_calls_and_allows_mutations_and_new_turns() -> None:
    engine, db, user = _make_sqlite_db()
    try:
        conv = Conversation(user_id=user.id, title="t", checkout_state="DISCOVERY")
        db.add(conv)
        db.commit()
        db.refresh(conv)
        calls: list[tuple[str, dict[str, Any]]] = []

        class CountingMCP:
            async def call_tool(self, name: str, args: dict[str, Any]):
                calls.append((name, dict(args)))
                if name == "search_restaurants":
                    return MCPToolCallResult(tool_name=name, is_error=False, payload={"items": [], "meta": {"total": 0}})
                if name == "get_menu":
                    return MCPToolCallResult(tool_name=name, is_error=False, payload={"restaurant": {"name": "R"}, "dishes": []})
                return MCPToolCallResult(tool_name=name, is_error=False, payload={"item_count": 1, "estimated_total": "100.00"})

        allowed = {"search_restaurants", "get_menu", "add_to_cart", "view_cart"}
        ex = MCPToolExecutor(
            mcp_client=CountingMCP(),  # type: ignore[arg-type]
            allowed_tool_names=allowed,
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )

        # Identical search_restaurants (even with different key insertion order) blocked.
        r1 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru", "search": "biryani"}))
        r2 = asyncio.run(ex.execute("search_restaurants", {"search": "biryani", "city": "Bengaluru"}))
        assert r1.activity.status == "success"
        assert r2.activity.status == "blocked"
        assert r2.response_payload["code"] == "duplicate_tool_call"
        assert "previous result" in r2.response_payload["message"].lower()

        # Different arguments allowed.
        r3 = asyncio.run(ex.execute("search_restaurants", {"city": "Bengaluru", "cuisine": "North Indian"}))
        assert r3.activity.status == "success"

        # Identical get_menu blocked; different restaurant_id allowed.
        m1 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R031"}))
        m2 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R031"}))
        m3 = asyncio.run(ex.execute("get_menu", {"restaurant_id": "R001"}))
        assert m1.activity.status == "success"
        assert m2.activity.status == "blocked"
        assert m2.response_payload["code"] == "duplicate_tool_call"
        assert m3.activity.status == "success"

        # Mutating tools & unrelated tools are NOT deduplicated.
        a1 = asyncio.run(ex.execute("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
        a2 = asyncio.run(ex.execute("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
        v1 = asyncio.run(ex.execute("view_cart", {}))
        v2 = asyncio.run(ex.execute("view_cart", {}))
        assert all(x.activity.status == "success" for x in (a1, a2, v1, v2))
        assert len(calls) == 8  # 2 searches + 2 menus + 2 add_to_cart + 2 view_cart

        # New user turn (new executor instance) resets deduplication state.
        ex_turn2 = MCPToolExecutor(
            mcp_client=CountingMCP(),  # type: ignore[arg-type]
            allowed_tool_names=allowed,
            conversation=conv,
            conversation_manager=ConversationManager(db),
        )
        r_new = asyncio.run(ex_turn2.execute("search_restaurants", {"city": "Bengaluru", "search": "biryani"}))
        assert r_new.activity.status == "success"
        assert len(calls) == 9
    finally:
        db.close()
        engine.dispose()


def test_duplicate_response_and_bengaluru_biryani_no_match_finish_under_limit() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db(city="Bengaluru")
    try:
        mcp_calls: list[str] = []

        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _discovery_tools()

                async def call_tool(self, name: str, args: dict[str, Any]):
                    mcp_calls.append(name)
                    if name == "search_restaurants":
                        if args.get("cuisine") == "Biryani":
                            return MCPToolCallResult(name, False, {"items": [], "meta": {"total": 0}})
                        return MCPToolCallResult(
                            name,
                            False,
                            {"items": [{"id": "R031", "name": "Biryani Express 31", "cuisine": "Desserts"}], "meta": {"total": 1}},
                        )
                    return MCPToolCallResult(
                        name,
                        False,
                        {
                            "restaurant": {"id": "R031", "name": "Biryani Express 31", "cuisine": "Desserts"},
                            "dishes": [{"id": "D0751", "name": "Gulab Jamun"}],
                        },
                    )

            yield FakeMCP()

        class BengaluruBiryaniGemini:
            def __init__(self) -> None:
                self.iter = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.iter += 1
                if self.iter == 1:
                    yield ModelStreamChunk(function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "cuisine": "Biryani"})])
                elif self.iter == 2:
                    yield ModelStreamChunk(function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": "biryani"})])
                elif self.iter == 3:
                    yield ModelStreamChunk(function_calls=[ModelFunctionCall("get_menu", {"restaurant_id": "R031"})])
                elif self.iter == 4:
                    # Simulate a duplicate retry — executor blocks it without calling MCP.
                    yield ModelStreamChunk(function_calls=[ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": "biryani"})])
                else:
                    yield ModelStreamChunk(
                        text_delta=(
                            "I couldn't find any biryani dishes in Bengaluru. "
                            "Biryani Express 31 only serves desserts like Gulab Jamun. "
                            "Would you like North Indian or South Indian options instead?"
                        )
                    )

        svc = GenieAgentService(db, gemini_client=BengaluruBiryaniGemini(), mcp_client_factory=mcp_factory)
        frames = asyncio.run(_collect_stream(svc, user, "i craving of eating briyani"))
        events = _parse_sse(frames)

        assert dict(events)["done"]["status"] == "completed"
        assert len(mcp_calls) == 3  # 4th call blocked by duplicate guard
        tool_events = [d for n, d in events if n == "tool_completed"]
        assert len(tool_events) == 4
        assert tool_events[3]["status"] == "blocked"
        assert tool_events[3]["error_code"] == "duplicate_tool_call"
        assert "couldn't find any biryani dishes in Bengaluru" in dict(events)["assistant_message"]["response"]
    finally:
        db.close()
        engine.dispose()


def test_system_prompt_contains_discovery_stopping_rules() -> None:
    prompt = build_system_prompt(user_city=None, user_diet="veg")
    assert "Do not repeat identical or equivalent restaurant searches" in prompt
    assert "Once a suitable restaurant is found, present it" in prompt
    assert "menu does not contain the requested dish" in prompt
    assert "Ask for the city if it is genuinely missing" in prompt


def test_duplicate_calls_within_same_gemini_response_are_deduped() -> None:
    reset_chat_concurrency_state()
    engine, db, user = _make_sqlite_db()
    try:
        mcp_calls: list[str] = []

        @asynccontextmanager
        async def mcp_factory(_token: str):
            class FakeMCP:
                async def discover_tools(self):
                    return _discovery_tools()

                async def call_tool(self, name: str, _args: dict[str, Any]):
                    mcp_calls.append(name)
                    return MCPToolCallResult(name, False, {"items": [], "meta": {"total": 0}})

            yield FakeMCP()

        class SameTurnDupGemini:
            def __init__(self) -> None:
                self.iter = 0

            async def generate_turn(self, **_kw):
                return ModelTurnResult(text="unused")

            async def stream_turn(self, **_kw):
                self.iter += 1
                if self.iter == 1:
                    yield ModelStreamChunk(
                        function_calls=[
                            ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "search": "biryani"}),
                            ModelFunctionCall("search_restaurants", {"search": "biryani", "city": "Bengaluru"}),
                        ]
                    )
                    return
                yield ModelStreamChunk(text_delta="No matching biryani restaurants found.")

        svc = GenieAgentService(db, gemini_client=SameTurnDupGemini(), mcp_client_factory=mcp_factory)
        frames = asyncio.run(_collect_stream(svc, user, "biryani"))
        events = _parse_sse(frames)
        assert dict(events)["done"]["status"] == "completed"
        assert len(mcp_calls) == 1
        tool_events = [d for n, d in events if n == "tool_completed"]
        assert [t["status"] for t in tool_events] == ["success", "blocked"]
        assert tool_events[1]["error_code"] == "duplicate_tool_call"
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
