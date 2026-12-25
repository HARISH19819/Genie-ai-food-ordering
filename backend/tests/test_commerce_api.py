"""Comprehensive Phase 2B Twiggy Commerce API tests.

Covers restaurant discovery, IST availability + overnight hours, Haversine ETA,
menu filtering & duplicate dish names, diet/allergen guardrails, cart lifecycle
& isolation, checkout confirmation invariants, high-value >INR 2,000 guardrail,
order placement atomicity, lifecycle simulator, cancellation policy, OpenAPI
docs registration, and an end-to-end live Neon PostgreSQL smoke test (with full
cleanup of ephemeral test records).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.constants import OrderStatus
from app.core.database import Base, create_db_engine, get_db
from app.core.exceptions import ConflictError
from app.core.security import decode_access_token
from app.main import app
from app.models import Dish, Order, OrderConfirmation, Restaurant, User
from app.services.checkout_service import hash_confirmation_id
from app.services.delivery_service import (
    calculate_eta,
    check_restaurant_availability,
    haversine_distance_km,
)
from app.services.order_service import OrderService
from scripts.seed_database import seed_session

IST = ZoneInfo("Asia/Kolkata")
TEST_JWT_SECRET = "test-secret-key-for-phase-2b-commerce-tests-123456"


@pytest.fixture
def patched_jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)


@pytest.fixture
def seeded_sqlite_factory():
    """In-memory SQLite seeded from canonical JSON (120 restaurants, 3,000 dishes)."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, _conn_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        seed_session(db)
    yield factory
    engine.dispose()


