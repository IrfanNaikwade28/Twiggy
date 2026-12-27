"""Database-backed conversation persistence.

Conversations belong to exactly one authenticated user; every lookup enforces
ownership and reports foreign/unknown ids with the same 404 so conversation
ids cannot be probed. History sent to the model is bounded
(``chat_history_max_messages``) and always starts at a user message so
function-call/response pairs stay paired.

No API keys, tokens or credentials are ever stored here — only message text
and the per-turn tool trace (tool name, arguments, outcome payload).
"""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.errors import AgentError
from app.models import CONFIRMATION_STATES, Conversation, Message
from app.models.base import utcnow


def create_conversation(db: Session, user_id: int) -> Conversation:
    conversation = Conversation(id=uuid.uuid4().hex, user_id=user_id)
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def resolve_conversation(
    db: Session, user_id: int, conversation_id: str | None
) -> Conversation:
    """The user's conversation, creating a new one when no id is given.

    Raises 404 for unknown *and* foreign conversation ids (identical
    response, so ids are not enumerable across users).
    """
    if not conversation_id:
        return create_conversation(db, user_id)
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise AgentError(404, "conversation_not_found", "conversation not found")
    return conversation


def get_owned_conversation(
    db: Session, user_id: int, conversation_id: str
) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise AgentError(404, "conversation_not_found", "conversation not found")
    return conversation


def load_messages(
    db: Session, conversation_id: str, limit: int
) -> list[Message]:
    """The most recent ``limit`` messages, oldest first.

    Leading assistant messages are trimmed so the model's view always starts
    with a user message (keeps function-call/response pairs intact).
    """
    if limit < 2:
        limit = 2
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    )
    messages = list(reversed(db.scalars(stmt).all()))
    while messages and messages[0].role != "user":
        messages.pop(0)
    return messages


def append_user_message(db: Session, conversation: Conversation, text: str) -> Message:
    message = Message(
        conversation_id=conversation.id, role="user", content=text, tool_calls=None
    )
    db.add(message)
    conversation.updated_at = utcnow()  # keep "recent activity" ordering true
    db.commit()
    db.refresh(message)
    return message


def append_assistant_message(
    db: Session,
    conversation: Conversation,
    text: str,
    tool_trace: list[dict[str, Any]],
) -> Message:
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=text,
        tool_calls=tool_trace or None,
    )
    db.add(message)
    conversation.updated_at = utcnow()  # keep "recent activity" ordering true
    db.commit()
    db.refresh(message)
    return message


def list_conversations(
    db: Session, user_id: int, limit: int = 50
) -> list[tuple[Conversation, int]]:
    """The user's conversations (newest activity first) with message counts."""
    counts = (
        select(Message.conversation_id, func.count(Message.id).label("n"))
        .group_by(Message.conversation_id)
        .subquery()
    )
    stmt = (
        select(Conversation, func.coalesce(counts.c.n, 0))
        .join(counts, counts.c.conversation_id == Conversation.id, isouter=True)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit)
    )
    return [(row[0], int(row[1])) for row in db.execute(stmt).all()]


def conversation_messages(db: Session, conversation_id: str) -> list[Message]:
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
    )
    return list(db.scalars(stmt).all())


def conversation_state(conversation: Conversation) -> dict[str, Any]:
    """JSON-safe snapshot of the confirmation state (for API responses)."""
    state = conversation.confirmation_state or "empty"
    assert state in CONFIRMATION_STATES
    return {
        "confirmation_state": state,
        "pending_confirmation_id": conversation.pending_confirmation_id,
        "pending_total": conversation.pending_total,
        "pending_requires_extra": conversation.pending_requires_extra,
        "pending_expires_at": (
            conversation.pending_expires_at.isoformat()
            if conversation.pending_expires_at
            else None
        ),
        "approved_at": (
            conversation.approved_at.isoformat() if conversation.approved_at else None
        ),
    }


def tool_call_from_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Flatten a stored trace entry into the API's tool-call shape."""
    payload = entry.get("payload") or {}
    return {
        "round": int(entry.get("round") or 0),
        "id": entry.get("id"),
        "name": entry.get("name") or "",
        "arguments": entry.get("arguments") or {},
        "is_error": bool(payload.get("is_error")),
        "result": payload.get("result"),
        "error": payload.get("error"),
        "message": payload.get("message"),
    }
