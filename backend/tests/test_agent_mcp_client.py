"""MCP client tests: the agent's own client against the live ``/mcp``.

Unlike the in-process shortcuts, these exercise the exact path the agent
uses: ``McpAgentClient`` → official SDK Streamable HTTP client → real
server → real database, authenticated with a real Bearer token.
"""

import asyncio
import socket

import pytest

from app.agent.errors import AgentError
from app.agent.mcp_client import McpAgentClient
from app.services import auth as auth_service

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "update_cart_item",
    "remove_from_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def make_token(db_session) -> str:
    return auth_service.create_eval_user(
        db_session, diet="veg", allergens=[], city="Bengaluru", budget=500
    )


def dead_url() -> str:
    """A localhost URL whose port nothing listens on."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return f"http://127.0.0.1:{port}/mcp"


def test_list_tools_discovers_all_tools(live_base_url, db_session):
    token = make_token(db_session)

    async def run():
        async with McpAgentClient(live_base_url + "/mcp", token) as client:
            return await client.list_tools()

    tools = asyncio.run(run())
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.description, f"{tool.name} has no description"
        assert tool.input_schema.get("type") == "object"
        assert "properties" in tool.input_schema
    place = next(t for t in tools if t.name == "place_order")
    assert place.input_schema["required"] == ["confirmation_id"]


def test_call_tool_executes_as_the_authenticated_user(live_base_url, db_session):
    token = make_token(db_session)

    async def run():
        async with McpAgentClient(live_base_url + "/mcp", token) as client:
            return await client.call_tool("view_cart", {})

    result = asyncio.run(run())
    assert result.is_error is False
    # Eval user starts with an empty cart: the result is that user's cart,
    # proving identity flowed from the token, not from any argument.
    assert result.structured_content["items"] == []
    assert result.structured_content["subtotal"] == 0


def test_call_tool_business_failure_is_a_result_not_an_exception(
    live_base_url, db_session
):
    token = make_token(db_session)

    async def run():
        async with McpAgentClient(live_base_url + "/mcp", token) as client:
            return await client.call_tool("place_order", {"confirmation_id": "nope"})

    result = asyncio.run(run())
    assert result.is_error is True
    assert "invalid_confirmation" in result.content[0].text


def test_invalid_token_is_rejected_with_stable_code(live_base_url):
    with pytest.raises(AgentError) as exc:
        asyncio.run(_list_tools_with("definitely-not-a-valid-token", live_base_url))
    assert exc.value.code == "mcp_unauthorized"
    assert exc.value.status_code == 401
    # The token itself never appears in the message.
    assert "definitely-not-a-valid-token" not in exc.value.message


async def _list_tools_with(token: str, base_url: str):
    async with McpAgentClient(base_url + "/mcp", token) as client:
        return await client.list_tools()


def test_unavailable_server_maps_to_mcp_unavailable():
    with pytest.raises(AgentError) as exc:
        asyncio.run(_list_tools_with("any-token", dead_url()))
    assert exc.value.code == "mcp_unavailable"
    assert exc.value.status_code == 502
    # No SDK internals or tracebacks leak to the caller.
    assert "Traceback" not in exc.value.message


def test_client_cannot_be_used_after_exit(live_base_url, db_session):
    token = make_token(db_session)

    async def run():
        client = McpAgentClient(live_base_url + "/mcp", token)
        async with client:
            pass
        await client.list_tools()  # must fail cleanly, not hang

    with pytest.raises(AgentError) as exc:
        asyncio.run(run())
    assert exc.value.code == "mcp_unavailable"
