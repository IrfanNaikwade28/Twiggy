"""Orders, order items and single-use order confirmations."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

# Challenge order lifecycle.
ORDER_STATUSES = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
)
# Statuses from which a user may still cancel.
CANCELLABLE_STATUSES = ("PLACED", "ACCEPTED")


class Order(Base, TimestampMixin):
    """A placed order belonging to exactly one user."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING',"
            " 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_orders_status",
        ),
        CheckConstraint("total >= 0", name="ck_orders_total"),
        Index("ix_orders_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Backend-generated public identifier, e.g. "TG-7F3K2M9Q".
    order_number: Mapped[str] = mapped_column(
        String(24), unique=True, index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PLACED", index=True
    )
    total: Mapped[float] = mapped_column(Float, nullable=False)
    # ETA = prep time + travel time; NULL when coordinates are unavailable.
    eta_minutes: Mapped[int | None] = mapped_column(nullable=True)
    # Snapshot of the delivery location at order time.
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_lat: Mapped[float | None] = mapped_column(nullable=True)
    delivery_lng: Mapped[float | None] = mapped_column(nullable=True)
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    restaurant: Mapped["Restaurant"] = relationship(lazy="raise")  # noqa: F821
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        lazy="raise",
        order_by="OrderItem.id",
    )


class OrderItem(Base):
    """A dish line on an order, with values snapshotted at purchase time."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint("unit_price >= 0", name="ck_order_items_unit_price"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    # Snapshots so historical orders stay accurate if reference data changes.
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(8), nullable=False)
    allergens: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)

    order: Mapped[Order] = relationship(back_populates="items", lazy="raise")
    dish: Mapped["Dish"] = relationship(lazy="raise")  # noqa: F821

    @property
    def line_total(self) -> float:
        """Backend-calculated line total (never client-supplied)."""
        return round(self.unit_price * self.quantity, 2)


class OrderConfirmation(Base):
    """Single-use, expiring proof that the user saw and confirmed a cart preview.

    Bound to: the authenticated user (user_id), the exact cart contents
    (cart_fingerprint + snapshot) and an expiration timestamp. Any cart change
    alters the fingerprint, invalidating outstanding confirmations.
    """

    __tablename__ = "order_confirmations"
    __table_args__ = (
        Index("ix_order_confirmations_user_active", "user_id", "used_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Cryptographically random token returned to the client by preview_order.
    confirmation_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cart_id: Mapped[int] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    # SHA-256 over the sorted (dish_id, quantity) pairs of the cart.
    cart_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # Full cart snapshot: restaurant, items, totals. Used for audit and mismatch
    # detection.
    snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default="{}"
    )
    total: Mapped[float] = mapped_column(Float, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
