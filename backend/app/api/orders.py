"""Order preview, placement, tracking and cancellation endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_profile, http_exception_from
from app.core.db import get_db
from app.models import UserProfile
from app.schemas.commerce import (
    OrderDetail,
    OrderListResponse,
    OrderPreviewResponse,
    PlaceOrderRequest,
)
from app.services import orders as order_service
from app.services.errors import CommerceError

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    summary="Preview the order",
)
def preview(
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> OrderPreviewResponse:
    """Validate the cart and return a detailed summary plus a single-use
    confirmation ID.

    Nothing is ordered by this endpoint. The confirmation is bound to this
    user and the exact cart snapshot and expires after
    ``confirmation_ttl_minutes``; any cart change invalidates it. When the
    total exceeds the high-value threshold, ``requires_extra_confirmation``
    is true and the caller must ask the user again before placing.
    """
    try:
        return order_service.preview_order(db, profile)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.post("", response_model=OrderDetail, summary="Place the order")
def place_order(
    payload: PlaceOrderRequest,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> OrderDetail:
    """Place the order using a confirmation from ``POST /api/orders/preview``.

    Rejects unknown (400), expired (400), already-used (409) and
    cart-mismatched (409) confirmations. Rechecks restaurant availability
    and dietary/allergen compliance, recalculates all prices from the
    database, and creates the order, its items, the cart clearing and the
    confirmation consumption in one transaction.
    """
    try:
        return order_service.place_order(db, profile, payload.confirmation_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.get("", response_model=OrderListResponse, summary="List my orders")
def list_orders(
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    """All orders of the authenticated user, newest first.

    Statuses are advanced by the simulator according to elapsed time
    (no real GPS tracking is claimed).
    """
    try:
        items = order_service.list_orders(db, profile.user_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc
    return OrderListResponse(items=items, total=len(items))


@router.get("/{order_id}", response_model=OrderDetail, summary="Track an order")
def get_order(
    order_id: int,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> OrderDetail:
    """Current status of one owned order (404 for other users' orders)."""
    try:
        return order_service.get_order(db, profile.user_id, order_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc


@router.post("/{order_id}/cancel", response_model=OrderDetail, summary="Cancel")
def cancel_order(
    order_id: int,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> OrderDetail:
    """Cancel an order while it is still PLACED or ACCEPTED.

    DELIVERED, PREPARING and later stages cannot be cancelled (409).
    """
    try:
        return order_service.cancel_order(db, profile.user_id, order_id)
    except CommerceError as exc:
        raise http_exception_from(exc) from exc
