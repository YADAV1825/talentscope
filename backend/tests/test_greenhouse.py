"""Synthetic public API responses. No network, gateway or job key required."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.agent.graph import build_graph
from app.config import Settings
from app.greenhouse import in_scope, location_label, salary
from app.public_boards import LeverPanel, PublicMarketPanel, _ashby_salary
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
    assert in_scope("Bengaluru", "in", "Bangalore, Karnataka, India")
    assert in_scope("NYC", "us", "New York, NY, United States")
    assert not in_scope("Austin", "us", "Remote, United States")
    assert in_scope("United States", "us", "Remote, United States")
    assert not in_scope("London", "gb", "London, Ontario, Canada")
    assert not in_scope("Austin", "us", "Austintown, Ohio")
    assert not in_scope("England", "gb", "Edinburgh, United Kingdom")
    assert not in_scope("Washington DC", "us", "Seattle, WA")
    assert in_scope("Washington, DC", "us", "Washington D.C., United States")
    assert (
        location_label(
            {
                "location": {"name": "Hybrid"},
                "offices": [{"name": "Austin, Texas"}],
                "metadata": [{"name": "Job Posting Location", "value": ["London, UK"]}],
            }
        )
        == "Hybrid; Austin, Texas; London, UK"
    )
    pay = {"min_cents": 1500, "max_cents": 2050, "currency_type": "USD"}
    assert salary({"pay_input_ranges": [pay]}) == (15, 20.5, "USD", "unknown")
    assert salary({"pay_input_ranges": [pay | {"title": "Hourly rate"}]})[-1] == "hourly"
    # Identical duplicate pay_input_ranges dedup cleanly; competing ranges still reject.
    base = pay | {"title": "Base salaries"}
    assert salary({"pay_input_ranges": [base, base]}) == (15, 20.5, "USD", "annual")
    assert salary({"pay_input_ranges": [pay, pay | {"min_cents": 1800}]})[0] is None
    # Multi-component Base + Target Variable + OTE isolates Base without summing OTE.
    elastic = [
        {
            "min_cents": 20000000,
            "max_cents": 30000000,
            "currency_type": "USD",
            "title": "The typical starting salary range for this role is:",
            "blurb": "Includes base salary.",
        },
        {
            "min_cents": 10000000,
            "max_cents": 15000000,
            "currency_type": "USD",
            "title": "The typical starting Target Variable range for this role is:",
            "blurb": "",
        },
        {
            "min_cents": 30000000,
            "max_cents": 45000000,
            "currency_type": "USD",
            "title": "The typical starting On-Target Earnings (OTE) range for this role is:",
            "blurb": "",
        },
    ]
    assert salary({"pay_input_ranges": elastic}) == (200000, 300000, "USD", "annual")
    # HTML pay-transparency block recovers explicit period when blurb is omitted.
    html_job = {
        "pay_input_ranges": [
            {
                "min_cents": 12000000,
                "max_cents": 15000000,
                "currency_type": "USD",
                "title": "US Pay Range",
                "blurb": "",
            }
        ],
        "content": '&lt;div class="pay-transparency"&gt;&lt;p&gt;Base salaries are paid per year.&lt;/p&gt;&lt;/div&gt;',
    }
    assert salary(html_job) == (120000, 150000, "USD", "annual")


def test_public_multi_ats_and_secondary_isolation(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("fixture",))
    monkeypatch.setattr("app.public_boards.ASHBY_BOARDS", (("ash", "Ash Co"), ("ashdown", "Down")))
    monkeypatch.setattr("app.public_boards.LEVER_BOARDS", (("lev", "Lev Co"),))
    monkeypatch.setattr("app.public_boards.SR_BOARDS", (("sr", "SR Co"),))
    now_iso = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    now_ms = int((datetime.now(UTC) - timedelta(days=1)).timestamp() * 1000)

    def handler(request):
        host = request.url.host
        path = request.url.path
        if host == "boards-api.greenhouse.io":
            if path.endswith("/jobs"):
                return httpx.Response(
                    200,
                    json={
                        "jobs": [
                            entry(1, 3, "Bengaluru, India")
                            | {
                                "metadata": [
                                    {"name": "Job Posting Location", "value": ["Bengaluru, India"]}
                                ]
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json=entry(1, 3, "Bengaluru, India")
                | {"content": "<p>Requirements: SQL Python</p>"},
            )
        if host == "api.ashbyhq.com":
            if "ashdown" in path:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "a1",
                            "title": "Senior Data Analyst",
                            "location": "Remote",
                            "secondaryLocations": [{"location": "Bangalore, India"}],
                            "publishedAt": now_iso,
                            "jobUrl": "https://jobs.ashbyhq.com/ash/a1?utm_source=x",
                            "descriptionPlain": "Strong SQL and dbt skills required for analytics pipelines across our enterprise teams.",
                            "isListed": True,
                            "compensation": {
                                "compensationTiers": [
                                    {
                                        "title": "India - Bengaluru",
                                        "components": [
                                            {
                                                "compensationType": "Salary",
                                                "interval": "1 YEAR",
                                                "currencyCode": "INR",
                                                "minValue": 2400000,
                                                "maxValue": 3200000,
                                            }
                                        ],
                                    },
                                    {
                                        "title": "United States",
                                        "components": [
                                            {
                                                "compensationType": "Salary",
                                                "interval": "1 YEAR",
                                                "currencyCode": "USD",
                                                "minValue": 140000,
                                                "maxValue": 180000,
                                            }
                                        ],
                                    },
                                ]
                            },
                        },
                        {
                            "id": "a2-dup-url",
                            "title": "Senior Data Analyst",
                            "location": "Bangalore, India",
                            "secondaryLocations": [],
                            "publishedAt": now_iso,
                            "jobUrl": "https://jobs.ashbyhq.com/ash/a1",
                            "descriptionPlain": "Different marketing tracking vs clean canonical URL collapses cleanly.",
                            "isListed": True,
                        },
                    ]
                },
            )
        if host == "api.lever.co":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "l1",
                        "text": "Data Analyst",
                        "categories": {
                            "location": "Bengaluru, India",
                            "allLocations": ["Bengaluru, India"],
                        },
                        "createdAt": now_ms,
                        "hostedUrl": "https://jobs.lever.co/lev/l1",
                        "descriptionPlain": "SQL and experimentation analysis.",
                    }
                ],
            )
        if host == "api.smartrecruiters.com":
            return httpx.Response(503)
        return httpx.Response(404)

    monkeypatch.setattr("app.tools.time.sleep", lambda *_: None)
    settings = Settings(_env_file=None, jobs_provider="public", tokenharbour_api="test")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        graph = build_graph(
            TestAnalyst(), make_tool(settings, client), InMemorySaver(), InMemoryStore()
        )
        result = graph.invoke(
            {"request": "Data Analyst, Bangalore", "owner": "test", "review_plan": False},
            config("public-panel"),
        )
    b = result["brief"]
    sources = {p.source for p in b.evidence.postings}
    assert sources == {"Greenhouse", "Ashby", "Lever"}
    # Tracking query duplicate a2-dup-url collapses with a1, leaving 3 unique postings.
    assert len(b.evidence.postings) == 3
    ash = next(p for p in b.evidence.postings if p.source == "Ashby")
    assert ash.salary_min == 2400000 and ash.currency == "INR"
    assert any("SmartRecruiters" in w for w in b.notes.warnings)
    assert any("ashdown" in w for w in b.notes.warnings)
    assert b.source.startswith("Public Employer Boards")


def test_smartrecruiters_india_and_corporate_suffix_dedup(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("fixture",))
    monkeypatch.setattr("app.public_boards.ASHBY_BOARDS", (("ash", "Synthetic company PLC"),))
    monkeypatch.setattr("app.public_boards.LEVER_BOARDS", ())
    monkeypatch.setattr("app.public_boards.SR_BOARDS", (("sr", "SR Co"),))
    now_iso = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    shared_desc = (
        "Lead end-to-end analytics, build clean data models in dbt and SQL, "
        "and partner closely with product and growth teams across regional hubs."
    )

    def handler(request):
        host, path = request.url.host, request.url.path
        if host == "boards-api.greenhouse.io":
            if path.endswith("/jobs"):
                return httpx.Response(200, json={"jobs": [entry(1, 2, "Bengaluru, India")]})
            return httpx.Response(
                200,
                json=entry(1, 2, "Bengaluru, India")
                | {"company_name": "Synthetic company Inc.", "content": shared_desc},
            )
        if host == "api.ashbyhq.com":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "dup-corp",
                            "title": "Senior Data Analyst",
                            "location": "Bengaluru, India",
                            "secondaryLocations": [],
                            "publishedAt": now_iso,
                            "jobUrl": "https://jobs.ashbyhq.com/ash/dup-corp",
                            "descriptionPlain": shared_desc,
                            "isListed": True,
                        }
                    ]
                },
            )
        if host == "api.smartrecruiters.com":
            if path.endswith("/postings"):
                return httpx.Response(
                    200,
                    json={
                        "content": [
                            {
                                "id": "sr1",
                                "name": "Data Analyst",
                                "company": {"name": "SR Co"},
                                "location": {"fullLocation": "Bengaluru, Karnataka, India"},
                                "releasedDate": now_iso,
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "id": "sr1",
                    "postingUrl": "https://jobs.smartrecruiters.com/sr/sr1",
                    "jobAd": {"sections": {"qualifications": {"text": "SQL Tableau required."}}},
                },
            )
        return httpx.Response(404)

    settings = Settings(_env_file=None, jobs_provider="public", tokenharbour_api="test")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        graph = build_graph(
            TestAnalyst(), make_tool(settings, client), InMemorySaver(), InMemoryStore()
        )
        result = graph.invoke(
            {"request": "Data Analyst, Bangalore", "owner": "test", "review_plan": False},
            config("sr-corp-dedup"),
        )
    b = result["brief"]
    sources = {p.source for p in b.evidence.postings}
    assert sources == {"Greenhouse", "SmartRecruiters"}
    assert len(b.evidence.postings) == 2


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


def test_salary_components_and_market_specific_units(monkeypatch):
    def gh(title):
        return salary(
            {
                "pay_input_ranges": [
                    dict(title=title, min_cents=2000, max_cents=3000, currency_type="USD")
                ]
            }
        )

    assert gh("Annual bonus")[0] is None and gh("On-target earnings (OTE)")[0] is None
    assert gh("Weekly base salary")[-1] == gh("Annual or hourly rate")[-1] == "unknown"
    assert gh("Base salary per hour")[-1] == "hourly"
    # Filtering an invalid local tier must not make the remaining foreign tier global.
    tier = {
        "title": "New York",
        "components": [
            dict(
                compensationType="Salary",
                minValue=100000,
                maxValue=130000,
                currencyCode="USD",
                interval="1 YEAR",
            )
        ],
    }
    row = {"compensation": {"compensationTiers": [tier, {"title": "Austin", "components": []}]}}
    assert _ashby_salary(row, "Austin", "us")[0] is None

    monkeypatch.setattr("app.public_boards.LEVER_BOARDS", (("fixture", "Example"),))
    rows = [
        dict(
            id=str(i),
            text="Data Analyst",
            categories={"location": "Austin"},
            createdAt=int(datetime.now(UTC).timestamp() * 1000),
            salaryRange=dict(min=20, max=30, currency="USD", interval=iv),
        )
        for i, iv in enumerate(["per-hour-wage", "per-year-salary", "bi-week-salary"])
    ]
    result = LeverPanel(lambda *_: rows).search(["Data Analyst"], "Austin", "us", 30, 50)
    assert {p.provider_id: p.period for p in result["results"]} == {
        "0": "hourly",
        "1": "annual",
        "2": "unknown",
    }


def test_composite_does_not_hide_missing_details(monkeypatch):
    monkeypatch.setattr("app.greenhouse.BOARDS", ("fixture",))
    monkeypatch.setattr("app.public_boards.ASHBY_BOARDS", ())
    monkeypatch.setattr("app.public_boards.LEVER_BOARDS", ())
    monkeypatch.setattr("app.public_boards.SR_BOARDS", (("fixture", "Example"),))

    def get(url, params, field):
        if field == "jobs":
            return [entry(1, 1), entry(2, 1)]
        if field == "content":
            return [
                dict(
                    id="x",
                    name="Data Analyst",
                    location={"city": "Bangalore"},
                    releasedDate=entry(1, 1)["first_published"],
                )
            ]
        return entry(1, 1) if url.endswith("/jobs/1") else None

    result = PublicMarketPanel(get).search(["Data Analyst"], "Bangalore", "in", 30, 50)
    assert result["partial"] and [p.id for p in result["results"]] == ["greenhouse:fixture:1"]
    assert all(
        any(name in w for w in result["warnings"]) for name in ("Greenhouse", "SmartRecruiters")
    )
