"""Phase 7C-2 hardening tests: rate limiting, Gemini guards, concurrency, and eval cleanup."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.agent_service import (
    _acquire_chat_slot,
    _release_chat_slot,
    reset_chat_concurrency_state,
)
from app.agent.gemini_client import GoogleGeminiClient, _log_usage_metadata
from app.core.config import get_settings
from app.core.database import Base
from app.core.exceptions import AppError
from app.core.rate_limit import RateLimitMiddleware, RateLimitRule, SlidingWindowStore, reset_rate_limiters
from app.models import User, UserProfile
from scripts.cleanup_eval_users import cleanup_stale_eval_users


def _build_limited_test_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/auth/login")
    def login() -> dict[str, str]:
        return {"ok": "true"}

    @app.post("/api/auth/signup")
    def signup() -> dict[str, str]:
        return {"ok": "true"}

    @app.post("/api/eval/token")
    def eval_token() -> dict[str, str]:
        return {"token": "fake"}

    @app.post("/api/chat")
    def chat() -> dict[str, str]:
        return {"response": "ok"}

    return app


def test_rate_limiter_enforces_login_and_exempts_health() -> None:
    reset_rate_limiters()
    client = TestClient(_build_limited_test_app())
    limit = get_settings().rate_limit_login_per_min

    for _ in range(limit):
        assert client.post("/api/auth/login", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200

    blocked = client.post("/api/auth/login", headers={"X-Forwarded-For": "203.0.113.10"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.json()["code"] == "rate_limit_exceeded"

    # Different IP is unaffected and /health is exempt
    assert client.post("/api/auth/login", headers={"X-Forwarded-For": "203.0.113.11"}).status_code == 200
    for _ in range(15):
        assert client.get("/health", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200


def test_rate_limiter_resists_x_forwarded_for_spoofing_and_keeps_cors() -> None:
    from fastapi.middleware.cors import CORSMiddleware

    reset_rate_limiters()
    app = _build_limited_test_app()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://genie-ai-food-ordering.vercel.app"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    client = TestClient(app)
    limit = get_settings().rate_limit_login_per_min

    # Attacker rotates fake leftmost IPs while real client IP appended by proxy stays constant
    for i in range(limit):
        spoofed_xff = f"10.0.0.{i}, 203.0.113.99"
        r = client.post(
            "/api/auth/login",
            headers={
                "X-Forwarded-For": spoofed_xff,
                "Origin": "https://genie-ai-food-ordering.vercel.app",
            },
        )
        assert r.status_code == 200

    blocked = client.post(
        "/api/auth/login",
        headers={
            "X-Forwarded-For": "10.99.99.99, 203.0.113.99",
            "Origin": "https://genie-ai-food-ordering.vercel.app",
        },
    )
    assert blocked.status_code == 429
    assert blocked.headers.get("access-control-allow-origin") == "https://genie-ai-food-ordering.vercel.app"
    assert int(blocked.headers["retry-after"]) >= 1


def test_rate_limiter_allows_full_40_intent_eval_burst() -> None:
    reset_rate_limiters()
    client = TestClient(_build_limited_test_app())

    for i in range(40):
        resp = client.post("/api/eval/token", headers={"X-Forwarded-For": "198.51.100.5"})
        assert resp.status_code == 200, f"Eval call #{i + 1} unexpectedly blocked"


def test_rate_limiter_isolates_chat_users_by_bearer_hash() -> None:
    reset_rate_limiters()
    client = TestClient(_build_limited_test_app())
    limit = get_settings().rate_limit_chat_per_min

    for _ in range(limit):
        r = client.post("/api/chat", headers={"Authorization": "Bearer user-alpha-token"})
        assert r.status_code == 200

    assert client.post("/api/chat", headers={"Authorization": "Bearer user-alpha-token"}).status_code == 429
    assert client.post("/api/chat", headers={"Authorization": "Bearer user-beta-token"}).status_code == 200


def test_sliding_window_resets_after_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    store = SlidingWindowStore()
    rule = RateLimitRule("test", max_requests=2, window_seconds=10.0)
    now = 100.0
    monkeypatch.setattr("app.core.rate_limit.time.monotonic", lambda: now)

    assert store.check_and_record("k", rule) == (True, 0)
    assert store.check_and_record("k", rule) == (True, 0)
    allowed, retry = store.check_and_record("k", rule)
    assert allowed is False
    assert retry >= 1

    now = 111.0
    assert store.check_and_record("k", rule) == (True, 0)


def test_gemini_max_output_tokens_and_safe_usage_logging(caplog: pytest.LogCaptureFixture) -> None:
    client = GoogleGeminiClient(api_key="AIzaSyFakeKeyForUnitTestOnly1234567890", max_output_tokens=512)
    cfg = client._build_config(system_instruction="secret system prompt", tools=[])
    assert cfg.max_output_tokens == 512

    fake_resp = SimpleNamespace(
        usage_metadata=SimpleNamespace(
            prompt_token_count=120,
            candidates_token_count=45,
            total_token_count=165,
        )
    )
    with caplog.at_level(logging.INFO, logger="app.agent.gemini_client"):
        _log_usage_metadata("gemini-3.5-flash-lite", fake_resp)

    combined = " ".join(rec.getMessage() for rec in caplog.records)
    assert "prompt_tokens=120" in combined
    assert "output_tokens=45" in combined
    assert "total_tokens=165" in combined
    assert "secret system prompt" not in combined
    assert "AIzaSyFakeKeyForUnitTestOnly" not in combined


def test_chat_concurrency_guard_per_user_and_global() -> None:
    reset_chat_concurrency_state()
    u1, u2, u3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    _acquire_chat_slot(u1, max_concurrent=2)
    try:
        # Duplicate concurrent turn for same user rejected
        with pytest.raises(AppError) as exc_same:
            _acquire_chat_slot(u1, max_concurrent=2)
        assert exc_same.value.status_code == 429
        assert exc_same.value.code == "chat_concurrency_limit"

        # Second distinct user allowed
        _acquire_chat_slot(u2, max_concurrent=2)
        try:
            # Third user hits global capacity
            with pytest.raises(AppError) as exc_cap:
                _acquire_chat_slot(u3, max_concurrent=2)
            assert exc_cap.value.status_code == 429
            assert exc_cap.value.code == "chat_capacity_exceeded"
        finally:
            _release_chat_slot(u2)
    finally:
        _release_chat_slot(u1)

    # After release, u1 can acquire again
    _acquire_chat_slot(u1, max_concurrent=2)
    _release_chat_slot(u1)


def test_rate_limiter_never_stores_raw_jwt_and_stream_close_releases_slot() -> None:
    import asyncio
    from contextlib import asynccontextmanager
    from app.core.rate_limit import _store
    from app.agent.agent_service import GenieAgentService
    from app.agent.schemas import ChatRequest

    reset_rate_limiters()
    client = TestClient(_build_limited_test_app())
    raw_secret_jwt = "eyJhbGciOiJIUzI1NiJ9.supersecretpayload.sig123456"
    assert client.post("/api/chat", headers={"Authorization": f"Bearer {raw_secret_jwt}"}).status_code == 200
    assert all(raw_secret_jwt not in key for key in _store._hits)

    # Verify closing stream_chat mid-flight releases per-user + global concurrency slot
    reset_chat_concurrency_state()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        u = User(is_eval_user=True, is_active=True)
        u.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
        db.add(u)
        db.commit()
        db.refresh(u)

        @asynccontextmanager
        async def hanging_mcp(_token: str):
            yield SimpleNamespace(discover_tools=lambda: asyncio.sleep(60))

        class DummyGemini:
            async def generate_turn(self, **_kw):
                raise AssertionError("not called")

            async def stream_turn(self, **_kw):
                yield

        svc = GenieAgentService(db, gemini_client=DummyGemini(), mcp_client_factory=hanging_mcp)

        async def run_and_abort() -> None:
            gen = svc.stream_chat(user=u, bearer_token="t", payload=ChatRequest(message="hi"))
            first = await anext(gen)
            assert "conversation_started" in first
            await gen.aclose()

        asyncio.run(run_and_abort())

        # Slot must have been released cleanly after generator close
        _acquire_chat_slot(u.id, max_concurrent=1)
        _release_chat_slot(u.id)

    engine.dispose()


def test_cleanup_eval_users_dry_run_and_apply() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        old_eval = User(
            is_eval_user=True,
            is_active=True,
            created_at=now - timedelta(hours=48),
        )
        old_eval.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])

        fresh_eval = User(
            is_eval_user=True,
            is_active=True,
            created_at=now - timedelta(hours=1),
        )
        fresh_eval.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])

        regular = User(
            email="keep@example.test",
            password_hash="hashed",
            is_eval_user=False,
            is_active=True,
            created_at=now - timedelta(hours=96),
        )
        regular.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])

        db.add_all([old_eval, fresh_eval, regular])
        db.commit()

        # Dry-run must not delete anything
        assert cleanup_stale_eval_users(db, older_than_hours=24, apply=False) == 1
        assert db.query(User).count() == 3

        # Apply deletes ONLY old eval user
        assert cleanup_stale_eval_users(db, older_than_hours=24, apply=True) == 1
        remaining = db.query(User).all()
        assert len(remaining) == 2
        assert any(u.email == "keep@example.test" for u in remaining)
        assert any(u.is_eval_user is True for u in remaining)

    engine.dispose()
