# Learn TalentScope in four hours

**The short explanation:** TalentScope searches a selected group of employer job
boards. A model helps interpret the request, choose search terms, judge ads and order
recommendations. Python decides what is allowed, remembers progress, does the maths
and checks the report. You can trace a result to the ads that support it.

Start with [the graph](GRAPH.md), then open [the Austin brief](../samples/ambiguous-request/brief.md)
beside [its JSON](../samples/ambiguous-request/brief.json). Paths below start at the
repository root. Search the editor for the function names; line numbers move.

## Follow one request

1. In `frontend/src/Intake.tsx`, `start()` reads the text, **Review plan** switch and
   optional currency. It creates a `request_id`. If the response gets lost, the same
   form can retry the same payload with the same ID.
2. `Workspace.tsx` sends the request through `frontend/src/api.ts:client` to
   `POST /api/runs`. `backend/app/main.py:create_app` wires the route to
   `auth.py:Identity` and `runner.py:Runner.start`. `api.py:Start` validates the input.
3. The server checks identity, duplicate starts, quotas and capacity. It creates a **run
   UUID**, saves the status and schedules `Runner.execute`. HTTP **202 means accepted**,
   not finished. The browser puts the UUID after `#` and polls the status of active runs
   about every 1.2 seconds. `STAGES` turns graph updates into progress labels.
4. `Runner.execute` calls `graph.stream` with that UUID as `configurable.thread_id`.
   For `Engineer, Texas`, the graph needs a discipline and a location decision. It saves
   the pause and releases the worker. The browser shows two questions in one form.
   Reloading displays the saved form from `talent.runs`; submitting answers uses the
   graph checkpoint. Seeing the form alone does not prove the checkpoint can resume.
5. The user answers `Software Engineer` and `Austin, Texas, USA`. The browser sends
   the answers in order with the current `pause_id`. The server verifies them, creates
   `Command(resume=answers)` and continues the **same thread**. If the user requested
   review, the next pause shows a plan. Otherwise searching starts.
6. Each search yields candidate ads. Python removes duplicates. Model workers classify
   new IDs. **Only relevant ads count toward the target.** After enough matches or a
   stop condition, Python calculates statistics, checks recommendations, verifies
   evidence and renders Markdown. `Runner.finish` reads the checkpoint and updates
   the public status. `frontend/src/Report.tsx` retrieves the brief and opens its sources.

Keep three IDs straight:

|ID|Purpose|What a repeat means|
|---|---|---|
|`request_id`|Client's key for one start request, scoped to owner|Same payload returns the existing run; different payload conflicts.|
|`Run.id` = `thread_id`|Server key for one ongoing analysis|Reload or resume the same graph history. It is not an access token.|
|`pause_id`|LangGraph's ID for one interrupt|Only the currently published pause may accept a reply. A stale reply gets 409.|

## Every graph node

Open [backend/app/agent/graph.py](../backend/app/agent/graph.py). Read the bottom of
`build_graph` **first**. `add_edge` means “always go here”; `add_conditional_edges`
uses state to decide. `START` and `END` are markers, not functions. The functions
above the wiring are nested so they can use the injected model, tool and Store
without putting live clients or credentials in checkpoints.

