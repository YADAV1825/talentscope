# Decision records

|Problem|Options considered|Decision and reason|Trade-off|Revisit when|
|---|---|---|---|---|
|Get real ads without a payment card|Search snippets, mock data, employer APIs, keyed aggregator|Greenhouse public GET endpoints return first publication date, stable IDs, pay fields and direct URLs. No scraping or job credentials.|Selected employers skew toward tech, locations are text, coverage varies|Broader licensed feeds are available or recruiter benchmarks show gaps|
|Explain routing to an interviewer|Agent loop, chain, graph|StateGraph exposes both decisions and replay points|More explicit state|New tools require autonomous multi-step reasoning|
|Use pay data safely|Ask the model for totals, aggregate in Python|Python owns facts; model selects schema-bound actions, preserving traceability|Less flexible prose|A claim-level verifier can handle richer narrative|
|Determine search sufficiency|Raw count or classify first|Classify each new batch before routing because unrelated ads inflate coverage|Earlier model cost|A labelled relevance benchmark supports a cheaper prefilter|
|Prevent duplicated work|Append lists or keyed union|ID map, sorted merge, conflict detection; first-seen posting wins|Later variants may contain richer details|Source includes update/version metadata|
|Respect a search budget|Let model paginate freely or constrain one call|One title choice per logical search, validated parameters and server pagination|May miss useful combinations|Quota and recall tests support more queries|
|Handle context size|One prompt, tokenizer, byte ceiling|Conservative byte and item caps plus Send; no runtime vocabulary downloads|Small batches may cost more|New model tokenizer or longer full descriptions|
|Compare salary observations|Parse prose, convert FX, restrict structured fields|Advertised, comparable annual midpoints; keep disclosure separate|May return no band outside local currency|Reliable FX snapshots and explicit units available|
|Decide confidence and outlook|Model judgement or simple thresholds|Visible rules tied to observed counts and coverage, with provisional flags|Uncalibrated, sensitive to sample selection|Real hiring outcomes and recruiter labels exist|
|Resume after a human pause|Restart from text, save thread|Official checkpointer and immutable pause ID; no side effects before interrupt|Checkpoint schema must stay compatible|Changing graph during active runs|
|Remember preferences|Local storage, append to state, Store|Namespaced Store for explicitly chosen currency across threads|Preference survives run expiry|Users need preference deletion or multiple teams|
|Persist reports|Duplicate final tables, checkpoint only|Validated report in final checkpoint, compact indexed metadata table for history|Reading a brief also loads final state|Many large reports or independent retention rules|
|Keep HTTP responsive|Long request, queue, bounded executor|Three workers and a single process; database lease prevents two schedulers|No rolling overlap or automatic in-flight replay|Production volume or uptime requires durable transactional claims|
|Deliver progress|SSE, sockets, polling|Poll only active runs with auth headers; stage updates survive refresh and proxies|Up to a poll interval of latency; extra reads|High concurrency or need token streaming|
|Separate owners|Mandatory sign-in, anonymous ID, bearer capability|Optional Clerk with verified JWT or high-entropy guest capability and global budget|Guest token can be lost or copied; browser storage depends on XSS prevention|Handling sensitive customer data or untrusted high traffic|
|Visualize ranks and ranges|Chart package, native geometry|Accessible buttons and CSS widths from measured values, Radix focus management|Limited chart complexity|Interactive time series or comparisons|
