from datetime import UTC, datetime, timedelta

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage

from app.agent.graph import _skill_present
from app.agent.model import Analyst
from app.agent.routing import batches, validate_query
from app.brief import confidence, outlook
from app.config import Settings
from app.metrics import annual, calculate, percentile
from app.postings import deduplicate, fold, normalize
from app.schemas import DemandMetrics, SkillMetric
from app.tools import RunError, make_tool, page, retry_delay
from tests.doubles import ad


@pytest.mark.parametrize(
    "period,expected", [("hourly", 20800), ("monthly", 120), ("annual", 10), ("weekly", None)]
)
def test_salary(period, expected):
    def value(**fields):
        return annual(
            normalize(
                ad(1) | dict(salary_period=period, salary_min=10, salary_max=None) | fields,
                "us",
                datetime.now(UTC),
            ),
            "USD",
        )

    assert value() == expected
    assert all(
        x is None
        for x in [
            value(salary_is_predicted="1"),
            value(currency="GBP"),
            value(salary_min=None),
            value(salary_max=5),
            value(salary_is_predicted=None),
            value(salary_min=-1),
        ]
    )


def test_quartiles():
    assert [percentile([100, 40, 20, 10], p) for p in (0.25, 0.5, 0.75)] == [17.5, 30, 55]


def test_dedup():
    rows = [
        ad(1),
        ad(1),
        ad(2) | {"redirect_url": "https://example.org/land/ad/23?a=1"},
        ad(3) | {"redirect_url": "https://example.org/land/ad/23?a=2"},
    ]
    jobs = [normalize(x, "in", datetime.now(UTC)) for x in rows]
    assert len(deduplicate({}, jobs)) == 2


def test_backoff(monkeypatch):
    delays = []
    monkeypatch.setattr("app.tools.time.sleep", delays.append)
    stream = iter(
        [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(503),
            httpx.Response(200, json={"results": []}),
        ]
    )
    with httpx.Client(transport=httpx.MockTransport(lambda r: next(stream))) as c:
        assert page(c, "https://example.org", {}) == []
    assert delays[0] == 2 and len(delays) == 2
    for code in [401, 403, 500, 200, None]:

        def handler(r, code=code):
            if not code:
                raise httpx.ReadTimeout("test")
            return httpx.Response(code, text="bad")

        with httpx.Client(transport=httpx.MockTransport(handler)) as c, pytest.raises(RunError):
            page(c, "https://example.org", {})


def test_model_tool_binding_and_malformed(monkeypatch):
    # Exercise the actual ChatOpenAI tool/schema adapters, replacing only model inference.
    settings = Settings(_env_file=None, llm_api_key="test")
    analyst = Analyst(settings)
    tool = make_tool(settings, httpx.Client())
    fixed = dict(location="Austin", country="us", days=30, radius=10, pages=1)
    policy = {"fixed": fixed, "allowed_titles": ["Engineer"]}
    responses = iter(
        [
            AIMessage(content=""),
            AIMessage(
                content="",
                tool_calls=[dict(name="search_jobs", args=fixed | {"title": "Engineer"}, id="one")],
            ),
        ]
    )

    def invoke(self, *args, **kwargs):
        assert kwargs["tools"][0]["function"]["name"] == "search_jobs"
        return next(responses)

    monkeypatch.setattr(type(analyst.llm), "invoke", invoke)
    assert analyst.decide(tool, policy, lambda q: validate_query(q, policy)).location == "Austin"
    with pytest.raises(RunError):
        analyst.decide(tool, policy, lambda q: q)


def test_malformed_structure(monkeypatch):
    analyst = Analyst(Settings(_env_file=None, llm_api_key="test"))
    responses = iter([AIMessage(content="bad"), AIMessage(content='{"rows":[]}')])
    # JSON schema parser expects provider-parsed output rather than free text.
    monkeypatch.setattr(type(analyst.llm), "invoke", lambda *a, **kw: next(responses))
    with pytest.raises(RunError):
        analyst.extract({}, lambda x: x)


