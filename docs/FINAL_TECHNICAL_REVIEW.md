# TalentScope · final technical review

**15 December 2026 · Recommendation: release after hosted verification.** The public
baseline was `3ecf9c1`. The local candidate includes `40a1a3c`, `9a2fe14`, `64d8682`
and `1b7aeb8`, plus documentation. The graph and evidence pipeline meet the engineering
minimums on the tested paths. The main risk in an unseen request is **coverage and
interpretation**, not whether the graph runs. The candidate has not been deployed.
The recording and submission are still the candidate's responsibility.

I reread the five-page assessment, compared the GitHub checkout with local history
and reviewed the deployed UI, adapters, state transitions, calculations, tests,
samples and deployment records. The assessment is intentionally outside Git.
[Earlier QA](QA_REPORT.md) is useful history, not an independent test of this revision.

## Most important findings

|Priority|Reproduction and impact|Local resolution and residual risk|
|---|---|---|
|High: wrong pay units|Lever's Zoox feed returned `per-year-salary` and `per-hour-wage`. Both previously became unknown. Greenhouse accepted an annual bonus, OTE and even “weekly base salary” as annual salary in fixtures.|`public_boards.py` maps real intervals. `greenhouse.salary` excludes variable components and rejects ambiguous periods from quartiles. `money` rejects booleans. USD base salary without an explicit period remains a documented assumption.|
|High: misleading market advice|The original Austin sample called hiring Favourable despite missing the target and 16/22 ads coming from one employer. All three comparable salaries repeated the same nationwide template. A larger set of repeats could generate a zero-width recommended band.|`brief.outlook` no longer treats incomplete or majority-employer samples as evidence of low pressure. `build_brief` lowers pay confidence and withholds a band if the IQR collapses or fewer than two named employers contribute. Repeated ads are still weighted individually in descriptive statistics.|
|High: replay after a crash|The API can commit “running” before the executor delivers `Command`. On restart the last checkpoint can still contain the already-consumed pause.|`Runner.submit` persists the consumed ID in the running JSON snapshot. `finish` rejects that stale interrupt, recovers a different pause or a complete brief, otherwise fails visibly. The accepted answer can be lost. There is no durable command queue.|
|High: deployment handoff|The watcher slept under the same lock used by requests. Waiting requests could serialize additional timeouts. Initialization could leave acquisition marked true after failure. Checking for a single table missed versioned library migrations.|`Repository.start` gives one watcher responsibility for acquisition. A condition releases the lock while requests wait. Only the writer runs setup and recovery; failed initialization or a detected closed session blocks admission. `/api/ready` is a cutover probe, not proof that the writer is serving.|
|High: hidden evidence loss|The composite discarded a Greenhouse partial flag whenever another result existed; individual secondary failures were silent. SmartRecruiters could contribute a title with failed details and cache old excerpts indefinitely.|`PublicMarketPanel.search` reports individual missing boards and detail failures. SmartRecruiters skips failed details, discards incomplete indexes and retires details on refresh. A failing later model decision can now retain earlier results without inventing a search.|
|Medium: time, identity and terms|A long human pause shifted “last seven days”; stripping `ashby_jid` collapsed different postings. `Golang` and `Go` split votes. C matched C++. Washington DC matched Seattle; England matched Edinburgh.|Anchor time to first search; preserve job-bearing query parameters, narrow suffix stripping, normalize observed aliases, improve excerpt selection and text guards. Remaining text matches and fuzzy duplicates are heuristic.|
|Medium: UI/contract|Plan review split a legitimate title at commas. A stale status fetch could restore a submitted form. A collapsed IQR still drew a full scale. Browser tests checked filenames only.|Use one title per line, cancel stale status reads, suppress the zero-width scale, show extracted skill terms, check actual download contents. No public API shape change.|
|Documentation|The old handoff contradicted production. README implied an automatic Adzuna fallback, 500 total network results and guaranteed uptime. The runbook claimed headers absent from `vercel.json` and the observed response. The matrix still referred to seven older ads.|Updated setup, operations, diagram, decision records and limitations. Removed the self-awarded score, redundant `notes.json` copies and obsolete claims. Kept screenshots labelled as earlier runs.|

