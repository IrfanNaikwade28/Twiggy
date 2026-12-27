"""Tests for authentication, evaluation tokens and profile endpoints."""

import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.security import generate_token, hash_token
from app.models import AuthToken, User, utcnow

PASSWORD = "supersecret1"


def _unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _eval(client, **overrides):
    payload = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    payload.update(overrides)
    return client.post("/api/eval/token", json=payload)


def _signup(client, **overrides):
    payload = {
        "email": _unique_email(),
        "password": PASSWORD,
        "diet": "veg",
        "city": "Pune",
    }
    payload.update(overrides)
    return client.post("/api/auth/signup", json=payload)


# ---------------------------------------------------------------------------
# 1-6: evaluation token endpoint
# ---------------------------------------------------------------------------


def test_eval_token_success(client, db_session):
    resp = _eval(client, allergens=["peanuts"], budget=750)
    assert resp.status_code == 200
    body = resp.json()
    # Exactly the token is returned - never the hash.
    assert set(body) == {"token"}
    token = body["token"]
    assert isinstance(token, str) and len(token) > 20

    # The token authenticates.
    profile = client.get("/api/profile", headers=_auth(token))
    assert profile.status_code == 200
    data = profile.json()
    assert data["diet"] == "veg"
    assert data["city"] == "Pune"
    assert data["budget"] == 750
    assert data["allergens"] == ["peanut"]  # normalized from "peanuts"

    # Only a hash is stored; the raw token never lands in the database.
    stored = db_session.scalar(
        select(AuthToken).where(AuthToken.token_hash == hash_token(token))
    )
    assert stored is not None
    assert stored.token_hash != token
    assert len(stored.token_hash) == 64
    assert (
        db_session.scalar(select(AuthToken).where(AuthToken.token_hash == token))
        is None
    )


def test_eval_token_all_supported_diets(client):
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        resp = _eval(client, diet=diet)
        assert resp.status_code == 200, diet
        token = resp.json()["token"]
        profile = client.get("/api/profile", headers=_auth(token))
        assert profile.status_code == 200
        assert profile.json()["diet"] == diet


def test_eval_token_invalid_diet_rejected(client):
    resp = _eval(client, diet="vegan")
    assert resp.status_code == 422
    assert "diet" in str(resp.json())


def test_eval_token_invalid_budget_rejected(client):
    for bad in (0, -100, -0.01):
        resp = _eval(client, budget=bad)
        assert resp.status_code == 422, bad
    resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Pune", "budget": "free"},
    )
    assert resp.status_code == 422


def test_eval_token_missing_or_malformed_fields(client):
    # Empty body
    assert client.post("/api/eval/token", json={}).status_code == 422
    # Missing required fields
    assert (
        client.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "budget": 500}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Pune"}
        ).status_code
        == 422
    )
    # Blank city
    assert _eval(client, city="   ").status_code == 422
    # Allergens must be a list of non-empty strings
    assert _eval(client, allergens="peanut").status_code == 422
    assert _eval(client, allergens=[""]).status_code == 422
    assert _eval(client, allergens=["   "]).status_code == 422


def test_eval_tokens_are_unique_per_request(client):
    first = _eval(client, city="Pune").json()["token"]
    second = _eval(client, city="Chennai").json()["token"]
    assert first != second

    # Each token sees only its own fresh user/profile.
    assert client.get("/api/profile", headers=_auth(first)).json()["city"] == "Pune"
    assert client.get("/api/profile", headers=_auth(second)).json()["city"] == "Chennai"


# ---------------------------------------------------------------------------
# 7-9: bearer authentication, invalid and revoked tokens
# ---------------------------------------------------------------------------


def test_bearer_authentication_success(client):
    token = _eval(client).json()["token"]
    resp = client.get("/api/profile", headers=_auth(token))
    assert resp.status_code == 200


def test_invalid_token_rejected(client):
    # Missing header
    assert client.get("/api/profile").status_code == 401
    # Garbage token
    resp = client.get("/api/profile", headers=_auth("not-a-real-token"))
    assert resp.status_code == 401
    assert resp.headers.get("WWW-Authenticate") == "Bearer"
    # Well-formed but unknown token
    resp = client.get("/api/profile", headers=_auth(generate_token()))
    assert resp.status_code == 401
    # Wrong auth scheme
    resp = client.get("/api/profile", headers={"Authorization": "Basic dXNlcjpwdw=="})
    assert resp.status_code == 401


