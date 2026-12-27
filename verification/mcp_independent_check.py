"""Task 2: independent MCP client verification of the /mcp endpoint.

Two clients drive the *real* endpoint over HTTP:

1. ``RawMcp`` — a from-scratch JSON-RPC-over-Streamable-HTTP client built on
   plain ``httpx``. It imports nothing from the MCP SDK, so it verifies the
   wire protocol (initialize handshake, ``mcp-session-id``, SSE responses,
   notifications, tools/list, tools/call) exactly as a third-party host with
   its own implementation would see it.
2. The official ``mcp.Client`` + ``BearerAuth`` as a cross-check that a
   standard SDK host interoperates too.

Covered: all eight challenge-required tools (plus ``update_cart_item`` and
``remove_from_cart``, which give the agent mandatory cart-editing ability)
discoverable with typed input/output schemas and executable end to end,
Bearer auth (missing / invalid / revoked / valid, including revocation of an
already-established session), Pydantic input-schema enforcement,
machine-readable business-error payloads, and cross-user isolation.

Usage (spawns its own temporary seeded server):

    python3 verification/mcp_independent_check.py

or against an already-running server:

    python3 verification/mcp_independent_check.py --base-url http://127.0.0.1:8123

No secrets are stored here: every token is created at run time.
Exit code 0 = all checks passed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

# The eight tool names the challenge requires by name.
REQUIRED_TOOL_NAMES = [
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
]

# Two extra tools back the mandatory "support changes to existing cart
# items" agent requirement (add_to_cart only ever adds).
EXTRA_TOOL_NAMES = ["update_cart_item", "remove_from_cart"]

TOOL_NAMES = REQUIRED_TOOL_NAMES + EXTRA_TOOL_NAMES

# Top-level keys each tool's structuredContent must contain.
EXPECTED_OUTPUT_KEYS = {
    "search_restaurants": {"items", "page", "page_size", "total"},
    "get_menu": {"restaurant", "dishes", "total"},
    "add_to_cart": {"restaurant", "items", "subtotal", "item_count", "eta"},
    "update_cart_item": {"restaurant", "items", "subtotal", "item_count", "eta"},
    "remove_from_cart": {"restaurant", "items", "subtotal", "item_count", "eta"},
    "view_cart": {"restaurant", "items", "subtotal", "item_count", "eta"},
    "preview_order": {
        "confirmation_id", "expires_at", "restaurant", "items",
        "subtotal", "item_count", "eta", "requires_extra_confirmation",
    },
    "place_order": {"id", "order_number", "status", "total", "items"},
    "track_order": {"id", "order_number", "status", "total", "items"},
    "cancel_order": {"id", "order_number", "status", "total", "items"},
}


# --------------------------------------------------------------------------
# check collector
# --------------------------------------------------------------------------

RESULTS: list[tuple[str, str, bool, str]] = []


def check(section: str, label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((section, label, bool(ok), detail))


# --------------------------------------------------------------------------
# raw JSON-RPC client (no MCP SDK)
# --------------------------------------------------------------------------

class RawMcp:
    """Minimal Streamable-HTTP MCP client built on httpx alone."""

    def __init__(self, base_url: str, token: str | None) -> None:
        self.url = base_url.rstrip("/") + "/mcp"
        self.token = token
        self.session_id: str | None = None
        self._next_id = 0
        self.client = httpx.Client(timeout=60)

    def close(self) -> None:
        self.client.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    @staticmethod
    def parse(resp: httpx.Response) -> dict | None:
        """SSE body -> last JSON-RPC message; plain JSON body -> as-is."""
        if "text/event-stream" in resp.headers.get("content-type", ""):
            data_lines = [
                line[6:] for line in resp.text.splitlines()
                if line.startswith("data: ")
            ]
            return json.loads(data_lines[-1]) if data_lines else None
        if resp.text:
            return json.loads(resp.text)
        return None

    def post(self, payload: dict) -> httpx.Response:
        resp = self.client.post(self.url, json=payload, headers=self._headers())
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        return resp

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    def initialize(self) -> dict:
        resp = self.post({
            "jsonrpc": "2.0",
            "id": self._id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "twiggy-independent-check", "version": "1.0"},
            },
        })
        msg = self.parse(resp)
        assert resp.status_code == 200, resp.text[:300]
        assert msg is not None
        # Complete the handshake: the server waits for this notification.
        notif = self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notif.status_code == 202, notif.text[:200]
        return msg

    def request(self, method: str, params: dict | None = None) -> dict:
        """One JSON-RPC request; returns the full message (result or error)."""
        payload: dict = {"jsonrpc": "2.0", "id": self._id(), "method": method}
        if params is not None:
            payload["params"] = params
        resp = self.post(payload)
        msg = self.parse(resp)
        assert resp.status_code == 200, (
            f"{method}: HTTP {resp.status_code} {resp.text[:300]}"
        )
        assert msg is not None, f"{method}: empty response"
        return msg

    def list_tools(self) -> list[dict]:
        return self.request("tools/list", {})["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> dict:
        """Returns the ``result`` object (isError / structuredContent)."""
        msg = self.request("tools/call", {"name": name, "arguments": arguments})
        assert "result" in msg, f"tools/call failed: {msg}"
        return msg["result"]


def tool_text(result: dict) -> str:
    return result["content"][0]["text"]


def tool_error_payload(result: dict) -> dict | None:
    """Machine-readable JSON after the SDK's ToolError prefix, if any."""
    text = tool_text(result)
    payload = text.split(": ", 1)[-1]
    if payload.startswith("{"):
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return None
    return None


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def eval_token(base_url: str, **profile) -> str:
    body = {
        "diet": profile.get("diet", "veg"),
        "allergens": profile.get("allergens", []),
        "city": profile.get("city", "Bengaluru"),
        "budget": profile.get("budget", 500),
    }
    resp = httpx.post(f"{base_url}/api/eval/token", json=body, timeout=30)
    resp.raise_for_status()
    return resp.json()["token"]