|Node|What it does and why|
|---|---|
|`intake_request`|Loads the owner's currency preference, saves an explicit choice, initializes counters and records the configured source. No model call.|
|`assess_clarity`|`Analyst.intent` reads the request and answers. `routing.questions` adds guards for missing details, generic roles, Texas, date limits and vague answers. `routing.clarity` chooses pause or plan.|
|`clarify_user`|Calls `interrupt` with 1–3 questions. On resume pairs each answer with its question, increments rounds, and returns to clarity. Two unresolved rounds stop.|
|`generate_search_plan`|Builds up to four distinct titles, location, initial days and a target of 30. Resolves currency. Routes to optional approval or the model's tool decision.|
|`approve_search_plan`|Interrupts with the plan, country and day limit. Revalidates edited `Plan` after resume. Titles, place text, days and target can change; country code cannot.|
|`decide_tool_calls`|Asks `Analyst.decide` for one tool call within `routing.policy`. A failed initial decision stops. Failed expansion with earlier jobs routes directly to metrics with a warning.|
|`execute_job_tools`|Invokes the real tool, normalizes rows, removes repeats, records the attempt, warnings and new IDs. The first search sets the report's time anchor after the human wait.|
|`analyse_batches`|One worker per `Send`. Checks one model result for each local index, filters skill spans and returns a small map keyed by the original posting IDs.|
|`assess_search_coverage`|Waits for merged workers. Counts accepted ads across all searches, records the cumulative total and asks `routing.coverage` whether to expand.|
|`broaden_search`|A named, short node computes the next legal choices. This makes expansion visible in progress and in the diagram. It does not fetch anything.|
|`calculate_market_metrics`|Calls `metrics.calculate` once on the pooled observations. Builds figures and the registry of supporting IDs together.|
|`generate_structured_brief`|`brief.build_brief` grades evidence, decides whether a band is defensible, asks for limited editorial choices, and constructs a `MarketBrief`.|
|`validate_and_render`|Recomputes from state with the same editorial choices. Only a matching brief gets rendered to Markdown. No second editorial call.|

## Read the state like a worksheet

[`backend/app/agent/state.py:State`](../backend/app/agent/state.py) is a `TypedDict`.
`total=False` means an early step need not provide fields that only a later step can
compute. The type hints help a reader; they do not validate arbitrary network data.
Pydantic models in `backend/app/schemas.py` and `backend/app/api.py` do runtime checks.

|Field|Meaning|
|---|---|
|`owner`|Hashed guest capability or Clerk subject, with a type prefix. Used for preferences.|
|`request`|Original hiring request. Preserved so later steps can check constraints.|
|`review_plan`|Whether to ask before fetching.|
|`currency`|Starts as an optional choice. Final priority: explicit text interpreted by the model, chosen/saved currency, country default. It filters pay; it never converts money.|
|`provider`|`public`, `greenhouse` or `adzuna`, from tool metadata.|
|`boards`|Union of responding board tokens across attempts, not a count of hiring companies.|
|`interrupted`|A partial **fetch** flag used to stop expansion. Human pauses instead live in `snapshot.interrupts`.|
|`started`|UTC time at the first actual search, used for report dating and recency. `Run.created` is the earlier request time.|
|`exchanges`, `rounds`|Question/answer pairs and the number of submitted clarification forms. Two questions on one form means one round.|
|`intent`|Parsed role, place, country, seniority, work mode, currency, title variants, max days, location flexibility and questions.|
|`plan`|Validated list of titles, place text, initial days and target. A reviewed plan replaces the proposed one.|
|`options`|`SearchOptions` for expansion: allowed titles, fixed arguments, request, answers and previous attempts. Initial options are computed on demand.|
|`query`|Validated `Query`: title, location, country, days, radius and pages. Null means a later decision failed; the tool is skipped.|
|`attempts`|Executed searches, argument changes, returned count and running total of relevant ads. HTTP retries do not add entries.|
|`jobs`|Map from provider-qualified ID to `JobPosting`, including a short excerpt, dates, pay fields and source URL.|
|`fresh`|Only IDs not already in `jobs` before this search. These go to workers.|
|`rows`|The one shared worker output. A missing job ID means no successful classification. `None` means irrelevant. `[]` means relevant, no accepted skills. A list of terms means relevant with skills.|
|`invalid`, `warnings`|Unusable rows at the graph boundary and diagnostics. Earlier provider-side filtering is not included in `invalid`.|
|`metrics`|Demand, compensation, skill rankings and evidence registry before editorial choices.|
|`brief`, `markdown`|The structured report and its readable rendering. The API exposes these only after completion.|

