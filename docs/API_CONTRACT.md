# HTTP contract

`/docs` and `/openapi.json` are generated from the running FastAPI schemas. All `/api`
requests except probes need either `Authorization: Bearer <Clerk session JWT>` or
`X-Guest-Token: <64 random hex characters>`. Never send both. Keep the token private.

|Method and route under /api|Result|
|---|---|
|GET /health, /ready|process liveness, then database connection if configured and model configuration. During handoff readiness may pass before admission. No live provider call.|
|POST /runs|202 Run; `{request, request_id: UUID, review_plan?: boolean, currency?: string}`. Reuse the same request_id to retry.|
|GET /runs/{id}|Run with latest status, progress events, safe error and optional pause|
|POST /runs/{id}/resume|202 Run; `{pause_id, answers: string[]}` in question order or `{pause_id, plan: {titles,location,days,target}}`|
|GET /runs/{id}/events|ordered list of completed graph stages; same events as status|
|GET /runs/{id}/brief|MarketBrief JSON|
|GET /runs/{id}/brief/markdown|text/markdown export|
|GET /runs/{id}/evidence|registry, `skill_mentions`, and supporting postings|
|GET /history|latest 30 unexpired runs of this owner|

Poll status only while created/running. `awaiting_clarification` or `awaiting_approval`
includes `pause` with `pause_id`, questions or plan. `completed` unlocks exports;
`failed` ends processing (brief/evidence/markdown endpoints return `409`). Reuse the same
`request_id` with identical payload to recover a `202` `Run`; a mismatched payload returns `409`.
No stream token in a URL. Error JSON: `{detail: string}`.
401 invalid credentials, 404 absent or different owner, 409 stale pause/conflict/unready output,
410 expired, 422 bad input, 429 budget, 503 configuration, JWKS outage, or capacity. Refetch after a 409.
