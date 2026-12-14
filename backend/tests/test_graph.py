from threading import Barrier
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.agent.graph import build_graph
from app.agent.state import merge_rows
from app.brief import markdown, validate_evidence
from app.config import Settings
from app.persistence import checkpoint_serializer
from app.schemas import MarketBrief
from app.tools import RunError
from tests.doubles import TestAnalyst, ad, search


def make(rows, review=False, request="Data Analyst, Bangalore"):
    model = TestAnalyst()
    settings = Settings(_env_file=None, adzuna_app_id="test", adzuna_app_key="test")
    graph = build_graph(
        model, search(settings, rows), InMemorySaver(serde=checkpoint_serializer()), InMemoryStore()
    )
    start = {"request": request, "owner": "test", "review_plan": review}
    return graph, model, start, {"configurable": {"thread_id": str(uuid4())}, "max_concurrency": 3}


@pytest.mark.parametrize("size", [0, 1, 10, 199, 200, 201, 500])
def test_parallel(size):
    g, model, start, cfg = make([ad(i) for i in range(size)], True)
    pause = g.invoke(start, cfg)["__interrupt__"][0].value
    assert pause["kind"] == "approval" and not model.calls
    plan = pause["plan"] | {"target": 500, "days": 40, "location": "Edited"}
    result = g.invoke(Command(resume=plan), cfg)
    b = MarketBrief.model_validate_json(result["brief"].model_dump_json())
    assert b.demand.relevant == b.notes.analysed == size
    assert b.notes.duplicates == min(500, len(model.calls) * size) - size
    assert b.location == "Edited" and b.notes.attempts[0].query.days == 40
    assert b.compensation.median == (550000 + 5000 * (size - 1) if size else None)
    assert len(model.calls) == (1 if size == 500 else 3)
    assert {k for k in result["rows"]} == {f"adzuna:in:{i}" for i in range(size)}
    if size:
        assert {v.name: v.count for v in b.skills} == dict.fromkeys(
            ["AWS", "PostgreSQL", "React", "Python", "SQL"], size
        )
    assert markdown(b) == result["markdown"]
    b.insights[0].support += 1
    with pytest.raises(RunError):
        validate_evidence(b, result)


def test_clear_and_memory():
    g, model, start, cfg = make([ad(i) for i in range(32)])
    b = g.invoke(start | {"currency": "GBP"}, cfg)["brief"]
    assert not b.notes.exchanges and len(model.calls) == 1
    assert b.compensation.disclosed == 32 and b.compensation.eligible == 0
    assert g.invoke(start, {"configurable": {"thread_id": "next"}})["currency"] == "GBP"
    assert (
        g.invoke(start | {"owner": "other"}, {"configurable": {"thread_id": "other"}})["currency"]
        == "INR"
    )


@pytest.mark.parametrize("request_text", ["Engineer, Texas", "Developer"])
def test_interrupt(request_text):
    g, model, start, cfg = make([ad(1)], True, request_text)
    first = g.invoke(start, cfg)
    assert len(first["__interrupt__"][0].value["questions"]) == 2
    assert not g.get_state({"configurable": {"thread_id": "other"}}).values
    second = g.invoke(Command(resume=["Any", "Anywhere"]), cfg)
    assert second["__interrupt__"][0].value["kind"] == "clarification"
    third = g.invoke(Command(resume=["Software Engineering", "Austin"]), cfg)
    assert third["__interrupt__"][0].value["kind"] == "approval" and not model.calls
    assert len(third["exchanges"]) == 4


def test_bounded():
    g, _, start, cfg = make([], False, "Engineer, Texas")
    g.invoke(start, cfg)
    g.invoke(Command(resume=["Whatever", "Yes"]), cfg)
    with pytest.raises(RunError):
        g.invoke(Command(resume=["I don't know", "Anywhere"]), cfg)


def test_partial():
    rows = [ad(i) for i in range(50)]
    rows[0]["title"] = "Fail"
    rows[20]["title"] = "Unrelated"
    g, m, start, cfg = make(rows)
    m.fail_batch = True
    b = g.invoke(start, cfg)["brief"]
    assert (b.notes.unanalysed, b.notes.irrelevant, b.demand.relevant) == (20, 1, 29)
    assert b.outlook.provisional and len(m.calls) == 3


def test_sparse_pay_and_tampering():
    rows = [ad(i) | {"salary_is_predicted": str(int(i >= 3))} for i in range(40)]
    g, _, start, cfg = make(rows)
    result = g.invoke(start, cfg)
    b = result["brief"]
    assert b.compensation.disclosure_pct == 7.5 and b.compensation.eligible == 3
    assert b.recommendation.band is None
    assert next(x for x in b.insights if x.evidence_id == "median").confidence == "Low"
    b.insights[0].text = "There were 999 matches."
    with pytest.raises(RunError):
        validate_evidence(b, result)


