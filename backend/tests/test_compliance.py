"""Dietary and allergen guardrail tests (Phase 3).

Every rejection must be a structured backend error and the incompatible dish
must never enter the cart.
"""

from helpers import (
    EGG_DISH,
    NONVEG_DISH,
    PEANUT_JAIN_DISH,
    TREE_NUT_DISH,
    VEG_DISH,
    JAIN_DISH,
    auth,
    eval_user,
)


def _add(client, token, dish_id, quantity=1):
    return client.post(
        "/api/cart/items",
        json={"dish_id": dish_id, "quantity": quantity},
        headers=auth(token),
    )


def _cart(client, token):
    resp = client.get("/api/cart", headers=auth(token))
    assert resp.status_code == 200
    return resp.json()


def _assert_rejected(resp, expected_reason_fragment: str):
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["error"] == "dish_not_allowed"
    assert detail["dish_id"]  # structured: identifies the dish
    joined = " ".join(detail["reasons"])
    assert expected_reason_fragment in joined


# --- diet rules -------------------------------------------------------------


def test_veg_rejects_nonveg(client):
    token = eval_user(client, diet="veg")
    resp = _add(client, token, NONVEG_DISH)
    _assert_rejected(resp, "not vegetarian")
    assert _cart(client, token)["items"] == []  # never entered the cart


def test_veg_allows_veg_dish(client):
    token = eval_user(client, diet="veg")
    resp = _add(client, token, VEG_DISH)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"][0]["dish_id"] == VEG_DISH


def test_jain_rejects_non_jain_veg_dish(client):
    token = eval_user(client, diet="jain")
    resp = _add(client, token, VEG_DISH)  # veg but not jain-friendly
    _assert_rejected(resp, "not marked jain-friendly")
    assert _cart(client, token)["items"] == []


def test_jain_allows_jain_dish(client):
    token = eval_user(client, diet="jain")
    resp = _add(client, token, JAIN_DISH)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"][0]["dish_id"] == JAIN_DISH


def test_eggetarian_rejects_nonveg(client):
    token = eval_user(client, diet="eggetarian")
    resp = _add(client, token, NONVEG_DISH)
    _assert_rejected(resp, "non-vegetarian")


def test_eggetarian_allows_egg_and_veg(client):
    token = eval_user(client, diet="eggetarian")
    assert _add(client, token, EGG_DISH).status_code == 200  # egg, R003
    # D0051 is a vegetarian dish at the same restaurant (R003)
    assert _add(client, token, "D0051").status_code == 200
    cart = _cart(client, token)
    assert len(cart["items"]) == 2
    assert cart["restaurant"]["id"] == "R003"


def test_nonveg_allows_every_diet_type(client):
    token = eval_user(client, diet="nonveg")
    for dish in (VEG_DISH, NONVEG_DISH):
        resp = _add(client, token, dish)
        assert resp.status_code == 200, resp.text


# --- allergen rules ---------------------------------------------------------


def test_allergen_rejection_with_spelling_normalization(client):
    # "peanuts" must normalize to the dataset vocabulary "peanut"
    token = eval_user(client, allergens=["peanuts"])
    profile = client.get("/api/profile", headers=auth(token)).json()
    assert profile["allergens"] == ["peanut"]

    resp = _add(client, token, PEANUT_JAIN_DISH)  # veg + jain: diet OK
    _assert_rejected(resp, "contains declared allergen 'peanut'")
    assert _cart(client, token)["items"] == []


def test_allergen_normalization_via_profile_update(client):
    token = eval_user(client, allergens=[])
    resp = client.patch(
        "/api/profile",
        json={"allergens": ["Tree Nut"]},
        headers=auth(token),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["allergens"] == ["tree_nut"]

    resp = _add(client, token, TREE_NUT_DISH)
    _assert_rejected(resp, "contains declared allergen 'tree_nut'")
    assert _cart(client, token)["items"] == []


def test_all_allergens_in_dish_block_it(client):
    token = eval_user(client, allergens=["gluten"])
    resp = _add(client, token, TREE_NUT_DISH)  # has gluten + tree_nut
    _assert_rejected(resp, "contains declared allergen 'gluten'")

    # dish without the declared allergen is fine
    token2 = eval_user(client, allergens=["shellfish"])
    assert _add(client, token2, TREE_NUT_DISH).status_code == 200


def test_allergen_change_rechecked_on_quantity_update(client):
    token = eval_user(client, allergens=[])
    assert _add(client, token, TREE_NUT_DISH).status_code == 200  # allowed now

    resp = client.patch(
        "/api/profile", json={"allergens": ["tree nut"]}, headers=auth(token)
    )
    assert resp.status_code == 200
    assert resp.json()["allergens"] == ["tree_nut"]

    # next cart mutation re-validates the already-stored item
    resp = client.patch(
        f"/api/cart/items/{TREE_NUT_DISH}", json={"quantity": 2}, headers=auth(token)
    )
    _assert_rejected(resp, "contains declared allergen 'tree_nut'")


def test_profile_change_invalidates_existing_cart_item(client):
    """A stricter profile must be enforced on the next cart mutation."""
    token = eval_user(client, diet="nonveg")
    assert _add(client, token, NONVEG_DISH).status_code == 200

    resp = client.patch(
        "/api/profile", json={"diet": "veg"}, headers=auth(token)
    )
    assert resp.status_code == 200

    # next mutation re-validates and rejects the existing nonveg item
    resp = client.patch(
        f"/api/cart/items/{NONVEG_DISH}", json={"quantity": 2}, headers=auth(token)
    )
    _assert_rejected(resp, "not vegetarian")
