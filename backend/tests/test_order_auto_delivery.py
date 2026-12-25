"""Regression tests for ETA-synced automatic simulated order delivery progression."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.constants import OrderStatus
from app.core.database import Base
from app.models import Order, OrderStatusEvent, Restaurant, User, UserProfile
from app.services.order_service import OrderService, compute_simulated_milestones


def _setup_order(*, status: str = "PLACED", eta_minutes: int = 40):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    rest = Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="Fresh snacks.",
        lat=Decimal("12.9716"),
        lng=Decimal("77.5946"),
        rating=Decimal("4.5"),
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    user = User(is_eval_user=True, is_active=True)
    user.profile = UserProfile(city="Bengaluru", diet="veg", allergens=[])
    db.add_all([rest, user])
    db.flush()

    created = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
    order = Order(
        id=uuid.uuid4(),
        order_number="GEN-20261225-TEST01",
        user_id=user.id,
        restaurant_id="R001",
        status=status,
        currency="INR",
        subtotal_amount=Decimal("200.00"),
        delivery_fee=Decimal("40.00"),
        tax_amount=Decimal("10.00"),
        total_amount=Decimal("250.00"),
        eta_minutes=eta_minutes,
        delivery_address="Bengaluru",
        delivery_lat=Decimal("12.9716"),
        delivery_lng=Decimal("77.5946"),
        delivery_source="eval_city_centroid",
        high_value_confirmed=False,
        created_at=created,
        updated_at=created,
    )
    db.add(order)
    db.flush()
    db.add(
        OrderStatusEvent(
            order_id=order.id,
            from_status=None,
            to_status="PLACED",
            actor_type="user",
            note="Placed",
            created_at=created,
        )
    )
    db.commit()
    db.refresh(user)
    db.refresh(order)
    return engine, db, user, order, created


def test_compute_simulated_milestones_are_monotonic_and_hit_eta() -> None:
    created = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
    ms = compute_simulated_milestones(created, 40)
    assert [s for s, _ts, _n in ms] == [
        OrderStatus.ACCEPTED,
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    ]
    assert ms[0][1] == created + timedelta(minutes=4)
    assert ms[1][1] == created + timedelta(minutes=10)
    assert ms[2][1] == created + timedelta(minutes=26)
    assert ms[3][1] == created + timedelta(minutes=40)


def test_order_auto_progresses_to_delivered_after_eta_and_is_idempotent() -> None:
    engine, db, user, order, created = _setup_order(eta_minutes=40)
    try:
        svc = OrderService(db)

        # Just placed -> still PLACED
        assert svc.track_order(user=user, order_id=order.id, now=created + timedelta(minutes=1)).current_status == OrderStatus.PLACED
        # 5 min -> ACCEPTED
        assert svc.track_order(user=user, order_id=order.id, now=created + timedelta(minutes=5)).current_status == OrderStatus.ACCEPTED
        # 12 min -> PREPARING
        assert svc.track_order(user=user, order_id=order.id, now=created + timedelta(minutes=12)).current_status == OrderStatus.PREPARING
        # 30 min -> OUT_FOR_DELIVERY
        assert svc.track_order(user=user, order_id=order.id, now=created + timedelta(minutes=30)).current_status == OrderStatus.OUT_FOR_DELIVERY
        # 45 min (past 40-min ETA) -> DELIVERED with full 5-event history
        delivered = svc.track_order(user=user, order_id=order.id, now=created + timedelta(minutes=45))
        assert delivered.current_status == OrderStatus.DELIVERED
        assert [ev.to_status for ev in delivered.status_history] == [
            OrderStatus.PLACED,
            OrderStatus.ACCEPTED,
            OrderStatus.PREPARING,
            OrderStatus.OUT_FOR_DELIVERY,
            OrderStatus.DELIVERED,
        ]

        # Re-reading again must NOT duplicate status events.
        again = svc.get_order(user=user, order_id=order.id, now=created + timedelta(hours=5))
        assert again.status == OrderStatus.DELIVERED
        assert len(again.status_events) == 5
    finally:
        db.close()
        engine.dispose()


def test_list_orders_jumps_past_due_order_to_delivered_and_skips_cancelled() -> None:
    engine, db, user, order, created = _setup_order(eta_minutes=30)
    try:
        svc = OrderService(db)
        listed = svc.list_orders(user=user, now=created + timedelta(hours=2))
        assert listed.items[0].status == OrderStatus.DELIVERED
        assert len(listed.items[0].status_events) == 5

        # Cancelled order must NEVER auto-advance.
        engine2, db2, user2, cancelled_order, created2 = _setup_order(status="CANCELLED", eta_minutes=30)
        try:
            svc2 = OrderService(db2)
            res = svc2.get_order(user=user2, order_id=cancelled_order.id, now=created2 + timedelta(hours=3))
            assert res.status == OrderStatus.CANCELLED
            assert len(res.status_events) == 1
        finally:
            db2.close()
            engine2.dispose()
    finally:
        db.close()
        engine.dispose()
