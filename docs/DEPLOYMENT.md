# Genie Production Deployment Guide & Security Checklist

> **Do not commit real secrets, tokens, passwords, or `.env` files.**
> Configure every deployment-specific secret in Render / Vercel dashboards.

## 1. Verified Deployment Architecture

| Component | Platform | Entrypoint / Mount |
|---|---|---|
| Frontend (`Next.js 15.3.8` App Router + BFF proxy) | **Vercel** (Root Dir: `frontend`) | `npm run build` |
| Commerce API (`/api/*`) + AI Agent (`/api/chat/*`) | **Render** (Single Web Service, Root Dir: `backend`) | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Remote MCP Server (`/mcp`, Streamable HTTP) | **Same Render service** (`app/main.py` mounts `FastMCP` at `/mcp`) | Shared FastAPI lifespan & SQLAlchemy pool |
| Database | **Neon PostgreSQL 18.x** (`sslmode=require`) | Existing seeded DB (120 restaurants, 3,000 dishes) |
| AI Model | **Google Gemini API** | `gemini-3.5-flash-lite` |

### Why One Render Service (Not Two)
In `backend/app/main.py`, `FastMCP`'s Streamable HTTP ASGI app is mounted directly at exact path `/mcp` inside the FastAPI application, sharing:
- the FastAPI `lifespan` (`mcp_server.session_manager.run()`),
- the SQLAlchemy engine and session factory (`open_mcp_db_session()`),
- `GenieTokenVerifier` JWT verification and all commerce services.

There is no separate standalone MCP server entrypoint (`mcp_server_host` / `mcp_server_port` in `Settings` are unused placeholders). Running both in one service avoids duplicate database pools and extra network hops.

> **Important Worker Constraint:** `FastMCP` runs with `stateless_http=False` (in-memory session IDs per process). Run Uvicorn with **`--workers 1`** and a **single instance** unless you switch to stateless HTTP or add sticky sessions / a shared session store.

---

## 2. Environment Variable Matrix

### Render (`genie-backend` — serves Backend API, AI Agent, and `/mcp`)

