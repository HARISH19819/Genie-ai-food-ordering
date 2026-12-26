"""Per-user preference memory derived strictly from past non-cancelled orders (G2)."""

from __future__ import annotations

from collections import Counter
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.constants import OrderStatus
from app.models import Order
from app.schemas.profile import (
    OrderMemoryDish,
    OrderMemoryResponse,
    OrderMemoryRestaurant,
)


def compute_order_memory(db: Session, *, user_id: uuid.UUID) -> OrderMemoryResponse:
    """Summarize the authenticated user's past orders into preference memory.

    Strictly isolated to ``user_id``; ignores cancelled orders so abandoned
    attempts never bias recommendations.
    """
    orders = (
        db.execute(
            select(Order)
            .where(Order.user_id == user_id, Order.status != OrderStatus.CANCELLED.value)
            .options(joinedload(Order.restaurant), joinedload(Order.items))
            .order_by(Order.created_at.desc())
            .limit(50)
        )
        .unique()
        .scalars()
        .all()
    )

    if not orders:
        return OrderMemoryResponse(
            total_orders=0,
            favorite_restaurants=[],
            favorite_dishes=[],
            top_cuisines=[],
            usual_suggestion=None,
        )

    rest_counts: Counter[tuple[str, str, str]] = Counter()
    cuisine_counts: Counter[str] = Counter()
    dish_counts: Counter[tuple[str, str, str, str]] = Counter()

    for order in orders:
        rest = order.restaurant
        if rest is not None:
            rest_counts[(rest.id, rest.name, rest.cuisine)] += 1
            cuisine_counts[rest.cuisine] += 1
        rest_name = rest.name if rest is not None else order.restaurant_id
        for item in order.items:
            dish_counts[(item.dish_id, item.dish_name_snapshot, order.restaurant_id, rest_name)] += int(
                item.quantity
            )

    favorite_restaurants = [
        OrderMemoryRestaurant(
            restaurant_id=rid,
            restaurant_name=rname,
            cuisine=cuisine,
            order_count=count,
        )
        for (rid, rname, cuisine), count in rest_counts.most_common(3)
    ]
    favorite_dishes = [
        OrderMemoryDish(
            dish_id=did,
            dish_name=dname,
            restaurant_id=rid,
            restaurant_name=rname,
            total_quantity=qty,
        )
        for (did, dname, rid, rname), qty in dish_counts.most_common(5)
    ]
    top_cuisines = [cuisine for cuisine, _ in cuisine_counts.most_common(3)]

    usual_suggestion: str | None = None
    if favorite_dishes:
        top = favorite_dishes[0]
        usual_suggestion = f"Order your usual {top.dish_name} from {top.restaurant_name}?"
    elif favorite_restaurants:
        top_r = favorite_restaurants[0]
        usual_suggestion = f"Show me the menu from my favorite spot, {top_r.restaurant_name}."

    return OrderMemoryResponse(
        total_orders=len(orders),
        favorite_restaurants=favorite_restaurants,
        favorite_dishes=favorite_dishes,
        top_cuisines=top_cuisines,
        usual_suggestion=usual_suggestion,
    )


def format_memory_prompt_summary(db: Session, *, user_id: uuid.UUID) -> str | None:
    """Return a concise single-line preference summary for Genie's system prompt."""
    memory = compute_order_memory(db, user_id=user_id)
    if memory.total_orders == 0:
        return None
    parts: list[str] = [f"{memory.total_orders} past order(s)"]
    if memory.favorite_restaurants:
        r = memory.favorite_restaurants[0]
        parts.append(f"favorite restaurant: {r.restaurant_name} ({r.order_count}x)")
    if memory.favorite_dishes:
        d = memory.favorite_dishes[0]
        parts.append(f"most ordered dish: {d.dish_name} from {d.restaurant_name} ({d.total_quantity}x)")
    if memory.top_cuisines:
        parts.append(f"top cuisines: {', '.join(memory.top_cuisines)}")
    return "; ".join(parts)
