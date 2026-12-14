"""Synthetic inputs to exercise the graph. These are not market data or sample runs."""

import re
from datetime import UTC, datetime, timedelta

import httpx

from app.schemas import Extraction, Finding, Intent, Query, Synthesis
from app.tools import RunError, make_tool


def ad(i):
    return {
        "id": str(i),
        "title": "Synthetic Data Analyst",
        "company": {"display_name": f"Test employer {i}"},
        "location": {"display_name": "Bangalore"},
        "created": (datetime.now(UTC) - timedelta(days=i % 20)).isoformat(),
        "description": "SQL Python Postgres PostgreSQL React.js React Amazon Web Services AWS",
        "salary_min": 500000 + 10000 * i,
        "salary_max": 600000 + 10000 * i,
        "salary_is_predicted": "0",
    }


class TestAnalyst:
    __test__ = False

    def __init__(self):
        self.calls = []
        self.fail_batch = False

    def intent(self, state):
        text = state["request"].casefold()
        role, location, country = "Data Analyst", "Bangalore", "in"
        if "engineer" in text:
            role, location, country = "Engineer", "Texas", "us"
        elif "developer" in text:
            role, location, country = "Developer", None, None
        for e in state["exchanges"]:
            if re.search("software", e.answer, re.I):
                role = "Software Engineer"
            if re.search("austin", e.answer, re.I):
                location, country = "Austin", "us"
        return Intent(
            role=role,
            location=location,
            country=country,
            questions=[],
            currency=None,
            seniority=None,
            work_mode=None,
            variants=[role + " II", role + " I"],
            max_days=None,
            flexible_radius=False,
        )

    def decide(self, tool, policy, validate):
        q = validate(Query(title=policy["allowed_titles"][0], **policy["fixed"]))
        self.calls.append(q)
        return q

    def extract(self, data, validate):
        if self.fail_batch and data["ads"][0]["title"] == "Fail":
            raise RunError("Test batch failure")
        return validate(
            Extraction(
                rows=[
                    Finding(
                        index=x["index"],
                        relevant=x["title"] != "Unrelated",
                        skills=[
                            "Python",
                            "Postgres",
                            "PostgreSQL",
                            "AWS",
                            "Amazon Web Services",
                            "React",
                            "React.js",
                            "SQL",
                            "Invented",
                        ],
                    )
                    for x in data["ads"]
                ]
            )
        )

    def synthesize(self, data, validate):
        return validate(
            Synthesis(title=data["titles"][0], lead_skills=data["skills"], emphasis="scope")
        )


def search(settings, rows):
    def handler(request):
        index = (int(request.url.path.split("/")[-1]) - 1) * 50
        return httpx.Response(200, json={"results": rows[index : index + 50]})

    return make_tool(
        settings.model_copy(update={"jobs_provider": "adzuna"}),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
