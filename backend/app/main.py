"""FastAPI application factory for Genie Backend & Remote MCP Server (Phase 2C)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app.api.auth import router as auth_router
from app.api.carts import router as cart_router
from app.api.chat import router as chat_router
from app.api.eval import router as eval_router
from app.api.groups import router as groups_router
from app.api.menus import router as menus_router
from app.api.orders import router as orders_router
from app.api.profile import router as profile_router
from app.api.restaurants import router as restaurants_router
from app.core.config import get_settings
from app.core.database import check_database_connection
from app.core.exceptions import AppError
from app.core.rate_limit import RateLimitMiddleware
from app.mcp.server import build_mcp_server, build_mcp_streamable_http_app
from app.schemas.common import ErrorDetail

logger = logging.getLogger(__name__)

OPENAPI_TAGS = [
    {"name": "system", "description": "Liveness and database readiness checks."},
    {"name": "auth", "description": "Standard user signup, login, and identity endpoints."},
    {"name": "evaluation", "description": "Automated hackathon evaluation token contract."},
    {"name": "profile", "description": "User diet, allergen, budget, and delivery preferences."},
    {"name": "restaurants", "description": "Restaurant discovery with IST availability and Haversine ETA."},
    {"name": "menus", "description": "Restaurant dish menus preserving duplicate dish names and IDs."},
    {"name": "cart", "description": "Single-restaurant per-user carts with backend guardrails."},
    {"name": "orders", "description": "Checkout preview, confirmation placement, tracking, and cancellation."},
    {"name": "groups", "description": "Shared-link group ordering with per-participant diet/allergen checks."},
    {"name": "chat", "description": "Gemini-powered Genie AI assistant, SSE streaming, and conversation management."},
]


def create_app() -> FastAPI:
    """Create and configure the FastAPI app and mounted ``/mcp`` Streamable HTTP server."""
    settings = get_settings()

    mcp_route = Route(
        settings.mcp_mount_path,
        endpoint=build_mcp_streamable_http_app(build_mcp_server()),
        methods=["GET", "POST", "DELETE", "HEAD"],
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        # Create a fresh FastMCP + StreamableHTTPSessionManager per lifespan cycle
        # because the MCP SDK allows session_manager.run() only once per instance.
        mcp_server = build_mcp_server()
        mcp_subapp = build_mcp_streamable_http_app(mcp_server)
        mcp_route.app = mcp_subapp
        app_instance.state.mcp_server = mcp_server
        async with mcp_server.session_manager.run():
            yield

    application = FastAPI(
        title=settings.app_name,
        version="0.4.0",
        debug=settings.debug,
        lifespan=lifespan,
        openapi_tags=OPENAPI_TAGS,
        description=(
            "Genie — AI-powered food ordering platform for India AI Open 2026. "
            "Includes the Twiggy Commerce API (/api/*), the authenticated remote "
            "Streamable HTTP MCP server (/mcp), and the Gemini AI agent (/api/chat/*)."
        ),
    )

    # Register pure-ASGI rate limiter inside CORSMiddleware so 429 responses
    # still include proper CORS headers and SSE streams remain unbuffered.
    application.add_middleware(RateLimitMiddleware)

    if settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Mcp-Session-Id", "Last-Event-Id"],
            expose_headers=["Mcp-Session-Id"],
        )

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        body = ErrorDetail(code=exc.code, message=exc.message, details=exc.details)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        # Log exception type only to avoid leaking credentials or payloads to logs/clients.
        logger.error("Unhandled server error: %s", type(exc).__name__)
        body = ErrorDetail(
            code="internal_server_error",
            message="An unexpected internal error occurred.",
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=body.model_dump(),
        )

    @application.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        """Liveness endpoint used by Render and local smoke checks."""
        return {"status": "ok", "environment": settings.app_env}

    @application.get("/health/db", tags=["system"])
    def database_health_check() -> JSONResponse:
        """Readiness check verifying database connectivity via ``SELECT 1``."""
        result = check_database_connection()
        code = status.HTTP_200_OK if result["status"] == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=code, content=result)

    application.include_router(auth_router, prefix=settings.api_prefix)
    application.include_router(eval_router, prefix=settings.api_prefix)
    application.include_router(profile_router, prefix=settings.api_prefix)
    application.include_router(restaurants_router, prefix=settings.api_prefix)
    application.include_router(menus_router, prefix=settings.api_prefix)
    application.include_router(cart_router, prefix=settings.api_prefix)
    application.include_router(orders_router, prefix=settings.api_prefix)
    application.include_router(groups_router, prefix=settings.api_prefix)
    application.include_router(chat_router, prefix=settings.api_prefix)

    # Mount the official MCP Streamable HTTP Starlette app directly at exact /mcp path
    # (no trailing-slash redirect) so standard MCP clients connect cleanly.
    application.router.routes.append(mcp_route)
    return application


app = create_app()
