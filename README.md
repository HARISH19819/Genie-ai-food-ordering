# Genie — AI-Powered Food Ordering Platform

Genie is an AI-powered food ordering platform built for the **India AI Open 2026** hackathon by AccioJob. It pairs a **Next.js** storefront, a **FastAPI + PostgreSQL** authoritative commerce backend, and an authenticated **MCP Streamable HTTP** server, with **Gemini API** agent orchestration added in a subsequent phase.

> **Current status:** **Phase 1 — Foundation, Dataset Analysis & System Architecture** (completed). Commerce business routes, MCP tools, and the Gemini agent are intentionally deferred to Phases 2 and 3.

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

## Environment Variables

Copy `.env.example` to `.env` and fill in your local values before running the backend against PostgreSQL:

```powershell
Copy-Item .env.example .env
```

Never commit `.env` or real secrets. Key variables include `DATABASE_URL`, `JWT_SECRET_KEY`, `ORDER_CONFIRMATION_TTL_SECONDS`, `HIGH_VALUE_ORDER_THRESHOLD_INR`, `COMMERCE_API_BASE_URL`, `GEMINI_API_KEY`, and `NEXT_PUBLIC_API_BASE_URL`.

## Local Setup & Commands (Phase 1)

```powershell
# 1. Create and activate Python 3.12 virtual environment
py -3.12 -m venv backend/.venv
backend\.venv\Scripts\Activate.ps1

# 2. Install backend dependencies
pip install -r backend/requirements.txt

# 3. Run Phase 1 automated validation tests
cd backend
pytest

# 4. Run FastAPI foundation server (GET /health)
uvicorn app.main:app --reload --port 8000

# 5. Verify Alembic configuration & generate first migration (requires PostgreSQL)
alembic heads
alembic revision --autogenerate -m "initial_schema"
alembic upgrade head
```

## Planned Execution Phases

1. **Phase 1 (Current):** Monorepo structure, dataset inspection & report, normalized SQLAlchemy schema (10 tables), Alembic setup, Pydantic API contracts, environment config, documentation, and schema/config tests.
2. **Phase 2:** Database seeding script (canonical JSON), auth & `/api/eval/token`, commerce API endpoints, business-rule enforcement, order confirmation lifecycle, and authenticated `/mcp` Streamable HTTP server with all 8 tools.
3. **Phase 3:** Gemini AI agent orchestration with prompt-injection defenses and Next.js storefront + chat UI.
4. **Phase 4:** End-to-end evaluation suite against `intents.json` (≥ 25/40 intents), security tests, and deployment to Vercel, Render, and Neon PostgreSQL.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full system design.
