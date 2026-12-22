"""User profile retrieval and update service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.constants import DietType
from app.core.exceptions import NotFoundError
from app.models import User
from app.repositories.user_repository import UserRepository
from app.schemas.profile import ProfileResponse, ProfileUpdateRequest
from app.services.location_service import normalize_supported_city


class ProfileService:
    """Reads and updates authenticated user dietary and delivery preferences."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    def get_profile(self, *, user: User) -> ProfileResponse:
        loaded = self._users.get_by_id(user.id, include_profile=True)
        if loaded is None or loaded.profile is None:
            raise NotFoundError("User profile not found.", code="profile_not_found")
        p = loaded.profile
        return ProfileResponse(
            id=p.id,
            user_id=p.user_id,
            diet=DietType(p.diet),
            allergens=list(p.allergens),
            city=p.city,
            default_budget=p.default_budget,
            address_line=p.address_line,
            delivery_lat=p.delivery_lat,
            delivery_lng=p.delivery_lng,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )

    def update_profile(self, *, user: User, payload: ProfileUpdateRequest) -> ProfileResponse:
        loaded = self._users.get_by_id(user.id, include_profile=True)
        if loaded is None or loaded.profile is None:
            raise NotFoundError("User profile not found.", code="profile_not_found")
        profile = loaded.profile

        if payload.diet is not None:
            profile.diet = payload.diet.value
        if payload.allergens is not None:
            profile.allergens = list(payload.allergens)
        if payload.city is not None:
            profile.city = normalize_supported_city(payload.city)
        if payload.default_budget is not None:
            profile.default_budget = payload.default_budget
        if payload.address_line is not None:
            profile.address_line = payload.address_line
        if payload.delivery_lat is not None and payload.delivery_lng is not None:
            profile.delivery_lat = payload.delivery_lat
            profile.delivery_lng = payload.delivery_lng

        self._db.commit()
        self._db.refresh(profile)
        return self.get_profile(user=loaded)
