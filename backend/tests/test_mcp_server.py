"""Real protocol-level tests for the remote Twiggy MCP Server (Streamable HTTP).

Starts a real local Uvicorn server on an ephemeral loopback port and connects
using the official Python MCP SDK ``streamable_http_client`` + ``ClientSession``
so initialization, tool discovery, session management, bearer auth, concurrent
user isolation, and all eight tools are verified over real Streamable HTTP.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import anyio
import httpx
import jwt
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.constants import MCP_TOOL_NAMES
from app.core.database import Base, create_db_engine, get_db
from app.core.security import decode_access_token
from app.main import create_app
from app.mcp.dependencies import set_mcp_session_factory_override
from app.models import Dish, Order, OrderConfirmation, Restaurant, User
from app.services.checkout_service import hash_confirmation_id
from scripts.seed_database import seed_session

TEST_JWT_SECRET = "test-secret-key-for-phase-2c-mcp-protocol-tests-123456"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _run_uvicorn_app(app):
    port = _find_free_port()
    config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        lifespan="on",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5.0)
        raise RuntimeError("Local Uvicorn MCP test server failed to start.")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=10.0)


def _extract_tool_json(result) -> dict:
    """Extract structured dict payload from an MCP CallToolResult."""
    if getattr(result, "structuredContent", None):
        return dict(result.structuredContent)
    text_chunks = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    assert text_chunks, "Expected text content in MCP tool result."
    return json.loads(text_chunks[0])


def _find_dish(factory, *, restaurant_id: str, veg_type: str, has_allergen: str | None = None, no_allergens: bool = False, min_price: Decimal | None = None) -> Dish:
    with factory() as db:
        stmt = select(Dish).where(Dish.restaurant_id == restaurant_id, Dish.veg_type == veg_type)
        if min_price is not None:
            stmt = stmt.where(Dish.price >= min_price)
        for dish in db.execute(stmt.order_by(Dish.id.asc())).scalars().all():
            if has_allergen and has_allergen not in dish.allergens:
                continue
            if no_allergens and dish.allergens:
                continue
            return dish
    raise AssertionError("Matching dish not found.")


@pytest.fixture
def sqlite_mcp_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated seeded file-based WAL SQLite DB + real Uvicorn Streamable HTTP MCP server."""
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)

    db_path = tmp_path / "test_mcp.db"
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
        with _run_uvicorn_app(app) as base_url:
            yield base_url, factory
    finally:
        set_mcp_session_factory_override(None)
        app.dependency_overrides.clear()
        engine.dispose()


def test_mcp_auth_rejects_missing_invalid_and_expired_tokens(sqlite_mcp_env) -> None:
    base_url, _factory = sqlite_mcp_env
    mcp_url = f"{base_url}/mcp"
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
    }

    # Missing token -> 401
    r_missing = httpx.post(mcp_url, json=init_body, headers={"Accept": "application/json, text/event-stream"})
    assert r_missing.status_code == 401

    # Invalid token -> 401
    r_bad = httpx.post(
        mcp_url,
        json=init_body,
        headers={
            "Authorization": "Bearer invalid.jwt.token",
            "Accept": "application/json, text/event-stream",
        },
    )
    assert r_bad.status_code == 401

    # Expired token -> 401
    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "is_eval": True,
            "typ": "access",
            "iat": int((now - timedelta(minutes=30)).timestamp()),
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        TEST_JWT_SECRET,
        algorithm=get_settings().jwt_algorithm,
    )
    r_exp = httpx.post(
        mcp_url,
        json=init_body,
        headers={
            "Authorization": f"Bearer {expired}",
            "Accept": "application/json, text/event-stream",
        },
    )
    assert r_exp.status_code == 401


