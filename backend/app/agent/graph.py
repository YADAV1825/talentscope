"""Actual control flow, including both human gates, conditional retry and map/reduce."""

import re
from datetime import UTC, datetime

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agent import routing
from app.agent.state import State
from app.brief import build_brief, markdown, validate_evidence
from app.metrics import calculate
from app.postings import deduplicate, fold, normalize
from app.schemas import COUNTRIES, Attempt, Exchange, JobPosting, Plan
from app.tools import RunError


def _skill_present(term: str, snippet: str) -> bool:
    """Match whole skill tokens while handling leading/trailing punctuation like .NET or C++."""
    folded = fold(term)
    if not folded:
        return False
    prefix = r"(?<!\w)" if (folded[0].isalnum() or folded[0] == "_") else ""
    suffix = r"(?!\w)" if (folded[-1].isalnum() or folded[-1] == "_") else ""
    if folded == "c":
        suffix = r"(?![\w+#])"  # C++ and C# alone are not evidence for C.
    return bool(re.search(prefix + re.escape(folded) + suffix, snippet))


def build_graph(model, tool, checkpointer, store):
    """Inject capabilities once; credentials and live clients never enter graph state."""

    def intake_request(s: State):
        namespace = ("preferences", s["owner"])
        # Only a dedicated setting persists. A one-off currency in free text is not consent.
        if s.get("currency"):
            store.put(namespace, "display", {"currency": s["currency"]})
        pref = store.get(namespace, "display")
        return {
            "provider": (tool.metadata or {})["provider"],
            "boards": [],
            "interrupted": False,
            "currency": s.get("currency") or (pref.value["currency"] if pref else None),
            "rounds": 0,
            "exchanges": [],
            "attempts": [],
            "jobs": {},
            "invalid": 0,
            "warnings": [],
        }

    def assess_clarity(s: State):
        intent = model.intent(s)
        intent.questions = routing.questions(intent, s)
        return {"intent": intent}

    def clarify_user(s: State):
        # Interrupt replays this node. Model inference and preference writes live elsewhere.
        answers = interrupt({"kind": "clarification", "questions": s["intent"].questions})
        pairs = [
            Exchange(question=q, answer=a)
            for q, a in zip(s["intent"].questions, answers, strict=True)
        ]
        return {"exchanges": s["exchanges"] + pairs, "rounds": s["rounds"] + 1}

    def generate_search_plan(s: State):
        i = s["intent"]
        titles = {fold(i.role): i.role}
        for v in i.variants:
            if v.strip():
                titles.setdefault(fold(v), v)
        # The currency preference never triggers a speculative FX conversion.
        currency = i.currency or s["currency"] or COUNTRIES[i.country]
        return {
            "plan": Plan(
                titles=list(titles.values())[:4],
                location=i.location,
                days=i.max_days or 30,
                target=30,
            ),
            "currency": currency.upper(),
        }

    def approve_search_plan(s: State):
        # Interrupt replays this node; keep all edits validated deterministically without side effects.
        max_days = s["intent"].max_days or 90
        edited = interrupt(
            {
                "kind": "approval",
                "plan": s["plan"].model_dump(),
                "country": s["intent"].country,
                "max_days": max_days,
            }
        )
        plan = Plan.model_validate(edited)
        if plan.days > max_days:
            raise ValueError("Approved days exceed request ceiling")
        return {"plan": plan}

    def decide_tool_calls(s: State):
        options = s.get("options") or routing.policy(s)
        try:
            query = model.decide(tool, options, lambda q: routing.validate_query(q, options))
        except RunError:
            # Never substitute a fabricated tool call. If an expansion cannot be
            # planned, keep earlier evidence and don't log a search that never ran.
            if not s["jobs"]:
                raise
            return {
                "query": None,
                "warnings": [
                    *s["warnings"],
                    "Search interrupted: the model could not select an expansion.",
                ],
            }
        return {"query": query}

    def execute_job_tools(s: State):
        query = s["query"]
        # A user can spend days at a pause. Anchor recency to the actual search,
        # not the HTTP submission timestamp or a later export.
        started = s["started"] if s["attempts"] else datetime.now(UTC)
        try:
            # A wider time window should also find older ads under earlier titles.
            # Only validated, already-executed queries enter this private tool context.
            prior_titles = [a.query.title for a in s["attempts"]]
            result = tool.invoke(
                query.model_dump(), config={"configurable": {"prior_titles": prior_titles}}
            )
        except RunError:
            if not s["jobs"]:
                raise
            result = {"results": [], "partial": True}
        notes = (
            ["Search interrupted; only successfully retrieved postings are included."]
            if result["partial"]
            else []
        )
        notes.extend(result.get("warnings", []))
        remaining = 500 - sum(a.retrieved for a in s["attempts"])
        raw = result["results"][:remaining]
        fresh = []
        now = datetime.now(UTC)
        for row in raw:
            try:
                fresh.append(
                    row if isinstance(row, JobPosting) else normalize(row, query.country, now)
                )
            except (ValueError, TypeError, AttributeError):
                continue
        if raw and not fresh and not s["jobs"]:
            raise RunError("No readable postings returned by the jobs provider.")
        jobs = deduplicate(s["jobs"], fresh)
        change = "Initial search"
        if s["attempts"]:
            prior = s["attempts"][-1].query
            change = ", ".join(
                f"{k}: {getattr(prior, k)} → {v}"
                for k, v in query.model_dump().items()
                if getattr(prior, k) != v
            )
        attempt = Attempt(query=query, change=change, retrieved=len(raw))
        return {
            "started": started,
            "jobs": jobs,
            "fresh": [k for k in jobs if k not in s["jobs"]],
            "attempts": s["attempts"] + [attempt],
            "warnings": list(dict.fromkeys(s["warnings"] + notes)),
            "boards": sorted(set(s["boards"]) | set(result.get("boards", []))),
            "interrupted": result["partial"],
            "invalid": s["invalid"] + len(raw) - len(fresh),
        }

    def analyse_batches(batch: dict):
        items = batch["items"]
        data = {
            "scope": batch["scope"],
            "ads": [
                {"index": n, **{k: v for k, v in ad.items() if k != "id"}}
                for n, ad in enumerate(items)
            ],
        }

        def verify(result):
            if sorted(r.index for r in result.rows) != list(range(len(items))):
                raise ValueError("Incomplete or duplicate row")
            rows = {}
            for r in result.rows:
                ad = items[r.index]
                snippet = fold(ad["title"] + " " + ad["description"])
                # Require a verbatim source span before aliasing. Snippets are untrusted.
                # Token boundaries prevent "SQL" inside "PostgreSQL" or "R" inside
                # "reporting" from being counted as separate requested skills, while
                # deduplicating case variants before applying the 8-skill cap.
                deduped = {}
                for v in r.skills:
                    cleaned = v.strip()
                    if 0 < len(cleaned) <= 60 and _skill_present(cleaned, snippet):
                        deduped.setdefault(fold(cleaned), cleaned)
                rows[ad["id"]] = list(deduped.values())[:8] if r.relevant else None
            return rows

        try:
            return {"rows": model.extract(data, verify)}
        except RunError:
            # Degrade a single failed batch to unanalysed; assess_search_coverage aborts only if all fail.
            return {"rows": {}}

    def assess_search_coverage(s: State):
        # Send branches merge before this barrier. Relevance drives retries, not raw hits.
        if s["jobs"] and not s["rows"]:
            raise RunError("The model could not analyse the postings. Please retry.")
        total = sum(v is not None for v in s["rows"].values())
        latest = s["attempts"][-1].model_copy(update={"relevant_total": total})
        return {"attempts": [*s["attempts"][:-1], latest]}

    def calculate_market_metrics(s: State):
        return {"metrics": calculate(s)}

    def generate_structured_brief(s: State):
        return {"brief": build_brief(s, model)}

    def validate_and_render(s: State):
        validate_evidence(s["brief"], s)
        return {"markdown": markdown(s["brief"])}

    graph = StateGraph(State)
    for node in (
        intake_request,
        assess_clarity,
        clarify_user,
        generate_search_plan,
        approve_search_plan,
        decide_tool_calls,
        execute_job_tools,
        analyse_batches,
        assess_search_coverage,
        calculate_market_metrics,
        generate_structured_brief,
        validate_and_render,
    ):
        graph.add_node(node)
    # Kept as an explicit node (rather than inside decide_tool_calls) so expansion emits a distinct stage event.
    graph.add_node("broaden_search", lambda s: {"options": routing.policy(s)})
    graph.add_edge(START, "intake_request")
    graph.add_edge("intake_request", "assess_clarity")
    graph.add_conditional_edges(
        "assess_clarity", routing.clarity, ["clarify_user", "generate_search_plan"]
    )
    graph.add_edge("clarify_user", "assess_clarity")
    graph.add_conditional_edges(
        "generate_search_plan",
        lambda s: "approve_search_plan" if s["review_plan"] else "decide_tool_calls",
        ["approve_search_plan", "decide_tool_calls"],
    )
    graph.add_edge("approve_search_plan", "decide_tool_calls")
    graph.add_conditional_edges(
        "decide_tool_calls",
        lambda s: "execute_job_tools" if s["query"] else "calculate_market_metrics",
        ["execute_job_tools", "calculate_market_metrics"],
    )
    graph.add_conditional_edges(
        "execute_job_tools", routing.dispatch, ["analyse_batches", "assess_search_coverage"]
    )
    graph.add_edge("analyse_batches", "assess_search_coverage")
    graph.add_conditional_edges(
        "assess_search_coverage", routing.coverage, ["broaden_search", "calculate_market_metrics"]
    )
    graph.add_edge("broaden_search", "decide_tool_calls")
    graph.add_edge("calculate_market_metrics", "generate_structured_brief")
    graph.add_edge("generate_structured_brief", "validate_and_render")
    graph.add_edge("validate_and_render", END)
    return graph.compile(checkpointer=checkpointer, store=store)
