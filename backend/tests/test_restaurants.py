"""Restaurant discovery and menu API tests (Phase 3)."""

from helpers import (
    EGG_DISH,
    OPEN_RESTAURANT,
    OTHER_OPEN_RESTAURANT,
    VEG_DISH,
    auth,
    eval_user,
    set_profile_coords,
)

RESTAURANT_FIELDS = {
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
}


# --- authentication ---------------------------------------------------------


def test_restaurant_endpoints_require_auth(client):
    assert client.get("/api/restaurants").status_code == 401
    assert client.get(f"/api/restaurants/{OPEN_RESTAURANT}").status_code == 401
    assert (
        client.get(f"/api/restaurants/{OPEN_RESTAURANT}/menu").status_code == 401
    )
    resp = client.get("/api/restaurants", headers=auth("not-a-token"))
    assert resp.status_code == 401
    assert resp.headers.get("WWW-Authenticate") == "Bearer"


# --- listing and filters ----------------------------------------------------


def test_restaurant_listing(client):
    token = eval_user(client)
    resp = client.get("/api/restaurants", headers=auth(token))
    assert resp.status_code == 200
    body = resp.json()

    assert body["total"] == 120
    assert body["page"] == 1
    assert len(body["items"]) == 20  # default page size
    for card in body["items"]:
        assert RESTAURANT_FIELDS <= set(card)
        assert isinstance(card["eta"], dict)
        assert "available" in card["eta"]


