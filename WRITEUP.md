## Architecture

I used a LangGraph StateGraph because two decisions matter more than a fixed sequence:
is the request clear, and have we found enough relevant jobs? The state keeps the hiring
scope, search attempts, unique postings and results keyed by posting ID. A LangChain tool
lets the model choose a search within a validated plan. I analyse new postings in parallel
before checking coverage, so duplicate or unrelated results cannot fill the target.
Python computes the numbers from individual ads. The model chooses a title, skill order
and recommendation focus from supported options. JSON and Markdown share one validated brief.

## Human-in-the-loop

An ambiguous request pauses with up to three questions. The API saves the run ID as the
checkpoint thread ID. Answering resumes that thread, then the graph checks the scope again.
The pause node can run twice, so I kept model calls and job searches outside it.
There is also an optional plan review. A stale answer cannot approve a later step.

## Failure modes

I search selected public Greenhouse boards, so small employers and non-tech sectors
are underrepresented. A skill may be missing from the excerpt even when the full ad
requires it. Similar ads may describe separate openings. I exclude estimated salaries,
keep different currencies separate and withhold a pay recommendation when evidence is weak.
After two expansions the brief reports any shortfall. Complete source failure stops the
run. The outlook uses advertising pressure; it cannot tell us how many candidates exist.

## What I would improve with more time

I would label a small set of roles and locations with a recruiter, measure relevance
and skill extraction errors, and review the confidence thresholds against those examples.
I would also test the outlook against real hiring outcomes and add a second licensed
posting source for locations with thin coverage.
