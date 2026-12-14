# TalentScope · AI Talent Market Intelligence

TalentScope turns a hiring request into a cited, evidence-backed talent market brief. Enter a role and location, clarify genuine ambiguity through a stateful human-in-the-loop pause, review or adjust the search plan if desired, and inspect demand, annual compensation quartiles, skills, hiring employers, and individual source job ads.

**Live application:** <https://talentscope-three.vercel.app>  
**Backend health probe:** <https://talentscope-api-production.up.railway.app/api/health>  
**Source repository:** <https://github.com/YADAV1825/talentscope>

> Evaluators can run analyses immediately in **Guest workspace** with zero account setup, or click **Sign in** to test authenticated multi-user isolation via Clerk.

---

## Verified Production Screenshots

| Desktop Intake & Composer | Ambiguous Scope Clarification |
|---|---|
| ![TalentScope intake workspace](docs/screenshots/home-1440.png) | ![Clarification pause on Engineer, Texas](docs/screenshots/clarify-1440.png) |

| Completed Market Brief (`Austin, TX`) | Source Evidence Drawer |
|---|---|
| ![Market brief with pay band and skills](docs/screenshots/ambiguous-report-1440.png) | ![Evidence drawer showing individual ads](docs/screenshots/drawer-1440.png) |

| Warm Light Mode (`Data Analyst, Bangalore`) | Mobile Viewport (`390×844`) |
|---|---|
| ![Editorial light mode brief](docs/screenshots/report-light-1440.png) | ![Responsive mobile intake view](docs/screenshots/home-390.png) |

---

## Technology Stack

| Layer | Implementation | Notes |
|---|---|---|
| Frontend | React 19, TypeScript, Vite 8, Radix UI, TanStack Query | Deployed on Vercel with SPA fallback and `Clerk` modal auth |
| API & Runtime | FastAPI, Python 3.12, Uvicorn (`--workers 1`) | Deployed on Railway (`iad`, GHCR image from GitHub Actions CI) |
| Agent Orchestration | LangGraph `StateGraph` (`PostgresSaver`, `PostgresStore`) | Typed state, `interrupt()` + `Command(resume=...)`, `Send` fan-out |
| LLM Provider | DeepSeek V4.1 Flash (`deepseek-v4.1-flash:free`) via Token Harbor | Model-bound `search_jobs` tool + strict JSON Schema outputs (`TOKENHARBOUR_API`) |
| Job Market Panel | Composite `PublicMarketPanel` (`JOBS_PROVIDER=public`) | **109 live public employer boards**: 78 Greenhouse (primary), 24 Ashby, 2 Lever, 5 SmartRecruiters; optional Adzuna fallback |
| Persistence | Supabase PostgreSQL 17 (`talent` + `talent_graph`) | RLS-protected schemas, dedicated `talent_app` role, zero-downtime advisory lease |
| Authentication | Clerk RS256 JWKS (`AUTH_MODE=both`) + Guest capability token | Strict backend `azp` / `iss` check; cross-owner queries return `404` |

---

## Architecture Overview

```mermaid
flowchart LR
    U["Browser (Vercel SPA)"] -->|"POST /api/runs + Bearer / X-Guest-Token"| API["FastAPI + Runner (Railway)"]
    API --> LG["LangGraph StateGraph (PostgreSQL Checkpointer + Store)"]
    LG --> INT["1. intake_request (Structured Intent)"]
    INT --> CLAR["2. assess_clarity -> interrupt (Clarification)"]
    CLAR -->|resume| PLAN["3. generate_search_plan -> optional interrupt (Approval)"]
    PLAN --> TOOL["4. decide_tool_calls -> search_jobs (109 Public ATS Boards)"]
    TOOL --> MAP["5. analyse_batches (Send parallel workers, up to 20 ads/batch)"]
    MAP --> COV{"6. assess_search_coverage"}
    COV -->|"< target & < 2 expansions"| BROAD["broaden_search (max 2)"] --> TOOL
    COV -->|"target met or capped"| AGG["7. Python metrics + brief synthesis + validate_evidence"]
```

### Human-in-the-Loop & Search Guarantees