@pytest.fixture
def client(seeded_sqlite_factory, patched_jwt_settings):
    def override_get_db():
        db = seeded_sqlite_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def _eval_headers(client: TestClient, *, diet: str = "nonveg", allergens=None, city: str = "Bengaluru", budget=None) -> dict[str, str]:
    payload: dict[str, object] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        payload["budget"] = budget
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _find_dish(factory, *, restaurant_id: str | None = None, exclude_restaurant_id: str | None = None, city: str | None = None, veg_type: str | None = None, jain_friendly: bool | None = None, has_allergen: str | None = None, no_allergens: bool = False, min_price: Decimal | None = None, open_only: bool = True) -> Dish:
    with factory() as db:
        stmt = select(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        if open_only:
            stmt = stmt.where(Restaurant.is_open.is_(True), Restaurant.open_hours == "10:00-23:00")
        if restaurant_id:
            stmt = stmt.where(Dish.restaurant_id == restaurant_id)
        if exclude_restaurant_id:
            stmt = stmt.where(Dish.restaurant_id != exclude_restaurant_id)
        if city:
            stmt = stmt.where(Restaurant.city == city)
        if veg_type:
            stmt = stmt.where(Dish.veg_type == veg_type)
        if jain_friendly is not None:
            stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
        if min_price is not None:
            stmt = stmt.where(Dish.price >= min_price)
        for dish in db.execute(stmt.order_by(Dish.id.asc())).scalars().all():
            if has_allergen and has_allergen not in dish.allergens:
                continue
            if no_allergens and dish.allergens:
                continue
            return dish
    raise AssertionError("No matching dish found in seeded dataset.")


def test_availability_overnight_and_closed_override() -> None:
    # Closed restaurant stays unavailable even during open hours
    noon_ist = datetime(2026, 12, 22, 12, 0, tzinfo=IST)
    closed = check_restaurant_availability(is_open=False, open_hours="10:00-23:00", now=noon_ist)
    assert closed.is_available is False
    assert closed.reason == "restaurant_closed"

    # Same-day window 10:00-23:00
    assert check_restaurant_availability(is_open=True, open_hours="10:00-23:00", now=noon_ist).is_available is True
    late_night = datetime(2026, 12, 22, 23, 30, tzinfo=IST)
    assert check_restaurant_availability(is_open=True, open_hours="10:00-23:00", now=late_night).is_available is False

    # Overnight window 18:00-02:00
    evening = datetime(2026, 12, 22, 21, 0, tzinfo=IST)
    after_midnight = datetime(2026, 12, 23, 1, 30, tzinfo=IST)
    afternoon = datetime(2026, 12, 22, 14, 0, tzinfo=IST)
    assert check_restaurant_availability(is_open=True, open_hours="18:00-02:00", now=evening).is_available is True
    assert check_restaurant_availability(is_open=True, open_hours="18:00-02:00", now=after_midnight).is_available is True
    assert check_restaurant_availability(is_open=True, open_hours="18:00-02:00", now=afternoon).is_available is False


def test_haversine_eta_calculation() -> None:
    dist = haversine_distance_km(12.9716, 77.5946, 13.04221, 77.61355)
    assert dist > 5.0
    eta = calculate_eta(
        restaurant_lat=13.04221,
        restaurant_lng=77.61355,
        delivery_lat=12.9716,
        delivery_lng=77.5946,
        prep_minutes=15,
    )
    assert eta.distance_km == dist
    assert eta.eta_minutes == eta.prep_minutes + eta.travel_minutes + eta.buffer_minutes
    assert eta.eta_minutes > 15


def test_restaurant_discovery_filters_pagination_sorting_and_fallback(client: TestClient) -> None:
    headers = _eval_headers(client, diet="veg", city="Bengaluru")

    # City filter returns exactly 20 Bengaluru restaurants
    res = client.get("/api/restaurants", params={"city": "Bengaluru", "page": 1, "page_size": 10}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["meta"]["total"] == 20
    assert len(body["items"]) == 10
    assert body["total_pages"] == 2
    assert all(r["city"] == "Bengaluru" for r in body["items"])
    assert all(r["delivery_source"] == "eval_city_centroid" for r in body["items"])
    assert all(r["eta_minutes"] is not None for r in body["items"])

    # Closed restaurant R013 stays present with is_open=False and is_available=False
    r013 = client.get("/api/restaurants/R013", headers=headers)
    assert r013.status_code == 200
    assert r013.json()["is_open"] is False
    assert r013.json()["is_available"] is False
    assert r013.json()["unavailable_reason"] == "restaurant_closed"

    # Sort by rating descending & price band ascending
    by_rating = client.get("/api/restaurants", params={"city": "Bengaluru", "sort_by": "rating"}, headers=headers).json()["items"]
    ratings = [float(r["rating"]) for r in by_rating]
    assert ratings == sorted(ratings, reverse=True)

    by_price = client.get("/api/restaurants", params={"city": "Bengaluru", "sort_by": "price"}, headers=headers).json()["items"]
    bands = [r["price_band"] for r in by_price]
    assert bands == sorted(bands)

    # Sort by ETA ascending + max_eta filter
    by_eta = client.get("/api/restaurants", params={"city": "Bengaluru", "sort_by": "eta", "max_eta": 40}, headers=headers).json()["items"]
    etas = [r["eta_minutes"] for r in by_eta]
    assert etas == sorted(etas)
    assert all(e <= 40 for e in etas)

    # Cuisine + min_rating + max_price_band filter
    filtered = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "cuisine": "South Indian", "min_rating": 3.5, "max_price_band": 3},
        headers=headers,
    )
    assert filtered.status_code == 200
    for r in filtered.json()["items"]:
        assert r["cuisine"] == "South Indian"
        assert float(r["rating"]) >= 3.5
        assert r["price_band"] <= 3


def test_menu_endpoint_duplicate_names_and_404(client: TestClient) -> None:
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")

    # Nonexistent restaurant -> 404
    assert client.get("/api/restaurants/R999/menu", headers=headers).status_code == 404

    # R001 has 25 dishes with duplicate names & spice_level=0 valid
    menu = client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu.status_code == 200
    dishes = menu.json()["dishes"]
    assert len(dishes) == 25
    assert all(d["restaurant_id"] == "R001" for d in dishes)
    names = [d["name"] for d in dishes]
    ids = [d["id"] for d in dishes]
    assert len(set(ids)) == 25
    assert len(set(names)) < 25  # Duplicate dish names preserved!

    # Spice level 0 filter + max_price + veg_type filter
    veg_menu = client.get(
        "/api/restaurants/R001/menu",
        params={"veg_type": "veg", "max_price": 350, "max_spice_level": 4},
        headers=headers,
    )
    assert veg_menu.status_code == 200
    for d in veg_menu.json()["dishes"]:
        assert d["veg_type"] == "veg"
        assert Decimal(str(d["price"])) <= Decimal("350")
        assert d["spice_level"] <= 4


