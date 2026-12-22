"""Phase 2A tests: security, auth, eval token, fallback location, and seeding.

Uses real PostgreSQL integration checks against the configured Neon database
(wrapping writes in a rolled-back transaction or deleting created test users
after assertions) so no test data lingers in the shared database.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.constants import (
    EVAL_CITY_CENTROID_COORDS,
    SUPPORTED_CITIES,
    DeliveryLocationSource,
    DietType,
)
from app.core.database import Base, check_database_connection, create_db_engine, get_db
from app.core.exceptions import AuthenticationError, DomainValidationError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.main import app
from app.models import Cart, Dish, Restaurant, User, UserProfile
from app.services.location_service import (
    get_eval_city_centroid,
    resolve_user_delivery_location,
)
from scripts.seed_database import seed_session

TEST_JWT_SECRET = "test-secret-key-for-phase-2a-automated-tests-123456"


@pytest.fixture
def patched_jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure JWT signing tests work deterministically with a test secret."""
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)


@pytest.fixture
def sqlite_session_factory():
    """Isolated in-memory SQLite engine with foreign keys enabled."""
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
    yield factory
    engine.dispose()


@pytest.fixture
def api_client(sqlite_session_factory, patched_jwt_settings):
    """FastAPI TestClient wired to an isolated database session."""

    def override_get_db():
        db = sqlite_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_password_hashing_uses_argon2_and_verifies() -> None:
    plain = "StrongPass123"
    hashed = hash_password(plain)
    assert hashed.startswith("$argon2id$")
    assert plain not in hashed
    assert verify_password(plain, hashed) is True
    assert verify_password("WrongPass123", hashed) is False


def test_password_strength_rejects_weak_passwords() -> None:
    with pytest.raises(DomainValidationError):
        validate_password_strength("short1")
    with pytest.raises(DomainValidationError):
        validate_password_strength("onlyletters")
    with pytest.raises(DomainValidationError):
        validate_password_strength("12345678")
    validate_password_strength("ValidPass99")


def test_jwt_roundtrip_and_expired_token_rejection(patched_jwt_settings) -> None:
    uid = uuid.uuid4()
    token, expires_in = create_access_token(user_id=uid, is_eval_user=False)
    assert expires_in > 0

    claims = decode_access_token(token)
    assert claims.user_id == uid
    assert claims.is_eval_user is False

    # Build an explicitly expired token using the same signing secret
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expired_token = jwt.encode(
        {
            "sub": str(uid),
            "is_eval": False,
            "typ": "access",
            "iat": int((now - timedelta(minutes=20)).timestamp()),
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        TEST_JWT_SECRET,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthenticationError) as exc_info:
        decode_access_token(expired_token)
    assert exc_info.value.code == "token_expired"


def test_signup_login_me_and_duplicate_email(api_client: TestClient, sqlite_session_factory) -> None:
    signup_payload = {
        "email": "Riya.Sharma@Example.com",
        "password": "Password123",
        "full_name": "Riya Sharma",
        "city": "Bengaluru",
        "address_line": "MG Road, Bengaluru",
        "diet": "veg",
        "allergens": ["Peanut", "dairy"],
        "default_budget": 600,
    }
    resp = api_client.post("/api/auth/signup", json=signup_payload)
    assert resp.status_code == 201
    data = resp.json()
    assert set(data.keys()) == {"access_token", "token_type", "expires_in"}
    assert "password" not in data

    # Duplicate email (case-insensitive) must return 409
    dup = api_client.post("/api/auth/signup", json=signup_payload)
    assert dup.status_code == 409

    # Valid login succeeds
    login_ok = api_client.post(
        "/api/auth/login",
        json={"email": "riya.sharma@example.com", "password": "Password123"},
    )
    assert login_ok.status_code == 200
    token = login_ok.json()["access_token"]

    # Invalid password and unknown email fail with 401
    assert (
        api_client.post(
            "/api/auth/login",
            json={"email": "riya.sharma@example.com", "password": "WrongPassword1"},
        ).status_code
        == 401
    )
    assert (
        api_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "Password123"},
        ).status_code
        == 401
    )

    # /api/auth/me works with valid token and never returns password
    me = api_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    me_body = me.json()
    assert me_body["email"] == "riya.sharma@example.com"
    assert me_body["full_name"] == "Riya Sharma"
    assert me_body["is_eval_user"] is False
    assert "password" not in me_body
    assert "password_hash" not in me_body

    # Missing/invalid bearer token rejected
    assert api_client.get("/api/auth/me").status_code == 401
    assert (
        api_client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code
        == 401
    )

    # Confirm profile & cart persisted cleanly
    with sqlite_session_factory() as db:
        user = db.execute(select(User).where(User.email == "riya.sharma@example.com")).scalar_one()
        profile = db.execute(select(UserProfile).where(UserProfile.user_id == user.id)).scalar_one()
        cart = db.execute(select(Cart).where(Cart.user_id == user.id)).scalar_one()
        assert profile.allergens == ["dairy", "peanut"]
        assert profile.default_budget == Decimal("600.00")
        assert profile.address_line == "MG Road, Bengaluru"
        assert cart.version == 1


