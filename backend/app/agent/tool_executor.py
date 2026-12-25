"""Validated MCP tool executor with deterministic checkout confirmation guards.

Executes Gemini-requested tool calls exclusively through the authenticated
``GenieMCPClient``. Enforces the server-side checkout state machine so
``place_order`` can NEVER run without a valid, unexpired, explicitly approved
confirmation belonging to the current conversation and user.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.agent.conversation_manager import ConversationManager
from app.agent.mcp_client import GenieMCPClient, MCPToolCallResult
from app.agent.response_formatter import summarize_tool_result
from app.agent.schemas import CheckoutState, ToolActivityItem
from app.models import Conversation

logger = logging.getLogger(__name__)


def _format_exc_types(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        return f"{type(exc).__name__}[{','.join(_format_exc_types(sub) for sub in exc.exceptions)}]"
    return type(exc).__name__


class ToolExecutionOutcome:
    """Outcome of a single validated tool invocation."""

    def __init__(
        self,
        *,
        tool_name: str,
        response_payload: dict[str, Any],
        activity: ToolActivityItem,
    ) -> None:
        self.tool_name = tool_name
        self.response_payload = response_payload
        self.activity = activity


_DEDUPED_DISCOVERY_TOOLS = frozenset({"search_restaurants", "get_menu"})
_MAX_SEARCH_CALLS_PER_TURN = 3
_MAX_MENU_CALLS_PER_TURN = 2


def _canonical_tool_args(args: dict[str, Any]) -> str:
    """Serialize tool arguments deterministically for exact per-turn duplicate detection."""
    return json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)


class MCPToolExecutor:
    """Validates and dispatches Gemini tool requests through ``GenieMCPClient``."""

    def __init__(
        self,
        *,
        mcp_client: GenieMCPClient,
        allowed_tool_names: set[str],
        conversation: Conversation,
        conversation_manager: ConversationManager,
    ) -> None:
        self._mcp = mcp_client
        self._allowed = allowed_tool_names
        self._conv = conversation
        self._conv_mgr = conversation_manager
        self._placed_order_in_turn = False
        self._seen_discovery_calls: set[tuple[str, str]] = set()
        self._search_calls_in_turn = 0
        self._menu_calls_in_turn = 0

    def _blocked(self, tool_name: str, code: str, message: str, start: float) -> ToolExecutionOutcome:
        duration_ms = max(0, int((time.perf_counter() - start) * 1000))
        payload = {"error": True, "code": code, "message": message}
        return ToolExecutionOutcome(
            tool_name=tool_name,
            response_payload=payload,
            activity=summarize_tool_result(
                tool_name,
                is_error=True,
                payload=payload,
                duration_ms=duration_ms,
                blocked=True,
            ),
        )

    async def execute(self, name: str, args: dict[str, Any]) -> ToolExecutionOutcome:
        start = time.perf_counter()

        if name not in self._allowed:
            return self._blocked(
                name,
                "unknown_tool",
                f"Tool '{name}' is not available on the Twiggy MCP server.",
                start,
            )

        # Strip any attempted user_id injection defensively.
        sanitized_args = {k: v for k, v in (args or {}).items() if k != "user_id"}

        # Block exact duplicate and over-budget read-only discovery calls within the same turn.
        discovery_key: tuple[str, str] | None = None
        if name in _DEDUPED_DISCOVERY_TOOLS:
            discovery_key = (name, _canonical_tool_args(sanitized_args))
            if discovery_key in self._seen_discovery_calls:
                return self._blocked(
                    name,
                    "duplicate_tool_call",
                    "You already ran this exact query in this turn. Use the previous result and respond to the user.",
                    start,
                )
            if name == "search_restaurants" and self._search_calls_in_turn >= _MAX_SEARCH_CALLS_PER_TURN:
                return self._blocked(
                    name,
                    "search_budget_reached",
                    (
                        "You have reached the restaurant search limit for this turn. "
                        "Do NOT call search_restaurants again. Answer the user honestly now "
                        "using the results you already gathered (mention availability or opening "
                        "hours if closed, and offer alternatives)."
                    ),
                    start,
                )
            if name == "get_menu" and self._menu_calls_in_turn >= _MAX_MENU_CALLS_PER_TURN:
                return self._blocked(
                    name,
                    "menu_budget_reached",
                    (
                        "You have reached the menu lookup limit for this turn. "
                        "Do NOT call get_menu again. Answer the user honestly now "
                        "using the results you already gathered."
                    ),
                    start,
                )

        # Deterministic checkout confirmation state machine guards for place_order.
        if name == "place_order":
            if self._placed_order_in_turn:
                return self._blocked(
                    name,
                    "duplicate_order_call_blocked",
                    "An order was already placed in this turn; duplicate retry blocked.",
                    start,
                )
            if not self._conv.pending_confirmation_id:
                return self._blocked(
                    name,
                    "preview_required",
                    "You must call preview_order and obtain explicit user confirmation before placing an order.",
                    start,
                )
            if self._conv_mgr.is_pending_confirmation_expired(self._conv):
                self._conv_mgr.clear_pending_confirmation(
                    conversation=self._conv,
                    new_state=CheckoutState.CART_UPDATED,
                )
                return self._blocked(
                    name,
                    "confirmation_expired",
                    "The previous preview confirmation expired. Please call preview_order again.",
                    start,
                )
            if not self._conv.pending_user_approved:
                return self._blocked(
                    name,
                    "explicit_confirmation_required",
                    "Waiting for explicit user confirmation of the order preview before calling place_order.",
                    start,
                )
            if (
                self._conv.pending_requires_high_value_confirm
                and not self._conv.pending_high_value_approved
            ):
                return self._blocked(
                    name,
                    "high_value_confirmation_required",
                    "Orders exceeding INR 2,000 require explicit high-value confirmation from the user.",
                    start,
                )
            # Always bind to the server-tracked pending confirmation ID (ignore hallucinated IDs).
            sanitized_args = {
                "confirmation_id": self._conv.pending_confirmation_id,
                "high_value_confirmed": bool(
                    self._conv.pending_requires_high_value_confirm
                    and self._conv.pending_high_value_approved
                ),
            }

        try:
            mcp_result: MCPToolCallResult = await self._mcp.call_tool(name, sanitized_args)
        except Exception as exc:
            duration_ms = max(0, int((time.perf_counter() - start) * 1000))
            logger.warning(
                "MCP tool invocation failed tool=%s conv_id=%s duration_ms=%d exc=%s",
                name,
                self._conv.id,
                duration_ms,
                _format_exc_types(exc),
            )
            payload = {
                "error": True,
                "code": "mcp_invocation_error",
                "message": f"Failed to execute MCP tool '{name}'.",
            }
            return ToolExecutionOutcome(
                tool_name=name,
                response_payload=payload,
                activity=summarize_tool_result(
                    name,
                    is_error=True,
                    payload=payload,
                    duration_ms=duration_ms,
                ),
            )

        duration_ms = max(0, int((time.perf_counter() - start) * 1000))
        if discovery_key is not None:
            self._seen_discovery_calls.add(discovery_key)
            if name == "search_restaurants":
                self._search_calls_in_turn += 1
            elif name == "get_menu":
                self._menu_calls_in_turn += 1
        self._apply_state_transition(name, mcp_result)

        response_payload = (
            {"error": True, **mcp_result.payload}
            if mcp_result.is_error
            else mcp_result.payload
        )
        return ToolExecutionOutcome(
            tool_name=name,
            response_payload=response_payload,
            activity=summarize_tool_result(
                name,
                is_error=mcp_result.is_error,
                payload=mcp_result.payload,
                duration_ms=duration_ms,
            ),
        )

    def _apply_state_transition(self, tool_name: str, result: MCPToolCallResult) -> None:
        if result.is_error:
            err_code = str(result.payload.get("code", ""))
            if tool_name == "place_order" and err_code in {
                "confirmation_expired",
                "confirmation_invalidated",
                "confirmation_consumed",
                "price_changed",
            }:
                self._conv_mgr.clear_pending_confirmation(
                    conversation=self._conv,
                    new_state=CheckoutState.CART_UPDATED,
                )
            return

        if tool_name == "search_restaurants" and self._conv.checkout_state == CheckoutState.DISCOVERY.value:
            self._conv.checkout_state = CheckoutState.DISCOVERY.value
        elif tool_name == "get_menu" and self._conv.checkout_state in {
            CheckoutState.DISCOVERY.value,
            CheckoutState.MENU_SELECTION.value,
        }:
            self._conv.checkout_state = CheckoutState.MENU_SELECTION.value
        elif tool_name == "add_to_cart":
            # Any cart modification invalidates any pending preview confirmation!
            self._conv_mgr.clear_pending_confirmation(
                conversation=self._conv,
                new_state=CheckoutState.CART_UPDATED,
            )
        elif tool_name == "preview_order":
            conf_id = result.payload.get("confirmation_id")
            raw_exp = result.payload.get("expires_at")
            raw_total = result.payload.get("total_amount")
            if conf_id and raw_exp and raw_total:
                expires_at = datetime.fromisoformat(str(raw_exp).replace("Z", "+00:00"))
                new_cart_version = result.payload.get("cart_version")
                new_total = Decimal(str(raw_total))
                new_requires_hv = bool(
                    result.payload.get("requires_high_value_confirm", False)
                )
                # Preserve existing explicit user approval ONLY if the previous
                # preview is still unexpired and the cart version, total, and
                # high-value requirement are unchanged.
                prev_valid = (
                    bool(self._conv.pending_confirmation_id)
                    and not self._conv_mgr.is_pending_confirmation_expired(self._conv)
                )
                same_snapshot = (
                    prev_valid
                    and self._conv.pending_cart_version == new_cart_version
                    and self._conv.pending_total_amount == new_total
                    and bool(self._conv.pending_requires_high_value_confirm) == new_requires_hv
                )
                prev_user_approved = bool(self._conv.pending_user_approved)
                prev_hv_approved = bool(self._conv.pending_high_value_approved)

                self._conv_mgr.set_pending_confirmation(
                    conversation=self._conv,
                    confirmation_id=str(conf_id),
                    expires_at=expires_at,
                    cart_version=new_cart_version,
                    total_amount=new_total,
                    requires_high_value_confirm=new_requires_hv,
                )
                if same_snapshot:
                    self._conv.pending_user_approved = prev_user_approved
                    self._conv.pending_high_value_approved = prev_hv_approved
        elif tool_name == "place_order":
            self._placed_order_in_turn = True
            self._conv_mgr.clear_pending_confirmation(
                conversation=self._conv,
                new_state=CheckoutState.ORDER_PLACED,
            )
        elif tool_name == "cancel_order":
            self._conv_mgr.clear_pending_confirmation(
                conversation=self._conv,
                new_state=CheckoutState.CANCELLED,
            )
