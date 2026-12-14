# Assessment traceability

M = mandatory, R = recommended, B = bonus. Paths relative to backend/app unless specified.
Handoff review against the five-page brief. “Offline” means real application logic with
provider doubles. PostgreSQL checks used a local server. Evaluation weights in parentheses.

|Priority / requirement|Approach and files|Verification|Status / limits|
|---|---|---|---|
|M Graph and typed state (25)|Python StateGraph and explicit edges, agent/{graph,state,routing}.py|GRAPH.md, test_graph.py|Implemented; full state map in ARCHITECTURE.md|
|M Role, location, seniority, work mode, currency|structured Intent, agent/model.py and schemas.py|clear, ambiguous and SDK tests|Two live requests; interpretation varies by model|
|M Human loop (20 with robustness)|clarity edge, 1–3 questions, two rounds, interrupt and Command, agent/graph.py and runner.py|test_interrupt, test_bounded, live sample|Live Texas pause with scripted answers|
|M Checkpointer and same thread|persistence.py, runner.config|test_restart, reload, simultaneous resume, crash and handoff tests|Local PostgreSQL verified; earlier cloud QA is historical|
|M Plan and model-driven tool|Plan, Analyst.decide, @tool in tools.py, validate_query|test_protocol.py inspects SDK wire including invalid call|Live Token Harbor tool calls to search public boards|
|M Real postings and dedup|greenhouse.py, public_boards.py, postings.py|test_greenhouse, test_dedup, live samples|24 sample ads rechecked by ID against Greenhouse and SmartRecruiters|
|M Enough-postings edge|coverage, distinct searches, ≤2 expansions, shortfall note|test_parallel and test_partial|Both live samples expanded twice; row and plan caps can end early|
|M Small samples, vague input and API failures|agent/routing.py, tools.page, agent/graph.py, brief.py|empty and niche tests, vague replies, 429, 5xx, timeout, malformed data|Complete acquisition failure stops; a failed expansion can preserve prior evidence|
|M Demand (output 20)|metrics.calculate: count, last seven days and employers|registry reconstruction and UI review|Live; selected employers only|
|M Pay|annual midpoint, disclosure, quartiles, missing data, metrics.py|test_salary, test_quartiles, sparse pay|Austin median recomputed; Greenhouse USD base salary assumed annual if unstated, no FX|
|M Skills|structured extraction, whole spans, aliases and vote per ad, agent/graph.py and metrics.py|test_whole_skill_match and test_parallel|Live; excerpts omit details|
|M >200 rows|agent/routing.py batches, state.merge_rows|0/1/10/199/200/201/500, partial failure|Offline; 500 processed rows maximum|
|M Structured brief (prompting 15)|schemas.py, agent/model.py, brief.py|protocol test, JSON round trip and Markdown equality|Both live samples passed; no editorial fallback|
|M Summary, insights, recommendations|three sentences, confidence, sample sizes, title, optional IQR band and skills in build_brief|report review and evidence tampering tests|Implemented; unsupported pay explicitly withheld|
|M Outlook and notes|one label and reason, Q&A, assumptions, analysed counts in brief.py|browser review, API tests|Implemented; demand heuristic only|
|R Web UI with human pause|frontend/src/Workspace.tsx, Intake.tsx, Report.tsx|4 local Playwright journeys and read-only hosted Browser MCP|Candidate tested with fixtures at 4 viewports; earlier Clerk/guest results in QA_REPORT.md|
|R Second pause|approve_search_plan, Plan validation, FollowUp|edited titles, days, target, location, refresh|Candidate checked locally; live plan edit reported in earlier QA|
|R Parallel Send|routing.dispatch, graph.analyse_batches|three concurrent workers meet at a test barrier; exact merge and conflict checks|Verified via 0–500 test fixtures|
|R Malformed model retry|Analyst.checked and grounded editorial fallback|test_protocol and test_boundaries|Offline verified; no second model|
|B Long-term memory|owner-scoped Store in intake_request and persistence.py|test_clear_and_memory, test_postgres_rolling_handoff_and_preference|Verified owner isolation in memory and preference persistence in local PostgreSQL|
|M Repository and README (10)|public GitHub repo, README, screenshots, both .env.example files, .gitignore|tracked files, locked installs, secret scan, CI|Public at `https://github.com/YADAV1825/talentscope` and anon-cloned|
|M Original logic, allowed data and costs|tools.py, metrics.py, runner.py, no scraping|review against Greenhouse/Ashby/Lever/SmartRecruiters public JSON APIs|Public GETs and free-tier model; quotas apply|
|M Clear sample|samples.py → samples/clear-request|direct route, JSON/Markdown and notes|Generated live; 4 Bangalore postings (`Greenhouse` + `SmartRecruiters`)|
|M Ambiguous sample|samples.py → samples/ambiguous-request|actual pause, scripted answers, JSON/Markdown and notes|Generated live; 20 Austin postings (USD 187,000 midpoint median from one employer)|
|M Write-up (5)|WRITEUP.md in repository root, four topics|short Markdown review|Updated for local candidate|
|M Walkthrough and live interview|DEMO_SCRIPT.md and INTERVIEW_GUIDE.md|rehearse unseen request|Production URLs and 58 Q&As ready; candidate records|
|R Deployment (extras 5 with B)|Railway, Vercel, Supabase, Clerk|live Browser MCP & API checks|Public baseline reachable; candidate awaits release and hosted checks|
|M Submission|share public repo, write-up, recording within three days|open links signed out|Candidate submits recording/links|

## Engineering evaluation

See the [final review](FINAL_TECHNICAL_REVIEW.md), [historical deployment QA](QA_REPORT.md)
and [operations record](PRODUCTION_SETUP.md). The candidate must still provide and verify the recording.
