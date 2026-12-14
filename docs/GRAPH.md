# Compiled graph

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	intake_request(intake_request)
	assess_clarity(assess_clarity)
	clarify_user(clarify_user)
	generate_search_plan(generate_search_plan)
	approve_search_plan(approve_search_plan)
	decide_tool_calls(decide_tool_calls)
	execute_job_tools(execute_job_tools)
	analyse_batches(analyse_batches)
	assess_search_coverage(assess_search_coverage)
	calculate_market_metrics(calculate_market_metrics)
	generate_structured_brief(generate_structured_brief)
	validate_and_render(validate_and_render)
	broaden_search(broaden_search)
	__end__([<p>__end__</p>]):::last
	__start__ --> intake_request;
	analyse_batches --> assess_search_coverage;
	approve_search_plan --> decide_tool_calls;
	assess_clarity -.-> clarify_user;
	assess_clarity -.-> generate_search_plan;
	assess_search_coverage -.-> broaden_search;
	assess_search_coverage -.-> calculate_market_metrics;
	broaden_search --> decide_tool_calls;
	calculate_market_metrics --> generate_structured_brief;
	clarify_user --> assess_clarity;
	decide_tool_calls -.-> calculate_market_metrics;
	decide_tool_calls -.-> execute_job_tools;
	execute_job_tools -.-> analyse_batches;
	execute_job_tools -.-> assess_search_coverage;
	generate_search_plan -.-> approve_search_plan;
	generate_search_plan -.-> decide_tool_calls;
	generate_structured_brief --> validate_and_render;
	intake_request --> assess_clarity;
	validate_and_render --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```
