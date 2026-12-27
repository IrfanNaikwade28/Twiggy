"""Allergen vocabulary normalization.

The dataset (resource/dishes.json) uses a fixed allergen vocabulary:
dairy, egg, gluten, peanut, shellfish, soy, tree_nut.

Users write allergens naturally ("peanuts", "Tree Nut"), so declared allergens
are normalized to the dataset vocabulary whenever a match exists. This keeps
the allergen guardrail reliable: a declared allergen must block dishes no
matter how the user spelled it.

Allergens with no dataset match (e.g. "mustard") are kept as written
(lowercased, trimmed) so they are still stored and respected.
"""

DATASET_ALLERGENS = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)


def normalize_allergen(value: str) -> str:
    """Normalize one allergen string to the dataset vocabulary.

    Raises:
        ValueError: if the value is empty after trimming.
    """
    cleaned = " ".join(value.strip().lower().split())
    if not cleaned:
        raise ValueError("allergens must be non-empty strings")

    candidates = (cleaned, cleaned.replace(" ", "_"))
    for candidate in candidates:
        if candidate in DATASET_ALLERGENS:
            return candidate
        # Simple plural: "peanuts" -> "peanut", "eggs" -> "egg".
        if candidate.endswith("s") and candidate[:-1] in DATASET_ALLERGENS:
            return candidate[:-1]
    return cleaned


def normalize_allergens(values: list[str]) -> list[str]:
    """Normalize a list of allergens, dropping duplicates (order kept)."""
    return list(dict.fromkeys(normalize_allergen(v) for v in values))
