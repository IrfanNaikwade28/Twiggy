"""Order preview, placement, tracking and cancellation tests (Phase 3)."""

from datetime import datetime, timedelta, timezone

from app.services.orders import can_transition
from helpers import (
    EGG_DISH,
    NONVEG_DISH,
    VEG_DISH,
    add_dish,
    auth,
    eval_user,
    expire_confirmation,
    place,
    preview,
    set_dish_price,
    set_order_placed_at,
    set_profile_coords,
    set_restaurant_open,
)


def _add(client, token, dish_id, quantity=1):
    return add_dish(client, token, dish_id, quantity)


def _place(client, token, confirmation_id):
    return client.post(
        "/api/orders",
        json={"confirmation_id": confirmation_id},
        headers=auth(token),
    )


def _minutes_ago(minutes: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=minutes)


# --- preview ----------------------------------------------------------------


def test_preview_requires_auth(client):
    assert client.post("/api/orders/preview").status_code == 401


def test_preview_empty_cart_rejected(client):
    token = eval_user(client)
    resp = client.post("/api/orders/preview", headers=auth(token))
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "empty_cart"


def test_successful_preview(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH, quantity=2)
    body = preview(client, token)

    assert body["confirmation_id"]
    assert body["expires_at"]
    assert body["restaurant"]["id"] == "R001"
    assert len(body["items"]) == 1
    assert body["items"][0]["dish_id"] == VEG_DISH
    assert body["items"][0]["line_total"] == 343 * 2
    assert body["subtotal"] == 686
    assert body["item_count"] == 2
    assert body["requires_extra_confirmation"] is False
    assert "eta" in body
    # preview must NOT place an order
    orders = client.get("/api/orders", headers=auth(token)).json()
    assert orders["total"] == 0


def test_preview_flags_high_value_order(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH, quantity=7)  # 7 x 343 = 2401 > 2000
    body = preview(client, token)
    assert body["subtotal"] > 2000
    assert body["requires_extra_confirmation"] is True


def test_preview_rejects_closed_restaurant(client, db_session):
    token = eval_user(client)
    _add(client, token, EGG_DISH)  # R003, open
    try:
        set_restaurant_open(db_session, "R003", False)
        resp = client.post("/api/orders/preview", headers=auth(token))
        assert resp.status_code == 409
        assert resp.json()["detail"]["error"] == "restaurant_closed"
    finally:
        set_restaurant_open(db_session, "R003", True)


def test_preview_rechecks_diet_compliance(client):
    token = eval_user(client, diet="nonveg")
    _add(client, token, NONVEG_DISH)  # allowed now
    resp = client.patch(
        "/api/profile", json={"diet": "veg"}, headers=auth(token)
    )
    assert resp.status_code == 200

    resp = client.post("/api/orders/preview", headers=auth(token))
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "cart_not_allowed"
    assert detail["violations"]


# --- placement --------------------------------------------------------------


def test_place_order_success(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH, quantity=2)
    body = preview(client, token)

    resp = _place(client, token, body["confirmation_id"])
    assert resp.status_code == 200, resp.text
    order = resp.json()
    assert order["status"] == "PLACED"
    assert order["order_number"].startswith("TG-")
    assert order["total"] == 686  # recalculated from DB prices
    assert order["restaurant_id"] == "R001"
    assert len(order["items"]) == 1
    assert order["items"][0]["name"] == "Mysore Masala Dosa"  # snapshot
    assert order["items"][0]["unit_price"] == 343
    assert order["items"][0]["line_total"] == 686
    assert order["eta_minutes"] is None  # no delivery coordinates

    # cart is cleared after placement
    cart = client.get("/api/cart", headers=auth(token)).json()
    assert cart["items"] == []
    assert cart["restaurant"] is None

    # order is retrievable and listed
    got = client.get(f"/api/orders/{order['id']}", headers=auth(token))
    assert got.status_code == 200
    listed = client.get("/api/orders", headers=auth(token)).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == order["id"]


def test_order_eta_recorded_when_coordinates_available(client, db_session):
    token = eval_user(client)
    set_profile_coords(db_session, token, 13.0, 77.6)
    _add(client, token, VEG_DISH)
    body = preview(client, token)
    assert body["eta"]["available"] is True
    order = place(client, token, body["confirmation_id"])
    assert order["eta_minutes"] is not None
    assert order["eta_minutes"] >= body["eta"]["prep_minutes"]