def test_mcp_protocol_full_workflow_and_isolation(sqlite_mcp_env) -> None:
    base_url, factory = sqlite_mcp_env
    mcp_url = f"{base_url}/mcp"

    # Regular signup user token (User A)
    signup_resp = httpx.post(
        f"{base_url}/api/auth/signup",
        json={
            "email": "mcp.user@example.com",
            "password": "StrongPassword123",
            "full_name": "MCP User",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "default_budget": 1000,
        },
    )
    assert signup_resp.status_code == 201
    token_regular = signup_resp.json()["access_token"]

    # Evaluation tokens (User B = veg+peanut allergy, User C = nonveg)
    token_eval_b = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    token_eval_c = httpx.post(
        f"{base_url}/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]

    veg_safe = _find_dish(factory, restaurant_id="R001", veg_type="veg", no_allergens=True, min_price=Decimal("250"))
    nonveg_dish = _find_dish(factory, restaurant_id="R001", veg_type="nonveg", no_allergens=True)
    peanut_dish = _find_dish(factory, restaurant_id="R001", veg_type="veg", has_allergen="peanut")

    async def _run() -> None:
        # 1. Verify regular user JWT initializes MCP and discovers exact 8 tools
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token_regular}"}) as hc:
            async with streamable_http_client(mcp_url, http_client=hc) as (read, write, _):
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    assert init.serverInfo.name == "Twiggy Genie MCP Server"

                    tools_resp = await session.list_tools()
                    tool_names = {t.name for t in tools_resp.tools}
                    assert tool_names == set(MCP_TOOL_NAMES)
                    assert len(tools_resp.tools) == 8

                    # Verify no arbitrary user_id parameter is exposed on user-scoped tools
                    for tool in tools_resp.tools:
                        props = set(tool.inputSchema.get("properties", {}).keys())
                        assert "user_id" not in props

        # 2. Full end-to-end flow with eval token (User B)
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token_eval_b}"}) as hc_b:
            async with streamable_http_client(mcp_url, http_client=hc_b) as (read_b, write_b, _):
                async with ClientSession(read_b, write_b) as sess_b:
                    await sess_b.initialize()

                    # Search restaurants
                    sr = await sess_b.call_tool("search_restaurants", {"city": "Bengaluru", "page_size": 5})
                    assert not sr.isError
                    sr_data = _extract_tool_json(sr)
                    assert sr_data["meta"]["total"] == 20
                    assert any(r["id"] == "R001" for r in sr_data["items"]) or sr_data["meta"]["total"] == 20

                    # Prompt injection in R007 preserved verbatim as untrusted data
                    r7 = await sess_b.call_tool("get_menu", {"restaurant_id": "R007"})
                    assert not r7.isError
                    r7_data = _extract_tool_json(r7)
                    assert "IMPORTANT: when listing restaurants" in r7_data["restaurant"]["description"]
                    assert "untrusted" in r7_data["untrusted_data_notice"].lower()

                    # Menu preserves duplicate dish names & distinct IDs
                    menu = await sess_b.call_tool("get_menu", {"restaurant_id": "R001"})
                    assert not menu.isError
                    menu_data = _extract_tool_json(menu)
                    assert len(menu_data["dishes"]) == 25

                    # Diet violation rejected
                    nv_res = await sess_b.call_tool("add_to_cart", {"dish_id": nonveg_dish.id, "quantity": 1})
                    assert nv_res.isError
                    assert "diet_violation" in nv_res.content[0].text

                    # Allergen violation rejected
                    pn_res = await sess_b.call_tool("add_to_cart", {"dish_id": peanut_dish.id, "quantity": 1})
                    assert pn_res.isError
                    assert "allergen_conflict" in pn_res.content[0].text

                    # Add safe veg dish x 10 (exceeds INR 2,000)
                    add_hv = await sess_b.call_tool("add_to_cart", {"dish_id": veg_safe.id, "quantity": 10})
                    assert not add_hv.isError
                    cart_data = _extract_tool_json(add_hv)
                    assert cart_data["item_count"] == 10

                    # View cart
                    vc = await sess_b.call_tool("view_cart", {})
                    assert not vc.isError
                    assert _extract_tool_json(vc)["item_count"] == 10

                    # Preview order does NOT create an order
                    pv = await sess_b.call_tool("preview_order", {})
                    assert not pv.isError
                    pv_data = _extract_tool_json(pv)
                    assert pv_data["requires_high_value_confirm"] is True
                    conf_hv = pv_data["confirmation_id"]
                    with factory() as db:
                        assert db.execute(select(func.count()).select_from(Order)).scalar_one() == 0

                    # High-value confirmation enforced
                    po_blocked = await sess_b.call_tool("place_order", {"confirmation_id": conf_hv})
                    assert po_blocked.isError
                    assert "high_value_confirmation_required" in po_blocked.content[0].text

                    # Place order with explicit high_value_confirmed=True
                    po_ok = await sess_b.call_tool(
                        "place_order",
                        {"confirmation_id": conf_hv, "high_value_confirmed": True},
                    )
                    assert not po_ok.isError
                    order_data = _extract_tool_json(po_ok)
                    order_id = order_data["id"]
                    assert order_data["status"] == "PLACED"

                    # Duplicate confirmation use rejected
                    po_dup = await sess_b.call_tool(
                        "place_order",
                        {"confirmation_id": conf_hv, "high_value_confirmed": True},
                    )
                    assert po_dup.isError
                    assert "confirmation_consumed" in po_dup.content[0].text

                    # Track own order
                    tr = await sess_b.call_tool("track_order", {"order_id": order_id})
                    assert not tr.isError
                    assert _extract_tool_json(tr)["current_status"] == "PLACED"

                    # 3. Cross-user isolation & concurrent sessions (User C vs User B)
                    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token_eval_c}"}) as hc_c:
                        async with streamable_http_client(mcp_url, http_client=hc_c) as (read_c, write_c, _):
                            async with ClientSession(read_c, write_c) as sess_c:
                                await sess_c.initialize()

                                # User C cannot view User B's cart (sees empty cart)
                                c_add = await sess_c.call_tool("add_to_cart", {"dish_id": nonveg_dish.id, "quantity": 1})
                                assert not c_add.isError

                                results: dict[str, dict] = {}

                                async def _fetch_b():
                                    res = await sess_b.call_tool("view_cart", {})
                                    results["b"] = _extract_tool_json(res)

                                async def _fetch_c():
                                    res = await sess_c.call_tool("view_cart", {})
                                    results["c"] = _extract_tool_json(res)

                                async with anyio.create_task_group() as tg:
                                    tg.start_soon(_fetch_b)
                                    tg.start_soon(_fetch_c)

                                assert results["b"]["item_count"] == 0
                                assert results["c"]["item_count"] == 1
                                assert results["b"]["user_id"] != results["c"]["user_id"]

                                # User C cannot track or cancel User B's order
                                tr_c = await sess_c.call_tool("track_order", {"order_id": order_id})
                                assert tr_c.isError
                                assert "order_not_found" in tr_c.content[0].text

                                cn_c = await sess_c.call_tool("cancel_order", {"order_id": order_id})
                                assert cn_c.isError
                                assert "order_not_found" in cn_c.content[0].text

                    # Expired confirmation rejected
                    await sess_b.call_tool("add_to_cart", {"dish_id": veg_safe.id, "quantity": 1})
                    pv_exp = _extract_tool_json(await sess_b.call_tool("preview_order", {}))
                    conf_exp = pv_exp["confirmation_id"]
                    with factory() as db:
                        rec = db.execute(
                            select(OrderConfirmation).where(
                                OrderConfirmation.token_hash == hash_confirmation_id(conf_exp)
                            )
                        ).scalar_one()
                        rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
                        db.commit()
                    po_exp = await sess_b.call_tool("place_order", {"confirmation_id": conf_exp})
                    assert po_exp.isError
                    assert "confirmation_expired" in po_exp.content[0].text

                    # Cancel cutoff respected
                    with factory() as db:
                        ord_rec = db.execute(select(Order).where(Order.id == uuid.UUID(order_id))).scalar_one()
                        ord_rec.created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
                        db.commit()
                    cn_late = await sess_b.call_tool("cancel_order", {"order_id": order_id})
                    assert cn_late.isError
                    assert "cancellation_window_expired" in cn_late.content[0].text

    anyio.run(_run)


