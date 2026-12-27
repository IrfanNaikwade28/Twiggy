"""Dataset seeding service.

Seeds ``restaurants`` and ``dishes`` from the challenge dataset.

Important: the JSON files are the primary source. The CSV files contain the
same records and are intentionally never read, so a record can never be
loaded twice. Seeding is idempotent: existing rows are updated in place and
new rows are inserted, so re-running never creates duplicates.
"""

import json
import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Restaurant

logger = logging.getLogger(__name__)

RESTAURANTS_FILE = "restaurants.json"
DISHES_FILE = "dishes.json"

# Dataset contract from resource/README.md.
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000
DISHES_PER_RESTAURANT = 25

RESTAURANT_ID_PATTERN = re.compile(r"^R\d{3}$")
DISH_ID_PATTERN = re.compile(r"^D\d{4}$")

REQUIRED_RESTAURANT_FIELDS = {
    "id",
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
}
REQUIRED_DISH_FIELDS = {
    "id",
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
}

MAX_REPORTED_ERRORS = 20


class SeedError(Exception):
    """Raised when the dataset is missing, malformed or inconsistent."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        shown = errors[:MAX_REPORTED_ERRORS]
        extra = len(errors) - len(shown)
        message = "dataset validation failed:\n" + "\n".join(
            f"  - {e}" for e in shown
        )
        if extra > 0:
            message += f"\n  ... and {extra} more error(s)"
        super().__init__(message)


@dataclass(frozen=True)
class SeedResult:
    """Counts produced by a seeding run."""

    restaurants_inserted: int = 0
    restaurants_updated: int = 0
    dishes_inserted: int = 0
    dishes_updated: int = 0

    @property
    def total_inserted(self) -> int:
        return self.restaurants_inserted + self.dishes_inserted

    @property
    def total_updated(self) -> int:
        return self.restaurants_updated + self.dishes_updated

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def load_dataset(resource_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load restaurants and dishes from JSON files only.

    Raises:
        SeedError: if a file is missing or is not a JSON array.
    """
    errors: list[str] = []
    datasets: list[list[dict[str, Any]]] = []

    for filename in (RESTAURANTS_FILE, DISHES_FILE):
        path = resource_dir / filename
        if not path.is_file():
            errors.append(f"missing dataset file: {path}")
            datasets.append([])
            continue
        try:
            with path.open(encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"cannot read {path}: {exc}")
            datasets.append([])
            continue
        if not isinstance(data, list):
            errors.append(f"{path} must contain a JSON array")
            datasets.append([])
            continue
        datasets.append(data)

    if errors:
        raise SeedError(errors)
    return datasets[0], datasets[1]


