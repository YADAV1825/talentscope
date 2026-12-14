# TalentScope · AI Talent Market Intelligence

TalentScope turns a hiring request into a cited, evidence-backed talent market brief. Enter a role and location, clarify genuine ambiguity through a stateful human-in-the-loop pause, review or adjust the search plan if desired, and inspect demand, annual compensation quartiles, skills, hiring employers, and individual source job ads.

**Live application:** <https://talentscope-three.vercel.app>  
**Backend health probe:** <https://talentscope-api-production.up.railway.app/api/health>  
**Source repository:** <https://github.com/YADAV1825/talentscope>

> Choose **Guest workspace** without registration, or sign in with Clerk for a separate history. The hosted demo has rolling quotas (three guest starts per browser per 24 hours, subject to shared limits). Try `Engineer, Texas`, then answer `Software Engineer` and `Austin, Texas, USA`.

[Learn the codebase](docs/LEARN_THE_CODEBASE.md) · [Final technical review](docs/FINAL_TECHNICAL_REVIEW.md) · [One-page write-up](WRITEUP.md)

---

## Production screenshots

These illustrate earlier hosted runs. The sample files below are separate, dated runs. Results, labels and the model's classifications can differ.

| Desktop Intake & Composer | Ambiguous Scope Clarification |
|---|---|
| ![TalentScope intake workspace](docs/screenshots/home-1440.png) | ![Clarification pause on Engineer, Texas](docs/screenshots/clarify-1440.png) |

| Completed Market Brief (`Austin, TX`) | Source Evidence Drawer |
|---|---|
| ![Market brief with observed pay quartiles and skills](docs/screenshots/ambiguous-report-1440.png) | ![Evidence drawer showing individual ads](docs/screenshots/drawer-1440.png) |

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
| Job Market Panel | `PublicMarketPanel` (`JOBS_PROVIDER=public`) | **109 configured board endpoints**: 78 Greenhouse, 24 Ashby, 2 Lever, 5 SmartRecruiters. Availability varies. Adzuna is a separate optional provider. |
| Persistence | Supabase PostgreSQL (`talent` + `talent_graph`) | Single writer with a session advisory lock. The application checks ownership. |
| Authentication | Clerk RS256 JWKS (`AUTH_MODE=both`) + Guest capability token | Strict backend `azp` / `iss` check; cross-owner queries return `404` |

---

## Architecture Overview

```mermaid
flowchart LR
    U["Browser (Vercel SPA)"] -->|"POST /api/runs + Bearer / X-Guest-Token"| API["FastAPI + Runner (Railway)"]
    API --> LG["LangGraph StateGraph (PostgreSQL Checkpointer + Store)"]
    LG --> INT["1. intake_request (preferences)"]
    INT --> CLAR{"2. assess_clarity (Intent)"}
    CLAR -->|ambiguous| ASK["clarify_user: interrupt"]
    ASK -->|resume| CLAR
    CLAR -->|clear| PLAN["3. generate_search_plan + optional approval"]
    PLAN --> TOOL["4. decide_tool_calls → execute_job_tools"]
    TOOL -->|new ads| MAP["5. analyse_batches (Send parallel workers, up to 20 ads/batch)"]
    TOOL -->|no new ads| COV
    MAP --> COV{"6. assess_search_coverage"}
    COV -->|"below target and expansion allowed"| BROAD["broaden_search (max 2)"] --> TOOL
    COV -->|"target met or capped"| AGG["7. Python metrics + brief synthesis + validate_evidence"]
    TOOL -->|expansion decision failed after prior results| AGG
```

### Human-in-the-Loop & Search Guarantees

