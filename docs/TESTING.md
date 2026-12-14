# Verification guide

## Offline and PostgreSQL

From `backend/`:

```sh
uv sync --frozen
uv run ruff check app tests
uv run ruff format --check app tests
uv run pytest -q
```

Use a **disposable** PostgreSQL database. Run from the same directory, with
`TEST_DATABASE_URL` exported in your shell (not a production URL). The test creates
real graph tables, runs startup retention and keeps its synthetic threads.

```sh
psql "$TEST_DATABASE_URL" -v ON_ERROR_STOP=1 -f ../database/migrations/001_runs.sql
uv run pytest -q
```

`test_greenhouse.py` exercises the default source through the graph with HTTP fixtures:
place aliases, time windows, retained titles, cache reuse, pay units, source attribution,
partial boards and complete failure. `test_graph.py` executes LangGraph with a controlled analyst and Adzuna HTTP
transport. It covers both pauses, vague replies, separate owners' memory, 0, 1, 10, 199,
200, 201 and 500 ads, partial batches, sparse disclosure and altered evidence. `test_api.py`
uses FastAPI TestClient, local RSA signatures and substituted verification keys, including
concurrent resume and denial of other owners. Restart reconstructs app, pool and graph across
three lifespans. The handoff test starts a second app against the same database and
checks recovery, currency memory, and loss of the writer session. Another test drops
the queued resume command to simulate a crash after admission. These are not machine
power-loss tests. Use a fresh database to avoid quota counts from earlier fixture runs.

`test_boundaries.py` checks mixed pay units, interpolation, Unicode batches, aliases,
confidence, outlook, retry and parsing failures. `test_samples.py` checks the two
committed live artifacts offline, including registry membership and Markdown equality.
`test_protocol.py` uses the real ChatOpenAI SDK, tool binding and schema parser but replaces
HTTP replies. It rejects a 99-page action and forces editorial fallback. No paid inference
or public postings are involved. This test accesses the SDK's private HTTP client **only**
to intercept it; check the interception if upgrading the SDK.

## Browser

From `frontend/`:

```sh
npm ci
npm run lint
npm run build
npx playwright install chromium
npm test -- --fully-parallel
```

Alternatively set `CHROMIUM_PATH=/usr/bin/chromium` before `npm test` for system Chromium.
The suite starts Vite on 5181 and the Python test service on 8011. `tests/ui_server.py`
contains fabricated inputs for testing only, selected by test phrases. Never deploy it.
Playwright drives the actual API, graph, forms and downloads. Screenshots are under
`frontend/test-results/` by default. The final error in each journey is deliberate.

Inspect at 1440×900, 1280×720, 768×1024 and 390×844. Confirm the pause survives reload,
title edits fit, salary points match range labels, source drawer closes with Escape, missing
data shows no invented range, both themes are readable and guest navigation works.
Check Enter, Shift+Enter, focus indicators, reduced motion and long names manually.

## Live (uses model quota)

After setting provider credentials, from `backend/`:

```sh
RUN_LIVE=1 JOBS_PROVIDER=public uv run pytest -q -m live
# Optional: overwrites the generated files in samples/. Review the diff.
uv run python -m app.samples
```

Both commands use provider quota and may spend credits depending on the model; sample generation already exercises the clear path.
Check provider dashboard usage and limits first. Inspect raw source links, publication dates,
currency assumptions and excerpts against the top skills. Recompute the median from eligible
IDs. Confirm the ambiguous sample records the actual exchange. Run a new, unseen role through
the web app. Missing or thin coverage must be disclosed, never replaced by fixtures.

## Verification record

See [the final review](FINAL_TECHNICAL_REVIEW.md#verification-record) for exact local,
live and hosted checks. [Deployment QA](QA_REPORT.md) describes the earlier revision.
