"""Chat API tests: authentication, validation, turns, isolation, streaming.

Every turn runs against the live server with a scripted ``FakeGemini`` —
the real orchestrator, real MCP bridge and real database are exercised, but
no paid API call is made. Order-confirmation safety lives in
``test_agent_order_safety.py``.
"""

import json

import httpx
import pytest

from app.agent import get_gemini_gateway
from app.agent.gemini import GeminiGateway
from app.main import app as fastapi_app
from fake_gemini import FakeGemini, call, calls, text, use_fake_gateway
from helpers import VEG_DISH, add_dish, auth, eval_user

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


@pytest.fixture()
def api(live_base_url):
    with httpx.Client(base_url=live_base_url, timeout=30) as client:
        yield client


def token_for(api, **profile) -> str:
    return eval_user(api, **profile)


def chat(api, token, message, conversation_id=None):
    payload = {"message": message}
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    return api.post("/api/chat", json=payload, headers=auth(token))


def parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.split("\n\n"):
        block = block.strip("\n")
        if not block:
            continue
        name, data = None, None
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        assert name is not None and data is not None, block
        events.append((name, data))
    return events


# --- authentication and validation ------------------------------------------


def test_chat_requires_authentication(api):
    response = api.post("/api/chat", json={"message": "hi"})
    assert response.status_code == 401

    response = api.post("/api/chat/stream", json={"message": "hi"})
    assert response.status_code == 401

    response = api.get("/api/conversations")
    assert response.status_code == 401


def test_chat_rejects_bad_requests(api):
    token = token_for(api)
    cases = [
        {},  # missing message
        {"message": ""},  # empty
        {"message": "x" * 4001},  # too long
        {"message": 123},  # wrong type
        {"message": "hi", "conversation_id": ""},  # empty id
        {"message": "hi", "conversation_id": 12},  # wrong type
    ]
    for body in cases:
        response = api.post("/api/chat", json=body, headers=auth(token))
        assert response.status_code == 422, (body, response.text)


def test_unknown_conversation_id_is_404(api):
    token = token_for(api)
    response = chat(api, token, "hello", conversation_id="f" * 32)
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert detail["error"] == "conversation_not_found"


def test_foreign_conversation_id_returns_identical_404(api):
    owner = token_for(api)
    stranger = token_for(api)
    fake = FakeGemini([text("mine")])
    with use_fake_gateway(fake):
        created = chat(api, owner, "mine")
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    foreign = chat(api, stranger, "steal", conversation_id=conversation_id)
    unknown = chat(api, stranger, "steal", conversation_id="0" * 32)
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json()


# --- plain turns ------------------------------------------------------------


def test_text_turn_returns_reply_trace_and_state(api):
    token = token_for(api, diet="jain", city="Pune", budget=750)
    fake = FakeGemini([text("Hello from Genie!")])

    with use_fake_gateway(fake):
        response = chat(api, token, "hi there")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["message"] == "Hello from Genie!"
    assert body["tool_trace"] == []
    assert body["state"]["confirmation_state"] == "empty"
    assert body["conversation_id"]
    assert body["stopped_reason"] == "completed"

    # The model saw the authenticated profile and the real tool set.
    seen = fake.calls[0]
    assert "Diet: jain" in seen["system"]
    assert "City: Pune" in seen["system"]
    assert "Default budget: ₹750" in seen["system"]
    assert {d.name for d in seen["tools"]} == TOOL_NAMES


def test_new_conversation_created_when_id_omitted(api):
    token = token_for(api)
    fake = FakeGemini([text("one"), text("two")])

    with use_fake_gateway(fake):
        first = chat(api, token, "first").json()
        second = chat(api, token, "second").json()

    assert first["conversation_id"] != second["conversation_id"]


def test_multi_turn_history_is_replayed_to_the_model(api):
    token = token_for(api)
    fake = FakeGemini([text("I found 3 places."), text("R001 is open now.")])

    with use_fake_gateway(fake):
        first = chat(api, token, "find restaurants").json()
        second = chat(api, token, "is the first one open?", first["conversation_id"]).json()

    assert second["conversation_id"] == first["conversation_id"]
    replayed = fake.calls[1]["contents"]
    texts = [
        part.text
        for content in replayed
        for part in (content.parts or [])
        if getattr(part, "text", None)
    ]
    assert "find restaurants" in texts
    assert "I found 3 places." in texts
    assert "is the first one open?" in texts
    # The user message of this turn is last.
    assert replayed[-1].role == "user"
    assert replayed[-1].parts[0].text == "is the first one open?"


