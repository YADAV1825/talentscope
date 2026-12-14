# Technical interview guide

Paths below are relative to `backend/app/` unless otherwise stated. Use the answers as
prompts to explain the code in your own words. Trace one run in [the diagram](GRAPH.md).

## Graph and state

1. **Why StateGraph?** `agent/graph.py:build_graph` makes decisions explicit: clarify or plan,
   approve or skip, dispatch or bypass empty batches, broaden or finish. A fixed chain would hide those loops.
2. **What is the state?** `agent/state.py:State` is a partial TypedDict of shared facts.
   Nodes return updates; there is no conversation transcript that later nodes must parse.
3. **Why also Pydantic?** Type hints aid developers, but JSON from a client or provider
   needs runtime checks. `schemas.py` validates domain objects; `api.py` validates requests.
4. **Why `total=False`?** Intake cannot have a brief. The graph order establishes when
   a key exists. Moving a node requires checking its prerequisites in `ARCHITECTURE.md`.
5. **What is a reducer?** `merge_rows` combines writes to the same channel in one step.
   Disjoint dictionaries unite, identical replays are harmless, conflicting values fail.
6. **Why not append results?** Appending can count the same ad twice on replay. Sorting
   keyed observations also prevents completion timing changing the tie order.
7. **What does `None` mean?** In `rows`, a present ID with null means rejected. An empty
   list means relevant but no named skills. An absent ID means no successful classification.
8. **Why no `thread_id` in State?** `runner.config` uses the server-generated run UUID as
   the checkpoint pointer. Duplicating it in model input would create two sources of truth.
9. **Where is the actual routing?** Show `add_conditional_edges` at the end of `build_graph`
   and the named functions in `agent/routing.py`. Nodes compute facts; routers choose destinations.
10. **How do you prevent loops?** `clarity` ends after two unresolved rounds, `coverage`
    after at most three searches. `runner.config` adds a recursion limit as a last guard.

## Pausing and resuming

11. **What happens on `interrupt()`?** `clarify_user` suspends the graph with a serializable
    payload. The checkpointer retains progress; the HTTP request doesn't wait for a person.
12. **How does an answer reach the graph?** `Runner.resume` validates answers in question
    order, constructs `Command(resume=value)` and passes the same config to `graph.stream`.
    On replay the interrupt returns that value.
13. **Why split assessment from clarification?** An interrupted node starts again.
    Keeping model calls in `assess_clarity` avoids paying twice just to redisplay a question.
14. **What if the answer is “Anywhere”?** `routing.questions` carries forward unresolved
    questions. After the second unsuccessful round the run ends with an actionable message.
15. **What if a user refreshes?** `frontend/src/Workspace.tsx` reads the UUID from the
    URL fragment and fetches the owner-scoped status. `pause` contains the current form.
    Unsubmitted text is not checkpointed.
16. **Can old answers approve a later step?** No. `Runner.resume` compares the interrupt ID
    and expected payload kind, then consumes the pause under the same lock. The loser gets 409.
17. **What does the second pause allow?** `approve_search_plan` accepts a validated replacement
    `Plan`: one to four titles, location, 1–90 days subject to a stricter request, target 1–500.
    Country is fixed. Review defaults off.
18. **Checkpointer versus Store?** `persistence.py` checkpoints one thread, including pending
    tasks. `intake_request` uses a Store namespace per owner for explicit currency preferences
    across threads. Neither is a vector search index.
19. **What if the service restarts?** PostgreSQL preserves pauses and final reports.
    `Runner.finish` can recognize a checkpointed pause or final output. Other interrupted
    work fails visibly to avoid blindly replaying a paid request. A running snapshot's
    `consumed_pause_id` prevents restoring an already accepted pause. In-memory data disappears.

## Model and search

20. **Where is the tool actually bound?** `Analyst.decide` uses `llm.bind_tools` on
    `make_tool`'s `@tool`. `execute_job_tools` invokes it with the validated tool arguments.
21. **What freedom does the model have?** `Analyst.intent` proposes relevant titles;
    `decide` chooses one allowed title using request and prior counts. Location, windows,
    page count and radius are constrained by `routing.policy`, not freely chosen.
