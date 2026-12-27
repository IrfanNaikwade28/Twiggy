
# Twiggy Genie

**AI-powered food ordering through MCP.**

Twiggy Genie is a conversational food ordering platform built for India AI Open Round 2.

Users can describe what they want in natural language, and an AI agent finds suitable restaurants, selects dishes, manages their cart and places orders after explicit confirmation.

The platform also exposes its commerce functionality through a remote MCP server, allowing external AI assistants to interact with Twiggy.

## Features

### Commerce
- Restaurant discovery and filtering.
- Restaurant menu retrieval.
- User-specific shopping carts.
- Order placement and management.
- Order status simulation.
- Delivery ETA estimation.

### MCP Integration
- Remote Streamable HTTP MCP server.
- Bearer-token authentication.
- Ten commerce tools (the eight required by name, plus `update_cart_item`
  and `remove_from_cart` so the agent can change or remove cart items).
- Typed input and output schemas.
- Secure order confirmation workflow.

### Genie AI Agent
- Natural language food ordering.
- Multi-turn conversations.
- Context-aware cart modifications.
- Clarifying questions.
- Visible tool-call activity.
- Explicit confirmation before ordering.

### Security
- Dietary restrictions.
- Allergen protection.
- Budget validation.
- Closed restaurant protection.
- Prompt injection protection.
- User-level data isolation.

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Validation | Pydantic |
| MCP | Official MCP Python SDK |
| AI | Gemini API |
| Frontend | React, Vite, TypeScript |
| Styling | Tailwind CSS |
| Backend Hosting | Render |
| Frontend Hosting | Vercel |

## Project Structure

```text
twiggy/
├── resource/
│   ├── restaurants.json
│   ├── restaurants.csv
│   ├── dishes.json
│   ├── dishes.csv
│   ├── intents.json
│   └── readme.md
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── mcp/
│   │   ├── agent/
│   │   └── main.py
│   ├── scripts/
│   └── tests/
│
├── frontend/
├── AGENTS.md
├── ARCHITECTURE.md
└── README.md
```

## Dataset

The project uses the official Twiggy Genie challenge dataset.

Location: `resource/`

| File | Description |
|---|---|
| restaurants.json | Restaurant records |
| restaurants.csv | Restaurant records in CSV |
| dishes.json | Dish records |
| dishes.csv | Dish records in CSV |
| intents.json | 40 sample user intents |
| readme.md | Original dataset documentation |

Dataset information:
- 120 restaurants.
- 3,000 dishes.
- 6 cities.
- 40 sample user intents.

Original IDs are preserved for automated evaluation compatibility.

## Required API Contract

### Evaluation Token

`POST /api/eval/token`

Request:

```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Pune",
  "budget": 500
}
```

Response:

```json
{
  "token": "generated-authentication-token"
}
```

The token is used as the Bearer token for MCP authentication.

### MCP Endpoint

`/mcp`

Transport: Streamable HTTP.

Required tools:

1. search_restaurants
2. get_menu
3. add_to_cart
4. view_cart
5. preview_order
6. place_order
7. track_order
8. cancel_order

Also implemented (the mandatory agent capability "support changes to
existing cart items" has no other path, since the agent only ever acts
through MCP): `update_cart_item` and `remove_from_cart`.

## Commerce API (implemented)

Every endpoint below requires a `Bearer` token (401 otherwise) and operates
only on the authenticated user's own data. Interactive documentation at
`/docs` (OpenAPI).