def test_model_invented_tool_name_is_reported_not_crashed(api):
    token = token_for(api)
    fake = FakeGemini([calls(call("drop_database", id="x1")), text("Could not do that.")])

    with use_fake_gateway(fake):
        response = chat(api, token, "drop everything")

    assert response.status_code == 200
    entry = response.json()["tool_trace"][0]
    assert entry["name"] == "drop_database"
    assert entry["is_error"] is True
    assert entry["error"] == "unknown_tool"
    assert entry["result"] is None


def test_multiple_tool_calls_in_one_model_response(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        [
            calls(call("view_cart", id="c1"), call("preview_order", id="c2")),
            text("Cart and preview retrieved."),
        ]
    )

    with use_fake_gateway(fake):
        response = chat(api, token, "what is my cart and final total?")

    trace = response.json()["tool_trace"]
    assert [entry["name"] for entry in trace] == ["view_cart", "preview_order"]
    assert all(entry["round"] == 1 for entry in trace)
    assert all(entry["is_error"] is False for entry in trace)
    # Results came from the real backend, not from the model.
    assert trace[0]["result"]["subtotal"] > 0
    assert trace[1]["result"]["confirmation_id"]


# --- failure handling -------------------------------------------------------


def test_missing_gemini_key_returns_structured_503(api):
    token = token_for(api)
    original = fastapi_app.dependency_overrides.get(get_gemini_gateway)
    fastapi_app.dependency_overrides[get_gemini_gateway] = lambda: GeminiGateway(
        api_key="", model="gemini-2.5-flash"
    )
    try:
        response = chat(api, token, "hello")
    finally:
        if original is None:
            fastapi_app.dependency_overrides.pop(get_gemini_gateway, None)
        else:
            fastapi_app.dependency_overrides[get_gemini_gateway] = original

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["error"] == "gemini_not_configured"
    assert detail["message"]


def test_gemini_outage_maps_to_503_response(api):
    from app.agent.errors import AgentError

    token = token_for(api)
    fake = FakeGemini([AgentError(503, "gemini_unavailable", "the AI service is temporarily unavailable")])

    with use_fake_gateway(fake):
        response = chat(api, token, "hello")

    assert response.status_code == 503
    assert response.json()["detail"]["error"] == "gemini_unavailable"


