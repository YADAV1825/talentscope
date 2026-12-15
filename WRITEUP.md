# TalentScope · Architecture & Engineering Write-Up

Evidence-backed hiring market intelligence built on **LangGraph**, **FastAPI**, **PostgreSQL**, and public employer job APIs · [Live App](https://talentscope-three.vercel.app) · [Repository](https://github.com/YADAV1825/talentscope) · [Verified Samples](samples/)

---

## Architecture

TalentScope uses a typed LangGraph `StateGraph` (`build_graph` in `backend/app/agent/graph.py`) to expose two explicit control decisions: whether the hiring scope is specific enough to search (`assess_clarity`), and whether classified matches meet the target (`assess_search_coverage`). Postings are classified **before** checking coverage because raw job-board hits contain duplicates and unrelated roles that inflate naive counts.

`State` (`TypedDict`) carries the request, clarification `exchanges`, approved `plan`, validated `query`, search `attempts`, and deduplicated `jobs`. Fresh posting IDs fan out through `Send("analyse_batches", ...)` in bounded batches (`<= 20` ads, `<= 18,000` UTF-8 bytes, `max_concurrency=3`). Its single shared reducer, `merge_rows`, sorts findings by posting ID and rejects conflicting replays. Model responsibilities are narrow and schema-locked: DeepSeek (`deepseek-v4.1-flash:free`) extracts `Intent`, selects one allowed title via a bound LangChain `@tool` (`search_jobs`), labels relevance/skills, and picks a grounded `Synthesis` action. Python owns tool-argument validation (`validate_query`), the 2-expansion / 500-row cap, deduplication, verbatim skill verification (`_skill_present`), per-ad skill voting, annual midpoint quartiles, `validate_evidence`, and rendering both JSON and Markdown from one `MarketBrief`.

```mermaid
flowchart TD
    subgraph Phase1["1. Scope & Human Gates"]
        direction LR
        START(["START"]) --> INTAKE["intake_request\nStore currency preference"]
        INTAKE --> CLARITY{"assess_clarity\nIntent + code guards"}
        CLARITY -->|"Ambiguous, rounds under 2"| ASK["clarify_user\ninterrupt: 1-3 questions"]
        ASK -->|"Command resume"| CLARITY
        CLARITY -->|"Clear"| PLAN["generate_search_plan"]
        PLAN -->|"review_plan = true"| APPROVE["approve_search_plan\ninterrupt for edits"]
    end

    subgraph Phase2["2. Bounded Search & Parallel Extraction"]
        direction LR
        DECIDE["decide_tool_calls\nBound search_jobs tool"] -->|"Validated Query"| EXEC["execute_job_tools\n109 public ATS endpoints"]
        EXEC -->|"Fresh posting IDs"| BATCH["analyse_batches via Send\nUp to 20 ads per batch"]
        EXEC -->|"No fresh IDs"| COV{"assess_search_coverage"}
        BATCH --> COV
        COV -->|"Shortfall, attempts under 3"| BROAD["broaden_search\nUpdate SearchOptions"] --> DECIDE
    end

    subgraph Phase3["3. Aggregation & Evidence Check"]
        direction LR
        METRICS["calculate_market_metrics\nPure Python stats + registry"] --> BRIEF["generate_structured_brief\nEditorial Synthesis or fallback"]
        BRIEF --> VALIDATE["validate_and_render\nRecompute + build brief.md"]
        VALIDATE --> ENDNODE(["END"])
    end

    PLAN -->|"review_plan = false"| DECIDE
    APPROVE -->|"Command resume"| DECIDE
    DECIDE -->|"Expand failed with prior hits"| METRICS
    COV -->|"Target met or capped"| METRICS
```

```mermaid
flowchart LR
    subgraph Model["Probabilistic / Untrusted Boundary"]
        direction TB
        M1["ATS JSON Feeds\nGreenhouse, Ashby, Lever, SmartRecruiters"]
        M2["DeepSeek Strict JSON Schema\nIntent, Extraction, Synthesis"]
        M3["Model Tool Proposal\nSingle title from allowed_titles"]
    end

    subgraph Kernel["Deterministic Python Kernel"]
        direction TB
        K1["Policy & Tool Guard\nvalidate_query checks exact fixed fields"]
        K2["Deduplicate & Match Terms\nID, canonical URL, 0.96 snippet match,\nverbatim _skill_present"]
        K3["Market Arithmetic & Registry\ncalculate: per-ad voting, annual midpoints,\ninclusive quartiles, confidence"]
        K4["Evidence Verifier\nvalidate_evidence rebuilds MarketBrief\nfrom state before export"]
    end

    M1 --> K2
    M3 --> K1
    M2 --> K1
    M2 --> K2
    K1 --> K2 --> K3 --> K4
    K4 --> OUT["Single Validated MarketBrief\nbrief.json + brief.md"]
```

---

## Human-in-the-loop

When a prompt is underspecified (such as `Engineer, Texas`), `assess_clarity` pairs model extraction with deterministic code guards (`VAGUE` answers, bare job families, unsupported countries, Texas without city/statewide scope, invalid day windows) and routes to `clarify_user`. That node calls `interrupt()` cleanly with up to three targeted questions. Because LangGraph re-executes the interrupted node from the top on resume, all LLM calls (`assess_clarity`) and long-term preference writes (`intake_request` to `PostgresStore`) live strictly **outside** `clarify_user` and the optional `approve_search_plan` gate.

Every pause lives on the run's UUID `thread_id` in PostgreSQL (`PostgresSaver`) alongside a compact status projection in `talent.runs`. On submission, FastAPI (`Runner.resume`) verifies JWT/guest ownership (`404` otherwise), checks status and single-use `pause_id` (`409` on replay or stale tab), and stores `consumed_pause_id` before queuing `Command(resume=...)`. Two unresolved clarification rounds fail cleanly with actionable guidance instead of looping.

```mermaid
sequenceDiagram
    participant UI as Browser SPA
    participant API as FastAPI + Runner
    participant DB as PostgreSQL Runs & Checkpoints
    participant LG as LangGraph Worker

    UI->>API: POST /api/runs (Engineer, Texas)
    API->>DB: Save status = running
    API-->>UI: 202 Run ID (thread_id)
    LG->>LG: assess_clarity -> clarify_user interrupt
    LG->>DB: Persist checkpoint + pause_id P1
    API->>DB: Save awaiting_clarification (pause_id P1)
    Note over UI,DB: Browser reload re-fetches run state safely via P1
    UI->>API: POST /api/runs/{id}/resume (pause_id P1, answers)
    API->>DB: Check owner + P1, save consumed_pause_id = P1
    API-->>UI: 202 status = running
    Note over UI,API: Duplicate click with P1 returns 409 Conflict
    API->>LG: Command resume on thread_id
    LG->>DB: Reload checkpoint, merge answers, finish or gate P2
```

```mermaid
stateDiagram-v2
    direction LR
    [*] --> created
    created --> running: Admitted
    running --> awaiting_clarification: Needs scope (max 2 rounds)
    awaiting_clarification --> running: Valid pause_id
    running --> awaiting_approval: review_plan on
    awaiting_approval --> running: Plan approved
    running --> completed: Evidence verified
    running --> failed: Error or restart
```

---

## Failure modes

**Data coverage and pay interpretation limits:** The `109` configured endpoints (`78` Greenhouse, `24` Ashby, `2` Lever, `5` SmartRecruiters) skew toward technology employers, so zero hits never prove absent local demand. In the live Austin sample (`Engineer, Texas` -> `Software Engineer, Austin, Texas, USA`), `Cloudflare` supplied `14` of `20` matches, and all three comparable US salaries came from identical `MongoDB` ranges (`USD 187,000.00` median); `build_brief` keeps the observed quartiles while dropping pay confidence to `Low` and withholding a recommended band whenever comparable employers are under two or `P25 == P75`. In the Bangalore sample (`Data Analyst, Bangalore`), all `4` matches lacked structured pay (`0.0%` disclosure). Furthermore, SmartRecruiters has no pay parser, unlabelled Greenhouse USD base pay defaults to annual, and 1,500-character excerpts miss qualifications while matched terms remain keyword sightings rather than mandatory requirements.

**Runtime resilience and recovery boundaries:** HTTP calls isolate board outages (`tools.page` bounds retries with a `15s` `Retry-After` cap; secondary ATS errors warn without breaking Greenhouse). Individual batch failures degrade to unanalysed, failed post-search expansion planning retains prior evidence, and bad editorial `Synthesis` falls back deterministically to the approved title and top skills. Single-writer advisory lock `884314108` heals transient Supavisor pooler disconnects via `_reacquire_lease`, failing closed (`503`) if contested. Because `Runner` dispatches graphs in an in-process thread pool, a process restart mid-flight reconciles paused or complete checkpoints if present, or marks the run `failed` instead of re-executing paid LLM calls.

```mermaid
flowchart TD
    DATA["Sampled Public Postings\n109 Tech-Weighted ATS Endpoints"] --> SKEW["Employer Skew\nAustin sample: Cloudflare 14 of 20 ads"]
    DATA --> TEXT["1500-Char Excerpts\nKeywords matched, may be incidental"]
    DATA --> PAYCHECK{"Comparable Pay\nGuards"}

    SKEW --> PROV["Outlook marked Provisional\nConfidence capped at Medium"]
    PAYCHECK -->|"0 usable fields\nBangalore sample: 0 of 4"| NOBAND1["Null quartiles, Band = None"]
    PAYCHECK -->|"Fewer than 2 named employers\nAustin: MongoDB 3 ads only"| NOBAND2["Quartiles shown as Low confidence\nRecommended Band withheld"]
    PAYCHECK -->|"P75 equals P25 or spread above 2x"| NOBAND2
```

```mermaid
flowchart TD
    subgraph External["External API & Model Boundaries"]
        direction TB
        F1["Secondary ATS Failure\nAshby, Lever, SmartRecruiters"] --> R1["Warn + skip failed board\nGreenhouse stays live"]
        F2["HTTP 429 or 5xx\nTransient outage"] --> R2["tools.page backoff <= 15s\nSeparate from search budget"]
        F3["Batch or Expand Error\nAfter initial hits"] --> R3["Retain prior results\nAbort only on total loss"]
        F4["Editorial Synthesis\nSchema error or refusal"] --> R4["Deterministic fallback\nTop title + top skills"]
    end

    subgraph Runtime["Database & Process Boundaries"]
        direction TB
        F5["Supavisor Socket Reset\nAdminShutdown disconnect"] --> R5["_reacquire_lease lock 884314108\nHeal or fail closed 503"]
        F6["Process Restart Mid-Run\nBefore brief commit"] --> R6["Runner.recover checks PostgresSaver\nRecover pause/brief or mark failed"]
    end
```

---

## What's next

Before widening board counts or exposing higher concurrency, I would validate accuracy with domain ground truth and eliminate single-instance execution constraints:

1. **Recruiter-labelled benchmark:** Have recruiters score unseen roles/geographies on relevance, false duplicate collapses, and extracted skill precision before tuning thresholds or adding ATS boards.
2. **Outcome calibration:** Compare heuristic `HiringOutlook` tiers (`Favourable`, `Competitive`, `Hard to fill`) against realized time-to-fill and applicant volume data.
3. **Durable multi-worker execution:** Replace advisory lock `884314108`, startup-only pruning, and the single-process `ThreadPoolExecutor` (`--workers 1`) with PostgreSQL transactional job claims (`SKIP LOCKED`), a persistent command inbox for crash-proof pause resumes, and server-side rate limits resistant to guest-token rotation.
4. **Broader market data:** Layer licensed non-tech job feeds and audited FX / explicit period metadata onto the same `MarketBrief` evidence contract.

```mermaid
flowchart LR
    PROD["Unseen Production Searches"] --> LABEL["Recruiter Gold Labels\nRelevance, Dedup, Skills"]
    LABEL --> AUDIT["Stratified Error Audit\nBy Occupation & Country"]
    OUTCOME["Actual Time-to-Fill Data"] --> CAL["Calibrate Outlook\n& Confidence Cutoffs"]
    AUDIT --> EXPAND["Targeted Non-Tech\nBoard Expansion"]
    CAL --> EXPAND
```

```mermaid
flowchart LR
    subgraph Now["Current Single-Writer Topology"]
        N1["Single Uvicorn Process"] --> N2["ThreadPoolExecutor (max 3)\n& In-Memory Repository Cache"]
        N2 --> N3["Session Lock 884314108\nSupavisor Session Mode"]
    end

    subgraph Next["Target Scale-Out Topology"]
        T1["Stateless API Replicas"] --> T2["Durable Run & Command Inbox\nPostgreSQL Tables"]
        T2 --> T3["Worker Pool Claiming Jobs\nSKIP LOCKED + Checkpointer"]
    end

    Now -->|"Remove single-writer bottleneck"| Next
```
