"""Restaurant discovery and menu endpoints (authenticated).

Thin HTTP layer: filtering, ETA and allergen handling live in
``app.services.restaurants`` (shared with the MCP tools).
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_profile, http_exception_from
from app.core.db import get_db
from app.models import UserProfile
from app.schemas.commerce import (
    MenuResponse,
    RestaurantDetail,
    RestaurantListResponse,
)
from app.services import restaurants as restaurant_service
from app.services.errors import CommerceError

router = APIRouter(prefix="/api", tags=["restaurants"])


@router.get(
    "/restaurants",
    response_model=RestaurantListResponse,
    summary="Search restaurants",
)
def list_restaurants(
    city: str | None = Query(None, min_length=1, max_length=64),
    cuisine: str | None = Query(None, min_length=1, max_length=64),
    veg: bool = Query(False, description="Only restaurants with vegetarian dishes"),
    price_band: int | None = Query(None, ge=1, le=4),
    min_price_band: int | None = Query(None, ge=1, le=4),
    max_price_band: int | None = Query(None, ge=1, le=4),
    min_rating: float | None = Query(None, ge=0, le=5),
    max_eta: int | None = Query(
        None,
        ge=1,
        description="Maximum ETA in minutes; requires delivery coordinates",
    ),
    open_only: bool = Query(False, description="Only open restaurants"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> RestaurantListResponse:
    """Search restaurants with filters.

    See ``app.services.restaurants.search_restaurants`` for the ETA,
    pagination and untrusted-description behaviour.
    """
    try:
        return restaurant_service.search_restaurants(
            db,
            profile,
            city=city,
            cuisine=cuisine,
            veg=veg,
            price_band=price_band,
            min_price_band=min_price_band,
            max_price_band=max_price_band,
            min_rating=min_rating,
            max_eta=max_eta,
            open_only=open_only,
            page=page,
            page_size=page_size,
        )
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.get(
    "/restaurants/{restaurant_id}",
    response_model=RestaurantDetail,
    summary="Restaurant details",
)
def get_restaurant(
    restaurant_id: str,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> RestaurantDetail:
    """One restaurant by its original dataset ID (404 when unknown)."""
    try:
        return restaurant_service.get_restaurant(db, profile, restaurant_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=MenuResponse,
    summary="Get a restaurant menu",
)
def get_menu(
    restaurant_id: str,
    diet: str | None = Query(
        None, pattern="^(veg|jain|eggetarian|nonveg)$",
        description="Only dishes compatible with this diet",
    ),
    veg_only: bool = Query(False),
    exclude_allergen: list[str] = Query(
        default=[],
        description="Repeatable: exclude dishes containing this allergen",
    ),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    db: Session = Depends(get_db),
    _: UserProfile = Depends(get_current_profile),
) -> MenuResponse:
    """Dishes of one restaurant (original dataset dish IDs preserved).

    Only dishes whose ``restaurant_id`` matches the path are returned.
    Filters: diet compatibility, vegetarian-only, excluded allergens
    (normalized through the shared allergen vocabulary) and price range.
    """
    try:
        return restaurant_service.get_menu(
            db,
            restaurant_id,
            diet=diet,
            veg_only=veg_only,
            exclude_allergens=list(exclude_allergen),
            min_price=min_price,
            max_price=max_price,
        )
    except CommerceError as exc:
        raise http_exception_from(exc) from exc
