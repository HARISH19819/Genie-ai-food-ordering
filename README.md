# Genie — AI-Powered Food Ordering Platform

Genie is an AI-powered food ordering platform built for the **India AI Open 2026** hackathon by AccioJob. It pairs a **Next.js** storefront, a **FastAPI + PostgreSQL** authoritative commerce backend, and an authenticated **MCP Streamable HTTP** server, with **Gemini API** agent orchestration added in a subsequent phase.

> **Current status:** **Phase 4 — Next.js Frontend** (completed). Production deployment (Vercel + Render + Neon) and final evaluation harness follow next.

## Technology Stack

- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui *(scaffolded in later phase)*
- **Backend:** Python 3.12+, FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2.x, Alembic
- **Database:** PostgreSQL (Neon PostgreSQL for production)
- **AI & MCP:** Official MCP Python SDK (Streamable HTTP at `/mcp`), Gemini API *(Phase 2/3)*
- **Deployment:** Vercel (frontend), Render (commerce backend + MCP server)
- **Testing:** Pytest, HTTPX

## Project Structure

```text
genie-ai-food-ordering/
├── frontend/                  # Next.js App Router storefront (later phase)
├── backend/
│   ├── app/
│   │   ├── api/               # FastAPI routers (Phase 2)
│   │   ├── core/              # Settings, domain constants, DB engine/base
│   │   ├── models/            # SQLAlchemy 2.x ORM models (10 normalized tables)
│   │   ├── schemas/           # Pydantic v2 API request/response contracts
│   │   ├── services/          # Business services (Phase 2)
│   │   ├── repositories/      # Data-access layer (Phase 2)
│   │   ├── commerce/          # Commerce domain rules (Phase 2)
│   │   ├── mcp/               # Streamable HTTP MCP server (Phase 2)
│   │   ├── agent/             # Gemini AI agent (Phase 3)
│   │   └── main.py            # FastAPI foundation app (/health)
│   ├── alembic/               # Alembic migration environment & templates
│   ├── scripts/
│   │   └── inspect_datasets.py  # Dataset inspection & parity validator
│   ├── tests/                 # Automated Phase 1 validation tests
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── requirements.txt
├── data/
│   └── seed/                  # Unmodified canonical dataset files (JSON, CSV, intents)
├── evals/
│   ├── scenarios/             # Eval scenario definitions (Phase 4)
│   └── reports/               # Generated eval run outputs
├── docs/
│   └── dataset-inspection-report.md
├── ARCHITECTURE.md            # System architecture, ER & sequence design
├── .env.example               # Placeholder environment variables template
└── .gitignore
```

## Dataset Setup

The five original seed files are placed unmodified in `data/seed/` (with identical SHA-256 hashes to the root originals, and the original dataset README preserved at `data/seed/README.md`):

- `data/seed/restaurants.json` / `restaurants.csv` — 120 restaurants (`R001`–`R120`) across 6 cities
- `data/seed/dishes.json` / `dishes.csv` — 3,000 dishes (`D0001`–`D3000`), 25 per restaurant
- `data/seed/intents.json` — 40 evaluation intents

`restaurants.json` and `dishes.json` are the canonical seeding sources for Phase 2 to prevent duplicate rows. See [`docs/dataset-inspection-report.md`](docs/dataset-inspection-report.md) for full validation findings, including `spice_level = 0` records and prompt-injection payloads in 8 restaurant descriptions.

Re-run dataset verification anytime:

```powershell
py -3.12 backend/scripts/inspect_datasets.py
```

## Neon PostgreSQL & Environment Configuration

