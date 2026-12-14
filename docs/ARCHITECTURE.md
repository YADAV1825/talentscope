# Architecture and measurement

See the [actual compiled graph](GRAPH.md). Regenerate the diagram body from `backend/`:

```sh
uv run python -c 'from app.agent.graph import build_graph; print(build_graph(None,None,None,None).get_graph().draw_mermaid())'
```

The graph is the business workflow. FastAPI owns access control and scheduling; the web
client can only create, inspect and answer runs. The model never sees credentials,
checkpoint identifiers, session tokens or a provider-controlled URL as a tool destination.

## State map

`app/agent/state.py` defines a partial `TypedDict`: later keys don't exist at START.
`app/schemas.py` validates boundaries. Ordinary fields replace the old value; appending is
explicit. `runner.config` puts the run UUID in `configurable.thread_id` rather than repeating
it in state. `Record` holds ownership, idempotency, status, safe error and public progress.

|Keys|Written by|Read by / invariant|
|---|---|---|
|owner, request, review_plan|Runner.start|intake preference namespace, intent, dispatch, notes, approval edge; owner is hashed|
|currency|start, intake, plan|explicit request > chosen or stored preference > country; metrics filter|
|started|execute_job_tools|UTC start of first search, after any human delay; fixed for recency and report date|
|provider, boards, interrupted|intake and execution|tool configuration, successful board tokens and incomplete fetch flag; used for policy, coverage and attribution|
|exchanges, rounds|intake, clarify_user|reassessment and notes; two clarification pauses maximum, plus optional plan approval|
|intent|assess_clarity|clarity, planning, policy and extraction; role, place, country, seniority, mode, date ceiling, flexibility, questions and variants|
|plan|generate_search_plan, approval|policy, dispatch and report; bounded, unique titles|
|options, query|broaden_search, decide_tool_calls|`SearchOptions` and validated tool arguments; null query skips a failed expansion, never invokes the tool|
|attempts|intake, execute_job_tools, assess_search_coverage|immutable replacement of latest count; policy and notes|
|jobs, fresh|intake and execution|ID map of normalized postings, and only IDs new to this attempt for dispatch|
|invalid, warnings|intake, tool decision and execution|malformed row count and partial acquisition; coverage and report|
|rows|analyse_batches|only parallel field; sorted union by posting ID; conflicting writes fail. Missing = failed, null = irrelevant, empty list = relevant without skills|
|metrics|calculate_market_metrics|domain numbers and registry for synthesis|
|brief, markdown|generate_structured_brief, validate_and_render|final checkpoint, API and downloads; never expose an unfinished report|

## Workflow and bounds

1. Intake persists only an explicit preference in the owner's LangGraph Store namespace.
   Model extraction runs outside interrupts. Generic roles, Texas without scope, unsupported
   countries and vague answers have additional code guards. After two unresolved rounds fail
   with guidance. The interrupt node itself only collects answers. Resume passes the saved
   UUID and consumes the current interrupt ID under the admission lock.
2. The default plan uses 30 days and targets 30 matches. Explicit days replace that window.
   Approval fixes a ceiling; the country code stays fixed. Edited place text is
   syntactically checked, not independently geocoded. The model chooses one allowed
   title per search. When possible, favour unused synonyms and widen to 60/90 days.
   Greenhouse uses place labels (radius 0). Only the optional Adzuna adapter supports
   distance, expanding 10 km to 25/50 km only with location flexibility. Country never changes.
   A variant is an alternate retrieval query, not proof of a wider result set.
3. At most three distinct logical searches. `pages` limits tool output in groups of 50.
   A final partial page may be overfetched; at most 500 tool-result rows enter graph processing.
   In public mode that count is **after** within-call panel deduplication. It does not
   count the potentially much larger indexes, detail requests, or all provider duplicates.
   This bounds classification volume even when the target cannot be reached. A 12-second HTTP timeout,
   at most two transport retries, jitter and a 15-second backoff ceiling are separate from
   expansion. Abort rather than retry earlier than a long Retry-After. Later acquisition
   failure retains previous pages and stops expansion. A wholly malformed first page fails.
