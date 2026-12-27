"""Cart business logic.

Decision: one cart holds items from exactly one restaurant (the challenge
orders from a single restaurant per order). Adding a dish from a different
restaurant is rejected with a structured error instead of silently mixing.

All totals are recalculated from current database prices on every read —
client-supplied prices are never trusted.
"""

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Cart, CartItem, Dish, Restaurant, UserProfile
from app.schemas.commerce import (
    AddCartItemRequest,
    CartItemOut,
    CartRestaurant,
    CartResponse,
    EtaEstimate,
    UpdateCartItemRequest,
)
from app.services.compliance import dish_violation
from app.services.errors import CommerceError
from app.services.eta import estimate_eta

MAX_QUANTITY = 99


def empty_cart_response() -> CartResponse:
    """A cart view for a user with no cart / no items."""
    return CartResponse(
        restaurant=None,
        items=[],
        subtotal=0.0,
        item_count=0,
        eta=EtaEstimate(
            available=False,
            eta_minutes=None,
            prep_minutes=None,
            travel_minutes=None,
            distance_km=None,
            reason="cart is empty",
        ),
    )


def get_or_create_cart(db: Session, user_id: int) -> Cart:
    """Return the user's single cart, creating it on first use."""
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is not None:
        return cart
    cart = Cart(user_id=user_id)
    db.add(cart)
    try:
        db.flush()
    except IntegrityError:
        # Another request created it concurrently; re-read.
        db.rollback()
        cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
        if cart is None:
            raise CommerceError(500, {"error": "cart_unavailable"}) from None
    return cart


def load_cart(db: Session, user_id: int) -> Cart | None:
    """The user's cart, or None when it does not exist yet."""
    return db.scalar(select(Cart).where(Cart.user_id == user_id))


def cart_item_rows(db: Session, cart_id: int) -> list[tuple[CartItem, Dish]]:
    """Cart items joined with their current dish rows, in insertion order."""
    result = db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.id)
    )
    return list(result.all())


def _cart_eta(restaurant: Restaurant | None, rows: list[tuple[CartItem, Dish]],
              profile: UserProfile) -> EtaEstimate:
    if restaurant is None or not rows:
        return EtaEstimate(
            available=False,
            eta_minutes=None,
            prep_minutes=None,
            travel_minutes=None,
            distance_km=None,
            reason="cart is empty",
        )
    # Kitchen prepares the items of one order in parallel: prep time is the
    # longest single dish preparation, not their sum.
    prep = max(dish.prep_minutes for _, dish in rows)
    result = estimate_eta(
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        prep_minutes=prep,
    )
    return EtaEstimate(**result.to_dict())


def build_cart_response(
    db: Session, cart: Cart, profile: UserProfile
) -> CartResponse:
    """Assemble the live cart view: current prices, backend totals, ETA."""
    rows = cart_item_rows(db, cart.id)
    restaurant = (
        db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    )

    items = [
        CartItemOut(
            dish_id=dish.id,
            name=dish.name,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            allergens=dish.allergens,
            unit_price=dish.price,
            quantity=item.quantity,
            line_total=round(dish.price * item.quantity, 2),
            prep_minutes=dish.prep_minutes,
        )
        for item, dish in rows
    ]
    subtotal = round(sum(line.line_total for line in items), 2)
    item_count = sum(line.quantity for line in items)

    cart_restaurant = (
        CartRestaurant(
            id=restaurant.id,
            name=restaurant.name,
            cuisine=restaurant.cuisine,
            is_open=restaurant.is_open,
        )
        if restaurant
        else None
    )
    return CartResponse(
        restaurant=cart_restaurant,
        items=items,
        subtotal=subtotal,
        item_count=item_count,
        eta=_cart_eta(restaurant, rows, profile),
    )


def view_cart(db: Session, profile: UserProfile) -> CartResponse:
    """The user's live cart, or an empty cart view when none exists yet."""
    cart = load_cart(db, profile.user_id)
    if cart is None:
        return empty_cart_response()
    return build_cart_response(db, cart, profile)


def _validate_dish_for_profile(dish: Dish, profile: UserProfile) -> None:
    violation = dish_violation(dish, profile.diet, profile.allergens)
    if violation is not None:
        raise CommerceError(
            409,
            {
                "error": "dish_not_allowed",
                "message": "dish conflicts with your dietary profile",
                **violation.to_dict(),
            },
        )


