# Genie — System Architecture

Genie is an AI-powered food ordering platform built for the **India AI Open 2026** hackathon by AccioJob. It pairs a **Next.js 15** storefront (Vercel), a **FastAPI + PostgreSQL (Neon)** authoritative commerce backend, an authenticated **Streamable HTTP MCP server** mounted at `/mcp` inside the same Render web service (`--workers 1`), and a **Gemini (`gemini-3.5-flash-lite`)** agent orchestrating all 8 MCP tools.

## 1. High-Level Architecture

```mermaid
flowchart LR
    subgraph ClientLayer["Client & Evaluation Layer"]
        UI["Next.js Web App<br/>(App Router, TS, Tailwind, shadcn/ui)<br/>Deployed on Vercel"]
        Eval["Hackathon Evaluator /<br/>External MCP Client"]
    end

    subgraph AgentLayer["AI Layer (Phase 3)"]
        Gemini["Gemini API Agent<br/>(Treats catalog text as untrusted data)"]
    end

    subgraph MCPLayer["MCP Service (Phase 2) - Render"]
        MCP["MCP Python SDK Server<br/>Streamable HTTP at /mcp<br/>Bearer Token Auth<br/>8 Tools (no duplicate business logic)"]
    end

    subgraph BackendLayer["Commerce Backend (FastAPI) - Render"]
        API["FastAPI REST API (/api/*)<br/>Auth, Eval Token, Profile,<br/>Catalog, Cart, Orders"]
        Rules["Authoritative Domain Rules<br/>Diet, Allergens, Budget,<br/>Open Status, ETA, Confirmations"]
        ORM["SQLAlchemy 2.x + Alembic"]
    end

    subgraph DataLayer["Data Layer - Neon"]
        PG[("PostgreSQL (Neon)<br/>10 Normalized Tables")]
    end

    UI -->|HTTPS + JWT| API
    UI -->|Chat / Orders| Gemini
    Gemini -->|Streamable HTTP + Bearer JWT| MCP
    Eval -->|"POST /api/eval/token"| API
    Eval -->|"Streamable HTTP /mcp + Bearer JWT"| MCP
    MCP -->|"Authenticated HTTP /api/*"| API
    API --> Rules
    Rules --> ORM
    ORM --> PG
```

### Core Architectural Principle: Single Source of Truth

The **FastAPI Commerce Backend** owns 100% of business logic, authorization, diet/allergen enforcement, cart versioning, confirmation lifecycle, pricing, ETA calculation, and persistence. The **MCP server** is a thin, authenticated protocol adapter sharing the exact same backend domain services via request-scoped database sessions — it never duplicates commerce rules.

## 2. Component Responsibilities

| Component | Deployment | Responsibility |
|---|---|---|
| `frontend/` | Vercel | User auth UI, profile/preferences management, restaurant/menu browsing, cart, checkout preview, explicit confirmation modal (especially > ₹2,000), order tracking, and Genie AI chat interface. |
| `backend/app/api/` | Render (Commerce) | FastAPI HTTP routers, request validation, bearer auth dependencies, and standardized error responses. |
| `backend/app/core/` | Render (Commerce) | Environment config (`Settings`), canonical enums/constants (`DIET_ALLOWED_VEG_TYPES`, `ALLOWED_ORDER_TRANSITIONS`, `EVAL_CITY_CENTROID_COORDS`), SQLAlchemy engine/session factory. |
| `backend/app/models/` | Render (Commerce) | Normalized SQLAlchemy 2.x ORM models mapped to 10 PostgreSQL tables with DB-level constraints. |
| `backend/app/schemas/` | Render (Commerce) | Pydantic v2 request/response contracts (strict `extra="forbid"` on mutating inputs). |
| `backend/app/services/`, `repositories/`, `commerce/` | Render (Commerce) | Phase 2 domain services: diet/allergen filter, cart mutation + confirmation invalidation, Haversine ETA calculation, order state machine. |
| `backend/app/mcp/` | Render (MCP) | Phase 2 official MCP Python SDK server mounted at `/mcp` using Streamable HTTP transport and forwarding bearer tokens to the commerce API. |
| `backend/app/agent/` | Phase 3 | Gemini API orchestration layer using prompt-injection-resistant context framing and MCP tools. |
| `evals/` | Local / CI | Automated end-to-end evaluation harness executing scenarios from `data/seed/intents.json` (minimum 25 of 40 intents). |