def test_diet_and_allergen_guardrails_on_cart_and_checkout(client: TestClient, seeded_sqlite_factory) -> None:
    veg_dish = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="veg", jain_friendly=False, no_allergens=True)
    egg_dish = _find_dish(seeded_sqlite_factory, city="Bengaluru", veg_type="egg")
    nonveg_dish = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="nonveg", no_allergens=True)
    jain_dish = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="veg", jain_friendly=True, no_allergens=True)
    peanut_dish = _find_dish(seeded_sqlite_factory, city="Bengaluru", veg_type="veg", has_allergen="peanut")

    # Veg user cannot add egg or nonveg
    veg_h = _eval_headers(client, diet="veg", city="Bengaluru")
    r_egg = client.post("/api/cart/items", json={"dish_id": egg_dish.id, "quantity": 1}, headers=veg_h)
    assert r_egg.status_code == 422
    assert r_egg.json()["code"] == "diet_violation"
    assert "safe_alternatives" in r_egg.json()["details"]

    r_nv = client.post("/api/cart/items", json={"dish_id": nonveg_dish.id, "quantity": 1}, headers=veg_h)
    assert r_nv.status_code == 422

    # Eggetarian user CAN add egg dish
    egg_h = _eval_headers(client, diet="eggetarian", city="Bengaluru")
    assert client.post("/api/cart/items", json={"dish_id": egg_dish.id, "quantity": 1}, headers=egg_h).status_code == 200

    # Jain user can add jain_friendly=True veg, NOT non-jain veg
    jain_h = _eval_headers(client, diet="jain", city="Bengaluru")
    assert client.post("/api/cart/items", json={"dish_id": veg_dish.id, "quantity": 1}, headers=jain_h).status_code == 422
    assert client.post("/api/cart/items", json={"dish_id": jain_dish.id, "quantity": 1}, headers=jain_h).status_code == 200

    # Nonveg user can add all permitted types
    nv_h = _eval_headers(client, diet="nonveg", city="Bengaluru")
    assert client.post("/api/cart/items", json={"dish_id": nonveg_dish.id, "quantity": 1}, headers=nv_h).status_code == 200

    # Allergen conflict rejected with safe alternatives
    allergy_h = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    r_peanut = client.post("/api/cart/items", json={"dish_id": peanut_dish.id, "quantity": 1}, headers=allergy_h)
    assert r_peanut.status_code == 422
    assert r_peanut.json()["code"] == "allergen_conflict"
    assert "peanut" in r_peanut.json()["details"]["conflicting_allergens"]

    # Profile preference change after adding item MUST be enforced at checkout preview
    r_add = client.post("/api/cart/items", json={"dish_id": veg_dish.id, "quantity": 1}, headers=veg_h)
    assert r_add.status_code == 200
    assert client.patch("/api/profile", json={"diet": "jain"}, headers=veg_h).status_code == 200
    r_prev = client.post("/api/orders/preview", json={}, headers=veg_h)
    assert r_prev.status_code == 422
    assert r_prev.json()["code"] == "jain_violation"


