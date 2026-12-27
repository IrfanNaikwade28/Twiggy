"""Tests for model constraints and relationships."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import Cart, CartItem, User, UserProfile, utcnow


def test_user_email_must_be_unique(db_session):
    db_session.add(User(email="dup@example.com"))
    db_session.flush()
    db_session.add(User(email="dup@example.com"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_profile_rejects_invalid_diet(db_session):
    user = User(email="diet@example.com")
    db_session.add(user)
    db_session.flush()
    db_session.add(
        UserProfile(user_id=user.id, diet="carnivore", city="Pune", allergens=[])
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_profile_accepts_every_supported_diet(db_session):
    created_profile_ids: list[int] = []
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        user = User(email=f"{diet}@example.com")
        db_session.add(user)
        db_session.flush()
        profile = UserProfile(
            user_id=user.id,
            diet=diet,
            city="Pune",
            allergens=["peanut"],
            budget=500,
        )
        db_session.add(profile)
        db_session.flush()
        created_profile_ids.append(profile.id)
    # Count only the rows this test created: the test database is shared and
    # other tests commit data.
    count = db_session.scalar(
        select(func.count(UserProfile.id)).where(UserProfile.id.in_(created_profile_ids))
    )
    assert count == 4
    db_session.rollback()


def test_cart_item_quantity_must_be_positive(db_session):
    user = User(email="qty@example.com")
    db_session.add(user)
    db_session.flush()
    cart = Cart(user_id=user.id)
    db_session.add(cart)
    db_session.flush()
    db_session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=0))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_user_has_exactly_one_cart(db_session):
    user = User(email="cart@example.com")
    db_session.add(user)
    db_session.flush()
    db_session.add(Cart(user_id=user.id))
    db_session.flush()
    db_session.add(Cart(user_id=user.id))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cart_item_unique_per_dish(db_session, seeded_db):
    """The same dish can appear only once per cart (quantity carries the count)."""
    user = User(email="items@example.com")
    db_session.add(user)
    db_session.flush()
    cart = Cart(user_id=user.id, restaurant_id="R001")
    db_session.add(cart)
    db_session.flush()
    db_session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=1))
    db_session.flush()
    db_session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=2))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_profile_stores_allergens_and_budget(db_session):
    user = User(email="allergens@example.com")
    db_session.add(user)
    db_session.flush()
    profile = UserProfile(
        user_id=user.id,
        diet="veg",
        city="Bengaluru",
        allergens=["peanut", "gluten"],
        budget=750.5,
    )
    db_session.add(profile)
    db_session.flush()
    db_session.refresh(profile)
    assert profile.allergens == ["peanut", "gluten"]
    assert float(profile.budget) == 750.5
    assert profile.created_at is not None
    assert utcnow().year >= profile.created_at.year
    db_session.rollback()