def test_whole_skill_match():
    graph, _, start, cfg = make([ad(1) | {"description": "PostgreSQL"}])
    b = graph.invoke(start, cfg)["brief"]
    assert b.evidence.skill_mentions == {"adzuna:in:1": ["PostgreSQL"]}
    assert [v.name for v in b.skills] == ["PostgreSQL"]


def test_p0_graph_and_brief_guards():
    from app.schemas import Intent

    with pytest.raises(ValueError):
        Intent(
            role="Data\tAnalyst",
            location="Bangalore",
            country="in",
            seniority=None,
            work_mode=None,
            currency=None,
            variants=[],
            max_days=None,
            flexible_radius=False,
            questions=[],
        )

    # Wide IQR spread (> 2x P25) must withhold recommendation.band and set pay_grade Low.
    rows = [
        ad(1) | {"salary_min": 100000, "salary_max": 100000},
        ad(2) | {"salary_min": 120000, "salary_max": 120000},
        ad(3) | {"salary_min": 150000, "salary_max": 150000},
        ad(4) | {"salary_min": 400000, "salary_max": 400000},
        ad(5) | {"salary_min": 500000, "salary_max": 500000},
    ]
    g, _, start, cfg = make(rows)
    res = g.invoke(start, cfg)
    assert res["brief"].recommendation.band is None
    assert any("varies widely" in w for w in res["brief"].notes.warnings)

    # Single salary observation uses singular grammar in Markdown.
    g1, _, s1, c1 = make([ad(1)])
    r1 = g1.invoke(s1, c1)
    assert "(1 observation)." in r1["markdown"]

    # approve_search_plan rejects days exceeding intent.max_days even outside HTTP validation.
    g2, m2, s2, c2 = make([ad(1)], review=True)
    original = m2.intent
    m2.intent = lambda s: original(s).model_copy(update={"max_days": 14})
    pause = g2.invoke(s2, c2)["__interrupt__"][0].value
    assert pause["max_days"] == 14
    with pytest.raises(ValueError, match="ceiling"):
        g2.invoke(Command(resume=pause["plan"] | {"days": 15}), c2)

    # Round-1 unanswered carry-forward still validates other non-vague errors.
    from app.agent.routing import questions
    from app.schemas import Exchange

    state = {
        "request": "Engineer, Texas",
        "rounds": 1,
        "exchanges": [
            Exchange(
                question="Which specific role or specialism should we look for?", answer="Any"
            ),
            Exchange(question="Which city in Texas, or should we search statewide?", answer="Mars"),
        ],
        "intent": Intent(
            role="Engineer",
            location="Mars",
            country=None,
            seniority=None,
            work_mode=None,
            currency=None,
            variants=[],
            max_days=None,
            flexible_radius=False,
            questions=[
                "Which specific role or specialism should we look for?",
                "Which city in Texas, or should we search statewide?",
            ],
        ),
    }
    q = questions(state["intent"], state)
    assert len(q) == 2 and "supported country" in q[1]


def test_workers_overlap_and_reducer_rejects_conflicts():
    # Three batches must actually run together; sequential Send execution would
    # break the barrier. Ordinary count checks alone cannot prove concurrency.
    graph, model, start, cfg = make([ad(i) for i in range(50)])
    rendezvous = Barrier(3, timeout=5)
    extract = model.extract

    def simultaneous(data, validate):
        rendezvous.wait()
        return extract(data, validate)

    model.extract = simultaneous
    rows = graph.invoke(start, cfg)["rows"]
    assert len(rows) == 50 and merge_rows(rows, rows) == rows
    assert merge_rows({"b": None}, {"a": []}) == merge_rows({"a": []}, {"b": None})
    with pytest.raises(ValueError, match="Conflicting"):
        merge_rows(rows, {"adzuna:in:1": None})


def test_failed_model_expansion_preserves_prior_results():
    graph, model, start, cfg = make([ad(1)])
    decide = model.decide

    def unavailable(tool, policy, validate):
        if policy["previous"]:
            raise RunError("simulated outage")
        return decide(tool, policy, validate)

    model.decide = unavailable
    brief = graph.invoke(start, cfg)["brief"]
    assert brief.demand.relevant == 1 and len(brief.notes.attempts) == 1
    assert any("interrupted" in warning for warning in brief.notes.warnings)


def test_single_employer_and_degenerate_pay_are_not_market_bands():
    for rows in (
        [ad(i) | {"company": {"display_name": "One employer"}} for i in range(31)],
        [ad(i) | {"salary_min": 90000, "salary_max": 110000} for i in range(31)],
    ):
        graph, _, start, cfg = make(rows)
        b = graph.invoke(start, cfg)["brief"]
        assert b.compensation.eligible == 31 and b.recommendation.band is None
        assert next(i.confidence for i in b.insights if i.evidence_id == "median") == "Low"