# --------------------------------------------------------------------------
# sections
# --------------------------------------------------------------------------

def section_protocol(base_url: str) -> tuple[RawMcp, str]:
    """A: initialize handshake + tool discovery with the raw client."""
    token = eval_token(base_url, allergens=["peanut"])
    raw = RawMcp(base_url, token)

    msg = raw.initialize()
    result = msg.get("result", {})
    server_info = result.get("serverInfo", {})

    check("A. Protocol", "initialize returns 200 with a result",
          "result" in msg, str(msg)[:200])
    check("A. Protocol", "serverInfo.name == twiggy-genie",
          server_info.get("name") == "twiggy-genie", str(server_info))
    check("A. Protocol", "serverInfo.version present",
          bool(server_info.get("version")))
    check("A. Protocol", "protocolVersion negotiated",
          bool(result.get("protocolVersion")), str(result.get("protocolVersion")))
    check("A. Protocol", "tools capability advertised",
          "tools" in result.get("capabilities", {}))
    check("A. Protocol", "instructions mention place_order",
          "place_order" in result.get("instructions", ""))
    check("A. Protocol", "mcp-session-id header issued",
          bool(raw.session_id))

    tools = raw.list_tools()
    by_name = {t["name"]: t for t in tools}

    check("A. Discovery", f"all tools present ({len(tools)}: 8 required + 2 cart-editing)",
          set(by_name) == set(TOOL_NAMES),
          f"got {sorted(by_name)}")
    check("A. Discovery", "the eight challenge-required tool names exist",
          set(REQUIRED_TOOL_NAMES) <= set(by_name),
          str(sorted(set(REQUIRED_TOOL_NAMES) - set(by_name))))

    for name in TOOL_NAMES:
        tool = by_name.get(name)
        if tool is None:
            check("A. Discovery", f"{name}: present", False, "missing")
            continue
        desc_ok = bool(tool.get("description")) and len(tool["description"]) > 60
        input_schema = tool.get("inputSchema") or {}
        output_schema = tool.get("outputSchema") or {}
        no_identity = (
            "user_id" not in input_schema.get("properties", {})
            and "ctx" not in input_schema.get("properties", {})
            and "token" not in input_schema.get("properties", {})
        )
        check("A. Discovery", f"{name}: description > 60 chars", desc_ok)
        check("A. Discovery", f"{name}: inputSchema is a typed object",
              input_schema.get("type") == "object"
              and isinstance(input_schema.get("properties"), dict),
              str(sorted(input_schema.get("properties", {}))))
        check("A. Discovery", f"{name}: outputSchema is a typed object",
              output_schema.get("type") == "object"
              and bool(output_schema.get("properties")),
              str(sorted(output_schema.get("properties", {}))))
        check("A. Discovery", f"{name}: no identity/token arguments", no_identity)

    # Specific typed constraints from the published schemas.
    search_props = by_name["search_restaurants"]["inputSchema"]["properties"]
    check("A. Discovery", "search_restaurants.city is string|null with docs",
          search_props["city"].get("anyOf") == [{"type": "string"}, {"type": "null"}]
          and "description" in search_props["city"])
    check("A. Discovery", "search_restaurants.open_only is boolean with default",
          search_props["open_only"].get("type") == "boolean"
          and search_props["open_only"].get("default") is False)
    check("A. Discovery", "search_restaurants.page_size has maximum 50",
          search_props["page_size"].get("maximum") == 50)

    place_props = by_name["place_order"]["inputSchema"]["properties"]
    check("A. Discovery", "place_order accepts only confirmation_id",
          set(place_props) == {"confirmation_id"}, str(sorted(place_props)))

    menu_props = by_name["get_menu"]["inputSchema"]["properties"]
    check("A. Discovery", "get_menu exposes diet/allergen/price filters",
          {"restaurant_id", "diet", "exclude_allergens", "min_price", "max_price"}
          <= set(menu_props), str(sorted(menu_props)))

    qty_props = by_name["add_to_cart"]["inputSchema"]["properties"]
    check("A. Discovery", "add_to_cart.quantity bounded 1..99",
          qty_props["quantity"].get("minimum") == 1
          and qty_props["quantity"].get("maximum") == 99)

    track_props = by_name["track_order"]["inputSchema"]["properties"]
    check("A. Discovery", "track_order.order_id is integer",
          track_props["order_id"].get("type") == "integer")

    return raw, token