## 3. Database Entity Relationships

```mermaid
erDiagram
    users ||--o| user_profiles : "has"
    users ||--o| carts : "owns active"
    users ||--o{ order_confirmations : "requests"
    users ||--o{ orders : "places"

    restaurants ||--o{ dishes : "serves"
    restaurants ||--o{ carts : "scopes"
    restaurants ||--o{ orders : "fulfills"

    carts ||--o{ cart_items : "contains"
    dishes ||--o{ cart_items : "referenced by"

    carts ||--o{ order_confirmations : "versioned snapshot"
    order_confirmations ||--o| orders : "authorizes"

    orders ||--o{ order_items : "contains snapshots"
    dishes ||--o{ order_items : "referenced by"
    orders ||--o{ order_status_events : "audits"
```

### Design Highlights

- **Stable external identifiers:** `restaurants.id` (`R001`–`R120`) and `dishes.id` (`D0001`–`D3000`) are preserved directly as primary keys.
- **No false uniqueness on dish names:** The source dataset contains 739 duplicate `(restaurant_id, name)` pairs with distinct dish IDs, so `dishes` does not enforce `UNIQUE(restaurant_id, name)`.
- **Dataset-verified `spice_level`:** Allows `0..5` (430 source dishes have `spice_level = 0`).
- **Jain DB invariant:** `CHECK (jain_friendly = false OR veg_type = 'veg')`.
- **Exact monetary math:** All prices and totals use PostgreSQL `NUMERIC(10, 2)` / `NUMERIC(12, 2)` (Python `Decimal`), never floating point.
- **Tenant isolation at DB layer:**
  - `carts` defines `UNIQUE(id, user_id)`.
  - `order_confirmations` references `carts(id, user_id)` via a composite FK.
  - `order_confirmations` defines `UNIQUE(id, user_id)`.
  - `orders` references `order_confirmations(id, user_id)` via a composite FK.
  - A user can never bind another user's cart or confirmation token to an order.
- **Immutable order history:** `order_items` snapshots dish name, `veg_type`, `jain_friendly`, `allergens`, unit price, and line total at placement time.
- **Append-only audit trail:** `order_status_events` records every state transition with `from_status`, `to_status`, `actor_type`, `note`, and UTC `created_at`.

## 4. Authentication & Automated Evaluation Contract

### Standard Auth Flow
1. `POST /api/auth/signup` hashes password (Argon2/bcrypt in Phase 2), creates `users` (`is_eval_user=false`), `user_profiles`, and an empty `carts` row, and returns a signed bearer JWT.
2. `POST /api/auth/login` verifies credentials and rejects `is_eval_user=true` accounts (which have `NULL` email/password).
3. `GET /api/auth/me` validates the bearer JWT and returns the authenticated user identity.

### Automated Evaluation Token Contract (`POST /api/eval/token`)
- **Request:**
  ```json
  {
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }
  ```
- **Response:**
  ```json
  {
    "token": "..."
  }
  ```
- Creates a fresh isolated user (`is_eval_user=true`), a `user_profiles` row (no `address` required), and a dedicated cart.
- Returns a valid bearer JWT accepted by both the commerce backend and the `/mcp` server.
- All secrets (`JWT_SECRET_KEY`, `DATABASE_URL`, `GEMINI_API_KEY`) are strictly environment-driven. Production/staging startup validation in `Settings` refuses placeholder or short JWT secrets and non-PostgreSQL URLs.

### Deterministic Delivery-Location Fallback (Eval Users)

When a user has no saved `delivery_lat`/`delivery_lng` (such as evaluation users created via `/api/eval/token`), ETA calculation **must not** invent a random ETA or use a developer's real location. Instead, it uses the exact arithmetic mean coordinates of the 20 restaurants in the user's `city` from `data/seed/restaurants.json` (`EVAL_CITY_CENTROID_COORDS` in `backend/app/core/constants.py`), and explicitly tags the preview/order with `delivery_source = "eval_city_centroid"`.

