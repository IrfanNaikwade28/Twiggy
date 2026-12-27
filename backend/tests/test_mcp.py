"""Phase 4: remote MCP server compatibility tests.

Every test drives the *real* server over HTTP with the official MCP Python
SDK client (``mcp.Client`` on the Streamable HTTP transport) — no in-process
shortcuts — so initialization, protocol negotiation, tool schemas,
authentication and error handling are exercised exactly as a third-party MCP
host would see them. ``test_raw_json_rpc_initialize_over_http`` additionally
speaks the wire protocol with a plain HTTP client.

SQLite note: sessions use separate connections (see ``conftest.py``), so
changes made through ``db_session`` are committed *before* any MCP call —
the same discipline PostgreSQL requires. The concurrency test therefore
only issues read-only tool calls while both users are connected.
"""

import asyncio
import json
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.client.oauth._bearer import BearerAuth
from sqlalchemy import func, select

from app.models import Order
from app.services import auth as auth_service
from app.services import orders as orders_service
from helpers import (
    EGG_DISH,
    JAIN_DISH,
    OPEN_RESTAURANT,
    PEANUT_JAIN_DISH,
    VEG_DISH,
    set_dish_price,
    set_profile_coords,
)
from live_server import start_server, stop_server

TOOL_NAMES = {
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

# The eight tool names the challenge requires by name; every one of them must
# exist (the two cart-editing tools are additions for the mandatory "support
# changes to existing cart items" agent requirement).
CHALLENGE_TOOL_NAMES = TOOL_NAMES - {"update_cart_item", "remove_from_cart"}

# --- fixtures ---------------------------------------------------------------


@pytest.fixture(scope="module")
def mcp_url(test_session_factory, api_seed) -> str:
    """A live ``/mcp`` endpoint backed by the test database.

    MCP tools have no FastAPI dependency injection, so the session factory
    they open sessions from is pointed at the test engine for the lifetime of
    this module and restored afterwards.
    """
    from app.core import db as db_module
    from app.main import app

    original = db_module.SessionLocal
    db_module.SessionLocal = test_session_factory
    server, thread, base_url = start_server(app)
    try:
        yield base_url + "/mcp"
    finally:
        stop_server(server, thread)
        db_module.SessionLocal = original


# --- helpers ----------------------------------------------------------------


def make_user(
    db,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 1000,
) -> str:
    """A fresh authenticated user through the existing auth service."""
    return auth_service.create_eval_user(
        db, diet=diet, allergens=allergens or [], city=city, budget=budget
    )


def user_id(db, token: str) -> int:
    return auth_service.authenticate(db, token).id


async def call(url: str, token: str, name: str, args: dict[str, Any]):
    """One tool call through a fresh official-client session."""
    async with Client(url, auth=BearerAuth(token)) as client:
        return await client.call_tool(name, args)


def run(coro):
    return asyncio.run(coro)


def error_text(result) -> str:
    assert result.is_error, f"expected a tool error, got {result.structured_content}"
    return result.content[0].text


def error_payload(result) -> dict:
    """The machine-readable JSON payload of a failed tool call.

    The SDK prefixes deliberate ``ToolError`` messages with
    ``Error executing tool <name>: ``; everything after it is ours.
    """
    text = error_text(result)
    payload = text.split(": ", 1)[-1]
    assert payload.startswith("{"), text
    return json.loads(payload)


def initialize_payload() -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "twiggy-raw-test", "version": "0.0.0"},
        },
    }


