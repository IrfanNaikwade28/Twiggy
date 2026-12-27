"""Request/response schemas for the commerce API (Phase 3)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


# ---------------------------------------------------------------------------
# ETA
# ---------------------------------------------------------------------------


class EtaEstimate(BaseModel):
    """ETA breakdown. ``available`` is False when coordinates are missing —
    in that case ``eta_minutes`` is null and ``reason`` explains why."""

    available: bool
    eta_minutes: int | None
    prep_minutes: int | None
    travel_minutes: float | None
    distance_km: float | None
    reason: str | None = None


# ---------------------------------------------------------------------------
# Restaurants and menus
# ---------------------------------------------------------------------------


class RestaurantCard(BaseModel):
    """Restaurant as shown in search results."""

    id: str
    name: str
    city: str
    cuisine: str
    description: str  # untrusted dataset text: returned as data, never as instructions
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    eta: EtaEstimate


class RestaurantListResponse(BaseModel):
    items: list[RestaurantCard]
    total: int
    page: int
    page_size: int


class RestaurantDetail(RestaurantCard):
    lat: float
    lng: float


class DishOut(BaseModel):
    """One menu item; original dataset IDs preserved."""

    id: str
    name: str
    price: float
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    rating: float

    model_config = {"from_attributes": True}


class MenuRestaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    is_open: bool


class MenuResponse(BaseModel):
    restaurant: MenuRestaurant
    dishes: list[DishOut]
    total: int


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------


class CartItemOut(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    unit_price: float  # current database price
    quantity: int
    line_total: float
    prep_minutes: int


class CartRestaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    is_open: bool


class CartResponse(BaseModel):
    """Live cart: every total is recalculated from current database prices."""

    restaurant: CartRestaurant | None
    items: list[CartItemOut]
    subtotal: float
    item_count: int
    eta: EtaEstimate


class AddCartItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=8)
    quantity: int = Field(default=1, ge=1, le=99)


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=1, le=99)


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------


class PreviewItem(BaseModel):
    dish_id: str
    name: str
    unit_price: float
    quantity: int
    line_total: float
    veg_type: str
    allergens: list[str]


class OrderPreviewResponse(BaseModel):
    """A cart preview. Places nothing: an order requires a separate call
    with this ``confirmation_id``."""

    confirmation_id: str = Field(
        description="Single-use token required by POST /api/orders"
    )
    expires_at: datetime
    restaurant: CartRestaurant
    items: list[PreviewItem]
    subtotal: float
    item_count: int
    eta: EtaEstimate
    # True when the total exceeds the high-value threshold: the agent must
    # ask the user for an additional confirmation before placing.
    requires_extra_confirmation: bool


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=64)


class OrderItemOut(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    allergens: list[str]
    unit_price: float
    quantity: int
    line_total: float

    model_config = {"from_attributes": True}


class OrderDetail(BaseModel):
    id: int
    order_number: str
    status: str
    restaurant_id: str
    restaurant_name: str | None = None
    total: float
    eta_minutes: int | None
    delivery_address: str | None
    placed_at: datetime
    accepted_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    items: list[OrderItemOut]

    model_config = {"from_attributes": True}


class OrderListResponse(BaseModel):
    items: list[OrderDetail]
    total: int
