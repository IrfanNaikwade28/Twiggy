"""User accounts and profiles."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utcnow

# Dietary preferences supported by the challenge contract.
VALID_DIETS = ("veg", "jain", "eggetarian", "nonveg")


class User(Base, TimestampMixin):
    """An authenticated account. Carts and orders belong to exactly one user."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Eval-token users have no password; signup users do (Phase 2).
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_eval_user: Mapped[bool] = mapped_column(default=False, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    profile: Mapped["UserProfile"] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="raise",
    )
    cart: Mapped["Cart"] = relationship(  # noqa: F821 - defined in app.models.cart
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="raise",
    )


class UserProfile(Base, TimestampMixin):
    """Dietary preferences, allergens, location and budget for a user."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_user_profiles_diet",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    diet: Mapped[str] = mapped_column(String(16), nullable=False)
    # List of allergen strings, e.g. ["peanut", "gluten"]. Stored as JSON so the
    # exact dataset vocabulary is preserved.
    allergens: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Coordinates are only present when a real address with location data exists.
    # ETA calculations must never invent them.
    lat: Mapped[float | None] = mapped_column(nullable=True)
    lng: Mapped[float | None] = mapped_column(nullable=True)
    # Default budget in rupees; NULL means "no explicit budget".
    budget: Mapped[float | None] = mapped_column(Float, nullable=True)

    user: Mapped[User] = relationship(back_populates="profile", lazy="raise")


class AuthToken(Base, TimestampMixin):
    """A bearer token for a user.

    One mechanism covers both evaluation tokens (kind='eval') and login
    sessions (kind='session'). Only the SHA-256 hash of the raw token is
    stored; the raw value is returned exactly once. Revocation is immediate:
    the auth dependency rejects any token whose ``revoked_at`` is set or
    whose ``expires_at`` has passed.
    """

    __tablename__ = "auth_tokens"
    __table_args__ = (
        CheckConstraint("kind IN ('eval', 'session')", name="ck_auth_tokens_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="session")
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
