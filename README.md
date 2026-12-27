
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
- Eight commerce tools.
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

## Order Confirmation

The ordering workflow requires two separate operations:

1. `preview_order` generates an expiring confirmation ID.
2. `place_order` validates the confirmation ID before creating an order.

Orders cannot be placed without a valid confirmation.

## Local Development

### Backend

Python 3.11+ recommended.

Install dependencies from `backend/requirements.txt`.

Configure environment variables using `.env.example`.

### Frontend

React + Vite application.

Install frontend dependencies using the package manager and configuration provided in the frontend directory.

### Database

PostgreSQL is the primary database.

Configure `DATABASE_URL` before starting the backend.

## Environment Variables

| Variable | Description |
|---|---|
| DATABASE_URL | PostgreSQL connection string |
| GEMINI_API_KEY | Gemini API key |
| JWT_SECRET_KEY | Authentication signing secret |
| ACCESS_TOKEN_EXPIRE_MINUTES | Token expiration |
| FRONTEND_URL | Frontend origin |
| ENVIRONMENT | Application environment |

Never commit actual credentials or API keys.

## Evaluation

The evaluation script will use the supplied `resource/intents.json`.

At least 25 sample intents must be executed.

Reported metrics:
- Task success.
- Constraint violations.
- Average tool calls.
- Latency.
- Estimated API cost.

Only actual test results will be reported.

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

Initial project setup.

Implementation and feature status will be updated as development progresses.

---

Built for India AI Open Round 2.
