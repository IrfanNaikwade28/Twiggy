"""Genie agent package: Gemini integration, MCP bridge, orchestration.

The gateway factory is a FastAPI dependency so tests can swap in a scripted
fake (``app.dependency_overrides[get_gemini_gateway]``) without any paid API
calls. Constructing a gateway is cheap — the SDK client is created lazily
on first use — so no caching is needed and configuration changes are always
picked up.
"""

from app.agent.gemini import GeminiGateway
from app.core.config import settings


def get_gemini_gateway() -> GeminiGateway:
    """The configured Gemini gateway."""
    return GeminiGateway(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        temperature=settings.gemini_temperature,
        timeout=settings.agent_request_timeout,
    )


__all__ = ["get_gemini_gateway"]