22. **What if there is no tool call?** Reject missing, multiple or wrong calls and invalid
    `Query` values. `Analyst.checked` allows a second attempt, then a safe failure.
    The initial decision must succeed. A later failure can route to metrics with a warning
    if prior jobs exist. There is no disguised keyword-search fallback.
23. **How do you avoid repeated searches?** `policy` checks prior title/window/radius
    combinations and prefers unused titles. If the approved scope permits no new search,
    the graph reports the shortfall instead of replaying an identical request.
24. **What is the difference between pagination, retry and expansion?** Pagination gets
    another page of the same query. `tools.page` retries a failed transport. Only a new
    logical query consumes an expansion in `coverage`.
25. **How do rate limits work?** For jobs, retry 429/5xx and transient failures with jitter
    and bounded backoff. Honour short Retry-After values, abort long waits. 401/403 stop
    the page call. Partial retrieval is marked in notes.
26. **How do you control cost?** Bound attempts, raw rows, prompt bytes, output size,
    retries and concurrency. `Runner.start` checks owner, per-minute and global limits.
    A run quota is not a dollar guarantee; set provider budgets too.
27. **Can a job ad trigger another tool?** `EXTRACT` treats ad content as untrusted.
    Its structured model has no job tools. The server verifies indexes and skill spans.
    Text can still mislead relevance classification.
28. **What is structured output here?** `Analyst.structured` requests strict JSON Schema
    into `Intent`, `Extraction` or `Synthesis`. `build_brief` constructs `MarketBrief` from
    constrained choices plus deterministic fields. It does not regex-parse generated prose.
29. **Why not ask for the whole report in one prompt?** Even schema-valid numbers can be
    false. `verify` inside `build_brief` restricts title, skills and emphasis; only Python
    formats counts. This sacrifices some narrative variety.
30. **What if JSON is valid but wrong?** Semantic checks reject duplicate or missing indexes,
    out-of-plan queries and unsupported editorial choices. Failed synthesis uses the first
    plan title and observed rankings. Failed intake cannot invent a safe scope.
31. **How would you switch providers?** Configure `LLM_PROVIDER`, trusted `LLM_BASE_URL`,
    `LLM_MODEL` and key. This adapter needs the OpenAI-compatible Chat Completions protocol,
    structured schema and tools. A native non-compatible API needs another adapter.

## Analysis and evidence

32. **Why analyse before checking coverage?** `assess_search_coverage` counts unique
    accepted IDs, not pages. Fifty unrelated ads should not satisfy a target of thirty.
33. **How does `Send` work?** `routing.dispatch` returns a `Send` per projected batch.
    Workers run in a graph step, write the reduced rows channel and meet at coverage.
    Empty input routes directly there rather than silently ending the graph.
34. **How do you fit the context window?** `batches` caps at 20 ads and about 18k serialized
    bytes. Snippets are clipped. UTF-8 bytes conservatively bound byte-BPE data tokens; extra
    space is necessary for schema, scope, instructions and the 4,096-token output.
35. **What if a worker fails?** `analyse_batches` returns an empty update after bounded
    model failure. The missing IDs become `unanalysed`, never negative evidence.
    No successful analysis of a nonempty sample is a failure.
36. **How does deduplication work?** `postings.deduplicate` checks provider identity,
    canonical redirect URL, then long, highly similar descriptions within an exact employer,
    title and place group. Reposted templates can still conflate separate openings.
37. **Why a set per posting?** `metrics.calculate` maps spelling aliases first, then
    deduplicates. “Postgres, PostgreSQL” supplies one vote. A second ad supplies another.
38. **What is the demand denominator?** The count is unique relevant ads. Skill percentages
    use that same sample including ads without named skills. Seven-day activity uses ads with
    dates. Employer rankings exclude missing names.
39. **How do you normalize pay?** `metrics.annual` averages valid bounds or takes the single
    reported amount, multiplies monthly by 12 and hourly by 2,080, and rejects unmatched
    currency or unknown period. There is no FX service.
40. **Why distinguish disclosed and eligible?** Non-predicted pay in another currency is
    still disclosed but incomparable. `disclosed` excludes invalid ranges, predictions
    and missing prediction flags. Three eligible salaries can never justify High confidence.