def test_city_filter(client):
    token = eval_user(client)
    resp = client.get(
        "/api/restaurants", params={"city": "Bengaluru"}, headers=auth(token)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 20
    assert all(item["city"] == "Bengaluru" for item in body["items"])


def test_cuisine_filter(client):
    token = eval_user(client)
    resp = client.get(
        "/api/restaurants", params={"cuisine": "South Indian"}, headers=auth(token)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 18
    assert all(item["cuisine"] == "South Indian" for item in body["items"])


def test_open_only_filter(client):
    token = eval_user(client)
    resp = client.get(
        "/api/restaurants", params={"open_only": True}, headers=auth(token)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 111
    assert all(item["is_open"] for item in body["items"])
    # closed restaurants exist in the dataset and are excluded here
    seen_closed = False
    for page in (1, 2, 3):
        all_resp = client.get(
            "/api/restaurants",
            params={"page": page, "page_size": 50},
            headers=auth(token),
        )
        seen_closed |= any(not item["is_open"] for item in all_resp.json()["items"])
    assert seen_closed


def test_price_band_filters(client):
    token = eval_user(client)
    resp = client.get(
        "/api/restaurants", params={"price_band": 1}, headers=auth(token)
    )
    assert resp.status_code == 200
    assert all(item["price_band"] == 1 for item in resp.json()["items"])

    resp = client.get(
        "/api/restaurants",
        params={"min_price_band": 2, "max_price_band": 3},
        headers=auth(token),
    )
    assert resp.status_code == 200
    assert all(2 <= item["price_band"] <= 3 for item in resp.json()["items"])

    resp = client.get(
        "/api/restaurants",
        params={"min_price_band": 3, "max_price_band": 1},
        headers=auth(token),
    )
    assert resp.status_code == 422


def test_min_rating_filter(client):
    token = eval_user(client)
    resp = client.get(
        "/api/restaurants", params={"min_rating": 4.5}, headers=auth(token)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] > 0
    assert all(item["rating"] >= 4.5 for item in body["items"])


def test_pagination(client):
    token = eval_user(client)
    page1 = client.get(
        "/api/restaurants",
        params={"page": 1, "page_size": 10},
        headers=auth(token),
    ).json()
    page2 = client.get(
        "/api/restaurants",
        params={"page": 2, "page_size": 10},
        headers=auth(token),
    ).json()

    assert page1["total"] == page2["total"] == 120
    assert len(page1["items"]) == len(page2["items"]) == 10
    ids1 = {item["id"] for item in page1["items"]}
    ids2 = {item["id"] for item in page2["items"]}
    assert ids1.isdisjoint(ids2)

    page12 = client.get(
        "/api/restaurants",
        params={"page": 12, "page_size": 10},
        headers=auth(token),
    ).json()
    assert len(page12["items"]) == 10  # 120 total -> exactly 12 full pages
    ids12 = {i["id"] for i in page12["items"]}
    assert ids12.isdisjoint(ids1)
    assert ids12.isdisjoint(ids2)

    empty = client.get(
        "/api/restaurants",
        params={"page": 99, "page_size": 10},
        headers=auth(token),
    ).json()
    assert empty["items"] == []

    assert (
        client.get(
            "/api/restaurants", params={"page": 0}, headers=auth(token)
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/restaurants", params={"page_size": 500}, headers=auth(token)
        ).status_code
        == 422
    )


# --- ETA filter -------------------------------------------------------------


def test_max_eta_requires_delivery_coordinates(client):
    token = eval_user(client)  # eval profiles never get invented coordinates
    resp = client.get(
        "/api/restaurants", params={"max_eta": 45}, headers=auth(token)
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "eta_unavailable"


def test_max_eta_filter_with_coordinates(client, db_session):
    token = eval_user(client)
    set_profile_coords(db_session, token, 12.9716, 77.5946)  # Bengaluru centre

    resp = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "max_eta": 60},
        headers=auth(token),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] > 0
    for item in body["items"]:
        assert item["eta"]["available"] is True
        assert item["eta"]["eta_minutes"] <= 60
        assert item["eta"]["eta_minutes"] >= item["eta"]["prep_minutes"]


def test_restaurant_eta_available_with_coordinates(client, db_session):
    token = eval_user(client)
    set_profile_coords(db_session, token, 13.0, 77.6)
    body = client.get(
        "/api/restaurants", params={"city": "Bengaluru"}, headers=auth(token)
    ).json()
    for item in body["items"]:
        assert item["eta"]["available"] is True
        assert item["eta"]["distance_km"] > 0
        assert item["eta"]["travel_minutes"] > 0


# --- detail -----------------------------------------------------------------


def test_restaurant_detail(client):
    token = eval_user(client)
    resp = client.get(f"/api/restaurants/{OPEN_RESTAURANT}", headers=auth(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == OPEN_RESTAURANT
    assert body["city"] == "Bengaluru"
    assert body["cuisine"] == "South Indian"
    assert isinstance(body["lat"], float)
    assert isinstance(body["lng"], float)
    assert body["eta"]["available"] is False  # no coordinates -> honest ETA


def test_unknown_restaurant_404(client):
    token = eval_user(client)
    resp = client.get("/api/restaurants/R999", headers=auth(token))
    assert resp.status_code == 404
    assert resp.json()["detail"]["error"] == "restaurant_not_found"


# --- menu -------------------------------------------------------------------


def test_menu_returns_only_requested_restaurants_dishes(client):
    token = eval_user(client)
    resp = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu", headers=auth(token)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["restaurant"]["id"] == OPEN_RESTAURANT
    assert body["total"] == 25
    ids = {dish["id"] for dish in body["dishes"]}
    assert VEG_DISH in ids
    assert EGG_DISH not in ids  # belongs to R003, never leaked

    other = client.get(
        f"/api/restaurants/{OTHER_OPEN_RESTAURANT}/menu", headers=auth(token)
    ).json()
    other_ids = {dish["id"] for dish in other["dishes"]}
    assert EGG_DISH in other_ids
    assert VEG_DISH not in other_ids
    assert ids.isdisjoint(other_ids)


def test_menu_dish_fields(client):
    token = eval_user(client)
    body = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu", headers=auth(token)
    ).json()
    dish = next(d for d in body["dishes"] if d["id"] == VEG_DISH)
    assert dish["name"] == "Mysore Masala Dosa"
    assert dish["price"] == 343
    assert dish["veg_type"] == "veg"
    assert dish["jain_friendly"] is False
    assert isinstance(dish["spice_level"], int)
    assert dish["allergens"] == []
    assert dish["prep_minutes"] == 10
    assert isinstance(dish["rating"], float)


def test_unknown_restaurant_menu_404(client):
    token = eval_user(client)
    resp = client.get("/api/restaurants/R999/menu", headers=auth(token))
    assert resp.status_code == 404


def test_menu_veg_only_filter(client):
    token = eval_user(client)
    body = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu",
        params={"veg_only": True},
        headers=auth(token),
    ).json()
    assert body["total"] > 0
    assert all(d["veg_type"] == "veg" for d in body["dishes"])


def test_menu_diet_filters(client):
    token = eval_user(client)
    jain = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu",
        params={"diet": "jain"},
        headers=auth(token),
    ).json()
    assert jain["total"] > 0
    assert all(d["jain_friendly"] for d in jain["dishes"])

    eggetarian = client.get(
        f"/api/restaurants/{OTHER_OPEN_RESTAURANT}/menu",
        params={"diet": "eggetarian"},
        headers=auth(token),
    ).json()
    assert all(d["veg_type"] in ("veg", "egg") for d in eggetarian["dishes"])

    assert (
        client.get(
            f"/api/restaurants/{OPEN_RESTAURANT}/menu",
            params={"diet": "carnivore"},
            headers=auth(token),
        ).status_code
        == 422
    )


def test_menu_allergen_exclusion_is_normalized(client):
    token = eval_user(client)
    # user spelling "peanuts" must match the dataset's "peanut"
    body = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu",
        params={"exclude_allergen": "peanuts"},
        headers=auth(token),
    ).json()
    assert body["total"] < 25
    assert all("peanut" not in d["allergens"] for d in body["dishes"])
    assert any("peanut" in d["allergens"] for d in client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu", headers=auth(token)
    ).json()["dishes"])


def test_menu_price_filter(client):
    token = eval_user(client)
    body = client.get(
        f"/api/restaurants/{OPEN_RESTAURANT}/menu",
        params={"min_price": 200, "max_price": 300},
        headers=auth(token),
    ).json()
    assert body["total"] > 0
    assert all(200 <= d["price"] <= 300 for d in body["dishes"])

    assert (
        client.get(
            f"/api/restaurants/{OPEN_RESTAURANT}/menu",
            params={"min_price": 300, "max_price": 200},
            headers=auth(token),
        ).status_code
        == 422
    )