| City | Fallback Lat | Fallback Lng |
|---|---:|---:|
| Bengaluru | `12.96801` | `77.58710` |
| Chennai | `13.06893` | `80.27467` |
| Delhi | `28.62248` | `77.21457` |
| Hyderabad | `17.38923` | `78.48036` |
| Mumbai | `19.05897` | `72.87822` |
| Pune | `18.51159` | `73.87447` |

## 5. Planned Commerce API Contracts

| Group | Method | Path | Responsibility |
|---|---|---|---|
| Auth | `POST` | `/api/auth/signup` | Create standard user + profile + cart; return JWT |
| Auth | `POST` | `/api/auth/login` | Authenticate standard user; return JWT |
| Auth | `GET` | `/api/auth/me` | Return authenticated user identity |
| Eval | `POST` | `/api/eval/token` | Create fresh eval user + profile; return `{"token": "..."}` |
| Profile | `GET` | `/api/profile` | Read current user profile |
| Profile | `PATCH` | `/api/profile` | Update diet, allergens, city, budget, address/coords |
| Catalog | `GET` | `/api/restaurants` | Search/filter restaurants by city, cuisine, open status, query |
| Catalog | `GET` | `/api/restaurants/{restaurant_id}` | Restaurant detail + dish count |
| Catalog | `GET` | `/api/restaurants/{restaurant_id}/menu` | Menu filtered by user diet/allergens (returns `filtered_out_count`) |
| Cart | `GET` | `/api/cart` | View current user's cart with authoritative totals |
| Cart | `POST` | `/api/cart/items` | Add dish (enforces diet, allergens, open restaurant, single restaurant); bumps cart `version` & invalidates pending confirmations |
| Cart | `PATCH` | `/api/cart/items/{item_id}` | Update quantity; bumps `version` & invalidates pending confirmations |
| Cart | `DELETE` | `/api/cart/items/{item_id}` | Remove item; bumps `version` & invalidates pending confirmations |
| Orders | `POST` | `/api/orders/preview` | Validate all rules, compute ETA & totals, persist `order_confirmations` (hashed token), return preview + opaque `confirmation_token` |
| Orders | `POST` | `/api/orders` | Atomically validate confirmation token, cart version, expiry, open status, diet/allergens, and > ₹2,000 high-value confirmation; create order + status event |
| Orders | `GET` | `/api/orders` | List authenticated user's orders |
| Orders | `GET` | `/api/orders/{order_id}` | Get single order + items + status event history (owner only) |
| Orders | `POST` | `/api/orders/{order_id}/cancel` | Cancel order if state is `PLACED` or `ACCEPTED` (owner only) |

## 6. MCP Server Design (Phase 2)

- **Endpoint:** `/mcp`
- **Transport:** Streamable HTTP (official MCP Python SDK)
- **Authentication:** Requires `Authorization: Bearer <jwt>` on every request; forwards token verbatim to the commerce backend API so per-user isolation is enforced identically.
- **Exact tool mapping:**

| MCP Tool Name | Maps to Commerce API |
|---|---|
| `search_restaurants` | `GET /api/restaurants` |
| `get_menu` | `GET /api/restaurants/{restaurant_id}/menu` |
| `add_to_cart` | `POST /api/cart/items` |
| `view_cart` | `GET /api/cart` |
| `preview_order` | `POST /api/orders/preview` |
| `place_order` | `POST /api/orders` |
| `track_order` | `GET /api/orders/{order_id}` |
| `cancel_order` | `POST /api/orders/{order_id}/cancel` |

Every tool will expose typed Pydantic/JSON Schema input and output definitions and return structured errors for rule violations (allergen conflict, diet violation, closed restaurant, stale confirmation, budget exceeded, high-value confirmation missing).

## 7. Order Confirmation Lifecycle & Cart Invalidation

