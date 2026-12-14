"""Playwright-only fixture service. No test doubles are copied to the Docker image."""

import time

import httpx

from app.config import Settings
from app.main import create_app
from app.tools import RunError, make_tool
from tests.doubles import TestAnalyst, ad


class BrowserAnalyst(TestAnalyst):
    def intent(self, state):
        if "Failure" in state["request"]:
            raise RunError("Test provider unavailable.")
        intent = super().intent(state)
        if "Limited" in state["request"]:
            intent.role = "Limited"
            intent.variants = []
        return intent


def respond(request):
    time.sleep(0.35)
    q = request.url.params
    size = 1 if q["what"].startswith("Limited") else 32
    rows = []
    for i in range(size):
        row = ad(i)
        row["description"] = ["SQL Python", "Postgres", "Python SQL AWS React.js", "SQL"][i % 4]
        if size == 1 or i % 5 == 0:
            row["salary_is_predicted"] = "1"
        row["company"] = {"display_name": f"Test employer {i % 9}"}
        if q["where"] == "Austin":
            row.update(
                location={"display_name": "Austin"},
                title="Synthetic Software Engineer",
                salary_min=90000 + 1000 * i,
                salary_max=110000 + 1000 * i,
            )
        rows.append(row)
    return httpx.Response(200, json={"results": rows})


settings = Settings(
    _env_file=None,
    environment="local",
    auth_mode="guest",
    database_url=None,
    guest_daily=100,
    global_daily=100,
    starts_per_minute=100,
    jobs_provider="adzuna",
    adzuna_app_id="test",
    adzuna_app_key="test",
)
app = create_app(
    settings,
    analyst=BrowserAnalyst(),
    search=make_tool(settings, httpx.Client(transport=httpx.MockTransport(respond))),
)
