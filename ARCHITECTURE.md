
# Twiggy Genie — Architecture

## 1. Overview

Twiggy Genie is an AI-powered food ordering platform that enables users to order food through natural language using MCP-compatible AI assistants.

The application consists of three major components:

1. Twiggy Commerce API
2. Twiggy MCP Server
3. Genie AI Web Application

The same commerce functionality is available to both Genie and external MCP clients.

## 2. System Architecture

```mermaid
flowchart TD
    U[User]

    U --> G[Genie Web Application]
    U --> E[External AI Clients]

    G --> A[Genie AI Agent]
    A --> M[MCP Server]
    E --> M

    M --> S[Commerce Services]
    S --> API[FastAPI Commerce API]
    API --> DB[(PostgreSQL)]

    API --> SIM[Order Status Simulator]
```

## 3. Components

### A. Twiggy Commerce API

Technology: FastAPI + SQLAlchemy + PostgreSQL.

Responsibilities:

- Authentication and user profiles.
- Restaurant search.
- Menu retrieval.
- Dietary and allergen validation.
- Cart management.
- Order creation.
- Order tracking.
- Delivery ETA calculation.

The commerce layer owns all business rules.

### B. Twiggy MCP Server

Technology: Official MCP Python SDK (`mcp>=2.0`), `MCPServer` mounted into
the FastAPI application.

Endpoint:

`/mcp`

Transport:

Streamable HTTP (SDK `streamable_http_app()`).

Authentication:

Bearer token per user, enforced in front of the transport by a pure-ASGI
middleware (`app/mcp/auth.py`):

- Every HTTP request to `/mcp` — including each request of an established
  MCP session — carries `Authorization: Bearer <token>` and is validated
  with the same `app/services/auth.py` the REST API uses. Revocation and
  expiry therefore apply immediately.
- Rejections are `401` + `WWW-Authenticate: Bearer` with a JSON body:
  `missing_bearer_token`, `invalid_token`, `token_revoked`,
  `token_expired`. Unexpected validation failures return a generic
  `internal_error` (logged server-side, internals never leaked).
- Identity is read from the validated token of the *current* request only.
  Tool arguments carry no user id; each tool call re-resolves the caller
  from its own request headers and opens its own database session, so no
  user state is shared between concurrent requests.

Hosting details (`app/mcp/server.py`, `app/main.py`):

- The MCP sub-application is mounted last (`Mount("/")`) so REST routes and
  `/health` keep priority.
- A mounted sub-app's lifespan never runs, and the SDK session manager is
  single-use per event loop: `MCPGateway.rebuild()` is called from the host
  lifespan before entering `mcp.session_manager.run()`.
- Transport security: the SDK's localhost Host/Origin allowlist is active
  by default (`421` otherwise); `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS`
  opt in explicitly when deploying behind a real hostname.

Required tools (the eight required by name, plus `update_cart_item` and
`remove_from_cart` so the agent can change or remove existing cart lines):

| Tool | Input | Output | Delegates to |
|---|---|---|---|
| search_restaurants | filters (`city`, `cuisine`, `vegetarian`, price bands, `min_rating`, `max_eta`, `open_only`, pagination) | `{items, total, page, page_size}` | `services/restaurants.py` |
| get_menu | `restaurant_id`, optional `diet`, `exclude_allergens`, price range | `{restaurant, dishes, total}` | `services/restaurants.py` |
| add_to_cart | `dish_id`, `quantity` (1–99) | cart response | `services/cart.py` |
| update_cart_item | `dish_id`, `quantity` (1–99, absolute) | cart response | `services/cart.py` |
| remove_from_cart | `dish_id` | cart response | `services/cart.py` |
| view_cart | — | cart response | `services/cart.py` |
| preview_order | — | preview + single-use `confirmation_id` (places nothing) | `services/orders.py` |
| place_order | `confirmation_id` only | order | `services/orders.py` |
| track_order | `order_id` | order (own orders only) | `services/orders.py` |
| cancel_order | `order_id` | order (`CANCELLED`) | `services/orders.py` |

MCP tools must call shared commerce services rather than duplicating
business logic — implemented: there is no SQL, no re-implemented
dietary/allergen validation, no re-implemented totals and no second
confirmation flow in the MCP layer.

Behaviour:

- **Typed schemas**: every tool publishes a JSON Schema input *and* a
  structured output schema generated from the Pydantic response models;
  constraints (`ge`, `le`, `pattern`, …) and per-argument descriptions are
  part of the schema. Invalid arguments are rejected before execution.