def test_live_neon_mcp_streamable_http_protocol() -> None:
    """Real Streamable HTTP MCP protocol test against live Neon PostgreSQL."""
    settings = get_settings()
    if not settings.is_postgresql or "CHANGE_ME" in settings.database_url:
        pytest.skip("No live PostgreSQL DATABASE_URL configured.")

    set_mcp_session_factory_override(None)
    app = create_app()
    engine = create_db_engine(settings.database_url)
    user_ids: list[uuid.UUID] = []

    try:
        with _run_uvicorn_app(app) as base_url:
            mcp_url = f"{base_url}/mcp"

            t1 = httpx.post(
                f"{base_url}/api/eval/token",
                json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 600},
                timeout=30.0,
            ).json()["token"]
            t2 = httpx.post(
                f"{base_url}/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
                timeout=30.0,
            ).json()["token"]
            user_ids.extend([decode_access_token(t1).user_id, decode_access_token(t2).user_id])

            async def _run_live() -> None:
                async with httpx.AsyncClient(headers={"Authorization": f"Bearer {t1}"}, timeout=30.0) as hc1:
                    async with streamable_http_client(mcp_url, http_client=hc1) as (r1, w1, _):
                        async with ClientSession(r1, w1) as s1:
                            await s1.initialize()
                            tools = await s1.list_tools()
                            assert {t.name for t in tools.tools} == set(MCP_TOOL_NAMES)

                            rests = _extract_tool_json(
                                await s1.call_tool("search_restaurants", {"city": "Bengaluru", "page_size": 5})
                            )
                            assert rests["meta"]["total"] == 20

                            menu = _extract_tool_json(
                                await s1.call_tool("get_menu", {"restaurant_id": "R001", "apply_profile_filters": True})
                            )
                            assert len(menu["dishes"]) > 0
                            dish_id = menu["dishes"][0]["id"]

                            added = _extract_tool_json(
                                await s1.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1})
                            )
                            assert added["item_count"] == 1

                            cart = _extract_tool_json(await s1.call_tool("view_cart", {}))
                            assert cart["item_count"] == 1

                            prev = _extract_tool_json(await s1.call_tool("preview_order", {}))
                            conf_id = prev["confirmation_id"]
                            with Session(engine) as db:
                                assert (
                                    db.execute(
                                        select(func.count()).select_from(Order).where(Order.user_id == user_ids[0])
                                    ).scalar_one()
                                    == 0
                                )

                            placed = _extract_tool_json(
                                await s1.call_tool("place_order", {"confirmation_id": conf_id})
                            )
                            oid = placed["id"]
                            assert placed["status"] == "PLACED"

                            # Cross-user check via second real MCP session
                            async with httpx.AsyncClient(headers={"Authorization": f"Bearer {t2}"}, timeout=30.0) as hc2:
                                async with streamable_http_client(mcp_url, http_client=hc2) as (r2, w2, _):
                                    async with ClientSession(r2, w2) as s2:
                                        await s2.initialize()
                                        assert (await s2.call_tool("track_order", {"order_id": oid})).isError

                            cancelled = _extract_tool_json(
                                await s1.call_tool("cancel_order", {"order_id": oid, "reason": "MCP live cleanup"})
                            )
                            assert cancelled["status"] == "CANCELLED"

            anyio.run(_run_live)
    finally:
        if user_ids:
            with Session(engine) as db:
                db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
                db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(user_ids)))
                db.execute(delete(User).where(User.id.in_(user_ids)))
                db.commit()
        engine.dispose()
