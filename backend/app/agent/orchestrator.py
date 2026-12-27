"""Turn orchestration: user message → Gemini ⇄ MCP tools → reply.

One user message runs as one turn:

1. fold the message into the server-side confirmation state and persist it;
2. discover the live tool set from ``/mcp`` with the user's own token and
   keep that authenticated connection open for the whole turn;
3. loop: stream one Gemini generation; when it requests function calls,
   execute them **through the MCP client** (never through commerce services
   directly), feed the real results back, repeat;
4. stop when the model produces a plain final answer, when the tool-round
   budget is exhausted, or when a failure occurs — then persist the reply
   with its tool trace. A failed turn persists a short failure reply so the
   stored history never ends on an unanswered user message.

Guarantees enforced here:

- ``place_order`` is intercepted *before* the MCP call and only executes
  when the conversation's confirmation state allows it (``guardrails``);
- every tool outcome updates the confirmation state and is committed
  immediately, so a crash mid-turn cannot leave a stale approval behind;
- a failed tool never becomes a success claim (``correct_false_success``);
- the tool-round budget bounds runaway model/tool loops.
"""

import logging
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.orm import Session

from app.agent import guardrails
from app.agent.conversation import (
    append_assistant_message,
    append_user_message,
    conversation_state,
    load_messages,
)
from app.agent.errors import AgentError
from app.agent.gemini import Generation
from app.agent.mcp_client import McpAgentClient
from app.agent.tool_adapter import (
    function_response_part,
    history_to_contents,
    model_content,
    response_content,
    to_function_declarations,
    tool_result_payload,
    truncate_payload,
    unknown_tool_payload,
)
from app.core.config import settings
from app.models import Conversation
from app.models.base import utcnow

logger = logging.getLogger(__name__)

_LIMIT_REACHED_TEXT = (
    "I hit the tool-call limit for this message before finishing. "
    "Please rephrase, or ask me about one specific step."
)


def _error_event(exc: AgentError) -> dict[str, Any]:
    return {
        "type": "error",
        "error": exc.code,
        "message": exc.message,
        "status": exc.status_code,
    }


_FAILURE_REPLY = (
    "Sorry — that turn failed before I could reply ({code}). Please try again."
)


def _persist_failure_reply(db: Session, conversation: Conversation, code: str) -> None:
    """Record an assistant reply for a failed turn.

    The user's message is committed at turn start, so without this a failed
    turn (rate limit, model outage, dead MCP server) would leave an
    unanswered user message in the stored history: broken role alternation
    and a dangling prompt for the next turn. This reply is bookkeeping for
    the conversation only — the caller still receives the original HTTP/SSE
    error, and no tool trace is claimed.
    """
    try:
        append_assistant_message(db, conversation, _FAILURE_REPLY.format(code=code), [])
    except Exception:  # never let history bookkeeping mask the real error
        db.rollback()
        logger.warning("could not persist the failure reply", exc_info=True)


async def run_turn(
    *,
    db: Session,
    system: str,
    token: str,
    conversation: Conversation,
    user_text: str,
    gateway: Any,
    mcp_url: str,
) -> AsyncIterator[dict[str, Any]]:
    """Execute one chat turn, yielding documented event dicts.

    Event types: ``message_start``, ``message_delta``, ``tool_start``,
    ``tool_result``, ``tool_error``, ``done``, ``error``. Deltas are only
    emitted for the final answer (intermediate tool-round text is buffered
    and dropped), so ``done.message`` is always the authoritative reply.
    """
    now = utcnow()
    guardrails.apply_user_message(conversation, user_text, now)
    append_user_message(db, conversation, user_text)
    db.commit()

    yield {"type": "message_start", "conversation_id": conversation.id}

    # One authenticated MCP connection for the whole turn. Discovery happens
    # before the first model call so a dead MCP server fails fast with a
    # stable code instead of a fabricated answer.
    failed_code: str | None = None
    try:
        async with McpAgentClient(mcp_url, token) as mcp:
            mcp_tools = await mcp.list_tools()
            async for event in _run_with_tools(
                mcp=mcp,
                mcp_tools=mcp_tools,
                db=db,
                system=system,
                conversation=conversation,
                gateway=gateway,
            ):
                if event.get("type") == "error" and failed_code is None:
                    failed_code = str(event.get("error") or "agent_failed")
                    _persist_failure_reply(db, conversation, failed_code)
                yield event
    except AgentError as exc:
        logger.warning("Turn failed: %s", exc.code)
        if failed_code is None:
            _persist_failure_reply(db, conversation, exc.code)
        yield _error_event(exc)


