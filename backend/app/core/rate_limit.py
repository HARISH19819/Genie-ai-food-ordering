"""Pure ASGI sliding-window HTTP rate limiter (no SSE buffering).

Enforces configurable per-IP and per-token-hash limits on sensitive endpoints
(login, signup, eval token, chat, and MCP) while exempting health and OpenAPI
endpoints. Designed for Render's single-worker deployment (``--workers 1``);
can be swapped for a Redis-backed store when scaling to multiple instances.

Security:
- Never stores or logs raw JWT tokens or secrets (uses truncated SHA-256 hash).
- Uses pure ASGI so ``POST /api/chat/stream`` SSE frames stream unbuffered.
- Sets ``Retry-After`` and returns safe ``ErrorDetail`` JSON on HTTP 429.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings


@dataclass(frozen=True)
class RateLimitRule:
    """Single sliding-window limit rule."""

    name: str
    max_requests: int
    window_seconds: float


class SlidingWindowStore:
    """Thread-safe in-memory sliding-window request tracker (cross-loop safe)."""

    _PRUNE_THRESHOLD = 5000

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune_stale(self, now: float, max_window_seconds: float) -> None:
        stale_cutoff = now - max(max_window_seconds, 3600.0)
        stale_keys = [
            k for k, dq in self._hits.items() if not dq or dq[-1] <= stale_cutoff
        ]
        for k in stale_keys:
            del self._hits[k]

    def check_and_record(
        self,
        key: str,
        rule: RateLimitRule,
    ) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` atomically."""
        now = time.monotonic()
        cutoff = now - rule.window_seconds
        with self._lock:
            if len(self._hits) > self._PRUNE_THRESHOLD:
                self._prune_stale(now, rule.window_seconds)
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= rule.max_requests:
                retry_after = max(1, math.ceil(rule.window_seconds - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear all recorded buckets (used by automated tests)."""
        with self._lock:
            self._hits.clear()


_store = SlidingWindowStore()


def reset_rate_limiters() -> None:
    """Clear global in-memory rate-limit state (for tests)."""
    _store.reset()


def _extract_client_ip(scope: Scope) -> str:
    """Extract client IP safely using rightmost trusted proxy hop.

    Reverse proxies (such as Render) append the connecting client IP to the
    right end of ``X-Forwarded-For``. Reading from the left allows arbitrary
    clients to spoof IPs and bypass rate limits.
    """
    trusted_hops = get_settings().rate_limit_trusted_proxy_hops
    if trusted_hops > 0:
        xff_values = [
            v.decode("latin-1").strip()
            for k, v in (scope.get("headers") or [])
            if k.lower() == b"x-forwarded-for" and v.strip()
        ]
        if xff_values:
            parts = [p.strip() for raw in xff_values for p in raw.split(",") if p.strip()]
            if parts:
                idx = -trusted_hops if len(parts) >= trusted_hops else 0
                return parts[idx]
    client = scope.get("client")
    if client and len(client) >= 1:
        return str(client[0])
    return "unknown"


def _extract_actor_key(scope: Scope, client_ip: str) -> str:
    """Return a non-reversible key from bearer token (or client IP fallback)."""
    headers = dict(scope.get("headers") or [])
    auth = headers.get(b"authorization", b"").decode("latin-1").strip()
    if auth.lower().startswith("bearer ") and len(auth) > 7:
        digest = hashlib.sha256(auth[7:].strip().encode("utf-8")).hexdigest()[:16]
        return f"tok:{digest}"
    return f"ip:{client_ip}"


def _rules_for_request(method: str, path: str) -> list[tuple[RateLimitRule, bool]]:
    """Return ``[(rule, use_actor_key)]`` matching a request path/method."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return []

    prefix = settings.api_prefix.rstrip("/")
    mcp_path = settings.mcp_mount_path.rstrip("/") or "/mcp"
    normalized = path.rstrip("/") or "/"

    if normalized in {"/health", "/health/db", "/docs", "/redoc", "/openapi.json"}:
        return []
    if method == "OPTIONS":
        return []

    if method == "POST" and normalized == f"{prefix}/auth/login":
        return [(RateLimitRule("auth_login", settings.rate_limit_login_per_min, 60.0), False)]
    if method == "POST" and normalized == f"{prefix}/auth/signup":
        return [(RateLimitRule("auth_signup", settings.rate_limit_signup_per_min, 60.0), False)]
    if method == "POST" and normalized == f"{prefix}/eval/token":
        return [
            (RateLimitRule("eval_token_min", settings.rate_limit_eval_per_min, 60.0), False),
            (RateLimitRule("eval_token_hour", settings.rate_limit_eval_per_hour, 3600.0), False),
        ]
    if method == "POST" and normalized in {f"{prefix}/chat", f"{prefix}/chat/stream"}:
        return [(RateLimitRule("chat_turn", settings.rate_limit_chat_per_min, 60.0), True)]
    if normalized == mcp_path or normalized.startswith(f"{mcp_path}/"):
        return [(RateLimitRule("mcp_request", settings.rate_limit_mcp_per_min, 60.0), True)]
    return []


class RateLimitMiddleware:
    """Pure ASGI middleware enforcing sliding-window limits without buffering SSE."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))
        matched = _rules_for_request(method, path)
        if not matched:
            await self.app(scope, receive, send)
            return

        client_ip = _extract_client_ip(scope)
        actor_key = _extract_actor_key(scope, client_ip)
        for rule, use_actor in matched:
            bucket_key = f"{rule.name}:{actor_key if use_actor else f'ip:{client_ip}'}"
            allowed, retry_after = _store.check_and_record(bucket_key, rule)
            if not allowed:
                body = json.dumps(
                    {
                        "code": "rate_limit_exceeded",
                        "message": "Too many requests. Please slow down and try again shortly.",
                        "details": {"retry_after_seconds": retry_after},
                    }
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 429,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"retry-after", str(retry_after).encode("ascii")),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

        await self.app(scope, receive, send)
