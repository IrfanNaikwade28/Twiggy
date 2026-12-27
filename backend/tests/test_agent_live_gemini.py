"""Live Gemini integration test — clearly separated from the deterministic
suite.

The normal suite never calls the paid API (``conftest.py`` forces
``GEMINI_API_KEY`` empty unless ``LIVE_GEMINI`` is set). To run this test
against the real API with the key configured in ``backend/.env``:

    LIVE_GEMINI=1 python3 -m pytest tests/test_agent_live_gemini.py -q

Report its result separately from the rest of the suite.
"""

import asyncio
import os

import pytest

from app.agent.errors import AgentError
from app.agent.gemini import GeminiGateway, LLMEvent
from app.agent.tool_adapter import MCPToolInfo, text_part, to_function_declarations
from app.core.config import settings

RUN_LIVE = bool(os.environ.get("LIVE_GEMINI"))

pytestmark = pytest.mark.skipif(
    not RUN_LIVE,
    reason="live Gemini test: run with LIVE_GEMINI=1 (uses GEMINI_API_KEY)",
)


def _gateway() -> GeminiGateway:
    if not settings.gemini_api_key:
        pytest.skip("GEMINI_API_KEY is not configured")
    return GeminiGateway(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        temperature=0.0,
        timeout=60.0,
    )


async def _collect(gateway: GeminiGateway, **kwargs):
    """Run one model turn; returns (streamed_text, final_generation)."""
    streamed: list[str] = []
    final = None
    async for event in gateway.stream_turn(**kwargs):
        assert isinstance(event, LLMEvent)
        if event.kind == "delta":
            streamed.append(event.text)
        elif event.kind == "result":
            final = event.generation
    assert final is not None, "gateway produced no final result"
    return "".join(streamed), final


def _user(message: str):
    from google.genai import types

    return types.Content(role="user", parts=[text_part(message)])


def test_live_gemini_text_reply_and_function_calling():
    """One clearly identified live run: streaming text + function calling.

    Uses the configured model and a harmless synthetic tool (no commerce
    side effects). Asserts the SDK contract our orchestrator depends on:
    delta events, a final result, and a parsed function call with arguments.
    """
    gateway = _gateway()

    # 1) Streaming plain text.
    streamed, generation = asyncio.run(
        _collect(
            gateway,
            system="You are a test bot. Reply with exactly one word: OK",
            contents=[_user("Say OK.")],
            tools=[],
        )
    )
    assert generation.text, "empty text generation from the live API"
    assert "ok" in generation.text.lower()
    assert streamed == generation.text, "deltas must concatenate to the final text"
    assert generation.function_calls == []

    # 2) Function calling with a JSON-Schema tool declaration.
    _, generation = asyncio.run(
        _collect(
            gateway,
            system=(
                "You must call the get_weather tool for any weather question. "
                "Never answer from memory."
            ),
            contents=[_user("What is the weather in Pune? Use the tool.")],
            tools=to_function_declarations(
                [
                    MCPToolInfo(
                        name="get_weather",
                        description="Get the current weather for a city.",
                        input_schema={
                            "type": "object",
                            "properties": {"city": {"type": "string"}},
                            "required": ["city"],
                        },
                    )
                ]
            ),
        )
    )
    assert generation.function_calls, (
        f"expected a function call, got text: {generation.text!r}"
    )
    call = generation.function_calls[0]
    assert call.name == "get_weather"
    assert call.args.get("city"), call.args


def test_live_gemini_surfaces_auth_failure_as_agent_error():
    """A bad key must map to a stable AgentError, never leak SDK internals."""
    gateway = GeminiGateway(api_key="invalid-key-for-this-test", model=settings.gemini_model, timeout=30.0)
    with pytest.raises(AgentError) as exc:
        asyncio.run(
            _collect(
                gateway,
                system="test",
                contents=[_user("hi")],
                tools=[],
            )
        )
    assert exc.value.code in {"gemini_unavailable", "gemini_rate_limited"}
    assert "invalid-key-for-this-test" not in exc.value.message
    assert "Traceback" not in exc.value.message
