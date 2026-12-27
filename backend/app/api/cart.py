"""Authenticated cart endpoints.

Every response is built by the cart service from current database prices;
no total is ever accepted from the client.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_profile, http_exception_from
from app.core.db import get_db
from app.models import UserProfile
from app.schemas.commerce import (
    AddCartItemRequest,
    CartResponse,
    UpdateCartItemRequest,
)
from app.services import cart as cart_service
from app.services.errors import CommerceError

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse, summary="View my cart")
def view_cart(
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> CartResponse:
    """The authenticated user's cart with backend-calculated totals.

    A cart belongs to exactly one user and holds items from exactly one
    restaurant; totals are recalculated from current database prices.
    """
    return cart_service.view_cart(db, profile)


@router.post("/items", response_model=CartResponse, summary="Add a dish")
def add_cart_item(
    payload: AddCartItemRequest,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Add a dish to the cart (existing quantities are increased).

    Rejects: unknown dish (404), closed restaurant (409), dishes violating
    the profile's diet or allergens (409, structured reasons), dishes from
    another restaurant (409), quantity over the cap (422).
    """
    try:
        return cart_service.add_item(db, profile, payload)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.patch(
    "/items/{dish_id}", response_model=CartResponse, summary="Update quantity"
)
def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Set an item's absolute quantity (1-99)."""
    try:
        return cart_service.update_item(db, profile, dish_id, payload)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.delete(
    "/items/{dish_id}", response_model=CartResponse, summary="Remove a dish"
)
def delete_cart_item(
    dish_id: str,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Remove one dish from the cart."""
    try:
        return cart_service.remove_item(db, profile, dish_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.delete("", response_model=CartResponse, summary="Clear the cart")
def clear_cart(
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Remove everything from the cart."""
    try:
        return cart_service.clear_cart(db, profile)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc
