# Production Setup and Operations Record

> Deployment operator's record. Hosted settings are not all observable from source.
> See [release handoff](FINAL_TECHNICAL_REVIEW.md#release-handoff-for-gemini) before changing an image.

## Service Topology

| Component | Platform | Identifier / Endpoint | Region |
|---|---|---|---|
| Public Repository | GitHub | `https://github.com/YADAV1825/talentscope` | Public (`main`) |
| Backend Service | Railway (`talentscope-api`) | `https://talentscope-api-production.up.railway.app` | `iad` (US East) |
| Frontend Hosting | Vercel (`talentscope`) | `https://talentscope-three.vercel.app` | Global Edge + `iad1` |
| PostgreSQL Database | Supabase (`talentscope`) | `us-east-1` (`Supavisor Session Mode`, port `5432`) | `us-east-1` |
| Authentication | Clerk (`TalentScope` Dev) | Issuer `https://stirring-oyster-649.clerk.accounts.dev` | Managed |
| Model Gateway | Token Harbor | `https://tokenharbor.ai/v1` (`deepseek-v4.1-flash:free`) | Managed |

---

## Database Provisioning & Migration Status (Supabase)

- **Applied Schema Migration:** `database/migrations/001_runs.sql` (`talent`, `talent_graph` schemas; `talent.runs` metadata projection table with Row Level Security enabled).
- **LangGraph Checkpointer & Store Initialization:** Verified `talent_graph.checkpoints`, `talent_graph.checkpoint_blobs`, `talent_graph.checkpoint_writes`, `talent_graph.checkpoint_migrations`, `talent_graph.store`, and `talent_graph.store_migrations` via `PostgresSaver.setup()` and `PostgresStore.setup()`.
- **Least-Privilege Role & Security Hardening:**
  - Created dedicated application role `talent_app` owning schemas `talent` and `talent_graph` and all tables therein (`PUBLIC`, `anon`, and `authenticated` privileges revoked on both schemas and all tables).
  - Row Level Security (`ENABLE ROW LEVEL SECURITY`) is active on `talent.runs` and all 6 `talent_graph.*` tables. Since no PostgREST policies exist for `anon`/`authenticated`, Supabase Security Advisor confirms zero anonymous exposure (`0` critical/warn findings; only expected `INFO rls_enabled_no_policy`).
- **Connection Mode & Advisory Lease:**
  - Direct Supabase host (`db.*.supabase.co`) resolves to IPv6 only; Railway backend uses IPv4 Supavisor **Session Mode** (`pooler.supabase.com:5432`) which preserves `SET search_path TO talent_graph`, prepared statements/session parameters, and PostgreSQL session advisory lock `884314108`.
  - Keepalives (`keepalives=1`, `keepalives_idle=30`, `keepalives_interval=10`, `keepalives_count=3`), `ConnectionPool.check_connection` (`max_idle=120`, `max_lifetime=600`), and bounded writer-lease reacquisition (`_reacquire_lease`) recover automatically from transient Supavisor pooler restarts (`AdminShutdown`) while failing closed (`503`) if another writer holds lock `884314108`.

---

## Backend Deployment & Rolling Lease Handoff (Railway)

- **Build & delivery:** GitHub Actions (`.github/workflows/ci.yml`) runs Ruff, offline `pytest`, Biome, TypeScript and Vite. A successful push to `main` publishes GHCR `latest` and a commit-SHA tag. CI does not select the Railway image. Pin the intended `ghcr.io/yadav1825/talentscope-api:<sha>` and verify its digest. Docker runs `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`.
- **Service Settings:**
  - Single replica (`iad: 1`), `sleepApplication: false`, `overlapSeconds: 0`, `drainingSeconds: 20`, `healthcheckPath: /api/ready`, `healthcheckTimeout: 120`, `restartPolicyType: ON_FAILURE`.
- **Rolling advisory lease handoff (brief waits or failures possible):**
  - Railway keeps the outgoing replica active until the incoming container answers `/api/ready` (`200 OK`), then sends `SIGTERM`. Holding startup indefinitely behind `pg_try_advisory_lock(884314108)` would deadlock deployments.
  - `Repository.start` tries once, then one watcher retries for up to 30s. Run requests wait on a condition (25s wait budget) or return `503`. Only the holder loads snapshots, runs versioned LangGraph setup, prunes and recovers. An initialization error blocks admission (`503`). A closed writer session attempts bounded lock reacquisition and fails closed (`503`) if lock `884314108` cannot be reclaimed. During cutover `/api/ready` may be `200` before acquisition: also check owner-scoped history.
- **Configured Backend Environment Variables (keys only):**
  - `ENVIRONMENT=production`
  - `AUTH_MODE=both`
  - `CLERK_ISSUER=https://stirring-oyster-649.clerk.accounts.dev`
  - `CORS_ORIGINS=["https://talentscope-three.vercel.app"]`
  - `DATABASE_URL` (Supavisor session URI for `talent_app`, secret)
  - `LLM_PROVIDER=tokenharbor`, `LLM_MODEL=deepseek-v4.1-flash:free`, `TOKENHARBOUR_API` (secret)
  - `JOBS_PROVIDER=public` (composite 109-board panel; Adzuna secrets omitted)
  - `GUEST_DAILY=3`, `USER_DAILY=15`, `GLOBAL_DAILY=50`, `STARTS_PER_MINUTE=5`, `EXPIRY_DAYS=14`

---

## Frontend Hosting & Deployment Protection (Vercel)

- **Root Directory:** `frontend/` (`Node 24.x`, Vite SPA).
- **SPA fallback (`frontend/vercel.json`):** Only a rewrite to `/index.html` is configured in this file. The Railway API origin and Clerk publishable key are public by design. The reviewed hosted root returned HSTS; no additional custom response headers are claimed.
- **Deployment Protection:** Vercel SSO protection scoped to `preview` deployments only so the production URL `https://talentscope-three.vercel.app` is publicly accessible to evaluators without Vercel sign-in.
- **Frontend Environment Variables (public browser config):**
  - `VITE_API_BASE=https://talentscope-api-production.up.railway.app`
  - `VITE_AUTH_MODE=both`
  - `VITE_CLERK_PUBLISHABLE_KEY` (Clerk development publishable key; zero backend secrets)

---

## Authentication Configuration (Clerk)

- Dedicated Clerk application (`TalentScope`, development instance) with allowlisted redirect patterns (`https://talentscope-three.vercel.app/*`, `http://localhost:5173/*`).
- Backend verifies RS256 signatures via `CLERK_ISSUER/.well-known/jwks.json`, `iss`, `azp in CORS_ORIGINS`, and rejects `pending` sessions or mixed `Authorization` + `X-Guest-Token` requests (`401`). Mapping network JWKS errors returns `503`.
- **Guest Workspace:** Remains enabled (`AUTH_MODE=both`) with `256-bit` client capability tokens stored in `localStorage` and bounded to `GUEST_DAILY=3` runs/day inside `GLOBAL_DAILY=50`.

---

## Operational Limits & Cost Risks

1. **Public cost controls:** `STARTS_PER_MINUTE=5`, `GUEST_DAILY=3`, `USER_DAILY=15`, `GLOBAL_DAILY=50`, `EXPIRY_DAYS=14`, `max_concurrency=3` per run, ≤2 search expansions, ≤500 admitted tool-result rows/run. Provider HTTP traffic can be much larger. Expiry blocks reads immediately; startup performs physical pruning.
2. **Hosting / Tier Caveats:**
   - Clerk runs on a free Development instance (supports `*.vercel.app` cleanly without a paid custom domain, subject to Clerk dev session limits and development-mode warning banner). Production Clerk instances require a custom DNS domain.
   - Railway Hobby/Trial compute and Supabase Free tier incur ongoing usage beyond free monthly credits or pause after inactivity on unbilled tiers.
   - Token Harbor currently serves `deepseek-v4.1-flash:free` without per-token billing, though gateway rate limits or free-tier policy changes could require switching `LLM_PROVIDER`/`LLM_MODEL` env vars.