def section_auth(base_url: str) -> None:
    """B: Bearer authentication matrix against /mcp."""
    # missing token
    anon = RawMcp(base_url, None)
    try:
        resp = anon.post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "p", "version": "0"}},
        })
        body = resp.json() if resp.text else {}
        check("B. Auth", "missing token -> 401", resp.status_code == 401,
              f"{resp.status_code} {resp.text[:120]}")
        check("B. Auth", "missing token -> error missing_bearer_token",
              body.get("error") == "missing_bearer_token", str(body))
        check("B. Auth", "401 carries WWW-Authenticate: Bearer",
              "bearer" in resp.headers.get("www-authenticate", "").lower())
    finally:
        anon.close()

    # invalid token
    bad = RawMcp(base_url, "definitely-not-a-valid-token")
    try:
        resp = bad.post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "p", "version": "0"}},
        })
        body = resp.json() if resp.text else {}
        check("B. Auth", "invalid token -> 401", resp.status_code == 401,
              f"{resp.status_code}")
        check("B. Auth", "invalid token -> error invalid_token",
              body.get("error") == "invalid_token", str(body))
    finally:
        bad.close()

    # valid token
    token = eval_token(base_url)
    good = RawMcp(base_url, token)
    try:
        msg = good.initialize()
        check("B. Auth", "valid token -> initialize 200",
              msg.get("result", {}).get("serverInfo", {}).get("name")
              == "twiggy-genie")
    finally:
        good.close()

    # revoked token (never established)
    revoked = eval_token(base_url)
    logout = httpx.post(f"{base_url}/api/auth/logout",
                        headers={"Authorization": f"Bearer {revoked}"},
                        timeout=30)
    check("B. Auth", "logout revokes the token (setup)",
          logout.status_code == 200, logout.text[:120])
    dead = RawMcp(base_url, revoked)
    try:
        resp = dead.post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "p", "version": "0"}},
        })
        body = resp.json() if resp.text else {}
        check("B. Auth", "revoked token -> 401 token_revoked",
              resp.status_code == 401 and body.get("error") == "token_revoked",
              f"{resp.status_code} {body}")
    finally:
        dead.close()

    # revoked *after* a session exists: every request re-validates
    live_token = eval_token(base_url)
    live = RawMcp(base_url, live_token)
    try:
        live.initialize()
        live.list_tools()  # session works before revocation
        httpx.post(f"{base_url}/api/auth/logout",
                   headers={"Authorization": f"Bearer {live_token}"},
                   timeout=30)
        resp = live.post({
            "jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {},
        })
        body = resp.json() if resp.text else {}
        check("B. Auth", "established session dies when token is revoked",
              resp.status_code == 401 and body.get("error") == "token_revoked",
              f"{resp.status_code} {body}")
    finally:
        live.close()


