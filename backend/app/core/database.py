"""SQLAlchemy 2.x engine, session factory, health check, and declarative base."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import DateTime, Engine, MetaData, create_engine, func, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import get_settings

# Deterministic constraint naming convention for Alembic migrations.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """UTC ``created_at`` and ``updated_at`` audit columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )


def _normalize_postgres_url(database_url: str) -> str:
    """Ensure Neon/PostgreSQL URLs explicitly use the psycopg v3 dialect."""
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def create_db_engine(database_url: str | None = None, echo: bool | None = None) -> Engine:
    """Create a SQLAlchemy engine using the supplied or configured URL.

    For PostgreSQL URLs (including Neon), ``pool_pre_ping=True`` is enabled
    to recover gracefully from serverless idle disconnects, and TLS query
    parameters such as ``sslmode=require`` are preserved without logging
    credentials.
    """
    settings = get_settings()
    raw_url = database_url or settings.database_url
    url = _normalize_postgres_url(raw_url)
    kwargs: dict[str, object] = {
        "echo": settings.database_echo if echo is None else echo,
    }
    if not url.startswith("sqlite"):
        kwargs["pool_pre_ping"] = True
        kwargs["pool_recycle"] = 300
    return create_engine(url, **kwargs)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the lazily initialized singleton SQLAlchemy engine."""
    return create_db_engine()


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized session factory bound to ``get_engine()``."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(engine: Engine | None = None) -> dict[str, object]:
    """Run a lightweight ``SELECT 1`` health check without exposing secrets."""
    target_engine = engine or get_engine()
    parsed = make_url(str(target_engine.url))
    try:
        with target_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "dialect": target_engine.dialect.name,
            "sslmode": parsed.query.get("sslmode"),
        }
    except Exception as exc:
        return {
            "status": "error",
            "dialect": target_engine.dialect.name,
            "error_type": type(exc).__name__,
        }
