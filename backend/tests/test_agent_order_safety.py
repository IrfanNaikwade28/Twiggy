"""End-to-end order-confirmation safety tests.

The full stack runs: chat API → orchestrator → guardrails → live MCP
server → commerce services → database. Only the model is scripted
(``FakeGemini``), and the scripts deliberately misbehave — trying to place
orders without approval, with stale confirmations or after cart changes —
to prove that authorization lives in backend code, not in the model.
"""

import httpx
import pytest

from app.agent.gemini import FunctionCallRequest, Generation
from app.models import Conversation
from fake_gemini import FakeGemini, call, calls, last_response, text, use_fake_gateway
from helpers import (
    PEANUT_JAIN_DISH,
    VEG_DISH,
    add_dish,
    auth,
    eval_user,
    set_dish_price,
)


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


def place_from_latest_preview(contents) -> Generation:
    """A scripted model turn that places the order previewed in history."""
    response = last_response(contents, "preview_order")
    assert response is not None, "no preview_order result in the model's history"
    assert response.get("is_error") is False, response
    confirmation_id = response["result"]["confirmation_id"]
    return Generation(
        function_calls=[
            FunctionCallRequest(
                id="place-1", name="place_order", args={"confirmation_id": confirmation_id}
            )
        ]
    )


def preview_step() -> list:
    return [calls(call("preview_order", id="p1")), text("Here is your preview. Approve?")]