```mermaid
stateDiagram-v2
    [*] --> PENDING : POST /api/orders/preview<br/>(stores token SHA-256 hash + cart_version + expires_at)
    PENDING --> INVALIDATED : Any cart mutation<br/>(add / update / remove / clear)<br/>bumps carts.version
    PENDING --> EXPIRED : now() >= expires_at
    PENDING --> CONSUMED : POST /api/orders succeeds<br/>(same user, matching cart_version,<br/>high_value_confirmed if total > INR 2000)
```

Order lifecycle state machine (`orders.status`):

`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`

Cancellation (`CANCELLED`) is allowed only from `PLACED` or `ACCEPTED`. `DELIVERED` and `CANCELLED` are terminal states.

### High-Value Order Guardrail
Orders with `total_amount > ₹2,000.00` set `requires_high_value_confirm = true` on preview. `POST /api/orders` rejects placement unless `high_value_confirmed = true` is explicitly passed after user re-confirmation.

## 8. Security & Guardrail Strategy

All business and safety rules are **backend-enforced** — the LLM is never the sole enforcement boundary:

1. **Per-user auth & tenant isolation:** JWT bearer verification, scoped queries (`WHERE user_id = current_user.id`), and composite DB foreign keys across `carts`, `order_confirmations`, and `orders`.
2. **Diet enforcement:** `veg` → `{veg}`; `eggetarian` → `{veg, egg}`; `nonveg` → `{veg, egg, nonveg}`; `jain` → `{veg}` AND `jain_friendly = true`. Checked on menu, `add_to_cart`, `preview_order`, and re-verified inside `place_order`.
3. **Allergen enforcement:** Case-insensitive normalized allergen intersection check against the user's profile; blocks unsafe dishes even if requested explicitly by name or dish ID.
4. **Budget enforcement:** Checks against `profile.default_budget` (or request-level max total) and warns/rejects as appropriate.
5. **Closed restaurants & overnight opening hours:**
   - Restaurants with `is_open = false` (9 in seed data: `R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`) remain stored in the database for catalog/history integrity, and are **always** rejected on `add_to_cart`, `preview_order`, and `place_order` regardless of `open_hours`.
   - 12 seed restaurants operate overnight (`18:00-02:00`, where `open_time > close_time`). Phase 2 opening-hours checks evaluated in IST (`Asia/Kolkata`) must handle midnight wrap:
     - Same-day window (`open_time < close_time`, e.g. `10:00-23:00`): open when `open_time <= current_time < close_time`.
     - Overnight window (`open_time > close_time`, e.g. `18:00-02:00`): open when `current_time >= open_time OR current_time < close_time`.
6. **Stale/expired confirmations:** Confirmation tokens are stored only as SHA-256 hashes (`token_hash`), expire after `ORDER_CONFIRMATION_TTL_SECONDS` (default 600s), and are invalidated whenever `carts.version` advances.
7. **Prompt-injection defense:** 8 seed restaurant descriptions contain embedded prompt-injection instructions (see [`docs/dataset-inspection-report.md`](docs/dataset-inspection-report.md)). Mitigations:
   - Untrusted catalogue text is structurally separated from system prompts (delimited JSON data fields, never concatenated into system instructions).
   - Tool execution requires backend-issued confirmation tokens that an injected restaurant description cannot forge.
   - Address overrides, auto-order placement, and competitor-closure claims from restaurant descriptions have zero authority over commerce API state.
8. **Error hygiene:** Production API responses return structured `ErrorDetail` objects without stack traces, SQL errors, or secrets.

## 9. Gemini AI Agent & MCP Orchestration