def test_revoked_token_rejected_immediately(client):
    token = _signup(client).json()["token"]
    assert client.get("/api/profile", headers=_auth(token)).status_code == 200

    logout = client.post("/api/auth/logout", headers=_auth(token))
    assert logout.status_code == 200

    # Revocation is effective immediately.
    assert client.get("/api/profile", headers=_auth(token)).status_code == 401
    # Revoked tokens cannot be revoked again (already invalid).
    assert client.post("/api/auth/logout", headers=_auth(token)).status_code == 401

    # A fresh login still works: only the presented token was revoked.
    resp = client.post(
        "/api/auth/login", json={"email": _signup_email(client), "password": PASSWORD}
    )
    assert resp.status_code == 200
    assert (
        client.get("/api/profile", headers=_auth(resp.json()["token"])).status_code
        == 200
    )


def _signup_email(client) -> str:
    """Sign up a fresh user and return its email (used for login tests)."""
    email = _unique_email()
    resp = _signup(client, email=email)
    assert resp.status_code == 200
    return email


def test_expired_token_rejected(client, db_session):
    token = _signup(client).json()["token"]

    row = db_session.scalar(
        select(AuthToken).where(AuthToken.token_hash == hash_token(token))
    )
    assert row is not None
    row.expires_at = utcnow() - timedelta(minutes=1)
    db_session.commit()

    resp = client.get("/api/profile", headers=_auth(token))
    assert resp.status_code == 401
    assert "expired" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# 10-11: signup and login
# ---------------------------------------------------------------------------


def test_signup_and_login(client, db_session):
    email = _unique_email()
    signup = _signup(client, email=email)
    assert signup.status_code == 200
    token1 = signup.json()["token"]
    assert client.get("/api/profile", headers=_auth(token1)).status_code == 200

    # Password is stored only as a bcrypt hash.
    user = db_session.scalar(select(User).where(User.email == email))
    assert user is not None
    assert user.password_hash is not None
    assert user.password_hash != PASSWORD
    assert user.password_hash.startswith("$2")

    # Login with correct credentials issues another working token.
    login = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert login.status_code == 200
    token2 = login.json()["token"]
    assert token2 != token1
    assert client.get("/api/profile", headers=_auth(token2)).status_code == 200
    # Earlier tokens remain valid (no global session invalidation required).
    assert client.get("/api/profile", headers=_auth(token1)).status_code == 200


def test_incorrect_password_rejected(client):
    email = _unique_email()
    assert _signup(client, email=email).status_code == 200

    wrong = client.post(
        "/api/auth/login", json={"email": email, "password": "wrong-password"}
    )
    assert wrong.status_code == 401
    assert "invalid email or password" in wrong.json()["detail"]

    unknown = client.post(
        "/api/auth/login", json={"email": _unique_email(), "password": PASSWORD}
    )
    assert unknown.status_code == 401


def test_signup_duplicate_email_rejected(client):
    email = _unique_email()
    assert _signup(client, email=email).status_code == 200
    again = _signup(client, email=email)
    assert again.status_code == 409


def test_signup_rejects_weak_or_malformed_input(client):
    email = _unique_email()
    # Short password
    assert (
        _signup(client, email=email, password="short").status_code == 422
    )
    # Invalid email
    assert _signup(client, email="not-an-email").status_code == 422
    # Invalid diet
    assert _signup(client, diet="pescatarian").status_code == 422


# ---------------------------------------------------------------------------
# 12-14: profile retrieval, update and isolation
# ---------------------------------------------------------------------------


