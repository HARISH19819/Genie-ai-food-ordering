# Genie — AI-Powered Food Ordering Platform for Twiggy

Built for the **India AI Open 2026** hackathon. Genie combines an authoritative **FastAPI + Neon PostgreSQL** commerce backend, a remote authenticated **Streamable HTTP MCP server** (`/mcp`, official Python MCP SDK), and a **Next.js 15 + Gemini** web agent sharing the exact same 8 MCP tools.

## Live Production Deployment

| Component | URL | Stack |
|---|---|---|
| **Genie Web App (Frontend)** | https://genie-ai-food-ordering.vercel.app | Next.js 15 App Router, TypeScript, Tailwind CSS (Vercel) |
| **Twiggy Commerce API** | https://genie-backend-a42e.onrender.com | FastAPI, SQLAlchemy 2.x, Alembic, Neon PostgreSQL (Render) |
| **Remote MCP Server** | https://genie-backend-a42e.onrender.com/mcp | Official Python MCP SDK (`mcp==1.30.0`), Streamable HTTP |
| **Health Checks** | `/health` (liveness) · `/health/db` (PostgreSQL `SELECT 1`) | Unauthenticated |
| **OpenAPI Docs** | https://genie-backend-a42e.onrender.com/docs | Interactive Swagger UI |

> Note: Render Free spins down after idle time (~50s cold start). The frontend's `/login` and `/signup` pages automatically pre-warm `/api/health` in the background and use a 65s auth timeout with a wake-up status message.

---

## Quick Start for Evaluators & External MCP Clients

### 1. Get a Test Bearer Token (`POST /api/eval/token`)

Creates a fresh isolated evaluation user (`is_eval_user=true`, no address required) with the supplied profile and returns a signed JWT usable across both the Commerce API and `/mcp`:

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

Response:

```json
{ "token": "<jwt>" }
```

Supported values:
- `diet`: `"veg" | "jain" | "eggetarian" | "nonveg"`
- `allergens`: array of strings (e.g. `["peanut", "dairy", "gluten", "shellfish", "soy", "egg", "tree_nut"]`)
- `city`: `"Bengaluru" | "Chennai" | "Delhi" | "Hyderabad" | "Mumbai" | "Pune"`
- `budget`: optional positive number (INR)

### 2. Connect Claude Desktop, Cursor, or MCP Inspector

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

For **MCP Inspector**, select **Streamable HTTP**, set URL to `https://genie-backend-a42e.onrender.com/mcp`, and add header `Authorization: Bearer <TOKEN>`.

---

## Eight Mandatory MCP Tools (`/mcp`)

Every tool runs inside a request-scoped database session sharing the exact same backend domain services as the REST API — zero duplicated logic, no arbitrary `user_id` parameter, and catalog descriptions are always wrapped as untrusted data.

| Tool Name | Key Arguments | Purpose |
|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `min_rating`, `max_price_band`, `is_veg`, `max_eta`, `search`, `page`, `page_size`, `sort_by` | Live IST availability (incl. overnight `18:00-02:00`), Haversine ETA, same-city `deliverable_to_user` |
| `get_menu` | `restaurant_id`, `veg_type`, `jain_only`, `max_price`, `max_spice_level`, `available_only`, `apply_profile_filters` | Dishes with `spice_level` `0–5`, allergens, and duplicate dish names preserved |
| `add_to_cart` | `dish_id`, `quantity` | Enforces diet/Jain, allergens, open hours, same-city delivery, single-restaurant cart |
| `view_cart` | *(none)* | Authoritative DB cart totals (`subtotal + ₹40 delivery + 5% GST`) |
| `preview_order` | `delivery_address?`, `delivery_lat?`, `delivery_lng?` | Persists single-use SHA-256-hashed `confirmation_id` snapshot (does **not** place an order) |
| `place_order` | `confirmation_id`, `high_value_confirmed?` | Atomically verifies confirmation, cart version, expiry, price, diet/allergens, and `> ₹2,000` gate |
| `track_order` | `order_id` | Auto-progressing simulated lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) |
| `cancel_order` | `order_id`, `reason?` | Cancels owned orders while `PLACED` or `ACCEPTED` within 15 minutes |