Copy `.env.example` to `.env` at the repository root and fill in your real values (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

Required values in `.env`:

```env
DATABASE_URL=postgresql+psycopg://<USER>:<PASSWORD>@<NEON_HOST>:5432/<DB_NAME>?sslmode=require
JWT_SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_urlsafe(64))">
CORS_ORIGINS=http://localhost:3000
```

> Plain `postgresql://...` URLs from Neon are automatically normalized to `postgresql+psycopg://...` (psycopg v3) with TLS (`sslmode=require`) and `pool_pre_ping=True`.

## Local Setup, Migrations & Seeding (Phase 2A)

```powershell
# 1. Create and activate Python 3.12 virtual environment
py -3.12 -m venv backend/.venv
backend\.venv\Scripts\Activate.ps1

# 2. Install backend dependencies
pip install -r backend/requirements.txt

# 3. Apply Alembic migrations to Neon PostgreSQL
cd backend
python -m alembic upgrade head

# 4. Seed canonical JSON datasets (idempotent; NEVER seeds CSV alongside JSON)
python -m scripts.seed_database

# 5. Run automated tests (includes Neon integration check)
pytest

# 6. Start FastAPI backend
uvicorn app.main:app --reload --port 8000
```

## Authentication & Evaluation Endpoints (Phase 2A)

### Health checks
- `GET /health` — liveness check (`{"status": "ok", "environment": "..."}`)
- `GET /health/db` — database readiness check (`SELECT 1`, never exposes credentials)

### `POST /api/auth/signup` (`201 Created`)

```json
{
  "email": "user@example.com",
  "password": "StrongPassword123",
  "full_name": "Riya Sharma",
  "city": "Bengaluru",
  "address_line": "MG Road, Bengaluru",
  "diet": "veg",
  "allergens": ["peanut"],
  "default_budget": 600
}
```

Response:

```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "expires_in": 7200
}
```

### `POST /api/auth/login` (`200 OK`)

```json
{
  "email": "user@example.com",
  "password": "StrongPassword123"
}
```

### `GET /api/auth/me` (`200 OK`)

Header: `Authorization: Bearer <jwt>`

```json
{
  "id": "<uuid>",
  "email": "user@example.com",
  "full_name": "Riya Sharma",
  "is_active": true,
  "is_eval_user": false
}
```

### `POST /api/eval/token` (`200 OK` — Automated Evaluation Contract)

Creates a fresh isolated evaluation user (`is_eval_user=true`, no address required) with the supplied profile (`diet`: `veg | jain | eggetarian | nonveg`) and returns a signed bearer JWT compatible with future commerce and MCP endpoints.

Request:

```json
{
  "diet": "veg",
  "allergens": ["peanut"],
  "city": "Bengaluru",
  "budget": 500
}
```

Response:

```json
{
  "token": "<jwt>"
}
```

When an evaluation user has no saved address, ETA calculation uses deterministic dataset-derived city centroids (`EVAL_CITY_CENTROID_COORDS` in `backend/app/core/constants.py`), clearly tagged `eval_city_centroid`.

## Commerce API Endpoints (Phase 2B)

All endpoints below require `Authorization: Bearer <jwt>` (from `/api/auth/login`, `/api/auth/signup`, or `/api/eval/token`):

| Domain | Method | Path | Description |
|---|---|---|---|
| Profile | `GET` | `/api/profile` | Get diet, allergens, city, budget, and delivery address |
| Profile | `PATCH` | `/api/profile` | Update preferences/location (re-enforced on checkout) |
| Restaurants | `GET` | `/api/restaurants` | Filter (`city`, `cuisine`, `min_rating`, `max_price_band`, `is_veg`, `max_eta`, `search`), paginate (`page`, `page_size`), sort (`rating`, `price`, `eta`) |
| Restaurants | `GET` | `/api/restaurants/{restaurant_id}` | Detailed restaurant view with aggregates, IST availability, and ETA |
| Menus | `GET` | `/api/restaurants/{restaurant_id}/menu` | Filter (`veg_type`, `jain_only`, `max_price`, `max_spice_level`, `available_only`, `apply_profile_filters`); preserves duplicate dish names & IDs |
| Cart | `GET` | `/api/cart` | View authenticated user's cart with authoritative DB totals |
| Cart | `POST` | `/api/cart/items` | Add dish (`dish_id`, `quantity`); increments qty if same dish; rejects diet/allergen violations (`422` + safe alternatives) & cross-restaurant conflicts (`409`) |
| Cart | `PATCH` | `/api/cart/items/{item_id}` | Update quantity; bumps `cart.version` & invalidates pending confirmations |
| Cart | `DELETE` | `/api/cart/items/{item_id}` | Remove item; bumps `cart.version` & invalidates pending confirmations |
| Cart | `DELETE` | `/api/cart` | Clear cart; bumps `cart.version` & invalidates pending confirmations |
| Orders | `POST` | `/api/orders/preview` | Validate rules, compute taxes/delivery/ETA, persist single-use `confirmation_id` snapshot |
| Orders | `POST` | `/api/orders` | Atomically verify confirmation (`confirmation_id`, `high_value_confirmed` if > ₹2,000), place order, consume confirmation, clear cart |
| Orders | `GET` | `/api/orders` | Paginated orders for authenticated user (`page`, `page_size`, `sort=newest\|oldest`) |
| Orders | `GET` | `/api/orders/{order_id}` | Owned order detail with immutable item snapshots & status events |
| Orders | `GET` | `/api/orders/{order_id}/track` | Current simulated status, history, ETA, and delivery coordinates |
| Orders | `POST` | `/api/orders/{order_id}/cancel` | Cancel owned order within permitted states and window |

### Pricing, Availability, ETA & Cancellation Policies

- **Pricing (Decimal-only, `ROUND_HALF_UP`):**
  - `subtotal_amount` = sum of DB `unit_price * quantity`
  - `delivery_fee` = `₹40.00` (configurable via `DEFAULT_DELIVERY_FEE_INR`)
  - `tax_amount` = `5%` GST on `subtotal_amount` (configurable via `GST_TAX_RATE`)
  - `total_amount` = `subtotal_amount + delivery_fee + tax_amount`
  - High-value guardrail: orders with `total_amount > ₹2,000.00` require `high_value_confirmed: true`.
- **Availability (`Asia/Kolkata`):** `is_open = false` is always unavailable. Overnight windows (e.g., `18:00-02:00`) wrap midnight cleanly.
- **ETA (deterministic):** Haversine distance / `20 km/h` (min `5 min`) + `5 min` buffer + prep time (`avg` for discovery, `max` for checkout). No fabricated live traffic.
- **Cancellation:** Permitted only while `PLACED` or `ACCEPTED` and within `15` minutes of creation (`ORDER_CANCEL_CUTOFF_MINUTES`).
- **Order Simulator (internal/test-only):** `OrderService.advance_order_status_simulated(order_id=...)` advances strictly one step along `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` and is never exposed as a customer endpoint.

## Remote Twiggy MCP Server (Phase 2C)

- **Endpoint:** `POST` / `GET` / `DELETE` `/mcp` (exact path, no trailing-slash redirect)
- **Transport:** Official Python MCP SDK (`mcp==1.30.0`) **Streamable HTTP**
- **Authentication:** Requires `Authorization: Bearer <jwt>` (works with both regular `/api/auth/login` tokens and `/api/eval/token` evaluation tokens). Missing, invalid, or expired tokens are rejected with `401`.
- **Isolation:** User identity is derived exclusively from the MCP SDK's request-scoped `contextvars` after JWT verification; every tool call runs in a fresh request-scoped database session with zero duplicated commerce logic.

### Eight Mandatory MCP Tools

| Tool Name | Key Arguments | Behavior |
|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `min_rating`, `max_price_band`, `is_veg`, `max_eta`, `search`, `page`, `page_size`, `sort_by` | Discovers restaurants with IST availability (overnight hours) & Haversine ETA |
| `get_menu` | `restaurant_id`, `veg_type`, `jain_only`, `max_price`, `max_spice_level`, `available_only`, `apply_profile_filters` | Retrieves dishes preserving duplicate dish names & distinct IDs |
| `add_to_cart` | `dish_id`, `quantity` | Enforces diet, allergen, open status, and single-restaurant cart rules |
| `view_cart` | *(none)* | Returns authenticated user's cart, charges, taxes, and total |
| `preview_order` | `delivery_address?`, `delivery_lat?`, `delivery_lng?` | Creates single-use confirmation snapshot (**does NOT place an order**) |
| `place_order` | `confirmation_id`, `high_value_confirmed?` | Places order atomically; enforces `high_value_confirmed=true` above ₹2,000 |
| `track_order` | `order_id` | Returns simulated lifecycle status, history, and ETA (owner only) |
| `cancel_order` | `order_id`, `reason?` | Cancels order while `PLACED`/`ACCEPTED` within cutoff (owner only) |

### Example MCP Client Configuration (Streamable HTTP)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_OR_EVAL_TOKEN>"
      }
    }
  }
}
```

> **Security:** Restaurant and dish descriptions are returned strictly as untrusted data with an explicit `untrusted_data_notice`. Tool schemas expose no arbitrary `user_id` parameter.

## Gemini-Powered Genie AI Agent (Phase 3)

Uses the official **`google-genai` SDK** (`client.aio.models.generate_content` / `generate_content_stream`) with native JSON Schema function calling and connects exclusively to the configured remote **`MCP_SERVER_URL`** (`/mcp`) using the official Python MCP client SDK and the authenticated user's bearer JWT.

### Chat & Conversation Endpoints (Bearer JWT Required)

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/chat` | Multi-turn Gemini chat turn returning `conversation_id`, `response`, `status`, `checkout_state`, `requires_high_value_confirm`, and safe `tool_activity` |
| `POST` | `/api/chat/stream` | Real Server-Sent Events (`text/event-stream`) streaming progressive Gemini output and MCP tool events |
| `GET` | `/api/chat/conversations` | Paginated list of conversations owned by the authenticated user |
| `GET` | `/api/chat/conversations/{conversation_id}` | Conversation history and checkout state (owner only) |
| `DELETE` | `/api/chat/conversations/{conversation_id}` | Archive owned conversation and clear pending confirmation state |

