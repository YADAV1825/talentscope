# TalentScope

AI talent market intelligence for a hiring conversation. Enter a role and location, resolve
any ambiguity, then inspect a sample of matching job ads. The brief reports advertised demand,
pay and skills. A hiring manager can open any finding to see the supporting postings.

**No jobs API key or credit card is needed for Greenhouse.** The default search uses
the [public Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html).
See the real [Bangalore](samples/clear-request/brief.md) and
[Texas → Austin](samples/ambiguous-request/brief.md) runs. Offline fixtures live only in
`backend/tests/`.

## Run locally

Use Python 3.12, [uv](https://docs.astral.sh/uv/) and Node 24 with npm. From the repository root:

```sh
cd backend
uv sync --frozen
cp -n .env.example .env
```

Edit `backend/.env` (or its private symlink target). Set only `TOKENHARBOUR_API`
from [Token Harbor](https://tokenharbor.ai/docs/getting-started/quickstart) for the model.
The supplied template uses `deepseek-v4.1-flash:free` via `https://tokenharbor.ai/v1`.
The gateway key alone selects those defaults if provider and model are unset.
Other compatible endpoints must support tool calls and strict JSON Schema responses.
Keep `AUTH_MODE=guest` and leave `DATABASE_URL` empty for local in-memory execution.
See the [configuration table](docs/DEPLOYMENT_HANDOFF.md) for other modes.

```sh
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal from the repository root:

```sh
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173**. Vite proxies `/api` locally. Check `/api/ready` on the
backend; a missing provider configuration produces 503. Readiness doesn't spend API credits.
The interactive contract is at http://127.0.0.1:8000/docs.

1. Try `Data Analyst, Bangalore`. Enter submits; Shift+Enter inserts a line break.
2. Try `Engineer, Texas`. Answer `Software Engineer` and `Austin`. Reload during the pause
   to demonstrate that the answers continue the same run.
3. Try `Product Designer in London, UK`. Enable **Review plan** to edit titles,
   location within the selected country, days or sample target. Currency preferences persist
   per identity; a currency in the request overrides the preference for one run.
4. Click a skill or pay metric to inspect its evidence. Export JSON for audit, Markdown for
   sharing or print from the report.

## How it works

React → FastAPI → [LangGraph StateGraph](docs/GRAPH.md). An intake model extracts scope.
`interrupt()` pauses for missing details or optional approval. `Command(resume=...)`
continues on the same checkpoint thread. The model selects a search through a LangChain
tool; Python enforces the plan and caps. New unique ads fan out through `Send` for isolated
structured extraction. Coverage routes back at most twice. Python computes the evidence,
the model chooses grounded editorial priorities, and Pydantic validates the brief.
Markdown and the UI use that same result.

**Coverage.** Enter any job title. The tool checks the published listings of 24 employers,
filters by first publication date, place labels and selected title terms, then requests
matching job details including structured pay ranges. The [board list](backend/app/greenhouse.py)
is technology-heavy. Open the run notes to see which boards responded, or click a finding
for source links. No hits means no matching data in that sample. For a larger licensed
search, `JOBS_PROVIDER=adzuna` remains an optional alternative requiring its own credentials.

**Reading the numbers.** Each matching posting counts once. Recent means within seven days.
Disclosure excludes predicted and unverified pay. Each eligible ad contributes one annual
midpoint in the requested currency. No FX conversion. The middle half of these observations
is a proposed band only when evidence supports it. High confidence normally needs ≥25
supporting ads and ≥50% coverage; below 5 or 20% is Low. Other evidence is Medium, with
quality overrides. Coverage depends on the claim. See [methodology](docs/ARCHITECTURE.md).

**Limitations.** Search results are a ranked sample, not a vacancy census. Snippets can
omit skills or pay; text classification and deduplication can be wrong. Outlook is a
demand heuristic, not a measurement of candidate supply. Greenhouse confidence is capped
at Medium; multi-tier ranges and ambiguous pay periods cannot support a pay band.
Location matching is textual. A complete outage or wholly failed
extraction stops the run; partial results have explicit caveats. Local memory disappears
on restart. PostgreSQL preserves pauses and reports; interrupted work may need a new run.
The deployment supports one API process.

## Verification and samples

```sh
# backend/
uv run pytest -q
uv run ruff check app tests
uv run ruff format --check app tests
# after configuring real providers; incurs API usage
uv run python -m app.samples
```

```sh
# frontend/
npm run lint
npm run build
npx playwright install chromium
npm test
```

The browser tests start their own fixture API and Vite server. For PostgreSQL, live tests and
screen captures see [TESTING](docs/TESTING.md). The sample generator writes JSON, Markdown
and run notes under `samples/`; check them before publication.

## Reading guide

[Write-up](WRITEUP.md) · [Requirements](docs/REQUIREMENTS.md) · [Decisions](docs/DECISIONS.md) ·
[API](docs/API_CONTRACT.md) · [Deployment](docs/DEPLOYMENT_HANDOFF.md) ·
[Demo script](docs/DEMO_SCRIPT.md) · [Interview questions](docs/INTERVIEW_GUIDE.md)
