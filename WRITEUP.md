## Architecture

I built TalentScope on a LangGraph `StateGraph` because two control decisions matter more than a linear chain: whether the hiring scope is specific enough to research, and whether collected job evidence satisfies coverage targets. The typed state preserves parsed intent, clarification exchanges, editable search plans, bounded search attempts, unique `JobPosting` objects, and extracted per-posting findings keyed by ID. Intake (`Intent`), parallel batch classification (`Send` fan-out across up to 20-posting / 18 KB batches), and editorial synthesis (`Synthesis`) use strict JSON Schema outputs via DeepSeek V4.1 Flash on Token Harbor, while tool invocation binds `search_jobs` to server-validated parameters (`Query`). Crucially, `metrics.py` and `brief.py` perform every count, percentile quartile, currency check, and confidence grade deterministically in Python—preventing hallucinated compensation bands, cross-currency averaging, or dropped citations across JSON, Markdown, and interactive evidence drawers.

## Human-in-the-loop

Ambiguous requests (such as `Engineer, Texas`) pause via LangGraph `interrupt()` with 1–3 targeted questions using the run UUID as the thread ID in PostgreSQL (`PostgresSaver`), while cross-run currency preferences persist in `PostgresStore`. Resuming with `Command(resume=...)` verifies Clerk/guest ownership and single-use `pause_id` locks (rejecting concurrent or replayed submissions with HTTP 409) before continuing cleanly across browser refreshes or server restarts. Since `interrupt()` nodes replay upon resume, neither Clarification nor optional Search-Plan Approval makes LLM or job-search calls inside the interrupt node. Clarifications hard-cap at two rounds to prevent infinite prompting.

## Failure modes

Public ATS panels (109 verified boards across Greenhouse, Ashby, Lever, and SmartRecruiters under `JOBS_PROVIDER=public`, with secondary failures isolated from primary Greenhouse execution) underrepresent small or non-tech employers; curated-panel confidence is therefore capped at `Medium`. Batch extraction discards unparsed rows while flagging partial outputs `provisional`, and estimated or multi-tier pay ranges without a clear local match are omitted from quartiles rather than pooled. Rolling single-writer deploys use a non-blocking advisory lease handoff (`884314108`) to avoid dual-container deadlocks while preventing split-brain state.

## What I would improve with more time

Next, I would calibrate skill-extraction precision and confidence thresholds against recruiter-annotated hiring briefs, validate the `HiringOutlook` demand pressure rules against historical time-to-fill outcomes, move background execution to a multi-worker transactional job queue (`FOR UPDATE SKIP LOCKED`), and add licensed broad-market aggregators when niche non-tech geographies return sparse public-board volume.