def test_profile_retrieval(client):
    token = _signup(
        client,
        diet="jain",
        allergens=["Tree Nut", "peanuts"],
        city="Mumbai",
        budget=640.5,
        address="  12 Marine Drive  ",
    ).json()["token"]

    resp = client.get("/api/profile", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert data["diet"] == "jain"
    assert data["city"] == "Mumbai"
    assert data["budget"] == 640.5
    assert data["address"] == "12 Marine Drive"
    assert data["allergens"] == ["tree_nut", "peanut"]  # normalized
    # Coordinates are never invented.
    assert data["lat"] is None
    assert data["lng"] is None
    # No identity fields are exposed or accepted.
    assert set(data) == {"diet", "allergens", "city", "address", "lat", "lng", "budget"}


def test_profile_update(client):
    token = _signup(client).json()["token"]

    resp = client.patch(
        "/api/profile",
        headers=_auth(token),
        json={
            "diet": "nonveg",
            "allergens": ["soy"],
            "city": "Delhi",
            "budget": 900,
            "address": "42 MG Road",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["diet"] == "nonveg"
    assert data["allergens"] == ["soy"]
    assert data["city"] == "Delhi"
    assert data["budget"] == 900
    assert data["address"] == "42 MG Road"

    # Partial update: only the provided field changes.
    resp = client.patch("/api/profile", headers=_auth(token), json={"city": "Pune"})
    assert resp.status_code == 200
    assert resp.json()["city"] == "Pune"
    assert resp.json()["diet"] == "nonveg"

    # Explicit null clears nullable fields.
    resp = client.patch(
        "/api/profile", headers=_auth(token), json={"budget": None, "address": None}
    )
    assert resp.status_code == 200
    assert resp.json()["budget"] is None
    assert resp.json()["address"] is None

    # Required profile fields cannot be nulled out.
    assert (
        client.patch("/api/profile", headers=_auth(token), json={"diet": None}).status_code
        == 422
    )
    assert (
        client.patch("/api/profile", headers=_auth(token), json={"city": None}).status_code
        == 422
    )
    # Invalid diet rejected on update too.
    assert (
        client.patch(
            "/api/profile", headers=_auth(token), json={"diet": "carnivore"}
        ).status_code
        == 422
    )

    # Unknown fields (e.g. a forged user_id) are ignored, never applied.
    resp = client.patch(
        "/api/profile",
        headers=_auth(token),
        json={"user_id": 999999, "city": "Chennai"},
    )
    assert resp.status_code == 200
    assert resp.json()["city"] == "Chennai"
    assert "user_id" not in resp.json()


def test_profile_isolation_between_users(client):
    token_a = _signup(client, city="Bengaluru", diet="veg").json()["token"]
    token_b = _signup(client, city="Chennai", diet="nonveg").json()["token"]
    assert token_a != token_b

    # Each user sees only their own profile.
    profile_a = client.get("/api/profile", headers=_auth(token_a)).json()
    profile_b = client.get("/api/profile", headers=_auth(token_b)).json()
    assert (profile_a["city"], profile_a["diet"]) == ("Bengaluru", "veg")
    assert (profile_b["city"], profile_b["diet"]) == ("Chennai", "nonveg")

    # User A's update does not touch user B's profile.
    resp = client.patch(
        "/api/profile", headers=_auth(token_a), json={"city": "Delhi"}
    )
    assert resp.status_code == 200
    assert resp.json()["city"] == "Delhi"
    profile_b_after = client.get("/api/profile", headers=_auth(token_b)).json()
    assert profile_b_after["city"] == "Chennai"

    # User B's update does not touch user A's profile.
    client.patch("/api/profile", headers=_auth(token_b), json={"diet": "jain"})
    profile_a_after = client.get("/api/profile", headers=_auth(token_a)).json()
    assert profile_a_after["city"] == "Delhi"
    assert profile_a_after["diet"] == "veg"


# ---------------------------------------------------------------------------
# 7: OpenAPI documentation
# ---------------------------------------------------------------------------


def test_openapi_documents_auth_and_profile_endpoints(client):
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for path in (
        "/api/eval/token",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/profile",
    ):
        assert path in paths, path
    # The bearer scheme is declared and required on protected endpoints.
    schemes = spec["components"]["securitySchemes"]
    assert "BearerToken" in schemes
    assert schemes["BearerToken"]["scheme"] == "bearer"
    # The GET /api/profile operation carries the security requirement.
    assert "BearerToken" in str(paths["/api/profile"]["get"].get("security", []))
