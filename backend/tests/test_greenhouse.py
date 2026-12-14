"""Synthetic public API responses. No network, gateway or job key required."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.agent.graph import build_graph
from app.config import Settings
from app.greenhouse import in_scope, salary
from app.runner import config
from app.tools import RunError, make_tool
from tests.doubles import TestAnalyst


def entry(key, age, city="Bengaluru, India"):
    return {
        "id": key,
        "internal_job_id": key,
        "title": "Senior Data Analyst",
        "first_published": (datetime.now(UTC) - timedelta(days=age)).isoformat(),
        "company_name": "Synthetic company",
        "location": {"name": city},
        "absolute_url": f"https://example.org/jobs/{key}",
    }


def test_public_board_graph(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("fixture", "unavailable"))
    calls = []
    rows = [
        entry(1, 35),
        entry(2, 95),
        entry(3, 1, "London"),
        entry(4, 1) | {"internal_job_id": None},
        entry(5, -1),
        entry(6, 1) | {"application_deadline": entry(1, 1)["first_published"]},
    ]

    def handler(request):
        calls.append(request.url.path)
        assert request.url.host == "boards-api.greenhouse.io"
        assert "authorization" not in request.headers
        if "unavailable" in request.url.path:
            return httpx.Response(404)
        if request.url.path.endswith("/jobs"):
            assert not request.url.query
            return httpx.Response(200, json={"jobs": rows})
        assert request.url.path.endswith("/jobs/1")
        assert dict(request.url.params) == {"pay_transparency": "true"}
        return httpx.Response(
            200,
            json=rows[0]
            | {
                "content": "Company bio. " * 170 + "<p>Requirements: SQL Python</p>",
                "pay_input_ranges": [
                    {
                        "min_cents": 10000000,
                        "max_cents": 20000000,
                        "currency_type": "INR",
                        "title": "Annual pay",
                    }
                ],
            },
        )

    settings = Settings(_env_file=None, jobs_provider="greenhouse", tokenharbour_api="test")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        graph = build_graph(
            TestAnalyst(), make_tool(settings, client), InMemorySaver(), InMemoryStore()
        )
        result = graph.invoke(
            {"request": "Data Analyst, Bangalore", "owner": "test", "review_plan": False},
            config("board"),
        )
    b = result["brief"]
    assert [a.retrieved for a in b.notes.attempts] == [0, 1, 1]
    assert b.notes.duplicates == 1 and len(calls) == 3
    assert b.evidence.postings[0].id == "greenhouse:fixture:1"
    assert b.compensation.median == 150000
    assert sorted(b.evidence.skill_mentions["greenhouse:fixture:1"]) == ["Python", "SQL"]
    assert "unavailable" in b.notes.warnings[0]
    assert "Greenhouse" in result["markdown"] and "Adzuna" not in result["markdown"]


@pytest.mark.parametrize("status", [404, 200])
def test_unavailable_source_is_not_zero_demand(monkeypatch, status):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("test",))

    def handler(request):
        if request.url.path.endswith("/jobs"):
            return httpx.Response(status, json={"jobs": [entry(1, 1)]})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        tool = make_tool(Settings(_env_file=None, jobs_provider="greenhouse"), client)
        with pytest.raises(RunError):
            tool.invoke(
                dict(
                    title="Data Analyst",
                    location="Bangalore",
                    country="in",
                    days=30,
                    radius=0,
                    pages=1,
                )
            )


def test_location_and_pay_boundaries():
    assert in_scope("Austin, TX", "us", "Atlanta; Austin; Boston")
    assert in_scope("Texas", "us", "Dallas, TX")
    assert not in_scope("London", "gb", "London, Ontario, Canada")
    assert not in_scope("Austin", "us", "Austintown, Ohio")
    pay = {"min_cents": 1500, "max_cents": 2050, "currency_type": "USD"}
    assert salary({"pay_input_ranges": [pay]}) == (15, 20.5, "USD", "unknown")
    assert salary({"pay_input_ranges": [pay | {"title": "Hourly rate"}]})[-1] == "hourly"
    assert salary({"pay_input_ranges": [pay, pay]})[0] is None


def test_detail_recheck_and_naive_deadline_not_partial(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("fixture",))
    row = entry(1, 1) | {"application_deadline": "2099-12-31"}

    def handler(request):
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json={"jobs": [row]})
        # Detail location changed to another city after index fetch; not an HTTP failure.
        return httpx.Response(
            200, json=row | {"location": {"name": "London, UK"}, "content": "SQL"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        tool = make_tool(Settings(_env_file=None, jobs_provider="greenhouse"), client)
        result = tool.invoke(
            dict(
                title="Data Analyst",
                location="Bangalore",
                country="in",
                days=30,
                radius=0,
                pages=1,
            )
        )
    assert not result["partial"] and result["results"] == []


def test_transient_board_failure_retries_after_cooldown(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("ok", "flaky"))
    monkeypatch.setattr("app.tools.time.sleep", lambda *_: None)
    clock = [1000.0]
    monkeypatch.setattr("app.greenhouse.time.monotonic", lambda: clock[0])
    flaky_calls = 0

    def handler(request):
        nonlocal flaky_calls
        if "flaky" in request.url.path:
            flaky_calls += 1
            if flaky_calls <= 3:
                return httpx.Response(503)
            return httpx.Response(200, json={"jobs": []})
        return httpx.Response(200, json={"jobs": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        tool = make_tool(Settings(_env_file=None, jobs_provider="greenhouse"), client)
        first = tool.invoke(
            dict(
                title="Data Analyst", location="Bangalore", country="in", days=30, radius=0, pages=1
            )
        )
        clock[0] += 65.0
        second = tool.invoke(
            dict(
                title="Data Analyst", location="Bangalore", country="in", days=30, radius=0, pages=1
            )
        )
    assert first["boards"] == ["ok"]
    assert second["boards"] == ["ok", "flaky"]