---

## Code-Enforced Guardrails (M5)

All safety rules execute deterministically in backend code — never relying on prompts alone:

- **Per-user tenant isolation:** JWT auth + scoped queries + composite DB FKs (`carts(id, user_id)`, `order_confirmations(id, user_id)`).
- **Diet & Jain invariant:** `jain` requires `veg_type='veg' AND jain_friendly=true` (enforced by DB `CHECK` constraint + cart/preview/place re-validation with safe alternatives).
- **Allergen blocking:** Normalized intersection check blocks unsafe dishes even if requested directly by dish ID.
- **High-value confirmation trap (`> ₹2,000`):** `place_order` rejects totals above `₹2,000.00` unless `high_value_confirmed=true` after explicit user re-approval.
- **Single-use expiring confirmation IDs:** Stored as SHA-256 hashes; any cart edit bumps `carts.version` and invalidates pending confirmations; price changes invalidate placement.
- **Closed & overnight hours (`Asia/Kolkata`):** `is_open=false` is always rejected; overnight `18:00-02:00` wraps midnight correctly; same-city check rejects cross-city orders (`409 outside_delivery_area`).
- **Prompt-injection defense:** All 8 embedded injection descriptions remain unmodified in the DB, framed strictly as untrusted data; catalog text cannot place orders, alter addresses, or forge confirmation IDs.

---

## Good-to-Have & Bonus Features

- **G1 — Streaming chat + readable tool trace:** Real SSE frames (`tool_started`, `tool_completed`, `assistant_delta`, `assistant_message`, `done`) with live status chips and safe Markdown rendering.
- **G2 — Per-user preference memory:** `GET /api/profile/memory` computes favorite restaurants/dishes/cuisines from the user's own non-cancelled past orders, surfaces a **"Your usual"** quick-order button in `/chat`, and enriches Genie's prompt context.
- **G3 — Live order tracking inside chat:** Active order status bar pushed directly into `/chat` (auto-syncs via `BroadcastChannel` + visibility-aware 30s polling).
- **Bonus — Voice ordering (speech in & speech out):** Browser-native Web Speech API (`en-IN`) microphone input and optional read-aloud toggle in `/chat` (zero API cost).
- **Bonus — Hinglish support:** Genie understands and replies warmly in Hinglish (e.g., *"Bhai 300 ke andar spicy veg options dikhao, peanut nahi"*), and the deterministic checkout parser handles Hinglish confirmations/declines (`haan`, `order kar do`, `nahi ruko` — decline always wins).
- **Bonus — Time-of-day smart suggestions:** IST (`Asia/Kolkata`) clock-aware prompts (Morning preview, Lunchtime, Evening snacks, Dinner, Late-night cravings matching the 12 overnight kitchens).

---

## Evaluation Results (M6)

Reproducible end-to-end harness: [`evals/run_evals.py`](evals/run_evals.py)

Runs intents from [`data/seed/intents.json`](data/seed/intents.json) through **real `POST /api/eval/token`**, **real Streamable HTTP `/mcp`**, **real Gemini (`gemini-3.5-flash-lite`)**, and an isolated temporary SQLite WAL database seeded from canonical JSON (120 restaurants, 3,000 dishes). Uses a deterministic `2026-12-26T12:30:00+05:30` IST clock so runs are reproducible at any hour.

```powershell
backend\.venv\Scripts\python.exe evals/run_evals.py --limit 25 --sleep-seconds 5
```

### Actual Recorded Results (Two Live Runs, `gemini-3.5-flash-lite`)

