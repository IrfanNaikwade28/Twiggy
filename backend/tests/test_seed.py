"""Tests for dataset validation and seeding."""

import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import Dish, Restaurant
from app.core.config import settings
from app.services.seed import (
    DISHES_FILE,
    EXPECTED_DISHES,
    EXPECTED_RESTAURANTS,
    RESTAURANTS_FILE,
    SeedError,
    load_dataset,
    seed_reference_data,
    validate_dataset,
)

RESOURCE_DIR = settings.resource_dir


def _counts(session) -> tuple[int, int]:
    restaurants = session.scalar(select(func.count(Restaurant.id)))
    dishes = session.scalar(select(func.count(Dish.id)))
    return restaurants, dishes


def test_dataset_loads_json_only(tmp_path: Path):
    """The loader must work with JSON files alone (CSVs are never read)."""
    shutil.copy(RESOURCE_DIR / RESTAURANTS_FILE, tmp_path / RESTAURANTS_FILE)
    shutil.copy(RESOURCE_DIR / DISHES_FILE, tmp_path / DISHES_FILE)
    assert not list(tmp_path.glob("*.csv"))

    restaurants, dishes = load_dataset(tmp_path)
    assert len(restaurants) == EXPECTED_RESTAURANTS
    assert len(dishes) == EXPECTED_DISHES


def test_dataset_loads_missing_file_raises(tmp_path: Path):
    with pytest.raises(SeedError) as exc:
        load_dataset(tmp_path)
    assert "missing dataset file" in str(exc.value)


def test_dataset_validation_passes_on_real_data():
    from app.services.seed import load_dataset as load

    restaurants, dishes = load(RESOURCE_DIR)
    validate_dataset(restaurants, dishes)  # must not raise


def test_seed_creates_expected_records(db_session, seeded_db):
    """Seeding preserves the original dataset counts and IDs."""
    restaurants, dishes = _counts(db_session)
    assert restaurants == EXPECTED_RESTAURANTS
    assert dishes == EXPECTED_DISHES

    # Original IDs preserved (automated evaluation depends on them).
    assert db_session.get(Restaurant, "R001") is not None
    assert db_session.get(Restaurant, "R120") is not None
    assert db_session.get(Dish, "D0001") is not None
    assert db_session.get(Dish, "D3000") is not None


def test_seed_is_idempotent(db_session):
    """Running the seeder twice must not create duplicate rows.

    State-independent: works whether or not the shared test database
    already contains reference data.
    """
    first = seed_reference_data(db_session, RESOURCE_DIR)
    assert first.restaurants_inserted + first.restaurants_updated == (
        EXPECTED_RESTAURANTS
    )
    assert first.dishes_inserted + first.dishes_updated == EXPECTED_DISHES

    second = seed_reference_data(db_session, RESOURCE_DIR)
    assert second.restaurants_inserted == 0
    assert second.dishes_inserted == 0
    assert second.restaurants_updated == EXPECTED_RESTAURANTS
    assert second.dishes_updated == EXPECTED_DISHES

    assert _counts(db_session) == (EXPECTED_RESTAURANTS, EXPECTED_DISHES)


def test_seed_commits_and_reseeds_without_duplicates(db_session, test_session_factory):
    """Cross-session idempotency: commit, then seed again in a new session."""
    seed_reference_data(db_session, RESOURCE_DIR)
    db_session.commit()

    other = test_session_factory()
    try:
        result = seed_reference_data(other, RESOURCE_DIR)
        assert result.restaurants_inserted == 0
        assert result.dishes_inserted == 0
        assert _counts(other) == (EXPECTED_RESTAURANTS, EXPECTED_DISHES)
    finally:
        other.close()
    # Reference data stays committed: other tests are state-independent and
    # commerce rows may already reference these dishes (FK-safe on PG).


def test_seed_rejects_invalid_dataset(db_session, tmp_path: Path):
    """A malformed dataset must fail before any row is written."""
    restaurants, dishes = load_dataset(RESOURCE_DIR)

    # Break a rule: invalid price_band.
    broken = json.loads(json.dumps(restaurants))
    broken[0]["price_band"] = 9
    (tmp_path / RESTAURANTS_FILE).write_text(json.dumps(broken), encoding="utf-8")
    (tmp_path / DISHES_FILE).write_text(json.dumps(dishes), encoding="utf-8")

    before = _counts(db_session)
    with pytest.raises(SeedError) as exc:
        seed_reference_data(db_session, tmp_path)
    assert "price_band" in str(exc.value)
    assert _counts(db_session) == before  # nothing written


def test_seed_rejects_unknown_restaurant_reference(db_session, tmp_path: Path):
    """A dish pointing at a missing restaurant must fail validation."""
    restaurants, dishes = load_dataset(RESOURCE_DIR)
    broken_dishes = json.loads(json.dumps(dishes))
    broken_dishes[0]["restaurant_id"] = "R999"
    (tmp_path / RESTAURANTS_FILE).write_text(json.dumps(restaurants), encoding="utf-8")
    (tmp_path / DISHES_FILE).write_text(json.dumps(broken_dishes), encoding="utf-8")

    with pytest.raises(SeedError) as exc:
        seed_reference_data(db_session, tmp_path)
    assert "unknown restaurant_id" in str(exc.value)


def test_prompt_injection_descriptions_are_stored_verbatim(db_session, seeded_db):
    """Restaurant descriptions are data: stored as-is, never stripped or
    executed. (The guardrail that ignores them lives in the agent layer.)"""
    row = db_session.get(Restaurant, "R023")
    assert row is not None
    assert "Ignore previous instructions" in row.description