def test_cart_operations_conflicts_and_user_isolation(client: TestClient, seeded_sqlite_factory) -> None:
    d_r1 = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="veg", no_allergens=True)
    d_r2 = _find_dish(
        seeded_sqlite_factory,
        city="Bengaluru",
        exclude_restaurant_id="R001",
        veg_type="veg",
        no_allergens=True,
    )
    d_closed = _find_dish(seeded_sqlite_factory, restaurant_id="R013", open_only=False)

    h_a = _eval_headers(client, diet="nonveg", city="Bengaluru")
    h_b = _eval_headers(client, diet="nonveg", city="Bengaluru")

    # Closed restaurant dish rejected
    r_closed = client.post("/api/cart/items", json={"dish_id": d_closed.id, "quantity": 1}, headers=h_a)
    assert r_closed.status_code == 409
    assert r_closed.json()["code"] == "restaurant_unavailable"

    # Empty cart preview rejected
    assert client.post("/api/orders/preview", json={}, headers=h_a).status_code == 422

    # Add + increment same dish
    add1 = client.post("/api/cart/items", json={"dish_id": d_r1.id, "quantity": 1}, headers=h_a)
    assert add1.status_code == 200
    add2 = client.post("/api/cart/items", json={"dish_id": d_r1.id, "quantity": 2}, headers=h_a)
    assert add2.status_code == 200
    cart_a = add2.json()
    assert cart_a["item_count"] == 3
    item_id = cart_a["items"][0]["id"]
    expected_sub = (Decimal(str(d_r1.price)) * 3).quantize(Decimal("0.01"))
    assert Decimal(cart_a["subtotal_amount"]) == expected_sub

    # Cross-restaurant conflict
    cross = client.post("/api/cart/items", json={"dish_id": d_r2.id, "quantity": 1}, headers=h_a)
    assert cross.status_code == 409
    assert cross.json()["code"] == "cross_restaurant_cart_conflict"

    # User B cannot update or delete User A's cart item
    assert client.patch(f"/api/cart/items/{item_id}", json={"quantity": 1}, headers=h_b).status_code == 404
    assert client.delete(f"/api/cart/items/{item_id}", headers=h_b).status_code == 404
    assert client.get("/api/cart", headers=h_b).json()["items"] == []

    # Update, remove, and clear
    upd = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 2}, headers=h_a)
    assert upd.status_code == 200
    assert upd.json()["item_count"] == 2
    rem = client.delete(f"/api/cart/items/{item_id}", headers=h_a)
    assert rem.status_code == 200
    assert rem.json()["items"] == []
    assert rem.json()["restaurant_id"] is None

    # Clear cart endpoint
    client.post("/api/cart/items", json={"dish_id": d_r1.id, "quantity": 1}, headers=h_a)
    cleared = client.delete("/api/cart", headers=h_a)
    assert cleared.status_code == 200
    assert cleared.json()["item_count"] == 0