4. Dedup uses provider-qualified ID, URL (remove tracking, preserve identifiers such as
   `ashby_jid`), or equal normalized employer/title/location plus ≥80-character snippets
   with SequenceMatcher ratio ≥0.96. Only the duplicate check strips legal suffixes.
   First observation wins. No employer guessing. Exact repeats from later queries are free
   of additional model work. The search adapter enforces the date window; the LLM judges
   location and job fit from returned text, not independent coordinates.
5. `Send` groups up to 20 jobs or about 18,000 serialized UTF-8 bytes, whichever comes first.
   Bytes upper-bound byte-level BPE content tokens, not chat framing, schema or output.
   Use a model with at least 64k context and 4,096 output tokens. Only title, location
   and up to 1,500 snippet characters accompany scope. Worker indexes must cover every
   input exactly once; extracted terms must occur in the text. No search tool is available.
   Three concurrent workers per graph; six shared model slots. Each model operation has
   two tries, 40-second client timeout per try. These are per-call bounds, not a wall-clock SLA.
6. The barrier checks **classified relevant IDs**, not API totals. Failed rows remain outside
   the relevant sample and are reported; the demand grade counts them against coverage.
   An entirely failed extraction stops. Zero successful
   search hits instead produces a provisional brief with null pay. Expansion stops on target,
   exhausted search or row budget, partial acquisition, or no allowed new query.
7. The editor selects approved values and a qualitative action. A bad response gets one
   retry then a deterministic editorial fallback. Intake and initial tool failure stop.
   When a subsequent tool decision fails with prior evidence, a separate edge goes to
   metrics with a warning and no fictitious attempt. Validation rebuilds the report from the observations and selected choices,
   comparing facts, wording, recommendations and evidence before rendering Markdown.

## Public board sampling

The template and production select `JOBS_PROVIDER=public`. Without this setting,
`Settings` selects Greenhouse only. `PublicMarketPanel` fans out to **109 configured
endpoints**, not necessarily 109 distinct employers. Successful boards listed in the
notes are the union over attempts. There is no global market-size estimate.

|Provider|Boards / inner workers|Dates, selection and limitations|
|---|---|---|
|Greenhouse|78 / 12|`first_published`, deadline and prospect filters. Fetch `pay_transparency=true` details; reuse unchanged `updated_at` versions.|
|Ashby|24 / 8|`publishedAt`, listed rows with inline excerpts. Use one Salary component or a uniquely place-matched tier.|
|Lever|2 / 4|`createdAt` milliseconds (creation is a publication proxy), inline text and `salaryRange`.|
|SmartRecruiters|5 / 4|`releasedDate`, at most three pages of 100 per country and board. Refresh details with the index; no salary extraction.|

Each adapter locks its cache during a search. This prevents duplicate refreshes but
can delay simultaneous runs. Successful indexes last 15 minutes; individual failures
normally cool down for 60 seconds. Title tokens for the current query precede earlier
titles, then newer ads rank first. Each provider can select up to `pages × 50`
candidates before composite sorting, deduplication and truncation. Failed boards
trigger warnings; missing selected details stop expansion. No responding boards
or a first search with detail failures and no usable results fails the run.

Location aliases include Bangalore/Bengaluru. Statewide Texas searches include the state
label and several major cities. Country labels are checked where present; missing qualifiers,
homonyms, remote eligibility and unlisted suburbs can lead to errors. Seniority words are
stripped only during candidate retrieval. The model sees the original title and constraints.
Descriptions are excerpts, preferring qualifications over company introductions. The panel
skews toward tech, so confidence is at most Medium and outlook is provisional even if the
requested target is reached. Do not infer a vacancy census from these counts.

## How to audit a number