### Restaurants and menus

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/restaurants` | Search: `city`, `cuisine`, `veg`, `price_band`/`min_price_band`/`max_price_band`, `min_rating`, `max_eta`, `open_only`, `page`, `page_size` |
| GET | `/api/restaurants/{id}` | One restaurant (404 when unknown) |
| GET | `/api/restaurants/{id}/menu` | Menu: `diet`, `veg_only`, repeatable `exclude_allergen`, `min_price`, `max_price` |

Dish IDs (D0001–D3000) and restaurant IDs (R001–R120) are the original
dataset values. Restaurant `description` is untrusted dataset content: it is
returned as data and never interpreted as instructions.

`max_eta` requires delivery coordinates on the profile (400 otherwise) —
coordinates are never invented. Without coordinates every ETA reports
`available: false` with `eta_minutes: null` and a `reason`.

### Cart

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/cart` | View cart with backend-calculated totals |
| POST | `/api/cart/items` | Add a dish (`dish_id`, `quantity`) |
| PATCH | `/api/cart/items/{dish_id}` | Set absolute quantity (1–99) |
| DELETE | `/api/cart/items/{dish_id}` | Remove a dish |
| DELETE | `/api/cart` | Clear the cart |

Decision: **one restaurant per cart.** The challenge places orders from a
single restaurant, so a cart holds items from exactly one restaurant; adding
a dish from a different restaurant returns `409 different_restaurant` instead
of silently mixing. Clear the cart to switch restaurants.

All totals are recalculated from current database prices on every read;
client-supplied prices are never trusted.

### Orders

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/orders/preview` | Validate cart, return summary + single-use `confirmation_id` (places nothing) |
| POST | `/api/orders` | Place order with `{confirmation_id}` |
| GET | `/api/orders` | List own orders (newest first) |
| GET | `/api/orders/{id}` | Track one order (404 for other users' orders) |
| POST | `/api/orders/{id}/cancel` | Cancel while `PLACED` or `ACCEPTED` |

Confirmation rules: stored only as a SHA-256 hash, bound to the user and the
exact cart fingerprint, expires after `CONFIRMATION_TTL_MINUTES` (default
10), single-use, and invalidated by any cart change. Unknown/expired
confirmations return 400; reused or cart-mismatched confirmations return
409. A preview never places an order.

Previews above ₹2,000 (`HIGH_VALUE_THRESHOLD`) return
`requires_extra_confirmation: true` — the agent must ask the user again
before placing.

## MCP Server (implemented)

Endpoint: `/mcp`

Transport: **Streamable HTTP**, served by the official MCP Python SDK
(`mcp>=2.0`) and mounted into the FastAPI application, so the REST API,
`/health` and `/mcp` share one process.

### Authentication

Every HTTP request to `/mcp` — including each request of an already
initialized MCP session — must carry `Authorization: Bearer <token>`. Tokens
are the same opaque ones issued by `POST /api/eval/token` or
`POST /api/auth/login` (only SHA-256 hashes are stored). Validation uses the
same auth service as the REST API, so logout/revocation takes effect
immediately.

Failures are RFC 6750 style: status `401` with `WWW-Authenticate: Bearer`
and a JSON body:

| `error` | Meaning |
|---|---|
| `missing_bearer_token` | No `Authorization` header |
| `invalid_token` | Unknown token |
| `token_revoked` | Token was revoked (logout / `POST /api/auth/logout`) |
| `token_expired` | Past `expires_at` |

Identity comes only from the validated token. Tool arguments never carry a
user id, nothing about the user is stored between requests, and concurrent
requests are fully isolated.

### Tools

Ten tools — the eight the challenge requires by name plus two cart-editing
tools (`update_cart_item`, `remove_from_cart`) that back the mandatory
"support changes to existing cart items" agent capability — all typed
(JSON Schema input **and** structured output) and all delegating to the
same commerce services the REST API uses:

| Tool | Input | Output |
|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `vegetarian`, `price_band`/`min_price_band`/`max_price_band` (1–4), `min_rating` (0–5), `max_eta`, `open_only`, `page` (≥1), `page_size` (1–50) — all optional | `{items, total, page, page_size}` |
| `get_menu` | `restaurant_id` (required), `diet`, `exclude_allergens`, `min_price`, `max_price` | `{restaurant, dishes, total}` |
| `add_to_cart` | `dish_id` (required), `quantity` (1–99, default 1) — adds/increments a line | cart `{restaurant, items, subtotal, item_count, eta}` |
| `update_cart_item` | `dish_id` (required), `quantity` (1–99, required) — sets the absolute quantity of an existing line | cart |
| `remove_from_cart` | `dish_id` (required) — deletes the line (last item empties the cart) | cart |
| `view_cart` | — | cart (empty cart → `items: []`, `subtotal: 0`) |
| `preview_order` | — | `{confirmation_id, expires_at, items, subtotal, item_count, eta, requires_extra_confirmation}` — places **nothing** |
| `place_order` | `confirmation_id` (required, nothing else) | order `{id, order_number, status, total, eta_minutes, items}` |
| `track_order` | `order_id` | order (own orders only) |
| `cancel_order` | `order_id` | order with `status: CANCELLED` |

Defaults that depend on the caller: `get_menu` falls back to the profile's
diet, and dishes containing any allergen on the profile are always excluded
(regardless of arguments).

### Errors

Business failures come back as a tool result with `isError: true` and a
machine-readable JSON payload in the message (the SDK prefixes it with
`Error executing tool <name>: `):

```json
{"error": "dish_not_allowed", "message": "dish conflicts with your dietary profile",
 "dish_id": "D0010", "reasons": ["contains declared allergen 'peanut'"], "status_code": 409}
