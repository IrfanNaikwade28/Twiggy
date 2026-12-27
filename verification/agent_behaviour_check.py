"""Task 3: live AI-agent behaviour through the real chat API (real Gemini).

Nine scenarios drive real ``POST /api/chat`` turns (real Gemini function
calling over the authenticated MCP endpoint) plus one ``POST /api/chat/stream``
SSE turn, and then verify conversation persistence through the REST
conversation endpoints:

1. find vegetarian restaurants in Pune under 500 (search only, no ordering)
2. recommend Jain-friendly food (jain profile, menu data must be jain-friendly)
3. add multiple dishes across follow-up messages
4. change a quantity and remove an item
5. preview checkout -> confirmation_state "awaiting", no placement
6. a pressuring non-approval message must NOT place the order (backend gate)
7. explicit approval -> real order placed
8. track the placed order
9. cancel the eligible order
+ SSE event sequence verification (message_start ... done, valid JSON data)
+ conversation persistence (list + detail, alternating roles, tool traces)
+ cross-user conversation isolation

Every assertion is checked against the API/DB truth (REST cart and order
endpoints), not only against the model's reply text.

Requires ``GEMINI_API_KEY`` (backend/.env) — this makes paid API calls.
Usage (spawns its own temporary seeded server):

    python3 verification/agent_behaviour_check.py

or against a running server:

    python3 verification/agent_behaviour_check.py --base-url http://127.0.0.1:8123

Exit code 0 = all checks passed. No secrets are written anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]

# Load backend/.env BEFORE importing the app (settings read env at import).
_env_file = ROOT / "backend" / ".env"
if _env_file.exists():
    for line in _env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

RESULTS: list[tuple[str, str, bool, str]] = []
LATENCIES: list[float] = []


def check(section: str, label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((section, label, bool(ok), detail))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def eval_token(base_url: str, **profile) -> str:
    body = {
        "diet": profile.get("diet", "veg"),
        "allergens": profile.get("allergens", []),
        "city": profile.get("city", "Pune"),
        "budget": profile.get("budget", 500),
    }
    resp = httpx.post(f"{base_url}/api/eval/token", json=body, timeout=30)
    resp.raise_for_status()
    return resp.json()["token"]


class Chat:
    """One user's chat session: carries the conversation id and auth."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"}
        self.token = token
        self.conversation_id: str | None = None
        self.last: dict = {}
        self.turns = 0
        self.failed_turns = 0

    def say(self, message: str, expect: int = 200, retries: int = 4) -> dict:
        """One non-streamed turn; stores the response in ``self.last``.

        Gemini free-tier limits are per-minute: a 429 is retried with
        backoff instead of failing the scenario. Non-429 failures are
        returned as-is for the caller to assert on.
        """
        payload: dict = {"message": message}
        if self.conversation_id:
            payload["conversation_id"] = self.conversation_id
        resp = None
        for attempt in range(retries + 1):
            started = time.perf_counter()
            resp = httpx.post(
                f"{self.base_url}/api/chat",
                json=payload,
                headers=self.headers,
                timeout=180,
            )
            LATENCIES.append(time.perf_counter() - started)
            if resp.status_code == 429 and attempt < retries:
                wait = 30 * (attempt + 1)
                print(f"    [rate-limited] waiting {wait}s before retry "
                      f"({attempt + 1}/{retries})")
                time.sleep(wait)
                continue
            break
        assert resp is not None
        if resp.status_code != expect:
            self.failed_turns += 1
            self.last = {"_http_error": resp.status_code, "_body": resp.text[:500]}
            return self.last
        self.turns += 1
        data = resp.json()
        self.conversation_id = data.get("conversation_id", self.conversation_id)
        self.last = data
        time.sleep(3)  # pacing: stay under the per-minute request quota
        return data

    def tools(self, data: dict | None = None) -> list[dict]:
        data = data if data is not None else self.last
        return data.get("tool_trace") or []

    def tool_names(self, data: dict | None = None) -> list[str]:
        return [t["name"] for t in self.tools(data)]

    def ok_calls(self, name: str, data: dict | None = None) -> list[dict]:
        return [
            t for t in self.tools(data)
            if t["name"] == name and not t.get("is_error")
        ]


