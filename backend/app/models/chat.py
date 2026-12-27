"""Conversations and messages (Phase 5).

A conversation belongs to exactly one authenticated user and carries the
server-side order-confirmation state machine. Nothing about the user's
identity or confirmation authority is derived from the model's memory: it
lives here, bound to ``user_id`` and the conversation, and is enforced by
``app.agent.guardrails``.
"""

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# Confirmation state machine (see app/agent/guardrails.py):
#   empty -> awaiting (preview shown) -> awaiting_extra (high value, first
#   approval) -> approved (explicit approval) -> empty (placed / invalidated)
CONFIRMATION_STATES = ("empty", "awaiting", "awaiting_extra", "approved")

MESSAGE_ROLES = ("user", "assistant")


class Conversation(Base, TimestampMixin):
    """One user's chat thread plus its pending order-confirmation state."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "confirmation_state IN ('empty', 'awaiting', 'awaiting_extra', 'approved')",
            name="ck_conversations_confirmation_state",
        ),
    )

    # uuid4().hex — opaque, unguessable, no sequential leak.
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # --- order-confirmation state (server side, never client/LLM controlled)
    confirmation_state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="empty", server_default="empty"
    )
    # confirmation_id returned by the most recent successful preview_order.
    pending_confirmation_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    pending_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    pending_requires_extra: Mapped[bool] = mapped_column(
        nullable=False, default=False
    )
    pending_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Message(Base, TimestampMixin):
    """A stored chat message. ``tool_calls`` holds the per-turn tool trace."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_messages_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # JSON list of trace entries: {round, id, name, arguments, is_error,
    # result, error}. Never contains tokens or API keys.
    tool_calls: Mapped[list | None] = mapped_column(JSON, nullable=True)