async def _run_with_tools(
    *,
    mcp: McpAgentClient,
    mcp_tools: list[Any],
    db: Session,
    system: str,
    conversation: Conversation,
    gateway: Any,
) -> AsyncIterator[dict[str, Any]]:
    declarations = to_function_declarations(mcp_tools)
    known_tools = {t.name for t in mcp_tools}

    history = load_messages(db, conversation.id, settings.chat_history_max_messages)
    contents = history_to_contents(history)

    trace: list[dict[str, Any]] = []
    max_rounds = settings.agent_max_tool_rounds
    rounds_used = 0
    final_text = ""
    stopped_reason = "completed"

    while True:
        # --- one Gemini generation -------------------------------------
        generation: Generation | None = None
        buffered: list[str] = []
        try:
            async for event in gateway.stream_turn(
                system=system, contents=contents, tools=declarations
            ):
                if event.kind == "delta":
                    buffered.append(event.text)
                elif event.kind == "result":
                    generation = event.generation
        except AgentError as exc:
            logger.warning("Gemini turn failed: %s", exc.code)
            yield _error_event(exc)
            return

        if generation is None:
            yield _error_event(
                AgentError(502, "gemini_unavailable", "the AI service is unavailable")
            )
            return

        if not generation.function_calls:
            # Final answer: stream the buffered chunks, then finish.
            final_text = generation.text or ""
            for chunk in buffered:
                if chunk:
                    yield {"type": "message_delta", "text": chunk}
            break

        if rounds_used >= max_rounds:
            # The model still wants tools after the budget: stop, never loop.
            stopped_reason = "max_tool_rounds"
            final_text = generation.text or _LIMIT_REACHED_TEXT
            logger.warning("Tool-round budget exhausted after %s rounds", rounds_used)
            break

        # --- execute one tool round ------------------------------------
        round_no = rounds_used + 1
        # Intermediate text (written before calls) is context for the model
        # only; it is neither streamed nor stored as the reply.
        contents.append(model_content(generation.text, generation.function_calls))
        response_parts = []

        for call in generation.function_calls:
            call_id = call.id or f"{call.name}:{len(trace)}"
            yield {
                "type": "tool_start",
                "round": round_no,
                "id": call_id,
                "name": call.name,
                "arguments": dict(call.args or {}),
            }

            payload = await _execute_call(
                mcp=mcp,
                conversation=conversation,
                db=db,
                name=call.name,
                args=dict(call.args or {}),
                known_tools=known_tools,
            )

            entry = {
                "round": round_no,
                "id": call_id,
                "name": call.name,
                "arguments": dict(call.args or {}),
                "thought_signature": call.thought_signature,
                "payload": payload,
            }
            trace.append(entry)
            guardrails.note_tool_outcome(conversation, call.name, payload, utcnow())
            db.commit()  # per-tool state commit: invalidation survives crashes

            yield {
                "type": "tool_error" if payload.get("is_error") else "tool_result",
                "round": round_no,
                "id": call_id,
                "name": call.name,
                "payload": payload,
            }
            response_parts.append(
                function_response_part(call.id, call.name, truncate_payload(payload))
            )

        contents.append(response_content(response_parts))
        rounds_used = round_no

    # --- persist and finish --------------------------------------------
    final_text = guardrails.correct_false_success(final_text, trace)
    append_assistant_message(db, conversation, final_text, trace)
    if stopped_reason != "completed":
        logger.info("Turn stopped early: %s", stopped_reason)

    yield {
        "type": "done",
        "conversation_id": conversation.id,
        "message": final_text,
        "tool_trace": [dict(entry) for entry in trace],
        "state": conversation_state(conversation),
        "stopped_reason": stopped_reason,
    }


async def _execute_call(
    *,
    mcp: McpAgentClient,
    conversation: Conversation,
    db: Session,
    name: str,
    args: dict[str, Any],
    known_tools: set[str],
) -> dict[str, Any]:
    """Run one function call through the MCP client (or block it).

    Raises ``AgentError`` only for transport-level failures; business
    failures come back as ``is_error`` payloads for the model to explain.
    """
    now = utcnow()

    if name == "place_order":
        code = guardrails.check_place_allowed(conversation, args, now)
        if code is not None:
            if code == "confirmation_expired":
                guardrails.invalidate(conversation)
                db.commit()
            logger.info("place_order blocked by guardrail: %s", code)
            return guardrails.blocked_payload(code)
    elif name not in known_tools:
        return unknown_tool_payload(name)

    raw = await mcp.call_tool(name, args)
    return tool_result_payload(name, raw)


__all__ = ["run_turn"]