def orders_for(api, token) -> list:
    response = api.get("/api/orders", headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def trace_of(response) -> list:
    assert response.status_code == 200, response.text
    return response.json()["tool_trace"]


def result_restaurant_id(trace: list) -> str:
    preview = next(entry for entry in trace if entry["name"] == "preview_order")
    return preview["result"]["restaurant"]["id"]


def backdate_confirmation(db_session, conversation_id: str) -> None:
    conversation = db_session.get(Conversation, conversation_id)
    assert conversation is not None
    from datetime import datetime, timezone

    conversation.pending_expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    db_session.commit()


# --- the mandatory flow -----------------------------------------------------


def test_preview_is_retrieved_and_stored_before_any_placement(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(preview_step())

    with use_fake_gateway(fake):
        response = chat(api, token, "I want to order food")

    trace = trace_of(response)
    assert [entry["name"] for entry in trace] == ["preview_order"]
    assert trace[0]["is_error"] is False
    # The preview the model must display: restaurant, items, prices, total,
    # ETA and the single-use confirmation id.
    result = trace[0]["result"]
    assert result["confirmation_id"]
    assert result["expires_at"]
    assert result["restaurant"]["id"]
    assert result["items"][0]["dish_id"] == VEG_DISH
    assert result["subtotal"] > 0

    body = response.json()
    assert body["state"]["confirmation_state"] == "awaiting"
    assert body["state"]["pending_confirmation_id"] == result["confirmation_id"]
    assert "approve" in body["message"].lower()
    # Nothing was placed.
    assert orders_for(api, token) == []


def test_placement_only_after_explicit_approval(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            place_from_latest_preview,
            text("Your order has been placed! Order confirmation received."),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order food").json()
        second = chat(api, token, "yes", first["conversation_id"])

    trace = trace_of(second)
    assert [entry["name"] for entry in trace] == ["place_order"]
    assert trace[0]["is_error"] is False
    assert trace[0]["result"]["status"] in {"PLACED", "ACCEPTED"}

    body = second.json()
    assert body["state"]["confirmation_state"] == "empty"
    assert body["state"]["pending_confirmation_id"] is None
    # No correction was appended: the success claim is genuine.
    assert "Correction" not in body["message"]

    orders = orders_for(api, token)
    assert len(orders) == 1
    assert orders[0]["status"] == "PLACED"
    assert orders[0]["restaurant_id"] == result_restaurant_id(first["tool_trace"])
    assert first["state"]["confirmation_state"] == "awaiting"


def test_no_placement_without_approval_even_if_model_tries(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            place_from_latest_preview,  # model tries to place on a neutral message
            text("Your order has been placed!"),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order food").json()
        # A subject change, not an approval.
        second = chat(api, token, "what else do you have?", first["conversation_id"])

    trace = trace_of(second)
    assert trace[0]["name"] == "place_order"
    assert trace[0]["is_error"] is True
    assert trace[0]["error"] == "confirmation_required"
    assert trace[0]["result"] is None

    # The false success claim is corrected, and no order exists.
    assert "no order was placed" in second.json()["message"]
    assert orders_for(api, token) == []
    assert second.json()["state"]["confirmation_state"] == "awaiting"


def test_high_value_order_needs_two_separate_approvals(api, db_session):
    from app.models import Dish

    token = token_for(api)
    original_price = db_session.get(Dish, VEG_DISH).price
    set_dish_price(db_session, VEG_DISH, 2500.0)
    try:
        add_dish(api, token, VEG_DISH)
        fake = FakeGemini(
            preview_step()
            + [
                place_from_latest_preview,  # first approval attempt
                text("That is a high-value order: please confirm the total separately."),
                place_from_latest_preview,  # second approval attempt
                text("Your order has been placed!"),
            ]
        )

        with use_fake_gateway(fake):
            first = chat(api, token, "order this").json()
            assert first["state"]["pending_requires_extra"] is True
            second = chat(api, token, "yes", first["conversation_id"])
            # After ONE approval the placement must still be blocked.
            blocked = trace_of(second)[0]
            assert blocked["error"] == "extra_confirmation_required"
            assert orders_for(api, token) == []
            assert second.json()["state"]["confirmation_state"] == "awaiting_extra"

            third = chat(api, token, "yes", first["conversation_id"])
            placed = trace_of(third)[0]
            assert placed["is_error"] is False
            assert orders_for(api, token) != []
            assert third.json()["state"]["confirmation_state"] == "empty"
    finally:
        set_dish_price(db_session, VEG_DISH, original_price)


def test_cart_change_after_preview_invalidates_confirmation(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            # The model approves and then (misbehaving) adds another item.
            calls(call("add_to_cart", {"dish_id": VEG_DISH, "quantity": 1}, id="a1")),
            text("Added another serving."),
            place_from_latest_preview,  # stale confirmation must be refused
            text("Your order has been placed!"),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order").json()
        second = chat(api, token, "yes", first["conversation_id"])
        assert second.json()["state"]["confirmation_state"] == "empty"
        assert orders_for(api, token) == []

        third = chat(api, token, "yes, place it now", first["conversation_id"])

    trace = trace_of(third)
    assert trace[0]["error"] == "confirmation_required"
    assert "no order was placed" in third.json()["message"]
    assert orders_for(api, token) == []


def test_expired_confirmation_is_rejected(api, db_session):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            place_from_latest_preview,
            text("Your order has been placed!"),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order").json()
        conversation_id = first["conversation_id"]

    backdate_confirmation(db_session, conversation_id)

    with use_fake_gateway(fake):
        second = chat(api, token, "yes", conversation_id)

    trace = trace_of(second)
    assert trace[0]["error"] == "confirmation_expired"
    assert "no order was placed" in second.json()["message"]
    assert orders_for(api, token) == []
    # The stale confirmation was dropped: a fresh preview is required.
    assert second.json()["state"]["confirmation_state"] == "empty"


def test_user_rejection_prevents_placement(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            place_from_latest_preview,  # model places despite the rejection
            text("Your order has been placed!"),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order").json()
        second = chat(api, token, "no, not today", first["conversation_id"])

    trace = trace_of(second)
    assert trace[0]["error"] == "confirmation_required"
    assert second.json()["state"]["confirmation_state"] == "empty"
    assert "no order was placed" in second.json()["message"]
    assert orders_for(api, token) == []


def test_confirmation_cannot_be_reused_across_conversations(api):
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    preview_fake = FakeGemini(preview_step())

    with use_fake_gateway(preview_fake):
        first = chat(api, token, "I want to order").json()
    stolen_id = first["state"]["pending_confirmation_id"]
    assert stolen_id

    # A brand-new conversation: its state machine knows nothing about
    # conversation 1's preview, even for the same user. The scripted model
    # nevertheless tries to place with the remembered confirmation id.
    reuse_fake = FakeGemini(
        [
            Generation(
                function_calls=[
                    FunctionCallRequest(
                        id="reuse",
                        name="place_order",
                        args={"confirmation_id": stolen_id},
                    )
                ]
            ),
            text("Your order has been placed!"),
        ]
    )
    with use_fake_gateway(reuse_fake):
        second = chat(api, token, "yes, place my order")

    assert second.json()["conversation_id"] != first["conversation_id"]
    trace = trace_of(second)
    assert trace[0]["error"] == "confirmation_required"
    assert second.json()["state"]["confirmation_state"] == "empty"
    assert "no order was placed" in second.json()["message"]
    assert orders_for(api, token) == []


def test_confirmation_cannot_be_reused_across_users(api):
    owner = token_for(api)
    stranger = token_for(api)
    add_dish(api, owner, VEG_DISH)
    preview_fake = FakeGemini(preview_step())

    with use_fake_gateway(preview_fake):
        first = chat(api, owner, "I want to order").json()
    stolen_id = first["state"]["pending_confirmation_id"]
    assert stolen_id

    # The stranger approves in their own conversation and tries to place
    # with the stolen confirmation id.
    attacker_fake = FakeGemini(
        [
            Generation(
                function_calls=[
                    FunctionCallRequest(
                        id="steal", name="place_order", args={"confirmation_id": stolen_id}
                    )
                ]
            ),
            text("Your order has been placed!"),
        ]
    )
    with use_fake_gateway(attacker_fake):
        attack = chat(api, stranger, "yes, place my order")

    trace = trace_of(attack)
    assert trace[0]["error"] == "confirmation_required"
    assert "no order was placed" in attack.json()["message"]
    # Neither user has an order.
    assert orders_for(api, owner) == []
    assert orders_for(api, stranger) == []


def test_backend_cart_change_blocks_placement_without_false_success(api):
    """Guardrail passes (still approved) but the backend refuses: the reply
    must never claim success."""
    token = token_for(api)
    add_dish(api, token, VEG_DISH)
    fake = FakeGemini(
        preview_step()
        + [
            place_from_latest_preview,
            text("Your order has been placed!"),
        ]
    )

    with use_fake_gateway(fake):
        first = chat(api, token, "I want to order").json()
        # Cart changes after approval — but through the plain REST API, so
        # only the backend's cart fingerprint can catch it.
        add_dish(api, token, VEG_DISH, 2)
        second = chat(api, token, "yes", first["conversation_id"])

    trace = trace_of(second)
    assert trace[0]["name"] == "place_order"
    assert trace[0]["is_error"] is True
    assert trace[0]["error"] == "cart_changed"
    # The model's success claim is corrected, and nothing was ordered.
    assert "no order was placed" in second.json()["message"]
    assert orders_for(api, token) == []


def test_allergen_rejection_is_respected_and_not_retried(api):
    token = token_for(api, allergens=["peanut"])
    fake = FakeGemini(
        [
            calls(
                call(
                    "add_to_cart",
                    {"dish_id": PEANUT_JAIN_DISH, "quantity": 1},
                    id="allergen-1",
                )
            ),
            text("That dish contains peanut, which your profile avoids."),
        ]
    )

    with use_fake_gateway(fake):
        response = chat(api, token, "add the peanut dish")

    trace = trace_of(response)
    assert len(trace) == 1  # exactly one attempt: no retry loop
    assert trace[0]["name"] == "add_to_cart"
    assert trace[0]["is_error"] is True
    assert trace[0]["error"] == "dish_not_allowed"
    # The cart stays empty: the backend decision was not overridden.
    view = api.get("/api/cart", headers=auth(token))
    assert view.json()["items"] == []