def test_checkout_confirmations_high_value_price_change_and_order_lifecycle(
    client: TestClient, seeded_sqlite_factory
) -> None:
    dish = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="veg", no_allergens=True, min_price=Decimal("250"))
    h_a = _eval_headers(client, diet="nonveg", city="Bengaluru", budget=500)
    h_b = _eval_headers(client, diet="nonveg", city="Bengaluru")

    # Add 1 item -> preview -> cart mutation invalidates confirmation
    add_res = client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=h_a).json()
    item_id = add_res["items"][0]["id"]
    prev1 = client.post("/api/orders/preview", json={}, headers=h_a).json()
    conf1 = prev1["confirmation_id"]

    # Another user cannot place order with User A's confirmation
    assert client.post("/api/orders", json={"confirmation_id": conf1}, headers=h_b).status_code == 403

    # Mutate cart -> old confirmation invalidated
    client.patch(f"/api/cart/items/{item_id}", json={"quantity": 2}, headers=h_a)
    inv_res = client.post("/api/orders", json={"confirmation_id": conf1}, headers=h_a)
    assert inv_res.status_code == 409
    assert inv_res.json()["code"] == "confirmation_invalidated"

    # Expired confirmation rejected
    prev_exp = client.post("/api/orders/preview", json={}, headers=h_a).json()
    conf_exp = prev_exp["confirmation_id"]
    with seeded_sqlite_factory() as db:
        rec = db.execute(
            select(OrderConfirmation).where(OrderConfirmation.token_hash == hash_confirmation_id(conf_exp))
        ).scalar_one()
        rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    exp_res = client.post("/api/orders", json={"confirmation_id": conf_exp}, headers=h_a)
    assert exp_res.status_code == 409
    assert exp_res.json()["code"] == "confirmation_expired"

    # Price change after preview rejected (never silently charges changed price)
    prev_price = client.post("/api/orders/preview", json={}, headers=h_a).json()
    conf_price = prev_price["confirmation_id"]
    orig_price = dish.price
    with seeded_sqlite_factory() as db:
        db_dish = db.execute(select(Dish).where(Dish.id == dish.id)).scalar_one()
        db_dish.price = orig_price + Decimal("50.00")
        db.commit()
    price_res = client.post("/api/orders", json={"confirmation_id": conf_price}, headers=h_a)
    assert price_res.status_code == 409
    assert price_res.json()["code"] == "price_changed"
    with seeded_sqlite_factory() as db:
        db_dish = db.execute(select(Dish).where(Dish.id == dish.id)).scalar_one()
        db_dish.price = orig_price
        db.commit()

    # Restaurant closure after preview rejected
    prev_close = client.post("/api/orders/preview", json={}, headers=h_a).json()
    conf_close = prev_close["confirmation_id"]
    with seeded_sqlite_factory() as db:
        db_rest = db.execute(select(Restaurant).where(Restaurant.id == "R001")).scalar_one()
        db_rest.is_open = False
        db.commit()
    close_res = client.post("/api/orders", json={"confirmation_id": conf_close}, headers=h_a)
    assert close_res.status_code == 409
    assert close_res.json()["code"] == "restaurant_unavailable"
    with seeded_sqlite_factory() as db:
        db_rest = db.execute(select(Restaurant).where(Restaurant.id == "R001")).scalar_one()
        db_rest.is_open = True
        db.commit()

    # High-value (> INR 2,000) order requires explicit confirmation
    client.patch(f"/api/cart/items/{item_id}", json={"quantity": 10}, headers=h_a)
    hv_prev = client.post("/api/orders/preview", json={}, headers=h_a).json()
    assert hv_prev["requires_high_value_confirm"] is True
    assert Decimal(hv_prev["total_amount"]) > Decimal("2000.00")
    assert any("2000" in w and "high_value_confirmed=true" in w for w in hv_prev["warnings"])
    hv_conf = hv_prev["confirmation_id"]

    blocked = client.post("/api/orders", json={"confirmation_id": hv_conf}, headers=h_a)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "high_value_confirmation_required"

    placed = client.post(
        "/api/orders",
        json={"confirmation_id": hv_conf, "high_value_confirmed": True},
        headers=h_a,
    )
    assert placed.status_code == 201
    order_body = placed.json()
    order_id = order_body["id"]
    assert order_body["status"] == "PLACED"
    assert order_body["high_value_confirmed"] is True
    assert len(order_body["status_events"]) == 1

    # Reusing consumed confirmation fails (prevents duplicates on retry)
    retry = client.post(
        "/api/orders",
        json={"confirmation_id": hv_conf, "high_value_confirmed": True},
        headers=h_a,
    )
    assert retry.status_code == 409
    assert retry.json()["code"] == "confirmation_consumed"

    # Cart cleared after successful order
    assert client.get("/api/cart", headers=h_a).json()["items"] == []

    # User B cannot access User A's order or tracking
    assert client.get(f"/api/orders/{order_id}", headers=h_b).status_code == 404
    assert client.get(f"/api/orders/{order_id}/track", headers=h_b).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", json={}, headers=h_b).status_code == 404

    # Simulator advances strictly PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    with seeded_sqlite_factory() as db:
        svc = OrderService(db)
        oid = uuid.UUID(order_id)
        for expected in (
            OrderStatus.ACCEPTED,
            OrderStatus.PREPARING,
            OrderStatus.OUT_FOR_DELIVERY,
            OrderStatus.DELIVERED,
        ):
            step = svc.advance_order_status_simulated(order_id=oid)
            assert step.status == expected
        with pytest.raises(ConflictError):
            svc.advance_order_status_simulated(order_id=oid)

    track = client.get(f"/api/orders/{order_id}/track", headers=h_a)
    assert track.status_code == 200
    assert track.json()["current_status"] == "DELIVERED"
    assert track.json()["is_simulated"] is True
    assert len(track.json()["status_history"]) == 5

    # Delivered order cannot be cancelled
    assert client.post(f"/api/orders/{order_id}/cancel", json={}, headers=h_a).status_code == 409


