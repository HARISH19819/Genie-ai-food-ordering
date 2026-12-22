"""Request-scoped database session helper for MCP tool execution.

Holds NO user or cart state — only a reference to the SQLAlchemy session
factory (defaulting to the shared lazy engine/session factory).
"""

from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Callable, Generator

from sqlalchemy.orm import Session

from app.core.database import get_session_factory

_session_factory_override: Callable[[], Session] | None = None


def set_mcp_session_factory_override(factory: Callable[[], Session] | None) -> None:
    """Allow automated tests to bind MCP requests to an isolated DB session factory."""
    global _session_factory_override
    _session_factory_override = factory


def get_mcp_session_factory() -> Callable[[], Session]:
    """Return the active session factory for MCP requests."""
    if _session_factory_override is not None:
        return _session_factory_override
    return get_session_factory()


@contextmanager
def open_mcp_db_session() -> Generator[Session, None, None]:
    """Open and cleanly close a dedicated database session for one MCP call."""
    factory = get_mcp_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