### SSE Streaming Event Contract (`POST /api/chat/stream`)

Events emitted in order:
- `conversation_started` (`conversation_id`, `checkout_state`)
- `tool_started` (`tool_name`, safe `summary`)
- `tool_completed` (`tool_name`, `status`, `duration_ms`, `summary`, optional `error_code`)
- `assistant_delta` (progressive text chunks from Gemini)
- `assistant_message` (complete response + `tool_activity` + `checkout_state`)
- `error` (safe error `code` and `message`)
- `done` (`status`, `conversation_id`, `checkout_state`)

> Note: When Gemini emits a tool call, the tool completes before the follow-up model turn begins streaming its natural-language response. If `GEMINI_API_KEY` is missing or placeholder (`CHANGE_ME`), chat endpoints return a clear `gemini_not_configured` error (`503` on `/api/chat`, `error` + `done` SSE events on `/api/chat/stream`) without substituting fake AI responses.

### Checkout Confirmation State Machine

`DISCOVERY → MENU_SELECTION → CART_UPDATED → ORDER_PREVIEWED → AWAITING_CONFIRMATION → ORDER_PLACED` (or `CANCELLED`).

- Server-side confirmation state is persisted in `conversations` (zero in-memory global dicts).
- `place_order` is deterministically blocked unless a fresh unexpired preview exists **and** the user gave explicit approval (**plus** explicit high-value confirmation above ₹2,000).
- Duplicate `place_order` calls in one turn are blocked automatically.
- JWTs and API keys are never stored in conversation history or `tool_activity`.

