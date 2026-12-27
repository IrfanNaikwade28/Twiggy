"""Order preview, placement, tracking, cancellation and status simulation.

Safety model for placement:

- ``preview_order`` generates a cryptographically random confirmation ID;
  only its SHA-256 hash is stored, bound to the user, the cart id, a
  fingerprint of the exact cart contents (dish, quantity, current price)
  and an expiry timestamp.
- ``place_order`` requires that confirmation, re-validates everything
  (ownership, single use, expiry, cart fingerprint, restaurant open,
  dietary/allergen compliance), recalculates totals from the database and
  creates the order + items + cart clearing + confirmation consumption in
  one transaction.
- Any cart change alters the fingerprint, so previous confirmations become
  unusable. A preview never places an order by itself.
"""

import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.security import generate_token, hash_token
from app.models import (
    CANCELLABLE_STATUSES,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    UserProfile,
    utcnow,
)
from app.models.base import ensure_utc
from app.schemas.commerce import (
    CartRestaurant,
    EtaEstimate,
    OrderDetail,
    OrderPreviewResponse,
    PreviewItem,
)
from app.services import cart as cart_service
from app.services.compliance import dish_violation
from app.services.errors import CommerceError
from app.services.eta import estimate_eta

logger = logging.getLogger(__name__)

# Forward-only simulated lifecycle.
STAGE_SEQUENCE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
VALID_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "PLACED": ("ACCEPTED", "CANCELLED"),
    "ACCEPTED": ("PREPARING", "CANCELLED"),
    "PREPARING": ("OUT_FOR_DELIVERY",),
    "OUT_FOR_DELIVERY": ("DELIVERED",),
    "DELIVERED": (),
    "CANCELLED": (),
}


# ---------------------------------------------------------------------------
# Order status simulator
# ---------------------------------------------------------------------------


def _apply_stage(order: Order, status: str, now: datetime) -> None:
    """Move an order one step forward, maintaining stage timestamps."""
    if status not in VALID_TRANSITIONS[order.status]:
        raise ValueError(
            f"invalid transition {order.status} -> {status}"
        )
    order.status = status
    if status == "ACCEPTED" and order.accepted_at is None:
        order.accepted_at = now
    if status == "DELIVERED":
        order.delivered_at = now
    if status == "CANCELLED":
        order.cancelled_at = now


