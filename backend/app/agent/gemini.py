"""Gemini integration for the Genie agent.

A thin, testable wrapper around the official ``google-genai`` SDK:

- converts our internal representation (``Generation``) to/from SDK types;
- exposes a single async streaming entry point, ``stream_turn``;
- maps every SDK/network failure onto ``AgentError`` with a stable code so
  the API layer can report it without leaking internals or the API key.

Tests inject a fake object with the same ``stream_turn`` method — no paid
API calls are needed for the automated suite.
"""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.agent.errors import AgentError

logger = logging.getLogger(__name__)


@dataclass
class FunctionCallRequest:
    """One function call requested by the model.

    ``thought_signature`` is the opaque per-call signature Gemini 3.x
    attaches to function-call parts; the API rejects requests that replay a
    call without it, so it is carried through the whole turn and stored with
    the tool trace for later history replays.
    """

    id: str | None
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    thought_signature: str | None = None


@dataclass
class Generation:
    """One complete model turn: optional text plus optional tool calls."""

    text: str = ""
    function_calls: list[FunctionCallRequest] = field(default_factory=list)


@dataclass
class LLMEvent:
    """``kind`` is ``delta`` (streamed text chunk) or ``result`` (final)."""

    kind: str
    text: str = ""
    generation: Generation | None = None


