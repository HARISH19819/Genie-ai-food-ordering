"""Authenticated shared-link Group Order HTTP routes (``/api/groups/*``)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.database import get_db
from app.models import User
from app.schemas.group_order import (
    AddGroupItemRequest,
    CreateGroupOrderRequest,
    GroupCheckoutResponse,
    GroupOrderResponse,
)
from app.services.group_order_service import GroupOrderService

router = APIRouter(prefix="/groups", tags=["groups"])


@router.get("", response_model=list[GroupOrderResponse])
def list_groups(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[GroupOrderResponse]:
    return GroupOrderService(db).list_groups(user=current_user)


@router.post("", response_model=GroupOrderResponse, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateGroupOrderRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GroupOrderResponse:
    return GroupOrderService(db).create_group(user=current_user, payload=payload)


@router.get("/{code}", response_model=GroupOrderResponse)
def get_group(
    code: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GroupOrderResponse:
    return GroupOrderService(db).get_group(user=current_user, code=code)


@router.post("/{code}/items", response_model=GroupOrderResponse)
def add_group_item(
    code: str,
    payload: AddGroupItemRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GroupOrderResponse:
    return GroupOrderService(db).add_item(user=current_user, code=code, payload=payload)


@router.delete("/{code}/items/{item_id}", response_model=GroupOrderResponse)
def remove_group_item(
    code: str,
    item_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GroupOrderResponse:
    return GroupOrderService(db).remove_item(user=current_user, code=code, item_id=item_id)


@router.post("/{code}/checkout", response_model=GroupCheckoutResponse)
def load_group_to_cart(
    code: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GroupCheckoutResponse:
    return GroupOrderService(db).load_into_host_cart(user=current_user, code=code)
