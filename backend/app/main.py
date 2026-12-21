"""FastAPI application factory for Genie Phase 1 foundation.

Commerce endpoints, MCP tools, and Gemini agent orchestration are
intentionally deferred to Phases 2 and 3. This module exposes only the
foundation health check and configures CORS from environment settings.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
        description=(
            "Phase 1 foundation for Genie — AI-powered food ordering platform "
            "for India AI Open 2026."
        ),
    )

    if settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @application.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        """Liveness endpoint used by Render and local smoke checks."""
        return {"status": "ok", "environment": settings.app_env}

    return application


app = create_app()
