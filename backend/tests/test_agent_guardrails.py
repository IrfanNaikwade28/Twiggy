"""Order-confirmation guardrail tests (pure state machine, no network).

These pin down the safety-critical rules: an approval without a preview
authorizes nothing, a high-value order needs two approvals, expiry and cart
changes invalidate the confirmation, rejections clear it, and a failed
placement can never be reported as a success.
"""

from datetime import timedelta

from app.agent import guardrails
from app.models import Conversation
from app.models.base import utcnow

NOW = utcnow()


def conversation(state: str = "empty", **overrides) -> Conversation:
    conv = Conversation(
        id="c" + state,
        user_id=1,
        confirmation_state=state,
        pending_confirmation_id=overrides.get("confirmation_id"),
        pending_total=overrides.get("total"),
        pending_requires_extra=overrides.get("requires_extra", False),
        pending_expires_at=overrides.get("expires_at"),
    )
    return conv


def preview(cid: str = "CONF1", total: float = 500.0, extra: bool = False, ttl_minutes: int = 10):
    return {
        "confirmation_id": cid,
        "total": total,
        "requires_extra_confirmation": extra,
        "expires_at": (NOW + timedelta(minutes=ttl_minutes)).isoformat(),
    }


# --- message classification -------------------------------------------------


def test_approval_variants():
    for message in (
        "yes",
        "Yes, please",
        "ok",
        "sure",
        "confirm",
        "go ahead",
        "place my order",
        "yes place the order",
        "y",
        "that works",
    ):
        assert guardrails.classify_message(message) == "approve", message


def test_rejection_variants():
    for message in ("no", "Nope", "nah", "cancel", "stop", "never mind", "no thanks"):
        assert guardrails.classify_message(message) == "reject", message


def test_mixed_approval_with_change_is_neutral():
    # "yes, but ..." must never authorize placement.
    assert guardrails.classify_message("yes, but remove the dessert") == "neutral"
    assert guardrails.classify_message("yes, actually add a Coke") == "neutral"
    assert guardrails.classify_message("change it to three") == "neutral"


def test_ordinary_messages_are_neutral():
    for message in ("", "show me the menu", "what is my total?", "yolo", "not bad"):
        assert guardrails.classify_message(message) == "neutral", message


# --- state transitions ------------------------------------------------------


def test_approval_without_preview_authorizes_nothing():
    conv = conversation("empty")
    guardrails.apply_user_message(conv, "yes, place my order", NOW)
    assert conv.confirmation_state == "empty"


def test_preview_then_approval_reaches_approved():
    conv = conversation("empty")
    guardrails.record_preview(conv, preview())
    assert conv.confirmation_state == "awaiting"
    guardrails.apply_user_message(conv, "yes", NOW)
    assert conv.confirmation_state == "approved"
    assert conv.approved_at is not None


def test_high_value_needs_two_separate_approvals():
    conv = conversation("empty")
    guardrails.record_preview(conv, preview(total=2500.0, extra=True))
    guardrails.apply_user_message(conv, "yes", NOW)
    assert conv.confirmation_state == "awaiting_extra"
    # First approval alone must not allow placement.
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) == (
        "extra_confirmation_required"
    )
    guardrails.apply_user_message(conv, "yes", NOW)
    assert conv.confirmation_state == "approved"
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) is None


def test_non_approval_message_demotes_approved():
    conv = conversation("approved", confirmation_id="CONF1")
    guardrails.apply_user_message(conv, "show me something else", NOW)
    assert conv.confirmation_state == "awaiting"
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) == (
        "confirmation_required"
    )


def test_rejection_clears_pending_confirmation():
    conv = conversation("approved", confirmation_id="CONF1")
    guardrails.apply_user_message(conv, "no, cancel that", NOW)
    assert conv.confirmation_state == "empty"
    assert conv.pending_confirmation_id is None
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) == (
        "confirmation_required"
    )


