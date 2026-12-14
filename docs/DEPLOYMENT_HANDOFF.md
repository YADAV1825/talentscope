# Infrastructure handoff

**Existing deployment:** use [Production setup](PRODUCTION_SETUP.md) and the
[candidate release checklist](FINAL_TECHNICAL_REVIEW.md#release-handoff-for-gemini).
The reference sequence below is for recreating the environment, not reprovisioning
existing services. Only `talentscope/` belongs in Git. The candidate supplies the recording.

## Repository and versions

```text
backend/
  app/agent/              graph, state, routing, model prompts/adapters
  app/                    config, API, auth, persistence, runner, tools, postings,
                          schemas, metrics, brief and live sample generator
  tests/                  Python tests, provider doubles and Playwright-only server
  Dockerfile .dockerignore pyproject.toml uv.lock .env.example
frontend/
  src/ public/ e2e/       React app, identity, CSS, Playwright journeys
  package*.json vite.config.ts playwright.config.ts vercel.json .env.example
database/migrations/      versioned application SQL
samples/                  clear-request and ambiguous-request
docs/                     architecture, diagram, decisions, API, testing, interview and demo
README.md WRITEUP.md PRODUCT.md DESIGN.md .impeccable/design.json
```

Use **Python 3.12** (tested 3.12.14), uv 0.12.17, **Node 24** (tested 24.18.0),
npm 11.16.0. Locked stack includes LangGraph 1.3.3, checkpoint-postgres 3.3.0,
LangChain 1.6.0, langchain-openai 1.8.10, FastAPI 0.168.0, Pydantic 2.14.4,
React 19.3.1, Clerk React 6.22.1, TypeScript 7.0.2 and Vite 8.4.3.

## Exact order

1. **Audit locally.** From `backend/` run `uv sync --frozen`, `cp -n .env.example .env`
   on a fresh checkout, then populate only the provider settings. From `frontend/` run
   `npm ci`. Run the [test commands](TESTING.md). Start `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`
   from `backend/` and `npm run dev` from `frontend/`. Check `http://localhost:5173`.
2. **Providers.** Use `TOKENHARBOUR_API` from [Token Harbor](https://tokenharbor.ai/docs/getting-started/quickstart)
   and `JOBS_PROVIDER=public` (template and production, no job API key). On the original workstation `backend/.env`
   is an ignored symlink to the shared private workspace `.env`. Never overwrite it.
   Set the same variables in Railway's secret manager; the symlink does not ship.
   Verify outbound HTTPS to `boards-api.greenhouse.io`, `api.ashbyhq.com`, `api.lever.co`,
   `api.smartrecruiters.com`, the Clerk issuer and `tokenharbor.ai`.
   Check the [Greenhouse API](https://developers.greenhouse.io/job-board.html) and
   employer coverage before the demo. Confirm the configured
   model accepts `bind_tools` and strict `json_schema` via Chat Completions. An alternative
   compatible endpoint is configurable, not certified. Set provider spend caps.
3. **Real samples.** Both live runs are included. To refresh them, run
   `uv run python -m app.samples` in `backend/`. It requires a direct
   Bangalore route, a real Texas pause and non-empty evidence. Inspect both `brief.json`,
   `brief.md`, `conversation.json`, `request.json`, `run-notes.json` and sample READMEs. If rejected, debug the actual
   country, role interpretation or provider error. Never fill in missing evidence manually.
   Check redirects and outputs for sensitive query parameters before publication.
4. **GitHub.** Check `git status --short`, `git ls-files`, history and secret scanning,
   including sample artifacts. Publish this repo root publicly. Verify fresh clone setup.
5. **Reserve origins.** Set up the Vercel project rooted at `frontend` and Railway service
   rooted at `backend`. Obtain stable HTTPS origins before configuring CORS or Clerk.
   Do not use wildcard preview origins. Do not enable public traffic until budgets are set.
6. **Supabase.** Configure persistence as below. Apply SQL before first API boot.
7. **Clerk.** Configure the production frontend origin and sign-in / sign-out redirects
   to the workspace root. Set `AUTH_MODE=both` and `VITE_AUTH_MODE=both` to offer guest
   evaluation alongside signed-in history. Use the Clerk frontend API origin as issuer,
   exactly as in the JWT `iss` claim, with no trailing slash. Confirm session JWTs include
   `sub`, `iat`, `exp`, `nbf`, `sid`, `azp` and standard issuer, without a custom audience.
   `auth.py` verifies RS256 via issuer JWKS, checks authorized party against exact CORS
   origins and rejects pending sessions. No Clerk secret is required. Test guest → sign-in →
   sign-out and two independent users. A guest's history is not transferred to an account.
8. **Railway.** Use the GHCR image built from `backend/Dockerfile` by CI. One replica, one Uvicorn worker,
   persistent runtime, no scale-to-zero. Use the image CMD; Railway supplies `PORT`.
   Health check `/api/ready` with sufficient startup time for migrations (e.g. 120 s);
   `/api/health` is liveness only. Add backend environment below. Check `/docs`.
   Drain active jobs first. A short deployment overlap can be handled by the watcher;
   `/api/ready` permits the cutover before the writer lease is acquired. Check history
   afterward. Do not scale beyond one steady-state replica.
9. **Vercel.** Vite preset, root `frontend/`, Node 24, install `npm ci`, build `npm run build`,
   output `dist`. Set public variables before building. `vercel.json` provides SPA fallback;
   the frontend calls the Railway origin directly. Rebuild after any `VITE_` change.
10. **Verify.** Check both probes and one real run from the deployed frontend. Refresh a
    paused run, restart Railway and continue it. Test double submit, owner isolation,
    disallowed origin, exports, history, source URLs, missing salaries, expired sessions
    and quotas. Confirm no data from `tests/ui_server.py` is reachable, and no credentials,
    prompts or sensitive request URLs are in logs. Verify the build with a clean browser.
11. **Submit.** Candidate records [the walkthrough](DEMO_SCRIPT.md), checks all links
    signed out, and sends the repo, one-page write-up, demo and optional live URL on time.

## Database and retention

Use a dedicated database/project and backend login that owns both private schemas.
Use a direct TLS connection or **Supavisor session mode** on 5432; the shared transaction
pooler on 6543 cannot preserve `SET search_path` or session advisory locks. Follow
[Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres).
Use the exact dashboard URI, percent-encode the password, require TLS and preferably
verify the CA and host. No Supabase browser client, anon key or service-role key is needed.

From the repository root with the secret exported privately:

```sh
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/migrations/001_runs.sql
```

1. `001_runs.sql` creates `talent.runs` and empty `talent_graph`. `id` is also the
   checkpoint thread UUID. The hashed owner and request UUID form a unique idempotency key.
   Owner/time and created indexes support history and retention. The JSONB snapshot holds
   request, status, progress and optional pause. No public grants or client policies.
   RLS is enabled; the table owner performs queries and FastAPI checks ownership.
2. `app/persistence.py` takes an advisory lease on a dedicated connection. The graph pool
   uses 1–5 other sessions, dict rows, autocommit and prepared statements disabled. Budget
   for six connections. `PostgresSaver.setup()` then `PostgresStore.setup()` manage
   checkpoint and Store tables/indexes in `talent_graph` on startup. Allow DDL and concurrent
   index creation. Never include either schema in exposed Data API schemas. Do not run
   LangGraph migrations inside an application transaction or edit their tables by hand.
3. Validated reports and Markdown live in final checkpoints. IDs and user requests are
   still private. Records become inaccessible after `EXPIRY_DAYS`; expired snapshots and
   threads are pruned at startup. Plan periodic maintenance restarts for physical deletion.
   Store preferences persist separately until removed. Agree on backup retention and user
   erasure before operational use. Back up both schemas before dependency migrations.

## Environment inventory

Use `backend/.env.example` and `frontend/.env.example` locally. Never commit populated files.
Values that must agree between services are **origins**, without a path or trailing slash.

|Name|Visibility|Required / default|
|---|---|---|
|ENVIRONMENT|Backend config|`production` required on Railway (Docker default), `local` otherwise|
|AUTH_MODE|Backend config|Explicit in production: `both` recommended, `guest` or `clerk`. Local default guest|
|CLERK_ISSUER|Backend config|Required for `both` or `clerk`, HTTPS issuer|
|CORS_ORIGINS|Backend config|Production required, JSON array e.g. `["https://your-app.vercel.app"]`; local `["http://localhost:5173"]`|
|DATABASE_URL|Backend secret|Production required, optional locally, PostgreSQL URI|
|JOBS_PROVIDER|Backend config|`public` in template and production; code fallback `greenhouse` searches one provider|
|ADZUNA_APP_ID, ADZUNA_APP_KEY|Backend secrets|Only for explicit `JOBS_PROVIDER=adzuna`; leave blank for Greenhouse|
|TOKENHARBOUR_API|Backend secret|Required for Token Harbor. Exact spelling matters; never put it in Vite|
|LLM_API_KEY|Backend secret|Required only for `openai` or `compatible`|
|LLM_PROVIDER|Backend config|Set `tokenharbor` on Railway. Automatically selected with `TOKENHARBOUR_API`, otherwise `openai`. Also supports `compatible`|
|LLM_MODEL|Backend config|`deepseek-v4.1-flash:free` default for Token Harbor, `gpt-4.1-mini` otherwise. Verify catalog and quotas|
|LLM_BASE_URL|Backend config|Required only for compatible, trusted HTTPS API root including `/v1` if needed|
|GUEST_DAILY, USER_DAILY|Backend config|Optional rolling 24-hour starts per identity: 3 and 15|
|GLOBAL_DAILY, STARTS_PER_MINUTE|Backend config|Optional shared start limits: 50 per 24 hours, 5 per minute; lower for public evaluation|
|EXPIRY_DAYS|Backend config|Optional 14|
|PORT|Backend config|Railway provided, Docker fallback 8000|
|VITE_API_BASE|Frontend public|Required on Vercel: Railway HTTPS origin without `/api`; blank for local proxy|
|VITE_AUTH_MODE|Frontend public|Match backend; default `guest`|
|VITE_CLERK_PUBLISHABLE_KEY|Frontend public|Required in both/Clerk mode; only the publishable key|
|DEV_API_TARGET|Local Vite config|Optional proxy destination, default `http://127.0.0.1:8000`|
|TEST_DATABASE_URL|Test-only secret|Optional disposable migrated PostgreSQL database|
|RUN_LIVE|Test-only config|Optional `1` opts into paid pytest|
|CHROMIUM_PATH|Test-only config|Optional local browser executable|

## Container and rollback

```sh
# from repository root
docker build -t talentscope-api ./backend
docker run --rm --env-file backend/.env -e ENVIRONMENT=production -p 8000:8000 talentscope-api
# equivalent from backend/ with a populated virtual environment and PORT
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 1
```

Use production-valid values for the container test. Readiness checks database connectivity
and presence of provider settings, **not** API entitlement. A lost lease connection requires
a restart. Restart during paid work can fail a run instead of replaying it. Guests can
rotate tokens; the global cap and provider-side hard limits matter. Consider hosting-layer
rate limits. A last-known-good image must match graph schema and database versions; back up
first, stop the new instance and restore compatible versions if migration fails.

**Before release:** repeat hosted checks against the actual selected build.
Local PostgreSQL and synthetic tests do not establish cloud connectivity.

References: [Clerk React](https://clerk.com/docs/react/getting-started/quickstart),
[Clerk JWT verification](https://clerk.com/docs/guides/sessions/manual-jwt-verification),
[Railway FastAPI](https://docs.railway.com/guides/fastapi),
[Vercel Vite](https://vercel.com/docs/frameworks/frontend/vite).