Most updates replace a field. Workers run at the same time and all write `rows`,
so `Annotated[Observations, merge_rows]` tells LangGraph how to combine them.
Different IDs combine, identical repeats do nothing and different answers for the
same ID raise an error. Sorting keys removes completion-order differences. This
prevents double-counting; it does not make two independent model calls identical.

## Four places that use the model

Look in [backend/app/agent/model.py](../backend/app/agent/model.py). `Analyst` uses
`ChatOpenAI` as a protocol client. With the supplied template its endpoint is
Token Harbor and the chosen model is DeepSeek. The class name does not identify
the actual model. All four operations share a six-slot semaphore.

1. `intent` → `Intent`: what job, where and under which constraints?
2. `decide` → a real LangChain tool call: which allowed title should be tried now?
3. `extract` → `Extraction` containing one `Finding` per index: relevant or not,
   and which terms are explicitly present? No search tools are bound to this prompt.
4. `synthesize` → `Synthesis`: choose an approved title, reorder the supplied top
   skills and select pay, skills or scope as the emphasis. Python does the writing
   around those selections. The model cannot supply its own numerical claims.

`structured` requests strict JSON Schema. `checked` allows up to two attempts for
bad output or transient failures. Credential and most configuration failures stop
early. A failed editorial call uses the first title and ranked skills, marks `fallback`
and adds a warning. It never invents ads to make an empty result look better.

### Show the tool call on screen

Open `backend/app/tools.py:make_tool` and find `@tool(args_schema=Query)`.
`search_jobs` closes over the HTTP client and settings. `Analyst.decide` calls
`bind_tools([tool], tool_choice="required", parallel_tool_calls=False)`. The result
contains arguments, **not job listings**. `Query.model_validate` checks types and
limits. `routing.validate_query` checks the chosen title and all fixed values against
the plan. `execute_job_tools` then calls `tool.invoke`. The model never chooses a URL.

`routing.policy` prefers unused titles. Default windows are 30, 60 and 90 days.
An explicit day limit or approved window is a ceiling. Public boards use radius
zero to mean label matching. Only optional Adzuna supports distance. The graph
can stop before three searches if the target is met, 500 rows are admitted, a fetch
is partial, or no legal next query exists. If the tool is given only one allowed
title, the model has little discretion. Say that plainly.

### Where the ads come from

`backend/app/public_boards.py:PublicMarketPanel.search` searches Greenhouse, Ashby,
Lever and SmartRecruiters in parallel. `backend/app/greenhouse.py` supplies the
largest panel, location aliases and title matching. Public mode combines 109
configured endpoints, sometimes multiple boards for one employer. It reads indexes,
filters dates and place/title labels and selects candidates. Responses may come from
a 15-minute cache. `pages × 50` bounds a tool result, **not** the number of HTTP
requests. `backend/app/postings.py:deduplicate` checks ID, cleaned URL and very similar
descriptions within a matching employer, title and location. The first observation wins.

`tools.page` can try one HTTP fetch three times with bounded backoff. A retry of the
same request is not a new graph search. Missing boards get warnings. No responding
boards is an error. A successful search with zero matches is a valid result.

## Pausing, saving and restarting

`interrupt()` pauses execution; it does not leave a Python stack waiting for days.
On resume LangGraph **restarts the interrupted node from its first line**. This
time `interrupt()` returns the supplied value. A model call above it would run again.
That is why `assess_clarity` and `clarify_user` are separate. Reassessing after
new answers is intentional. The approval node follows the same replay rule.

In `backend/app/runner.py`, `Runner.resume` holds the repository lock while comparing
owner, pause ID and answer shape, marking the pause consumed and admitting work.
`Runner.execute` uses `durability="sync"` to wait for checkpoints between graph steps.
`Runner.finish` checks the latest saved state for a pause or validated output.

`backend/app/persistence.py` has three storage responsibilities:

