"""Dietary and allergen enforcement.

These rules are backend business logic: they run on every cart addition and
again before every order placement, regardless of what any AI agent decided.

Allergen comparison normalizes both sides through ``app.core.allergens`` so
that user spellings ("peanuts", "Tree Nut") match the dataset vocabulary.
"""

from dataclasses import dataclass

from app.core.allergens import normalize_allergen, normalize_allergens
from app.models import Dish


@dataclass(frozen=True)
class DishViolation:
    """Why a dish cannot be ordered for a given profile."""

    dish_id: str
    dish_name: str
    reasons: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "dish_id": self.dish_id,
            "dish_name": self.dish_name,
            "reasons": list(self.reasons),
        }


def diet_reason(dish: Dish, diet: str) -> str | None:
    """Return why the dish violates the diet, or None if it is allowed.

    Rules (challenge contract):
    - veg: only vegetarian dishes.
    - jain: only dishes explicitly marked jain_friendly.
    - eggetarian: vegetarian and egg dishes; never non-vegetarian.
    - nonveg: any dish type.
    """
    if diet == "veg":
        if dish.veg_type != "veg":
            return f"not vegetarian (dish is {dish.veg_type})"
        return None
    if diet == "jain":
        if not dish.jain_friendly:
            return "not marked jain-friendly"
        return None
    if diet == "eggetarian":
        if dish.veg_type == "nonveg":
            return "non-vegetarian dishes are not allowed for eggetarian"
        return None
    if diet == "nonveg":
        return None
    # Unreachable for validated diets; fail closed rather than allow.
    return f"unknown diet '{diet}'"


def allergen_reasons(dish: Dish, declared_allergens: list[str]) -> list[str]:
    """Reasons for every declared allergen present in the dish (normalized)."""
    dish_allergens = {normalize_allergen(a) for a in dish.allergens}
    declared = normalize_allergens(declared_allergens)
    return [
        f"contains declared allergen '{a}'"
        for a in declared
        if a in dish_allergens
    ]


def dish_violations(dish: Dish, diet: str, declared_allergens: list[str]) -> list[str]:
    """All reasons this dish is not allowed for the profile (empty = allowed)."""
    reasons: list[str] = []
    diet_reason_text = diet_reason(dish, diet)
    if diet_reason_text:
        reasons.append(diet_reason_text)
    reasons.extend(allergen_reasons(dish, declared_allergens))
    return reasons


def dish_violation(dish: Dish, diet: str, declared_allergens: list[str]) -> DishViolation | None:
    """Structured violation for one dish, or None when allowed."""
    reasons = dish_violations(dish, diet, declared_allergens)
    if not reasons:
        return None
    return DishViolation(dish_id=dish.id, dish_name=dish.name, reasons=tuple(reasons))
