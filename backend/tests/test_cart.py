"""Cart API tests (Phase 3): totals, validation, isolation, price rules."""

from helpers import (
    CLOSED_RESTAURANT,
    CLOSED_VEG_DISH,
    EGG_DISH,
    NONVEG_DISH,
    OPEN_RESTAURANT,
    TREE_NUT_DISH,
    VEG_DISH,
    add_dish,
    auth,
    eval_user,
    set_dish_price,
)


def _cart(client, token):
    resp = client.get("/api/cart", headers=auth(token))
    assert resp.status_code == 200
    return resp.json()


# --- authentication and basics ----------------------------------------------


def test_cart_requires_auth(client):
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/cart/items", json={"dish_id": VEG_DISH}).status_code == 401
    assert client.delete("/api/cart").status_code == 401


def test_empty_cart_view(client):
    token = eval_user(client)
    body = _cart(client, token)
    assert body["restaurant"] is None
    assert body["items"] == []
    assert body["subtotal"] == 0.0
    assert body["item_count"] == 0
    assert body["eta"]["available"] is False


def test_add_dish_and_totals(client):
    token = eval_user(client)
    body = add_dish(client, token, VEG_DISH).json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["dish_id"] == VEG_DISH
    assert item["name"] == "Mysore Masala Dosa"
    assert item["unit_price"] == 343
    assert item["quantity"] == 1
    assert item["line_total"] == 343
    assert body["subtotal"] == 343
    assert body["item_count"] == 1
    assert body["restaurant"]["id"] == OPEN_RESTAURANT
    assert body["restaurant"]["is_open"] is True


def test_add_same_dish_twice_updates_quantity(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH, quantity=1)
    body = add_dish(client, token, VEG_DISH, quantity=2).json()
    assert len(body["items"]) == 1  # no duplicate cart row
    assert body["items"][0]["quantity"] == 3
    assert body["subtotal"] == 343 * 3
    assert body["item_count"] == 3


def test_multiple_dishes_same_restaurant(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    body = add_dish(client, token, TREE_NUT_DISH, quantity=2).json()
    assert len(body["items"]) == 2
    expected = 343 + 343 * 2  # D0003 also costs 343
    assert body["subtotal"] == expected
    assert body["item_count"] == 3


def test_update_quantity(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    resp = client.patch(
        f"/api/cart/items/{VEG_DISH}", json={"quantity": 5}, headers=auth(token)
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["items"][0]["quantity"] == 5
    assert body["subtotal"] == 343 * 5
    assert body["item_count"] == 5


def test_remove_dish(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    add_dish(client, token, TREE_NUT_DISH)
    resp = client.delete(f"/api/cart/items/{VEG_DISH}", headers=auth(token))
    assert resp.status_code == 200
    body = resp.json()
    assert [i["dish_id"] for i in body["items"]] == [TREE_NUT_DISH]

    # removing it again -> 404
    resp = client.delete(f"/api/cart/items/{VEG_DISH}", headers=auth(token))
    assert resp.status_code == 404


def test_remove_last_item_resets_cart(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    body = client.delete(f"/api/cart/items/{VEG_DISH}", headers=auth(token)).json()
    assert body["items"] == []
    assert body["restaurant"] is None


def test_clear_cart(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    add_dish(client, token, TREE_NUT_DISH)
    resp = client.delete("/api/cart", headers=auth(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["subtotal"] == 0.0
    assert body["restaurant"] is None

    # clearing an already-empty cart is a no-op, not an error
    resp = client.delete("/api/cart", headers=auth(token))
    assert resp.status_code == 200
    assert resp.json()["items"] == []


# --- validation -------------------------------------------------------------


def test_invalid_quantities_rejected(client):
    token = eval_user(client)
    resp = client.post(
        "/api/cart/items", json={"dish_id": VEG_DISH, "quantity": 0},
        headers=auth(token),
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/cart/items", json={"dish_id": VEG_DISH, "quantity": -3},
        headers=auth(token),
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/cart/items", json={"dish_id": VEG_DISH, "quantity": 100},
        headers=auth(token),
    )
    assert resp.status_code == 422


def test_quantity_cap_on_repeated_add(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH, quantity=99)
    resp = client.post(
        "/api/cart/items", json={"dish_id": VEG_DISH, "quantity": 1},
        headers=auth(token),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error"] == "quantity_exceeded"


def test_update_quantity_out_of_range(client):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)
    assert (
        client.patch(
            f"/api/cart/items/{VEG_DISH}", json={"quantity": 0}, headers=auth(token)
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/cart/items/{VEG_DISH}", json={"quantity": 100}, headers=auth(token)
        ).status_code
        == 422
    )


def test_unknown_dish_rejected(client):
    token = eval_user(client)
    resp = client.post(
        "/api/cart/items", json={"dish_id": "D9999"}, headers=auth(token)
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["error"] == "dish_not_found"


def test_closed_restaurant_rejected(client):
    token = eval_user(client)
    resp = client.post(
        "/api/cart/items", json={"dish_id": CLOSED_VEG_DISH}, headers=auth(token)
    )
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "restaurant_closed"
    assert detail["restaurant_id"] == CLOSED_RESTAURANT
    assert _cart(client, token)["items"] == []


def test_single_restaurant_per_cart(client):
    """One restaurant per cart: mixing is rejected with a structured error."""
    token = eval_user(client)
    add_dish(client, token, VEG_DISH)  # R001
    resp = client.post(
        "/api/cart/items", json={"dish_id": EGG_DISH}, headers=auth(token)
    )
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "different_restaurant"
    assert detail["cart_restaurant_id"] == "R001"
    assert detail["requested_restaurant_id"] == "R003"
    # the original cart is untouched
    assert len(_cart(client, token)["items"]) == 1


def test_update_unknown_cart_item_404(client):
    token = eval_user(client)
    resp = client.patch(
        f"/api/cart/items/{NONVEG_DISH}", json={"quantity": 2}, headers=auth(token)
    )
    assert resp.status_code == 404


# --- isolation and price rules ----------------------------------------------


def test_cross_user_cart_isolation(client):
    token_a = eval_user(client)
    token_b = eval_user(client)

    add_dish(client, token_a, VEG_DISH)

    # B sees an empty cart, not A's
    assert _cart(client, token_b)["items"] == []
    # B cannot delete A's item
    resp = client.delete(f"/api/cart/items/{VEG_DISH}", headers=auth(token_b))
    assert resp.status_code == 404
    # B cannot update A's item
    resp = client.patch(
        f"/api/cart/items/{VEG_DISH}", json={"quantity": 9}, headers=auth(token_b)
    )
    assert resp.status_code == 404
    # A's cart is intact
    assert len(_cart(client, token_a)["items"]) == 1


def test_totals_recalculated_from_current_database_prices(client, db_session):
    token = eval_user(client)
    add_dish(client, token, VEG_DISH, quantity=2)
    assert _cart(client, token)["subtotal"] == 343 * 2

    original = 343.0
    try:
        set_dish_price(db_session, VEG_DISH, 500)  # commit before API call
        body = _cart(client, token)
        assert body["items"][0]["unit_price"] == 500
        assert body["items"][0]["line_total"] == 1000
        assert body["subtotal"] == 1000  # recalculated, not the old value
    finally:
        set_dish_price(db_session, VEG_DISH, original)  # restore the dataset