|Storage|Question it answers|
|---|---|
|`InMemorySaver` / `PostgresSaver`|Where is this exact graph thread? Includes intermediate data and the final report.|
|`InMemoryStore` / `PostgresStore`|What did this owner explicitly prefer on a different run? `intake_request` uses `("preferences", owner)` and key `display`.|
|`Repository.records` / `talent.runs`|Which runs belong to this user, what is their current status, and was this request ID already used?|

Without `DATABASE_URL`, restarting loses all three. PostgreSQL uses the private
`talent_graph` schema for library-managed tables. The metadata projection and graph
checkpoint are separate writes. On startup, `recover` reconciles running records.
An unconsumed pause or a finished report can be restored. If an answer was accepted
but never checkpointed, `consumed_pause_id` prevents reopening that same pause.
Other unfinished work fails rather than silently repeating calls. This is not
exactly-once execution. Expired runs stop being accessible after the configured
interval; physical pruning occurs at startup. Currency preferences live separately.

## Batching and numerical calculations

`backend/app/agent/routing.py:dispatch` sends only fresh IDs, titles, locations and
excerpts with the scope. The worker replaces each ID with a local index for the model,
then uses that index to map each answer back to its original ID. `batches` limits
each group to 20 ads or about 18,000 serialized item bytes. This leaves room for
instructions, schema and output. It is
not an exact tokenizer. Even 201 ads are split, and long text can split much earlier.
`Send` starts worker tasks with at most three active per graph. A missing/duplicate
index invalidates the batch. After retries, a failed batch contributes no rows.
If none of a nonempty collection can be classified, the run stops.

In [backend/app/metrics.py](../backend/app/metrics.py):

- `calculate` counts accepted IDs, dated ads in the preceding seven days and distinct
  named employers. Unnamed ads can count toward demand but not employer count.
- `graph.py:_skill_present` checks an actual title or excerpt span before `ALIASES`
  maps `Postgres` to `PostgreSQL`, or `Golang` to `Go`. A set gives each canonical
  term one vote per ad. Percentage = votes / all relevant ads × 100, rounded to one
  decimal. Up to eight extracted terms per ad, ten ranked skills, five recommended.
- `disclosed` requires a positive, ordered non-estimated amount. Unknown units and
  other currencies can still be disclosed. Missing data is not a salary of zero.
- `annual` takes a midpoint or single supplied amount, multiplies hourly by 2,080
  or monthly by 12, and excludes unknown periods and wrong currencies. Greenhouse
  cents are divided by 100 **before** this function. USD base salary without a period
  is assumed annual. Ashby and Lever use structured units. SmartRecruiters pay is not parsed.
- `percentile` sorts all eligible observations together. At rank `(n−1) × p` it
  interpolates between neighbours. **Math example only:** for `[10, 20, 40, 100]`,
  P25 is 17.5, median 30 and P75 55. Don't average separate worker medians.

### How to defend the Austin number

In the committed [JSON](../samples/ambiguous-request/brief.json), find
`evidence.registry.median.posting_ids`. Join each to `evidence.postings[].id`.
All three MongoDB ads have a USD 126,000–248,000 range. Each midpoint is
`(126000 + 248000) / 2 = 187000`. The two Natera amounts have unknown periods.
So five of 20 disclose structured pay (25%), three are comparable, and the median
is 187,000. The figures are real but **this is one employer's US range**, not
an Austin salary benchmark. The band is withheld. In Bangalore there were four
matches and no comparable salaries. With zero matches even the disclosure rate is null.

## Confidence, outlook and evidence

`backend/app/brief.py:confidence` uses support and coverage. Support is the number
of positive observations for that insight. Below five or below 20% coverage is Low.
At least 25 and 50% coverage without a limitation can be High. Otherwise it is Medium.
These thresholds require repeated evidence, not statistical calibration. Public boards
always cap at Medium because the employer selection is biased.

