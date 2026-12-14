# Assessment traceability

M = mandatory, R = recommended, B = bonus. Paths relative to backend/app unless specified.
Handoff review against the five-page brief. “Offline” means real application logic with
provider doubles. PostgreSQL checks used a local server. Evaluation weights in parentheses.

|Priority / requirement|Approach and files|Verification|Status / limits|
|---|---|---|---|
|M Graph and typed state (25)|Python StateGraph and explicit edges, agent/{graph,state,routing}.py|GRAPH.md, test_graph.py|Implemented; full state map in ARCHITECTURE.md|
|M Role, location, seniority, work mode, currency|structured Intent, agent/model.py and schemas.py|clear, ambiguous and SDK tests|Offline; actual interpretation varies by model|
|M Human loop (20 with robustness)|clarity edge, 1–3 questions, two rounds, interrupt and Command, graph.py and runner.py|test_interrupt, test_bounded, Browser MCP|Offline; free-text answers need live checks|
|M Checkpointer and same thread|persistence.py, runner.config|test_restart, reload, simultaneous resume|Confirmed local PostgreSQL; cloud pending|
|M Plan and model-driven tool|Plan, Analyst.decide, @tool in tools.py, validate_query|test_protocol.py inspects SDK wire including invalid call|Token Harbor generated a real tool call; Adzuna execution pending|
|M Real postings and dedup|Adzuna search only, postings.py|test_dedup, HTTP transport and live samples|Adapter built; actual fetch unverified|
|M Enough-postings edge|coverage, distinct searches, ≤2 expansions, shortfall note|test_parallel and test_partial|Offline; row and plan caps can end early|
|M Small samples, vague input and API failures|routing.py, tools.page, graph.py, brief.py|empty and niche tests, vague replies, 429, 5xx, timeout, malformed data|Offline; complete acquisition failure stops|
|M Demand (output 20)|metrics.calculate: count, last seven days and employers|registry reconstruction and UI review|Offline; ranked sample only|
|M Pay|annual midpoint, disclosure, quartiles, missing data, metrics.py|test_salary, test_quartiles, sparse pay|Offline; unlabelled period assumption, no FX|
|M Skills|structured extraction, whole spans, aliases and vote per ad, graph.py/metrics.py|test_whole_skill_match and test_parallel|Offline; snippets omit details|
|M >200 rows|agent/routing.py batches, state.merge_rows|0/1/10/199/200/201/500, partial failure|Offline; 500 processed rows maximum|
|M Structured brief (prompting 15)|schemas.py, agent/model.py, brief.py|protocol test, JSON round trip and Markdown equality|Offline; live quality pending|
|M Summary, insights, recommendations|three sentences, confidence, sample sizes, title, optional IQR band and skills in build_brief|report review and evidence tampering tests|Implemented; unsupported pay explicitly withheld|
|M Outlook and notes|one label and reason, Q&A, assumptions, analysed counts in brief.py|browser review, API tests|Implemented; demand heuristic only|
|R Web UI with human pause|frontend/src/Workspace.tsx, Intake.tsx, Report.tsx|four Playwright journeys|Verified guest with doubles; Clerk environment pending|
|R Second pause|approve_search_plan, Plan validation, FollowUp|edited days, target, location, refresh|Offline; no independent geocoding|
|R Parallel Send|routing.dispatch, graph.analyse_batches|exact merge tests|Offline verified|
|R Malformed model retry|Analyst.checked and grounded editorial fallback|test_protocol and test_boundaries|Offline verified; no second model|
|B Long-term memory|owner-scoped Store in intake_request and persistence.py|test_clear_and_memory, Postgres setup|Verified memory isolation; check hosted retention|
|M Repository and README (10)|local commits, README, both .env.example files, .gitignore|tracked files, locked installs, scan and build|Ready locally; public publication and fresh clone delegated|
|M Original logic, allowed data and costs|tools.py, metrics.py, runner.py, no scraping|review against official Adzuna docs|Implemented; confirm actual account rights and budgets|
|M Clear sample|app/samples.py → samples/clear-request|requires direct route, JSON/Markdown and notes|Blocked on Adzuna keys|
|M Ambiguous sample|app/samples.py → samples/ambiguous-request|requires actual pause, JSON/Markdown and notes|Blocked on Adzuna keys|
|M Write-up (5)|../WRITEUP.md, four topics|short Markdown review|Written; candidate should personalize|
|M Walkthrough and live interview|DEMO_SCRIPT.md and INTERVIEW_GUIDE.md|rehearse unseen request|Script and 55 Q&As ready; candidate records|
|R Deployment (extras 5 with B)|Railway/Vercel configuration|smoke test public URL|delegated|
|M Submission|share public repo, write-up, recording within three days|open links signed out|candidate; runtime video optional|

## Engineering self-assessment

Provisional, **not an evaluator result**: graph 22/25, human loop and robustness 16/20,
output 12/20, prompting 11/15, code and README 8/10, extras 4/5, write-up 4/5 = **77/100**.
The biggest uncertainty is relevance, quality and provenance on actual provider responses.
Missing mandatory submission artifacts can outweigh a technical score. Do not submit until
the two genuine samples, public clone and recording are accessible.