1. **Clarification gate:** `assess_clarity` routes ambiguous requests (such as `Engineer, Texas`) to `clarify_user`, which calls `interrupt()` with 1–3 targeted questions. The run ID is the checkpoint thread ID. With PostgreSQL, a saved pause survives browser refreshes and backend restarts. Resume requires the current `pause_id` (409 on replay). Two unresolved rounds end with guidance.
2. **Optional plan approval (`approve_search_plan`):** Toggling **Review plan** lets recruiters edit job titles, sub-national location, days window (`<= max_days`), and target postings before execution.
3. **Tool calling & search bounds:** The model chooses an allowed title through `search_jobs`. Python validates every argument. One initial search plus at most two expansions admit up to 500 tool-result rows in total, including repeats. Public indexes, detail requests and HTTP retries can exceed that count. See the [compiled graph](docs/GRAPH.md) for the full routing.
4. **Statistics:** Python calculates counts, annual equivalents (hourly × 2,080, monthly × 12, no FX) and interpolated quartiles of individual midpoints. Estimates, unresolved pay tiers and unknown periods do not enter quartiles. Public-panel confidence is capped at Medium. Low confidence withholds a recommended pay band; [the rules](docs/ARCHITECTURE.md#how-to-audit-a-number) explain why.

---

## Local Installation & Running

Prerequisites: Git, **Python 3.12**, [uv](https://docs.astral.sh/uv/), and **Node.js 24.x** with npm. Commands assume a POSIX shell. For a live analysis you need outbound HTTPS and a [Token Harbor](https://tokenharbor.ai/docs/getting-started/quickstart) key. Offline tests need no service credentials.

```sh
git clone https://github.com/YADAV1825/talentscope.git
cd talentscope/backend
uv sync --frozen
cp -n .env.example .env
```

Edit `backend/.env`:
- Set `TOKENHARBOUR_API` to your key. The template selects Token Harbor, `deepseek-v4.1-flash:free` and `JOBS_PROVIDER=public`. If you skip the template and set only the key, the code defaults to `greenhouse`. Neither panel needs a jobs key. Free model availability and quota can change.
- Keep `AUTH_MODE=guest` and leave `DATABASE_URL` blank for in-memory checkpoints (lost on restart). For local PostgreSQL, [apply the migration first](docs/DEPLOYMENT_HANDOFF.md#database-and-retention). Never put backend secrets in `VITE_` variables.

Start backend & frontend in separate terminals:

```sh
# Terminal 1, still in talentscope/backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
# Terminal 2, from the cloned repository root
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` to the local backend. Check [API docs](http://127.0.0.1:8000/docs) and [readiness](http://127.0.0.1:8000/api/ready). A 503 locally often means the key is missing; restart after editing `.env`. A 200 checks configuration and any configured database, not model entitlement, jobs coverage or completion of a rolling handoff.

---

## Verification & Samples

```sh
# From repository root: offline checks (PostgreSQL and live tests skip by default)
cd backend
uv run ruff check app tests
uv run ruff format --check app tests
uv run pytest -q

# Frontend checks and four viewport journeys with a local fixture server
cd ../frontend
npm run lint
npm run build
npx playwright install chromium
npm test -- --fully-parallel
```

For disposable PostgreSQL, system Chromium, live model tests and refreshing the samples, see [Testing](docs/TESTING.md). `uv run python -m app.samples` in `backend/` uses live quota and **overwrites** both sample directories' generated files.

Committed live sample outputs (generated with DeepSeek V4.1 Flash + `PublicMarketPanel`):
- **Clear request (`Data Analyst, Bangalore`):** [samples/clear-request/brief.md](samples/clear-request/brief.md) · [brief.json](samples/clear-request/brief.json) · [conversation.json](samples/clear-request/conversation.json) · [run-notes.json](samples/clear-request/run-notes.json)
- **Ambiguous request (`Engineer, Texas` → `Software Engineer`, `Austin, Texas, USA`):** [samples/ambiguous-request/brief.md](samples/ambiguous-request/brief.md) · [brief.json](samples/ambiguous-request/brief.json) · [conversation.json](samples/ambiguous-request/conversation.json) · [run-notes.json](samples/ambiguous-request/run-notes.json)

Bangalore had four matches and no usable structured pay. Austin had 20 matches after scripted clarification answers. Its USD 187,000 median is the midpoint of the same US-wide range in three MongoDB ads. It is **not** a local pay recommendation. Both briefs report a shortfall against the target of 30.

---

## Known Limitations

- **Coverage:** 19 supported countries in `backend/app/schemas.py`. Text labels, title terms, recency, paging and employer selection can miss roles. Zero hits means no matches found, not zero demand. Outlook estimates advertising pressure, not talent supply.
- **Measurement:** Skills come from excerpts. A verbatim term may be incidental. Pay disclosure counts usable structured fields, not prose. Greenhouse USD base salary without an explicit unit is assumed annual. Multi-location pay can be broader than the requested city.
- **Operations:** One Railway replica, one Uvicorn worker, session-level PostgreSQL lock `884314108`. Handoff can delay requests. Pauses can survive restart; unfinished background work can fail. Guest access follows the browser token, not the person.

---

## Documentation Index

- [One-Page Architectural Write-Up](WRITEUP.md)
- [Production Provisioning & Ops](docs/PRODUCTION_SETUP.md)
- [QA & Live Verification Report](docs/QA_REPORT.md)
- [Submission Checklist](docs/SUBMISSION_CHECKLIST.md)
- [Architecture](docs/ARCHITECTURE.md) · [LangGraph Flow](docs/GRAPH.md) · [Decisions](docs/DECISIONS.md) · [API Contract](docs/API_CONTRACT.md) · [Testing Guide](docs/TESTING.md) · [Demo Script](docs/DEMO_SCRIPT.md)