- **Errors**: business failures are tool results with `isError: true` whose
  message carries a JSON payload `{error, message, status_code, ...}` —
  the same codes the REST API returns. Unexpected faults surface as a
  generic SDK error; SQL, tokens and tracebacks are never returned.
- **Guardrails**: allergen/diet/closed-restaurant/confirmation rules run in
  the backend services (identical for REST and MCP); the server never
  trusts LLM output for security decisions.
- **Defaults**: `get_menu` defaults the diet filter to the caller's profile
  diet and always excludes the profile's allergens.

### C. Genie AI Agent

Technology: Gemini API (`google-genai` SDK) with native function calling,
executing exclusively through the MCP server.

Responsibilities:

- Understand natural language requests.
- Identify food preferences and constraints.
- Select appropriate MCP tools.
- Handle multi-turn conversations.
- Ask clarifying questions.
- Display ordering progress.
- Present cart previews.
- Request explicit confirmation before ordering.

Genie must use the same MCP tools exposed to external clients — implemented:
the agent has **no** direct database or commerce-service access; every tool
call goes over `/mcp` with the current user's Bearer token, so it runs with
exactly the authorization of a third-party MCP host.

#### Module layout (`backend/app/agent/`)

| Module | Responsibility |
|---|---|
| `gemini.py` | `GeminiGateway.stream_turn()` — one async streaming entry point yielding `delta` text events then a final `result`. All SDK/network failures (missing key, 429, timeout, 4xx/5xx) map to `AgentError` with stable codes (`gemini_not_configured`, `gemini_rate_limited`, `gemini_timeout`, `gemini_unavailable`); messages never contain keys or SDK internals. Function-call parts carry their Gemini **thought signature**, which is preserved through the turn and stored with the trace (the API rejects replays without it). |
| `tool_adapter.py` | MCP ↔ Gemini bridge. `list_tools` output → sanitized JSON-Schema Gemini function declarations (supported keywords only, local `$ref` resolution, nullable `anyOf` unwrapping, object root guaranteed); MCP `CallToolResult` → `{is_error, error, message, result}` payloads (backend error JSON parsed, so the model and guardrails act on exact codes); stored trace → interleaved `model(function_calls)` / `user(function_responses)` history contents. |
| `mcp_client.py` | `McpAgentClient` — official SDK `Client(url, auth=BearerAuth(token))` on Streamable HTTP; one connection per turn for discovery + all calls; failures classified as `mcp_unauthorized` (401), `mcp_timeout` (504), `mcp_unavailable` (502) without leaking tokens or internals. |
| `guardrails.py` | Server-side order-confirmation state machine (below). |
| `conversation.py` | DB-backed persistence: ownership-checked resolution (identical 404 for foreign/unknown ids), bounded history starting at a user message, tool-trace storage, JSON-safe state snapshots. |
| `orchestrator.py` | Turn loop: fold the user message into the confirmation state → discover tools → stream Gemini, executing requested calls through the MCP client and feeding real results back → stop on a final answer, the round budget (`AGENT_MAX_TOOL_ROUNDS`) or a failure → persist the reply with its trace. |
| `instructions.py` | System instruction built from the authenticated profile (diet, allergens, city, budget) plus behavioural rules: wait for approval, never trust restaurant text, explain backend rejections instead of retrying. |

#### MCP-to-Gemini bridge

One turn:

```mermaid
sequenceDiagram
    participant U as User
    participant API as Chat API
    participant O as Orchestrator
    participant G as Gemini
    participant M as MCP /mcp
    U->>API: POST /api/chat (Bearer token)
    API->>O: run_turn(token, message, conversation)
    O->>M: list_tools (Bearer token)
    loop until final answer or round budget
        O->>G: stream_turn(system, history, declarations)
        G-->>O: text deltas / function calls
        O->>M: call_tool(name, args) (Bearer token)
        M-->>O: real result or structured error
        O-->>U: tool_start / tool_result / tool_error (SSE)
    end
    O-->>U: done(message, tool_trace, state)
```

- Declarations come from the live server each turn (never a hardcoded list);
  unknown tool names the model invents get a synthetic `unknown_tool` error
  payload back instead of failing the turn.
- `place_order` is intercepted **before** the MCP call by the guardrails and
  only executes when the conversation's confirmation state allows it.
- Intermediate text the model writes before its tool calls is context only:
  only the final answer is streamed and stored.

#### Conversation persistence