def validate_dataset(
    restaurants: list[dict[str, Any]], dishes: list[dict[str, Any]]
) -> None:
    """Validate structure, IDs and referential integrity of the dataset.

    Raises:
        SeedError: with every problem found (up to a report limit).
    """
    errors: list[str] = []

    # --- record counts -----------------------------------------------------
    if len(restaurants) != EXPECTED_RESTAURANTS:
        errors.append(
            f"expected {EXPECTED_RESTAURANTS} restaurants, found {len(restaurants)}"
        )
    if len(dishes) != EXPECTED_DISHES:
        errors.append(f"expected {EXPECTED_DISHES} dishes, found {len(dishes)}")

    # --- restaurants -------------------------------------------------------
    seen_restaurant_ids: set[str] = set()
    for i, r in enumerate(restaurants):
        where = f"restaurants[{i}]"
        missing = REQUIRED_RESTAURANT_FIELDS - r.keys()
        if missing:
            errors.append(f"{where} ({r.get('id', '?')}): missing fields {sorted(missing)}")
            continue
        rid = r["id"]
        if not isinstance(rid, str) or not RESTAURANT_ID_PATTERN.match(rid):
            errors.append(f"{where}: invalid restaurant id {rid!r}")
        elif rid in seen_restaurant_ids:
            errors.append(f"{where}: duplicate restaurant id {rid}")
        else:
            seen_restaurant_ids.add(rid)
        if not isinstance(r["lat"], (int, float)) or not -90 <= r["lat"] <= 90:
            errors.append(f"{where} ({rid}): invalid lat {r['lat']!r}")
        if not isinstance(r["lng"], (int, float)) or not -180 <= r["lng"] <= 180:
            errors.append(f"{where} ({rid}): invalid lng {r['lng']!r}")
        if not isinstance(r["rating"], (int, float)):
            errors.append(f"{where} ({rid}): invalid rating {r['rating']!r}")
        if not isinstance(r["is_open"], bool):
            errors.append(f"{where} ({rid}): is_open must be a boolean")
        if not isinstance(r["price_band"], int) or not 1 <= r["price_band"] <= 4:
            errors.append(f"{where} ({rid}): invalid price_band {r['price_band']!r}")

    # --- dishes ------------------------------------------------------------
    seen_dish_ids: set[str] = set()
    dishes_per_restaurant: dict[str, int] = {}
    for i, d in enumerate(dishes):
        where = f"dishes[{i}]"
        missing = REQUIRED_DISH_FIELDS - d.keys()
        if missing:
            errors.append(f"{where} ({d.get('id', '?')}): missing fields {sorted(missing)}")
            continue
        did = d["id"]
        if not isinstance(did, str) or not DISH_ID_PATTERN.match(did):
            errors.append(f"{where}: invalid dish id {did!r}")
        elif did in seen_dish_ids:
            errors.append(f"{where}: duplicate dish id {did}")
        else:
            seen_dish_ids.add(did)

        rid = d["restaurant_id"]
        if rid not in seen_restaurant_ids:
            errors.append(f"{where} ({did}): unknown restaurant_id {rid!r}")
        else:
            dishes_per_restaurant[rid] = dishes_per_restaurant.get(rid, 0) + 1

        if d["veg_type"] not in ("veg", "egg", "nonveg"):
            errors.append(f"{where} ({did}): invalid veg_type {d['veg_type']!r}")
        if not isinstance(d["jain_friendly"], bool):
            errors.append(f"{where} ({did}): jain_friendly must be a boolean")
        if not isinstance(d["spice_level"], int) or not 0 <= d["spice_level"] <= 5:
            errors.append(f"{where} ({did}): invalid spice_level {d['spice_level']!r}")
        if not isinstance(d["allergens"], list) or not all(
            isinstance(a, str) for a in d["allergens"]
        ):
            errors.append(f"{where} ({did}): allergens must be a list of strings")
        if not isinstance(d["price"], (int, float)) or d["price"] < 0:
            errors.append(f"{where} ({did}): invalid price {d['price']!r}")
        if not isinstance(d["prep_minutes"], int) or d["prep_minutes"] <= 0:
            errors.append(f"{where} ({did}): invalid prep_minutes {d['prep_minutes']!r}")
        if not isinstance(d["rating"], (int, float)):
            errors.append(f"{where} ({did}): invalid rating {d['rating']!r}")

    # --- per-restaurant dish counts ---------------------------------------
    for rid in seen_restaurant_ids:
        count = dishes_per_restaurant.get(rid, 0)
        if count != DISHES_PER_RESTAURANT:
            errors.append(
                f"restaurant {rid}: expected {DISHES_PER_RESTAURANT} dishes, found {count}"
            )

    if errors:
        raise SeedError(errors)


def seed_reference_data(
    session: Session, resource_dir: Path
) -> SeedResult:
    """Insert or update restaurants and dishes. Idempotent.

    The caller owns the transaction: this function flushes but does not
    commit, so a validation failure leaves the database untouched.

    Raises:
        SeedError: if the dataset fails validation (nothing is written).
    """
    restaurants, dishes = load_dataset(resource_dir)
    validate_dataset(restaurants, dishes)

    existing_restaurants = {
        r.id: r for r in session.scalars(select(Restaurant)).all()
    }
    existing_dishes = {d.id: d for d in session.scalars(select(Dish)).all()}

    restaurants_inserted = restaurants_updated = 0
    dishes_inserted = dishes_updated = 0

    for record in restaurants:
        rid = record["id"]
        row = existing_restaurants.get(rid)
        if row is None:
            session.add(Restaurant(**record))
            restaurants_inserted += 1
        else:
            for key, value in record.items():
                setattr(row, key, value)
            restaurants_updated += 1

    for record in dishes:
        did = record["id"]
        row = existing_dishes.get(did)
        if row is None:
            session.add(Dish(**record))
            dishes_inserted += 1
        else:
            for key, value in record.items():
                setattr(row, key, value)
            dishes_updated += 1

    session.flush()

    result = SeedResult(
        restaurants_inserted=restaurants_inserted,
        restaurants_updated=restaurants_updated,
        dishes_inserted=dishes_inserted,
        dishes_updated=dishes_updated,
    )
    logger.info("Seeding finished: %s", result.to_dict())
    return result
