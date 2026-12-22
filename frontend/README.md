# Genie Frontend (Next.js App Router)

Premium, responsive web interface for **Genie — AI-Powered Food Ordering Platform** (India AI Open 2026).

## Architecture

- **Framework:** Next.js 15 (App Router), React 19, TypeScript (strict)
- **Styling:** Tailwind CSS v4, custom design tokens (`#FAF9F6` canvas, `#EA580C` brand saffron), `Plus Jakarta Sans` + `Inter`
- **State:** Zustand (`authStore`, `cartStore`)
- **Icons:** Lucide React
- **Security (BFF Auth Proxy):**
  - JWT access tokens from FastAPI are stored exclusively in an **`HttpOnly`, `SameSite=Lax`** cookie (`genie_session`, `Secure` in production) managed by Next.js server-side route handlers (`/api/auth/*`, `/api/eval/token`).
  - Browser JavaScript never reads or stores the raw JWT.
  - `/api/proxy/[...path]` allows only `profile`, `restaurants`, `cart`, `orders`, and `chat` roots and blocks path traversal.
  - `/api/chat/stream` streams real Server-Sent Events (`text/event-stream`) from FastAPI directly to the browser.

## Environment Variables

Copy `.env.example` to `.env.local`:

```powershell
Copy-Item .env.example .env.local
```

```env
BACKEND_API_BASE_URL=http://localhost:8000/api
NEXT_PUBLIC_API_BASE_URL=/api/proxy
```

Never place Gemini API keys, JWT secrets, or Neon PostgreSQL credentials in frontend env files.

## Commands

```powershell
# Install dependencies
npm install

# Run development server (http://localhost:3000)
npm run dev

# Type check
npm run typecheck

# Lint
npm run lint

# Run unit tests (Vitest)
npm test

# Production build
npm run build
```

## Implemented Pages

- `/login` — Standard email/password login + optional evaluation sandbox (`POST /api/eval/token`)
- `/signup` — Full account registration with city, diet, allergens, budget, and address
- `/` — Hero, AI Genie entry, search, cuisine chips, top-rated restaurants in user's city
- `/discover` — Full filtering (city, cuisine, rating, price band, veg, max ETA, search), sorting & pagination
- `/discover/[restaurantId]` — Real menu with veg/egg/nonveg/jain/spice/allergen badges, filters & add-to-cart with safe alternatives
- `/chat` — Flagship Genie AI assistant with real SSE streaming, live tool activity, conversation history & checkout state badge
- `/cart` — Live cart sync, quantity controls, explicit `POST /api/orders/preview`, high-value (> ₹2,000) confirmation guardrail, real `POST /api/orders`
- `/orders` — Order history, simulated lifecycle stepper (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), and cancellation
- `/profile` — Dietary, allergen, budget, city, and delivery address management