def test_failed_turn_stores_a_failure_reply_not_a_dangling_user_message(api):
    """A failed turn must not leave the user's message unanswered.

    The user message is committed at turn start, so the error path has to
    append an assistant reply: otherwise the stored history breaks role
    alternation and the next turn starts from a dangling prompt.
    """
    from app.agent.errors import AgentError

    token = token_for(api)
    fake = FakeGemini([AgentError(429, "gemini_rate_limited", "slow down")])

    with use_fake_gateway(fake):
        response = chat(api, token, "hello")

    assert response.status_code == 429

    listed = api.get("/api/conversations", headers=auth(token)).json()["conversations"]
    assert len(listed) == 1
    detail = api.get(
        f"/api/conversations/{listed[0]['id']}", headers=auth(token)
    ).json()
    messages = detail["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert "gemini_rate_limited" in messages[1]["content"]
    assert messages[1]["tool_trace"] == []  # no tool success is ever claimed


def test_mcp_unavailable_fails_fast_without_model_calls(api):
    import socket

    from app.core.config import settings

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    dead_port = sock.getsockname()[1]
    sock.close()

    token = token_for(api)
    fake = FakeGemini([])  # must never be called: discovery fails first
    original_base = settings.mcp_base_url
    settings.mcp_base_url = f"http://127.0.0.1:{dead_port}"
    try:
        with use_fake_gateway(fake):
            response = chat(api, token, "hello")
    finally:
        settings.mcp_base_url = original_base

    assert response.status_code == 502
    assert response.json()["detail"]["error"] == "mcp_unavailable"
    assert fake.calls == []  # no model call was wasted on a dead tool service


def test_max_tool_round_budget_stops_the_loop(api):
    from app.core.config import settings

    token = token_for(api)
    # The model keeps requesting tools forever; the budget must stop it.
    fake = FakeGemini(
        [
            calls(call("view_cart", id="r1")),
            calls(call("view_cart", id="r2")),
            calls(call("view_cart", id="r3")),
        ]
    )
    original = settings.agent_max_tool_rounds
    settings.agent_max_tool_rounds = 2
    try:
        with use_fake_gateway(fake):
            response = chat(api, token, "keep going")
    finally:
        settings.agent_max_tool_rounds = original

    assert response.status_code == 200
    body = response.json()
    assert body["stopped_reason"] == "max_tool_rounds"
    assert "tool-call limit" in body["message"]
    assert len(body["tool_trace"]) == 2  # only the budgeted rounds ran
    assert len(fake.calls) == 3  # third call hit the limit and was not executed


# --- conversation retrieval -------------------------------------------------


def test_conversation_retrieval_and_ownership(api):
    token = token_for(api)
    stranger = token_for(api)
    fake = FakeGemini([text("Done.")])

    with use_fake_gateway(fake):
        created = chat(api, token, "hello").json()
    conversation_id = created["conversation_id"]

    listed = api.get("/api/conversations", headers=auth(token))
    assert listed.status_code == 200
    assert conversation_id in [c["id"] for c in listed.json()["conversations"]]

    detail = api.get(f"/api/conversations/{conversation_id}", headers=auth(token))
    assert detail.status_code == 200
    body = detail.json()
    assert [(m["role"], m["content"]) for m in body["messages"]] == [
        ("user", "hello"),
        ("assistant", "Done."),
    ]
    assert body["state"]["confirmation_state"] == "empty"

    # Another user sees nothing of it.
    assert (
        api.get(f"/api/conversations/{conversation_id}", headers=auth(stranger)).status_code
        == 404
    )
    assert api.get("/api/conversations", headers=auth(stranger)).json()[
        "conversations"
    ] == []


def test_conversation_detail_never_leaks_credentials(api):
    token = token_for(api)
    fake = FakeGemini([text("Sure.")])
    with use_fake_gateway(fake):
        created = chat(api, token, "hello").json()

    raw = api.get(
        f"/api/conversations/{created['conversation_id']}", headers=auth(token)
    ).text
    assert token not in raw
    assert "GEMINI" not in raw and "api_key" not in raw


# --- streaming --------------------------------------------------------------


def test_streaming_emits_documented_event_sequence(api):
    token = token_for(api)
    fake = FakeGemini(
        [calls(call("view_cart", id="s1")), text("Your cart is empty.")]
    )

    with use_fake_gateway(fake):
        with api.stream(
            "POST", "/api/chat/stream", json={"message": "show my cart"}, headers=auth(token)
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            raw = response.read().decode()

    events = parse_sse(raw)
    names = [name for name, _ in events]
    assert names == [
        "message_start",
        "tool_start",
        "tool_result",
        "message_delta",
        "message_delta",
        "done",
    ]

    start = events[0][1]
    assert start["conversation_id"]

    tool_start = events[1][1]
    assert tool_start["name"] == "view_cart"
    assert tool_start["round"] == 1
    assert tool_start["id"] == "s1"
    assert tool_start["arguments"] == {}

    tool_result = events[2][1]
    assert tool_result["payload"]["is_error"] is False
    assert tool_result["payload"]["result"]["subtotal"] == 0

    deltas = events[3][1]["text"] + events[4][1]["text"]
    assert deltas == "Your cart is empty."

    done = events[5][1]
    assert done["message"] == "Your cart is empty."
    assert done["state"]["confirmation_state"] == "empty"
    assert done["tool_trace"][0]["name"] == "view_cart"
    # Every event is valid JSON with a "type" field.
    for _, data in events:
        assert data["type"]


def test_streaming_tool_error_event(api):
    token = token_for(api)
    fake = FakeGemini(
        [calls(call("place_order", {"confirmation_id": "bogus"}, id="e1")), text("That id is invalid.")]
    )

    with use_fake_gateway(fake):
        with api.stream(
            "POST", "/api/chat/stream", json={"message": "place it"}, headers=auth(token)
        ) as response:
            raw = response.read().decode()

    events = parse_sse(raw)
    names = [name for name, _ in events]
    assert "tool_error" in names
    error_payload = next(d for n, d in events if n == "tool_error")["payload"]
    assert error_payload["is_error"] is True
    assert error_payload["error"] == "confirmation_required"


def test_streaming_error_event_for_model_failure(api):
    from app.agent.errors import AgentError

    token = token_for(api)
    fake = FakeGemini([AgentError(429, "gemini_rate_limited", "the AI service is rate limiting requests, please retry shortly")])

    with use_fake_gateway(fake):
        with api.stream(
            "POST", "/api/chat/stream", json={"message": "hi"}, headers=auth(token)
        ) as response:
            assert response.status_code == 200  # SSE is established first
            raw = response.read().decode()

    events = parse_sse(raw)
    assert [name for name, _ in events] == ["message_start", "error"]
    assert events[-1][1]["error"] == "gemini_rate_limited"
    assert events[-1][1]["status"] == 429


def test_streaming_unknown_conversation_is_404_before_stream(api):
    token = token_for(api)
    with api.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "hi", "conversation_id": "a" * 32},
        headers=auth(token),
    ) as response:
        assert response.status_code == 404
        response.read()