41. **How do you compute quartiles?** `percentile` sorts all observations, takes rank
    `(n-1)p`, and interpolates. For `[10,20,40,100]` the middle half is 17.5–55 and median
    is 30. This is a mathematical example, not job data.
42. **Why not merge medians?** Medians discard both distribution and group size. A batch
    containing one outlier would have as much influence as a batch of 20. `calculate`
    uses all eligible per-job amounts after fan-in.
43. **How is confidence assigned?** `brief.confidence` requires support and coverage.
    Below 5 or 20% is Low. At least 25 and 50% with complete processing can be High.
    Public boards cap at Medium. A very wide or zero interquartile spread, or fewer than two
    named pay sources, makes salary confidence Low. These rules are not probabilities.
44. **What does “Hard to fill” mean?** `brief.outlook` requires at least 50 matching ads,
    15 employers and 25 recent ads. That's an advertising-pressure proxy. It cannot show
    the supply of qualified applicants or a hiring timeline.
45. **Is an empty market favourable?** No. Empty successful retrieval gives a provisional
    Competitive planning assumption and null pay. If no source responds on the first
    search, the run fails. Individual board outages appear as warnings.
46. **How can someone audit a skill?** Follow `evidence_id` to the registry, inspect the
    source IDs, join to `postings` and `skill_mentions`, then apply the alias table. The
    report drawer shows the supporting ads and calculation method.
47. **How do exports stay consistent?** `validate_evidence` recomputes the brief without
    another model call. `markdown` renders that model, and React reads its JSON. Tests
    alter support and prose to prove the check can fail.

## Security and operations

48. **Why not trust Clerk's frontend?** A caller can bypass React. `auth.Identity` verifies
    an RS256 signature against issuer JWKS, time claims, issuer and `azp`. Invalid bearer
    tokens cannot downgrade to a guest.
49. **How are guest histories protected?** A browser generates a random 256-bit capability.
    The server stores its hash as owner, and `Runner.owned` checks it before each read or
    resume. Copying that token transfers access; clearing it loses access. UUID alone isn't enough.
50. **Why session pooling?** `persistence.py` uses `SET search_path` and a session-level
    lease. A transaction pooler can move a client to another server connection. Use direct
    PostgreSQL or the session pooler and reserve up to six sessions.
51. **Why only one replica?** The run index, lock and executor are local. The advisory
    lease prevents accidental concurrent schedulers. For horizontal scale I'd replace this
    with transactional claims, durable job dispatch and distributed quota accounting.
52. **Why polling?** `Workspace.tsx:Active` polls running analyses with authorized requests
    and cancels stale reads via `AbortSignal`. It survives proxy timeouts and refresh.
    It trades more requests for simpler recovery; progress comes from graph updates.
53. **What does readiness prove?** `main.py:ready` checks provider configuration and the
    database connection. It permits cutover before the lease is acquired. Check history for
    admission. A real search is still needed to verify API rights and model access.
54. **Which tests actually use external services?** `tests/test_live.py` requires explicit
    live opt-in. `test_protocol.py` exercises actual SDK parsing with mocked HTTP. `test_restart`
    uses real PostgreSQL with mocked providers. The web journeys use the fixture server.
55. **What should you improve first?** Measure false matches, missed skills and duplicate
    errors on recruiter-labelled ads before tuning prompts or thresholds. Compare outlook
    against actual outcomes before describing it as predictive.
56. **Why Greenhouse instead of a web search?** The public Job Board API supplies
    first-publication timestamps, direct URLs, stable IDs and sometimes structured pay.
    `greenhouse.BOARDS` limits coverage to a disclosed employer panel. Search snippets
    would make duplicate detection, salary comparisons and date validation less reliable.
57. **What does the model actually search?** It selects an approved title. `Greenhouse.search`
    filters public indexes by that title and earlier choices, location labels and time.
    `pages` caps selected details in groups of 50. The tool can reuse a 15-minute cache;
    broadening changes the filter and fetches any missing details, not the employer list.
58. **How do you handle a panel's bias?** Read the board list in the run notes. Confidence
    is capped at Medium. A small sample might reflect employer selection rather than
    weak demand. The code selects at most one structured range per ad. Greenhouse
    USD base pay without a stated period is assumed annual. Verify pay geography
    before using an ad with several cities.
