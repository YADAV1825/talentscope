# Assessment traceability

M = mandatory, R = recommended, B = bonus. Paths relative to backend/app unless specified.
Initial design matrix; verification status is updated at handoff. Evaluation weights in parentheses.

|Priority / requirement|Approach and files|Verification|Status / limits|
|---|---|---|---|
|M Graph and state (25)|Python StateGraph, explicit routers and typed state, agent/{graph,state}.py|diagram and graph tests|planned|
|M Intake including optional constraints|structured intent, agent/model.py|clear and ambiguous requests|planned|
|M Human loop (20 with robustness)|interrupt, checkpoint, same thread Command, bounded clarification|resume and restart tests|planned|
|M Search plan and model tool calling|titles, location, days, target, bind_tools, tools.py|inspect calls and tool validation|planned|
|M Real jobs and dedup|Adzuna search only, postings.py|mock transport + live samples|keys pending|
|M Coverage decision|count relevant, max two expansions, shortfall warning|empty and niche cases|planned|
|M Failures|bounded retries, limits, partial analysis|429, timeouts, malformed responses|planned|
|M Demand (output 20)|counts, recent, named employers, metrics.py|posting IDs and arithmetic|planned|
|M Compensation|annual pay, disclosure, quartiles and missing data, metrics.py|unit cases|planned|
|M Skills and >200 rows|LLM extraction, aliases, dedup, merge|boundary tests|planned|
|M Structured brief (prompting 15)|Pydantic, structured LLM decisions and validated facts, brief.py|JSON and Markdown consistency|planned|
|M Summary, insights and recommendations|2–3 sentences, confidence, sample counts, title/pay/skills|brief tests|planned|
|M Outlook and notes|one label and reason, Q&A, assumptions, coverage|report review|planned|
|R Web UI, second pause|React with editable plan|Playwright|planned|
|R Parallel Send, malformed LLM retry|graph.py, model.py|batch and retry tests|planned|
|B Long-term memory|owner-scoped Store|cross-run preferences|planned|
|M Repository and README (10)|local commits, setup, limitations, env templates, no keys/PDF|clean checkout review|public publishing delegated|
|M Original logic, allowed API and costs|no market products or scraping, limits|code and terms review|planned|
|M Two real runs|samples with JSON/Markdown and Q&A|generation script|keys pending|
|M Write-up (5)|../WRITEUP.md, four topics|one page review|planned|
|M Walkthrough and live interview|DEMO_SCRIPT and INTERVIEW_GUIDE|rehearse unseen request|recording by candidate|
|R Deployment (extras 5 with B)|Railway/Vercel configuration|smoke test public URL|delegated|
|M Submission|share public repo, write-up, recording within three days|open links signed out|candidate; runtime video optional|