def test_fresh_preview_of_a_different_cart_supersedes_approval():
    conv = conversation("approved", confirmation_id="OLD", total=500.0)
    guardrails.record_preview(conv, preview(cid="NEW", total=620.0))
    assert conv.confirmation_state == "awaiting"
    assert conv.pending_confirmation_id == "NEW"
    assert conv.approved_at is None


def test_repreview_of_the_same_cart_keeps_the_approval():
    # Regression: the model is instructed to show a complete preview and to
    # use the confirmation_id "returned by preview_order", so it commonly
    # re-previews in the approval turn itself. An unchanged cart must not
    # wipe the user's explicit approval — otherwise the documented
    # preview -> approve -> preview -> place flow can never place.
    conv = conversation("approved", confirmation_id="OLD", total=500.0)
    conv.approved_at = NOW
    guardrails.record_preview(conv, preview(cid="NEW", total=500.0))
    assert conv.confirmation_state == "approved"
    assert conv.pending_confirmation_id == "NEW"
    assert conv.approved_at is not None
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "NEW"}, NOW) is None
    # The old id no longer matches the newest preview.
    assert (
        guardrails.check_place_allowed(conv, {"confirmation_id": "OLD"}, NOW)
        == "confirmation_id_mismatch"
    )


def test_same_cart_repreview_keeps_high_value_first_approval():
    # The first of the two required high-value approvals must survive a
    # same-cart re-preview too, or the model could ping-pong the user
    # between approvals forever.
    conv = conversation(
        "awaiting_extra", confirmation_id="OLD", total=2500.0, requires_extra=True
    )
    guardrails.record_preview(conv, preview(cid="NEW", total=2500.0, extra=True))
    assert conv.confirmation_state == "awaiting_extra"
    guardrails.apply_user_message(conv, "yes", NOW)
    assert conv.confirmation_state == "approved"
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "NEW"}, NOW) is None

    # A different cart still wipes the progress.
    other = conversation(
        "awaiting_extra", confirmation_id="OLD", total=2500.0, requires_extra=True
    )
    guardrails.record_preview(other, preview(cid="NEW2", total=3000.0, extra=True))
    assert other.confirmation_state == "awaiting"


# --- placement gating -------------------------------------------------------


def test_place_allowed_requires_matching_confirmation_id():
    conv = conversation("approved", confirmation_id="CONF1", expires_at=NOW + timedelta(minutes=5))
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) is None
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "OTHER"}, NOW) == (
        "confirmation_id_mismatch"
    )
    assert guardrails.check_place_allowed(conv, {}, NOW) == "confirmation_id_mismatch"


def test_place_allowed_rejects_expired_confirmation():
    conv = conversation(
        "approved",
        confirmation_id="CONF1",
        expires_at=NOW - timedelta(seconds=1),
    )
    assert guardrails.check_place_allowed(conv, {"confirmation_id": "CONF1"}, NOW) == (
        "confirmation_expired"
    )
    # The blocked attempt invalidates the stale confirmation.
    payload = guardrails.blocked_payload("confirmation_expired")
    assert payload["is_error"] is True and payload["error"] == "confirmation_expired"


def test_place_blocked_in_every_non_approved_state():
    assert (
        guardrails.check_place_allowed(conversation("empty"), {"confirmation_id": "x"}, NOW)
        == "confirmation_required"
    )
    awaiting = conversation("awaiting", confirmation_id="CONF1")
    assert (
        guardrails.check_place_allowed(awaiting, {"confirmation_id": "CONF1"}, NOW)
        == "confirmation_required"
    )


# --- tool outcome bookkeeping ----------------------------------------------


def test_successful_add_to_cart_invalidates_confirmation():
    conv = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(conv, "add_to_cart", {"is_error": False, "result": {}}, NOW)
    assert conv.confirmation_state == "empty"
    assert conv.pending_confirmation_id is None


def test_failed_add_to_cart_keeps_confirmation():
    conv = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(
        conv, "add_to_cart", {"is_error": True, "error": "dish_not_allowed"}, NOW
    )
    assert conv.confirmation_state == "approved"


