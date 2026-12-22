"""Repository layer for OrderConfirmations, Orders, OrderItems, and Events."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Order, OrderConfirmation, OrderItem, OrderStatusEvent


class OrderRepository:
    """Encapsulates SQLAlchemy queries for confirmations and orders."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_confirmation_by_token_hash(
        self,
        token_hash: str,
        *,
        for_update: bool = False,
    ) -> OrderConfirmation | None:
        """Fetch an order confirmation record by SHA-256 token hash."""
        stmt = select(OrderConfirmation).where(OrderConfirmation.token_hash == token_hash)
        if for_update and self._db.bind is not None and self._db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self._db.execute(stmt).scalar_one_or_none()

    def get_order_by_id_for_user(
        self,
        *,
        order_id: uuid.UUID,
        user_id: uuid.UUID,
        for_update: bool = False,
    ) -> Order | None:
        """Load a single order strictly scoped to ``user_id``."""
        stmt = (
            select(Order)
            .where(Order.id == order_id, Order.user_id == user_id)
            .options(
                joinedload(Order.restaurant),
                joinedload(Order.items),
                joinedload(Order.status_events),
            )
        )
        if for_update and self._db.bind is not None and self._db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(of=Order)
        return self._db.execute(stmt).unique().scalar_one_or_none()

    def get_order_by_id_internal(
        self,
        order_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Order | None:
        """Load an order for internal lifecycle simulation (not exposed to users)."""
        stmt = (
            select(Order)
            .where(Order.id == order_id)
            .options(
                joinedload(Order.restaurant),
                joinedload(Order.items),
                joinedload(Order.status_events),
            )
        )
        if for_update and self._db.bind is not None and self._db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(of=Order)
        return self._db.execute(stmt).unique().scalar_one_or_none()

    def list_orders_for_user(
        self,
        *,
        user_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
        newest_first: bool = True,
    ) -> tuple[list[Order], int]:
        """List orders belonging exclusively to ``user_id`` with total count."""
        total = int(
            self._db.execute(
                select(func.count()).select_from(Order).where(Order.user_id == user_id)
            ).scalar_one()
        )
        order_clause = Order.created_at.desc() if newest_first else Order.created_at.asc()
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(
                joinedload(Order.restaurant),
                joinedload(Order.items),
                joinedload(Order.status_events),
            )
            .order_by(order_clause, Order.id.asc())
            .limit(limit)
            .offset(offset)
        )
        rows = list(self._db.execute(stmt).unique().scalars().all())
        return rows, total

    def create_order_with_items_and_event(
        self,
        *,
        order: Order,
        items: list[OrderItem],
        initial_event: OrderStatusEvent,
    ) -> Order:
        """Persist order, immutable item snapshots, and initial status event."""
        self._db.add(order)
        self._db.flush()
        for item in items:
            item.order_id = order.id
        initial_event.order_id = order.id
        self._db.add_all(items)
        self._db.add(initial_event)
        self._db.flush()
        return order
