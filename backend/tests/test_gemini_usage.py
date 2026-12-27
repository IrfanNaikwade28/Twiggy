"""Token-usage logging test for the Gemini gateway (no network).

The gateway logs one ``gemini usage: ...`` record per successful API
request; the evaluation runner parses those records to estimate API cost.
The SDK client is faked so the normal suite stays offline and free.
"""

import asyncio
import logging
from types import SimpleNamespace

from app.agent.gemini import GeminiGateway, LLMEvent


def _chunk(text: str | None, usage) -> SimpleNamespace:
    parts = []
    if text:
        parts.append(SimpleNamespace(text=text, function_call=None))
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))],
        usage_metadata=usage,
        function_calls=None,
    )


class _FakeModels:
    def __init__(self, chunks):
        self._chunks = chunks

    async def generate_content_stream(self, **kwargs):
        async def gen():
            for chunk in self._chunks:
                yield chunk

        return gen()


class _FakeClient:
    def __init__(self, chunks):
        self.aio = SimpleNamespace(models=_FakeModels(chunks))


async def _run_turn(gateway: GeminiGateway) -> None:
    async for event in gateway.stream_turn(
        system="s", contents=[], tools=[]
    ):
        assert isinstance(event, LLMEvent)


def test_usage_metadata_is_logged(monkeypatch, caplog):
    from google import genai

    usage = SimpleNamespace(
        prompt_token_count=1200,
        candidates_token_count=300,
        thoughts_token_count=50,
    )
    monkeypatch.setattr(
        genai, "Client", lambda api_key: _FakeClient([_chunk(None, usage)])
    )
    gateway = GeminiGateway(api_key="test-key", model="test-model", timeout=5)

    with caplog.at_level(logging.INFO, logger="app.agent.gemini"):
        asyncio.run(_run_turn(gateway))

    record = next(
        (r for r in caplog.records if "gemini usage:" in r.getMessage()), None
    )
    assert record is not None, "no usage record was logged"
    message = record.getMessage()
    assert "model=test-model" in message
    assert "prompt_tokens=1200" in message
    # candidates (300) + thoughts (50) are billed as output.
    assert "output_tokens=350" in message


def test_missing_usage_metadata_logs_nothing(monkeypatch, caplog):
    from google import genai

    monkeypatch.setattr(
        genai, "Client", lambda api_key: _FakeClient([_chunk("hi", None)])
    )
    gateway = GeminiGateway(api_key="test-key", model="test-model", timeout=5)

    with caplog.at_level(logging.INFO, logger="app.agent.gemini"):
        asyncio.run(_run_turn(gateway))

    assert not any(
        "gemini usage:" in r.getMessage() for r in caplog.records
    )