|Insight|Support|Coverage used to grade it|
|---|---|---|
|Demand|Relevant ads|Relevant / unique retrieved|
|Recent|Ads in seven days|Dated / relevant|
|Pay disclosure|Ads with usable fields|Disclosed / relevant|
|Median|Comparable ads|Comparable / relevant|
|Top skill|Ads mentioning it|Mentions / relevant|
|Top employer|Leader's ads|All named ads / relevant|

Pay is also Low if fewer than two named employers support it, P75 exceeds twice P25
or P25 equals P75. Only Medium or High can yield the suggested P25–P75 band.

`brief.outlook` checks for at least 50 ads, 15 employers and 25 recent ads first:
**Hard to fill**. A weaker signal can be **Favourable** only with at least ten ads,
all dated, at most four named employers, under 25% recent, no majority employer and
sufficient coverage. Otherwise **Competitive**. A provisional neutral label is a
planning assumption, not a claim about available people.

`validate_evidence` rebuilds the report from state and the approved editorial
choices. It catches a changed number or unsupported recommendation, not an incorrect
original classification. `brief.markdown` renders the same object. For any finding
follow `evidence_id → evidence.registry → posting_ids → evidence.postings`. For a
skill, inspect `evidence.skill_mentions` for its original spelling. Full job text
and rejected postings stay out of the downloaded report.

## Authentication and deployment

`frontend/src/main.tsx` creates a separate query cache per identity. In `both` mode
`session.tsx` waits for Clerk. `api.ts` sends one credential:

- **Guest:** 32 random bytes stored as hex in `localStorage`, sent as `X-Guest-Token`.
  Losing browser storage loses access. Possession of the token grants access.
- **Clerk:** a session JWT in `Authorization: Bearer …`. `backend/app/auth.py:Identity`
  verifies the RS256 signature using the issuer's public keys, checks issuer, time,
  required claims and allowed `azp` origin, and rejects pending sessions.

The API hashes the guest token or Clerk subject and checks the resulting owner
before status, resume and exports. A different owner sees 404. The run UUID is
not a password. The backend role owns the database tables, so **the application
must enforce ownership** even with row-level security enabled.

GitHub runs `.github/workflows/ci.yml`. On successful `main` pushes it publishes
a backend image. Railway runs the selected image from `backend/Dockerfile`. Vercel
builds `frontend/`; `VITE_API_BASE` points at Railway. Supabase supplies PostgreSQL.
The backend uses session pooling because `SET search_path` and the advisory lock
belong to a database session. One replica and one worker keep the in-process job
index consistent. A new process may answer readiness while waiting for the previous
writer to leave, so check history too. See [operations](PRODUCTION_SETUP.md).

## Debug a failed run

1. Note the run UUID, status, last completed stage and time. In the browser Network
   panel look at `/api/runs/{id}` and its response. Never share authorization headers,
   guest tokens, private prompts or connection strings.
2. Check `/api/health`, `/api/ready`, then `/api/history` in the same session.
   A healthy process does not prove model or board access. A 401 suggests identity;
   404 means wrong owner or missing run; 409 means stale step or unfinished output;
   410 means expired; 422 means invalid fields; 429 means quota; 503 can mean
   configuration, lease, database, capacity or a temporary authentication outage.
3. For a pause, compare `pause.kind`, `pause_id`, required answers and `max_days`.
   Refresh to retrieve the current pause. Do not start a second analysis to resume.
4. For a failed run, look for the UUID in `run_failed` logs. They log error types,
   not provider payloads. Check `Analyst.checked` for model failures, `tools.page`
   and board warnings for retrieval, and `analyse_batches` for missing rows.
   A progress label names a completed stage, not necessarily the one that failed.
5. For a surprising number, open run notes. Check `raw = invalid + duplicates +
   analysed + unanalysed` and `analysed = irrelevant + relevant`. Check cited pay
   periods and currency, the source dates and whether one employer dominates.
