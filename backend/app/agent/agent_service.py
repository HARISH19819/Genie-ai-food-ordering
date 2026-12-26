"""Genie AI Agent orchestration service (non-streaming and SSE streaming)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import threading
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from sqlalchemy.orm import Session

from app.agent.conversation_manager import ConversationManager
from app.agent.gemini_client import (
    GeminiClientProtocol,
    GoogleGeminiClient,
    build_function_response_content,
    build_model_content,
    build_model_turn_content,
    build_user_content,
    is_retryable_gemini_error,
)
from app.agent.intent_parser import (
    is_explicit_confirmation,
    is_explicit_decline,
    is_explicit_high_value_confirmation,
)
from app.agent.mcp_client import GenieMCPClient, open_mcp_client
from app.agent.response_formatter import describe_tool_start, redact_secrets
from app.agent.schemas import (
    ChatRequest,
    ChatResponse,
    CheckoutState,
    ToolActivityItem,
)
from app.agent.system_prompt import build_system_prompt
from app.agent.tool_executor import MCPToolExecutor
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.models import Conversation, User
from app.services.memory_service import format_memory_prompt_summary

MCPClientFactory = Callable[[str], AbstractAsyncContextManager[GenieMCPClient]]

logger = logging.getLogger(__name__)


def _format_exc_types(exc: BaseException) -> str:
    """Return safe exception class names (recursing into ExceptionGroup) with no message text."""
    if isinstance(exc, BaseExceptionGroup):
        inner = ",".join(_format_exc_types(sub) for sub in exc.exceptions)
        return f"{type(exc).__name__}[{inner}]"
    return type(exc).__name__


def _collect_app_error_leaves(exc: BaseException) -> list[AppError] | None:
    """Collect leaf AppErrors if and only if every leaf in ``exc`` is an AppError."""
    if isinstance(exc, AppError):
        return [exc]
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        leaves: list[AppError] = []
        for sub in exc.exceptions:
            sub_leaves = _collect_app_error_leaves(sub)
            if sub_leaves is None:
                return None
            leaves.extend(sub_leaves)
        return leaves
    return None


def _unwrap_single_app_error(exc: BaseException) -> AppError | None:
    """Unwrap nested AnyIO/TaskGroup ExceptionGroups strictly when all leaves share one AppError cause.

    Never masks mixed ExceptionGroups containing unrelated exceptions or conflicting error codes.
    """
    leaves = _collect_app_error_leaves(exc)
    if not leaves:
        return None
    first = leaves[0]
    first_sig = (type(first), first.code)
    if all((type(leaf), leaf.code) == first_sig for leaf in leaves[1:]):
        return first
    return None


_GEMINI_MAX_ATTEMPTS = 3
_GEMINI_RETRY_BASE_DELAY_SECONDS = 0.4
_GEMINI_RETRY_MAX_DELAY_SECONDS = 1.6
_PARTIAL_STREAM_RECOVERY_NOTE = (
    "\n\n*(I hit a temporary issue with the AI service before finishing that reply. "
    "Please send your message again.)*"
)
_FINAL_SYNTHESIS_INSTRUCTION = (
    "Tool limit reached for this turn. Using ONLY the tool results already shown above, "
    "give the user a clear, concise, honest answer right now. Do not claim unavailable "
    "dishes or restaurants exist; mention opening hours/availability if closed and offer "
    "helpful alternatives."
)
_LIMIT_FALLBACK_TEXT = (
    "I reached the maximum number of tool steps for this turn. "
    "Please let me know how you'd like to continue."
)
_FALSE_ORDER_CLAIM_RE = re.compile(
    r"\b(?:order\b.{0,80}\b(?:has been|is|was)\s+(?:placed|received|confirmed|submitted|being prepared)"
    r"|successfully placed your order"
    r"|placed your order)\b",
    re.IGNORECASE | re.DOTALL,
)


def _guard_unplaced_order_claim(
    final_text: str,
    tool_activity: list[ToolActivityItem],
) -> str:
    """Prevent claiming an order was placed when ``place_order`` failed or was blocked."""
    has_success = any(
        item.tool_name == "place_order" and item.status == "success"
        for item in tool_activity
    )
    if has_success:
        return final_text
    failed_attempts = [
        item
        for item in tool_activity
        if item.tool_name == "place_order" and item.status != "success"
    ]
    if not failed_attempts:
        return final_text
    if _FALSE_ORDER_CLAIM_RE.search(final_text):
        latest = failed_attempts[-1]
        return (
            f"Your order has NOT been placed yet ({latest.summary}). "
            "Please reply **confirm** (and confirm high-value if over ₹2,000) to place it."
        )
    return final_text


def _gemini_retry_delay(attempt: int) -> float:
    """Return bounded exponential backoff delay with jitter for retry ``attempt`` (1-indexed)."""
    base = min(_GEMINI_RETRY_MAX_DELAY_SECONDS, _GEMINI_RETRY_BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
    return base * (0.75 + random.random() * 0.5)

_concurrency_lock = threading.Lock()
_active_chat_users: set[uuid.UUID] = set()
_active_global_chats: int = 0


def reset_chat_concurrency_state() -> None:
    """Clear in-flight chat tracking (used by automated tests)."""
    global _active_global_chats
    with _concurrency_lock:
        _active_chat_users.clear()
        _active_global_chats = 0


def _acquire_chat_slot(user_id: uuid.UUID, max_concurrent: int) -> None:
    """Reject duplicate concurrent turns per user and bound global Gemini turns."""
    global _active_global_chats
    with _concurrency_lock:
        if user_id in _active_chat_users:
            raise AppError(
                "Another chat request is already in progress for your account. Please wait.",
                code="chat_concurrency_limit",
                status_code=429,
            )
        if _active_global_chats >= max_concurrent:
            raise AppError(
                "Genie is temporarily at capacity. Please retry shortly.",
                code="chat_capacity_exceeded",
                status_code=429,
            )
        _active_chat_users.add(user_id)
        _active_global_chats += 1


def _release_chat_slot(user_id: uuid.UUID) -> None:
    global _active_global_chats
    with _concurrency_lock:
        if user_id in _active_chat_users:
            _active_chat_users.discard(user_id)
            _active_global_chats = max(0, _active_global_chats - 1)


_MUTATING_TOOLS = frozenset({"add_to_cart", "place_order", "cancel_order"})


def _build_post_mutation_recovery_message(tool_activity: list[ToolActivityItem]) -> str | None:
    """Return an accurate user-facing recovery message if a mutating tool already succeeded.

    Prevents misleading generic failures after ``add_to_cart``, ``place_order``, or
    ``cancel_order`` already committed to the database.
    """
    succeeded = [
        item
        for item in tool_activity
        if item.tool_name in _MUTATING_TOOLS and item.status == "success"
    ]
    if not succeeded:
        return None
    latest = succeeded[-1]
    if latest.tool_name == "add_to_cart":
        return (
            f"Your cart was updated ({latest.summary}), but I hit a temporary error "
            "finishing my reply. Please check your cart before adding the item again."
        )
    if latest.tool_name == "place_order":
        return (
            f"Your order was already placed ({latest.summary}), but I hit a temporary error "
            "finishing my reply. Please check your Orders page before placing another order."
        )
    return (
        f"Your order update completed ({latest.summary}), but I hit a temporary error "
        "finishing my reply. Please check your Orders page to confirm the latest status."
    )


def _build_stream_recovery_message(
    tool_activity: list[ToolActivityItem],
    partial_text: str,
) -> tuple[str | None, bool]:
    """Build recovery message preferring post-mutation safety text over partial text alone.

    Returns ``(recovery_message_or_none, has_succeeded_mutation)``.
    """
    cleaned_partial = partial_text.strip()
    mutation_msg = _build_post_mutation_recovery_message(tool_activity)
    if mutation_msg is not None:
        if cleaned_partial:
            return f"{cleaned_partial}\n\n{mutation_msg}", True
        return mutation_msg, True
    if cleaned_partial:
        return f"{cleaned_partial}{_PARTIAL_STREAM_RECOVERY_NOTE}", False
    return None, False


def format_sse(event: str, data: dict[str, Any]) -> str:
    """Format a Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


