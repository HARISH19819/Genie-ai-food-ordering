"""Configuration validation tests for environment-driven Settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_development_defaults() -> None:
    settings = Settings(_env_file=None, app_env="development")
    assert settings.api_prefix == "/api"
    assert settings.mcp_mount_path == "/mcp"
    assert settings.is_postgresql is True
    assert settings.high_value_order_threshold_inr == 2000


def test_cors_origins_parses_comma_separated_string() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins="https://genie.vercel.app, http://localhost:3000",  # type: ignore[arg-type]
    )
    assert settings.cors_origins == ["https://genie.vercel.app", "http://localhost:3000"]


def test_path_prefix_requires_leading_slash() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, api_prefix="api")


def test_production_rejects_short_or_placeholder_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            jwt_secret_key="too-short",
            database_url="postgresql+psycopg://u:p@host:5432/db?sslmode=require",
        )

    with pytest.raises(ValidationError, match="placeholder"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            jwt_secret_key="CHANGE_ME_" + "x" * 40,
            database_url="postgresql+psycopg://u:p@host:5432/db?sslmode=require",
        )


def test_production_rejects_debug_and_non_postgres() -> None:
    valid_secret = "s" * 48
    with pytest.raises(ValidationError, match="DEBUG"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=True,
            jwt_secret_key=valid_secret,
            database_url="postgresql+psycopg://u:p@host:5432/db?sslmode=require",
        )

    with pytest.raises(ValidationError, match="PostgreSQL"):
        Settings(
            _env_file=None,
            app_env="staging",
            debug=False,
            jwt_secret_key=valid_secret,
            database_url="sqlite:///./local.db",
        )


def test_production_accepts_valid_configuration() -> None:
    settings = Settings(
        _env_file=None,
        app_env="production",
        debug=False,
        jwt_secret_key="a" * 64,
        database_url="postgresql+psycopg://u:p@neon.tech:5432/genie?sslmode=require",
        cors_origins=["https://genie.vercel.app"],
    )
    assert settings.app_env == "production"
    assert settings.is_postgresql is True


def test_production_rejects_wildcard_or_localhost_cors() -> None:
    valid_secret = "s" * 48
    valid_db = "postgresql+psycopg://u:p@neon.tech:5432/genie?sslmode=require"
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(
            _env_file=None,
            app_env="staging",
            debug=False,
            jwt_secret_key=valid_secret,
            database_url=valid_db,
            cors_origins=["*"],
        )
    with pytest.raises(ValidationError, match="localhost"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            jwt_secret_key=valid_secret,
            database_url=valid_db,
            cors_origins=["http://localhost:3000"],
        )
    with pytest.raises(ValidationError, match="https://"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            jwt_secret_key=valid_secret,
            database_url=valid_db,
            cors_origins=["http://genie.vercel.app"],
        )