def test_null_adzuna_defaults_and_skill_boundaries():
    job = normalize(
        ad(1) | {"salary_period": None, "currency": None},
        "us",
        datetime.now(UTC),
    )
    assert job.period == "annual" and job.currency == "USD"
    assert _skill_present("C++", fold("Modern C++17 services"))
    assert _skill_present(".NET", fold("Backend ASP.NET Core APIs"))
    assert not _skill_present("SQL", fold("PostgreSQL database"))
    assert not _skill_present("R", fold("Financial reporting"))
    assert not _skill_present("C", fold("C++ and C#"))


def test_long_retry_after_and_non_retryable_4xx():
    with pytest.raises(RunError):
        retry_delay("20", 0)
    analyst = Analyst(Settings(_env_file=None, llm_api_key="test"))
    calls = 0

    def bad_request():
        nonlocal calls
        calls += 1
        req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        resp = httpx.Response(400, request=req)
        raise openai.BadRequestError("invalid payload", response=resp, body=None)

    with pytest.raises(RunError):
        analyst.checked(bad_request)
    assert calls == 1


def test_mixed_units_disclosure_aliases_and_recency():
    """Synthetic hand-calculated distribution, deliberately including ineligible rows."""
    now = datetime(2026, 10, 31, tzinfo=UTC)
    # Comparable values sorted: 41,600; 60,000; 80,000; 100,000.
    fields = [
        dict(salary_min=18, salary_max=22, salary_period="hourly"),
        dict(salary_min=4000, salary_max=6000, salary_period="monthly"),
        dict(salary_min=80000, salary_max=None),
        dict(salary_min=80000, salary_max=120000),
        dict(currency="EUR"),
        dict(salary_period="unknown"),
        dict(salary_min=None, salary_max=None),
        dict(salary_is_predicted="1"),
        dict(salary_min=100, salary_max=50),
        dict(salary_min=True),
    ]
    jobs = {}
    for i, item in enumerate(fields):
        job = normalize(
            ad(i) | item | {"created": (now - timedelta(days=i + 7)).isoformat()}, "us", now
        )
        jobs[job.id] = job
    rows = dict.fromkeys(jobs, [])
    rows["adzuna:us:0"] = ["Go", "Golang", "PostgresSQL", "Postgres"]
    rows["adzuna:us:1"] = ["Golang", "PostgreSQL"]
    m = calculate(dict(jobs=jobs, rows=rows, currency="USD", started=now))
    c = m.compensation
    assert (c.p25, c.median, c.p75) == (55400, 70000, 85000)
    assert (c.disclosed, c.disclosure_pct, c.eligible) == (6, 60, 4)
    assert m.registry["median"].posting_ids == [f"adzuna:us:{i}" for i in range(4)]
    assert m.registry["recent"].posting_ids == ["adzuna:us:0"]
    assert [(s.name, s.count, s.percent) for s in m.skills] == [
        ("Go", 2, 20),
        ("PostgreSQL", 2, 20),
    ]


def test_confidence_and_pressure_boundaries():
    assert confidence(4, 1, False) == confidence(25, 0.19, False) == "Low"
    assert confidence(5, 0.2, False) == confidence(25, 0.5, True) == "Medium"
    assert confidence(25, 0.5, False) == "High"
    d = DemandMetrics(
        relevant=20,
        recent_7d=0,
        dated=20,
        employer_count=4,
        employers=[SkillMetric(name="Fixture", count=5, percent=25, evidence_id="employer-0")],
    )
    assert outlook(d, False).label == "Favourable"
    assert outlook(d, True, incomplete=True).label == "Competitive"
    d.employers[0].count = 14
    assert outlook(d, True).label == "Competitive"
    d = DemandMetrics(relevant=50, dated=50, recent_7d=25, employer_count=15, employers=[])
    assert outlook(d, True).label == "Hard to fill" and outlook(d, True).provisional


def test_unicode_batch_limit_and_canonical_urls():
    # Each item is only 1,500 characters but 6,000 bytes before JSON framing.
    assert [len(b) for b in batches([{"description": "𐍈" * 1500}] * 5)] == [2, 2, 1]
    urls = ["?ashby_jid=a&ref=email", "?ashby_jid=b", "?utm_source=jobs&ashby_jid=a"]
    jobs = [
        normalize(
            ad(i) | {"redirect_url": "https://example.org/careers" + q}, "us", datetime.now(UTC)
        )
        for i, q in enumerate(urls)
    ]
    assert list(deduplicate({}, jobs)) == ["adzuna:us:0", "adzuna:us:1"]
