"""Environment-driven application configuration for Genie backend."""

from __future__ import annotations

from functools import lru_cache
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly typed runtime settings loaded from environment variables.

    Secrets such as ``jwt_secret_key`` and ``database_url`` must always be
    supplied via environment variables or a local ``.env`` file.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Genie AI Food Ordering API"
    app_env: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api"

    # Database
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/genie_dev",
        description="SQLAlchemy database URL (PostgreSQL / Neon in production).",
    )
    database_echo: bool = False

    # Authentication & JWT
    jwt_secret_key: str = Field(
        default="",
        description="Secret key for signing bearer JWTs. Must be set explicitly outside tests.",
    )
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=120, ge=5, le=10080)
    eval_token_expire_minutes: int = Field(default=60, ge=5, le=1440)

    # Commerce business rules
    order_confirmation_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    order_cancel_cutoff_minutes: int = Field(default=15, ge=1, le=120)
    high_value_order_threshold_inr: Decimal = Field(
        default=Decimal("2000.00"),
        gt=Decimal("0"),
    )
    default_delivery_fee_inr: Decimal = Field(
        default=Decimal("40.00"),
        ge=Decimal("0"),
    )
    gst_tax_rate: Decimal = Field(
        default=Decimal("0.05"),
        ge=Decimal("0"),
        le=Decimal("0.50"),
    )
    estimated_delivery_speed_kmph: float = Field(default=20.0, gt=0.0, le=100.0)
    min_travel_minutes: int = Field(default=5, ge=1, le=60)
    delivery_buffer_minutes: int = Field(default=5, ge=0, le=30)

    # CORS
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # MCP Server (Phase 2C)
    mcp_server_host: str = "0.0.0.0"
    mcp_server_port: int = Field(default=8001, ge=1, le=65535)
    mcp_mount_path: str = "/mcp"
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1:*", "localhost:*", "testserver"]
    )
    commerce_api_base_url: str = "http://localhost:8000"

    # AI Agent (Phase 3)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    mcp_server_url: str = "http://localhost:8000/mcp"
    genie_max_tool_iterations: int = Field(default=8, ge=1, le=20)
    genie_max_concurrent_requests: int = Field(default=6, ge=1, le=50)
    genie_request_timeout_seconds: float = Field(default=30.0, gt=1.0, le=180.0)
    genie_max_history_messages: int = Field(default=20, ge=2, le=100)

    # HTTP Rate Limiting (Phase 7C-2; single-worker safe, swappable to Redis later)
    rate_limit_enabled: bool = True
    rate_limit_trusted_proxy_hops: int = Field(default=1, ge=0, le=5)
    rate_limit_login_per_min: int = Field(default=10, ge=1, le=1000)
    rate_limit_signup_per_min: int = Field(default=5, ge=1, le=1000)
    rate_limit_eval_per_min: int = Field(default=60, ge=1, le=1000)
    rate_limit_eval_per_hour: int = Field(default=200, ge=1, le=10000)
    rate_limit_chat_per_min: int = Field(default=20, ge=1, le=1000)
    rate_limit_mcp_per_min: int = Field(default=120, ge=1, le=5000)

    @field_validator("cors_origins", "mcp_allowed_hosts", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        """Accept either a JSON array or a comma-separated string."""
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                import json

                return json.loads(raw)
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        return value

    @field_validator("api_prefix", "mcp_mount_path")
    @classmethod
    def ensure_leading_slash(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            raise ValueError("Path prefix must start with '/'.")
        return cleaned.rstrip("/") or "/"

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        """Reject weak/missing JWT secrets and debug mode in production/staging."""
        if self.app_env in {"staging", "production"}:
            if self.debug:
                raise ValueError("DEBUG must be False in staging and production.")
            if not self.jwt_secret_key or len(self.jwt_secret_key) < 32:
                raise ValueError(
                    "JWT_SECRET_KEY must be set to at least 32 characters in staging/production."
                )
            if self.jwt_secret_key.startswith("CHANGE_ME"):
                raise ValueError("JWT_SECRET_KEY must not use placeholder values.")
            if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
                raise ValueError(
                    "DATABASE_URL must point to PostgreSQL in staging/production."
                )
            if "CHANGE_ME" in self.database_url:
                raise ValueError("DATABASE_URL must not use placeholder values.")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must not contain wildcard '*' in staging/production.")
            if self.app_env == "production":
                for origin in self.cors_origins:
                    lowered = origin.lower()
                    if "localhost" in lowered or "127.0.0.1" in lowered:
                        raise ValueError(
                            "CORS_ORIGINS must not include localhost/127.0.0.1 in production."
                        )
                    if not lowered.startswith("https://"):
                        raise ValueError(
                            "CORS_ORIGINS entries must use https:// in production."
                        )
        return self

    @property
    def is_postgresql(self) -> bool:
        return self.database_url.startswith(("postgresql://", "postgresql+psycopg://"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings instance."""
    return Settings()