## Assessment checks

|#|Area|Finding / evidence|
|---|---|---|
|1|Graph|`backend/app/agent/graph.py:build_graph` compiles a real `StateGraph` with 13 named nodes, conditional clarity, approval, tool, dispatch and coverage routes. [Diagram](GRAPH.md) compared with `draw_mermaid()`.|
|2|State / reducer|`State` is a partial `TypedDict`, not runtime validation. `merge_rows` is order-independent for disjoint or equal observations and raises on conflict. Absent, null and empty list have different meanings.|
|3|Interrupt replay|Model inference and preference writes are outside the replayed `clarify_user` and `approve_search_plan` nodes. Two unresolved answer rounds stop with guidance. The model can still guess a role incorrectly.|
|4|Resume|`Runner.resume` checks owner, status, pause ID, kind and constraints; `config(r.id)` reuses the thread. Two simultaneous submissions yield 202 and 409. The UUID alone grants no access.|
|5|PostgreSQL|`PostgresSaver`, `PostgresStore` and `talent.runs` serve different purposes. Tested restarts, overlapping sessions, a lost queued command, closed connection and old/new version compatibility locally. Writes across these stores are not one transaction.|
|6|Tool calling|`Analyst.decide` binds the actual `@tool`, requires exactly one valid call, and checks `Query` against policy before invocation. The model chooses an allowed title, not arbitrary URLs, pagination or budget. A single option leaves no discretion.|
|7|Expansion bound|`coverage` requires fewer than three attempts, remaining row budget, an allowed distinct query, a shortfall and no partial-detail stop. Both samples used 30/60/90 days. HTTP retries are separate.|
|8|Pay and statistics|One annualized observation per comparable ad. Inclusive interpolation on the pooled data, no FX. Mixed-unit controls below. A midpoint is not an observed offer.|
|9|Skills|Check verbatim spans before aliasing and count a set per posting. The Austin sample includes `Golang` and `PostgresSQL` under `greenhouse:cloudflare:8397865`. Aliases and excerpt recall are finite.|
|10|Deduplication|Provider IDs, canonical URLs, then ≥0.96 snippet similarity within employer/title/location groups. First wins. Similar templates can collapse real requisitions; reposts under new labels can survive.|
|11|Parallel work|`Send` dispatches fresh IDs only. A three-worker barrier test proves overlap. 0/1/10/199/200/201/500 are controlled inputs, not claimed live volumes. Item bytes exclude prompt framing, schema and scope.|
|12|Evidence|`validate_evidence` rebuilds the brief from state; registry keys link values to IDs and methods. This catches inconsistent rendering or tampering, not a shared formula bug or bad classification. Rejected ads and full excerpts are not exported.|
|13|Confidence|Support <5 or coverage <20% → Low; ≥25 and ≥50% with no coverage caveat → High; otherwise Medium. Public panels cap at Medium. Additional pay guards above. These are judgement rules, not calibrated uncertainty.|
|14|Outlook|One label and one reason. See [thresholds](ARCHITECTURE.md#how-to-audit-a-number). “Competitive” can be a provisional neutral default. No candidate supply, applicant quality or hiring duration is measured.|
|15|Pydantic|Strict provider JSON Schema requested for `Intent`, `Extraction`, `Synthesis`; semantic validation follows. Python builds `MarketBrief`. Model failures get bounded retries where appropriate and editorial selection alone has a deterministic fallback.|
|16|JSON / Markdown|One renderer, same checkpoint. `test_samples.py` checks both sets of files and reconstructs metrics and membership. Markdown summarizes; JSON contains the full registry.|
|17|Missing salaries|No matches → null disclosure percentage. Matches but no usable structured pay → 0% disclosure, null quartiles. Unsupported periods or different currencies may be disclosed but incomparable. SmartRecruiters pay is not captured.|
|18|Failures|`tools.page` handles transport errors, 408/429/5xx and malformed data with bounded retries. Complete first-source failure or no successful classification of a nonempty set stops. Missing batches are unanalysed, not irrelevant.|
|19|Memory|Explicit currency stored by hashed owner across threads. Free-text currency overrides it for one run. Verified in memory and across PostgreSQL lifespans. Preferences outlive thread expiry.|
|20|Identity / ownership|`Identity` checks Clerk RS256, issuer, times, authorized party and session claims or hashes a 256-bit guest capability. Private schemas and RLS are defense in depth: the owning role bypasses ordinary RLS. `Runner.owned` and filtered history are the actual user boundary.|
|21|Deployment|CI publishes GHCR on successful `main` push. Docker copies application code, not tests. One worker, one replica, direct/session PostgreSQL only. Hosted provisioning and image digest require operator verification.|
|22|Integration|Vite proxy locally; Vercel uses Railway HTTPS directly. React isolates identity caches, polls active runs, restores pauses from hashes and downloads results. Four local browser journeys passed; deployed checks below were read-only.|

## Verification record

|Check|Actual result|
|---|---|
|Public clone|Anonymous shallow clone of `YADAV1825/talentscope` at `3ecf9c1`; remote HEAD matched. `uv sync --frozen`, template copy, `npm ci` and build passed. Injected the key only into the local process; TestClient readiness, docs and guest history worked. GitHub's public Actions API reported success for that baseline.|
|Fresh candidate clone|Cloned local `1b7aeb8` without the workstation's ignored files. Frozen backend install, copied `.env.example`, **52 passed, 4 skipped** offline (three PostgreSQL tests and one live test). With only the model key injected into the process, the template selected `public`; health, readiness, API docs and guest history worked. `npm ci` reported zero vulnerabilities and the frontend built successfully.|
|Backend candidate|Python 3.12, PostgreSQL 18.7 on an isolated local Unix socket. Migrated `001_runs.sql`; `TEST_DATABASE_URL=… uv run pytest -q --tb=short` → **55 passed, 1 skipped** (live opt-in), 5.15 s. `uv lock --check`, Ruff lint and format passed.|
|Live separate test|`RUN_LIVE=1 JOBS_PROVIDER=public uv run pytest -q tests/test_live.py` → **1 passed**, 62.15 s. Local execution with real Token Harbor and ATS APIs.|
|Upgrade / rollback exercise|Separate local processes and a second database owned by a non-superuser `talent_app`, RLS enabled on run and graph tables. Started a fixture-backed pause on the public baseline, overlapped the new app, released the old session, resumed, then read the settled result on the baseline. This does not prove hosted drain timing.|
|Frontend candidate|Node 24, Biome, strict TypeScript and Vite build passed. System Chromium Playwright **4 passed in 20.3 s**, at 1440×900, 1280×720, 768×1024 and 390×844. Includes refresh, clarification, edited approval, evidence, both exports, missing pay and deliberate provider error. Fixture data only.|
|Hosted baseline|Browser MCP: Vercel 200, guest history loaded, opened help, selected Bangalore, toggled review and opened currency preferences. Railway health and readiness returned true; readiness returned the exact Vercel CORS origin. History with no credentials returned 401. No hosted run creation, account changes, login, restarts or infrastructure writes.|
|Repository hygiene|No PDF or populated `.env` paths in checked history; known local key absent from checked Git patches and local frontend build. Pattern checks are not a proof that no secret could ever exist.|

**Controlled arithmetic (synthetic, not hiring evidence).** In `test_mixed_units_disclosure_aliases_and_recency`,
18–22/hour → 41,600/year, 4,000–6,000/month → 60,000/year, one annual 80,000 and
80,000–120,000/year → 100,000. Four comparable values give P25 **55,400**, median
**70,000**, P75 **85,000**. One foreign-currency range and one unknown-period range
raise disclosure to **6/10**, not eligibility. Missing, estimated, reversed and boolean
values supply neither. Separate tests cover zero pay observations, wide spread and repeated templates.

### Live sample audit

The earlier four- and 22-match artifacts were checked before replacement. Both current
samples were generated locally by `uv run python -m app.samples` using live
`deepseek-v4.1-flash:free` and public JSON endpoints, with an in-memory saver and store.
The ambiguous **answers** are scripted. No test provider or editorial fallback supplied
either result. Re-fetching the 24 current IDs confirmed employer, title, URL, publication
date and **169** accepted terms against the title/excerpt. Greenhouse pay fields matched;
the three midpoints were also recomputed directly from the provider cents.

|Run|Reconciliation|Interpretation|
|---|---|---|
|[Data Analyst, Bangalore](../samples/clear-request/brief.md)|2+3+4 returned = 9; 5 repeats; 4 analysed, 4 accepted; 3 employers. No pause.|0 usable pay fields, no median or band. Both AI mentions come from Eurofins.|
|[Engineer, Texas](../samples/ambiguous-request/brief.md)|Two questions, one pause → Software Engineer, Austin. 7+11+22 = 40; 18 repeats; 22 analysed, 2 rejected, 20 accepted. Relevant totals 5→9→20.|Cloudflare 14/20. Five usable ranges; two Natera periods unknown. Three MongoDB USD 126,000–248,000 US ranges → 187,000 each. Low confidence, no band. Go and Rust tie at 6/20; all six Go mentions are from Cloudflare.|

Both missed 30 and returned **Competitive · Provisional**. Austin mixes an internship,
senior roles and different specialties. A cited word is not proof of a mandatory skill.
Two runs can differ even with temperature zero. The exported counts cannot independently
reveal which rejected ads were false negatives. Links may expire.

## Release handoff for Gemini

1. **GitHub.** In `talentscope/`, check `git status -sb`, `git fetch origin`,
   `git log --oneline origin/main..HEAD` and `git diff --check origin/main...HEAD`.
   Confirm remote `main` still points to `3ecf9c1`, or reconcile intervening work first.
   Publish with `git push origin main`, then compare `git rev-parse HEAD` to the public
   commit. Check all three CI jobs, including `backend-image`. CI does **not** run live,
   browser or PostgreSQL integration checks. Do not point fixture tests at Supabase.
2. **Railway.** Record the existing image digest and Vercel deployment. Drain active work;
   a waiting human pause can be retained. Select `ghcr.io/yadav1825/talentscope-api:<full-published-SHA>`
   for `talentscope-api`, verify the digest and watch for `lease_handoff_failed` or setup
   errors. Keep one replica, one Uvicorn worker, Supavisor session mode on 5432,
   `AUTH_MODE=both`, exact origins, `JOBS_PROVIDER=public`, Token Harbor configuration and
   quotas as in [Production setup](PRODUCTION_SETUP.md). No new environment values,
   dependency changes or manual SQL migration. Library `setup()` checks versions.
3. **Vercel.** Verify the `frontend/` production build uses that same SHA, triggering a
   rebuild if needed. Confirm `VITE_API_BASE=https://talentscope-api-production.up.railway.app`,
   `VITE_AUTH_MODE=both` and the existing Clerk publishable key. No backend credentials.
4. **Acceptance.** Check `/api/health` and `/api/ready` on Railway **and a successful
   guest history response** in the deployed browser app. A `200` probe alone can precede
   lease acquisition. Verify old history opens. Test a new ambiguous run with reload,
   edited plan and both exports. Check Clerk sign-in/out, cross-owner 404, a clear request,
   real source URLs and warnings. Compare evidence, not exact counts. Verify signed-out
   access to submission links. Record the SHA, digest, build and results.
5. **Rollback.** On regression, stop admission and drain. Old code cannot parse the new
   crash marker on an **in-flight** resume. Settled snapshots omit it. If stranded, use
   the candidate to reconcile running records first. Restore only compatible images/builds;
   do not edit checkpoints by hand.

**Unverified here:** Docker/Podman execution (not installed), private cloud settings,
current Supabase grants, Clerk login and a fresh hosted end-to-end run, new CI/image
publication, optional live Adzuna and sustained concurrent traffic. The deployment
record names a Clerk development instance. A guest token can be lost or copied. Quotas
limit starts, not dollars or end-to-end latency. The service cannot promise zero downtime.

For interview preparation, use [Learn the codebase](LEARN_THE_CODEBASE.md#ten-difficult-interview-questions)
and the [timed demo](DEMO_SCRIPT.md).