def sync_order_status(order: Order, now: datetime | None = None) -> bool:
    """Lazily advance a time-elapsed order to its simulated stage.

    The target stage derives monotonically from elapsed time, so statuses
    never move backward. Terminal states (DELIVERED, CANCELLED) never change.
    Returns True when the order was modified (caller must commit).
    """
    if order.status in ("DELIVERED", "CANCELLED"):
        return False
    now = now or utcnow()
    elapsed_minutes = (
        ensure_utc(now) - ensure_utc(order.placed_at)
    ).total_seconds() / 60
    stage = int(elapsed_minutes // settings.order_stage_minutes)
    target_index = min(stage, len(STAGE_SEQUENCE) - 1)
    current_index = STAGE_SEQUENCE.index(order.status)
    if target_index <= current_index:
        return False
    for status in STAGE_SEQUENCE[current_index + 1 : target_index + 1]:
        _apply_stage(order, status, now)
    return True


def can_transition(current: str, target: str) -> bool:
    """True when ``current -> target`` is a legal lifecycle step."""
    return target in VALID_TRANSITIONS.get(current, ())


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _cart_fingerprint(
    restaurant_id: str | None, rows: list[tuple[Any, Any]]
) -> str:
    """SHA-256 over restaurant + sorted (dish, quantity, current price).

    Any cart or price change produces a different fingerprint, which
    invalidates outstanding confirmations at placement time.
    """
    parts = [
        f"{dish.id}:{item.quantity}:{float(dish.price):.2f}"
        for item, dish in rows
    ]
    payload = f"{restaurant_id or ''}|{','.join(sorted(parts))}"
    return hash_token(payload)


def _load_restaurant(db: Session, restaurant_id: str | None) -> Restaurant:
    restaurant = (
        db.get(Restaurant, restaurant_id) if restaurant_id else None
    )
    if restaurant is None:
        raise CommerceError(
            409, {"error": "restaurant_missing", "message": "cart has no restaurant"}
        )
    if not restaurant.is_open:
        raise CommerceError(
            409,
            {
                "error": "restaurant_closed",
                "message": "this restaurant is not accepting orders",
                "restaurant_id": restaurant.id,
            },
        )
    return restaurant


def _check_compliance(
    rows: list[tuple[Any, Any]], profile: UserProfile
) -> None:
    """Re-validate every cart item against the profile (diet + allergens)."""
    violations = []
    for _, dish in rows:
        violation = dish_violation(dish, profile.diet, profile.allergens)
        if violation is not None:
            violations.append(violation.to_dict())
    if violations:
        raise CommerceError(
            409,
            {
                "error": "cart_not_allowed",
                "message": "cart contents violate your dietary profile",
                "violations": violations,
            },
        )


def _order_query():
    return (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
    )


def _order_detail(order: Order) -> OrderDetail:
    detail = OrderDetail.model_validate(order)
    if order.restaurant is not None:
        detail.restaurant_name = order.restaurant.name
    return detail


def _new_order_number(db: Session) -> str:
    for _ in range(5):
        candidate = f"TG-{secrets.token_hex(6).upper()}"
        exists = db.scalar(
            select(Order.id).where(Order.order_number == candidate)
        )
        if exists is None:
            return candidate
    raise CommerceError(
        500, {"error": "order_number_unavailable", "message": "retry placement"}
    )


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def preview_order(db: Session, profile: UserProfile) -> OrderPreviewResponse:
    """Validate the cart and issue a single-use confirmation ID.

    Places nothing: the returned confirmation must be presented separately
    to ``place_order``.
    """
    cart = cart_service.load_cart(db, profile.user_id)
    rows = cart_service.cart_item_rows(db, cart.id) if cart else []
    if not rows:
        raise CommerceError(
            400, {"error": "empty_cart", "message": "add items before previewing"}
        )

    restaurant = _load_restaurant(db, cart.restaurant_id)
    _check_compliance(rows, profile)

    items = [
        PreviewItem(
            dish_id=dish.id,
            name=dish.name,
            unit_price=dish.price,
            quantity=item.quantity,
            line_total=round(dish.price * item.quantity, 2),
            veg_type=dish.veg_type,
            allergens=dish.allergens,
        )
        for item, dish in rows
    ]
    subtotal = round(sum(line.line_total for line in items), 2)
    item_count = sum(line.quantity for line in items)

    prep = max(dish.prep_minutes for _, dish in rows)
    eta = estimate_eta(
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        prep_minutes=prep,
    )

    fingerprint = _cart_fingerprint(cart.restaurant_id, rows)
    raw_confirmation = generate_token()
    expires_at = utcnow() + timedelta(minutes=settings.confirmation_ttl_minutes)
    confirmation = OrderConfirmation(
        confirmation_id=hash_token(raw_confirmation),
        user_id=profile.user_id,
        cart_id=cart.id,
        cart_fingerprint=fingerprint,
        snapshot={
            "restaurant_id": restaurant.id,
            "items": [line.model_dump() for line in items],
            "subtotal": subtotal,
            "item_count": item_count,
            "fingerprint": fingerprint,
        },
        total=subtotal,
        expires_at=expires_at,
    )
    db.add(confirmation)
    db.commit()

    logger.info(
        "Preview for user=%s cart=%s total=%.2f", profile.user_id, cart.id, subtotal
    )
    return OrderPreviewResponse(
        confirmation_id=raw_confirmation,
        expires_at=expires_at,
        restaurant=CartRestaurant(
            id=restaurant.id,
            name=restaurant.name,
            cuisine=restaurant.cuisine,
            is_open=restaurant.is_open,
        ),
        items=items,
        subtotal=subtotal,
        item_count=item_count,
        eta=EtaEstimate(**eta.to_dict()),
        requires_extra_confirmation=subtotal > settings.high_value_threshold,
    )


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def place_order(
    db: Session, profile: UserProfile, confirmation_id: str
) -> OrderDetail:
    """Place an order using a valid confirmation. All checks + writes happen
    in the request's transaction; nothing is trusted from the client."""
    confirmation = db.execute(
        select(OrderConfirmation)
        .where(
            OrderConfirmation.confirmation_id == hash_token(confirmation_id),
            OrderConfirmation.user_id == profile.user_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if confirmation is None:
        raise CommerceError(
            400, {"error": "invalid_confirmation", "message": "unknown confirmation"}
        )
    if confirmation.used_at is not None:
        raise CommerceError(
            409,
            {
                "error": "confirmation_already_used",
                "message": "this confirmation was already used",
            },
        )
    if ensure_utc(confirmation.expires_at) <= utcnow():
        raise CommerceError(
            400,
            {
                "error": "confirmation_expired",
                "message": "preview again to get a new confirmation",
            },
        )

    cart = cart_service.load_cart(db, profile.user_id)
    if cart is None or cart.id != confirmation.cart_id:
        raise CommerceError(
            409, {"error": "cart_changed", "message": "cart changed since preview"}
        )
    rows = cart_service.cart_item_rows(db, cart.id)
    if not rows:
        raise CommerceError(
            409, {"error": "cart_changed", "message": "cart changed since preview"}
        )

    fingerprint = _cart_fingerprint(cart.restaurant_id, rows)
    if fingerprint != confirmation.cart_fingerprint:
        raise CommerceError(
            409,
            {
                "error": "cart_changed",
                "message": "cart contents changed since preview; preview again",
            },
        )

    restaurant = _load_restaurant(db, cart.restaurant_id)
    _check_compliance(rows, profile)

    # Recalculate from the database — never from client or stored totals.
    items = [
        PreviewItem(
            dish_id=dish.id,
            name=dish.name,
            unit_price=dish.price,
            quantity=item.quantity,
            line_total=round(dish.price * item.quantity, 2),
            veg_type=dish.veg_type,
            allergens=dish.allergens,
        )
        for item, dish in rows
    ]
    total = round(sum(line.line_total for line in items), 2)
    prep = max(dish.prep_minutes for _, dish in rows)
    eta = estimate_eta(
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        prep_minutes=prep,
    )

    order = Order(
        order_number=_new_order_number(db),
        user_id=profile.user_id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total=total,
        eta_minutes=eta.eta_minutes,
        delivery_address=profile.address,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        placed_at=utcnow(),
    )
    db.add(order)
    db.flush()

    for line, (item, dish) in zip(items, rows):
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                name=line.name,
                veg_type=dish.veg_type,
                allergens=dish.allergens,
                unit_price=dish.price,
                quantity=item.quantity,
            )
        )

    confirmation.used_at = utcnow()
    cart_service.empty_cart_after_placement(db, cart)
    db.commit()

    logger.info(
        "Order %s placed by user=%s total=%.2f",
        order.order_number,
        profile.user_id,
        total,
    )
    return get_order(db, profile.user_id, order.id)


# ---------------------------------------------------------------------------
# Tracking, listing, cancellation
# ---------------------------------------------------------------------------


def get_order(db: Session, user_id: int, order_id: int) -> OrderDetail:
    """Fetch one order belonging to the user (404 otherwise) and advance
    its simulated status."""
    order = db.execute(
        _order_query().where(Order.id == order_id, Order.user_id == user_id)
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(
            404, {"error": "order_not_found", "order_id": order_id}
        )
    if sync_order_status(order):
        db.commit()
    return _order_detail(order)


def list_orders(db: Session, user_id: int) -> list[OrderDetail]:
    """All of the user's orders, newest first, statuses synced."""
    orders = db.execute(
        _order_query()
        .where(Order.user_id == user_id)
        .order_by(Order.id.desc())
    ).scalars().all()
    changed = False
    for order in orders:
        if sync_order_status(order):
            changed = True
    if changed:
        db.commit()
    return [_order_detail(order) for order in orders]


def cancel_order(db: Session, user_id: int, order_id: int) -> OrderDetail:
    """Cancel an order that is still PLACED or ACCEPTED.

    The row is locked (FOR UPDATE) so a concurrent status change cannot race
    with the cancellation.
    """
    order = db.execute(
        _order_query()
        .where(Order.id == order_id, Order.user_id == user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(
            404, {"error": "order_not_found", "order_id": order_id}
        )

    # Let elapsed time advance the order first: an order that has already
    # started preparing cannot be cancelled.
    sync_order_status(order)

    if order.status == "CANCELLED":
        db.commit()
        return _order_detail(order)
    if order.status not in CANCELLABLE_STATUSES:
        raise CommerceError(
            409,
            {
                "error": "order_not_cancellable",
                "message": f"orders in status {order.status} cannot be cancelled",
                "status": order.status,
            },
        )

    _apply_stage(order, "CANCELLED", utcnow())
    db.commit()
    logger.info("Order %s cancelled by user=%s", order.order_number, user_id)
    return _order_detail(order)
