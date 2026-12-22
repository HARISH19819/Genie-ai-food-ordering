"""Automated evaluation-token HTTP route (``POST /api/eval/token``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_auth_service
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/eval", tags=["evaluation"])


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Create an isolated evaluation user and return a bearer token",
)
def issue_eval_token(
    payload: EvalTokenRequest,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> EvalTokenResponse:
    """Create a fresh evaluation user with the supplied profile and return ``{"token": "..."}``."""
    return auth_service.create_eval_token(payload)
