# JAVANA AI TRADING SYSTEM — PROFESSIONAL V2

JAVANA is a responsive market-analysis and **paper-signal** dashboard. The mobile-first visual system follows the supplied neon blue / gold reference: centered crowned AI robot, twin status panels, four metric cards, three market controls, strategy cards, latest-signal feed, and five bottom navigation destinations.

> **Safety:** Paper Only. This project does not place live orders and does not promise profitable predictions. The UI shows no fabricated signal history or performance metrics. The analysis engine currently keeps publication fail-closed until its news validation provider is connected.

## Stack

- React 18 + TypeScript + Vite frontend
- Node.js + Express backend
- Binance USDⓈ-M Futures public market data
- Supabase Auth, Postgres, RLS and Realtime
- Existing PostgreSQL persistence for the market-analysis service

## Run locally

Requirements: Node.js 20+, npm 10+.

1. Copy `frontend/.env.example` to `frontend/.env.local` and set the public project values:
   - `VITE_API_BASE_URL`
   - `VITE_SUPABASE_URL`
   - `VITE_SUPABASE_PUBLISHABLE_KEY`
2. Copy root `.env.example` to `.env` and configure the backend `DATABASE_URL`, Binance endpoint and CORS origin.
3. Install dependencies: `npm install`.
4. Start API: `npm run dev`.
5. Start frontend: `npm run dev:web`.
6. Validate: `npm run typecheck`, `npm test`, `npm run build`.

The Supabase browser client uses only the publishable key. Never put a Supabase service-role or secret key in any `VITE_*` variable.

## Supabase setup

The linked Supabase project already has the JAVANA V2 tables provisioned. For a fresh project, run these scripts in order in the Supabase SQL Editor:

1. `supabase/schema.sql`
2. `supabase/policies.sql` (the schema file also contains the same idempotent policy definitions)

Tables: `profiles`, `users_settings`, `signals`, `signal_history`, `strategies`, `market_status`, `trading_statistics`, `notifications`, `subscriptions`, and `system_logs`.

RLS is enabled. User-owned rows are isolated by `auth.uid()`; admin-only access checks trusted `app_metadata.role = 'admin'`. Never use user-editable metadata to grant admin access. The dashboard seeds three personal strategy defaults after a user signs in and stores market / strategy switches in `users_settings`. Signal and history tables remain empty until a trusted signal publisher writes validated records.

Realtime is enabled for `signals` and `signal_history`.

## Deploy

### Render

The root `render.yaml` defines the API and static frontend. Set backend secrets in Render; keep database credentials and any provider secret server-side. The frontend build receives only the public Supabase URL and publishable key.

### GitHub Pages

The workflow `.github/workflows/javana-pages.yml` builds `frontend/dist` and deploys it to Pages. In repository Settings → Pages, choose **GitHub Actions** as the build and deployment source. The configured API base URL points to the Render API service.

## Dashboard behavior

- Market status is determined by a real Binance one-minute candle request and its timestamp, not by a decorative online label.
- API health and market freshness are separate states.
- Signal cards and performance figures are sourced from the signed-in user's Supabase records only.
- The market switches and strategy switches persist to the signed-in user's database row.
- Login and registration use Supabase Auth.
- The bottom navigation opens Dashboard, Live Signals, Signal History, Performance Analytics and Profile / Settings.

## Known implementation boundaries

- Options and retail Forex providers are not connected in this Binance-futures deployment. Their controls are stored as preferences only; they do not start an external feed.
- The current backend analysis route deliberately blocks signal approval while the real economic-news provider is unavailable.
- The dashboard does not yet provide a fully featured billing/subscription workflow, user administration UI, or server-side signal outcome resolver. Those must be implemented before treating the product as a complete commercial trading platform.
- Validate every strategy in forward paper trading. No result is guaranteed; do not use these outputs as instructions to trade real money.