class GenieAgentService:
    """Orchestrates multi-turn Gemini reasoning over the authenticated Twiggy MCP server."""

    def __init__(
        self,
        db: Session,
        *,
        gemini_client: GeminiClientProtocol | None = None,
        mcp_client_factory: MCPClientFactory | None = None,
    ) -> None:
        self._db = db
        self._conv_mgr = ConversationManager(db)
        self._gemini_client = gemini_client
        self._mcp_client_factory = mcp_client_factory

    def _get_gemini(self) -> GeminiClientProtocol:
        if self._gemini_client is not None:
            return self._gemini_client
        return GoogleGeminiClient()

    def _open_mcp(self, bearer_token: str) -> AbstractAsyncContextManager[GenieMCPClient]:
        if self._mcp_client_factory is not None:
            return self._mcp_client_factory(bearer_token)
        return open_mcp_client(bearer_token=bearer_token)

    def _evaluate_confirmation_turn(self, conv: Conversation, user_message: str) -> None:
        """Apply deterministic server-side approval/decline rules before invoking Gemini."""
        if not conv.pending_confirmation_id:
            return
        if self._conv_mgr.is_pending_confirmation_expired(conv):
            self._conv_mgr.clear_pending_confirmation(
                conversation=conv,
                new_state=CheckoutState.CART_UPDATED,
            )
            return

        if is_explicit_decline(user_message):
            self._conv_mgr.clear_pending_confirmation(
                conversation=conv,
                new_state=CheckoutState.CART_UPDATED,
            )
            return

        if conv.pending_requires_high_value_confirm:
            if is_explicit_high_value_confirmation(user_message):
                conv.pending_user_approved = True
                conv.pending_high_value_approved = True
            elif is_explicit_confirmation(user_message):
                conv.pending_user_approved = True
        elif is_explicit_confirmation(user_message):
            conv.pending_user_approved = True

    def _build_initial_contents(self, conv: Conversation, user: User, user_message: str) -> list[Any]:
        history = self._conv_mgr.load_recent_messages(
            conversation_id=conv.id,
            user_id=user.id,
        )
        contents: list[Any] = []
        for msg in history:
            if msg.role == "user":
                contents.append(build_user_content(msg.content))
            else:
                contents.append(build_model_content(msg.content))
        contents.append(build_user_content(user_message))
        return contents

    def _build_prompt(self, conv: Conversation, user: User) -> str:
        p = user.profile
        memory_summary: str | None = None
        try:
            memory_summary = format_memory_prompt_summary(self._db, user_id=user.id)
        except Exception:
            memory_summary = None
        return build_system_prompt(
            user_city=p.city if p else None,
            user_diet=p.diet if p else None,
            user_allergens=list(p.allergens) if p else [],
            default_budget=str(p.default_budget) if (p and p.default_budget is not None) else None,
            checkout_state=conv.checkout_state,
            has_pending_confirmation=bool(conv.pending_confirmation_id),
            requires_high_value_confirm=bool(conv.pending_requires_high_value_confirm),
            pending_user_approved=bool(conv.pending_user_approved),
            pending_high_value_approved=bool(conv.pending_high_value_approved),
            order_memory_summary=memory_summary,
        )

    async def run_chat(
        self,
        *,
        user: User,
        bearer_token: str,
        payload: ChatRequest,
    ) -> ChatResponse:
        settings = get_settings()
        conv = self._conv_mgr.get_or_create_conversation(
            user_id=user.id,
            conversation_id=payload.conversation_id,
            initial_title=payload.message,
        )
        self._evaluate_confirmation_turn(conv, payload.message)
        contents = self._build_initial_contents(conv, user, payload.message)
        self._conv_mgr.append_message(conversation=conv, role="user", content=payload.message)
        self._db.commit()

        # Ensure Gemini key is configured before opening MCP session (fail fast, no fake response).
        gemini = self._get_gemini()
        tool_activity: list[ToolActivityItem] = []
        final_text = ""
        turn_status: str = "completed"

        _acquire_chat_slot(user.id, settings.genie_max_concurrent_requests)
        iteration = 0
        try:
            async with self._open_mcp(bearer_token) as mcp_client:
                tools = await mcp_client.discover_tools()
                allowed_names = {t.name for t in tools}
                executor = MCPToolExecutor(
                    mcp_client=mcp_client,
                    allowed_tool_names=allowed_names,
                    conversation=conv,
                    conversation_manager=self._conv_mgr,
                )

                for iteration in range(1, settings.genie_max_tool_iterations + 1):
                    system_prompt = self._build_prompt(conv, user)
                    turn = await gemini.generate_turn(
                        system_instruction=system_prompt,
                        contents=contents,
                        tools=tools,
                    )

                    if not turn.function_calls:
                        final_text = redact_secrets(turn.text or "I'm ready to help with your order.")
                        break

                    if turn.raw_content is not None:
                        contents.append(turn.raw_content)
                    elif turn.text:
                        contents.append(build_model_content(turn.text))

                    fn_responses: list[tuple[str, dict[str, Any]]] = []
                    for call in turn.function_calls:
                        outcome = await executor.execute(call.name, call.args)
                        tool_activity.append(outcome.activity)
                        fn_responses.append((outcome.tool_name, outcome.response_payload))

                    contents.append(build_function_response_content(fn_responses))
                else:
                    # Run one final no-tools synthesis pass so users get a grounded answer
                    # instead of a dead-end step-limit message.
                    turn_status = "limit_reached"
                    final_text = _LIMIT_FALLBACK_TEXT
                    try:
                        synth_contents = list(contents) + [build_user_content(_FINAL_SYNTHESIS_INSTRUCTION)]
                        synth_turn = await gemini.generate_turn(
                            system_instruction=self._build_prompt(conv, user),
                            contents=synth_contents,
                            tools=[],
                        )
                        synthesized = redact_secrets((synth_turn.text or "").strip())
                        if synthesized:
                            final_text = synthesized
                            turn_status = "completed"
                    except Exception as synth_exc:
                        logger.warning(
                            "Final no-tools synthesis failed in run_chat conv_id=%s exc=%s",
                            conv.id,
                            _format_exc_types(synth_exc),
                        )
        except AppError:
            raise
        except Exception as exc:
            unwrapped = _unwrap_single_app_error(exc)
            if unwrapped is not None:
                logger.warning(
                    "Run chat unwrapped AppError conv_id=%s iteration=%d tool_count=%d code=%s exc=%s",
                    conv.id,
                    iteration,
                    len(tool_activity),
                    unwrapped.code,
                    _format_exc_types(exc),
                )
                raise unwrapped from exc
            logger.error(
                "Unhandled run_chat error conv_id=%s iteration=%d tool_count=%d exc=%s",
                conv.id,
                iteration,
                len(tool_activity),
                _format_exc_types(exc),
            )
            raise
        finally:
            _release_chat_slot(user.id)

        final_text = _guard_unplaced_order_claim(final_text, tool_activity)
        if conv.checkout_state == CheckoutState.AWAITING_CONFIRMATION.value and turn_status == "completed":
            turn_status = "awaiting_confirmation"

        try:
            self._conv_mgr.append_message(
                conversation=conv,
                role="assistant",
                content=final_text,
                tool_activity=tool_activity,
            )
            self._db.commit()
        except Exception as exc:
            self._db.rollback()
            logger.error(
                "Failed persisting run_chat response conv_id=%s iteration=%d tool_count=%d exc=%s",
                conv.id,
                iteration,
                len(tool_activity),
                _format_exc_types(exc),
            )
            raise

        return ChatResponse(
            conversation_id=conv.id,
            response=final_text,
            status=turn_status,  # type: ignore[arg-type]
            checkout_state=CheckoutState(conv.checkout_state),
            requires_high_value_confirm=bool(conv.pending_requires_high_value_confirm),
            tool_activity=tool_activity,
        )

    def _persist_recovery_message(
        self,
        *,
        conv: Conversation,
        conv_id_str: str,
        recovery_msg: str,
        tool_activity: list[ToolActivityItem],
    ) -> None:
        try:
            self._conv_mgr.append_message(
                conversation=conv,
                role="assistant",
                content=recovery_msg,
                tool_activity=tool_activity,
            )
            self._db.commit()
        except Exception as persist_exc:
            self._db.rollback()
            logger.error(
                "Failed persisting post-mutation recovery message conv_id=%s exc=%s",
                conv_id_str,
                _format_exc_types(persist_exc),
            )

    async def stream_chat(
        self,
        *,
        user: User,
        bearer_token: str,
        payload: ChatRequest,
    ) -> AsyncIterator[str]:
        """Yield real Server-Sent Events using Gemini streaming + MCP tool events."""
        settings = get_settings()
        # Capture UUID up front so rollback() in error paths cannot trigger a lazy load in finally.
        user_id = user.id
        try:
            conv = self._conv_mgr.get_or_create_conversation(
                user_id=user_id,
                conversation_id=payload.conversation_id,
                initial_title=payload.message,
            )
            self._evaluate_confirmation_turn(conv, payload.message)
            contents = self._build_initial_contents(conv, user, payload.message)
            self._conv_mgr.append_message(conversation=conv, role="user", content=payload.message)
            self._db.commit()
        except AppError as exc:
            self._db.rollback()
            yield format_sse("error", {"code": exc.code, "message": exc.message})
            yield format_sse("done", {"status": "error"})
            return
        except Exception as exc:
            self._db.rollback()
            logger.error(
                "Failed initializing stream_chat conversation conv_id=%s exc=%s",
                payload.conversation_id,
                _format_exc_types(exc),
            )
            yield format_sse(
                "error",
                {"code": "internal_server_error", "message": "An unexpected internal error occurred."},
            )
            yield format_sse("done", {"status": "error"})
            return

        conv_id_str = str(conv.id)
        yield format_sse(
            "conversation_started",
            {"conversation_id": conv_id_str, "checkout_state": conv.checkout_state},
        )

        try:
            gemini = self._get_gemini()
        except AppError as exc:
            yield format_sse("error", {"code": exc.code, "message": exc.message})
            yield format_sse("done", {"status": "error", "conversation_id": conv_id_str})
            return

        tool_activity: list[ToolActivityItem] = []
        final_text = ""
        partial_stream_text = ""
        turn_status = "completed"

        slot_acquired = False
        iteration = 0
        try:
            _acquire_chat_slot(user_id, settings.genie_max_concurrent_requests)
            slot_acquired = True
            async with self._open_mcp(bearer_token) as mcp_client:
                tools = await mcp_client.discover_tools()
                allowed_names = {t.name for t in tools}
                executor = MCPToolExecutor(
                    mcp_client=mcp_client,
                    allowed_tool_names=allowed_names,
                    conversation=conv,
                    conversation_manager=self._conv_mgr,
                )

                for iteration in range(1, settings.genie_max_tool_iterations + 1):
                    system_prompt = self._build_prompt(conv, user)
                    accumulated_text: list[str] = []
                    requested_calls = []
                    streamed_raw_contents: list[Any] = []
                    streamed_raw_parts: list[Any] = []
                    partial_stream_text = ""

                    for attempt in range(1, _GEMINI_MAX_ATTEMPTS + 1):
                        try:
                            async for chunk in gemini.stream_turn(
                                system_instruction=system_prompt,
                                contents=contents,
                                tools=tools,
                            ):
                                if chunk.text_delta:
                                    safe_delta = redact_secrets(chunk.text_delta)
                                    accumulated_text.append(safe_delta)
                                    partial_stream_text = "".join(accumulated_text)
                                    yield format_sse("assistant_delta", {"delta": safe_delta})
                                if chunk.function_calls:
                                    requested_calls.extend(chunk.function_calls)
                                if chunk.raw_content is not None:
                                    streamed_raw_contents.append(chunk.raw_content)
                                if chunk.raw_parts:
                                    streamed_raw_parts.extend(chunk.raw_parts)
                            break
                        except Exception as stream_exc:
                            app_err = _unwrap_single_app_error(stream_exc)
                            if (
                                app_err is not None
                                and is_retryable_gemini_error(app_err)
                                and not accumulated_text
                                and not requested_calls
                                and attempt < _GEMINI_MAX_ATTEMPTS
                            ):
                                delay_s = _gemini_retry_delay(attempt)
                                logger.warning(
                                    "Retrying stream_turn conv_id=%s iteration=%d attempt=%d/%d code=%s delay_s=%.2f",
                                    conv_id_str,
                                    iteration,
                                    attempt,
                                    _GEMINI_MAX_ATTEMPTS,
                                    app_err.code,
                                    delay_s,
                                )
                                streamed_raw_contents.clear()
                                streamed_raw_parts.clear()
                                await asyncio.sleep(delay_s)
                                continue
                            raise

                    if not requested_calls:
                        final_text = "".join(accumulated_text).strip() or "I'm ready to help with your order."
                        break

                    contents.append(
                        build_model_turn_content(
                            raw_contents=streamed_raw_contents,
                            raw_parts=streamed_raw_parts,
                            fallback_text="".join(accumulated_text),
                            function_calls=requested_calls,
                        )
                    )

                    fn_responses: list[tuple[str, dict[str, Any]]] = []
                    for call in requested_calls:
                        yield format_sse(
                            "tool_started",
                            {
                                "tool_name": call.name,
                                "summary": describe_tool_start(call.name),
                            },
                        )
                        outcome = await executor.execute(call.name, call.args)
                        tool_activity.append(outcome.activity)
                        yield format_sse(
                            "tool_completed",
                            outcome.activity.model_dump(),
                        )
                        fn_responses.append((outcome.tool_name, outcome.response_payload))

                    contents.append(build_function_response_content(fn_responses))
                else:
                    # Run one final no-tools synthesis pass so users get a grounded answer
                    # instead of a dead-end step-limit message.
                    turn_status = "limit_reached"
                    final_text = _LIMIT_FALLBACK_TEXT
                    synth_chunks: list[str] = []
                    try:
                        synth_contents = list(contents) + [build_user_content(_FINAL_SYNTHESIS_INSTRUCTION)]
                        async for chunk in gemini.stream_turn(
                            system_instruction=self._build_prompt(conv, user),
                            contents=synth_contents,
                            tools=[],
                        ):
                            if chunk.text_delta:
                                safe_delta = redact_secrets(chunk.text_delta)
                                synth_chunks.append(safe_delta)
                                yield format_sse("assistant_delta", {"delta": safe_delta})
                        synthesized = "".join(synth_chunks).strip()
                        if synthesized:
                            final_text = synthesized
                            turn_status = "completed"
                    except Exception as synth_exc:
                        logger.warning(
                            "Final no-tools synthesis failed in stream_chat conv_id=%s exc=%s",
                            conv_id_str,
                            _format_exc_types(synth_exc),
                        )
                        if synth_chunks:
                            final_text = "".join(synth_chunks).strip() or _LIMIT_FALLBACK_TEXT
        except Exception as exc:
            unwrapped = _unwrap_single_app_error(exc)
            if unwrapped is not None:
                if isinstance(exc, BaseExceptionGroup):
                    logger.warning(
                        "Stream chat unwrapped AppError conv_id=%s iteration=%d tool_count=%d code=%s exc=%s",
                        conv_id_str,
                        iteration,
                        len(tool_activity),
                        unwrapped.code,
                        _format_exc_types(exc),
                    )
                err_code = unwrapped.code
                err_message = unwrapped.message
            else:
                logger.error(
                    "Unhandled stream_chat error conv_id=%s iteration=%d tool_count=%d exc=%s",
                    conv_id_str,
                    iteration,
                    len(tool_activity),
                    _format_exc_types(exc),
                )
                err_code = "internal_server_error"
                err_message = "An unexpected internal error occurred."

            recovery_msg, has_mutation = _build_stream_recovery_message(
                tool_activity,
                partial_stream_text,
            )
            if recovery_msg is not None:
                # Snapshot ORM values before rollback can expire attributes on conv.
                checkout_state = conv.checkout_state
                requires_high_value = bool(conv.pending_requires_high_value_confirm)
                self._persist_recovery_message(
                    conv=conv,
                    conv_id_str=conv_id_str,
                    recovery_msg=recovery_msg,
                    tool_activity=tool_activity,
                )
                yield format_sse(
                    "assistant_message",
                    {
                        "conversation_id": conv_id_str,
                        "response": recovery_msg,
                        "checkout_state": checkout_state,
                        "requires_high_value_confirm": requires_high_value,
                        "tool_activity": [item.model_dump() for item in tool_activity],
                    },
                )
                client_err_msg = (
                    "Response interrupted after completing your action."
                    if has_mutation
                    else "AI response was interrupted before completion."
                )
            else:
                client_err_msg = err_message

            yield format_sse(
                "error",
                {"code": err_code, "message": client_err_msg},
            )
            yield format_sse("done", {"status": "error", "conversation_id": conv_id_str})
            return
        finally:
            if slot_acquired:
                _release_chat_slot(user_id)

        final_text = _guard_unplaced_order_claim(final_text, tool_activity)
        if conv.checkout_state == CheckoutState.AWAITING_CONFIRMATION.value and turn_status == "completed":
            turn_status = "awaiting_confirmation"

        try:
            self._conv_mgr.append_message(
                conversation=conv,
                role="assistant",
                content=final_text,
                tool_activity=tool_activity,
            )
            self._db.commit()
        except Exception as exc:
            self._db.rollback()
            logger.error(
                "Failed persisting stream_chat response conv_id=%s iteration=%d tool_count=%d exc=%s",
                conv_id_str,
                iteration,
                len(tool_activity),
                _format_exc_types(exc),
            )
            recovery_msg = _build_post_mutation_recovery_message(tool_activity)
            yield format_sse(
                "error",
                {
                    "code": "internal_server_error",
                    "message": recovery_msg or "An unexpected internal error occurred.",
                },
            )
            yield format_sse("done", {"status": "error", "conversation_id": conv_id_str})
            return

        yield format_sse(
            "assistant_message",
            {
                "conversation_id": conv_id_str,
                "response": final_text,
                "checkout_state": conv.checkout_state,
                "requires_high_value_confirm": bool(conv.pending_requires_high_value_confirm),
                "tool_activity": [item.model_dump() for item in tool_activity],
            },
        )
        yield format_sse(
            "done",
            {
                "status": turn_status,
                "conversation_id": conv_id_str,
                "checkout_state": conv.checkout_state,
            },
        )
