"""Scripted Gemini stand-in for deterministic agent tests.

``FakeGemini`` implements the exact ``stream_turn`` contract of
``GeminiGateway``, so the real orchestrator, MCP bridge and chat endpoints
run unmodified — only the model is scripted. The normal suite therefore
makes **no paid API calls**.

A script is a list of steps, consumed one per model call:

- ``Generation`` — a scripted reply (text and/or function calls);
- a callable ``(contents) -> Generation`` — a reply computed from what the
  model has seen so far (e.g. echo the confirmation_id of the latest
  ``preview_order`` response);
- an ``AgentError`` — a simulated Gemini outage.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

from app.agent.errors import AgentError
from app.agent.gemini import FunctionCallRequest, Generation, LLMEvent


def text(value: str) -> Generation:
    """A final, text-only model turn."""
    return Generation(text=value)


def call(
    name: str, args: dict[str, Any] | None = None, id: str | None = None
) -> FunctionCallRequest:
    return FunctionCallRequest(id=id or f"call-{name}", name=name, args=dict(args or {}))


def calls(*requests: FunctionCallRequest) -> Generation:
    """A model turn that requests one or more function calls."""
    return Generation(text="", function_calls=list(requests))


def reply(value: str, *requests: FunctionCallRequest) -> Generation:
    """A model turn with both text and function calls."""
    return Generation(text=value, function_calls=list(requests))


def last_response(contents: list[Any], name: str) -> dict[str, Any] | None:
    """The most recent function response for ``name`` in the model's view.

    Lets a scripted step react to real tool output (e.g. fetch the
    confirmation_id that ``preview_order`` actually returned).
    """
    for content in reversed(contents):
        if getattr(content, "role", None) != "user":
            continue
        for part in getattr(content, "parts", None) or []:
            response = getattr(part, "function_response", None)
            if response is not None and getattr(response, "name", None) == name:
                return dict(response.response or {})
    return None


class FakeGemini:
    """Scripted gateway with the same interface as ``GeminiGateway``."""

    def __init__(self, script: list[Any] | None = None) -> None:
        self.script: list[Any] = list(script or [])
        # One record per stream_turn invocation: {"system", "contents", "tools"}.
        self.calls: list[dict[str, Any]] = []

    async def stream_turn(
        self, *, system: str, contents: list[Any], tools: list[Any]
    ) -> AsyncIterator[LLMEvent]:
        self.calls.append(
            {"system": system, "contents": list(contents), "tools": list(tools)}
        )
        if not self.script:
            raise AssertionError(
                "FakeGemini script exhausted: the agent made more model calls "
                f"than scripted (call #{len(self.calls)})"
            )
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            step = step(contents)
        if not isinstance(step, Generation):
            raise AssertionError(f"bad FakeGemini step: {step!r}")

        # Stream the final answer in two chunks, then the result — mirroring
        # the real gateway's delta-then-result contract.
        if step.text:
            midpoint = max(1, len(step.text) // 2)
            yield LLMEvent(kind="delta", text=step.text[:midpoint])
            yield LLMEvent(kind="delta", text=step.text[midpoint:])
        yield LLMEvent(kind="result", generation=step)


@contextmanager
def use_fake_gateway(fake: FakeGemini) -> Iterator[FakeGemini]:
    """Route the app's Gemini dependency to ``fake`` for one test."""
    from app.agent import get_gemini_gateway
    from app.main import app

    app.dependency_overrides[get_gemini_gateway] = lambda: fake
    try:
        yield fake
    finally:
        app.dependency_overrides.pop(get_gemini_gateway, None)