def test_invalid_confirmation_rejected(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    resp = _place(client, token, "definitely-not-a-confirmation")
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "invalid_confirmation"
    # nothing was ordered
    assert client.get("/api/orders", headers=auth(token)).json()["total"] == 0


def test_confirmation_single_use(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    body = preview(client, token)

    first = _place(client, token, body["confirmation_id"])
    assert first.status_code == 200

    second = _place(client, token, body["confirmation_id"])
    assert second.status_code == 409
    assert second.json()["detail"]["error"] == "confirmation_already_used"
    assert client.get("/api/orders", headers=auth(token)).json()["total"] == 1


def test_expired_confirmation_rejected(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    body = preview(client, token)

    expire_confirmation(db_session, body["confirmation_id"])  # commit first

    resp = _place(client, token, body["confirmation_id"])
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "confirmation_expired"
    assert client.get("/api/orders", headers=auth(token)).json()["total"] == 0


def test_cart_changed_after_preview_rejected(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    body = preview(client, token)

    # change the cart after the preview
    resp = client.patch(
        f"/api/cart/items/{VEG_DISH}", json={"quantity": 3}, headers=auth(token)
    )
    assert resp.status_code == 200

    resp = _place(client, token, body["confirmation_id"])
    assert resp.status_code == 409
    assert resp.json()["detail"]["error"] == "cart_changed"
    assert client.get("/api/orders", headers=auth(token)).json()["total"] == 0


def test_cart_cleared_after_preview_rejected(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    body = preview(client, token)
    assert client.delete("/api/cart", headers=auth(token)).status_code == 200

    resp = _place(client, token, body["confirmation_id"])
    assert resp.status_code == 409
    assert resp.json()["detail"]["error"] == "cart_changed"


def test_placement_rejects_restaurant_closed_after_preview(client, db_session):
    token = eval_user(client)
    _add(client, token, EGG_DISH)
    body = preview(client, token)
    try:
        set_restaurant_open(db_session, "R003", False)
        resp = _place(client, token, body["confirmation_id"])
        assert resp.status_code == 409
        assert resp.json()["detail"]["error"] == "restaurant_closed"
        assert client.get("/api/orders", headers=auth(token)).json()["total"] == 0
    finally:
        set_restaurant_open(db_session, "R003", True)


def test_allergen_recheck_at_placement(client):
    token = eval_user(client, allergens=[])
    _add(client, token, "D0003")  # contains gluten + tree_nut; allowed now
    body = preview(client, token)

    resp = client.patch(
        "/api/profile", json={"allergens": ["gluten"]}, headers=auth(token)
    )
    assert resp.status_code == 200

    resp = _place(client, token, body["confirmation_id"])
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "cart_not_allowed"
    assert any(
        "gluten" in reason
        for violation in detail["violations"]
        for reason in violation["reasons"]
    )
    assert client.get("/api/orders", headers=auth(token)).json()["total"] == 0


def test_confirmation_bound_to_owning_user(client):
    token_a = eval_user(client)
    token_b = eval_user(client)

    _add(client, token_a, VEG_DISH)
    body = preview(client, token_a)

    # B cannot spend A's confirmation
    resp = _place(client, token_b, body["confirmation_id"])
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "invalid_confirmation"

    # A still can
    order = place(client, token_a, body["confirmation_id"])
    assert order["status"] == "PLACED"


def test_order_price_snapshot_survives_reference_price_change(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    body = preview(client, token)
    order = place(client, token, body["confirmation_id"])

    try:
        set_dish_price(db_session, VEG_DISH, 999)
        got = client.get(f"/api/orders/{order['id']}", headers=auth(token)).json()
        assert got["total"] == 343  # historical order unchanged
        assert got["items"][0]["unit_price"] == 343
    finally:
        set_dish_price(db_session, VEG_DISH, 343.0)


# --- isolation --------------------------------------------------------------


def test_cross_user_order_isolation(client):
    token_a = eval_user(client)
    token_b = eval_user(client)

    _add(client, token_a, VEG_DISH)
    order_a = place(client, token_a, preview(client, token_a)["confirmation_id"])

    # B cannot see, track or cancel A's order
    assert client.get(f"/api/orders/{order_a['id']}", headers=auth(token_b)).status_code == 404
    assert (
        client.post(
            f"/api/orders/{order_a['id']}/cancel", headers=auth(token_b)
        ).status_code
        == 404
    )
    assert client.get("/api/orders", headers=auth(token_b)).json()["total"] == 0
    assert client.get("/api/orders", headers=auth(token_a)).json()["total"] == 1


# --- lifecycle and simulator ------------------------------------------------


def test_valid_transition_matrix():
    assert can_transition("PLACED", "ACCEPTED")
    assert can_transition("PLACED", "CANCELLED")
    assert can_transition("ACCEPTED", "PREPARING")
    assert can_transition("ACCEPTED", "CANCELLED")
    assert can_transition("PREPARING", "OUT_FOR_DELIVERY")
    assert can_transition("OUT_FOR_DELIVERY", "DELIVERED")
    # no backward transitions, no skipping to terminal, no un-cancel
    assert not can_transition("PREPARING", "PLACED")
    assert not can_transition("ACCEPTED", "PLACED")
    assert not can_transition("PLACED", "DELIVERED")
    assert not can_transition("DELIVERED", "CANCELLED")
    assert not can_transition("CANCELLED", "PLACED")


def test_status_simulator_advances_forward_only(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])
    order_id = order["id"]
    assert order["status"] == "PLACED"

    def status_now():
        return client.get(f"/api/orders/{order_id}", headers=auth(token)).json()

    # 6 minutes elapsed -> ACCEPTED
    set_order_placed_at(db_session, order_id, _minutes_ago(6))
    body = status_now()
    assert body["status"] == "ACCEPTED"
    assert body["accepted_at"] is not None

    # 12 minutes -> PREPARING
    set_order_placed_at(db_session, order_id, _minutes_ago(12))
    assert status_now()["status"] == "PREPARING"

    # 16 minutes -> OUT_FOR_DELIVERY
    set_order_placed_at(db_session, order_id, _minutes_ago(16))
    assert status_now()["status"] == "OUT_FOR_DELIVERY"

    # 30 minutes -> DELIVERED (terminal)
    set_order_placed_at(db_session, order_id, _minutes_ago(30))
    body = status_now()
    assert body["status"] == "DELIVERED"
    assert body["delivered_at"] is not None

    # terminal state never moves (even if time would suggest otherwise)
    set_order_placed_at(db_session, order_id, _minutes_ago(60))
    assert status_now()["status"] == "DELIVERED"
    set_order_placed_at(db_session, order_id, _minutes_ago(1))
    assert status_now()["status"] == "DELIVERED"


def test_list_orders_syncs_status(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])
    set_order_placed_at(db_session, order["id"], _minutes_ago(12))

    listed = client.get("/api/orders", headers=auth(token)).json()
    assert listed["items"][0]["status"] == "PREPARING"


# --- cancellation -----------------------------------------------------------


def test_cancel_placed_order(client):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])

    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "CANCELLED"
    assert body["cancelled_at"] is not None

    # cancelling again is idempotent
    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth(token))
    assert resp.status_code == 200
    assert resp.json()["status"] == "CANCELLED"


def test_cancel_accepted_order_allowed(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])
    set_order_placed_at(db_session, order["id"], _minutes_ago(6))  # ACCEPTED

    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth(token))
    assert resp.status_code == 200
    assert resp.json()["status"] == "CANCELLED"


def test_cancel_rejected_once_preparing(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])
    set_order_placed_at(db_session, order["id"], _minutes_ago(12))  # PREPARING

    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth(token))
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "order_not_cancellable"
    assert detail["status"] == "PREPARING"


def test_cancel_rejected_when_delivered(client, db_session):
    token = eval_user(client)
    _add(client, token, VEG_DISH)
    order = place(client, token, preview(client, token)["confirmation_id"])
    set_order_placed_at(db_session, order["id"], _minutes_ago(30))  # DELIVERED

    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth(token))
    assert resp.status_code == 409
    assert resp.json()["detail"]["status"] == "DELIVERED"


def test_cancel_unknown_order_404(client):
    token = eval_user(client)
    resp = client.post("/api/orders/999999/cancel", headers=auth(token))
    assert resp.status_code == 404
