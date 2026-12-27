"""Shared helpers and canonical dataset fixtures for Phase 3 commerce tests.

The dataset is frozen: these IDs are guaranteed by resource/*.json
(120 restaurants R001-R120, 3000 dishes D0001-D3000).

IMPORTANT (SQLite): sessions get separate database connections, so a change
made through ``db_session`` is only visible to an API/MCP request after it
is committed (exactly like PostgreSQL).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

# --- canonical dataset fixtures -------------------------------------------
OPEN_RESTAURANT = "R001"  # Bengaluru, South Indian, open, rating 4.7
OTHER_OPEN_RESTAURANT = "R003"  # Delhi, Chinese, open, has an egg dish
CLOSED_RESTAURANT = "R013"  # Bengaluru, closed, 25 dishes incl. veg

VEG_DISH = "D0001"  # veg, NOT jain, no allergens, 343, prep 10, R001
NONVEG_DISH = "D0002"  # nonveg, no allergens, 286, R001
JAIN_DISH = "D0005"  # veg, jain-friendly, no allergens, R001
TREE_NUT_DISH = "D0003"  # veg, jain-friendly, allergens gluten+tree_nut, R001
PEANUT_JAIN_DISH = "D0010"  # veg, jain-friendly, allergens ["peanut"], R001
EGG_DISH = "D0056"  # egg, allergens egg+soy, R003 (open)
CLOSED_VEG_DISH = "D0301"  # veg, allergens peanut+gluten, R013 (closed)


def auth(token: str) -> dict[str, str]:
    """Authorization headers for a bearer token."""
    return {"Authorization": f"Bearer {token}"}


def eval_user(
    client,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 1000,
) -> str:
    """Create a fresh eval user and return its bearer token."""
    resp = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def _profile_for_token(db_session: Session, token: str):
    from app.core.security import hash_token
    from app.models import AuthToken, UserProfile

    row = db_session.execute(
        select(AuthToken).where(AuthToken.token_hash == hash_token(token))
    ).scalar_one()
    profile = db_session.execute(
        select(UserProfile).where(UserProfile.user_id == row.user_id)
    ).scalar_one()
    return profile


def set_profile_coords(
    db_session: Session, token: str, lat: float, lng: float
) -> None:
    """Give the eval user delivery coordinates (commit before API calls)."""
    profile = _profile_for_token(db_session, token)
    profile.lat = lat
    profile.lng = lng
    db_session.commit()


def set_restaurant_open(
    db_session: Session, restaurant_id: str, is_open: bool
) -> None:
    """Open/close a restaurant (commit before API calls). Restore after use."""
    from app.models import Restaurant

    restaurant = db_session.get(Restaurant, restaurant_id)
    assert restaurant is not None, f"unknown restaurant {restaurant_id}"
    restaurant.is_open = is_open
    db_session.commit()


def set_dish_price(db_session: Session, dish_id: str, price: float) -> None:
    """Change a dish price (commit before API calls). Restore after use."""
    from app.models import Dish

    dish = db_session.get(Dish, dish_id)
    assert dish is not None, f"unknown dish {dish_id}"
    dish.price = price
    db_session.commit()


def set_order_placed_at(db_session: Session, order_id: int, placed_at) -> None:
    """Backdate an order's placement to drive the status simulator."""
    from app.models import Order

    order = db_session.get(Order, order_id)
    assert order is not None, f"unknown order {order_id}"
    order.placed_at = placed_at
    db_session.commit()


def expire_confirmation(db_session: Session, raw_confirmation: str) -> None:
    """Force a preview confirmation to be expired (commit before API calls)."""
    from datetime import datetime, timezone

    from app.core.security import hash_token
    from app.models import OrderConfirmation

    row = db_session.execute(
        select(OrderConfirmation).where(
            OrderConfirmation.confirmation_id == hash_token(raw_confirmation)
        )
    ).scalar_one()
    row.expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    db_session.commit()


def add_dish(client, token: str, dish_id: str, quantity: int = 1):
    """POST a dish to the cart and return the response (asserts success)."""
    resp = client.post(
        "/api/cart/items",
        json={"dish_id": dish_id, "quantity": quantity},
        headers=auth(token),
    )
    assert resp.status_code == 200, resp.text
    return resp


def preview(client, token: str):
    """POST an order preview and return the response (asserts success)."""
    resp = client.post("/api/orders/preview", headers=auth(token))
    assert resp.status_code == 200, resp.text
    return resp.json()


def place(client, token: str, confirmation_id: str):
    """POST an order placement and return the response (asserts success)."""
    resp = client.post(
        "/api/orders",
        json={"confirmation_id": confirmation_id},
        headers=auth(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()