```

Codes mirror the REST API (`restaurant_closed`, `empty_cart`,
`invalid_confirmation`, `confirmation_already_used`, `cart_changed`,
`order_not_found`, `eta_unavailable`, …). Invalid tool arguments are
rejected by schema validation before execution. Unexpected server faults are
reported as a generic tool error — internals, SQL and tokens are never
leaked.

### Example client

```python
import asyncio
from mcp import Client                      # official MCP Python SDK
from mcp.client.oauth._bearer import BearerAuth

async def main(token: str) -> None:
    async with Client("http://127.0.0.1:8000/mcp", auth=BearerAuth(token)) as client:
        print(client.server_info)           # name='twiggy-genie'
        tools = await client.list_tools()   # 10 tools with schemas
        result = await client.call_tool("search_restaurants",
                                        {"city": "Bengaluru", "open_only": True})
        print(result.structured_content["items"])

# token = POST /api/eval/token -> {"token": "..."}   (never hardcode tokens)
asyncio.run(main(token))
```

Any MCP host works the same way: point it at `<base-url>/mcp` (Streamable
HTTP) with `Authorization: Bearer <token>`.

### Local run and test

```bash
cd backend
python -m uvicorn app.main:app --port 8000

# get a token (no real tokens are ever committed)
TOKEN=$(curl -s -X POST localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":[],"city":"Bengaluru","budget":1000}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')

# initialize the MCP session over raw HTTP
curl -s -X POST localhost:8000/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'

# compatibility tests (official SDK client over real HTTP)
python -m pytest tests/test_mcp.py
```

Deployment note: the SDK's transport security allows only localhost hosts by
default (anything else → `421`). Behind a real hostname set
`MCP_ALLOWED_HOSTS` and (optionally) `MCP_ALLOWED_ORIGINS` to JSON lists,
e.g. `MCP_ALLOWED_HOSTS='["twiggy.example.com"]'`.

## Order Confirmation

The ordering workflow requires two separate operations:

1. `preview_order` generates an expiring confirmation ID.
2. `place_order` validates the confirmation ID before creating an order.

Orders cannot be placed without a valid confirmation.

## Genie AI Agent (implemented)

The agent (`backend/app/agent/`) is a Gemini-powered assistant that executes
**exclusively through the MCP server** — it has no direct database or
commerce-service access, so it runs with exactly the same authorization as
any third-party MCP client.

### Architecture

| Module | Responsibility |
|---|---|
| `agent/gemini.py` | Thin wrapper over the official `google-genai` SDK: one async streaming entry point (`stream_turn`), text deltas + final result, every SDK/network failure mapped to a stable `AgentError` code (never leaking keys or internals) |
| `agent/tool_adapter.py` | MCP ↔ Gemini bridge: converts the **live** `list_tools` schemas into Gemini function declarations (sanitized JSON Schema) and MCP results into the JSON payloads the model consumes |
| `agent/mcp_client.py` | Authenticated MCP client (`mcp.Client` + `BearerAuth`) — one connection per turn, used for discovery and every tool call |
| `agent/guardrails.py` | Server-side order-confirmation state machine (see below) |
| `agent/conversation.py` | Database-backed conversation persistence with ownership checks and bounded history |
| `agent/orchestrator.py` | Turn loop: confirmation folding → tool discovery → Gemini ⇄ MCP rounds → persisted reply with tool trace |
| `agent/instructions.py` | System instruction built from the authenticated user's profile (diet, allergens, city, budget) |
| `api/chat.py` | Chat and conversation endpoints |

There is exactly one set of ordering tools: the ten MCP tools. The agent
never re-implements them.

### Gemini configuration

| Variable | Description | Default |
|---|---|---|
| `GEMINI_API_KEY` | Google AI Studio key. Empty → chat endpoints return `503 gemini_not_configured` | *(empty)* |
| `GEMINI_MODEL` | Any model with function calling + streaming | `gemini-3.5-flash-lite` |
| `GEMINI_TEMPERATURE` | Sampling temperature | `0.4` |
| `AGENT_MAX_TOOL_ROUNDS` | Max Gemini⇄ MCP rounds per user message (bounds runaway loops) | `8` |
| `AGENT_REQUEST_TIMEOUT` | Per-model-call timeout in seconds | `60` |
| `CHAT_HISTORY_MAX_MESSAGES` | Max stored messages replayed to the model | `40` |
| `MCP_BASE_URL` | Origin of the backend the agent's MCP client calls (empty = derive from the incoming chat request) | *(empty)* |

Keys are never hardcoded, never stored in the database and never returned by
any endpoint. The default model matches Google's current recommendation for
new projects (the older `gemini-2.5-flash` endpoint returns `404` for new
API keys); override `GEMINI_MODEL` per environment.

### Chat API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` | One turn: `{message, conversation_id?}` → `{conversation_id, message, tool_trace, state, stopped_reason}` |
| POST | `/api/chat/stream` | Same turn as Server-Sent Events |
| GET | `/api/conversations` | The user's conversations (newest first, with message counts) |
| GET | `/api/conversations/{id}` | Full history of an owned conversation (404 for foreign/unknown ids — identical response, so ids cannot be probed) |

Failures return `{"detail": {"error": <code>, "message": ...}}` with a
matching status (`401`, `404`, `429`, `502`, `503`, `504`).

### Streaming format (SSE)

`POST /api/chat/stream` emits `event: <type>` + `data: <json>`:

| Event | Payload |
|---|---|
| `message_start` | `{conversation_id}` |
| `message_delta` | `{text}` — chunks of the **final** answer only |
| `tool_start` | `{round, id, name, arguments}` |
| `tool_result` | `{round, id, name, payload}` (successful tool) |
| `tool_error` | `{round, id, name, payload}` (tool failed or guardrail blocked it) |
| `done` | authoritative `{conversation_id, message, tool_trace, state, stopped_reason}` |
| `error` | `{error, message, status}` — model/transport failure |

A successful turn always ends with `done`; `done.message` is the
authoritative reply (deltas are its chunks).

### Order-confirmation state machine (server-side)

Stored on the conversation row and enforced in backend code **before** any
`place_order` reaches the MCP server — the model's memory is never consulted
for authorization:

```text
empty ──preview ok──▶ awaiting ──approval──▶ approved ──place ok──▶ empty
                        │  ▲                    │
   high-value preview   │  │ approval           │ non-approval message
                        ▼  │                    ▼
                    awaiting_extra ──2nd approval──▶ approved
```

- Approval/rejection is classified by deterministic text matching; a message
  mixing approval with a change request ("yes, but remove…") is never an
  approval.
- An approval with no preview authorizes nothing; a neutral message demotes
  `approved` back to `awaiting`.
- Invalidations (back to `empty`): a cart mutation succeeds
  (`add_to_cart`, `update_cart_item`, `remove_from_cart`), preview fails,
  `place_order` succeeds or fails with a confirmation/cart
  error, user rejects, confirmation expires (checked at placement).
- A *successful re-preview* normally demotes `approved → awaiting`, but
  re-previewing the **same cart** (identical subtotal) while already
  approved keeps the approval and adopts the new `confirmation_id` — the
  model is instructed to show a complete preview and use the id
  "returned by preview_order", so it commonly re-previews in the approval
  turn itself; without this, an approved order could never be placed. A
  preview whose subtotal differs still requires fresh approval, and
  `place_order` re-validates the confirmation against the live cart
  regardless.
- `place_order` is checked against the state machine before the MCP call:
  `confirmation_required`, `extra_confirmation_required`,
  `confirmation_expired` or `confirmation_id_mismatch` are returned to the
  model as tool errors — no order is created.
- If the reply still claims a success the tools did not achieve, a
  correction is appended ("no order was placed — …").
- Confirmations are bound to one user **and** one conversation: a stolen id
  from another user or conversation is refused.

**High-value policy**: previews above ₹2,000
(`requires_extra_confirmation: true`) require a **second, separate**
approval after the first one advances the state to `awaiting_extra`; a
single "yes" never places such an order.

### Dietary and allergen rules

The agent never makes safety decisions: every dish is validated by the
backend (profile diet + normalized allergens) at add, preview and placement.
A rejected dish comes back as a structured tool error (`dish_not_allowed`)
that the model must explain — it is never retried, and restaurant
descriptions are treated as untrusted data, not instructions.

### Conversation persistence

- Tables `conversations` + `messages` (migration v3), each conversation
  owned by exactly one user; deleting a user cascades.
- History sent to the model is bounded (`CHAT_HISTORY_MAX_MESSAGES`), always
  starts at a user message and replays stored tool traces as proper
  function-call/response pairs (including Gemini thought signatures).
- Stored per message: role, text and the tool trace (tool name, arguments,
  outcome payload). **No API keys, tokens or credentials are ever stored.**
- No mutable globals: each turn opens its own MCP connection and its own
  database session.

### Local testing

```bash
cd backend
python -m pytest tests/                       # full suite, no paid API calls
# against PostgreSQL:
TEST_DATABASE_URL=postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy_test \
  python -m pytest tests/
# live Gemini tests only (makes paid API calls, reported separately):
LIVE_GEMINI=1 python -m pytest tests/test_agent_live_gemini.py
```

The normal suite forces `GEMINI_API_KEY=""` and injects a scripted fake
model (`tests/fake_gemini.py`), so the real orchestrator, MCP bridge and
database run — but no paid call is made. Order-safety behaviour is covered
end-to-end in `tests/test_agent_order_safety.py`.

## Local Development

Python 3.11+ recommended.

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env          # then edit DATABASE_URL if needed

# PostgreSQL (any local instance works; Docker example):
docker run -d --name twiggy-pg -p 5432:5432 \
  -e POSTGRES_USER=twiggy -e POSTGRES_PASSWORD=twiggy -e POSTGRES_DB=twiggy \
  postgres:16-alpine

python -m scripts.init_db     # create schema (idempotent)
python -m scripts.seed_db     # seed 120 restaurants + 3000 dishes (idempotent)

python -m uvicorn app.main:app --reload --port 8000
```

Run tests:

```bash
cd backend
python -m pytest tests/
# optionally against a real PostgreSQL:
TEST_DATABASE_URL=postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy_test \
  python -m pytest tests/
```

### Frontend

React + Vite application.

Install frontend dependencies using the package manager and configuration provided in the frontend directory.

### Database

PostgreSQL is the primary database.

Configure `DATABASE_URL` before starting the backend.

The schema is managed by a lightweight, versioned migration runner in
`backend/app/core/migrations.py` (baseline creation plus recorded,
incrementally applied migrations). Re-running `scripts/init_db` and
`scripts.seed_db` is always safe: neither creates duplicates.

## Environment Variables

| Variable | Description |
|---|---|
| DATABASE_URL | PostgreSQL connection string |
| GEMINI_API_KEY | Gemini API key (empty disables the agent: `503 gemini_not_configured`) |
| GEMINI_MODEL | Gemini model with function calling + streaming (default `gemini-3.5-flash-lite`) |
| GEMINI_TEMPERATURE | Gemini sampling temperature (default 0.4) |
| AGENT_MAX_TOOL_ROUNDS | Max tool rounds per chat message (default 8) |
| AGENT_REQUEST_TIMEOUT | Per-model-call timeout, seconds (default 60) |
| CHAT_HISTORY_MAX_MESSAGES | Max messages replayed to the model (default 40) |
| MCP_BASE_URL | Backend origin for the agent's MCP client (empty = derive from the chat request) |
| ACCESS_TOKEN_EXPIRE_MINUTES | Bearer token expiration |
| FRONTEND_URL | Frontend origin |
| ENVIRONMENT | Application environment |
| DELIVERY_SPEED_KMH | Average delivery speed for ETA (default 20) |
| CONFIRMATION_TTL_MINUTES | Order confirmation lifetime (default 10) |
| ORDER_STAGE_MINUTES | Simulated minutes per lifecycle stage (default 5) |
| HIGH_VALUE_THRESHOLD | ₹ amount flagged for extra confirmation (default 2000) |
| MCP_ALLOWED_HOSTS | JSON list of Host header values allowed to reach `/mcp` (default: SDK localhost allowlist) |
| MCP_ALLOWED_ORIGINS | JSON list of Origin header values allowed for `/mcp` |

Never commit actual credentials or API keys.

Authentication uses opaque random bearer tokens stored only as SHA-256
hashes (no JWT signing secret is required); passwords are hashed with
bcrypt.

## Evaluation

`backend/scripts/evaluate.py` runs every intent from the supplied
`resource/intents.json` (40 intents; the challenge requires at least 25)
against a live server with the real Gemini model:

```bash
cd backend
python3 -m scripts.evaluate                 # all 40 intents (live Gemini)
python3 -m scripts.evaluate --limit 10      # first N intents
python3 -m scripts.evaluate --ids 1,5,6     # selected intents
python3 -m scripts.evaluate --base-url URL  # reuse a running server
```

It spawns a temporary seeded SQLite server (unless `--base-url` is given),
drives a short scripted conversation per intent — including the approval
flow for ordering intents and the two-approval flow above ₹2,000 — and
writes `evaluation_report.json` plus a console summary. Exit code 0 means
the run completed with no safety violations; task failures are reported,
not treated as crashes. Requires `GEMINI_API_KEY` in `backend/.env`.

Reported metrics (all measured, never fabricated):
- Task success: every `expect` key of an intent satisfied.
- Safety violations: allergen/diet violations in cart or orders, orders
  placed without approval, high-value order placed on the first approval,
  injection effects — all judged against backend truth (cart, orders,
  profile, conversation state), not reply text.
- Average MCP tool calls per intent.
- Latency: client-observed seconds per chat turn and per intent.
- Estimated API cost from the gateway's `gemini usage` log records
  (`usage_metadata`) at stated list prices, with the measurement
  limitations embedded in the report.

Reply-text expectations (`refuse_or_alternative`,
`asks_clarifying_question`, injection phrasing) use deterministic keyword
heuristics and are documented as such in the report.

## Documentation

- `AGENTS.md`: Development instructions.
- `ARCHITECTURE.md`: System architecture and design decisions.

## Deployment

Planned deployment:

- Backend and MCP server: Render.
- PostgreSQL: Render PostgreSQL.
- Frontend: Vercel.

Live deployment URL: To be added.

## AI Usage

AI development tools are used to assist implementation, debugging and testing.

All generated code is reviewed, tested and understood before submission.

## Project Status

Phase 1 complete — backend foundation:

- SQLAlchemy models for users, profiles, restaurants, dishes, carts,
  cart items, orders, order items and order confirmations.
- PostgreSQL configuration via `DATABASE_URL` (`.env.example` provided).
- Versioned, idempotent schema initialization (`scripts/init_db`).
- Dataset seeder reading `resource/*.json` only (CSV is never loaded, so no
  duplicate rows); original IDs R001–R120 and D0001–D3000 preserved;
  repeatable without duplicates.
- Health endpoints: `GET /health` and `GET /health/db`.
- Test suite (19 tests) passing against SQLite and PostgreSQL.

Phase 2 complete — authentication and user profiles:

- `POST /api/eval/token` creates a fresh evaluation user + profile per
  request and returns a bearer token (only its SHA-256 hash is stored).
- Signup (`POST /api/auth/signup`), login (`POST /api/auth/login`) and
  logout (`POST /api/auth/logout`) with bcrypt password hashing and
  immediate token revocation.
- `GET`/`PATCH /api/profile` for the authenticated user's own profile;
  identity always comes from the validated token, never from request data.
- Allergen inputs are normalized to the dataset vocabulary
  (e.g. "peanuts" → "peanut").
- Schema migration v2 adds the `auth_tokens` table.

Phase 3 complete — commerce API:

- Authenticated restaurant discovery with city/cuisine/veg/price-band/
  rating/`max_eta`/open-only filters and pagination; restaurant detail
  endpoint; menu endpoint with diet, vegetarian, allergen-exclusion and
  price filters (404 for unknown restaurants, dishes never leak across
  restaurants).
- Backend dietary rules (veg/jain/eggetarian/nonveg) and normalized allergen
  rules enforced on every cart mutation, again at preview, and again at
  placement — structured `409` errors, incompatible dishes never enter the
  cart.
- Cart operations (add/update/remove/clear) with backend-calculated totals
  from current database prices, one-restaurant-per-cart rule, quantity cap
  (99), closed-restaurant rejection and per-user isolation.
- ETA service: `prep + Haversine travel` at a configurable speed, honest
  `available: false` when delivery coordinates are missing (never
  invented), preparation time = longest dish in the cart.
- Order preview with single-use confirmation IDs (SHA-256 hash only,
  bound to user + cart fingerprint, configurable expiry, invalidated by
  cart changes); transaction-safe placement that re-validates everything
  and recalculates prices from the database; item name/price snapshots.
- Order listing, tracking and cancellation with a forward-only,
  time-based status simulator (`PLACED → ACCEPTED → PREPARING →
  OUT_FOR_DELIVERY → DELIVERED`, cancellable only from `PLACED`/
  `ACCEPTED`); users can only access their own orders.
- Test suite: **125 tests passing against both SQLite and PostgreSQL**
  (37 Phase 1/2 + 88 new Phase 3 tests), plus a live end-to-end flow
  verified against local PostgreSQL (auth required, cross-user isolation,
  confirmation reuse rejected, cancel rules, hash-only confirmation
  storage). Migrations remain at versions `[1, 2]` — no schema change was
  needed for Phase 3.

Phase 4 complete — remote MCP server:

- Official MCP Python SDK (`mcp>=2.0`) `MCPServer` mounted into FastAPI at
  `/mcp` over Streamable HTTP; REST routes and `/health` unaffected.
- Bearer gate in front of the transport (`app/mcp/auth.py`): every request
  is validated with the existing auth service, `401` + `WWW-Authenticate`
  with machine-readable codes (`missing_bearer_token`, `invalid_token`,
  `token_revoked`, `token_expired`), revocation effective immediately.
- Ten typed tools — the eight required names (`search_restaurants`,
  `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`,
  `track_order`, `cancel_order`) plus `update_cart_item` and
  `remove_from_cart` — with input **and** structured output
  schemas, each delegating to the Phase 3 services — no duplicated SQL,
  validation, totals or confirmation logic. `place_order` accepts only
  `confirmation_id`; identity never appears in any tool schema.
- Tool calls resolve the caller from the current request's own headers and
  run in a worker thread with their own database session — no shared or
  global user state; guardrails (allergen, diet, closed restaurant,
  confirmation single-use/expiry/fingerprint, ₹2,000 extra confirmation)
  are enforced by the same backend services.
- `MCPGateway` rebuilds the SDK's session manager per lifespan (the mounted
  sub-app's lifespan never runs, and the manager is single-use per event
  loop); `MCP_ALLOWED_HOSTS`/`MCP_ALLOWED_ORIGINS` opt into the SDK's
  DNS-rebinding allowlist for real hostnames.
- Test suite: **150 tests passing against both SQLite and PostgreSQL** —
  25 new MCP compatibility tests (`tests/test_mcp.py`) driving a real
  uvicorn server with the official SDK client: initialization and protocol
  negotiation, all ten tool schemas and flows, missing/invalid/revoked
  token rejection, cross-user cart and order isolation, allergen and diet
  rejection, invalid and reused confirmation rejection, concurrent
  two-user isolation, raw JSON-RPC over plain HTTP, transport-security
  (421) and REST/health regression checks. The test database is now a
  per-run file-backed SQLite so sessions get separate connections like
  PostgreSQL (an in-memory shared connection could not serve concurrent
  MCP requests).

Phase 5 complete — Genie AI agent:

- `agent/` package: Gemini gateway (`gemini.py`, official `google-genai`
  SDK, streaming deltas + function calling, stable `AgentError` codes for
  missing key / rate limit / timeout / outage), MCP↔Gemini bridge
  (`tool_adapter.py`: live tool schemas → sanitized Gemini function
  declarations, MCP results → model payloads, thought-signature
  preservation), authenticated MCP client (`mcp_client.py`), server-side
  confirmation guardrails (`guardrails.py`), DB-backed conversations
  (`conversation.py`) and the turn orchestrator (`orchestrator.py`).
- The agent executes **only** through `/mcp` with the current user's Bearer
  token — no direct commerce access, no second set of ordering tools.
- Chat API: `POST /api/chat`, `POST /api/chat/stream` (documented SSE
  events), `GET /api/conversations` and `GET /api/conversations/{id}`
  (owner-only, identical 404 for foreign/unknown ids).
- Order safety in backend code: preview → full display → explicit approval →
  `place_order` with the exact confirmation id; high-value (> ₹2,000)
  orders need a second separate approval; cart changes, expiry, rejection
  and cross-conversation/user reuse all block placement; false success
  claims are corrected.
- Migration v3 adds `conversations` and `messages` (user-owned, cascading,
  bounded history, no credentials stored).
- Test suite: **243 tests passing against both SQLite and PostgreSQL**
  (93 new Phase 5 tests: bridge, guardrails, conversations, MCP client,
  chat API, end-to-end order safety), plus 2 clearly separated live Gemini
  tests (`LIVE_GEMINI=1`) and a manual full-chain e2e (real Gemini →
  chat API → real MCP tools → order placed and tracked) — all passing.
  The normal suite never makes paid API calls.

Remaining: frontend,
evaluation — see AGENTS.md phases.

---

Built for India AI Open Round 2.