def test_preview_outcome_drives_state():
    conv = conversation("approved", confirmation_id="OLD")
    guardrails.note_tool_outcome(conv, "preview_order", {"is_error": False, "result": preview("NEW")}, NOW)
    assert conv.confirmation_state == "awaiting"
    assert conv.pending_confirmation_id == "NEW"

    failed = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(failed, "preview_order", {"is_error": True, "error": "cart_empty"}, NOW)
    assert failed.confirmation_state == "empty"


def test_place_order_outcomes():
    ok = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(ok, "place_order", {"is_error": False, "result": {"id": 1}}, NOW)
    assert ok.confirmation_state == "empty"  # consumed

    cart_changed = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(
        cart_changed, "place_order", {"is_error": True, "error": "cart_changed"}, NOW
    )
    assert cart_changed.confirmation_state == "empty"

    other_error = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(
        other_error, "place_order", {"is_error": True, "error": "restaurant_closed"}, NOW
    )
    # Unrelated failures keep the confirmation usable.
    assert other_error.confirmation_state == "approved"


def test_unrelated_tools_do_not_touch_state():
    conv = conversation("approved", confirmation_id="CONF1")
    guardrails.note_tool_outcome(conv, "search_restaurants", {"is_error": False, "result": {}}, NOW)
    guardrails.note_tool_outcome(conv, "view_cart", {"is_error": False, "result": {}}, NOW)
    guardrails.note_tool_outcome(conv, "track_order", {"is_error": False, "result": {}}, NOW)
    assert conv.confirmation_state == "approved"


def test_cart_editing_tools_invalidate_the_confirmation():
    # A successful quantity change or removal invalidates a preview exactly
    # like add_to_cart does; a failed edit changes nothing.
    for name in ("update_cart_item", "remove_from_cart"):
        conv = conversation("approved", confirmation_id="CONF1", total=500.0)
        guardrails.note_tool_outcome(conv, name, {"is_error": False, "result": {}}, NOW)
        assert conv.confirmation_state == "empty", name
        assert conv.pending_confirmation_id is None, name

    failed = conversation("approved", confirmation_id="CONF1", total=500.0)
    guardrails.note_tool_outcome(
        failed, "remove_from_cart", {"is_error": True, "error": "cart_item_not_found"}, NOW
    )
    assert failed.confirmation_state == "approved"


# --- false-success correction ----------------------------------------------


def test_false_success_claim_gets_correction():
    trace = [{"name": "preview_order", "payload": {"is_error": False, "result": {}}}]
    fixed = guardrails.correct_false_success("Your order has been placed!", trace)
    assert "no order was placed" in fixed


def test_true_success_claim_is_untouched():
    trace = [{"name": "place_order", "payload": {"is_error": False, "result": {"id": 7}}}]
    message = "Your order has been placed! Order #7 is confirmed."
    assert guardrails.correct_false_success(message, trace) == message


def test_negated_claim_is_untouched():
    trace: list = []
    message = "I haven't placed your order yet — the cart was emptied."
    assert guardrails.correct_false_success(message, trace) == message
    plain = "Nothing was added to the cart."
    assert guardrails.correct_false_success(plain, trace) == plain
    no_claim = "I couldn't place your order because the cart changed."
    assert guardrails.correct_false_success(no_claim, trace) == no_claim


def test_false_cancel_claim_gets_correction():
    fixed = guardrails.correct_false_success("Your order was cancelled.", [])
    assert "was not cancelled" in fixed
    trace = [{"name": "cancel_order", "payload": {"is_error": False, "result": {}}}]
    assert guardrails.correct_false_success("Your order was cancelled.", trace) == (
        "Your order was cancelled."
    )


def test_clean_message_is_untouched():
    message = "Here is your preview: 2 items, total ₹686. Please confirm."
    assert guardrails.correct_false_success(message, []) == message