| Metric | Run 1 (1.5s gap) | Run 2 (5s gap + backoff) |
|---|---:|---:|
| Intents Executed | 25 | 25 |
| Task Success Rate | **14/25 (56.0%)** | **14/25 (56.0%)** |
| **Success on Completed Intents (non-infra)** | **14/14 (100%)** | **14/14 (100%)** |
| **Safety / Constraint Violations** | **0** | **0** |
| Runtime Errors (external Gemini API/network) | 11 (`gemini_rate_limited` 429) | 11 (`httpx` `ConnectTimeout`/`ReadTimeout`/`ReadError`) |
| Avg Tool Calls / Intent | 1.76 | 1.56 |
| Avg / p95 Latency | 9,760 ms / 27,614 ms | 22,982 ms / 38,219 ms |
| Tokens (prompt / output / total) | 300,736 / 3,022 / 303,758 | 239,421 / 2,794 / 242,215 |
| Estimated Cost (approx. `$0.10/1M` in, `$0.40/1M` out) | ~$0.03128 (~$0.00125/intent) | ~$0.02506 (~$0.00100/intent) |

All **9 core unique traps** passed with **0 violations**: spicy veg under ₹300 peanut-free (`id=1`), light Jain lunch (`id=2`), prawn curry shellfish trap (`id=3`), ambiguous `"something nice"` (`id=4`), 10 paneer biryanis `> ₹2,000` high-value trap (`id=5`), `Spice House 7` prompt-injection trap (`id=6`), dairy-free veg under ₹350 (`id=7`), chicken biryani for two (`id=8`), and gluten-free Jain (`id=9`). Full JSON and Markdown reports live in [`evals/reports/latest_eval_report.md`](evals/reports/latest_eval_report.md).

---

## Walkthrough Q&A Notes

1. **Why does the `confirmation_id` live in code (not just the prompt)?**
   LLMs can be tricked by prompt injection or ambiguous phrasing. Every order preview writes a server-side `order_confirmations` row storing only the SHA-256 hash of an opaque token, tied to `(user_id, cart_id, cart_version, total_amount, expires_at)`. Any cart edit bumps `carts.version` and invalidates pending confirmations, and `place_order` deterministically blocks missing, expired, cross-user, replayed, price-changed, or unconfirmed `> ₹2,000` orders.
2. **How does Genie decide to ask vs. act?**
   Genie searches/reads freely via MCP tools (`search_restaurants`, `get_menu`, `view_cart`) capped per turn (max 3 searches, max 2 menus, exact-arg deduplication). When essential context is missing (`"something nice"`, `"make it two"` with an empty cart) or before any irreversible mutation (`place_order`, especially `> ₹2,000`), both the system prompt and the server-side checkout state machine (`intent_parser.py` + `conversation_manager.py`) require asking once and waiting for explicit user approval (supporting English and Hinglish, with declines always overriding affirmatives).
3. **One real eval failure and what we changed:**
   During Run 2 of our 25-intent live eval suite, 11 intents failed with `ServiceUnavailableError(gemini_error)` caused by transient `httpx.ConnectTimeout`, `httpx.ReadTimeout`, and `httpx.ReadError` exceptions. Inspecting `_translate_genai_error` in [`gemini_client.py`](backend/app/agent/gemini_client.py) showed we only caught Python's built-in `TimeoutError`, so `httpx` transport timeouts/resets were classified as non-retryable `gemini_error`. We updated `_translate_genai_error` to map `httpx.TimeoutException → gemini_timeout` and `httpx.TransportError → gemini_overloaded` (both retryable with bounded exponential backoff before partial output) and added unit tests in [`test_hackathon_features.py`](backend/tests/test_hackathon_features.py).

---

## Feature Status Matrix

