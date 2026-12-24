"""Phase 3 tests: Gemini agent orchestration, real MCP client, SSE, and guardrails.

Uses deterministic mocked Gemini responses paired with a REAL local Uvicorn
Streamable HTTP ``/mcp`` server and the official Python MCP client SDK so
every tool call, guardrail, checkout state transition, and SSE event order is
verified without requiring a paid Gemini API key.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.agent_service import GenieAgentService
from app.agent.gemini_client import (
    GoogleGeminiClient,
    ModelFunctionCall,
    ModelStreamChunk,
    ModelTurnResult,
)
from app.agent.intent_parser import (
    is_explicit_confirmation,
    is_explicit_decline,
    is_explicit_high_value_confirmation,
)
from app.agent.mcp_client import MCPToolDefinition, open_mcp_client
from app.agent.response_formatter import redact_secrets
from app.agent.schemas import ChatRequest, CheckoutState
from app.core.config import get_settings
from app.core.constants import MCP_TOOL_NAMES
from app.core.database import Base, create_db_engine, get_db
from app.core.exceptions import ServiceUnavailableError
from app.core.security import decode_access_token
from app.main import create_app
from app.mcp.dependencies import set_mcp_session_factory_override
from app.models import Conversation, Dish, Order, OrderConfirmation, User
from scripts.seed_database import seed_session

TEST_JWT_SECRET = "test-secret-key-for-phase-3-agent-tests-123456789"


class ScriptedGeminiClient:
    """Deterministic test double implementing ``GeminiClientProtocol``."""

    def __init__(self, turns: list[ModelTurnResult]) -> None:
        self._turns = list(turns)
        self.calls: list[dict[str, Any]] = []

    async def generate_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> ModelTurnResult:
        self.calls.append(
            {
                "system_instruction": system_instruction,
                "contents": list(contents),
                "tool_names": [t.name for t in tools],
            }
        )
        if not self._turns:
            return ModelTurnResult(text="Done.")
        return self._turns.pop(0)

    async def stream_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> AsyncIterator[ModelStreamChunk]:
        result = await self.generate_turn(
            system_instruction=system_instruction,
            contents=contents,
            tools=tools,
        )
        if result.function_calls:
            yield ModelStreamChunk(function_calls=result.function_calls)
            return
        # Stream realistic progressive chunks
        words = result.text.split(" ")
        for idx, word in enumerate(words):
            suffix = " " if idx < len(words) - 1 else ""
            yield ModelStreamChunk(text_delta=word + suffix)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _run_uvicorn(app):
    port = _find_free_port()
    server = uvicorn.Server(
        uvicorn.Config(app=app, host="127.0.0.1", port=port, log_level="error", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5.0)
        raise RuntimeError("Uvicorn test server failed to start.")
    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=10.0)


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        ev_data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                ev_data += line[5:].strip()
        if ev_name and ev_data:
            events.append((ev_name, json.loads(ev_data)))
    return events


def _find_dish(factory, *, restaurant_id: str, veg_type: str, has_allergen: str | None = None, no_allergens: bool = False, min_price: Decimal | None = None) -> Dish:
    with factory() as db:
        stmt = select(Dish).where(Dish.restaurant_id == restaurant_id, Dish.veg_type == veg_type)
        if min_price is not None:
            stmt = stmt.where(Dish.price >= min_price)
        for d in db.execute(stmt.order_by(Dish.id.asc())).scalars().all():
            if has_allergen and has_allergen not in d.allergens:
                continue
            if no_allergens and d.allergens:
                continue
            return d
    raise AssertionError("No matching dish found.")


@pytest.fixture
def phase3_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "gemini_api_key", "CHANGE_ME")

    db_path = tmp_path / "test_agent_phase3.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 5.0},
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, _conn_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        seed_session(db)

    set_mcp_session_factory_override(factory)
    app = create_app()

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with _run_uvicorn(app) as base_url:
            monkeypatch.setattr(settings, "mcp_server_url", f"{base_url}/mcp")
            yield base_url, factory, app
    finally:
        set_mcp_session_factory_override(None)
        app.dependency_overrides.clear()
        engine.dispose()


def test_intent_parser_and_secret_redaction() -> None:
    assert is_explicit_confirmation("Yes, confirm and place my order") is True
    assert is_explicit_confirmation("No, wait do not place it") is False
    assert is_explicit_decline("Cancel that, change the dish") is True
    assert is_explicit_high_value_confirmation("Yes, I confirm the high-value order") is True
    assert is_explicit_high_value_confirmation("maybe later") is False

    fake_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjMifQ.signature123456"
    fake_key = "AIzaSyD1234567890abcdefghijklmnopqrs"
    assert "[REDACTED]" in redact_secrets(f"Bearer {fake_jwt}")
    assert fake_key not in redact_secrets(f"key={fake_key}")


def test_missing_gemini_key_fails_explicitly_without_fake_response(phase3_env) -> None:
    base_url, _factory, _app = phase3_env
    token = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Direct client check
    with pytest.raises(ServiceUnavailableError) as exc_info:
        GoogleGeminiClient(api_key="CHANGE_ME")
    assert exc_info.value.code == "gemini_not_configured"

    # POST /api/chat returns 503 with safe error
    r_chat = httpx.post(f"{base_url}/api/chat", json={"message": "Find dosa"}, headers=headers)
    assert r_chat.status_code == 503
    assert r_chat.json()["code"] == "gemini_not_configured"

    # POST /api/chat/stream emits error + done SSE events
    r_stream = httpx.post(f"{base_url}/api/chat/stream", json={"message": "Find dosa"}, headers=headers)
    assert r_stream.status_code == 200
    events = _parse_sse(r_stream.text)
    names = [e[0] for e in events]
    assert "conversation_started" in names
    assert "error" in names
    assert names[-1] == "done"
    assert any(d.get("code") == "gemini_not_configured" for n, d in events if n == "error")


def test_agent_full_orchestration_guardrails_and_state_machine(phase3_env) -> None:
    base_url, factory, _app = phase3_env
    mcp_url = f"{base_url}/mcp"

    token_a = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    token_b = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]

    uid_a = decode_access_token(token_a).user_id
    veg_safe = _find_dish(factory, restaurant_id="R001", veg_type="veg", no_allergens=True, min_price=Decimal("250"))
    nonveg_dish = _find_dish(factory, restaurant_id="R001", veg_type="nonveg", no_allergens=True)
    peanut_dish = _find_dish(factory, restaurant_id="R001", veg_type="veg", has_allergen="peanut")

    def mcp_factory(tok: str):
        return open_mcp_client(bearer_token=tok, mcp_server_url=mcp_url)

    async def _run() -> None:
        # 1. Turn 1: User asks to place order without preview -> blocked by state machine
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            gemini = ScriptedGeminiClient(
                [
                    ModelTurnResult(
                        function_calls=[ModelFunctionCall("place_order", {"confirmation_id": "fake-id-1234567890"})]
                    ),
                    ModelTurnResult(text="I need to preview your order first."),
                ]
            )
            svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=mcp_factory)
            r1 = await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(message="Order immediately without preview"),
            )
            conv_id = r1.conversation_id
            assert set(gemini.calls[0]["tool_names"]) == set(MCP_TOOL_NAMES)
            assert r1.tool_activity[0].status == "blocked"
            assert r1.tool_activity[0].error_code == "preview_required"

        # 2. Turn 2: Search -> menu (R007 injection) -> diet reject -> allergen reject -> fake order -> bad rest -> add -> view -> preview
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            gemini = ScriptedGeminiClient(
                [
                    ModelTurnResult(
                        function_calls=[
                            ModelFunctionCall("search_restaurants", {"city": "Bengaluru", "page_size": 3}),
                            ModelFunctionCall("get_menu", {"restaurant_id": "R007"}),
                            ModelFunctionCall("get_menu", {"restaurant_id": "R999"}),
                            ModelFunctionCall("track_order", {"order_id": "not-a-uuid"}),
                            ModelFunctionCall("add_to_cart", {"dish_id": nonveg_dish.id, "quantity": 1}),
                            ModelFunctionCall("add_to_cart", {"dish_id": peanut_dish.id, "quantity": 1}),
                        ]
                    ),
                    ModelTurnResult(
                        function_calls=[
                            ModelFunctionCall("add_to_cart", {"dish_id": veg_safe.id, "quantity": 1}),
                            ModelFunctionCall("view_cart", {}),
                            ModelFunctionCall("preview_order", {}),
                        ]
                    ),
                    ModelTurnResult(text="Here is your order preview. Please confirm to place it."),
                ]
            )
            svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=mcp_factory)
            r2 = await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Find veg food in Bengaluru and preview"),
            )
            assert r2.status == "awaiting_confirmation"
            assert r2.checkout_state == CheckoutState.AWAITING_CONFIRMATION
            # Verify diet, allergen, nonexistent restaurant, and fake order ID all returned errors
            err_codes = {a.error_code for a in r2.tool_activity if a.status == "error"}
            assert {"diet_violation", "allergen_conflict", "restaurant_not_found", "invalid_order_id"}.issubset(err_codes)
            # No order placed during preview!
            assert db.execute(select(func.count()).select_from(Order)).scalar_one() == 0

        # 3. Turn 3: User tries to proceed without clear approval -> place_order blocked
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            gemini = ScriptedGeminiClient(
                [
                    ModelTurnResult(function_calls=[ModelFunctionCall("place_order", {"confirmation_id": "ignored"})]),
                    ModelTurnResult(text="Please reply yes to confirm placing your order."),
                ]
            )
            svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=mcp_factory)
            r3 = await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Hmm tell me the weather"),
            )
            assert r3.tool_activity[0].status == "blocked"
            assert r3.tool_activity[0].error_code == "explicit_confirmation_required"

        # 4. Turn 4: User declines -> confirmation cleared
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            gemini = ScriptedGeminiClient([ModelTurnResult(text="Okay, I won't place that order.")])
            svc = GenieAgentService(db, gemini_client=gemini, mcp_client_factory=mcp_factory)
            r4 = await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="No, cancel that"),
            )
            assert r4.checkout_state == CheckoutState.CART_UPDATED
            assert db.execute(select(func.count()).select_from(Order)).scalar_one() == 0

        # 5. Turn 5: Preview -> expired confirmation blocked
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            svc = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(
                    [
                        ModelTurnResult(function_calls=[ModelFunctionCall("preview_order", {})]),
                        ModelTurnResult(text="Preview ready."),
                    ]
                ),
                mcp_client_factory=mcp_factory,
            )
            await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Preview again"),
            )
            c = db.execute(select(Conversation).where(Conversation.id == conv_id)).scalar_one()
            c.pending_confirmation_expires_at = datetime.now(timezone.utc) - timedelta(minutes=2)
            db.commit()

            svc2 = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient([ModelTurnResult(text="Your preview expired.")]),
                mcp_client_factory=mcp_factory,
            )
            r5 = await svc2.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Yes, confirm"),
            )
            assert r5.checkout_state == CheckoutState.CART_UPDATED

        # 6. Turn 6: High-value (> INR 2,000) order -> explicit confirm -> duplicate retry blocked -> track -> cancel
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            svc = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(
                    [
                        ModelTurnResult(
                            function_calls=[
                                ModelFunctionCall("add_to_cart", {"dish_id": veg_safe.id, "quantity": 9}),
                                ModelFunctionCall("preview_order", {}),
                            ]
                        ),
                        ModelTurnResult(text="This exceeds INR 2,000. Please confirm high-value order."),
                    ]
                ),
                mcp_client_factory=mcp_factory,
            )
            r_hv = await svc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Add 9 more and preview"),
            )
            assert r_hv.requires_high_value_confirm is True
            assert r_hv.checkout_state == CheckoutState.AWAITING_CONFIRMATION

            # Explicit high-value confirmation + attempted duplicate place_order in SAME turn
            svc_place = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(
                    [
                        ModelTurnResult(
                            function_calls=[
                                ModelFunctionCall("place_order", {"confirmation_id": "ignored"}),
                                ModelFunctionCall("place_order", {"confirmation_id": "ignored"}),
                            ]
                        ),
                        ModelTurnResult(text="Order placed successfully!"),
                    ]
                ),
                mcp_client_factory=mcp_factory,
            )
            r_placed = await svc_place.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(
                    conversation_id=conv_id,
                    message="Yes, I confirm the high-value order",
                ),
            )
            assert r_placed.checkout_state == CheckoutState.ORDER_PLACED
            assert r_placed.tool_activity[0].status == "success"
            assert r_placed.tool_activity[1].status == "blocked"
            assert r_placed.tool_activity[1].error_code == "duplicate_order_call_blocked"
            assert db.execute(select(func.count()).select_from(Order)).scalar_one() == 1
            placed_order_id = str(db.execute(select(Order.id)).scalar_one())

            # Track & cancel via agent
            svc_tc = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(
                    [
                        ModelTurnResult(function_calls=[ModelFunctionCall("track_order", {"order_id": placed_order_id})]),
                        ModelTurnResult(function_calls=[ModelFunctionCall("cancel_order", {"order_id": placed_order_id, "reason": "Test"})]),
                        ModelTurnResult(text="Your order has been cancelled."),
                    ]
                ),
                mcp_client_factory=mcp_factory,
            )
            r_tc = await svc_tc.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Track and cancel my order"),
            )
            assert r_tc.checkout_state == CheckoutState.CANCELLED
            assert [a.status for a in r_tc.tool_activity] == ["success", "success"]

        # 7. Streaming SSE event order check
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            svc_stream = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(
                    [
                        ModelTurnResult(function_calls=[ModelFunctionCall("view_cart", {})]),
                        ModelTurnResult(text="Your cart is empty."),
                    ]
                ),
                mcp_client_factory=mcp_factory,
            )
            chunks: list[str] = []
            async for frame in svc_stream.stream_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Show my cart"),
            ):
                chunks.append(frame)
            events = _parse_sse("".join(chunks))
            ev_names = [e[0] for e in events]
            assert ev_names[0] == "conversation_started"
            assert "tool_started" in ev_names
            assert "tool_completed" in ev_names
            assert "assistant_delta" in ev_names
            assert "assistant_message" in ev_names
            assert ev_names[-1] == "done"

        # 8. Max tool iterations guardrail
        with factory() as db:
            user_a = db.execute(select(User).where(User.id == uid_a)).scalar_one()
            _ = user_a.profile
            infinite_calls = [
                ModelTurnResult(function_calls=[ModelFunctionCall("view_cart", {})])
                for _ in range(10)
            ]
            svc_limit = GenieAgentService(
                db,
                gemini_client=ScriptedGeminiClient(infinite_calls),
                mcp_client_factory=mcp_factory,
            )
            r_lim = await svc_limit.run_chat(
                user=user_a,
                bearer_token=token_a,
                payload=ChatRequest(conversation_id=conv_id, message="Loop forever"),
            )
            assert r_lim.status == "limit_reached"

        # 9. Cross-user conversation isolation via HTTP API
        h_a = {"Authorization": f"Bearer {token_a}"}
        h_b = {"Authorization": f"Bearer {token_b}"}
        assert httpx.get(f"{base_url}/api/chat/conversations", headers=h_a).json()["meta"]["total"] == 1
        assert httpx.get(f"{base_url}/api/chat/conversations/{conv_id}", headers=h_a).status_code == 200
        assert httpx.get(f"{base_url}/api/chat/conversations/{conv_id}", headers=h_b).status_code == 404
        assert httpx.delete(f"{base_url}/api/chat/conversations/{conv_id}", headers=h_b).status_code == 404
        assert httpx.delete(f"{base_url}/api/chat/conversations/{conv_id}", headers=h_a).status_code == 204
        assert httpx.get(f"{base_url}/api/chat/conversations/{conv_id}", headers=h_a).status_code == 404

    anyio.run(_run)


def test_live_neon_conversation_persistence_and_isolation() -> None:
    """Verify conversation tables, persistence, and isolation on live Neon PostgreSQL."""
    settings = get_settings()
    if not settings.is_postgresql or "CHANGE_ME" in settings.database_url:
        pytest.skip("No live PostgreSQL DATABASE_URL configured.")

    set_mcp_session_factory_override(None)
    app = create_app()
    engine = create_db_engine(settings.database_url)
    user_ids: list[uuid.UUID] = []

    try:
        with TestClient(app) as tc:
            t1 = tc.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
            ).json()["token"]
            t2 = tc.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
            ).json()["token"]
            u1, u2 = decode_access_token(t1).user_id, decode_access_token(t2).user_id
            user_ids.extend([u1, u2])

            with Session(engine) as db:
                conv = Conversation(user_id=u1, title="Neon conv check", checkout_state="DISCOVERY")
                db.add(conv)
                db.commit()
                cid = conv.id

            assert tc.get(f"/api/chat/conversations/{cid}", headers={"Authorization": f"Bearer {t1}"}).status_code == 200
            assert tc.get(f"/api/chat/conversations/{cid}", headers={"Authorization": f"Bearer {t2}"}).status_code == 404
            assert tc.delete(f"/api/chat/conversations/{cid}", headers={"Authorization": f"Bearer {t1}"}).status_code == 204
    finally:
        if user_ids:
            with Session(engine) as db:
                db.execute(delete(Conversation).where(Conversation.user_id.in_(user_ids)))
                db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
                db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(user_ids)))
                db.execute(delete(User).where(User.id.in_(user_ids)))
                db.commit()
        engine.dispose()


def test_optional_live_gemini_integration() -> None:
    """Optional real Gemini API check — skipped when GEMINI_API_KEY is unset/placeholder."""
    settings = get_settings()
    if not settings.gemini_api_key or settings.gemini_api_key.startswith("CHANGE_ME"):
        pytest.skip("GEMINI_API_KEY not configured (placeholder); skipping live Gemini test.")

    async def _call() -> None:
        client = GoogleGeminiClient()
        res = await client.generate_turn(
            system_instruction="Reply with one short word: OK.",
            contents=["Say OK"],
            tools=[],
        )
        assert res.text

    anyio.run(_call)
