## Architecture

I used a LangGraph `StateGraph` to make two decisions visible: do we understand the hire, and do we have enough relevant ads? I classify before checking coverage because 30 raw hits can include duplicates and unrelated jobs. Typed state keeps the request, answers, plan, attempts and postings. Parallel `Send` workers return findings by posting ID. A reducer merges them without counting a replay twice.

DeepSeek proposes title variants and calls a bound LangChain `search_jobs` tool. Python checks the arguments and allows at most two expansions. The model judges relevance, extracts skill terms and chooses among supported recommendations. Python counts each skill once per ad, calculates annual midpoint quartiles and attaches source IDs. JSON and Markdown come from one validated Pydantic brief.

## Human-in-the-loop

For `Engineer, Texas`, the graph asks which discipline and which city or statewide scope. FastAPI checks the owner and current pause ID before passing `Command(resume=...)` on the same thread. PostgreSQL stores the checkpoint. The interrupted node runs again, so I keep model calls and preference writes outside it. Two unresolved rounds end with guidance. An optional second gate lets the recruiter edit the plan before searching.

## Failure modes

The 109 configured public boards favour technology companies. In the Austin sample, Cloudflare accounted for 14 of 20 matches. All three comparable salaries came from identical MongoDB US ranges, treated as annual base pay. The USD 187,000 median describes those ads; I withheld a recommended band. Bangalore had no comparable pay. A small sample cannot establish talent supply. Short excerpts miss qualifications, and a term in an ad is not necessarily a requirement. An interrupted background run may fail rather than replay a paid call.

## What I would improve with more time

I would first ask recruiters to label relevance, duplicates and required skills for unseen roles. I would measure errors by occupation and geography before expanding the panel. To validate the outlook, I would compare its predictions with actual hiring outcomes. For multiple workers, I would replace in-process admission with durable job claims.
