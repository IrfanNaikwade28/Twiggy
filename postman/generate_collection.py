"""Generate the Twiggy Genie Postman collection and environment.

Run from the repository root (or anywhere):

    python3 postman/generate_collection.py

Outputs (importable directly into Postman):

- postman/Twiggy_Genie.postman_collection.json  (Collection v2.1)
- postman/Twiggy_Genie.postman_environment.json (Environment v2.1)

The collection is chained: each request stores what the next one needs in
environment variables (token, restaurant_id, dish_id, confirmation_id,
order_id, conversation_id, ...). Every request carries pm.test assertions
for status codes, response fields and (where relevant) authentication.

No secrets are written: tokens are obtained at run time from the API.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def test(*lines: str) -> dict:
    """A Postman test event from raw script lines."""
    return {
        "listen": "test",
        "script": {"type": "javascript", "exec": [line for line in lines]},
    }


def json_body(obj: dict) -> dict:
    return {
        "mode": "raw",
        "raw": json.dumps(obj, indent=2),
        "options": {"raw": {"language": "json"}},
    }


def url(path: str, query: dict | None = None) -> dict:
    parts = {"raw": "{{base_url}}" + path, "host": ["{{base_url}}"]}
    segments = [p for p in path.strip("/").split("/") if p]
    parts["path"] = segments
    if query:
        parts["query"] = [
            {"key": k, "value": str(v)} for k, v in query.items()
        ]
    return parts


def auth_header(token_var: str = "token") -> list[dict]:
    return [{"key": "Authorization", "value": f"Bearer {{{{{token_var}}}}}"}]


def req(
    name: str,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    headers: list[dict] | None = None,
    query: dict | None = None,
    tests: list[str] | None = None,
    description: str = "",
    events: list[dict] | None = None,
) -> dict:
    item: dict = {
        "name": name,
        "request": {
            "method": method,
            "header": headers or [],
            "url": url(path, query),
            "description": description,
        },
        "response": [],
    }
    if body is not None:
        item["request"]["body"] = json_body(body)
    ev = list(events or [])
    if tests:
        ev.append(test(*tests))
    if ev:
        item["event"] = ev
    return item


# Common assertion snippets -------------------------------------------------

OK200 = 'pm.test("Status code is 200", function () { pm.response.to.have.status(200); });'
ERR_SHAPE = (
    'pm.test("Error body has detail.error", function () {'
    " const j = pm.response.json();"
    " pm.expect(j).to.have.property('detail');"
    " pm.expect(j.detail).to.have.property('error'); });"
)

# ---------------------------------------------------------------------------
# requests
# ---------------------------------------------------------------------------


def build_items() -> list[dict]:
    items: list[dict] = []

    # --- 0. health --------------------------------------------------------
    items.append(
        {
            "name": "0. Health",
            "item": [
                req(
                    "Health check",
                    "GET",
                    "/health",
                    tests=[
                        OK200,
                        'pm.test("Status field present", function () {'
                        " pm.expect(pm.response.json()).to.have.property('status'); });",
                    ],
                    description="Liveness probe. No authentication required.",
                ),
                req(
                    "Database health",
                    "GET",
                    "/health/db",
                    tests=[
                        OK200,
                        'pm.test("Database reachable", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.connected).to.equal(true);"
                        " pm.expect(j).to.have.property('tables'); });",
                    ],
                    description="Readiness probe (503 when the DB is unreachable).",
                ),
            ],
        }
    )

    # --- 1. authentication ------------------------------------------------
    items.append(
        {
            "name": "1. Authentication",
            "item": [
                req(
                    "Create evaluation user (chain: token)",
                    "POST",
                    "/api/eval/token",
                    body={
                        "diet": "veg",
                        "allergens": ["peanut"],
                        "city": "Pune",
                        "budget": 500,
                    },
                    headers=[{"key": "Content-Type", "value": "application/json"}],
                    tests=[
                        OK200,
                        'pm.test("Token is a non-empty string", function () {'
                        " const t = pm.response.json().token;"
                        " pm.expect(t).to.be.a('string').and.to.have.length.above(10); });",
                        'pm.environment.set("token", pm.response.json().token);',
                        'console.log("token acquired");',
                    ],
                    description=(
                        "Creates a fresh user + profile and returns its Bearer token. "
                        "The token is stored as the `token` environment variable and "
                        "used by every authenticated request in this collection."
                    ),
                ),
                req(
                    "Create second evaluation user (chain: token2, cross-user tests)",
                    "POST",
                    "/api/eval/token",
                    body={
                        "diet": "nonveg",
                        "allergens": [],
                        "city": "Delhi",
                        "budget": 800,
                    },
                    headers=[{"key": "Content-Type", "value": "application/json"}],
                    tests=[
                        OK200,
                        'pm.environment.set("token2", pm.response.json().token);',
                    ],
                    description="A second, unrelated user used for isolation tests.",
                ),
                req(
                    "Signup",
                    "POST",
                    "/api/auth/signup",
                    body={
                        "email": "postman+{{$guid}}@example.com",
                        "password": "Str0ng-Passw0rd!",
                        "diet": "veg",
                        "city": "Pune",
                        "allergens": [],
                        "budget": 600,
                    },
                    headers=[{"key": "Content-Type", "value": "application/json"}],
                    tests=[
                        OK200,
                        'pm.test("Signup returns a token", function () {'
                        " pm.expect(pm.response.json().token).to.be.a('string'); });",
                        'pm.environment.set("signup_token", pm.response.json().token);',
                        'const body = JSON.parse(pm.request.body.raw);'
                        ' pm.environment.set("email", body.email);',
                    ],
                    description="Email/password signup (bcrypt hashed, opaque token).",
                ),
                req(
                    "Login with the signup account (chain: email, signup_token)",
                    "POST",
                    "/api/auth/login",
                    body={
                        "email": "{{email}}",
                        "password": "Str0ng-Passw0rd!",
                    },
                    headers=[{"key": "Content-Type", "value": "application/json"}],
                    tests=[
                        OK200,
                        'pm.test("Login returns a token", function () {'
                        " pm.expect(pm.response.json().token).to.be.a('string'); });",
                        'pm.environment.set("login_token", pm.response.json().token);',
                    ],
                    description=(
                        "The email used at signup is captured into the `email` "
                        "environment variable, so the two requests never drift apart."
                    ),
                ),
                req(
                    "Logout revokes the token",
                    "POST",
                    "/api/auth/logout",
                    headers=auth_header("signup_token"),
                    tests=[
                        OK200,
                        'pm.test("Logout confirms revocation", function () {'
                        " pm.expect(pm.response.json()).to.have.property('message'); });",
                    ],
                    description="Revokes the token used in the header.",
                ),
                req(
                    "Profile with revoked token -> 401",
                    "GET",
                    "/api/profile",
                    headers=auth_header("signup_token"),
                    tests=[
                        'pm.test("Status code is 401", function () {'
                        " pm.response.to.have.status(401); });",
                        'pm.test("Revoked token message", function () {'
                        " pm.expect(pm.response.json().detail)"
                        ".to.equal('token has been revoked'); });",
                    ],
                    description="A revoked token must be rejected immediately.",
                ),
                req(
                    "No token -> 401",
                    "GET",
                    "/api/profile",
                    tests=[
                        'pm.test("Status code is 401", function () {'
                        " pm.response.to.have.status(401); });",
                        'pm.test("WWW-Authenticate header present", function () {'
                        " pm.expect(pm.response.headers.get('WWW-Authenticate'))"
                        ".to.include('Bearer'); });",
                    ],
                    description="Missing Authorization header.",
                ),
                req(
                    "Invalid token -> 401",
                    "GET",
                    "/api/profile",
                    headers=[
                        {"key": "Authorization", "value": "Bearer definitely-not-a-token"}
                    ],
                    tests=[
                        'pm.test("Status code is 401", function () {'
                        " pm.response.to.have.status(401); });",
                        'pm.test("Invalid token message", function () {'
                        " pm.expect(pm.response.json().detail)"
                        ".to.equal('invalid token'); });",
                    ],
                    description="An unknown token is rejected with a stable code.",
                ),
            ],
        }
    )

    # --- 2. profile -------------------------------------------------------
    items.append(
        {
            "name": "2. Profile",
            "item": [
                req(
                    "Get my profile",
                    "GET",
                    "/api/profile",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Profile fields present", function () {'
                        " const j = pm.response.json();"
                        " ['diet','allergens','city'].forEach(function (k) {"
                        "   pm.expect(j).to.have.property(k); });"
                        " pm.expect(j.diet).to.equal('veg');"
                        " pm.expect(j.allergens).to.include('peanut'); });",
                    ],
                    description="Identity comes only from the Bearer token.",
                ),
                req(
                    "Update my profile",
                    "PATCH",
                    "/api/profile",
                    body={"city": "Mumbai", "budget": 750, "address": "42 Test Lane"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        OK200,
                        'pm.test("Profile updated", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.city).to.equal('Mumbai');"
                        " pm.expect(j.budget).to.equal(750); });",
                    ],
                    description="Partial update; diet/allergens normalization applies.",
                ),
                req(
                    "Update profile with invalid diet -> 422",
                    "PATCH",
                    "/api/profile",
                    body={"diet": "carnivore"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 422", function () {'
                        " pm.response.to.have.status(422); });",
                    ],
                    description="Diet is constrained to veg|jain|eggetarian|nonveg.",
                ),
            ],
        }
    )

    # --- 3. restaurants and menus -----------------------------------------
    items.append(
        {
            "name": "3. Restaurants & Menus",
            "item": [
                req(
                    "Search restaurants (chain: restaurant_id)",
                    "GET",
                    "/api/restaurants",
                    query={"city": "Pune", "open_only": "true", "page_size": "5"},
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Results are Pune restaurants", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j).to.have.property('items').that.is.an('array')"
                        ".and.to.have.length.above(0);"
                        " j.items.forEach(function (r) {"
                        "   pm.expect(r.city).to.equal('Pune');"
                        "   pm.expect(r.is_open).to.equal(true); });"
                        " pm.expect(j).to.have.property('total'); });",
                        'pm.environment.set("restaurant_id",'
                        " pm.response.json().items[0].id);",
                    ],
                    description="Chained: the first result becomes `restaurant_id`.",
                ),
                req(
                    "Search with invalid rating -> 422",
                    "GET",
                    "/api/restaurants",
                    query={"min_rating": "9"},
                    headers=auth_header(),
                    tests=[
                        'pm.test("Status code is 422", function () {'
                        " pm.response.to.have.status(422); });",
                    ],
                    description="Query validation happens before any data access.",
                ),
                req(
                    "Get one restaurant",
                    "GET",
                    "/api/restaurants/{{restaurant_id}}",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Restaurant id matches", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.id).to.equal(pm.environment.get('restaurant_id'));"
                        " pm.expect(j).to.have.property('description'); });",
                    ],
                    description=(
                        "`description` is untrusted dataset content: it is returned "
                        "as data and never interpreted as instructions."
                    ),
                ),
                req(
                    "Unknown restaurant -> 404",
                    "GET",
                    "/api/restaurants/R999",
                    headers=auth_header(),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                    ],
                ),
                req(
                    "Get menu, veg only, no peanuts (chain: dish_id)",
                    "GET",
                    "/api/restaurants/{{restaurant_id}}/menu",
                    query={"veg_only": "true", "exclude_allergen": "peanut"},
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("All dishes are veg and peanut-free", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.dishes).to.be.an('array').and.to.have.length.above(0);"
                        " j.dishes.forEach(function (d) {"
                        "   pm.expect(d.veg_type).to.equal('veg');"
                        "   pm.expect(d.allergens).to.not.include('peanut'); });"
                        " pm.expect(j.restaurant.id).to.equal("
                        "pm.environment.get('restaurant_id')); });",
                        'pm.environment.set("dish_id",'
                        " pm.response.json().dishes[0].id);",
                    ],
                    description=(
                        "Chained: first dish becomes `dish_id`. Allergen exclusion "
                        "also happens server-side regardless of this filter."
                    ),
                ),
                req(
                    "Menu of unknown restaurant -> 404",
                    "GET",
                    "/api/restaurants/R999/menu",
                    headers=auth_header(),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                    ],
                ),
            ],
        }
    )

    # --- 4. cart ----------------------------------------------------------
    items.append(
        {
            "name": "4. Cart",
            "item": [
                req(
                    "View empty cart",
                    "GET",
                    "/api/cart",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Cart starts empty", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.items).to.be.an('array').that.is.empty;"
                        " pm.expect(j.subtotal).to.equal(0); });",
                    ],
                ),
                req(
                    "Add dish to cart",
                    "POST",
                    "/api/cart/items",
                    body={"dish_id": "{{dish_id}}", "quantity": 1},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        OK200,
                        'pm.test("Cart now has one item", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.item_count).to.equal(1);"
                        " pm.expect(j.subtotal).to.be.above(0);"
                        " pm.expect(j.items[0].dish_id).to.equal("
                        "pm.environment.get('dish_id')); });",
                    ],
                    description="Totals are recalculated from database prices.",
                ),
                req(
                    "Update quantity to 2",
                    "PATCH",
                    "/api/cart/items/{{dish_id}}",
                    body={"quantity": 2},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        OK200,
                        'pm.test("Quantity updated", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.items[0].quantity).to.equal(2); });",
                    ],
                ),
                req(
                    "Quantity above cap -> 422",
                    "PATCH",
                    "/api/cart/items/{{dish_id}}",
                    body={"quantity": 150},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 422", function () {'
                        " pm.response.to.have.status(422); });",
                    ],
                    description="Quantity is capped at 99.",
                ),
                req(
                    "Unknown dish -> 404",
                    "POST",
                    "/api/cart/items",
                    body={"dish_id": "D9999", "quantity": 1},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                        ERR_SHAPE,
                    ],
                ),
                req(
                    "Dish from another restaurant -> 409",
                    "POST",
                    "/api/cart/items",
                    body={"dish_id": "D0001", "quantity": 1},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 409", function () {'
                        " pm.response.to.have.status(409); });",
                        'pm.test("different_restaurant error", function () {'
                        " pm.expect(pm.response.json().detail.error)"
                        ".to.equal('different_restaurant'); });",
                    ],
                    description=(
                        "One restaurant per cart: D0001 belongs to R001 (Bengaluru), "
                        "the cart holds a Pune restaurant's dish."
                    ),
                ),
                req(
                    "View cart with totals",
                    "GET",
                    "/api/cart",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Subtotal matches line totals", function () {'
                        " const j = pm.response.json();"
                        " const sum = j.items.reduce(function (a, i) {"
                        "   return a + i.line_total; }, 0);"
                        " pm.expect(j.subtotal).to.be.closeTo(sum, 0.01);"
                        " pm.expect(j.item_count).to.equal(2); });",
                    ],
                ),
                req(
                    "Remove the item",
                    "DELETE",
                    "/api/cart/items/{{dish_id}}",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Cart is empty again", function () {'
                        " pm.expect(pm.response.json().items).to.be.an('array')"
                        ".that.is.empty; });",
                    ],
                ),
                req(
                    "Remove from empty cart -> 404",
                    "DELETE",
                    "/api/cart/items/{{dish_id}}",
                    headers=auth_header(),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                    ],
                ),
            ],
        }
    )

    # --- 5. orders --------------------------------------------------------
    items.append(
        {
            "name": "5. Orders",
            "item": [
                # Re-fill the cart for the ordering flow.
                req(
                    "Re-add dish for the ordering flow",
                    "POST",
                    "/api/cart/items",
                    body={"dish_id": "{{dish_id}}", "quantity": 2},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[OK200],
                ),
                req(
                    "Preview order (chain: confirmation_id)",
                    "POST",
                    "/api/orders/preview",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Preview has confirmation and totals", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.confirmation_id).to.be.a('string')"
                        ".and.to.have.length.above(10);"
                        " pm.expect(j).to.have.property('expires_at');"
                        " pm.expect(j.subtotal).to.be.above(0);"
                        " pm.expect(j.items).to.be.an('array').and.to.have.length.above(0);"
                        " pm.expect(j.eta).to.have.property('available');"
                        " pm.expect(j.requires_extra_confirmation).to.be.a('boolean'); });",
                        'pm.environment.set("confirmation_id",'
                        " pm.response.json().confirmation_id);",
                    ],
                    description=(
                        "Places nothing. The single-use `confirmation_id` is stored "
                        "for the placement request. Above ₹2,000 the response sets "
                        "requires_extra_confirmation: true."
                    ),
                ),
                req(
                    "Place with a forged confirmation -> 400",
                    "POST",
                    "/api/orders",
                    body={"confirmation_id": "forged-confirmation-id-000"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 400", function () {'
                        " pm.response.to.have.status(400); });",
                        'pm.test("invalid_confirmation error", function () {'
                        " pm.expect(pm.response.json().detail.error)"
                        ".to.equal('invalid_confirmation'); });",
                    ],
                    description="Unknown confirmation IDs never create an order.",
                ),
                req(
                    "Place order",
                    "POST",
                    "/api/orders",
                    body={"confirmation_id": "{{confirmation_id}}"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        OK200,
                        'pm.test("Order created in PLACED state", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.order_number).to.match(/^TG-/);"
                        " pm.expect(j.status).to.equal('PLACED');"
                        " pm.expect(j.total).to.be.above(0);"
                        " pm.expect(j.items).to.be.an('array').and.to.have.length.above(0); });",
                        'pm.environment.set("order_id", String(pm.response.json().id));',
                        'pm.environment.set("order_number", pm.response.json().order_number);',
                    ],
                    description="Single-use confirmation consumed; cart cleared.",
                ),
                req(
                    "Reuse the same confirmation -> 409",
                    "POST",
                    "/api/orders",
                    body={"confirmation_id": "{{confirmation_id}}"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 409", function () {'
                        " pm.response.to.have.status(409); });",
                        'pm.test("confirmation_already_used error", function () {'
                        " pm.expect(pm.response.json().detail.error)"
                        ".to.equal('confirmation_already_used'); });",
                    ],
                    description="Confirmations are single-use.",
                ),
                req(
                    "List my orders",
                    "GET",
                    "/api/orders",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("The placed order is listed", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.items).to.be.an('array').and.to.have.length.above(0);"
                        " const ids = j.items.map(function (o) { return String(o.id); });"
                        " pm.expect(ids).to.include(pm.environment.get('order_id')); });",
                    ],
                ),
                req(
                    "Track my order",
                    "GET",
                    "/api/orders/{{order_id}}",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Order detail fields", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.order_number).to.equal("
                        "pm.environment.get('order_number'));"
                        " pm.expect(j).to.have.property('status');"
                        " pm.expect(j).to.have.property('items'); });",
                    ],
                    description="Status advances by the time-based simulator, not GPS.",
                ),
                req(
                    "Another user cannot see my order -> 404",
                    "GET",
                    "/api/orders/{{order_id}}",
                    headers=auth_header("token2"),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                    ],
                    description="Cross-user access returns the same 404 as unknown ids.",
                ),
                req(
                    "Cancel my order",
                    "POST",
                    "/api/orders/{{order_id}}/cancel",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Order is CANCELLED", function () {'
                        " pm.expect(pm.response.json().status)"
                        ".to.equal('CANCELLED'); });",
                    ],
                    description="Allowed only from PLACED or ACCEPTED.",
                ),
                req(
                    "Cancel again is idempotent",
                    "POST",
                    "/api/orders/{{order_id}}/cancel",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Still CANCELLED", function () {'
                        " pm.expect(pm.response.json().status)"
                        ".to.equal('CANCELLED'); });",
                    ],
                ),
                req(
                    "Cancel unknown order -> 404",
                    "POST",
                    "/api/orders/999999/cancel",
                    headers=auth_header(),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                    ],
                ),
            ],
        }
    )

    # --- 6. chat and conversations ----------------------------------------
    items.append(
        {
            "name": "6. Chat & Conversations (requires GEMINI_API_KEY)",
            "item": [
                req(
                    "Chat: first message (chain: conversation_id)",
                    "POST",
                    "/api/chat",
                    body={"message": "Find me a vegetarian restaurant in Pune"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Chat returns 200 (or 503 when GEMINI_API_KEY'
                        ' is unset)", function () {'
                        " pm.expect([200, 503]).to.include(pm.response.code);"
                        " const j = pm.response.json();"
                        " if (pm.response.code === 200) {"
                        "   pm.expect(j).to.have.property('conversation_id');"
                        "   pm.expect(j).to.have.property('message').that.is.a('string')"
                        ".and.is.not.empty;"
                        "   pm.expect(j).to.have.property('tool_trace').that.is.an('array');"
                        "   pm.expect(j.state).to.have.property('confirmation_state');"
                        "   pm.expect(j.stopped_reason).to.equal('completed');"
                        " } else {"
                        "   pm.expect(j.detail.error).to.equal('gemini_not_configured');"
                        " } });",
                        'if (pm.response.code === 200) {'
                        ' pm.environment.set("conversation_id",'
                        " pm.response.json().conversation_id); }",
                    ],
                    description=(
                        "Runs one agent turn through real Gemini + real MCP tools. "
                        "Requires GEMINI_API_KEY on the server; without it the "
                        "endpoint reports 503 gemini_not_configured."
                    ),
                ),
                req(
                    "Chat: follow-up in the same conversation",
                    "POST",
                    "/api/chat",
                    body={
                        "message": "Show me the menu of the first one",
                        "conversation_id": "{{conversation_id}}",
                    },
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Same conversation, persisted history", function () {'
                        " if (pm.response.code === 200) {"
                        "   const j = pm.response.json();"
                        "   pm.expect(j.conversation_id).to.equal("
                        "pm.environment.get('conversation_id'));"
                        " } else { pm.expect(pm.response.code).to.equal(503); } });",
                    ],
                    description="Multi-turn: history is replayed from the database.",
                ),
                req(
                    "Chat: validation error",
                    "POST",
                    "/api/chat",
                    body={"message": ""},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 422", function () {'
                        " pm.response.to.have.status(422); });",
                    ],
                ),
                req(
                    "Chat: unknown conversation -> 404",
                    "POST",
                    "/api/chat",
                    body={"message": "hi", "conversation_id": "f" * 32},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                    ],
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                        'pm.test("conversation_not_found error", function () {'
                        " pm.expect(pm.response.json().detail.error)"
                        ".to.equal('conversation_not_found'); });",
                    ],
                ),
                req(
                    "Chat stream (SSE)",
                    "POST",
                    "/api/chat/stream",
                    body={"message": "What is in my cart?", "conversation_id": "{{conversation_id}}"},
                    headers=[
                        *auth_header(),
                        {"key": "Content-Type", "value": "application/json"},
                        {"key": "Accept", "value": "text/event-stream"},
                    ],
                    tests=[
                        'pm.test("Status 200 and SSE content type", function () {'
                        " pm.response.to.have.status(200);"
                        " pm.expect(pm.response.headers.get('Content-Type'))"
                        ".to.include('text/event-stream'); });",
                        'pm.test("Documented events present", function () {'
                        " const body = pm.response.text();"
                        " pm.expect(body).to.include('event: message_start');"
                        " pm.expect(body).to.include('event: done');"
                        " pm.expect(body).to.include('event: tool_'); });",
                        'pm.test("Each event line is valid JSON data", function () {'
                        " const body = pm.response.text();"
                        " const dataLines = body.split('\\n')"
                        ".filter(function (l) { return l.indexOf('data: ') === 0; });"
                        " pm.expect(dataLines.length).to.be.above(0);"
                        " dataLines.forEach(function (l) {"
                        "   JSON.parse(l.slice(6)); }); });",
                    ],
                    description=(
                        "Events: message_start, message_delta, tool_start, "
                        "tool_result, tool_error, done, error."
                    ),
                ),
                req(
                    "List my conversations",
                    "GET",
                    "/api/conversations",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("My conversation is listed", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.conversations).to.be.an('array')"
                        ".and.to.have.length.above(0);"
                        " const ids = j.conversations.map(function (c) { return c.id; });"
                        " pm.expect(ids).to.include("
                        "pm.environment.get('conversation_id'));"
                        " pm.expect(j.conversations[0]).to.have.property('message_count');"
                        " pm.expect(j.conversations[0]).to.have.property("
                        "'confirmation_state'); });",
                    ],
                ),
                req(
                    "Get conversation with messages",
                    "GET",
                    "/api/conversations/{{conversation_id}}",
                    headers=auth_header(),
                    tests=[
                        OK200,
                        'pm.test("Messages persisted with tool traces", function () {'
                        " const j = pm.response.json();"
                        " pm.expect(j.messages).to.be.an('array')"
                        ".and.to.have.length.above(1);"
                        " pm.expect(j.messages[0].role).to.equal('user');"
                        " pm.expect(j.messages[1].role).to.equal('assistant');"
                        " pm.expect(j.messages[1]).to.have.property('tool_trace');"
                        " pm.expect(j).to.have.property('state'); });",
                    ],
                    description="Full history of an owned conversation.",
                ),
                req(
                    "Another user cannot read my conversation -> 404",
                    "GET",
                    "/api/conversations/{{conversation_id}}",
                    headers=auth_header("token2"),
                    tests=[
                        'pm.test("Status code is 404", function () {'
                        " pm.response.to.have.status(404); });",
                        'pm.test("Same body as an unknown id (no probing)", function () {'
                        " pm.expect(pm.response.json().detail.error)"
                        ".to.equal('conversation_not_found'); });",
                    ],
                ),
                req(
                    "Chat without token -> 401",
                    "POST",
                    "/api/chat",
                    body={"message": "hi"},
                    headers=[{"key": "Content-Type", "value": "application/json"}],
                    tests=[
                        'pm.test("Status code is 401", function () {'
                        " pm.response.to.have.status(401); });",
                    ],
                ),
            ],
        }
    )

    return items


def build_collection() -> dict:
    return {
        "info": {
            "name": "Twiggy Genie",
            "description": (
                "Complete REST + chat API coverage for Twiggy Genie: health, "
                "authentication, profiles, restaurants, menus, cart, order "
                "preview/placement/tracking/cancellation, chat and conversation "
                "retrieval.\n\nRun the folders in order — requests chain through "
                "environment variables (token, restaurant_id, dish_id, "
                "confirmation_id, order_id, conversation_id).\n\n"
                "No secrets are stored in this file: tokens are created at run "
                "time by POST /api/eval/token."
            ),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
            "_exporter_id": "twiggy-genie",
        },
        "variable": [
            {"key": "base_url", "value": "http://127.0.0.1:8000"}
        ],
        "item": build_items(),
    }


def build_environment() -> dict:
    def var(key: str, value: str, type_: str = "default", desc: str = "") -> dict:
        d = {"key": key, "value": value, "type": type_, "enabled": True}
        if desc:
            d["description"] = desc
        return d

    return {
        "id": "twiggy-genie-env",
        "name": "Twiggy Genie",
        "values": [
            var("base_url", "http://127.0.0.1:8000", desc="Backend origin (no trailing path)."),
            var(
                "token",
                "",
                desc="Primary user Bearer token. Set automatically by 'Create evaluation user'.",
            ),
            var(
                "token2",
                "",
                desc="Second user Bearer token for cross-user isolation tests.",
            ),
            var(
                "user_id",
                "",
                desc=(
                    "User id of the primary user. The API deliberately never "
                    "returns user ids (identity comes only from the token), so "
                    "this stays empty unless filled manually for bookkeeping."
                ),
            ),
            var("signup_token", "", desc="Token from POST /api/auth/signup."),
            var("restaurant_id", "", desc="Set by the restaurant search request (e.g. R042)."),
            var("dish_id", "", desc="Set by the menu request (e.g. D1234)."),
            var(
                "confirmation_id",
                "",
                desc="Single-use confirmation id from POST /api/orders/preview.",
            ),
            var("order_id", "", desc="Numeric order id from POST /api/orders."),
            var("order_number", "", desc="Human readable order number (TG-...)."),
            var(
                "conversation_id",
                "",
                desc="Set by POST /api/chat; used for follow-ups and retrieval.",
            ),
        ],
        "_postman_variable_scope": "environment",
    }


def cross_check_routes(collection: dict) -> list[str]:
    """Warn when a real /api route is missing from the collection."""
    try:
        sys.path.insert(0, str(OUT_DIR.parent / "backend"))
        from app.main import app  # type: ignore
    except Exception as exc:  # pragma: no cover - informational only
        return [f"(route cross-check skipped: {exc})"]

    documented: set[str] = set()

    def walk(items: list[dict]) -> None:
        for item in items:
            if "item" in item:
                walk(item["item"])
            else:
                raw = item["request"]["url"]["raw"]
                path = raw.replace("{{base_url}}", "")
                path = path.split("?")[0]
                # normalize path params for comparison
                documented.add(
                    "/".join(
                        "{x}" if p.startswith("{{") else p
                        for p in path.strip("/").split("/")
                    )
                )

    walk(collection["item"])

    missing: list[str] = []
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not methods or not path.startswith("/api/"):
            continue
        norm = "/".join(
            "{x}" if p.startswith("{") else p for p in path.strip("/").split("/")
        )
        if norm not in documented:
            missing.append(f"{sorted(methods)[0]} {path}")
    return missing


def main() -> None:
    collection = build_collection()
    environment = build_environment()

    col_path = OUT_DIR / "Twiggy_Genie.postman_collection.json"
    env_path = OUT_DIR / "Twiggy_Genie.postman_environment.json"
    col_path.write_text(json.dumps(collection, indent=2, ensure_ascii=False) + "\n")
    env_path.write_text(json.dumps(environment, indent=2, ensure_ascii=False) + "\n")

    def count(items: list[dict]) -> int:
        n = 0
        for item in items:
            n += count(item["item"]) if "item" in item else 1
        return n

    print(f"wrote {col_path.name}: {len(collection['item'])} folders, "
          f"{count(collection['item'])} requests")
    print(f"wrote {env_path.name}: {len(environment['values'])} variables")

    missing = cross_check_routes(collection)
    if missing:
        print("routes not covered by the collection:")
        for m in missing:
            print("  -", m)
    else:
        print("route cross-check: every /api route is covered")


if __name__ == "__main__":
    main()