| Variable | Service Scope | Secret? | Production Value / Format |
|---|---|---|---|
| `APP_ENV` | Backend + Agent + MCP | No | `production` |
| `DEBUG` | Backend + Agent + MCP | No | `false` (startup fails if `true`) |
| `DATABASE_URL` | Backend + MCP | **YES** | `postgresql+psycopg://<user>:<pass>@<neon-host>:5432/<db>?sslmode=require` |
| `JWT_SECRET_KEY` | Backend + MCP | **YES** | Random string ≥ 32 chars (generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"`) |
| `GEMINI_API_KEY` | AI Agent | **YES** | Google Gemini API key |
| `GEMINI_MODEL` | AI Agent | No | `gemini-3.5-flash-lite` |
| `CORS_ORIGINS` | Backend + MCP (`allowed_origins`) | No | Exact HTTPS Vercel origin(s), comma-separated (no `*`, no `localhost`, no `http://`) |
| `MCP_ALLOWED_HOSTS` | MCP (`TransportSecuritySettings`) | No | `<your-render-host>.onrender.com` (no scheme; add `127.0.0.1:*` **only** if `MCP_SERVER_URL` uses loopback) |
| `COMMERCE_API_BASE_URL` | MCP (`AuthSettings.issuer_url` / `resource_server_url`) | No | `https://<your-render-host>.onrender.com` (no trailing slash) |
| `MCP_SERVER_URL` | AI Agent (MCP client target) | No | `https://<your-render-host>.onrender.com/mcp` (or `http://127.0.0.1:$PORT/mcp` for loopback inside the same container) |
| `GENIE_MAX_TOOL_ITERATIONS` | AI Agent | No | `8` |
| `GENIE_REQUEST_TIMEOUT_SECONDS` | AI Agent | No | `30` |
| `GENIE_MAX_HISTORY_MESSAGES` | AI Agent | No | `20` |

### Vercel (`frontend` — Root Directory: `frontend`)

| Variable | Secret? | Production Value / Format |
|---|---|---|
| `BACKEND_API_BASE_URL` | Server-only | `https://<your-render-host>.onrender.com/api` (no trailing slash) |
| `NEXT_PUBLIC_API_BASE_URL` | Public (safe path) | `/api/proxy` (browser calls Next.js BFF, never exposes backend secrets) |
| `COOKIE_SECURE` | Server-only | `true` (forces `Secure` flag on `genie_session` cookie over HTTPS) |

Verify before deploying that **no** `NEXT_PUBLIC_*` variable holds a database URL, JWT secret, Gemini API key, or bearer token.

---

## 3. Safe Neon PostgreSQL Migration Procedure

**Never** drop tables, recreate the database, reset Alembic history, or re-run destructive seed scripts against production Neon.

Current canonical seeded state:
- Alembic head: `3d8ccb90fbb2` (`d66a6093941a` → `545384b91340` → `3d8ccb90fbb2`)
- Seeded catalog: `120` restaurants (`R001`–`R120`), `3,000` dishes (`D0001`–`D3000`)

### Exact Migration Commands (run from `backend/`)

```bash
# 1. Inspect current applied revision (read-only)
alembic current

# 2. Preview pending SQL without mutating the database (optional safety check)
alembic upgrade head --sql

# 3. Apply pending migrations safely (idempotent)
alembic upgrade head
```

- On **Render paid plans**, `render.yaml` runs `preDeployCommand: alembic upgrade head` automatically before switching traffic.
- On **Render Free**, `preDeployCommand` is unavailable; run `alembic upgrade head` from a trusted machine with `DATABASE_URL` set in your environment before deploying new schema changes.

---

## 4. Production Security & Rate-Limiting Checklist

- [ ] `APP_ENV=production` and `DEBUG=false`.
- [ ] `DATABASE_URL` enforces TLS (`sslmode=require`).
- [ ] `JWT_SECRET_KEY` is freshly generated (≥ 32 chars, ideally 64+ chars), not reused from dev.
- [ ] `CORS_ORIGINS` contains only exact HTTPS Vercel origin(s) — enforced by `Settings` validator (rejects `*`, `localhost`/`127.0.0.1`, and `http://`).
- [ ] `MCP_ALLOWED_HOSTS` restricts accepted `Host` headers to the deployed Render domain (prevents DNS rebinding attacks).
- [ ] Vercel sets `COOKIE_SECURE=true` (`HttpOnly; SameSite=Lax; Secure` on `genie_session`).
- [ ] Frontend security headers active from `frontend/next.config.ts` (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`).
- [ ] No `.env`, `.env.local`, credentials, or local DBs tracked in Git.
- [ ] `POST /api/eval/token` abuse protection configured before public launch (see below).

### Rate-Limiting & Gemini Quota Protection Strategy

FastAPI currently does **not** ship built-in HTTP rate-limiting middleware. Before exposing Genie publicly, protect critical endpoints at the edge (Cloudflare Free/Pro DNS proxy in front of Render, or Vercel Firewall / Render WAF):

| Endpoint | Recommended Edge Limit | Purpose |
|---|---|---|
| `POST /api/auth/login` | `10 req / min / IP` | Brute-force credential protection |
| `POST /api/auth/signup` | `5 req / min / IP` | Account spam protection |
| `POST /api/eval/token` | `5 req / min / IP` (plus `50 / day` cap or disable/gate outside hackathon eval window) | Prevent unauthenticated user-table growth & downstream Gemini abuse |
| `POST /api/chat`, `POST /api/chat/stream` | `15 req / min / IP` (plus daily token budget) | Protect Gemini API quota and cost |
| `/mcp` | `60 req / min / IP` | Allow MCP client tool bursts while blocking floods |

Additional **Gemini API quota protection**:
1. Set a hard **monthly spend cap / quota alert** in Google AI Studio / Google Cloud Console for the production `GEMINI_API_KEY`.
2. Rotate/restrict the production key separately from local dev keys.
3. Keep `GENIE_MAX_TOOL_ITERATIONS=8` and `GENIE_REQUEST_TIMEOUT_SECONDS=30` to bound per-turn token consumption.
4. For multi-instance scaling later, add Redis-backed per-user rate limiting (e.g., `slowapi` + Upstash Redis).

---

## 5. Post-Deploy Smoke Checks (Replace Placeholders)

```bash
# 1. Backend liveness & DB readiness
curl -sf https://<render-host>/health
curl -sf https://<render-host>/health/db

# 2. Verify unauthenticated /mcp is rejected (expect HTTP 401)
curl -i -X POST https://<render-host>/mcp -H "Content-Type: application/json" -d '{}'

# 3. Verify frontend headers & SSR
curl -I https://<vercel-host>/login

# 4. Verify CORS rejects unauthorized origin (no Access-Control-Allow-Origin echoed)
curl -i -X OPTIONS https://<render-host>/api/restaurants \
  -H "Origin: https://evil.example" \
  -H "Access-Control-Request-Method: GET"
```
