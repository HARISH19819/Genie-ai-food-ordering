"""Request-scoped authenticated user context and error conversion for MCP tools.

User identity is derived exclusively from the MCP SDK's request-scoped
``auth_context_var`` populated by ``AuthContextMiddleware`` after bearer JWT
verification. No global mutable user state is ever stored.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import TypeVar

import anyio
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, AuthenticationError
from app.mcp.dependencies import open_mcp_db_session
from app.models import User
from app.repositories.user_repository import UserRepository

T = TypeVar("T")


def get_authenticated_user_id() -> uuid.UUID:
    """Extract the verified user UUID from the current request context."""
    access_token = get_access_token()
    if access_token is None or not access_token.client_id:
        raise AuthenticationError("Missing authenticated MCP context.", code="missing_token")
    try:
        return uuid.UUID(access_token.client_id)
    except ValueError as exc:
        raise AuthenticationError("Invalid authenticated user identifier.", code="invalid_token") from exc


def _to_tool_error(exc: AppError) -> ToolError:
    payload = {
        "code": exc.code,
        "message": exc.message,
        "details": exc.details,
    }
    return ToolError(json.dumps(payload))


async def execute_for_authenticated_user(fn: Callable[[Session, User], T]) -> T:
    """Run ``fn(db, user)`` in a worker thread with a fresh request-scoped session."""
    try:
        user_id = get_authenticated_user_id()
    except AppError as exc:
        raise _to_tool_error(exc) from exc

    def _run() -> T:
        with open_mcp_db_session() as db:
            user = UserRepository(db).get_by_id(user_id, include_profile=True)
            if user is None or not user.is_active:
                raise AuthenticationError(
                    "User associated with bearer token was not found or is inactive.",
                    code="invalid_token_user",
                )
            return fn(db, user)

    try:
        return await anyio.to_thread.run_sync(_run)
    except AppError as exc:
        raise _to_tool_error(exc) from exc
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(
            json.dumps(
                {
                    "code": "internal_server_error",
                    "message": "An unexpected internal error occurred.",
                    "details": None,
                }
            )
        ) from exc