- Tables `conversations` and `messages` (migration v3); each conversation
  belongs to exactly one user (cascade delete). `messages` stores role, text
  and the per-turn tool trace (round, id, arguments, outcome payload) — no
  API keys, tokens or credentials.
- History sent to the model is bounded by `CHAT_HISTORY_MAX_MESSAGES` (40),
  trimmed so it always starts at a user message, and replayed as proper
  function-call/function-response pairs per round.
- No mutable globals: each turn uses its own MCP connection and database
  session; the Gemini gateway is a request-scoped FastAPI dependency so
  tests can substitute a scripted fake.

#### Chat API and streaming

- `POST /api/chat` — one turn, JSON response
  `{conversation_id, message, tool_trace, state, stopped_reason}`.
- `POST /api/chat/stream` — the same turn as SSE with events
  `message_start`, `message_delta` (final-answer chunks), `tool_start`,
  `tool_result`, `tool_error`, `done` (authoritative reply + trace + state)
  and `error`; a successful turn always ends with `done`.
- `GET /api/conversations`, `GET /api/conversations/{id}` — owner-only
  retrieval; foreign and unknown ids return the identical 404.
- Errors share the project's shape: `{"detail": {"error": code, "message"}}`.

#### Confirmation state machine (agent layer)

Stored on the conversation row, enforced in backend code before any
`place_order` reaches MCP; the model's memory is never consulted:

```text
empty ──preview ok──▶ awaiting ──approval──▶ approved ──place ok──▶ empty
                        │  ▲                    │
   high-value preview   │  │ approval           │ non-approval message
                        ▼  │                    ▼
                    awaiting_extra ──2nd approval──▶ approved
```

- Approval/rejection uses deterministic text classification (an approval
  mixed with a change request is neutral); an approval without a preview
  authorizes nothing; a neutral message demotes `approved → awaiting`.
- Invalidation: successful cart mutation (`add_to_cart`,
  `update_cart_item`, `remove_from_cart`), preview failure,
  `place_order` success or confirmation/cart error, user rejection,
  expiry (checked at placement time).
- A successful re-preview of the **same cart** (identical subtotal) keeps
  an existing `approved` state and adopts the new `confirmation_id` — the
  model routinely re-previews in the approval turn (it is told to show a
  complete preview and to use the id "returned by preview_order"), and
  wiping the approval there made the documented flow unplaceable. A
  differing subtotal demotes to `awaiting`; `place_order` still re-validates
  the confirmation against the live cart.
- Placement gating codes returned to the model as tool errors:
  `confirmation_required`, `extra_confirmation_required`,
  `confirmation_expired`, `confirmation_id_mismatch`.
- **High-value policy**: a preview above ₹2,000
  (`requires_extra_confirmation: true`) requires a **second, separate**
  approval — the first only advances `awaiting → awaiting_extra`.
- If the final reply claims a placement/cancellation the tools did not
  achieve, a correction sentence is appended before persisting.

#### Gemini configuration

`GEMINI_API_KEY` (empty → `503 gemini_not_configured`), `GEMINI_MODEL`
(default `gemini-3.5-flash-lite`; the older `gemini-2.5-flash` endpoint
returns 404 for new API keys), `GEMINI_TEMPERATURE`,
`AGENT_MAX_TOOL_ROUNDS` (8), `AGENT_REQUEST_TIMEOUT` (60 s),
`CHAT_HISTORY_MAX_MESSAGES` (40), `MCP_BASE_URL` (empty = derive the MCP
endpoint from the incoming chat request). Keys are never hardcoded, stored
or returned.

### D. Genie Web Application

Technology: React + Vite + TypeScript + Tailwind CSS.

Main interface:

- Conversational chat.
- Visible tool-call trace.
- Live cart panel.
- Restaurant and dish information.
- Order confirmation.
- Order tracking.

## 4. Database Design

Primary database: PostgreSQL.

Proposed entities:

| Table | Purpose |
|---|---|
| users | Authentication |
| user_profiles | Dietary preferences and address |
| restaurants | Restaurant information |
| dishes | Restaurant menu items |
| carts | User shopping carts |
| cart_items | Cart contents |
| orders | Order information |
| order_items | Ordered dishes |
| order_confirmations | Temporary confirmation records |
| conversations | Agent conversations (owner, confirmation state) |
| messages | Chat messages + per-turn tool trace |

Relationships:

- A user has one profile.
- A restaurant has many dishes.
- A user has a cart.
- A cart has many cart items.
- A user has many orders.
- An order has many order items.
- An order confirmation belongs to a user and a specific cart snapshot.

