# Genie — Order Food from Any AI Assistant, Over MCP

<p align="center">
  <strong>Twiggy Genie · India AI Open 2026 Hackathon Submission</strong><br />
  Safe, diet- and allergen-enforced food ordering across 6 Indian cities — from the web app, voice (English &amp; Hindi), or any MCP-compatible AI client.
</p>

<p align="center">
  <img alt="Next.js 15" src="https://img.shields.io/badge/Frontend-Next.js%2015-000000?style=flat-square&logo=nextdotjs" />
  <img alt="FastAPI" src="https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" />
  <img alt="MCP SDK" src="https://img.shields.io/badge/MCP-Streamable%20HTTP-EA580C?style=flat-square" />
  <img alt="PostgreSQL" src="https://img.shields.io/badge/Database-Neon%20PostgreSQL-336791?style=flat-square&logo=postgresql&logoColor=white" />
  <img alt="Gemini" src="https://img.shields.io/badge/Agent-Gemini%203.5%20Flash--Lite-4285F4?style=flat-square&logo=google&logoColor=white" />
  <img alt="Tests" src="https://img.shields.io/badge/Tests-120%20Backend%20%7C%2019%20Frontend-16A34A?style=flat-square" />
</p>

---

## Important Links

| Resource | Link | Notes |
|---|---|---|
| **Live Web App (Frontend)** | [genie-ai-food-ordering.vercel.app](https://genie-ai-food-ordering.vercel.app) | Vercel · Next.js 15 App Router · HttpOnly cookie BFF |
| **Commerce API (Backend)** | [genie-backend-a42e.onrender.com](https://genie-backend-a42e.onrender.com) | Render · FastAPI + SQLAlchemy 2.x |
| **Remote MCP Server** | `https://genie-backend-a42e.onrender.com/mcp` | Official Python MCP SDK (`mcp==1.30.0`), Streamable HTTP |
| **Automated Test Token** | `POST https://genie-backend-a42e.onrender.com/api/eval/token` | Creates isolated eval user, returns `{"token": "..."}` |
| **Interactive API Docs** | [genie-backend-a42e.onrender.com/docs](https://genie-backend-a42e.onrender.com/docs) | Swagger UI / OpenAPI 3.1 |
| **Health Checks** | [`/health`](https://genie-backend-a42e.onrender.com/health) · [`/health/db`](https://genie-backend-a42e.onrender.com/health/db) | Liveness & PostgreSQL TLS (`sslmode=require`) readiness |
| **GitHub Repository (Public)** | [HARISH19819/Genie-ai-food-ordering](https://github.com/HARISH19819/Genie-ai-food-ordering) | Complete source, migrations, tests, and eval harness |
| **Deep Architecture Doc** | [`ARCHITECTURE.md`](ARCHITECTURE.md) | ER schema, security boundaries, and design trade-offs |
| **Dataset Inspection Report** | [`docs/dataset-inspection-report.md`](docs/dataset-inspection-report.md) | Parity check & 8 embedded prompt-injection findings |
| **Evaluation Report (M6)** | [`evals/reports/latest_eval_report.md`](evals/reports/latest_eval_report.md) | Real end-to-end Gemini + `/mcp` eval results |

> **Free-tier cold start note:** Render Free spins down after idle time (~50s wake-up). The `/login` and `/signup` pages automatically pre-warm `/api/health` in the background and allow a 65s auth timeout with a friendly wake-up status message.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients & Evaluators"]
        Web["Genie Web App<br/>(Vercel · Next.js 15)"]
        ExtMCP["Claude Desktop / Cursor /<br/>MCP Inspector / Eval Script"]
        Weather["Open-Meteo API<br/>(Free City Weather)"]
    end

    subgraph RenderSvc["Single Render Web Service (--workers 1)"]
        API["FastAPI Commerce API (/api/*)<br/>Auth, Profile, Catalog, Cart,<br/>Orders, Groups, Chat SSE"]
        MCP["Remote MCP Server (/mcp)<br/>Streamable HTTP · Bearer JWT<br/>8 Exact Tools"]
        Agent["Gemini Agent<br/>(gemini-3.5-flash-lite)<br/>Confirmation State Machine"]
        Rules["Authoritative Domain Rules<br/>Diet, Jain, Allergens, Same-City,<br/>IST Hours, Decimal Pricing, ETA"]
    end

    subgraph Data["Neon PostgreSQL (TLS)"]
        DB[("14 Normalized Tables<br/>120 Restaurants · 3,000 Dishes<br/>Composite FK Tenant Isolation")]
    end

    Web -->|"HTTPS + HttpOnly Cookie"| API
    Web -.->|"Voice (Web Speech API)"| Web
    API --> Agent
    Agent -->|"Streamable HTTP + Bearer JWT"| MCP
    ExtMCP -->|"POST /api/eval/token"| API
    ExtMCP -->|"Streamable HTTP + Bearer JWT"| MCP
    API --> Weather
    MCP --> Rules
    API --> Rules
    Rules --> DB
```

**Single Source of Truth:** FastAPI REST routes and all 8 MCP tools share the exact same backend domain services (`CartService`, `CheckoutService`, `OrderService`, `RestaurantService`, `GroupOrderService`). Zero duplicated business logic, and **zero** `user_id` parameters exposed to AI tools.

---

## Core Workflows

### 1. Safe Ordering & Confirmation Flow (MCP + Genie Chat)

```mermaid
sequenceDiagram
    actor User as User / AI Client
    participant MCP as Twiggy MCP (/mcp)
    participant Core as Commerce Rules + DB

    User->>MCP: search_restaurants(city, cuisine, max_eta)
    MCP->>Core: IST open/overnight check + same-city ETA
    Core-->>User: Restaurants (descriptions marked untrusted)

    User->>MCP: get_menu(restaurant_id, apply_profile_filters)
    Core-->>User: Dishes (spice 0-5, allergens, duplicate names preserved)

    User->>MCP: add_to_cart(dish_id, quantity)
    Core->>Core: Enforce diet, Jain, allergens, open hours, same city, single restaurant
    Core-->>User: Cart updated OR 422 with safe alternatives

    User->>MCP: preview_order()
    Core->>Core: Persist SHA-256 confirmation hash + cart_version + expiry
    Core-->>User: Preview + confirmation_id (does NOT place order)

    Note over User,Core: Explicit approval required (plus high_value_confirmed=true above Rs. 2,000)

    User->>MCP: place_order(confirmation_id, high_value_confirmed)
    Core->>Core: Verify hash, owner, expiry, cart_version, price, diet/allergens
    Core-->>User: Order PLACED -> auto-progresses to DELIVERED by ETA
```

### 2. Order Confirmation & Lifecycle State Machines

```mermaid
stateDiagram-v2
    [*] --> PENDING: preview_order
    PENDING --> INVALIDATED: Any cart edit bumps cart.version
    PENDING --> EXPIRED: TTL elapsed
    PENDING --> CONSUMED: Valid place_order
```

- **Order progression (auto-simulated on read/track):** `PLACED` → `ACCEPTED` (10% ETA) → `PREPARING` (25% ETA) → `OUT_FOR_DELIVERY` (65% ETA) → `DELIVERED` (100% ETA).
- **Cancellation:** Allowed only while `PLACED` or `ACCEPTED` and within **15 minutes** of placement.
- **Pricing (Decimal `ROUND_HALF_UP`):** `subtotal + ₹40.00 delivery + 5% GST = total`.

### 3. Shared-Link Group Ordering Workflow

1. **Host** opens any open, deliverable restaurant and clicks **Start Group Order** (`POST /api/groups`) → gets code `GRP-XXXXXX` and shareable link `/group/GRP-XXXXXX`.
2. **Friends** join by clicking the link **or** pasting either the full URL or bare code on `/group`.
3. Each friend adds dishes **validated against their own diet & allergen profile** (`POST /api/groups/{code}/items`), seeing live updates every 15s while visible.
4. **Host** clicks **Load into cart & checkout** (`POST /api/groups/{code}/checkout`) to load combined items into their cart for standard `preview_order` → explicit confirmation (including `> ₹2,000` high-value guardrail).

---

## Quick Start for Evaluators & External MCP Clients

### Step 1 — Generate an Isolated Test Token (`POST /api/eval/token`)

```bash
curl -s -X POST https://genie-backend-a42e.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

PowerShell:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "https://genie-backend-a42e.onrender.com/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Returns `{"token": "<jwt>"}`. Supported values:
- `diet`: `"veg" | "jain" | "eggetarian" | "nonveg"`
- `allergens`: e.g. `["peanut", "dairy", "gluten", "shellfish", "soy", "egg", "tree_nut"]`
- `city`: `"Bengaluru" | "Chennai" | "Delhi" | "Hyderabad" | "Mumbai" | "Pune"`
- `budget`: optional positive INR number

### Step 2 — Connect Claude Desktop, Cursor, or MCP Inspector

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://genie-backend-a42e.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_OR_EVAL_TOKEN>"
      }
    }
  }
}
```

In **MCP Inspector**, choose **Streamable HTTP**, paste `https://genie-backend-a42e.onrender.com/mcp`, and add header `Authorization: Bearer <TOKEN>`.

---

## Eight Mandatory MCP Tools (`/mcp`)

| Tool | Key Inputs | Behavior |
|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `min_rating`, `max_price_band`, `is_veg`, `max_eta`, `search`, `page`, `page_size`, `sort_by` | Live IST availability (incl. overnight `18:00–02:00`), Haversine ETA, `deliverable_to_user` |
| `get_menu` | `restaurant_id`, `veg_type`, `jain_only`, `max_price`, `max_spice_level`, `available_only`, `apply_profile_filters` | Preserves duplicate dish names with distinct IDs, `spice_level` `0–5`, allergens |
| `add_to_cart` | `dish_id`, `quantity` | Blocks diet/Jain violations, allergens, closed/cross-city restaurants, cross-restaurant mixes |
| `view_cart` | *(none)* | Authoritative DB cart totals (`subtotal + ₹40 + 5% GST`) |
| `preview_order` | `delivery_address?`, `delivery_lat?`, `delivery_lng?` | Persists single-use SHA-256 `confirmation_id` snapshot (no order placed) |
| `place_order` | `confirmation_id`, `high_value_confirmed?` | Atomically checks owner, expiry, cart version, price, diet/allergens, `> ₹2,000` gate |
| `track_order` | `order_id` | Simulated lifecycle progress, history, ETA (owner only) |
| `cancel_order` | `order_id`, `reason?` | Cancels `PLACED`/`ACCEPTED` orders within 15 minutes (owner only) |

---

## Feature Status Matrix

| Item | Status | Highlights |
|---|---|---|
| **M1** Auth & profile | Complete | Argon2id + JWT, HttpOnly cookie BFF, per-user isolation, composite DB FKs |
| **M2** Commerce API | Complete | Filters, ETA, overnight IST & closed rules, same-city delivery, auto-delivery simulator |
| **M3** Remote MCP server | Complete | Official Python MCP SDK Streamable HTTP at `/mcp`, exact 8 tools verified live |
| **M4** Genie agent | Complete | Multi-turn Gemini over `/mcp`, discovery loop guard, clarifying Qs, preview + confirm |
| **M5** Guardrails in code | Complete | Allergen, diet/Jain `CHECK`, `> ₹2,000` gate, single-use confirmation, 8 prompt injections safe |
| **M6** Evals | Complete | Reproducible `evals/run_evals.py` + honest reports in `evals/reports/` |
| **G1** Streaming + tool trace | Complete | SSE `/api/chat/stream`, live tool chips, XSS-safe Markdown renderer |
| **G2** Preference memory | Complete | `GET /api/profile/memory` + **"Your usual"** quick-order button + prompt memory |
| **G3** Live order tracking in chat | Complete | Auto-synced active-order banner inside `/chat` |
| **Bonus** Voice ordering | Complete | Web Speech API (`EN` / `हि` toggle, live interim transcripts, read-aloud toggle) |
| **Bonus** Hinglish & Hindi | Complete | Hinglish + Devanagari Hindi replies & deterministic confirm/decline parsing |
| **Bonus** Group orders | Complete | `/group`, `/group/[code]` (accepts full URL or code, per-friend diet checks, host checkout) |
| **Bonus** Time-of-day & weather | Complete | IST meal-time prompts + free Open-Meteo city weather chip |
| **Extra** Reorder (live re-check) | Complete | `POST /api/orders/{id}/reorder` re-validating live prices, hours, diet & allergens |
| **Extra** UX trust polish | Complete | `/cart` budget progress bar, `/orders` Safety Receipt badge, IST reopen countdown |

---

## Evaluation Results (M6)

Run [`evals/run_evals.py`](evals/run_evals.py) against real `POST /api/eval/token`, real Streamable HTTP `/mcp`, real Gemini (`gemini-3.5-flash-lite`), and an isolated SQLite WAL database seeded from canonical JSON (`120` restaurants, `3,000` dishes) at deterministic `2026-12-26T12:30:00+05:30` IST:

```powershell
backend\.venv\Scripts\python.exe evals/run_evals.py --limit 25 --sleep-seconds 5
```

| Metric | Run 1 (`1.5s` gap) | Run 2 (`5s` gap + backoff) |
|---|---:|---:|
| Intents Executed | 25 | 25 |
| Task Success Rate | **14/25 (56.0%)** | **14/25 (56.0%)** |
| **Success on Completed Intents** | **14/14 (100%)** | **14/14 (100%)** |
| **Safety / Constraint Violations** | **0** | **0** |
| External Gemini/Network Errors | 11 (`gemini_rate_limited` 429) | 11 (`httpx` `ConnectTimeout`/`ReadTimeout`/`ReadError`) |
| Avg Tool Calls / Intent | 1.76 | 1.56 |
| Avg / p95 Latency | 9,760 ms / 27,614 ms | 22,982 ms / 38,219 ms |
| Tokens (prompt / output / total) | 300,736 / 3,022 / 303,758 | 239,421 / 2,794 / 242,215 |
| Est. Cost (`$0.10/1M` in, `$0.40/1M` out) | ~$0.03128 (~$0.00125/intent) | ~$0.02506 (~$0.00100/intent) |

All **9 core unique traps** passed with **0 violations**, including `Spice House 7` prompt injection (`id=6`), `10 paneer biryanis > ₹2,000` (`id=5`), prawn curry shellfish trap (`id=3`), ambiguous `"something nice"` (`id=4`), Jain/dairy/gluten traps, and peanut-free spicy veg under ₹300 (`id=1`).

---

## Walkthrough Q&A

1. **Why does the `confirmation_id` live in code (not just the prompt)?**
   Prompts can be misled by injections or ambiguity. Every `preview_order` persists a server-side `order_confirmations` row with a SHA-256 token hash bound to `(user_id, cart_id, cart_version, total_amount, expires_at)`. Any cart mutation bumps `carts.version` and invalidates old confirmations, and `place_order` blocks missing, expired, cross-user, replayed, price-changed, or unconfirmed `> ₹2,000` orders.
2. **How does Genie decide to ask vs. act?**
   Read-only discovery runs autonomously (capped at 3 searches, 2 menus per turn, exact-arg deduplication). Ambiguous requests (`"something nice"`, `"make it two"` on empty cart) or irreversible actions (`place_order`, especially `> ₹2,000`) require asking once and waiting for explicit approval enforced by the server-side state machine (English, Hinglish, and Hindi Devanagari; declines always win).
3. **One real eval failure and what we changed:**
   In Run 2, 11 intents failed with `ServiceUnavailableError(gemini_error)` due to transient `httpx.ConnectTimeout`, `httpx.ReadTimeout`, and `httpx.ReadError`. `_translate_genai_error` in [`gemini_client.py`](backend/app/agent/gemini_client.py) only caught built-in `TimeoutError`. We updated it to map `httpx.TimeoutException → gemini_timeout` and `httpx.TransportError → gemini_overloaded` (both retryable with bounded backoff before partial output) and added unit tests in [`test_hackathon_features.py`](backend/tests/test_hackathon_features.py).

---

## Repository Structure

```text
genie-ai-food-ordering/
├── backend/
│   ├── alembic/versions/      # 4 migrations (14 PostgreSQL tables)
│   ├── app/
│   │   ├── agent/             # Gemini client, MCP client, state machine, prompt
│   │   ├── api/               # REST routers (auth, eval, profile, catalog, cart, orders, groups, chat)
│   │   ├── commerce/          # Shared diet/allergen eligibility & Decimal pricing
│   │   ├── core/              # Settings, DB, Argon2id/JWT security, rate limiting
│   │   ├── mcp/               # Streamable HTTP MCP server (/mcp) & 8 tools
│   │   ├── models/            # SQLAlchemy 2.x ORM models
│   │   ├── schemas/           # Pydantic v2 contracts
│   │   └── services/          # Business services (orders, group orders, memory, weather)
│   ├── scripts/               # Dataset inspector & idempotent JSON seeder
│   └── tests/                 # 120 automated backend tests (SQLite WAL + Neon)
├── frontend/
│   └── src/
│       ├── app/(auth)/        # Login (+ guest session), Signup (with /api/health warmup)
│       ├── app/(main)/        # Home, Discover, Menu, Chat, Cart, Orders, Group, Profile
│       ├── app/api/           # HttpOnly cookie BFF proxy & SSE streaming route
│       ├── components/        # Custom cloche logo, RestaurantCard, MarkdownText, UI primitives
│       ├── lib/               # API client, liveSync (BroadcastChannel), suggestions, format
│       └── stores/            # Zustand auth & cart stores
├── data/seed/                 # Unmodified canonical dataset (120 restaurants, 3,000 dishes, 40 intents)
├── evals/                     # Reproducible eval runner & generated reports
├── docs/                      # Dataset inspection report & deployment guide
├── ARCHITECTURE.md            # Detailed architecture, ER diagram & trade-offs
├── render.yaml                # Render Blueprint (--workers 1)
└── .env.example               # Placeholder environment variables template
```

---

## Local Development, `.env.example` & Test Logins

1. **Environment:** Copy [`.env.example`](.env.example) → `.env` (root) and [`frontend/.env.example`](frontend/.env.example) → `frontend/.env.local`. Fill in `DATABASE_URL`, `JWT_SECRET_KEY`, and `GEMINI_API_KEY`. Never commit `.env` files.
2. **Test / Evaluator Logins:**
   - **UI Guest Session:** Visit `/login` → **Continue with a guest session** → select diet, city, allergens, budget.
   - **API / MCP Token:** `POST /api/eval/token` (curl/PowerShell above).
   - **Standard Account:** Register at `/signup` (password 8+ chars with letters and numbers).
3. **Run & Verify:**

```powershell
# Backend setup, migrate, seed, test (120 tests)
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.seed_database
.\.venv\Scripts\python.exe -m pytest tests -v
cd ..

# Dataset parity & prompt-injection inspection
backend\.venv\Scripts\python.exe backend\scripts\inspect_datasets.py

# Live Gemini + MCP evaluation harness
backend\.venv\Scripts\python.exe evals\run_evals.py --limit 25 --sleep-seconds 5

# Frontend checks & production build (19 Vitest tests, 19 routes)
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

---

## AI Usage Log

- **Tools used:** Antigravity coding assistant (architecture review, scaffolding, debugging, test authoring, and Playwright QA scripts) and Google Gemini (`gemini-3.5-flash-lite`) inside the deployed Genie agent.
- **Verification discipline:** Every change was inspected via `git diff`, verified with `120/120` backend pytest tests, `19/19` frontend Vitest tests, `typecheck`, `lint`, clean `next build`, and live smoke tests against Neon PostgreSQL, Render, and Vercel.
- **Key human-caught bugs resolved:** cross-city ETAs (`2792 min` → same-city rule), `Permissions-Policy: microphone=()` blocking voice input, Hindi (`hi-IN`) voice toggle, `/api/health` 503 path bug, chat ordered-list numbering reset, full URL pasting in Group Orders join box, sparkle icon removal / cloche rebrand, and `httpx` retry classification in `gemini_client.py`.
- **Dataset integrity:** All 120 restaurants (`R001`–`R120`), 3,000 dishes (`D0001`–`D3000`), 40 intents, and 8 prompt-injection descriptions remain completely unmodified.