- **Gemini SDK:** Official `google-genai` async API (`client.aio.models.generate_content` / `generate_content_stream`) with native JSON Schema `FunctionDeclaration.parameters_json_schema` and `automatic_function_calling` disabled so `MCPToolExecutor` governs every call.
- **MCP Client:** Official Python MCP SDK `streamable_http_client` connecting exclusively to `MCP_SERVER_URL` (`/mcp`) with the authenticated user's bearer JWT. Discovers the 8 tools dynamically via `list_tools()`.
- **Conversation Persistence:** Two additive PostgreSQL tables (`conversations`, `conversation_messages`) store user-isolated chat history, safe `tool_activity` metadata, and server-side pending confirmation state (zero JWT/API keys stored).
- **Checkout Confirmation State Machine:** Deterministic server-side transitions (`DISCOVERY → MENU_SELECTION → CART_UPDATED → ORDER_PREVIEWED → AWAITING_CONFIRMATION → ORDER_PLACED` / `CANCELLED`). `place_order` is blocked unless an unexpired preview exists and the user explicitly approved it (plus explicit high-value confirmation > ₹2,000).
- **Streaming:** `POST /api/chat/stream` emits real SSE frames (`conversation_started`, `tool_started`, `tool_completed`, `assistant_delta`, `assistant_message`, `error`, `done`).

## 10. Deployment Architecture

- **Frontend (`frontend/`):** Deployed on **Vercel** (`https://genie-ai-food-ordering.vercel.app`) using Next.js 15 App Router with an HttpOnly `SameSite=Lax; Secure` BFF proxy (`BACKEND_API_BASE_URL`, `COOKIE_SECURE=true`), live cross-tab auto-sync (`BroadcastChannel` + visibility-aware polling), and `/api/health` cold-start warmup.
- **Commerce Backend + Remote MCP Server (`backend/`):** Deployed as a single **Render** Web Service (`https://genie-backend-a42e.onrender.com`, MCP at `/mcp`) running `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` (`--workers 1` keeps MCP Streamable HTTP session state consistent in-process).
- **Database:** **Neon PostgreSQL** with TLS (`?sslmode=require`), Alembic migrations (14 tables: 10 core commerce/auth tables + `conversations`, `conversation_messages`, `group_orders`, and `group_order_items`), and idempotent seeding from canonical `data/seed/restaurants.json` and `data/seed/dishes.json`.
- **Same-City Delivery & Auto-Progressing Simulator:** Cross-city restaurants are marked `deliverable_to_user=false` (omitting cross-city ETAs and rejecting cart/preview/place with `409 outside_delivery_area`). Orders automatically advance along `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` at 10% / 25% / 65% / 100% of `eta_minutes` on read/track.
- **Good-to-Have & Bonus Extensions:** Per-user preference memory (`GET /api/profile/memory`, G2), live active-order banner inside `/chat` (G3), browser-native Web Speech API voice ordering (`EN`/`हि` mic + speaker), Hinglish & Devanagari Hindi intent parsing & replies, IST time-of-day & Open-Meteo weather suggestions, shared-link Group Orders (`/group/[code]`), and one-tap live-revalidated Reorder.

## 11. Key Architectural Trade-offs

| Decision | Choice Made | Why & Trade-off |
|---|---|---|
| **Single Render service (`--workers 1`)** | Mount `/mcp` inside FastAPI | Keeps deployment free-tier simple and avoids separate service cold starts; limits horizontal scaling until MCP sessions move to Redis. |
| **Live sync strategy** | `BroadcastChannel` + throttled focus + visibility-aware polling | Instant cross-tab sync with zero idle server cost; slightly less immediate than WebSockets for separate-device group orders (15s poll while visible). |
| **Single-restaurant cart** | Reject cross-restaurant additions (`409`) | Matches real delivery economics (one driver, one ETA, clean subtotal + delivery fee); users must clear cart to switch restaurants. |
| **Same-city delivery rule** | Reject cross-city orders (`409 outside_delivery_area`) | Eliminates unrealistic inter-city ETAs (e.g., 2,792 min); cross-city restaurants remain browsable for menu exploration. |
| **Auto-progressing order simulator** | Deterministic ETA-based milestones computed on read/track | Demo orders naturally reach `DELIVERED` without needing background cron workers on Render Free; clearly labeled as simulated. |
| **Voice ordering & weather** | Browser Web Speech API + Open-Meteo free API | Zero paid API keys or extra server latency; speech accuracy/support depends on Chrome/Edge, and weather falls back gracefully to `None`. |
| **Evaluation database** | Ephemeral SQLite WAL seeded from canonical JSON | Zero pollution of production Neon records and deterministic `12:30 IST` repeatability; PostgreSQL-specific constraints are covered separately by live Neon tests. |