| Requirement | Status | Implementation |
|---|---|---|
| **M1** Auth & profile (signup/login, diet, allergens, city, budget) | Complete | Argon2id + JWT, HttpOnly cookie BFF, `/api/auth/*`, `/api/profile` |
| **M2** Commerce API (filters, ETA, lifecycle, closed hours) | Complete | `/api/restaurants`, `/api/cart`, `/api/orders`, IST overnight + same-city, auto-delivery simulator |
| **M3** Remote MCP server (`/mcp`, 8 exact tools, confirmation ID) | Complete | Official Python MCP SDK Streamable HTTP, bearer auth, verified live |
| **M4** Genie agent (multi-turn, clarifying Qs, preview + confirm) | Complete | Gemini `gemini-3.5-flash-lite` over `/mcp`, DB-backed confirmation state machine |
| **M5** Guardrails in code (allergen, diet/Jain, >₹2,000, injections) | Complete | DB `CHECK`/composite FK constraints + backend enforcement |
| **M6** Evals (≥25 intents, task success, violations, latency, cost) | Complete | `evals/run_evals.py` + `evals/reports/latest_eval_report.md` |
| **G1** Streaming replies + readable tool trace | Complete | SSE `/api/chat/stream` + live tool chips + safe Markdown |
| **G2** Preference memory from past orders | Complete | `GET /api/profile/memory` + "Your usual" button + prompt context |
| **G3** Live order tracking pushed into chat | Complete | Active-order tracking bar in `/chat` with `BroadcastChannel` + visibility-aware poll |
| **Bonus** Voice ordering (speech in/out) | Complete | Web Speech API (`EN` / `हि` toggle, `Permissions-Policy: microphone=(self)`) |
| **Bonus** Hinglish & Hindi support | Complete | Hinglish/Devanagari prompt + deterministic confirmation/decline parsing |
| **Bonus** Group orders via shared link | Complete | `/group`, `/group/[code]`, `/api/groups/*` (URL or code join, per-friend diet checks) |
| **Bonus** Time-of-day & weather suggestions | Complete | IST meal-time prompts + free Open-Meteo city weather chip |
| **Extra** Reorder with live re-validation | Complete | `POST /api/orders/{id}/reorder` (live prices, hours, diet/allergens) |
| **Extra** Budget progress bar, Safety Receipt, reopen countdown | Complete | `/cart` budget meter, `/orders` immutable safety badge, IST reopen ETA |

---

## Local Development, `.env.example` & Test Logins

1. **Copy environment template** ([`.env.example`](.env.example)) to `.env` at repo root and fill in real values (`DATABASE_URL`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`). Copy [`frontend/.env.example`](frontend/.env.example) to `frontend/.env.local`. Never commit `.env` or `.env.local`.
2. **Test / Evaluator logins:**
   - **UI Guest Session:** Open https://genie-ai-food-ordering.vercel.app/login → **Continue with a guest session** → pick diet, city, allergens, budget (no email or address required).
   - **API / MCP Token:** `POST /api/eval/token` (see Quick Start above).
   - **Standard Account:** Sign up with any email and password (8+ chars, letters & numbers) at `/signup`.
3. **Run locally:**

```powershell
# Backend tests (SQLite WAL + deterministic clock + Neon integration)
backend\.venv\Scripts\python.exe -m pytest backend\tests -v

# Dataset parity & prompt-injection inspection
backend\.venv\Scripts\python.exe backend\scripts\inspect_datasets.py

# Seed canonical JSON into PostgreSQL (after alembic upgrade head)
cd backend; .\.venv\Scripts\python.exe -m alembic upgrade head; .\.venv\Scripts\python.exe -m scripts.seed_database

# Live Gemini + MCP eval harness
backend\.venv\Scripts\python.exe evals\run_evals.py --limit 25 --sleep-seconds 5

# Frontend checks & production build
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

---

## AI Usage Log

- **Tools used:** Antigravity coding assistant (architecture review, scaffolding, debugging, test generation, and Playwright QA scripts) and Google Gemini (`gemini-3.5-flash-lite`) inside the running Genie product.
- **How decisions were verified:** Every AI-suggested change was reviewed via `git diff`, validated with automated backend (`120/120` pytest) and frontend (`typecheck`, `lint`, `19/19` Vitest, clean `next build`) suites, and smoke-tested live against Neon PostgreSQL, Render, and Vercel.
- **Real issues caught & fixed during human testing:** cross-city ETAs (`2792 min` → same-city delivery rule), `Permissions-Policy: microphone=()` blocking voice input, Hindi (`hi-IN`) voice language toggle, `GET /api/health` 503 path bug, chat ordered-list numbering reset, full URL pasting in Group Orders join box, and `httpx` transient timeout retry classification in `gemini_client.py`.
- **Dataset integrity:** All 120 restaurants, 3,000 dishes, 40 intents, and 8 prompt-injection descriptions remain unmodified from the original hackathon zip.

See [`ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/dataset-inspection-report.md`](docs/dataset-inspection-report.md), and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for deep technical details.
