"""ETA service and API tests (Phase 3): Haversine, prep+travel, honesty."""

import math

from app.core.config import settings
from app.services.eta import EARTH_RADIUS_KM, estimate_eta, haversine_km
from helpers import (
    VEG_DISH,
    add_dish,
    auth,
    eval_user,
    place,
    preview,
    set_profile_coords,
)


# --- pure distance calculation ----------------------------------------------


def test_haversine_identical_points_is_zero():
    assert haversine_km(13.04221, 77.61355, 13.04221, 77.61355) == 0.0


def test_haversine_one_degree_latitude():
    # 1 degree of latitude ~= 111.19 km everywhere on the sphere
    distance = haversine_km(0.0, 0.0, 1.0, 0.0)
    expected = 2 * EARTH_RADIUS_KM * math.asin(
        math.sqrt(math.sin(math.radians(0.5)) ** 2)
    )
    assert abs(distance - expected) < 1e-9
    assert 111.0 < distance < 111.5


def test_haversine_bengaluru_to_mumbai():
    # Great-circle distance between the two dataset restaurant coordinates
    distance = haversine_km(13.04221, 77.61355, 19.11535, 72.9464)
    assert 800 < distance < 900  # published value is ~840 km


def test_haversine_is_symmetric():
    a = haversine_km(13.04221, 77.61355, 19.11535, 72.9464)
    b = haversine_km(19.11535, 72.9464, 13.04221, 77.61355)
    assert abs(a - b) < 1e-9


# --- ETA breakdown -----------------------------------------------------------


def test_estimate_eta_is_prep_plus_travel():
    result = estimate_eta(
        restaurant_lat=13.04221,
        restaurant_lng=77.61355,
        delivery_lat=13.0,
        delivery_lng=77.6,
        prep_minutes=10,
        speed_kmh=20.0,
    )
    assert result.available is True
    assert result.prep_minutes == 10
    expected_distance = haversine_km(13.04221, 77.61355, 13.0, 77.6)
    expected_travel = expected_distance / 20.0 * 60.0
    assert abs(result.travel_minutes - round(expected_travel, 1)) < 0.1
    assert result.eta_minutes == math.ceil(10 + expected_travel)
    assert result.eta_minutes >= 10
    assert result.reason is None


def test_estimate_eta_respects_configurable_speed():
    kwargs = dict(
        restaurant_lat=13.04221,
        restaurant_lng=77.61355,
        delivery_lat=13.0,
        delivery_lng=77.6,
        prep_minutes=10,
    )
    fast = estimate_eta(**kwargs, speed_kmh=40.0)
    slow = estimate_eta(**kwargs, speed_kmh=10.0)
    assert fast.travel_minutes < slow.travel_minutes
    assert fast.eta_minutes < slow.eta_minutes

    # the default speed comes from settings
    default = estimate_eta(**kwargs)
    expected_travel = default.distance_km / settings.delivery_speed_kmh * 60.0
    assert abs(default.travel_minutes - expected_travel) < 0.1


def test_estimate_eta_missing_coordinates_is_honest():
    result = estimate_eta(
        restaurant_lat=13.04221,
        restaurant_lng=77.61355,
        delivery_lat=None,
        delivery_lng=None,
        prep_minutes=10,
    )
    assert result.available is False
    assert result.eta_minutes is None
    assert result.travel_minutes is None
    assert result.distance_km is None
    assert result.prep_minutes == 10  # prep is still known
    assert result.reason  # explains why


def test_estimate_eta_partial_coordinates_still_unavailable():
    result = estimate_eta(
        restaurant_lat=13.04221,
        restaurant_lng=77.61355,
        delivery_lat=13.0,
        delivery_lng=None,
        prep_minutes=10,
    )
    assert result.available is False
    assert result.eta_minutes is None


# --- API integration ---------------------------------------------------------


def test_cart_eta_unavailable_without_coordinates(client):
    token = eval_user(client)  # eval profiles have no coordinates
    add_dish(client, token, VEG_DISH)
    body = client.get("/api/cart", headers=auth(token)).json()
    eta = body["eta"]
    assert eta["available"] is False
    assert eta["eta_minutes"] is None
    assert eta["prep_minutes"] == 10  # known even without coordinates
    assert "coordinates" in eta["reason"]
    # no fabricated numbers anywhere
    assert eta["travel_minutes"] is None
    assert eta["distance_km"] is None


def test_cart_eta_with_coordinates(client, db_session):
    token = eval_user(client)
    set_profile_coords(db_session, token, 13.0, 77.6)
    add_dish(client, token, VEG_DISH)  # prep 10 minutes

    eta = client.get("/api/cart", headers=auth(token)).json()["eta"]
    assert eta["available"] is True
    assert eta["prep_minutes"] == 10
    assert eta["travel_minutes"] > 0
    assert eta["distance_km"] > 0

    expected_distance = haversine_km(13.04221, 77.61355, 13.0, 77.6)
    expected_travel = expected_distance / settings.delivery_speed_kmh * 60.0
    assert eta["eta_minutes"] == math.ceil(10 + expected_travel)
    assert eta["eta_minutes"] > eta["prep_minutes"]


def test_cart_eta_uses_longest_prep_time(client, db_session):
    """Prep time = max over dishes (parallel kitchen), not the sum."""
    token = eval_user(client)
    set_profile_coords(db_session, token, 13.0, 77.6)
    add_dish(client, token, VEG_DISH, quantity=3)  # prep 10, qty 3
    add_dish(client, token, "D0002")  # nonveg, prep 18 (same restaurant)

    eta = client.get("/api/cart", headers=auth(token)).json()["eta"]
    assert eta["prep_minutes"] == 18  # max(10, 18), not 10*3 or 10+18


def test_order_eta_matches_preview(client, db_session):
    token = eval_user(client)
    set_profile_coords(db_session, token, 13.0, 77.6)
    add_dish(client, token, VEG_DISH)
    body = preview(client, token)
    assert body["eta"]["available"] is True

    order = place(client, token, body["confirmation_id"])
    assert order["eta_minutes"] == body["eta"]["eta_minutes"]