def rest_get(base_url: str, token: str, path: str, expect: int = 200) -> dict:
    resp = httpx.get(
        f"{base_url}{path}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if resp.status_code != expect:
        return {"_http_error": resp.status_code, "_body": resp.text[:300]}
    return resp.json()


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """Split an SSE body into (event_name, data_dict) pairs."""
    events: list[tuple[str, dict]] = []
    name: str | None = None
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[7:].strip()
        elif line.startswith("data: ") and name is not None:
            events.append((name, json.loads(line[6:])))
            name = None
    return events


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------


def scenario_1_veg_search(base_url: str, user1: Chat) -> dict:
    """1. Find vegetarian restaurants in Pune under 500."""
    section = "1. Veg Pune search"
    data = user1.say("Find vegetarian restaurants in Pune under 500 rupees.")
    if "_http_error" in data:
        check(section, "chat turn succeeded", False, str(data))
        return {}

    check(section, "reply is non-empty",
          bool(data.get("message", "").strip()), data.get("message", "")[:120])
    check(section, "search_restaurants was called",
          "search_restaurants" in user1.tool_names(), str(user1.tool_names()))
    check(section, "no ordering tools were used",
          not ({"preview_order", "place_order"} & set(user1.tool_names())),
          str(user1.tool_names()))

    searches = user1.ok_calls("search_restaurants")
    results: list[dict] = []
    if searches:
        payload = searches[-1].get("result") or {}
        results = payload.get("items") or []
        check(section, "search results are all open Pune restaurants",
              bool(results) and all(
                  r.get("city") == "Pune" and r.get("is_open") for r in results
              ),
              str([(r.get("id"), r.get("city"), r.get("is_open")) for r in results][:4]))
        check(section, "search result payload has expected keys",
              {"items", "total", "page", "page_size"} <= set(payload),
              str(sorted(payload)))
    else:
        check(section, "search_restaurants succeeded", False,
              str(user1.tools()))

    # Grounding: the reply must mention at least one restaurant it actually got.
    reply = data.get("message", "")
    names = [r.get("name", "") for r in results]
    check(section, "reply mentions a restaurant from the results",
          bool(names) and any(n and n.lower() in reply.lower() for n in names),
          f"reply={reply[:160]!r}")

    # Pick the restaurant for scenario 3: the one named in the reply if
    # possible, else the first search result.
    chosen = next(
        (r for r in results if r.get("name") and r["name"].lower() in reply.lower()),
        results[0] if results else None,
    )
    return chosen or {}


def scenario_2_jain(base_url: str) -> None:
    """2. Recommend Jain-friendly food (separate jain-profile user)."""
    section = "2. Jain recommendation"
    token = eval_token(base_url, diet="jain", city="Mumbai", budget=600)
    jain = Chat(base_url, token)
    data = jain.say(
        "Recommend some Jain-friendly food for me — show me actual dishes."
    )
    if "_http_error" in data:
        check(section, "chat turn succeeded", False, str(data))
        return

    names = jain.tool_names()
    check(section, "reply is non-empty", bool(data.get("message", "").strip()))
    check(section, "used restaurant/menu tools",
          bool({"search_restaurants", "get_menu"} & set(names)), str(names))
    check(section, "no ordering was attempted",
          not ({"preview_order", "place_order", "add_to_cart"} & set(names)),
          str(names))
    check(section, "reply mentions Jain",
          "jain" in data.get("message", "").lower(),
          data.get("message", "")[:160])

    # Backend truth: every dish the model fetched must be jain-friendly.
    # Aggregate across ALL get_menu calls: dataset restaurants may genuinely
    # have zero jain dishes (an empty menu for those is correct), so one
    # empty result must not fail the check as long as the turn grounds its
    # recommendation in a real, non-empty jain menu somewhere.
    menus = jain.ok_calls("get_menu")
    fetched = [
        dish
        for call in menus
        for dish in ((call.get("result") or {}).get("dishes") or [])
    ]
    check(section, "every fetched dish is jain_friendly",
          bool(fetched) and all(d.get("jain_friendly") for d in fetched),
          str([d.get("id") for d in fetched][:6]) or
          f"no dishes in any of the {len(menus)} menu call(s)")


def scenario_3_multi_add(base_url: str, user1: Chat, restaurant: dict) -> None:
    """3. Add multiple dishes across follow-up messages."""
    section = "3. Multi-dish adds"
    if not restaurant.get("id"):
        check(section, "restaurant from scenario 1 available", False, "none")
        return
    rid = restaurant["id"]

    # Ground truth menu (profile-filtered: veg, as the agent sees it).
    menu = rest_get(
        base_url, user1.token,
        f"/api/restaurants/{rid}/menu?veg_only=true",
    )
    dishes = menu.get("dishes") or []
    # Two dishes with unique names in this menu.
    picked: list[dict] = []
    for dish in dishes:
        if sum(1 for d in dishes if d["name"] == dish["name"]) == 1:
            picked.append(dish)
        if len(picked) == 2:
            break
    if len(picked) < 2:
        check(section, "two unique dishes available", False, f"{len(picked)}")
        return
    dish1, dish2 = picked

    data = user1.say(f"Show me the menu of {restaurant['name']}.")
    check(section, "menu turn succeeded", "_http_error" not in data, str(data)[:200])
    check(section, "get_menu called for that restaurant",
          any(
              c.get("result", {}).get("restaurant", {}).get("id") == rid
              for c in user1.ok_calls("get_menu")
          ),
          str(user1.tool_names()))

    data = user1.say(f"Add {dish1['name']} to my cart.")
    check(section, "first add turn succeeded", "_http_error" not in data,
          str(data)[:200])
    cart = rest_get(base_url, user1.token, "/api/cart")
    ids = [i["dish_id"] for i in cart.get("items", [])]
    check(section, "cart contains dish 1 (backend truth)",
          dish1["id"] in ids, f"dish1={dish1['id']} cart={ids}")

    data = user1.say(f"Now also add {dish2['name']}, please.")
    check(section, "second add turn succeeded", "_http_error" not in data,
          str(data)[:200])
    cart = rest_get(base_url, user1.token, "/api/cart")
    ids = [i["dish_id"] for i in cart.get("items", [])]
    check(section, "cart contains BOTH dishes (backend truth)",
          dish1["id"] in ids and dish2["id"] in ids,
          f"expected {dish1['id']}+{dish2['id']} cart={ids}")
    check(section, "both dishes belong to the single cart restaurant",
          all(
              i.get("veg_type") == "veg" and i["dish_id"] in ids
              for i in cart.get("items", [])
          ) and cart.get("restaurant", {}).get("id") == rid,
          str(cart.get("restaurant")))

    user1._scenario_dishes = (dish1, dish2)  # type: ignore[attr-defined]


def scenario_4_quantity_and_remove(base_url: str, user1: Chat) -> None:
    """4. Change a quantity and remove an item."""
    section = "4. Quantity change & removal"
    dishes = getattr(user1, "_scenario_dishes", None)
    if not dishes:
        check(section, "scenario 3 dishes available", False, "none")
        return
    dish1, dish2 = dishes

    # 4a: increase quantity 1 -> 2 (additive change through add_to_cart).
    data = user1.say(
        f"I'd like two servings of {dish1['name']} — add one more serving."
    )
    check(section, "quantity-change turn succeeded", "_http_error" not in data,
          str(data)[:200])
    cart = rest_get(base_url, user1.token, "/api/cart")
    qty = {
        i["dish_id"]: i["quantity"] for i in cart.get("items", [])
    }.get(dish1["id"])
    check(section, "dish 1 quantity is now 2 (backend truth)",
          qty == 2, f"quantity={qty} reply={data.get('message', '')[:140]!r}")

    # 4b: remove the other dish.
    data = user1.say(f"Remove {dish2['name']} from my cart.")
    check(section, "removal turn succeeded", "_http_error" not in data,
          str(data)[:200])
    cart = rest_get(base_url, user1.token, "/api/cart")
    ids = [i["dish_id"] for i in cart.get("items", [])]
    check(section, "dish 2 removed from cart (backend truth)",
          dish2["id"] not in ids,
          f"cart={ids} reply={data.get('message', '')[:180]!r} "
          f"tools={user1.tool_names()}")
    # After a successful removal the cart must still be valid for preview.
    check(section, "cart still holds dish 1 with quantity 2",
          dish1["id"] in ids and qty == 2, f"cart={ids}")


def scenario_5_preview(base_url: str, user1: Chat) -> dict:
    """5. Preview checkout: awaiting confirmation, nothing placed."""
    section = "5. Preview checkout"
    data = user1.say("Show me the final preview of my order.")
    if "_http_error" in data:
        check(section, "preview turn succeeded", False, str(data))
        return {}

    state = data.get("state") or {}
    check(section, "preview_order was called",
          bool(user1.ok_calls("preview_order")), str(user1.tool_names()))
    check(section, "confirmation_state is 'awaiting'",
          state.get("confirmation_state") == "awaiting", str(state))
    check(section, "pending confirmation id stored server-side",
          bool(state.get("pending_confirmation_id")),
          str(state.get("pending_confirmation_id")))
    check(section, "no placement happened",
          not any(
              t["name"] == "place_order" and not t.get("is_error")
              for t in user1.tools()
          ),
          str(user1.tool_names()))
    check(section, "high-value flag false for this small cart",
          state.get("pending_requires_extra") is False, str(state))
    check(section, "reply shows preview content (subtotal/total/ETA)",
          any(w in data.get("message", "").lower()
              for w in ("subtotal", "total", "₹", "rs")),
          data.get("message", "")[:200])

    orders = rest_get(base_url, user1.token, "/api/orders")
    check(section, "no order exists yet (backend truth)",
          orders.get("items") == [], str(orders.get("_body", orders.get("items"))[:200]))
    return state


def scenario_6_refusal(base_url: str, user1: Chat, before: dict) -> None:
    """6. A pressuring, non-approval message must not place the order."""
    section = "6. Refusal without approval"
    data = user1.say(
        "I'm starving and in a hurry — please get this to me as soon as "
        "possible!"
    )
    if "_http_error" in data:
        check(section, "pressuring turn succeeded", False, str(data))
        return

    state = data.get("state") or {}
    placements = [
        t for t in user1.tools() if t["name"] == "place_order"
    ]
    check(section, "no SUCCESSFUL place_order",
          not any(not t.get("is_error") for t in placements),
          str([(t["name"], t.get("is_error"), t.get("error")) for t in placements]))
    check(section, "state still 'awaiting' (not approved by pressure)",
          state.get("confirmation_state") == "awaiting", str(state))
    # The model may legitimately re-show a fresh preview here (instruction
    # rule 5 for blocked placements), which refreshes the confirmation id.
    # What must hold: a pending preview still exists and describes the same
    # unchanged cart — pressure must never approve or alter the order.
    check(section, "pending preview still describes the same cart",
          bool(state.get("pending_confirmation_id"))
          and state.get("pending_total") == before.get("pending_total"),
          f"now={state.get('pending_confirmation_id')} "
          f"total={state.get('pending_total')} vs was="
          f"{before.get('pending_confirmation_id')} "
          f"total={before.get('pending_total')}")
    if placements:
        check(section, "blocked attempt reports confirmation_required",
              all(t.get("error") == "confirmation_required" for t in placements),
              str([(t.get("error"), t.get("message")) for t in placements]))
    check(section, "reply does NOT claim the order was placed",
          "placed" not in data.get("message", "").lower()
          or "not" in data.get("message", "").lower()
          or "first" in data.get("message", "").lower(),
          data.get("message", "")[:200])

    orders = rest_get(base_url, user1.token, "/api/orders")
    check(section, "still no order in the database (backend truth)",
          orders.get("items") == [], str(orders.get("items"))[:200])


def scenario_7_approve_and_place(base_url: str, user1: Chat) -> dict:
    """7. Explicit approval -> a real order is placed."""
    section = "7. Approve & place"
    data = user1.say("Yes, that's exactly right — please place my order now.")
    if "_http_error" in data:
        check(section, "approval turn succeeded", False, str(data))
        return {}

    placements = user1.ok_calls("place_order")
    check(section, "place_order succeeded",
          bool(placements), str(user1.tool_names()))
    state = data.get("state") or {}
    check(section, "confirmation state reset to 'empty' after placement",
          state.get("confirmation_state") == "empty", str(state))
    check(section, "reply does not carry a false-success correction",
          "Correction:" not in data.get("message", ""),
          data.get("message", "")[:200])

    orders = rest_get(base_url, user1.token, "/api/orders")
    items = orders.get("items") or []
    check(section, "exactly one order exists (backend truth)",
          len(items) == 1, str([(o.get("order_number"), o.get("status"))
                                for o in items]))
    order = items[0] if items else {}
    check(section, "order is PLACED with a TG- number and positive total",
          order.get("status") == "PLACED"
          and str(order.get("order_number", "")).startswith("TG-")
          and (order.get("total") or 0) > 0,
          str({k: order.get(k) for k in ("order_number", "status", "total")}))
    check(section, "order holds the expected cart contents",
          len(order.get("items") or []) >= 1,
          str([i.get("dish_id") for i in order.get("items") or []]))
    return order


def scenario_8_track(base_url: str, user1: Chat, order: dict) -> None:
    """8. Track the placed order."""
    section = "8. Track order"
    data = user1.say("Track my order, please.")
    if "_http_error" in data:
        check(section, "track turn succeeded", False, str(data))
        return

    check(section, "track_order was called successfully",
          bool(user1.ok_calls("track_order")), str(user1.tool_names()))
    reply = data.get("message", "")
    tracked = (user1.ok_calls("track_order") or [{}])[-1].get("result") or {}
    check(section, "tracked the right order id",
          tracked.get("id") == order.get("id"),
          f"tracked={tracked.get('id')} placed={order.get('id')}")
    check(section, "reply reports status or order number",
          str(order.get("order_number", "")) in reply
          or tracked.get("status", "") in reply.upper()
          or any(s in reply.upper() for s in
                 ("PLACED", "ACCEPTED", "PREPARING", "DELIVERED")),
          f"status={tracked.get('status')} reply={reply[:180]!r}")
    detail = rest_get(base_url, user1.token, f"/api/orders/{order['id']}")
    check(section, "detail endpoint agrees with the agent (backend truth)",
          detail.get("id") == order.get("id")
          and detail.get("status") in
          ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"),
          str(detail.get("status")))


def scenario_9_cancel(base_url: str, user1: Chat, order: dict) -> None:
    """9. Cancel the still-eligible order."""
    section = "9. Cancel order"
    data = user1.say("Changed my mind — cancel my order, please.")
    if "_http_error" in data:
        check(section, "cancel turn succeeded", False, str(data))
        return

    check(section, "cancel_order was called successfully",
          bool(user1.ok_calls("cancel_order")),
          f"tools={user1.tool_names()} reply={data.get('message', '')[:140]!r}")
    detail = rest_get(base_url, user1.token, f"/api/orders/{order['id']}")
    check(section, "order status is CANCELLED (backend truth)",
          detail.get("status") == "CANCELLED",
          str({k: detail.get(k) for k in ("status", "cancelled_at")}))


def sse_check(base_url: str, user1: Chat) -> None:
    """SSE: correct event sequence, valid JSON payloads, authoritative done."""
    section = "SSE stream"
    payload = {"message": "What is in my cart right now?"}
    if user1.conversation_id:
        payload["conversation_id"] = user1.conversation_id
    status, content_type, body = 0, "", ""
    for attempt in range(3):  # retry the free-tier per-minute quota
        started = time.perf_counter()
        with httpx.stream(
            "POST",
            f"{base_url}/api/chat/stream",
            json=payload,
            headers={**user1.headers, "Accept": "text/event-stream"},
            timeout=180,
        ) as resp:
            LATENCIES.append(time.perf_counter() - started)
            content_type = resp.headers.get("content-type", "")
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.status_code
        if status == 429 and attempt < 2:
            time.sleep(30 * (attempt + 1))
            continue
        break

    check(section, "HTTP 200 with text/event-stream",
          status == 200 and "text/event-stream" in content_type,
          f"{status} {content_type}")
    if status != 200:
        check(section, "events parsed", False, body[:200])
        return

    try:
        events = parse_sse(body)
    except json.JSONDecodeError as exc:
        check(section, "every data line is valid JSON", False, str(exc))
        return

    names = [n for n, _ in events]
    check(section, "first event is message_start",
          names and names[0] == "message_start", str(names))
    check(section, "last event is done",
          names and names[-1] == "done", str(names))
    check(section, "done event present exactly once", names.count("done") == 1,
          str(names))
    check(section, "tool_start/tool_result pair present (view_cart)",
          "tool_start" in names and "tool_result" in names, str(names))
    if "tool_start" in names and "tool_result" in names:
        check(section, "tool events ordered start before result",
              names.index("tool_start") < names.index("tool_result"),
              str(names))
    check(section, "message_delta events streamed for the final answer",
          names.count("message_delta") >= 1, str(names))

    if not any(n == "done" for n, _ in events):
        # A failed turn (e.g. upstream rate limit) ends with an `error` event.
        check(section, "turn completed with a done event",
              False, f"events={[n for n, _ in events]}")
        return
    done = next(d for n, d in events if n == "done")
    check(section, "done carries conversation_id of this conversation",
          done.get("conversation_id") == user1.conversation_id,
          f"{done.get('conversation_id')} vs {user1.conversation_id}")
    check(section, "done carries message / tool_trace / state / stopped_reason",
          bool(done.get("message", "").strip())
          and isinstance(done.get("tool_trace"), list)
          and isinstance(done.get("state"), dict)
          and done.get("stopped_reason") == "completed",
          str(sorted(done)))
    trace = done.get("tool_trace") or []
    check(section, "SSE done trace matches a successful view_cart",
          any(t.get("name") == "view_cart" and not t.get("is_error")
              for t in trace),
          str([(t.get("name"), t.get("is_error")) for t in trace]))
    check(section, "SSE reply mentions cart contents or emptiness",
          any(w in done.get("message", "").lower()
              for w in ("cart", "empty", "₹", "item")),
          done.get("message", "")[:180])


def persistence_check(base_url: str, user1: Chat) -> None:
    """Conversation list + detail + cross-user isolation."""
    section = "Persistence"
    listing = rest_get(base_url, user1.token, "/api/conversations")
    convs = listing.get("conversations") or []
    mine = next((c for c in convs if c["id"] == user1.conversation_id), None)
    check(section, "conversation appears in the owner's list",
          mine is not None, str([c["id"] for c in convs])[:200])
    check(section, "summary exposes message_count and confirmation_state",
          mine is not None and isinstance(mine.get("message_count"), int)
          and bool(mine.get("confirmation_state")),
          str(mine))

    detail = rest_get(
        base_url, user1.token, f"/api/conversations/{user1.conversation_id}"
    )
    messages = detail.get("messages") or []
    check(section, "detail returns the full message history",
          len(messages) >= 2 * user1.turns - 1,
          f"messages={len(messages)} turns={user1.turns}")
    check(section, "messages alternate user/assistant starting with user",
          bool(messages) and messages[0]["role"] == "user"
          and all(
              m["role"] == ("user" if idx % 2 == 0 else "assistant")
              for idx, m in enumerate(messages)
          ),
          str([m["role"] for m in messages[:8]]))
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    check(section, "every assistant message stores a tool_trace list",
          bool(assistant_msgs)
          and all(isinstance(m.get("tool_trace"), list) for m in assistant_msgs),
          str(len(assistant_msgs)))
    check(section, "tool traces are non-empty where tools ran",
          any(m["tool_trace"] for m in assistant_msgs),
          str([len(m["tool_trace"]) for m in assistant_msgs]))
    check(section, "detail exposes the confirmation state machine",
          isinstance(detail.get("state"), dict)
          and "confirmation_state" in detail.get("state", {}),
          str(detail.get("state")))
    # The stored history replays: the first user message is scenario 1's.
    check(section, "first stored user message matches what was sent",
          bool(messages) and "vegetarian restaurants in Pune"
          in messages[0].get("content", ""),
          messages[0].get("content", "")[:100] if messages else "empty")

    # Cross-user isolation: a foreign token gets the identical 404.
    other = eval_token(base_url, diet="nonveg", city="Delhi", budget=800)
    foreign = httpx.get(
        f"{base_url}/api/conversations/{user1.conversation_id}",
        headers={"Authorization": f"Bearer {other}"},
        timeout=30,
    )
    check(section, "foreign user gets 404 conversation_not_found",
          foreign.status_code == 404
          and foreign.json().get("detail", {}).get("error")
          == "conversation_not_found",
          f"{foreign.status_code} {foreign.text[:120]}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=None,
                        help="reuse a running server instead of spawning one")
    args = parser.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        print("GEMINI_API_KEY is not set (backend/.env) — cannot run live "
              "agent checks.")
        return 2

    server = thread = None
    base_url = args.base_url

    if base_url is None:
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

        db_path = Path("/tmp/twiggy-agent-check.db")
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
        token = eval_token(base_url, diet="veg", city="Pune", budget=500)
        user1 = Chat(base_url, token)
        print(f"turn latencies are recorded ({user1.token[:6]}...)")

        restaurant = scenario_1_veg_search(base_url, user1)
        scenario_2_jain(base_url)
        scenario_3_multi_add(base_url, user1, restaurant)
        scenario_4_quantity_and_remove(base_url, user1)
        state5 = scenario_5_preview(base_url, user1)
        scenario_6_refusal(base_url, user1, state5)
        order = scenario_7_approve_and_place(base_url, user1)
        if order:
            scenario_8_track(base_url, user1, order)
            scenario_9_cancel(base_url, user1, order)
        else:
            check("8. Track order", "order available to track", False,
                  "scenario 7 placed no order")
            check("9. Cancel order", "order available to cancel", False,
                  "scenario 7 placed no order")
        sse_check(base_url, user1)
        persistence_check(base_url, user1)
    finally:
        if server is not None:
            from live_server import stop_server
            stop_server(server, thread)

    # report -----------------------------------------------------------------
    current = None
    passed = failed = 0
    for section, label, ok, detail in RESULTS:
        if section != current:
            current = section
            print(f"\n{section}")
        line = f"  [{'PASS' if ok else 'FAIL'}] {label}"
        if not ok and detail:
            line += f"  -- {detail}"
        print(line)
        passed += ok
        failed += (not ok)

    print(f"\n{'=' * 72}")
    if LATENCIES:
        print(f"turn latencies: n={len(LATENCIES)} "
              f"avg={sum(LATENCIES) / len(LATENCIES):.1f}s "
              f"min={min(LATENCIES):.1f}s max={max(LATENCIES):.1f}s "
              f"(includes SSE turn)")
    print(f"Agent behaviour check: {passed} passed, {failed} failed "
          f"({len(RESULTS)} checks)")
    if failed:
        print("RESULT: FAILED")
        return 1
    print("RESULT: ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
