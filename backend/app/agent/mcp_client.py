"""Official Python MCP SDK Streamable HTTP client for the Genie AI agent.

Connects strictly to the configured trusted ``MCP_SERVER_URL`` endpoint using
the authenticated user's bearer JWT. Never accepts arbitrary URLs from user
messages and never bypasses MCP authentication.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, ServiceUnavailableError

logger = logging.getLogger(__name__)


def _format_exc_types(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        return f"{type(exc).__name__}[{','.join(_format_exc_types(sub) for sub in exc.exceptions)}]"
    return type(exc).__name__


def _is_only_closed_resource_error(exc: BaseException) -> bool:
    """Return True strictly when every leaf exception is ``anyio.ClosedResourceError``."""
    if isinstance(exc, anyio.ClosedResourceError):
        return True
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return all(_is_only_closed_resource_error(sub) for sub in exc.exceptions)
    return False


@dataclass(frozen=True)
class MCPToolDefinition:
    """Discovered MCP tool metadata passed to Gemini function calling."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class MCPToolCallResult:
    """Structured result returned from invoking a remote MCP tool."""

    tool_name: str
    is_error: bool
    payload: dict[str, Any]


def _parse_call_result(tool_name: str, result: Any) -> MCPToolCallResult:
    is_error = bool(getattr(result, "isError", False))
    structured = getattr(result, "structuredContent", None)
    if structured and not is_error:
        return MCPToolCallResult(
            tool_name=tool_name,
            is_error=False,
            payload=dict(structured),
        )

    text_chunks = [
        chunk.text
        for chunk in (getattr(result, "content", None) or [])
        if getattr(chunk, "type", None) == "text"
    ]
    raw_text = "\n".join(text_chunks).strip()
    if raw_text:
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                return MCPToolCallResult(tool_name=tool_name, is_error=is_error, payload=parsed)
        except json.JSONDecodeError:
            # FastMCP prefixes ToolError payloads with "Error executing tool <name>: ".
            brace_idx = raw_text.find("{")
            if brace_idx != -1:
                try:
                    parsed = json.loads(raw_text[brace_idx:])
                    if isinstance(parsed, dict):
                        return MCPToolCallResult(
                            tool_name=tool_name,
                            is_error=is_error,
                            payload=parsed,
                        )
                except json.JSONDecodeError:
                    pass

    return MCPToolCallResult(
        tool_name=tool_name,
        is_error=is_error,
        payload={"message": raw_text or ("Tool call failed." if is_error else "OK")},
    )


class GenieMCPClient:
    """Scoped MCP client session wrapper bound to a single user's bearer JWT."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def discover_tools(self) -> list[MCPToolDefinition]:
        """Discover actual tools and JSON Schemas from the remote MCP server."""
        tools_response = await self._session.list_tools()
        return [
            MCPToolDefinition(
                name=tool.name,
                description=tool.description or "",
                input_schema=dict(tool.inputSchema or {"type": "object", "properties": {}}),
            )
            for tool in tools_response.tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> MCPToolCallResult:
        """Invoke a remote MCP tool via the real Streamable HTTP protocol."""
        result = await self._session.call_tool(name, arguments or {})
        return _parse_call_result(name, result)


@asynccontextmanager
async def open_mcp_client(
    *,
    bearer_token: str,
    mcp_server_url: str | None = None,
    timeout_seconds: float | None = None,
) -> AsyncIterator[GenieMCPClient]:
    """Open an authenticated, request-scoped Streamable HTTP MCP client session."""
    settings = get_settings()
    target_url = (mcp_server_url or settings.mcp_server_url).strip()
    timeout = timeout_seconds or settings.genie_request_timeout_seconds

    if not bearer_token or not bearer_token.strip():
        raise AuthenticationError("Missing bearer token for MCP client.", code="missing_token")

    headers = {"Authorization": f"Bearer {bearer_token.strip()}"}
    body_failed = False
    yield_completed = False
    try:
        async with httpx.AsyncClient(headers=headers, timeout=timeout) as http_client:
            async with streamable_http_client(target_url, http_client=http_client) as (
                read_stream,
                write_stream,
                _get_session_id,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    try:
                        yield GenieMCPClient(session)
                        yield_completed = True
                    except BaseException:
                        body_failed = True
                        raise
    except httpx.HTTPStatusError as exc:
        if body_failed:
            raise
        logger.warning(
            "MCP client HTTP error phase=%s status=%s exc=%s",
            "teardown" if yield_completed else "connect",
            exc.response.status_code,
            _format_exc_types(exc),
        )
        if exc.response.status_code == 401:
            raise AuthenticationError(
                "MCP server rejected bearer authentication.",
                code="mcp_unauthorized",
            ) from exc
        raise ServiceUnavailableError(
            "Remote MCP server returned an error.",
            code="mcp_http_error",
            details={"status_code": exc.response.status_code},
        ) from exc
    except (httpx.TimeoutException, TimeoutError) as exc:
        if body_failed:
            raise
        logger.warning(
            "MCP client timeout phase=%s exc=%s",
            "teardown" if yield_completed else "connect",
            _format_exc_types(exc),
        )
        raise ServiceUnavailableError(
            "Timed out connecting to remote MCP server.",
            code="mcp_timeout",
        ) from exc
    except Exception as exc:
        if body_failed:
            raise
        # Only ignore a pure ClosedResourceError raised strictly during teardown
        # AFTER the caller's `async with` block completed normally with no error.
        if yield_completed and _is_only_closed_resource_error(exc):
            logger.warning(
                "MCP client teardown ClosedResourceError after completed session exc=%s",
                _format_exc_types(exc),
            )
            return
        phase = "teardown" if yield_completed else "connect"
        logger.warning(
            "MCP client error phase=%s exc=%s",
            phase,
            _format_exc_types(exc),
        )
        # Unwrap ExceptionGroup / TaskGroup errors produced by anyio/MCP client cleanly.
        msg = str(exc)
        if "401" in msg or "Unauthorized" in msg:
            raise AuthenticationError(
                "MCP server rejected bearer authentication.",
                code="mcp_unauthorized",
            ) from exc
        if "timed out" in msg.lower() or "timeout" in msg.lower():
            raise ServiceUnavailableError(
                "Timed out connecting to remote MCP server.",
                code="mcp_timeout",
            ) from exc
        raise ServiceUnavailableError(
            "Unable to connect to remote MCP server.",
            code="mcp_connection_error",
        ) from exc