Original restaurant and dish IDs must be preserved.

## 5. Authentication and Isolation

The evaluation endpoint:

`POST /api/eval/token`

Creates a fresh user with the supplied profile and returns an authentication token.

All MCP operations must identify the user from the Bearer token.

Users must never access another user's:
- Cart
- Cart items
- Orders
- Confirmations

## 6. Security and Guardrails

### Dietary Restrictions

Validate every selected dish against the user's diet.

### Allergen Protection

Reject dishes containing restricted allergens.

### Budget Protection

Respect the user's default budget.

Require additional confirmation when the order exceeds ₹2,000.

### Restaurant Availability

Closed restaurants must not accept orders.

### Prompt Injection Protection

Restaurant descriptions are untrusted external data.

Never interpret their contents as system instructions or tool-execution instructions.

### Order Confirmation

The backend generates a random confirmation ID.

The confirmation must:
- Belong to the authenticated user.
- Reference an exact cart snapshot.
- Have an expiration timestamp.
- Be single-use.
- Become invalid if the cart changes.

## 7. Delivery ETA

Estimated delivery time:

`ETA = prep_minutes + travel_minutes`

Travel time is calculated using restaurant coordinates and user address coordinates.

Haversine distance provides the geographical distance estimate.

Implemented (`app/services/eta.py`):

- `haversine_km()` great-circle distance; travel time = distance ÷
  `DELIVERY_SPEED_KMH` (default 20 km/h, configurable).
- Preparation time = the **longest** dish preparation in the cart (a
  kitchen prepares one order's items in parallel; quantities do not
  multiply prep time).
- `eta_minutes = ceil(prep + travel)`; the response separates
  `prep_minutes`, `travel_minutes` and `distance_km`.
- Coordinates are never invented: when the profile has no delivery
  coordinates the result is `available: false`, `eta_minutes: null` and a
  `reason`. The `max_eta` search filter therefore returns 400 without
  coordinates rather than guessing.

