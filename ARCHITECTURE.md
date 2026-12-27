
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

Technology: Official MCP Python SDK.

Endpoint:

`/mcp`

Transport:

Streamable HTTP.

Authentication:

Bearer token per user.

Required tools:

| Tool | Responsibility |
|---|---|
| search_restaurants | Search restaurants using filters |
| get_menu | Retrieve restaurant menu |
| add_to_cart | Add validated dishes |
| view_cart | Retrieve authenticated user's cart |
| preview_order | Generate order preview and confirmation ID |
| place_order | Place confirmed order |
| track_order | Retrieve order status |
| cancel_order | Cancel eligible orders |

MCP tools must call shared commerce services rather than duplicating business logic.

### C. Genie AI Agent

Technology: Gemini API with tool calling.

Responsibilities:

- Understand natural language requests.
- Identify food preferences and constraints.
- Select appropriate MCP tools.
- Handle multi-turn conversations.
- Ask clarifying questions.
- Display ordering progress.
- Present cart previews.
- Request explicit confirmation before ordering.

Genie must use the same MCP tools exposed to external clients.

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

Use the supplied `intents.json` dataset.

Evaluate at least 25 intents.

Metrics:
- Task success rate.
- Constraint violations.
- Average tool calls.
- Average latency.
- Estimated API cost.

Evaluation results must be reproducible and based on actual executions.

## 11. Current Implementation Status

Initial architecture proposal.

Implementation decisions, schema details and deployment configuration will be updated as development progresses.
