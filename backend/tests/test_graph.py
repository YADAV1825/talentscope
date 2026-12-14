from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.agent.graph import build_graph
from app.brief import markdown, validate_evidence
from app.config import Settings
from app.schemas import MarketBrief
from app.tools import RunError
from tests.doubles import TestAnalyst, ad, search


def make(rows, review=False, request="Data Analyst, Bangalore"):
    model = TestAnalyst()
    settings = Settings(_env_file=None, adzuna_app_id="test", adzuna_app_key="test")
    graph = build_graph(model, search(settings, rows), InMemorySaver(), InMemoryStore())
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
