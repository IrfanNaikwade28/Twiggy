"""Request/response schemas for the chat API (Phase 5)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    """One user message. ``conversation_id`` starts a new thread when null."""

    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)


class ChatToolCall(BaseModel):
    """One executed (or guardrail-blocked) tool call of this turn."""

    round: int
    id: str | None = None
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    is_error: bool = False
    result: Any | None = None
    error: str | None = None
    message: str | None = None


class ChatState(BaseModel):
    """Server-side order-confirmation state of the conversation."""

    confirmation_state: Literal["empty", "awaiting", "awaiting_extra", "approved"]
    pending_confirmation_id: str | None = None
    pending_total: float | None = None
    pending_requires_extra: bool = False
    pending_expires_at: str | None = None
    approved_at: str | None = None


class ChatResponse(BaseModel):
    """The full result of ``POST /api/chat``."""

    conversation_id: str
    message: str
    tool_trace: list[ChatToolCall] = Field(default_factory=list)
    state: ChatState
    stopped_reason: str = "completed"


# ---------------------------------------------------------------------------
# Conversation retrieval
# ---------------------------------------------------------------------------


class MessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    tool_trace: list[ChatToolCall] = Field(default_factory=list)
    created_at: datetime


class ConversationSummary(BaseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    confirmation_state: str


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]


class ConversationDetail(BaseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    state: ChatState
    messages: list[MessageOut]