def add_item(
    db: Session, profile: UserProfile, payload: AddCartItemRequest
) -> CartResponse:
    """Add a dish (or increase its quantity) in the user's cart.

    Enforces, in order: dish exists, restaurant open, dietary/allergen
    compatibility, single-restaurant rule, quantity cap.
    """
    dish = db.get(Dish, payload.dish_id)
    if dish is None:
        raise CommerceError(
            404, {"error": "dish_not_found", "dish_id": payload.dish_id}
        )

    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        raise CommerceError(
            409,
            {
                "error": "restaurant_closed",
                "message": "this restaurant is not accepting orders",
                "restaurant_id": dish.restaurant_id,
            },
        )

    _validate_dish_for_profile(dish, profile)

    cart = get_or_create_cart(db, profile.user_id)
    if cart.restaurant_id is not None and cart.restaurant_id != dish.restaurant_id:
        raise CommerceError(
            409,
            {
                "error": "different_restaurant",
                "message": (
                    "a cart can only contain dishes from one restaurant; "
                    "clear the cart first"
                ),
                "cart_restaurant_id": cart.restaurant_id,
                "requested_restaurant_id": dish.restaurant_id,
            },
        )

    existing = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id, CartItem.dish_id == dish.id
        )
    )
    if existing is not None:
        new_quantity = existing.quantity + payload.quantity
        if new_quantity > MAX_QUANTITY:
            raise CommerceError(
                422,
                {
                    "error": "quantity_exceeded",
                    "message": f"quantity cannot exceed {MAX_QUANTITY}",
                    "max": MAX_QUANTITY,
                },
            )
        existing.quantity = new_quantity
    else:
        if cart.restaurant_id is None:
            cart.restaurant_id = dish.restaurant_id
        db.add(
            CartItem(cart_id=cart.id, dish_id=dish.id, quantity=payload.quantity)
        )

    db.commit()  # request-scoped session: persist before the response
    return build_cart_response(db, cart, profile)


def update_item(
    db: Session, profile: UserProfile, dish_id: str, payload: UpdateCartItemRequest
) -> CartResponse:
    """Set an item's absolute quantity (>= 1)."""
    cart = load_cart(db, profile.user_id)
    item = None
    if cart is not None:
        item = db.scalar(
            select(CartItem).where(
                CartItem.cart_id == cart.id, CartItem.dish_id == dish_id
            )
        )
    if cart is None or item is None:
        raise CommerceError(
            404, {"error": "cart_item_not_found", "dish_id": dish_id}
        )

    # Re-validate on every mutation: profile constraints may have changed.
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise CommerceError(404, {"error": "dish_not_found", "dish_id": dish_id})
    _validate_dish_for_profile(dish, profile)

    item.quantity = payload.quantity
    db.commit()
    return build_cart_response(db, cart, profile)


def remove_item(db: Session, profile: UserProfile, dish_id: str) -> CartResponse:
    """Remove one dish from the cart (idempotent per cart contents)."""
    cart = load_cart(db, profile.user_id)
    if cart is None:
        raise CommerceError(
            404, {"error": "cart_item_not_found", "dish_id": dish_id}
        )
    item = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id, CartItem.dish_id == dish_id
        )
    )
    if item is None:
        raise CommerceError(
            404, {"error": "cart_item_not_found", "dish_id": dish_id}
        )
    _remove_and_maybe_reset(db, cart, [item])
    db.commit()
    return build_cart_response(db, cart, profile)


def clear_cart(db: Session, profile: UserProfile) -> CartResponse:
    """Empty the cart (no-op when already empty)."""
    cart = load_cart(db, profile.user_id)
    if cart is None:
        return empty_cart_response()
    items = db.scalars(
        select(CartItem).where(CartItem.cart_id == cart.id)
    ).all()
    _remove_and_maybe_reset(db, cart, list(items))
    db.commit()
    return build_cart_response(db, cart, profile)


def _remove_and_maybe_reset(
    db: Session, cart: Cart, items: list[CartItem]
) -> None:
    """Delete the given items; reset the cart when it becomes empty."""
    for item in items:
        db.delete(item)
    db.flush()
    remaining = db.scalar(
        select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1)
    )
    if remaining is None:
        cart.restaurant_id = None
    db.flush()


def empty_cart_after_placement(db: Session, cart: Cart) -> None:
    """Clear cart contents once an order has been placed."""
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    db.flush()
