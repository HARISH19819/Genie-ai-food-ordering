"""Reusable diet and allergen eligibility guardrails.

Enforced strictly in the backend across menu discovery, cart additions,
order preview, and final order placement. The AI model is never the sole
enforcement boundary for dietary or allergen safety.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.constants import DIET_ALLOWED_VEG_TYPES, DietType, VegType
from app.models import Dish
from app.schemas.common import normalize_allergens


@dataclass(frozen=True)
class EligibilityResult:
    """Outcome of checking a single dish against a user's dietary profile."""

    eligible: bool
    reason_code: str | None = None
    message: str | None = None
    conflicting_allergens: tuple[str, ...] = ()


def check_dish_eligibility(
    *,
    dish_veg_type: str,
    dish_jain_friendly: bool,
    dish_allergens: list[str] | None,
    user_diet: str,
    user_allergens: list[str] | None,
    dish_name: str = "Dish",
) -> EligibilityResult:
    """Evaluate whether a dish satisfies the user's diet and allergen rules."""
    try:
        diet = DietType(user_diet)
    except ValueError:
        return EligibilityResult(
            eligible=False,
            reason_code="invalid_user_diet",
            message=f"Unsupported diet preference '{user_diet}'.",
        )

    try:
        veg_type = VegType(dish_veg_type)
    except ValueError:
        return EligibilityResult(
            eligible=False,
            reason_code="invalid_dish_veg_type",
            message=f"{dish_name} has an unrecognized dietary classification.",
        )

    allowed_veg_types = DIET_ALLOWED_VEG_TYPES[diet]
    if veg_type not in allowed_veg_types:
        return EligibilityResult(
            eligible=False,
            reason_code="diet_violation",
            message=(
                f"{dish_name} is classified as '{veg_type.value}' and violates "
                f"your '{diet.value}' dietary preference."
            ),
        )

    if diet == DietType.JAIN and not dish_jain_friendly:
        return EligibilityResult(
            eligible=False,
            reason_code="jain_violation",
            message=f"{dish_name} is not marked Jain-friendly.",
        )

    norm_user_allergens = set(normalize_allergens(user_allergens))
    norm_dish_allergens = set(normalize_allergens(dish_allergens))
    conflicts = tuple(sorted(norm_user_allergens & norm_dish_allergens))
    if conflicts:
        joined = ", ".join(conflicts)
        return EligibilityResult(
            eligible=False,
            reason_code="allergen_conflict",
            message=(
                f"{dish_name} contains prohibited allergen(s): {joined}."
            ),
            conflicting_allergens=conflicts,
        )

    return EligibilityResult(eligible=True)


def check_dish_model_eligibility(
    dish: Dish,
    *,
    user_diet: str,
    user_allergens: list[str] | None,
) -> EligibilityResult:
    """Convenience wrapper evaluating an ORM ``Dish`` instance."""
    return check_dish_eligibility(
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        dish_allergens=dish.allergens,
        user_diet=user_diet,
        user_allergens=user_allergens,
        dish_name=dish.name,
    )


def find_safe_alternatives(
    candidates: list[Dish],
    *,
    exclude_dish_id: str,
    user_diet: str,
    user_allergens: list[str] | None,
    limit: int = 3,
) -> list[dict[str, object]]:
    """Return top-rated safe alternative dishes from the same restaurant."""
    safe: list[Dish] = []
    for candidate in candidates:
        if candidate.id == exclude_dish_id:
            continue
        res = check_dish_model_eligibility(
            candidate,
            user_diet=user_diet,
            user_allergens=user_allergens,
        )
        if res.eligible:
            safe.append(candidate)

    safe.sort(key=lambda d: (-float(d.rating), float(d.price), d.id))
    return [
        {
            "dish_id": d.id,
            "name": d.name,
            "veg_type": d.veg_type,
            "jain_friendly": d.jain_friendly,
            "price": str(d.price),
            "rating": str(d.rating),
        }
        for d in safe[:limit]
    ]