class GeminiGateway:
    """Streams one model turn, yielding text deltas then a final result."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        temperature: float = 0.4,
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.timeout = timeout

    async def stream_turn(
        self,
        *,
        system: str,
        contents: list[Any],
        tools: list[Any],
    ) -> AsyncIterator[LLMEvent]:
        """Yield ``delta`` events for text, then one ``result`` event.

        Raises ``AgentError`` for a missing key, rate limits, timeouts and
        upstream failures — never with SDK internals in the message.
        """
        if not self.api_key:
            raise AgentError(
                503,
                "gemini_not_configured",
                "the AI service is not configured (missing API key)",
            )

        # Imported lazily so tests never need the SDK to import our modules.
        from google import genai
        from google.genai import errors as genai_errors
        from google.genai import types

        try:
            client = genai.Client(api_key=self.api_key)
            config = types.GenerateContentConfig(
                system_instruction=system,
                tools=[types.Tool(function_declarations=tools)] if tools else None,
                temperature=self.temperature,
            )
            # The async streaming API is a coroutine that resolves to an
            # async iterator — await it before iterating.
            stream = await client.aio.models.generate_content_stream(
                model=self.model, contents=contents, config=config
            )
            text_parts: list[str] = []
            calls: dict[str, FunctionCallRequest] = {}
            call_order: list[str] = []
            usage: Any = None

            # asyncio.timeout (3.11+) wraps the loop so text deltas can be
            # yielded as they arrive while still bounding the whole turn.
            async with asyncio.timeout(self.timeout):
                async for chunk in stream:
                    chunk_usage = getattr(chunk, "usage_metadata", None)
                    if chunk_usage is not None:
                        usage = chunk_usage  # usually on the final chunk
                    for part in _text_parts_of(chunk):
                        text_parts.append(part)
                        yield LLMEvent(kind="delta", text=part)
                    for fc in _function_calls_from_chunk(chunk):
                        key = fc.id or f"{fc.name}:{len(call_order)}"
                        if key in calls:
                            calls[key].args.update(fc.args)
                            calls[key].thought_signature = (
                                calls[key].thought_signature or fc.thought_signature
                            )
                        else:
                            calls[key] = fc
                            call_order.append(key)

            _log_usage(self.model, usage)
            generation = Generation(
                text="".join(text_parts),
                function_calls=[calls[k] for k in call_order],
            )
            yield LLMEvent(kind="result", generation=generation)
        except AgentError:
            raise
        except genai_errors.APIError as exc:
            status = _status_for_api_error(exc)
            code = "gemini_rate_limited" if status == 429 else "gemini_unavailable"
            message = (
                "the AI service is rate limiting requests, please retry shortly"
                if status == 429
                else "the AI service is temporarily unavailable"
            )
            # Server-side log only (never returned to clients): Google's error
            # text explains the 4xx/5xx; it contains no credentials.
            logger.warning(
                "Gemini API error: status=%s message=%s",
                status,
                str(getattr(exc, "message", exc))[:300],
            )
            raise AgentError(status, code, message) from exc
        except (asyncio.TimeoutError, TimeoutError) as exc:
            logger.warning("Gemini request timed out after %ss", self.timeout)
            raise AgentError(
                504, "gemini_timeout", "the AI service timed out, please retry"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - classified, never leaked
            logger.warning("Gemini call failed: %s", type(exc).__name__)
            raise AgentError(
                502, "gemini_unavailable", "the AI service is temporarily unavailable"
            ) from exc


def _status_for_api_error(exc: Any) -> int:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    return 500


def _log_usage(model: str, usage: Any) -> None:
    """Log the token usage of one successful API request.

    Streaming responses carry ``usage_metadata`` (typically only on the
    final chunk). The records are additive observability: the evaluation
    runner (``scripts/evaluate.py``) counts them to estimate API cost, and
    nothing in the request path depends on them. ``output_tokens`` folds in
    thought tokens, which Gemini bills as output.
    """
    if usage is None:
        return
    prompt = getattr(usage, "prompt_token_count", None) or 0
    candidates = getattr(usage, "candidates_token_count", None) or 0
    thoughts = getattr(usage, "thoughts_token_count", None) or 0
    logger.info(
        "gemini usage: model=%s prompt_tokens=%d output_tokens=%d",
        model,
        prompt,
        candidates + thoughts,
    )


def _text_parts_of(chunk: Any) -> list[str]:
    """Text pieces of one streamed chunk.

    Reads parts directly instead of ``chunk.text``, which warns whenever a
    chunk also carries function-call parts.
    """
    candidates = getattr(chunk, "candidates", None) or []
    if not candidates:
        return []
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    return [part.text for part in parts if getattr(part, "text", None)]


def _signature_as_str(signature: Any) -> str | None:
    """Normalize a thought signature to a JSON-safe base64 string.

    The SDK exposes signatures as ``bytes``; the trace is stored as JSON and
    replayed from the database, so the base64 form (which the SDK's own
    validator decodes back to the original bytes) is used everywhere.
    """
    if signature is None:
        return None
    if isinstance(signature, (bytes, bytearray)):
        return base64.b64encode(bytes(signature)).decode("ascii")
    return str(signature)


def _function_calls_from_chunk(chunk: Any) -> list[FunctionCallRequest]:
    """Extract complete function calls (with their thought signature) from a
    streamed response chunk.

    The signature lives on the ``Part``, not on the ``FunctionCall`` itself,
    so the content parts are read directly; ``chunk.function_calls`` is only
    a fallback when a chunk exposes no parts.
    """
    candidates = getattr(chunk, "candidates", None) or []
    content = getattr(candidates[0], "content", None) if candidates else None
    parts = getattr(content, "parts", None) or []

    found: list[FunctionCallRequest] = []
    for part in parts:
        fc = getattr(part, "function_call", None)
        name = getattr(fc, "name", None)
        if not name:
            continue
        args = getattr(fc, "args", None) or {}
        found.append(
            FunctionCallRequest(
                id=getattr(fc, "id", None),
                name=name,
                args=dict(args),
                thought_signature=_signature_as_str(
                    getattr(part, "thought_signature", None)
                ),
            )
        )
    if found:
        return found

    for fc in getattr(chunk, "function_calls", None) or []:
        name = getattr(fc, "name", None)
        if not name:
            continue
        args = getattr(fc, "args", None) or {}
        found.append(
            FunctionCallRequest(id=getattr(fc, "id", None), name=name, args=dict(args))
        )
    return found