6. Reproduce locally using the [README](../README.md) and [testing guide](TESTING.md).
   From `backend/`, `uv run pytest -q tests/test_graph.py -k interrupt` exercises
   the human loop. `uv run pytest -q tests/test_samples.py` checks published files.
   For a live interview use `app.main:app`, never the synthetic `tests.ui_server`.

## Four-hour study plan

|Minutes|Open and practise|Prove you understand it|
|---|---|---|
|0–25|README, Austin Markdown and JSON|Trace one salary and one skill to individual ads.|
|25–65|`agent/graph.py`, `state.py`, `routing.py`, diagram|Draw the clear and ambiguous routes without looking. Explain all three `rows` states.|
|65–100|`runner.py`, `persistence.py`, `tests/test_api.py`|Explain the three IDs, reload, simultaneous submit and crash window.|
|100–135|`agent/model.py`, `tools.py`, `public_boards.py`, `greenhouse.py`|Point to the actual tool binding. Explain why 109 boards do not mean 109 employers.|
|135–170|`postings.py`, `metrics.py`, `brief.py`, `tests/test_boundaries.py`|Calculate quartiles on paper and explain why a real median can be a poor recommendation.|
|170–195|`main.py`, `auth.py`, React session, workspace and report|Follow one browser request and explain a 404 versus a 409.|
|195–220|Run an unseen role locally, review plan, reload, inspect evidence|Explain shortfalls and recovery without switching to fabricated results.|
|220–240|Answer the questions below; rehearse [the 2:40 script](DEMO_SCRIPT.md) twice|Finish with one observed limitation and a measurable next improvement.|

## Ten difficult interview questions

1. **Is this really model-driven if Python fixes almost every argument?**
   Yes, within bounds. `intent` proposes titles, `decide` emits the required tool call
   and chooses a permitted title using previous results. If there is one choice the
   decision is constrained. Graph policy owns the search budget and routing.
2. **What exactly replays when I answer?** The interrupted node starts over.
   `interrupt()` returns my answer on replay. Intake and tool calls are outside it.
   The next clarity assessment is intentional because the information changed.
3. **Can you guarantee exactly-once resume across a process crash?** No. One writer
   serializes normal submissions. The consumed ID prevents reopening an accepted pause,
   but a crash before the graph saves the answer can fail the run. A durable queue
   and idempotent external operations would be needed for stronger guarantees.
4. **Why doesn't a slow worker corrupt coverage?** All `Send` workers in the step
   merge by ID before coverage runs. Conflicts raise rather than overwrite. Failed
   batches yield missing IDs, which are reported separately and never counted as rejections.
5. **Does “two retries” mean three network requests?** No. It means three logical
   searches at most. Each can read many indexes and details, paginate and retry
   individual HTTP calls. Five hundred is a graph admission cap, not an HTTP cap.
6. **Would you pay USD 187,000 for an Austin engineer?** I cannot justify that from
   this sample. Three ads repeat one employer's US range. The period is an assumption,
   other pay is incomparable and seniorities vary. I'd seek independent local benchmarks.
7. **Why not call a quiet market Favourable?** The panel may simply miss employers.
   A shortfall or dominant employer blocks that inference. Even a strong activity
   signal measures advertising, not candidate supply or time to fill.
8. **What does evidence validation fail to catch?** A mistake shared by the original
   calculation and its replay, omitted postings, misleading snippets and a model
   mistaking an incidental mention for a requirement. Hand-calculated fixtures and
   original-source checks help; recruiter-labelled evaluation is still missing.
9. **Why not add another Railway worker?** Each process has a separate queue,
   lock and run index. The database lease admits one writer. Scaling needs shared
   transactional claims, distributed quotas and durable execution, not a higher worker count.
10. **Does RLS protect one recruiter from another?** The application role owns
    the tables, so it normally bypasses RLS. The API verifies the credential and
    matches the hashed owner on each operation. Private schemas limit direct access;
    neither CORS nor a UUID is an authorization boundary.

For more practice, see [58 shorter questions](INTERVIEW_GUIDE.md).