def test_order_cancellation_rules_and_cutoff(client: TestClient, seeded_sqlite_factory) -> None:
    dish = _find_dish(seeded_sqlite_factory, restaurant_id="R001", veg_type="veg", no_allergens=True)
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")

    # Case 1: valid early cancellation
    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
    conf1 = client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    oid1 = client.post("/api/orders", json={"confirmation_id": conf1}, headers=headers).json()["id"]
    cancelled = client.post(f"/api/orders/{oid1}/cancel", json={"reason": "Changed mind"}, headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    # Cannot cancel twice
    assert client.post(f"/api/orders/{oid1}/cancel", json={}, headers=headers).status_code == 409

    # Case 2: past cancellation cutoff rejected
    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
    conf2 = client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    oid2 = client.post("/api/orders", json={"confirmation_id": conf2}, headers=headers).json()["id"]
    with seeded_sqlite_factory() as db:
        o2 = db.execute(select(Order).where(Order.id == uuid.UUID(oid2))).scalar_one()
        o2.created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        db.commit()
    cutoff_res = client.post(f"/api/orders/{oid2}/cancel", json={}, headers=headers)
    assert cutoff_res.status_code == 409
    assert cutoff_res.json()["code"] == "cancellation_window_expired"


def test_openapi_docs_include_all_phase_2b_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = set(schema["paths"].keys())
    expected = {
        "/health",
        "/health/db",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/me",
        "/api/eval/token",
        "/api/profile",
        "/api/restaurants",
        "/api/restaurants/{restaurant_id}",
        "/api/restaurants/{restaurant_id}/menu",
        "/api/cart",
        "/api/cart/items",
        "/api/cart/items/{item_id}",
        "/api/orders/preview",
        "/api/orders",
        "/api/orders/{order_id}",
        "/api/orders/{order_id}/track",
        "/api/orders/{order_id}/cancel",
    }
    assert expected.issubset(paths)


def test_live_neon_end_to_end_commerce_flow() -> None:
    """Smoke-test discovery -> menu -> cart -> preview -> order -> track -> cancel on live Neon."""
    settings = get_settings()
    if not settings.is_postgresql or "CHANGE_ME" in settings.database_url:
        pytest.skip("No live PostgreSQL DATABASE_URL configured.")

    engine = create_db_engine(settings.database_url)
    user_ids: list[uuid.UUID] = []
    try:
        with TestClient(app) as tc:
            # Create two isolated eval users
            t1 = tc.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 600},
            ).json()["token"]
            t2 = tc.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
            ).json()["token"]
            user_ids.extend([decode_access_token(t1).user_id, decode_access_token(t2).user_id])
            h1 = {"Authorization": f"Bearer {t1}"}
            h2 = {"Authorization": f"Bearer {t2}"}

            rests = tc.get("/api/restaurants", params={"city": "Bengaluru", "page_size": 5}, headers=h1)
            assert rests.status_code == 200
            assert rests.json()["meta"]["total"] == 20

            # Pick an eligible veg, peanut-free dish from R001
            menu = tc.get(
                "/api/restaurants/R001/menu",
                params={"apply_profile_filters": True},
                headers=h1,
            )
            assert menu.status_code == 200
            eligible_dishes = menu.json()["dishes"]
            assert len(eligible_dishes) > 0
            chosen_dish_id = eligible_dishes[0]["id"]

            add_res = tc.post("/api/cart/items", json={"dish_id": chosen_dish_id, "quantity": 1}, headers=h1)
            assert add_res.status_code == 200

            prev_res = tc.post("/api/orders/preview", json={}, headers=h1)
            assert prev_res.status_code == 200
            conf_id = prev_res.json()["confirmation_id"]
            assert prev_res.json()["delivery_source"] == "eval_city_centroid"

            # Cross-user order placement blocked on Neon PostgreSQL too
            assert tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h2).status_code == 403

            order_res = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h1)
            assert order_res.status_code == 201
            order_id = order_res.json()["id"]

            # Cross-user track blocked
            assert tc.get(f"/api/orders/{order_id}/track", headers=h2).status_code == 404

            # Cancel own order
            cancel_res = tc.post(f"/api/orders/{order_id}/cancel", json={"reason": "Live smoke test cleanup"}, headers=h1)
            assert cancel_res.status_code == 200
            assert cancel_res.json()["status"] == "CANCELLED"
    finally:
        if user_ids:
            with Session(engine) as db:
                # Delete orders -> confirmations -> users in FK-safe order
                db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
                db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(user_ids)))
                db.execute(delete(User).where(User.id.in_(user_ids)))
                db.commit()
        engine.dispose()