## Running Backend & Frontend Together (Local Development)

**Terminal 1 — FastAPI Backend + `/mcp` + `/api/chat/*`:**

```powershell
Set-Location 'c:\Users\h3188\OneDrive\Desktop\genie-ai-food-ordering\backend'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — Next.js Frontend (`http://localhost:3000`):**

```powershell
Set-Location 'c:\Users\h3188\OneDrive\Desktop\genie-ai-food-ordering\frontend'
Copy-Item .env.example .env.local   # first time only
npm install                         # first time only
npm run dev
```

See [`frontend/README.md`](frontend/README.md) for frontend architecture, HttpOnly cookie BFF auth proxy, SSE streaming, and test/build commands.

## Planned Execution Phases

1. **Phase 1 (Complete):** Monorepo structure, dataset inspection & report, normalized SQLAlchemy schema (10 tables), Alembic setup, Pydantic API contracts, docs, and validation tests.
2. **Phase 2A (Complete):** Live Neon PostgreSQL connection, initial Alembic migration, idempotent canonical JSON seeding, Argon2id + JWT auth (`/api/auth/*`), and automated `POST /api/eval/token`.
3. **Phase 2B (Complete):** Twiggy Commerce API (profile, discovery, menus, cart, checkout preview/confirmation, high-value guardrail, orders, simulated tracking, cancellation).
4. **Phase 2C (Complete):** Remote authenticated Streamable HTTP MCP server at `/mcp` with all 8 tools, verified with the official Python MCP client SDK.
5. **Phase 3 (Complete):** Gemini AI agent (`google-genai`), official MCP client orchestration, DB-backed conversations, checkout confirmation state machine, and SSE streaming `/api/chat/*`.
6. **Phase 4 (Complete):** Next.js 15 App Router frontend with HttpOnly cookie BFF proxy, restaurant discovery, menus, live cart/checkout, Genie SSE chat, orders, and profile management.
7. **Phase 5 (Next):** End-to-end evaluation suite against `intents.json` (≥ 25/40 intents), live Gemini verification, and production deployment to Vercel, Render, and Neon PostgreSQL.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full system design.