def raw_headers(token: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return headers


# --- 1-2: initialization, negotiation, discovery ----------------------------


def test_initialize_and_protocol_negotiation(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            return (
                client.server_info,
                client.protocol_version,
                client.server_capabilities,
                client.instructions,
            )

    info, protocol_version, capabilities, instructions = run(scenario())

    assert info.name == "twiggy-genie"
    assert info.version
    assert protocol_version  # a version was negotiated with the server
    assert capabilities.tools is not None
    assert isinstance(instructions, str) and "place_order" in instructions


def test_list_tools_exposes_all_tools_with_schemas(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            return await client.list_tools()

    tools = {tool.name: tool for tool in run(scenario()).tools}

    assert set(tools) == TOOL_NAMES
    assert CHALLENGE_TOOL_NAMES <= set(tools)  # the eight required by name
    for name, tool in tools.items():
        assert tool.description and len(tool.description) > 60, name
        assert tool.input_schema["type"] == "object", name
        assert tool.output_schema is not None, name
        assert tool.output_schema["type"] == "object", name
        # Identity is never a tool argument, and the injected Context is not
        # part of the published schema.
        assert "ctx" not in tool.input_schema["properties"], name
        assert "user_id" not in tool.input_schema["properties"], name

    # place_order accepts the confirmation id and nothing else.
    assert set(tools["place_order"].input_schema["properties"]) == {
        "confirmation_id"
    }

    # search_restaurants: typed, constrained, documented filters.
    props = tools["search_restaurants"].input_schema["properties"]
    assert props["city"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "description" in props["city"]
    assert props["open_only"]["type"] == "boolean"
    assert props["open_only"]["default"] is False
    assert props["open_only"]["description"]
    assert props["page"]["type"] == "integer"
    assert props["page"]["minimum"] == 1
    assert props["page_size"]["maximum"] == 50
    assert props["price_band"]["anyOf"][0] == {"maximum": 4, "minimum": 1, "type": "integer"}

    # get_menu / track_order / cancel_order argument shapes.
    assert set(tools["get_menu"].input_schema["properties"]) == {
        "restaurant_id",
        "diet",
        "exclude_allergens",
        "min_price",
        "max_price",
    }
    assert tools["track_order"].input_schema["properties"]["order_id"]["type"] == "integer"
    assert tools["add_to_cart"].input_schema["properties"]["quantity"]["minimum"] == 1
    assert tools["add_to_cart"].input_schema["properties"]["quantity"]["maximum"] == 99


# --- the tool flows ---------------------------------------------------------


def test_search_restaurants(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            first = await client.call_tool(
                "search_restaurants",
                {"city": "Bengaluru", "open_only": True, "page_size": 5},
            )
            second = await client.call_tool(
                "search_restaurants", {"cuisine": "Chinese", "page": 1}
            )
            return first, second

    first, second = run(scenario())
    assert not first.is_error and not second.is_error

    data = first.structured_content
    assert data["page"] == 1 and data["page_size"] == 5
    assert 0 < len(data["items"]) <= 5
    assert data["total"] >= len(data["items"])

    card = data["items"][0]
    for key in (
        "id",
        "name",
        "city",
        "cuisine",
        "description",
        "rating",
        "price_band",
        "is_open",
        "open_hours",
        "eta",
    ):
        assert key in card
    assert card["id"].startswith("R")
    assert card["city"] == "Bengaluru"
    assert card["is_open"] is True
    # No delivery coordinates on this profile: the ETA is honestly unknown
    # rather than invented.
    assert card["eta"]["available"] is False
    assert card["eta"]["eta_minutes"] is None

    chinese = second.structured_content
    assert chinese["items"]
    assert {item["cuisine"] for item in chinese["items"]} <= {"Chinese"}


def test_get_menu(mcp_url, db_session):
    token = make_user(db_session, diet="jain", allergens=["peanut"])

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            menu = await client.call_tool("get_menu", {"restaurant_id": "R001"})
            wider = await client.call_tool(
                "get_menu", {"restaurant_id": "R001", "diet": "veg"}
            )
            missing = await client.call_tool(
                "get_menu", {"restaurant_id": "R999"}
            )
            return menu, wider, missing

    menu, wider, missing = run(scenario())
    assert not menu.is_error

    data = menu.structured_content
    assert data["restaurant"]["id"] == "R001"
    assert data["total"] == len(data["dishes"])

    ids = {dish["id"] for dish in data["dishes"]}
    assert JAIN_DISH in ids  # jain-friendly, allowed by the profile diet
    assert PEANUT_JAIN_DISH not in ids  # profile allergen is always excluded
    assert VEG_DISH not in ids  # not jain-friendly (profile diet default)
    assert EGG_DISH not in ids  # another restaurant's dish
    for dish in data["dishes"]:
        for key in (
            "id",
            "name",
            "price",
            "veg_type",
            "jain_friendly",
            "spice_level",
            "allergens",
            "prep_minutes",
            "rating",
        ):
            assert key in dish

    # An explicit diet widens the diet filter but never the allergen filter.
    wider_ids = {dish["id"] for dish in wider.structured_content["dishes"]}
    assert VEG_DISH in wider_ids
    assert PEANUT_JAIN_DISH not in wider_ids

    payload = error_payload(missing)
    assert payload["error"] == "restaurant_not_found"
    assert payload["status_code"] == 404


def test_add_to_cart(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            added = await client.call_tool(
                "add_to_cart", {"dish_id": VEG_DISH, "quantity": 2}
            )
            again = await client.call_tool(
                "add_to_cart", {"dish_id": VEG_DISH, "quantity": 1}
            )
            return added, again

    added, again = run(scenario())
    assert not added.is_error

    data = added.structured_content
    assert data["restaurant"]["id"] == OPEN_RESTAURANT
    assert data["item_count"] == 2
    line = data["items"][0]
    assert line["dish_id"] == VEG_DISH
    assert line["quantity"] == 2
    assert data["subtotal"] == pytest.approx(round(line["unit_price"] * 2, 2))

    # Existing quantities are increased, not duplicated.
    assert again.structured_content["item_count"] == 3


def test_update_cart_item_sets_absolute_quantity(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool(
                "add_to_cart", {"dish_id": VEG_DISH, "quantity": 2}
            )
            updated = await client.call_tool(
                "update_cart_item", {"dish_id": VEG_DISH, "quantity": 5}
            )
            missing = await client.call_tool(
                "update_cart_item", {"dish_id": "D9999", "quantity": 2}
            )
            return updated, missing

    updated, missing = run(scenario())
    assert not updated.is_error

    data = updated.structured_content
    assert data["item_count"] == 5
    assert data["items"][0]["quantity"] == 5
    assert data["subtotal"] == pytest.approx(
        round(data["items"][0]["unit_price"] * 5, 2)
    )

    payload = error_payload(missing)
    assert payload["error"] == "cart_item_not_found"
    assert payload["status_code"] == 404


def test_remove_from_cart_empties_the_cart(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool(
                "add_to_cart", {"dish_id": VEG_DISH, "quantity": 2}
            )
            removed = await client.call_tool(
                "remove_from_cart", {"dish_id": VEG_DISH}
            )
            again = await client.call_tool(
                "remove_from_cart", {"dish_id": VEG_DISH}
            )
            return removed, again

    removed, again = run(scenario())
    assert not removed.is_error

    data = removed.structured_content
    assert data["items"] == []
    assert data["subtotal"] == 0
    assert data["item_count"] == 0
    assert data["restaurant"] is None

    # Removing what is not there is a structured404, not a crash.
    payload = error_payload(again)
    assert payload["error"] == "cart_item_not_found"
    assert payload["status_code"] == 404


def test_view_cart(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            empty = await client.call_tool("view_cart", {})
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            filled = await client.call_tool("view_cart", {})
            return empty, filled

    empty, filled = run(scenario())

    assert empty.structured_content["items"] == []
    assert empty.structured_content["subtotal"] == 0
    assert empty.structured_content["item_count"] == 0

    data = filled.structured_content
    assert data["restaurant"]["id"] == OPEN_RESTAURANT
    assert data["item_count"] == 1
    item = data["items"][0]
    assert item["dish_id"] == VEG_DISH
    assert item["name"]
    assert item["quantity"] == 1
    assert item["unit_price"] > 0
    assert data["subtotal"] == pytest.approx(item["line_total"])
    assert "eta" in data


def test_preview_order_never_places_an_order(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            return await client.call_tool("preview_order", {})

    preview = run(scenario())
    assert not preview.is_error

    data = preview.structured_content
    assert data["confirmation_id"]
    assert data["expires_at"]
    assert data["requires_extra_confirmation"] is False
    assert data["restaurant"]["id"] == OPEN_RESTAURANT
    assert data["item_count"] == 1
    assert data["subtotal"] == pytest.approx(data["items"][0]["line_total"])
    assert set(data["eta"]) >= {"available", "eta_minutes", "prep_minutes"}

    # Nothing was ordered: the confirmation only enables a separate call.
    orders = orders_service.list_orders(db_session, user_id(db_session, token))
    assert orders == []


def test_place_order_with_the_returned_confirmation_id(mcp_url, db_session):
    token = make_user(db_session)
    set_profile_coords(db_session, token, 13.0, 77.6)  # commit before MCP calls

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool(
                "add_to_cart", {"dish_id": VEG_DISH, "quantity": 2}
            )
            preview = (await client.call_tool("preview_order", {})).structured_content
            placed = await client.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            return preview, placed

    preview, placed = run(scenario())
    assert not placed.is_error

    order = placed.structured_content
    assert order["id"] > 0
    assert order["order_number"].startswith("TG-")
    assert order["status"] == "PLACED"
    assert order["total"] == pytest.approx(preview["subtotal"])
    assert order["eta_minutes"] is not None and order["eta_minutes"] > 0
    assert order["items"][0]["dish_id"] == VEG_DISH
    assert order["restaurant_id"] == OPEN_RESTAURANT


def test_track_order(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            preview = (await client.call_tool("preview_order", {})).structured_content
            placed = await client.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            order_id = placed.structured_content["id"]
            tracked = await client.call_tool("track_order", {"order_id": order_id})
            return order_id, tracked

    order_id, tracked = run(scenario())
    assert not tracked.is_error

    data = tracked.structured_content
    assert data["id"] == order_id
    assert data["status"] in {
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    }
    assert data["placed_at"]
    assert data["total"] > 0
    assert data["items"]


def test_cancel_order(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            preview = (await client.call_tool("preview_order", {})).structured_content
            placed = await client.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            order_id = placed.structured_content["id"]
            cancelled = await client.call_tool(
                "cancel_order", {"order_id": order_id}
            )
            return order_id, cancelled

    order_id, cancelled = run(scenario())
    assert not cancelled.is_error

    data = cancelled.structured_content
    assert data["id"] == order_id
    assert data["status"] == "CANCELLED"
    assert data["cancelled_at"]

    # Cancelling again is a no-op that still reports the cancelled order.
    again = run(call(mcp_url, token, "cancel_order", {"order_id": order_id}))
    assert again.structured_content["status"] == "CANCELLED"


# --- 14-16: authentication --------------------------------------------------


def test_missing_bearer_token_is_rejected(mcp_url):
    resp = httpx.post(
        mcp_url, json=initialize_payload(), headers=raw_headers(), timeout=30
    )
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    body = resp.json()
    assert body["error"] == "missing_bearer_token"
    assert body["status_code"] == 401


def test_invalid_bearer_token_is_rejected(mcp_url):
    resp = httpx.post(
        mcp_url,
        json=initialize_payload(),
        headers=raw_headers("not-a-real-token"),
        timeout=30,
    )
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert resp.json()["error"] == "invalid_token"


def test_revoked_bearer_token_is_rejected(mcp_url, db_session):
    token = make_user(db_session)
    # The token works...
    assert not run(call(mcp_url, token, "view_cart", {})).is_error

    auth_service.logout(db_session, token)  # revoke (same service as REST)

    resp = httpx.post(
        mcp_url, json=initialize_payload(), headers=raw_headers(token), timeout=30
    )
    assert resp.status_code == 401
    assert resp.json()["error"] == "token_revoked"

    # ...and an already established session cannot keep using it either:
    # every HTTP request re-validates the token.
    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            return await client.call_tool("view_cart", {})

    with pytest.raises(Exception):
        run(scenario())


def test_mcp_server_never_leaks_tokens_or_internals(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            return await client.call_tool("track_order", {"order_id": 99999999})

    result = run(scenario())
    text = error_text(result)
    assert "token" not in text.lower()
    assert "Traceback" not in text
    assert "SELECT" not in text
    assert "sqlite" not in text.lower()
    assert "password" not in text.lower()


# --- 17-18: cross-user isolation -------------------------------------------


def test_cross_user_cart_isolation(mcp_url, db_session):
    token_a = make_user(db_session)
    token_b = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token_a)) as a:
            await a.call_tool("add_to_cart", {"dish_id": VEG_DISH})
        async with Client(mcp_url, auth=BearerAuth(token_b)) as b:
            b_empty = await b.call_tool("view_cart", {})
            await b.call_tool("add_to_cart", {"dish_id": "D0002"})
            b_cart = await b.call_tool("view_cart", {})
        async with Client(mcp_url, auth=BearerAuth(token_a)) as a:
            a_cart = await a.call_tool("view_cart", {})
        return b_empty, b_cart, a_cart

    b_empty, b_cart, a_cart = run(scenario())

    assert b_empty.structured_content["items"] == []
    assert {i["dish_id"] for i in b_cart.structured_content["items"]} == {"D0002"}
    assert {i["dish_id"] for i in a_cart.structured_content["items"]} == {VEG_DISH}


def test_cross_user_order_isolation(mcp_url, db_session):
    token_a = make_user(db_session)
    token_b = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token_a)) as a:
            await a.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            preview = (await a.call_tool("preview_order", {})).structured_content
            placed = await a.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            order_id = placed.structured_content["id"]
        async with Client(mcp_url, auth=BearerAuth(token_b)) as b:
            track_b = await b.call_tool("track_order", {"order_id": order_id})
            cancel_b = await b.call_tool("cancel_order", {"order_id": order_id})
            preview_b = await b.call_tool("preview_order", {})
        async with Client(mcp_url, auth=BearerAuth(token_a)) as a:
            track_a = await a.call_tool("track_order", {"order_id": order_id})
        return order_id, track_b, cancel_b, preview_b, track_a

    order_id, track_b, cancel_b, preview_b, track_a = run(scenario())

    assert error_payload(track_b)["error"] == "order_not_found"
    assert error_payload(cancel_b)["error"] == "order_not_found"
    # B's own preview is unaffected by A's order (and B has an empty cart).
    assert error_payload(preview_b)["error"] == "empty_cart"
    assert track_a.structured_content["id"] == order_id
    assert track_a.structured_content["status"] == "PLACED"


# --- 19: guardrails ---------------------------------------------------------


def test_allergen_rejection_through_mcp(mcp_url, db_session):
    token = make_user(db_session, diet="jain", allergens=["peanut"])

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            rejected = await client.call_tool(
                "add_to_cart", {"dish_id": PEANUT_JAIN_DISH}
            )
            cart = await client.call_tool("view_cart", {})
            return rejected, cart

    rejected, cart = run(scenario())

    payload = error_payload(rejected)
    assert payload["error"] == "dish_not_allowed"
    assert payload["status_code"] == 409
    assert any("peanut" in reason for reason in payload["reasons"])
    # Nothing was added.
    assert cart.structured_content["items"] == []


def test_diet_rejection_through_mcp(mcp_url, db_session):
    token = make_user(db_session, diet="veg")

    result = run(call(mcp_url, token, "add_to_cart", {"dish_id": "D0002"}))
    payload = error_payload(result)
    assert payload["error"] == "dish_not_allowed"
    assert payload["status_code"] == 409


def test_invalid_confirmation_is_rejected(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            preview = (await client.call_tool("preview_order", {})).structured_content
            bogus = await client.call_tool(
                "place_order", {"confirmation_id": "not-a-confirmation"}
            )
            return preview, bogus

    preview, bogus = run(scenario())

    payload = error_payload(bogus)
    assert payload["error"] == "invalid_confirmation"
    assert payload["status_code"] == 400

    # Another user cannot spend this user's confirmation either.
    other = make_user(db_session)
    stolen = run(
        call(
            mcp_url,
            other,
            "place_order",
            {"confirmation_id": preview["confirmation_id"]},
        )
    )
    assert error_payload(stolen)["error"] == "invalid_confirmation"


def test_confirmation_reuse_is_rejected(mcp_url, db_session):
    token = make_user(db_session)

    async def scenario():
        async with Client(mcp_url, auth=BearerAuth(token)) as client:
            await client.call_tool("add_to_cart", {"dish_id": VEG_DISH})
            preview = (await client.call_tool("preview_order", {})).structured_content
            first = await client.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            second = await client.call_tool(
                "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            return first, second

    first, second = run(scenario())

    assert not first.is_error
    assert first.structured_content["status"] == "PLACED"
    payload = error_payload(second)
    assert payload["error"] == "confirmation_already_used"
    assert payload["status_code"] == 409

    # Exactly one order exists for this user.
    count = db_session.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.user_id == user_id(db_session, token))
    )
    assert count == 1


def test_preview_flags_orders_above_the_high_value_threshold(
    mcp_url, db_session
):
    token = make_user(db_session)
    from app.models import Dish

    original = db_session.get(Dish, VEG_DISH).price
    try:
        set_dish_price(db_session, VEG_DISH, 1500)  # 2 x 1500 = 3000 > 2000

        async def scenario():
            async with Client(mcp_url, auth=BearerAuth(token)) as client:
                await client.call_tool(
                    "add_to_cart", {"dish_id": VEG_DISH, "quantity": 2}
                )
                return await client.call_tool("preview_order", {})

        preview = run(scenario())
    finally:
        set_dish_price(db_session, VEG_DISH, original)  # restore the dataset

    data = preview.structured_content
    assert data["subtotal"] > 2000
    assert data["requires_extra_confirmation"] is True


# --- 20: concurrency --------------------------------------------------------


def test_concurrent_users_do_not_leak_user_context(mcp_url, db_session):
    token_a = make_user(db_session, diet="veg")
    token_b = make_user(db_session, diet="nonveg")

    # Sequential setup: only A owns a cart line.
    setup = run(call(mcp_url, token_a, "add_to_cart", {"dish_id": VEG_DISH}))
    assert not setup.is_error

    async def scenario():
        async with (
            Client(mcp_url, auth=BearerAuth(token_a)) as a,
            Client(mcp_url, auth=BearerAuth(token_b)) as b,
        ):
            return await asyncio.gather(
                a.call_tool("view_cart", {}),
                b.call_tool("view_cart", {}),
                a.call_tool("search_restaurants", {"city": "Bengaluru", "page_size": 3}),
                b.call_tool("view_cart", {}),
            )

    cart_a, cart_b, search_a, cart_b_again = run(scenario())

    assert not cart_a.is_error and not search_a.is_error
    assert [i["dish_id"] for i in cart_a.structured_content["items"]] == [VEG_DISH]
    # B sees an empty cart on every concurrent call: no context is shared.
    assert cart_b.structured_content["items"] == []
    assert cart_b_again.structured_content["items"] == []
    assert cart_b.structured_content["item_count"] == 0
    assert len(search_a.structured_content["items"]) <= 3


# --- protocol-level and integration checks ----------------------------------


def test_raw_json_rpc_initialize_over_http(mcp_url, db_session):
    """A plain HTTP client can negotiate with the server (no SDK wrapper)."""
    token = make_user(db_session)

    resp = httpx.post(
        mcp_url,
        json=initialize_payload(),
        headers=raw_headers(token),
        timeout=30,
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers.get("mcp-session-id")
    body = resp.text
    assert '"serverInfo"' in body
    assert '"twiggy-genie"' in body
    assert '"tools"' in body  # the server advertises the tools capability


def test_rest_routes_and_health_are_unaffected_by_the_mcp_mount(mcp_url):
    base = mcp_url[: -len("/mcp")]

    health = httpx.get(f"{base}/health", timeout=30)
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # REST still requires its own bearer token: the mount did not swallow it.
    unauthenticated = httpx.get(f"{base}/api/restaurants", timeout=30)
    assert unauthenticated.status_code == 401

    authenticated = httpx.get(f"{base}/openapi.json", timeout=30)
    assert authenticated.status_code == 200
    assert "/api/orders/preview" in authenticated.json()["paths"]


def test_transport_security_rejects_a_foreign_host(mcp_url, db_session):
    """The SDK's DNS-rebinding allowlist stays armed behind the auth gate."""
    token = make_user(db_session)
    resp = httpx.post(
        mcp_url,
        json=initialize_payload(),
        headers={**raw_headers(token), "Host": "evil.example.com"},
        timeout=30,
    )
    assert resp.status_code == 421

