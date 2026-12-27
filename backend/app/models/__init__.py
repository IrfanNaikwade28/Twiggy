"""SQLAlchemy models package.

Importing this package registers every model on ``Base.metadata``.
"""

from app.models.base import Base, TimestampMixin, utcnow
from app.models.cart import Cart, CartItem
from app.models.chat import CONFIRMATION_STATES, MESSAGE_ROLES, Conversation, Message
from app.models.order import (
    CANCELLABLE_STATUSES,
    ORDER_STATUSES,
    Order,
    OrderConfirmation,
    OrderItem,
)
from app.models.restaurant import VALID_VEG_TYPES, Dish, Restaurant
from app.models.user import VALID_DIETS, AuthToken, User, UserProfile

__all__ = [
    "Base",
    "TimestampMixin",
    "utcnow",
    "User",
    "UserProfile",
    "AuthToken",
    "VALID_DIETS",
    "Restaurant",
    "Dish",
    "VALID_VEG_TYPES",
    "Cart",
    "CartItem",
    "Order",
    "OrderItem",
    "OrderConfirmation",
    "ORDER_STATUSES",
    "CANCELLABLE_STATUSES",
    "Conversation",
    "Message",
    "CONFIRMATION_STATES",
    "MESSAGE_ROLES",
]
