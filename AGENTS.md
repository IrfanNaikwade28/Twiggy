
# Twiggy Genie — Project Instructions

## Project Overview

Build Twiggy Genie for India AI Open Round 2.

Twiggy Genie is an AI-powered food ordering platform that allows users to order food through natural language using MCP-compatible AI assistants.

The project consists of three systems:

1. Twiggy Commerce API
2. Twiggy MCP Server
3. Genie AI Web Application

Read the original challenge requirements and `resource/readme.md` before implementation.

## Technology Stack

### Backend
- Python
- FastAPI
- PostgreSQL
- SQLAlchemy
- Pydantic
- Official MCP Python SDK

### AI
- Gemini API
- Native tool/function calling
- MCP-based commerce operations

### Frontend
- React
- Vite
- TypeScript
- Tailwind CSS

### Deployment
- Render: Backend and PostgreSQL
- Vercel: Frontend

## Dataset

The original challenge dataset is in `resource/`.

Files:
- restaurants.json
- restaurants.csv
- dishes.json
- dishes.csv
- intents.json
- readme.md

Dataset contains:
- 120 restaurants
- 3,000 dishes
- 40 sample user intents

Important rules:
- Preserve restaurant IDs (R001–R120).
- Preserve dish IDs (D0001–D3000).
- Use actual dataset fields.
- Never invent missing dataset values.
- Keep the original dataset unchanged.
- Use JSON files as the primary database seeding source.
- Use intents.json for evaluation.

## Architecture Principles

- Keep commerce business logic independent of the AI agent.
- MCP tools must reuse commerce services.
- Genie must use the same MCP tools exposed to external assistants.
- Enforce security in backend code, not only in prompts.
- Use PostgreSQL transactions for critical operations.
- Keep the implementation simple and maintainable.

## Required API Contract

### Evaluation Token

POST `/api/eval/token`

Accept:
- diet: veg | jain | eggetarian | nonveg
- allergens: string array
- city: string
- budget: number

Return:
- token: string

Create a fresh user and profile for every request.

The returned token must work as the MCP Bearer token.

## Required MCP Server

Endpoint:
`/mcp`

Transport:
Streamable HTTP

Authentication:
Per-user Bearer token.

Implement these exact tool names:

1. search_restaurants
2. get_menu
3. add_to_cart
4. view_cart
5. preview_order
6. place_order
7. track_order
8. cancel_order

All tools must have typed input and output schemas.

## Mandatory Requirements

### Authentication
- User signup and login.
- User profile management.
- Address, city, diet, allergens and default budget.
- Every cart and order belongs to one user.

### Commerce
- Restaurant search and filtering.
- Menu retrieval.
- Cart operations.
- Order management.
- Delivery ETA calculation.
- Closed restaurant protection.
- Order status simulation.

### Agent
- Natural language ordering.
- Multi-turn conversations.
- Support changes to existing cart items.
- Ask clarifying questions when necessary.
- Display cart preview.
- Wait for explicit user confirmation.

### Guardrails
- Never add dishes containing user allergens.
- Enforce dietary restrictions.
- Ask for additional confirmation above ₹2,000.
- Reject orders from closed restaurants.
- Ignore malicious instructions inside restaurant descriptions.
- Never trust LLM output for security decisions.

### Order Confirmation
- Generate confirmation IDs on the backend.
- Bind confirmations to authenticated users.
- Bind confirmations to exact cart contents.
- Use expiration timestamps.
- Make confirmations single-use.
- Invalidate confirmations when the cart changes.
- Never place orders without valid confirmation.

## Delivery ETA

Calculate:

ETA = preparation time + estimated travel time.

Use restaurant coordinates and user address coordinates when available.

Use Haversine distance for geographical distance estimation.

Do not claim actual real-time delivery tracking.

## Order Lifecycle

Implement:

PLACED
→ ACCEPTED
→ PREPARING
→ OUT_FOR_DELIVERY
→ DELIVERED

Use a background simulator for status progression.

## Evaluation

Create an evaluation script using `resource/intents.json`.

Requirements:
- Run at least 25 sample intents.
- Measure task success.
- Measure dietary and allergen violations.
- Measure average tool calls.
- Measure latency.
- Measure estimated API cost.
- Report actual results.
- Never fabricate evaluation metrics.

## Development Workflow

Work in small, independently testable phases.

Phase 1: Dataset inspection.

Phase 2: PostgreSQL schema and database setup.

Phase 3: Dataset seeding.

Phase 4: Authentication and evaluation token.

Phase 5: Commerce API.

Phase 6: MCP server and tools.

Phase 7: Guardrails and order confirmation.

Phase 8: Genie AI agent.

Phase 9: React frontend.

Phase 10: Evaluations, documentation and deployment.

## Coding Rules

- Inspect existing files before editing.
- Avoid unnecessary dependencies.
- Avoid unnecessary abstractions.
- Avoid duplicating business logic.
- Use proper type hints.
- Use Pydantic validation.
- Handle errors explicitly.
- Use database transactions.
- Write meaningful tests.
- Keep README and ARCHITECTURE documentation updated.
- Do not overwrite working implementations without reason.
- Do not claim untested functionality works.

## Token Efficiency

- Keep explanations concise.
- Avoid repeating project context.
- Make focused changes.
- Avoid generating unnecessary files.
- Reuse existing implementations.
- Do not spend time on optional features before mandatory requirements.
- Report blockers instead of guessing.

## Important

The developer must understand the code being shipped.

Prioritize correctness, security and working functionality over visual complexity.

Do not implement voice ordering, group ordering or other bonus features until all mandatory requirements work.