def test_eval_token_exact_contract_diets_cities_and_isolation(
    api_client: TestClient, sqlite_session_factory
) -> None:
    # Exact documented payload without address
    resp = api_client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert list(body.keys()) == ["token"]
    token_1 = body["token"]

    # Second call must create a fresh isolated user
    resp_2 = api_client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["dairy"], "city": "Mumbai", "budget": 350},
    )
    assert resp_2.status_code == 200
    token_2 = resp_2.json()["token"]

    me_1 = api_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_1}"}).json()
    me_2 = api_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_2}"}).json()
    assert me_1["id"] != me_2["id"]
    assert me_1["is_eval_user"] is True
    assert me_2["is_eval_user"] is True
    assert me_1["email"] is None

    # All four diet types supported
    for diet in (d.value for d in DietType):
        r = api_client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": [], "city": "Delhi"},
        )
        assert r.status_code == 200

    # All six cities supported
    for city in SUPPORTED_CITIES:
        r = api_client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": city, "budget": 400},
        )
        assert r.status_code == 200

    # Unsupported city rejected
    assert (
        api_client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Atlantis"},
        ).status_code
        == 422
    )

    # Extra address field rejected by strict contract
    assert (
        api_client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Pune", "address": "123 St"},
        ).status_code
        == 422
    )

    # Verify persistence of profile with no address
    with sqlite_session_factory() as db:
        u1 = db.execute(select(UserProfile).where(UserProfile.user_id == uuid.UUID(me_1["id"]))).scalar_one()
        assert u1.diet == "veg"
        assert u1.allergens == ["peanut"]
        assert u1.city == "Bengaluru"
        assert u1.default_budget == Decimal("500.00")
        assert u1.address_line is None
        assert u1.delivery_lat is None
        assert u1.delivery_lng is None


def test_eval_city_centroid_fallback_kept_separate_from_user_address() -> None:
    for city, (lat, lng) in EVAL_CITY_CENTROID_COORDS.items():
        loc = get_eval_city_centroid(city)
        assert loc.source == DeliveryLocationSource.EVAL_CITY_CENTROID
        assert loc.lat == Decimal(f"{lat:.6f}")
        assert loc.lng == Decimal(f"{lng:.6f}")

    # Real user coords take precedence and remain tagged USER_ADDRESS
    real_loc = resolve_user_delivery_location(
        city="Bengaluru",
        delivery_lat=Decimal("12.971600"),
        delivery_lng=Decimal("77.594600"),
    )
    assert real_loc.source == DeliveryLocationSource.USER_ADDRESS
    assert real_loc.lat == Decimal("12.971600")

    # Missing coords fall back deterministically to centroid
    fallback_loc = resolve_user_delivery_location(
        city="Bengaluru",
        delivery_lat=None,
        delivery_lng=None,
    )
    assert fallback_loc.source == DeliveryLocationSource.EVAL_CITY_CENTROID
    assert fallback_loc.lat == Decimal("12.968010")


def test_seed_script_is_idempotent(sqlite_session_factory) -> None:
    with sqlite_session_factory() as db:
        first = seed_session(db)
        assert first.imported_restaurants == 120
        assert first.skipped_restaurants == 0
        assert first.invalid_restaurants == 0
        assert first.imported_dishes == 3000
        assert first.skipped_dishes == 0
        assert first.invalid_dishes == 0
        assert first.orphan_dish_fks == 0
        assert first.db_restaurant_count == 120
        assert first.db_dish_count == 3000

        second = seed_session(db)
        assert second.imported_restaurants == 0
        assert second.skipped_restaurants == 120
        assert second.imported_dishes == 0
        assert second.skipped_dishes == 3000
        assert second.db_restaurant_count == 120
        assert second.db_dish_count == 3000


def test_neon_postgresql_live_connection_seeded_data_and_eval_flow() -> None:
    """Real integration check against configured Neon PostgreSQL database.

    Cleans up the ephemeral evaluation user created during the test so the
    database remains tidy after execution.
    """
    settings = get_settings()
    if not settings.is_postgresql or "CHANGE_ME" in settings.database_url:
        pytest.skip("No live PostgreSQL DATABASE_URL configured.")

    engine = create_db_engine(settings.database_url)
    created_user_id: uuid.UUID | None = None
    try:
        health = check_database_connection(engine)
        assert health["status"] == "ok"
        assert health["dialect"] == "postgresql"
        assert health["sslmode"] == "require"

        with Session(engine) as db:
            # Verify canonical seeded dataset in Neon
            assert db.execute(select(func.count()).select_from(Restaurant)).scalar_one() == 120
            assert db.execute(select(func.count()).select_from(Dish)).scalar_one() == 3000
            assert (
                db.execute(
                    select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
                ).scalar_one()
                == 9
            )
            assert (
                db.execute(
                    select(func.count()).select_from(Dish).where(Dish.spice_level == 0)
                ).scalar_one()
                == 430
            )
            # Confirm SELECT 1 works inside session
            assert db.execute(text("SELECT 1")).scalar_one() == 1

        # Exercise real POST /api/eval/token and GET /api/auth/me against Neon
        with TestClient(app) as client:
            resp = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
            assert resp.status_code == 200
            token = resp.json()["token"]
            claims = decode_access_token(token)
            created_user_id = claims.user_id

            me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
            assert me.status_code == 200
            assert me.json()["id"] == str(created_user_id)
            assert me.json()["is_eval_user"] is True

            health_db = client.get("/health/db")
            assert health_db.status_code == 200
            assert health_db.json()["status"] == "ok"
    finally:
        if created_user_id is not None:
            with Session(engine) as db:
                db.execute(delete(User).where(User.id == created_user_id))
                db.commit()
        engine.dispose()
