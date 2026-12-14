"""Policy is separate from prompting: models may propose actions, never override limits."""

import json
import math
import re

from langgraph.types import Send

from app.agent.state import State
from app.postings import fold
from app.schemas import COUNTRIES, Intent, Query
from app.tools import RunError

VAGUE = {
    "",
    "any",
    "anything",
    "whatever",
    "yes",
    "i don't know",
    "i dont know",
    "anywhere",
    "no idea",
    "not sure",
    "idk",
}


def vague(answer: str) -> bool:
    return fold(answer).strip(" .!?") in VAGUE


def questions(intent: Intent, state: State):
    """A vague reply cannot magically resolve a required field on reassessment."""
    if state["rounds"] and "intent" in state:
        prior = state["intent"].questions
        unanswered = [e.question for e in state["exchanges"][-len(prior) :] if vague(e.answer)]
        if unanswered:
            return unanswered
    result = []
    if fold(intent.role or "") in VAGUE | {
        "engineer",
        "developer",
        "manager",
        "analyst",
        "designer",
    }:
        result.append("Which specific role or specialism should we look for?")
    if vague(intent.location or "") or intent.country not in COUNTRIES:
        result.append("Which city and supported country should we search?")
    elif fold(intent.location) == "texas" and not re.search(
        r"statewide|whole state|all (?:of )?texas|across texas|entire state",
        state["request"] + " " + " ".join(e.answer for e in state["exchanges"]),
        re.I,
    ):
        result.append("Which city in Texas, or should we search statewide?")
    if intent.max_days is not None and not 1 <= intent.max_days <= 90:
        result.append("Which date window from 1 to 90 days should we use?")
    return (result or [q[:240] for q in intent.questions if q.strip()])[:3]


def clarity(state: State):
    if not state["intent"].questions:
        return "generate_search_plan"
    if state["rounds"] >= 2:
        raise RunError(
            "We still need a specific role and supported location. Start again with both details."
        )
    return "clarify_user"


def policy(state: State):
    """One fetch per distinct search. Never widen an explicitly approved window."""
    plan, intent, history = state["plan"], state["intent"], state["attempts"]
    ceiling = plan.days if state["review_plan"] else intent.max_days or 90
    days = min(ceiling, plan.days * (1 + len(history)))
    radius = 10 if not intent.flexible_radius else [10, 25, 50][len(history)]
    if state.get("provider") == "greenhouse":
        # The board publishes location labels, not coordinates.
        radius = 0
    used = {
        fold(a.query.title) for a in history if a.query.days == days and a.query.radius == radius
    }
    titles = [x for x in plan.titles if fold(x) not in used]
    previous = {fold(a.query.title) for a in history}
    unused = [x for x in titles if fold(x) not in previous]
    return {
        "allowed_titles": unused or titles,
        "fixed": {
            "country": intent.country,
            "location": plan.location,
            "days": days,
            "radius": radius,
            "pages": math.ceil(min(plan.target, 500 - sum(a.retrieved for a in history)) / 50),
        },
        "request": state["request"],
        "previous": [a.model_dump() for a in history],
    }


def validate_query(query: Query, options):
    if (
        query.title not in options["allowed_titles"]
        or query.model_dump(exclude={"title"}) != options["fixed"]
    ):
        raise ValueError("Out-of-plan tool call")
    return query


def coverage(state: State):
    if (
        state["attempts"][-1].relevant_total < state["plan"].target
        and len(state["attempts"]) < 3
        and sum(a.retrieved for a in state["attempts"]) < 500
        and policy(state)["allowed_titles"]
        and not state["interrupted"]
    ):
        return "broaden_search"
    return "calculate_market_metrics"


def batches(items):
    """UTF-8 byte length upper bounds byte-BPE tokens without downloading tokenizer data.
    Limit rows too, so indexed JSON responses can fit the separate output budget.
    """
    batch = []
    size = 0
    for item in items:
        cost = len(json.dumps(item, ensure_ascii=False).encode()) + 32
        if batch and (size + cost > 18000 or len(batch) >= 20):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += cost
    if batch:
        yield batch


def dispatch(state: State):
    # A worker receives only its projection, rather than all descriptions in every task.
    intent = state["intent"]
    scope = {
        "titles": state["plan"].titles,
        "location": state["plan"].location,
        "seniority": intent.seniority,
        "work_mode": intent.work_mode,
        "request": state["request"],
        "clarifications": [e.model_dump() for e in state["exchanges"]],
        "rule": "Approved titles and location supersede earlier wording.",
    }
    items = [
        state["jobs"][k].model_dump(include={"id", "title", "location", "description"})
        for k in state["fresh"]
    ]
    return [
        Send("analyse_batches", {"scope": scope, "items": part}) for part in batches(items)
    ] or "assess_search_coverage"
