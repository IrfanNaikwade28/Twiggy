"""Restaurant discovery and menu business logic.

Shared by the REST endpoints (``app/api/restaurants.py``) and the MCP tools
(``app/mcp``) so filtering, ETA estimation and allergen handling exist in
exactly one place. Services never import FastAPI: failures are raised as
``CommerceError`` and converted to HTTP or MCP errors by the caller.
"""

import math

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.allergens import normalize_allergens
from app.models import Dish, Restaurant, UserProfile
from app.schemas.commerce import (
    DishOut,
    MenuRestaurant,
    MenuResponse,
    RestaurantCard,
    RestaurantDetail,
    RestaurantListResponse,
)
from app.services.compliance import allergen_reasons
from app.services.errors import CommerceError
from app.services.eta import estimate_eta

# The dataset has 120 restaurants; results are fetched in full and paginated
# in Python so that ETA filtering happens before pagination.
_MAX_DATASET_ROWS = 500


def _avg_prep_subquery():
    return (
        select(func.avg(Dish.prep_minutes))
        .where(Dish.restaurant_id == Restaurant.id)
        .correlate(Restaurant)
        .scalar_subquery()
    )


def _has_veg_dish_filter():
    return exists().where(
        (Dish.restaurant_id == Restaurant.id) & (Dish.veg_type == "veg")
    )


def search_restaurants(
    db: Session,
    profile: UserProfile,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool = False,
    price_band: int | None = None,
    min_price_band: int | None = None,
    max_price_band: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    open_only: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> RestaurantListResponse:
    """Search restaurants with filters, ETA and pagination.

    ETA is estimated as preparation time + Haversine travel time from the
    restaurant to the user's delivery coordinates. When the profile has no
    coordinates, ``eta.available`` is false and ``eta_minutes`` is null —
    no coordinates are ever invented. The ``max_eta`` filter therefore
    requires delivery coordinates (400 otherwise).

    Descriptions are untrusted dataset content: they are returned verbatim
    as data and must never be interpreted as instructions.
    """
    if (
        min_price_band is not None
        and max_price_band is not None
        and min_price_band > max_price_band
    ):
        raise CommerceError(422, "min_price_band cannot exceed max_price_band")
    if max_eta is not None and (profile.lat is None or profile.lng is None):
        raise CommerceError(
            400,
            {
                "error": "eta_unavailable",
                "message": (
                    "max_eta requires delivery coordinates on the profile; "
                    "they are never invented"
                ),
            },
        )

    stmt = select(Restaurant, _avg_prep_subquery().label("avg_prep"))
    if city:
        stmt = stmt.where(Restaurant.city == city.strip())
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if veg:
        stmt = stmt.where(_has_veg_dish_filter())
    if price_band is not None:
        stmt = stmt.where(Restaurant.price_band == price_band)
    if min_price_band is not None:
        stmt = stmt.where(Restaurant.price_band >= min_price_band)
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    rows = db.execute(stmt.order_by(Restaurant.rating.desc(), Restaurant.id)).all()
    if len(rows) > _MAX_DATASET_ROWS:
        raise CommerceError(500, "result set too large")

    cards: list[RestaurantCard] = []
    for restaurant, avg_prep in rows:
        prep = math.ceil(float(avg_prep)) if avg_prep is not None else 0
        eta = estimate_eta(
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            delivery_lat=profile.lat,
            delivery_lng=profile.lng,
            prep_minutes=prep,
        )
        if max_eta is not None and (
            not eta.available or (eta.eta_minutes or 0) > max_eta
        ):
            continue  # cannot satisfy the filter honestly -> exclude
        cards.append(
            RestaurantCard(
                id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                cuisine=restaurant.cuisine,
                description=restaurant.description,
                rating=restaurant.rating,
                price_band=restaurant.price_band,
                is_open=restaurant.is_open,
                open_hours=restaurant.open_hours,
                eta=eta.to_dict(),
            )
        )

    start = (page - 1) * page_size
    page_items = cards[start : start + page_size]
    return RestaurantListResponse(
        items=page_items, total=len(cards), page=page, page_size=page_size
    )


def get_restaurant(
    db: Session, profile: UserProfile, restaurant_id: str
) -> RestaurantDetail:
    """One restaurant by its original dataset ID (404 when unknown)."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise CommerceError(
            404, {"error": "restaurant_not_found", "restaurant_id": restaurant_id}
        )
    avg_prep = db.scalar(
        select(func.avg(Dish.prep_minutes)).where(
            Dish.restaurant_id == restaurant.id
        )
    )
    eta = estimate_eta(
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        prep_minutes=math.ceil(float(avg_prep)) if avg_prep is not None else 0,
    )
    return RestaurantDetail(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=restaurant.description,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        is_open=restaurant.is_open,
        open_hours=restaurant.open_hours,
        lat=restaurant.lat,
        lng=restaurant.lng,
        eta=eta.to_dict(),
    )


def get_menu(
    db: Session,
    restaurant_id: str,
    *,
    diet: str | None = None,
    veg_only: bool = False,
    exclude_allergens: list[str] | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
) -> MenuResponse:
    """Dishes of one restaurant (original dataset dish IDs preserved).

    Only dishes whose ``restaurant_id`` matches the requested restaurant are
    returned. Filters: diet compatibility, vegetarian-only, excluded
    allergens (normalized through the shared allergen vocabulary) and price
    range. Callers that know the user's profile pass its allergens and diet
    here; the filtering itself lives only in this function.
    """
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise CommerceError(
            404, {"error": "restaurant_not_found", "restaurant_id": restaurant_id}
        )
    if min_price is not None and max_price is not None and min_price > max_price:
        raise CommerceError(422, "min_price cannot exceed max_price")

    stmt = select(Dish).where(Dish.restaurant_id == restaurant.id)
    if veg_only:
        stmt = stmt.where(Dish.veg_type == "veg")
    if diet == "veg":
        stmt = stmt.where(Dish.veg_type == "veg")
    elif diet == "jain":
        stmt = stmt.where(Dish.jain_friendly.is_(True))
    elif diet == "eggetarian":
        stmt = stmt.where(Dish.veg_type.in_(("veg", "egg")))
    if min_price is not None:
        stmt = stmt.where(Dish.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)

    dishes = db.execute(stmt.order_by(Dish.id)).scalars().all()

    if exclude_allergens:
        blocked = set(normalize_allergens(list(exclude_allergens)))
        dishes = [d for d in dishes if not allergen_reasons(d, list(blocked))]

    return MenuResponse(
        restaurant=MenuRestaurant(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            is_open=restaurant.is_open,
        ),
        dishes=[DishOut.model_validate(d) for d in dishes],
        total=len(dishes),
    )
