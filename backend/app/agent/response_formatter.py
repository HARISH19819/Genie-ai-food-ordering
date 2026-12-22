"""Safe tool-activity summaries and secret redaction for Genie agent responses."""

from __future__ import annotations

import re
from typing import Any

from app.agent.schemas import ToolActivityItem

_SECRET_PATTERN = re.compile(
    r"(Bearer\s+[A-Za-z0-9._\-]+|AIza[0-9A-Za-z\-_]{20,}|eyJ[A-Za-z0-9._\-]{20,})",
    re.IGNORECASE,
)

_TOOL_START_LABELS: dict[str, str] = {
    "search_restaurants": "Searching restaurants",
    "get_menu": "Retrieving menu",
    "add_to_cart": "Checking eligibility and updating cart",
    "view_cart": "Viewing current cart",
    "preview_order": "Preparing order preview",
    "place_order": "Placing confirmed order",
    "track_order": "Fetching order status",
    "cancel_order": "Cancelling order",
}


def redact_secrets(text: str) -> str:
    """Mask any accidental JWT or API key substrings before logging/returning."""
    return _SECRET_PATTERN.sub("[REDACTED]", text)


def describe_tool_start(tool_name: str) -> str:
    """Return a concise, safe user-facing label for a starting MCP tool call."""
    return _TOOL_START_LABELS.get(tool_name, f"Running {tool_name}")


def summarize_tool_result(
    tool_name: str,
    *,
    is_error: bool,
    payload: dict[str, Any],
    duration_ms: int,
    blocked: bool = False,
) -> ToolActivityItem:
    """Build a safe ``ToolActivityItem`` without leaking tokens or raw payloads."""
    if blocked:
        return ToolActivityItem(
            tool_name=tool_name,
            status="blocked",
            duration_ms=duration_ms,
            summary=redact_secrets(str(payload.get("message", "Action blocked by checkout guardrail."))),
            error_code=str(payload.get("code", "blocked_by_guardrail")),
        )

    if is_error:
        return ToolActivityItem(
            tool_name=tool_name,
            status="error",
            duration_ms=duration_ms,
            summary=redact_secrets(str(payload.get("message", f"{tool_name} failed."))),
            error_code=str(payload.get("code", "tool_error")),
        )

    summary_map = {
        "search_restaurants": lambda p: f"Found {p.get('meta', {}).get('total', len(p.get('items', [])))} matching restaurant(s).",
        "get_menu": lambda p: f"Loaded {len(p.get('dishes', []))} dish(es) from {p.get('restaurant', {}).get('name', 'restaurant')}.",
        "add_to_cart": lambda p: f"Cart updated ({p.get('item_count', 0)} item(s), est. INR {p.get('estimated_total', '0.00')}).",
        "view_cart": lambda p: f"Retrieved cart ({p.get('item_count', 0)} item(s), est. INR {p.get('estimated_total', '0.00')}).",
        "preview_order": lambda p: (
            f"Order preview ready (total INR {p.get('total_amount', '0.00')}, ETA {p.get('eta_minutes', '?')} min)."
        ),
        "place_order": lambda p: f"Order placed ({p.get('order_number', p.get('id', 'confirmed'))}).",
        "track_order": lambda p: f"Order status: {p.get('current_status', 'unknown')} (simulated).",
        "cancel_order": lambda p: f"Order status: {p.get('status', 'CANCELLED')}.",
    }
    builder = summary_map.get(tool_name)
    summary = builder(payload) if builder else f"{tool_name} completed."
    return ToolActivityItem(
        tool_name=tool_name,
        status="success",
        duration_ms=duration_ms,
        summary=redact_secrets(summary),
    )
