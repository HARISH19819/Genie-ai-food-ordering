"""Authenticated Genie AI chat and conversation HTTP routes (``/api/chat/*``)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent.agent_service import GenieAgentService
from app.agent.conversation_manager import ConversationManager
from app.agent.schemas import (
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
)
from app.api.dependencies import bearer_scheme, get_current_user
from app.core.database import get_db
from app.core.exceptions import AuthenticationError
from app.models import User
from app.schemas.common import ErrorDetail

router = APIRouter(prefix="/chat", tags=["chat"])


def get_agent_service(db: Annotated[Session, Depends(get_db)]) -> GenieAgentService:
    """Construct a ``GenieAgentService`` scoped to the current DB session."""
    return GenieAgentService(db)


def get_conversation_manager(db: Annotated[Session, Depends(get_db)]) -> ConversationManager:
    """Construct a ``ConversationManager`` scoped to the current DB session."""
    return ConversationManager(db)


def get_raw_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    """Extract the verified bearer token string for forwarding to ``/mcp``."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Missing bearer authorization token.", code="missing_token")
    return credentials.credentials


@router.post(
    "",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
    summary="Send a chat message to Genie",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Conversation not found for this user."},
        503: {"model": ErrorDetail, "description": "Gemini API key missing, rate limited, timed out, or MCP unavailable."},
    },
)
async def chat(
    payload: ChatRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    bearer_token: Annotated[str, Depends(get_raw_bearer_token)],
    agent_service: Annotated[GenieAgentService, Depends(get_agent_service)],
) -> ChatResponse:
    """Execute a multi-turn Genie conversation step using Gemini and remote MCP tools."""
    return await agent_service.run_chat(
        user=current_user,
        bearer_token=bearer_token,
        payload=payload,
    )


@router.post(
    "/stream",
    status_code=status.HTTP_200_OK,
    summary="Stream a chat turn from Genie using Server-Sent Events",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
async def chat_stream(
    payload: ChatRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    bearer_token: Annotated[str, Depends(get_raw_bearer_token)],
    agent_service: Annotated[GenieAgentService, Depends(get_agent_service)],
) -> StreamingResponse:
    """Stream SSE events (``conversation_started``, ``assistant_delta``, ``tool_started``, ``tool_completed``, ``assistant_message``, ``error``, ``done``)."""
    return StreamingResponse(
        agent_service.stream_chat(
            user=current_user,
            bearer_token=bearer_token,
            payload=payload,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List the authenticated user's conversations",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
    },
)
def list_conversations(
    current_user: Annotated[User, Depends(get_current_user)],
    conv_manager: Annotated[ConversationManager, Depends(get_conversation_manager)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> ConversationListResponse:
    """Return paginated conversations belonging exclusively to the authenticated user."""
    return conv_manager.list_conversations(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get an authenticated user's conversation history",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Conversation not found for this user."},
    },
)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    conv_manager: Annotated[ConversationManager, Depends(get_conversation_manager)],
) -> ConversationDetailResponse:
    """Return messages and checkout state for an owned conversation."""
    return conv_manager.get_conversation_detail(
        user_id=current_user.id,
        conversation_id=conversation_id,
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive an authenticated user's conversation",
    responses={
        401: {"model": ErrorDetail, "description": "Missing, invalid, or expired bearer token."},
        404: {"model": ErrorDetail, "description": "Conversation not found for this user."},
    },
)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    conv_manager: Annotated[ConversationManager, Depends(get_conversation_manager)],
) -> None:
    """Archive an owned conversation and clear any pending confirmation state."""
    conv_manager.archive_conversation(
        user_id=current_user.id,
        conversation_id=conversation_id,
    )