1. **Clarification gate (`assess_clarity`):** Ambiguous requests (such as `Engineer, Texas`) pause via LangGraph `interrupt()` with 1–3 targeted questions. The run ID is the checkpoint thread ID; browser refreshes and backend container restarts preserve the exact paused thread in `talent_graph.checkpoints`. Resumes require matching `pause_id` (409 on replay) and reject vague loops after round 2.
2. **Optional plan approval (`approve_search_plan`):** Toggling **Review plan** lets recruiters edit job titles, sub-national location, days window (`<= max_days`), and target postings before execution.
3. **Tool calling & search bounds (`make_tool`, `routing.policy`):** The model chooses a search query strictly through `search_jobs` within validated plan boundaries, server-enforced ceiling of **at most 2 search-broadening retries** and **<=500 postings retrieved per run**. Transport retries (`429`, `5xx`, timeouts) happen inside HTTP fetchers without inflating agent attempt counts.
4. **Statistical integrity (`metrics.py`, `brief.py`):** Python owns all counts, disclosure rates, annual conversions (`hourly × 2,080`, `monthly × 12`, no FX conversion), and linear-interpolated median/IQR quartiles. Multi-tier ranges and predicted pay are excluded. High confidence requires `>= 25` ads and `>= 50%` coverage without caveats; curated employer panels cap confidence honestly at **Medium**.

---

## Local Installation & Running

Prerequisites: **Python 3.12**, [uv](https://docs.astral.sh/uv/), and **Node.js 24+** (`npm`).

```sh
git clone https://github.com/YADAV1825/talentscope.git
cd talentscope/backend
uv sync --frozen
cp -n .env.example .env
```

Edit `backend/.env`:
- Set `TOKENHARBOUR_API=<your_tokenharbor_key>` (uses `https://tokenharbor.ai/v1` and `deepseek-v4.1-flash:free` by default; `JOBS_PROVIDER=public` enables the 109-board multi-ATS panel, or leave `greenhouse` for Greenhouse-only, with no Adzuna key required).
- Keep `AUTH_MODE=guest` and `DATABASE_URL=` empty for zero-dependency in-memory checkpoints locally, or point `DATABASE_URL` to PostgreSQL with `database/migrations/001_runs.sql` applied.

Start backend & frontend in separate terminals:

```sh
# Terminal 1 (backend/)
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 (frontend/)
npm ci
npm run dev
```

Open <http://localhost:5173>. FastAPI OpenAPI docs are available at <http://127.0.0.1:8000/docs>, and `/api/ready` checks provider and database readiness without spending LLM quota.

---

## Verification & Samples

```sh
# Backend offline lint, formatting, and unit/graph/protocol tests
cd backend
uv run ruff check app tests
uv run ruff format --check app tests
uv run pytest -q

# Optional PostgreSQL restart test + live provider test
TEST_DATABASE_URL=<postgres_dsn> uv run pytest -q tests/test_api.py::test_restart
RUN_LIVE=1 JOBS_PROVIDER=public uv run pytest -q tests/test_live.py

# Regenerate committed real sample runs (incurs live API calls)
uv run python -m app.samples

# Frontend checks and 4-viewport Playwright journey
cd ../frontend
npm run lint
npm run build
CHROMIUM_PATH=/usr/bin/chromium npm test -- --fully-parallel
```

Committed live sample outputs (generated with DeepSeek V4.1 Flash + `PublicMarketPanel`):
- **Clear request (`Data Analyst, Bangalore`):** [samples/clear-request/brief.md](samples/clear-request/brief.md) · [brief.json](samples/clear-request/brief.json) · [conversation.json](samples/clear-request/conversation.json) · [run-notes.json](samples/clear-request/run-notes.json)
- **Ambiguous request (`Engineer, Texas` → `Software Engineer`, `Austin, Texas, USA`):** [samples/ambiguous-request/brief.md](samples/ambiguous-request/brief.md) · [brief.json](samples/ambiguous-request/brief.json) · [conversation.json](samples/ambiguous-request/conversation.json) · [run-notes.json](samples/ambiguous-request/run-notes.json)

---

## Known Limitations

- **Sampling frame skew:** Curated public ATS boards underrepresent small businesses, staffing agencies, and non-technical regional employers; zero hits indicates no matching postings inside the 109-board panel rather than zero total market demand.
- **Snippet-bound skill extraction & pay transparency:** Descriptions are condensed to prioritize requirements sections within prompt budgets; unstated or geographically multi-tiered salaries without a single-location match are withheld rather than interpolated.
- **Single-writer architecture:** Production runs as a single Uvicorn worker (`--workers 1`) guarded by PostgreSQL advisory lock `884314108` with zero-downtime rolling handoff. Horizontal auto-scaling beyond one writer would require externalizing run admission and background job queues.

---

## Documentation Index

- [One-Page Architectural Write-Up](WRITEUP.md)
- [Production Provisioning & Ops](docs/PRODUCTION_SETUP.md)
- [QA & Live Verification Report](docs/QA_REPORT.md)
- [Submission Checklist](docs/SUBMISSION_CHECKLIST.md)
- [Architecture](docs/ARCHITECTURE.md) · [LangGraph Flow](docs/GRAPH.md) · [Decisions](docs/DECISIONS.md) · [API Contract](docs/API_CONTRACT.md) · [Testing Guide](docs/TESTING.md) · [Demo Script](docs/DEMO_SCRIPT.md)