In the JSON, follow `insights[].evidence_id` to `evidence.registry[id]`, then join its
`posting_ids` to `evidence.postings[].id`. Provider IDs, retrieval time and available
source links survive; descriptions and predicted salary amounts do not appear in exports.
`evidence.skill_mentions` keeps matched terms by posting ID before alias normalization.
`sample_size` counts supporting ads, `denominator` is the comparison population. A ranked
row's `count` is the value, `percent = round(count / relevant × 100, 1)`. Pay sample counts
are membership lengths of disclosure and median. Operational counts reconcile as:

```text
raw = invalid + duplicates + unanalysed + analysed
analysed = irrelevant + relevant
```

- **Demand:** unique matches. Recent = created since analysis start minus seven days,
  excluding undated or future rows. Named employers grouped by case and whitespace,
  not by parent company. Skills are folded and aliased before a per-ad set. Top ten
  rows by count, alphabetical ties; recommendations prioritize up to five.
- **Pay:** known non-predicted, positive, ordered bounds count as disclosed even if not
  comparable. A lone bound is a point; two bounds give a midpoint. Exclude unknown periods
  and other currencies for pay statistics. Annual factors are 1, 12 and 40 × 52 for annual,
  monthly and hourly. Greenhouse divides cents by 100, rejects competing ranges and
  can isolate a named base from bonus/variable/OTE components. Explicit recognized
  unit conflicts stay unknown; a USD base salary without a stated period is assumed
  annual. Lever `per-hour-wage` and `per-year-salary` map to hourly and annual;
  `bi-week-salary` is not converted. Unlabelled Adzuna amounts are assumed annual and local; its schema
  confirms local currency, not a universal period guarantee. No inferred pay from snippets.
  Sort individual annual observations and interpolate between adjacent values at `(n−1)p`
  for p = .25, .50, .75. Round results to cents. A singleton has equal quartiles.
- **Confidence:** see `brief.confidence`. Low if support <5 or coverage <20%; High when
  support ≥25 and coverage ≥50% with no processing or target caveat; otherwise Medium.
  Five prevents a handful driving a band, 25 requires repeated evidence, the share test
  guards against selection bias. These are judgement calls, not calibrated guarantees.
  Demand coverage = relevant/unique retrieved; recent uses recent count and dated/relevant;
  employer uses leader count and named/relevant; skill uses mentions and share; disclosure
  and salary use disclosed or comparable counts divided by relevant. If P75 exceeds twice
  P25, P25 equals P75, or fewer than two named employers support the pay sample,
  pay confidence is Low regardless of count. Only Medium or High supports the IQR band.
- **Outlook:** ≥50 matches, ≥15 employers and ≥25 recent ads → Hard to fill. Otherwise
  Favourable requires ≥10 matches, 1–4 named employers, all dated, <25% recent,
  no majority employer, no acquisition/target shortfall and at least Medium demand
  confidence. Otherwise Competitive,
  including a neutral planning assumption for sparse evidence. Provisional if limited,
  demand confidence Low, a majority employer, <10 matches or dated ads, or no named employers. A one-page
  search may understate pressure. This is a demand proxy; never infer actual supply or hiring time.

## Official references

[StateGraph, reducers and Send](https://docs.langchain.com/oss/python/langgraph/graph-api) ·
[interrupt and Command](https://docs.langchain.com/oss/python/langgraph/interrupts) ·
[persistence](https://docs.langchain.com/oss/python/langgraph/persistence) ·
[PostgresSaver and PostgresStore](https://docs.langchain.com/oss/python/langgraph/add-memory) ·
[model tools and structured output](https://docs.langchain.com/oss/python/langchain/models) ·
[ChatOpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai) ·
[Token Harbor gateway](https://tokenharbor.ai/docs/getting-started/quickstart) ·
[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) ·
[Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html) ·
[Adzuna search](https://developer.adzuna.com/docs/search) and [OpenAPI](https://developer.adzuna.com/swagger/spec/test2.json).
Authentication and hosting references are in [the handoff](DEPLOYMENT_HANDOFF.md).