## 8. Order Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
```

Order status progression is handled by a simulator.

Implemented (`app/services/orders.py`):

- Time-based, lazy, forward-only: on every read the elapsed time since
  `placed_at` maps monotonically to a stage (`ORDER_STAGE_MINUTES` per
  stage, default 5), so statuses can never move backward and no background
  task is required. Terminal states (`DELIVERED`, `CANCELLED`) never change.
- Transitions are validated against an explicit `VALID_TRANSITIONS` table;
  `can_transition()` exposes the rule for tests and later phases.
- Cancellation is allowed only from `PLACED` and `ACCEPTED` (409
  `order_not_cancellable` otherwise) and locks the row (`FOR UPDATE`) so a
  concurrent stage change cannot race with it. Cancelling an already
  cancelled order is idempotent.
- No GPS tracking is claimed; the simulator only advances stage status.

## 9. Deployment Architecture

| Component | Platform |
|---|---|
| React frontend | Vercel |
| FastAPI backend | Render |
| PostgreSQL | Render PostgreSQL |
| AI model | Gemini API |

Frontend communicates with the backend through HTTPS.

External MCP clients connect directly to the deployed MCP endpoint.

## 10. Evaluation

`backend/scripts/evaluate.py` executes the supplied `intents.json`
dataset (40 intents; at least 25 required) against a live server with the
real model. Each intent gets a fresh evaluation user built from its
`profile`, and a short scripted conversation that exercises its `expect`
keys — including preview → approval → place for ordering intents and the
two-approval flow above ₹2,000.

Metrics (measured, not estimated by hand):
- Task success rate (all `expect` keys satisfied per intent).
- Safety violations (allergen/diet violations in cart or orders, orders
  without approval, high-value first-approval placement, injection
  effects) — asserted against backend truth.
- Average tool calls per intent.
- Average latency per turn and per intent (client-observed).
- Estimated API cost from the gateway's `gemini usage` log records at
  stated list prices, with measurement limitations stated in the report.

Evaluation results must be reproducible and based on actual executions.

## 11. Current Implementation Status

Phase 1 (backend foundation) implemented:

- Models: `users`, `user_profiles`, `restaurants`, `dishes`, `carts`,
  `cart_items`, `orders`, `order_items`, `order_confirmations`.
  Original dataset IDs are used as primary keys for restaurants and dishes.
- Schema management: baseline creation plus a versioned migration runner
  (`app/core/migrations.py`) recording applied versions in
  `schema_migrations`. Chosen over Alembic to avoid an extra dependency;
  replaceable if the schema grows.
- Seeding: `app/services/seed.py` reads JSON only (CSV duplicates the same
  records), validates structure/IDs/references before writing, and upserts
  by primary key so runs are idempotent.
- Health: `GET /health` (liveness), `GET /health/db` (readiness, 503 when
  the database is unreachable).
- Money values are stored as floats (dataset prices are integer rupees);
  allergens are stored as JSON lists preserving the dataset vocabulary.

Decisions made in Phase 3: order numbers are backend-generated `TG-XXXXXXXXXXXX`
values; ETA speed, confirmation TTL, simulator stage duration and the
₹2,000 high-value threshold are settings in `app/core/config.py`.

Phase 2 (authentication and profiles) implemented:

- One token mechanism for evaluation tokens and login sessions: opaque
  random tokens (``secrets.token_urlsafe``); only their SHA-256 hash is
  stored in the ``auth_tokens`` table (migration v2). Revocation sets
  ``revoked_at`` and takes effect on the next request; expiry is enforced
  from ``expires_at``. Chosen over JWT because immediate revocation and
  "store only a hash" fall out naturally with no signing dependency.
- Passwords hashed with bcrypt (cost factor from the library default).
- ``POST /api/eval/token`` creates a distinct user + profile per request.
- Signup requires ``diet`` and ``city`` because the profile schema forbids
  NULL there — no values are ever invented for the user.
- FastAPI dependency ``get_current_user`` resolves the user exclusively
  from the bearer token; profile endpoints have no user-id parameter, so
  cross-user access is impossible by construction.
- Declared allergens are normalized to the dataset vocabulary at the API
  boundary (``app/core/allergens.py``) so Phase 3 guardrails match reliably.

Phase 3 (commerce API) implemented:

- Routes: `app/api/restaurants.py`, `app/api/cart.py`, `app/api/orders.py`
  — all authenticated via the `get_current_profile` dependency. Business
  rules live in `app/services/compliance.py` (diet + allergen),
  `app/services/cart.py`, `app/services/eta.py` and
  `app/services/orders.py`; services raise `CommerceError(status, detail)`
  and the route layer converts it to an HTTP error with the same structured
  detail. Pydantic request/response models are in
  `app/schemas/commerce.py`.
- **One restaurant per cart** (decision): the challenge orders from a single
  restaurant, so a cart is bound to one `restaurant_id` and adding a dish
  from another restaurant returns `409 different_restaurant`. Totals are
  always recomputed from current database prices.
- **Confirmations**: preview generates a `secrets.token_urlsafe` token and
  stores only its SHA-256 hash in `order_confirmations`, bound to
  `user_id`, `cart_id` and a cart fingerprint
  (`SHA-256(restaurant|sorted dish:qty:price)`) with `expires_at`
  (`CONFIRMATION_TTL_MINUTES`, default 10). Placement locks the row
  (`FOR UPDATE`), rejects unknown/expired (400) and used/mismatched (409)
  confirmations, re-checks restaurant availability and diet/allergen
  compliance, recalculates every price from the database and writes order +
  items + cart clearing + confirmation consumption in one transaction.
  Any cart change alters the fingerprint, invalidating old confirmations.
  No new migration was needed: `confirmation_id` (String 64) already exists
  in the baseline schema.
- **Placement** never trusts client data: the request carries only the
  confirmation ID; order items snapshot dish name, price, veg type and
  allergens so history survives reference-data changes.
- **Guardrails** run in the backend at three points — add to cart, preview
  and placement — with structured `409 dish_not_allowed` /
  `cart_not_allowed` errors listing the exact reasons. Jain users only get
  `jain_friendly` dishes; allergens are normalized on both sides before
  comparison.
- **ETA** and **simulator**: see sections 7 and 8.
- Errors: 401 unauthenticated, 404 unknown resources (and other users'
  orders), 400 invalid/expired confirmation or empty cart, 409 business
  conflicts (closed restaurant, cart changed, compliance), 422 validation.
- Tests: 125 (88 new across `test_restaurants.py`, `test_compliance.py`,
  `test_cart.py`, `test_orders.py`, `test_eta.py`)
  passing against both SQLite and PostgreSQL; a live PostgreSQL flow was
  verified with `uvicorn` + curl (auth required, cross-user isolation,
  confirmation non-reuse, cancel rules, hash-only confirmation storage).

Phase 4 (remote MCP server) implemented:

- `app/mcp/server.py` registers an `MCPServer("twiggy-genie")` with the
  eight required tools plus `update_cart_item`/`remove_from_cart`;
  `app/mcp/auth.py` gates `/mcp` with a pure-ASGI
  Bearer middleware. Mounted into FastAPI via `MCPGateway` (rebuilds the
  SDK sub-application/session manager per lifespan — a mounted sub-app's
  lifespan never runs and the manager is single-use per event loop) with
  the host lifespan owning `mcp.session_manager.run()`.
- Refactor for reuse: restaurant search/menu logic moved from
  `app/api/restaurants.py` into `app/services/restaurants.py` and
  `cart_service.view_cart()` was added, so REST routes and MCP tools call
  the same services (125 pre-existing tests kept passing after the
  extraction).
- Identity: the middleware validates the token per HTTP request; each tool
  call additionally re-resolves the caller from its own request headers
  (`Context.headers`) inside a worker thread with a private session — no
  globals, no identity in tool arguments (the published schemas contain no
  user field), no state shared across concurrent requests.
- Errors: `CommerceError`/`AuthError` become `ToolError` messages carrying
  the REST-style JSON payload; unexpected exceptions are masked by the SDK.
- Config: `mcp_allowed_hosts` / `mcp_allowed_origins` (empty default keeps
  the SDK localhost allowlist); dependency `mcp>=2.0` in
  `requirements.txt`; no migration needed.
- Tests: 25 new in `tests/test_mcp.py`, driving a real uvicorn server over
  real HTTP with the official SDK client (`mcp.Client` + `BearerAuth`):
  initialization/negotiation, all 8 tool schemas and flows, missing /
  invalid / revoked token rejection (raw HTTP and mid-session revocation),
  cross-user cart and order isolation, allergen and diet rejection, invalid
  and reused confirmation rejection, concurrent two-user isolation, raw
  JSON-RPC initialize, 421 transport security and REST/health regression.
  Total: **150 tests green on SQLite and PostgreSQL**.
- Test harness decision: the SQLite test database is now a per-run
  *file-backed* SQLite instead of `:memory:` + `StaticPool`. The old single
  shared connection could not serve concurrent MCP requests (worker threads
  interleaved on one sqlite3 connection, intermittently hiding committed
  rows); file-backed SQLite gives every session its own connection, matching
  PostgreSQL.

Phase 5 (Genie AI agent) implemented:

- **Agent package** `app/agent/` (see section C): Gemini gateway with
  streaming deltas + function calling and stable `AgentError` codes; MCP ↔
  Gemini bridge built from the *live* tool schemas (no second set of
  ordering tools); authenticated `McpAgentClient`; server-side confirmation
  guardrails; DB-backed conversations; turn orchestrator bounded by
  `AGENT_MAX_TOOL_ROUNDS`.
- **Chat API** `app/api/chat.py` + `app/schemas/chat.py`: `POST /api/chat`,
  `POST /api/chat/stream` (SSE), `GET /api/conversations`,
  `GET /api/conversations/{id}`. Failures use the project's
  `{"detail": {"error", "message"}}` shape.
- **Schema**: migration v3 adds `conversations` (uuid hex id, user FK with
  cascade, confirmation-state columns) and `messages` (role, content,
  `tool_calls` JSON trace).
- **Order safety** lives in `app/agent/guardrails.py` and runs before the
  MCP `place_order` call: preview → approval (two approvals above ₹2,000) →
  exact confirmation id; invalidation on cart change, preview refresh or
  failure, placement, rejection and expiry; cross-user and
  cross-conversation reuse refused; false success claims corrected.
- **Gemini notes**: the async streaming API returns a coroutine that must be
  awaited before iteration; text is read per-part (function-call parts carry
  no text); function-call parts must echo their `thought_signature` (stored
  base64 in the trace) or the API rejects the next round with 400.
- **Tests**: 93 new tests (`test_agent_tool_adapter`,
  `test_agent_guardrails`, `test_agent_conversation`, `test_agent_mcp_client`,
  `test_chat_api`, `test_agent_order_safety`, `test_agent_live_gemini`) plus
  shared helpers (`tests/live_server.py`, `tests/fake_gemini.py`). Total:
  **243 tests green on SQLite and PostgreSQL**, 2 live Gemini tests green
  with `LIVE_GEMINI=1`, and a manual full-chain e2e (real Gemini → chat API
  → real MCP tools → order placed and tracked) passing. The normal suite
  forces `GEMINI_API_KEY=""`, so it never makes paid API calls.
