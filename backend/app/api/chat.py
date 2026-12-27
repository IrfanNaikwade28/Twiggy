"""Authenticated chat endpoints (Phase 5).

``POST /api/chat`` runs one full turn and returns the reply with its tool
trace; ``POST /api/chat/stream`` runs the same turn as Server-Sent Events.
Both go through the *same* orchestrator, which executes tools exclusively
over the authenticated MCP endpoint — there is no direct commerce access
from this module.

Conversation endpoints are owner-only: a foreign or unknown conversation id
returns the identical 404, so ids cannot be probed across users.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent import get_gemini_gateway
from app.agent.conversation import (
    conversation_messages,
    conversation_state,
    get_owned_conversation,
    list_conversations,
    resolve_conversation,
    tool_call_from_entry,
)
from app.agent.errors import AgentError
from app.agent.instructions import build_system_instruction
from app.agent.orchestrator import run_turn
from app.api.deps import bearer_scheme, get_current_profile, get_current_user
from app.core import db as db_module
from app.core.config import settings
from app.core.db import get_db
from app.models import User, UserProfile
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ChatState,
    ChatToolCall,
    ConversationDetail,
    ConversationListResponse,
    ConversationSummary,
    MessageOut,
)

router = APIRouter(prefix="/api", tags=["chat"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _http(exc: AgentError) -> HTTPException:
    """AgentError → HTTP error with the project's structured detail shape."""
    return HTTPException(
        status_code=exc.status_code,
        detail={"error": exc.code, "message": exc.message},
    )


def _mcp_endpoint(request: Request) -> str:
    """The MCP URL this agent must call: this server, unless overridden.

    Derived from the incoming request so a locally spawned server (tests)
    and a reverse-proxied deployment both work without configuration. The
    override, when set, is the backend origin (or a full ``.../mcp`` URL).
    """
    base = (settings.mcp_base_url or str(request.base_url)).rstrip("/")
    return base if base.endswith("/mcp") else base + "/mcp"


def _tool_calls(entries: list[dict[str, Any]]) -> list[ChatToolCall]:
    return [ChatToolCall(**tool_call_from_entry(entry)) for entry in entries]


async def _drain_turn(run: AsyncIterator[dict[str, Any]]) -> dict[str, Any]:
    """Consume a turn's events and return its ``done`` payload.

    Raises ``AgentError`` for any ``error`` event, preserving the original
    status/code so failures map to the right HTTP response.
    """
    done: dict[str, Any] | None = None
    async for event in run:
        if event.get("type") == "error":
            raise AgentError(
                int(event.get("status") or 500),
                str(event.get("error") or "agent_failed"),
                str(event.get("message") or "the assistant failed"),
            )
        if event.get("type") == "done":
            done = event
    if done is None:
        raise AgentError(502, "agent_failed", "the assistant produced no response")
    return done


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------


@router.post("/chat", response_model=ChatResponse, summary="Chat with Genie")
async def chat(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    profile: UserProfile = Depends(get_current_profile),
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    gateway: Any = Depends(get_gemini_gateway),
) -> ChatResponse:
    """Run one assistant turn.

    The Bearer token authenticating this request is also the token handed to
    the MCP server, so every tool call runs as this exact user. Failures
    return ``{"error": code, "message": ...}`` with a matching status.
    """
    try:
        conversation = resolve_conversation(db, user.id, body.conversation_id)
        done = await _drain_turn(
            run_turn(
                db=db,
                system=build_system_instruction(profile),
                token=credentials.credentials,
                conversation=conversation,
                user_text=body.message,
                gateway=gateway,
                mcp_url=_mcp_endpoint(request),
            )
        )
    except AgentError as exc:
        raise _http(exc) from exc

    return ChatResponse(
        conversation_id=done["conversation_id"],
        message=done["message"],
        tool_trace=_tool_calls(done["tool_trace"]),
        state=ChatState(**done["state"]),
        stopped_reason=done.get("stopped_reason", "completed"),
    )


@router.post("/chat/stream", summary="Chat with Genie (SSE)")
async def chat_stream(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    profile: UserProfile = Depends(get_current_profile),
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    gateway: Any = Depends(get_gemini_gateway),
) -> StreamingResponse:
    """Stream one assistant turn as Server-Sent Events.

    Events (``event:`` name, JSON in ``data:``): ``message_start``,
    ``message_delta`` (final-answer text chunks only), ``tool_start``,
    ``tool_result``, ``tool_error``, ``done`` (authoritative reply + trace +
    state) and ``error``. The last event of a successful turn is ``done``.
    """
    user_id = user.id
    token = credentials.credentials
    system = build_system_instruction(profile)

    try:
        # Validate ownership before the stream starts so a bad id is a real
        # 404 rather than an SSE event after a 200.
        if body.conversation_id:
            get_owned_conversation(db, user_id, body.conversation_id)
    except AgentError as exc:
        raise _http(exc) from exc

    mcp_url = _mcp_endpoint(request)

    async def event_source() -> AsyncIterator[str]:
        # FastAPI closes request-scoped sessions before the body is sent,
        # so the streaming generator owns its own session.
        stream_db = db_module.SessionLocal()
        try:
            conversation = resolve_conversation(stream_db, user_id, body.conversation_id)
            async for event in run_turn(
                db=stream_db,
                system=system,
                token=token,
                conversation=conversation,
                user_text=body.message,
                gateway=gateway,
                mcp_url=mcp_url,
            ):
                yield _sse(event)
        except AgentError as exc:
            yield _sse(
                {
                    "type": "error",
                    "error": exc.code,
                    "message": exc.message,
                    "status": exc.status_code,
                }
            )
        finally:
            stream_db.close()

    return StreamingResponse(event_source(), media_type="text/event-stream", headers=_SSE_HEADERS)


def _sse(event: dict[str, Any]) -> str:
    return (
        f"event: {event['type']}\n"
        f"data: {json.dumps(event, default=str, ensure_ascii=False)}\n\n"
    )


# ---------------------------------------------------------------------------
# Conversation retrieval
# ---------------------------------------------------------------------------


@router.get(
    "/conversations", response_model=ConversationListResponse, summary="My conversations"
)
def list_my_conversations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    rows = list_conversations(db, user.id)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                id=conversation.id,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
                message_count=count,
                confirmation_state=conversation.confirmation_state,
            )
            for conversation, count in rows
        ]
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetail,
    summary="One of my conversations",
)
def get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetail:
    """Full message history of an owned conversation (404 otherwise)."""
    try:
        conversation = get_owned_conversation(db, user.id, conversation_id)
    except AgentError as exc:
        raise _http(exc) from exc

    messages = [
        MessageOut(
            role=message.role,  # type: ignore[arg-type]
            content=message.content,
            tool_trace=_tool_calls(message.tool_calls or []),
            created_at=message.created_at,
        )
        for message in conversation_messages(db, conversation.id)
    ]
    return ConversationDetail(
        id=conversation.id,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        state=ChatState(**conversation_state(conversation)),
        messages=messages,
    )