def section_flow(base_url: str, raw: RawMcp) -> dict:
    """C: every tool executed in sequence, with structured results."""
    # 1. search
    res = raw.call_tool("search_restaurants",
                        {"city": "Bengaluru", "open_only": True, "page_size": 5})
    check("C. Flow", "search_restaurants succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    data = res["structuredContent"]
    check("C. Flow", "search structuredContent has expected keys",
          EXPECTED_OUTPUT_KEYS["search_restaurants"] <= set(data),
          str(sorted(data)))
    check("C. Flow", "search returns open Bengaluru restaurants",
          0 < len(data["items"]) <= 5
          and all(i["city"] == "Bengaluru" and i["is_open"]
                  for i in data["items"]))
    restaurant_id = data["items"][0]["id"]

    # 2. menu
    res = raw.call_tool("get_menu", {"restaurant_id": restaurant_id})
    check("C. Flow", "get_menu succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    menu = res["structuredContent"]
    check("C. Flow", "menu structuredContent has expected keys",
          EXPECTED_OUTPUT_KEYS["get_menu"] <= set(menu), str(sorted(menu)))
    check("C. Flow", "menu belongs to the searched restaurant",
          menu["restaurant"]["id"] == restaurant_id)
    check("C. Flow", "menu dishes are non-empty and profile-filtered",
          menu["total"] == len(menu["dishes"]) > 0
          and all(d["veg_type"] == "veg" for d in menu["dishes"]),
          f"{menu['total']} dishes")
    dish = menu["dishes"][0]

    # 3. add to cart
    res = raw.call_tool("add_to_cart", {"dish_id": dish["id"], "quantity": 1})
    check("C. Flow", "add_to_cart succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    cart = res["structuredContent"]
    check("C. Flow", "cart structuredContent has expected keys",
          EXPECTED_OUTPUT_KEYS["add_to_cart"] <= set(cart), str(sorted(cart)))
    check("C. Flow", "cart contains exactly the added dish",
          len(cart["items"]) == 1
          and cart["items"][0]["dish_id"] == dish["id"]
          and cart["item_count"] == 1
          and cart["subtotal"] == cart["items"][0]["line_total"])

    # 4. view cart
    res = raw.call_tool("view_cart", {})
    check("C. Flow", "view_cart succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    viewed = res["structuredContent"]
    check("C. Flow", "view_cart reflects the added item",
          EXPECTED_OUTPUT_KEYS["view_cart"] <= set(viewed)
          and viewed["subtotal"] == cart["subtotal"]
          and len(viewed["items"]) == 1)

    # 4b. change the quantity of the existing line (update_cart_item)
    res = raw.call_tool("update_cart_item", {"dish_id": dish["id"], "quantity": 3})
    check("C. Flow", "update_cart_item succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    updated = res["structuredContent"]
    check("C. Flow", "update sets the absolute quantity (3) with a new subtotal",
          EXPECTED_OUTPUT_KEYS["update_cart_item"] <= set(updated)
          and updated["item_count"] == 3
          and updated["items"][0]["quantity"] == 3
          and updated["subtotal"] == updated["items"][0]["line_total"],
          str({k: updated.get(k) for k in ("item_count", "subtotal")}))

    # 4c. remove the line; removing it twice is a structured 404
    res = raw.call_tool("remove_from_cart", {"dish_id": dish["id"]})
    check("C. Flow", "remove_from_cart succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    emptied = res["structuredContent"]
    check("C. Flow", "removing the only line empties the cart",
          EXPECTED_OUTPUT_KEYS["remove_from_cart"] <= set(emptied)
          and emptied["items"] == []
          and emptied["item_count"] == 0
          and emptied["subtotal"] == 0,
          str({k: emptied.get(k) for k in ("item_count", "subtotal")}))

    res = raw.call_tool("remove_from_cart", {"dish_id": dish["id"]})
    payload = tool_error_payload(res)
    check("C. Flow", "removing a missing line -> cart_item_not_found (404)",
          res.get("isError") is True and payload is not None
          and payload.get("error") == "cart_item_not_found"
          and payload.get("status_code") == 404, tool_text(res)[:200])

    # put the dish back so the ordering flow below has a cart
    res = raw.call_tool("add_to_cart", {"dish_id": dish["id"], "quantity": 1})
    check("C. Flow", "re-adding after removal succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    cart = res["structuredContent"]

    # 5. preview
    res = raw.call_tool("preview_order", {})
    check("C. Flow", "preview_order succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    preview = res["structuredContent"]
    check("C. Flow", "preview structuredContent has expected keys",
          EXPECTED_OUTPUT_KEYS["preview_order"] <= set(preview),
          str(sorted(preview)))
    check("C. Flow", "preview issues a confirmation id",
          bool(preview.get("confirmation_id"))
          and preview["subtotal"] > 0
          and preview["requires_extra_confirmation"] is False)
    confirmation_id = preview["confirmation_id"]

    # 6. place
    res = raw.call_tool("place_order", {"confirmation_id": confirmation_id})
    check("C. Flow", "place_order succeeds with the preview confirmation",
          res.get("isError") is False, tool_text(res)[:200])
    order = res["structuredContent"]
    check("C. Flow", "order structuredContent has expected keys",
          EXPECTED_OUTPUT_KEYS["place_order"] <= set(order),
          str(sorted(order)))
    check("C. Flow", "order is PLACED with a TG- order number",
          order["status"] == "PLACED"
          and str(order["order_number"]).startswith("TG-"))
    order_id = order["id"]

    # 7. track
    res = raw.call_tool("track_order", {"order_id": order_id})
    check("C. Flow", "track_order succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    tracked = res["structuredContent"]
    check("C. Flow", "tracked order matches the placed order",
          EXPECTED_OUTPUT_KEYS["track_order"] <= set(tracked)
          and tracked["id"] == order_id
          and tracked["order_number"] == order["order_number"]
          and tracked["status"] in ("PLACED", "ACCEPTED", "PREPARING",
                                    "OUT_FOR_DELIVERY"))

    # 8. cancel
    res = raw.call_tool("cancel_order", {"order_id": order_id})
    check("C. Flow", "cancel_order succeeds",
          res.get("isError") is False, tool_text(res)[:200])
    cancelled = res["structuredContent"]
    check("C. Flow", "order moved to CANCELLED",
          EXPECTED_OUTPUT_KEYS["cancel_order"] <= set(cancelled)
          and cancelled["id"] == order_id
          and cancelled["status"] == "CANCELLED")

    # confirmation is single-use: replaying it must fail
    res = raw.call_tool("place_order", {"confirmation_id": confirmation_id})
    payload = tool_error_payload(res)
    check("C. Flow", "reused confirmation rejected (single-use)",
          res.get("isError") is True and payload is not None
          and payload.get("error") == "confirmation_already_used",
          tool_text(res)[:200])

    return {"order_id": order_id, "confirmation_id": confirmation_id,
            "restaurant_id": restaurant_id, "dish_id": dish["id"]}


def section_schemas(base_url: str) -> None:
    """D: input-schema enforcement through the raw client."""
    token = eval_token(base_url, allergens=["peanut"])
    raw = RawMcp(base_url, token)
    try:
        raw.initialize()

        res = raw.call_tool("delete_everything", {})
        check("D. Schemas", "unknown tool rejected",
              res.get("isError") is True
              and "Unknown tool" in tool_text(res), tool_text(res)[:150])

        res = raw.call_tool("add_to_cart", {})
        check("D. Schemas", "missing required argument rejected",
              res.get("isError") is True
              and "Field required" in tool_text(res), tool_text(res)[:200])

        res = raw.call_tool("add_to_cart", {"dish_id": 123, "quantity": "two"})
        text = tool_text(res)
        check("D. Schemas", "wrong argument types rejected",
              res.get("isError") is True
              and "string_type" in text and "int_parsing" in text, text[:250])

        res = raw.call_tool("add_to_cart",
                            {"dish_id": "D0001", "quantity": 500})
        check("D. Schemas", "out-of-range quantity rejected (<= 99)",
              res.get("isError") is True
              and "less_than_equal" in tool_text(res), tool_text(res)[:200])

        res = raw.call_tool("update_cart_item", {"dish_id": "D0001"})
        check("D. Schemas", "update_cart_item requires quantity",
              res.get("isError") is True
              and "Field required" in tool_text(res), tool_text(res)[:200])

        # Validation failures must never leak internals.
        res = raw.call_tool("add_to_cart", {})
        text = tool_text(res)
        check("D. Schemas", "validation errors leak no internals",
              "Traceback" not in text and "SELECT" not in text
              and "sqlite" not in text.lower() and "/home/" not in text)
    finally:
        raw.close()


def section_business_errors(base_url: str) -> None:
    """E: deliberate business failures return structured JSON payloads."""
    token = eval_token(base_url, allergens=["peanut"])
    raw = RawMcp(base_url, token)
    try:
        raw.initialize()

        # allergen dish (D0010 contains peanut)
        res = raw.call_tool("add_to_cart", {"dish_id": "D0010", "quantity": 1})
        payload = tool_error_payload(res)
        check("E. Errors", "allergen dish -> dish_not_allowed (409)",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "dish_not_allowed"
              and payload.get("status_code") == 409,
              tool_text(res)[:250])
        check("E. Errors", "allergen rejection names the reason",
              payload is not None and "peanut" in str(payload.get("reasons", "")),
              str(payload))

        # closed restaurant (R091 is closed; D2253 passes the diet check)
        res = raw.call_tool("add_to_cart", {"dish_id": "D2253", "quantity": 1})
        payload = tool_error_payload(res)
        check("E. Errors", "closed restaurant -> restaurant_closed (409)",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "restaurant_closed"
              and payload.get("status_code") == 409, tool_text(res)[:250])

        # forged confirmation
        res = raw.call_tool("place_order",
                            {"confirmation_id": "forged-confirmation-000"})
        payload = tool_error_payload(res)
        check("E. Errors", "forged confirmation -> invalid_confirmation (400)",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "invalid_confirmation"
              and payload.get("status_code") == 400, tool_text(res)[:250])

        # unknown order
        res = raw.call_tool("track_order", {"order_id": 99999999})
        payload = tool_error_payload(res)
        check("E. Errors", "unknown order -> order_not_found (404)",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "order_not_found"
              and payload.get("status_code") == 404, tool_text(res)[:250])

        # error payloads must not leak internals or tokens
        res = raw.call_tool("place_order", {"confirmation_id": "x"})
        text = tool_text(res)
        check("E. Errors", "error payloads leak no internals/tokens",
              "Traceback" not in text and "token" not in text.lower()
              and "SELECT" not in text and "sqlite" not in text.lower())
    finally:
        raw.close()


def section_isolation(base_url: str, first_order_id: int) -> None:
    """F: a second user cannot touch the first user's data."""
    other_token = eval_token(base_url, diet="nonveg", city="Delhi", budget=800)
    raw = RawMcp(base_url, other_token)
    try:
        raw.initialize()

        res = raw.call_tool("view_cart", {})
        cart = res["structuredContent"]
        check("F. Isolation", "second user sees an empty cart",
              res.get("isError") is False and cart["items"] == []
              and cart["subtotal"] == 0, str(cart)[:150])

        res = raw.call_tool("track_order", {"order_id": first_order_id})
        payload = tool_error_payload(res)
        check("F. Isolation", "second user cannot track the first user's order",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "order_not_found",
              tool_text(res)[:200])

        res = raw.call_tool("cancel_order", {"order_id": first_order_id})
        payload = tool_error_payload(res)
        check("F. Isolation", "second user cannot cancel the first user's order",
              res.get("isError") is True and payload is not None
              and payload.get("error") == "order_not_found",
              tool_text(res)[:200])
    finally:
        raw.close()


def section_sdk_crosscheck(base_url: str) -> None:
    """G: the official MCP SDK client interoperates as well."""
    from mcp import Client
    from mcp.client.oauth._bearer import BearerAuth

    token = eval_token(base_url)

    async def scenario():
        async with Client(f"{base_url}/mcp", auth=BearerAuth(token)) as client:
            tools = await client.list_tools()
            cart = await client.call_tool("view_cart", {})
            search = await client.call_tool(
                "search_restaurants", {"city": "Pune", "open_only": True}
            )
            return client.server_info, tools, cart, search

    try:
        info, tools, cart, search = asyncio.run(scenario())
    except Exception as exc:  # pragma: no cover - reported as a failure
        check("G. SDK", "official mcp.Client can connect", False, str(exc)[:300])
        return

    names = {t.name for t in tools.tools}
    check("G. SDK", "official client lists every tool",
          names == set(TOOL_NAMES), str(sorted(names)))
    check("G. SDK", "official client server_info is twiggy-genie",
          info.name == "twiggy-genie", str(info))
    check("G. SDK", "official client executes view_cart",
          not cart.is_error, str(cart.structured_content)[:150])
    check("G. SDK", "official client executes search_restaurants",
          not search.is_error
          and search.structured_content["items"]
          and all(i["city"] == "Pune" for i in search.structured_content["items"]),
          str(search.structured_content)[:200])


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=None,
                        help="reuse a running server instead of spawning one")
    args = parser.parse_args()

    server = thread = None
    base_url = args.base_url

    if base_url is None:
        # Temporarily point the app at a fresh seeded SQLite database.
        import os
        os.environ["AUTO_CREATE_TABLES"] = "false"
        os.environ["DATABASE_URL"] = "sqlite://"

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.core import db as db_module
        from app.core.config import settings as app_settings
        from app.core.db import get_db
        from app.main import app
        from app.models import Base
        from app.services.seed import seed_reference_data
        from live_server import start_server, stop_server

        db_path = Path("/tmp/twiggy-mcp-check.db")
        db_path.unlink(missing_ok=True)
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False,
                               expire_on_commit=False, future=True)
        session = factory()
        seed_reference_data(session, app_settings.resource_dir)
        session.commit()
        session.close()

        def override_get_db():
            s = factory()
            try:
                yield s
            finally:
                s.close()

        db_module.SessionLocal = factory
        app.dependency_overrides[get_db] = override_get_db
        server, thread, base_url = start_server(app)
        print(f"spawned temporary server at {base_url}")
    else:
        print(f"using running server at {base_url}")

    try:
        raw, _ = section_protocol(base_url)
        try:
            section_auth(base_url)
            flow = section_flow(base_url, raw)
            section_schemas(base_url)
            section_business_errors(base_url)
            section_isolation(base_url, flow["order_id"])
            section_sdk_crosscheck(base_url)
        finally:
            raw.close()
    finally:
        if server is not None:
            stop_server(server, thread)

    # report -----------------------------------------------------------------
    width = max(len(s) for s, *_ in RESULTS)
    current = None
    passed = failed = 0
    for section, label, ok, detail in RESULTS:
        if section != current:
            current = section
            print(f"\n{section}")
        mark = "PASS" if ok else "FAIL"
        line = f"  [{mark}] {label}"
        if not ok and detail:
            line += f"  -- {detail}"
        print(line)
        passed += ok
        failed += (not ok)

    print(f"\n{'=' * 72}")
    print(f"MCP independent-client check: {passed} passed, {failed} failed "
          f"({len(RESULTS)} checks)")
    if failed:
        print("RESULT: FAILED")
        return 1
    print("RESULT: ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
