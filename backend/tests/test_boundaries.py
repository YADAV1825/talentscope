from datetime import UTC, datetime

import httpx
import pytest
from langchain_core.messages import AIMessage

from app.agent.model import Analyst
from app.agent.routing import validate_query
from app.config import Settings
from app.metrics import annual, percentile
from app.postings import deduplicate, normalize
from app.tools import RunError, make_tool, page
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
