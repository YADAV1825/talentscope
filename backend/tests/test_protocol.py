"""Offline wire-level verification of LangChain and the real OpenAI client/JSON parser."""

import json

import httpx
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.agent.graph import build_graph
from app.agent.model import Analyst
from app.config import Settings
from app.runner import config
from tests.doubles import ad, search


def test_mock_chat_completions(monkeypatch):
    sent = []

    def respond(client, request, **kwargs):
        assert request.url.host == "api.openai.com"
        payload = json.loads(request.content)
        name = payload.get("response_format", {}).get("json_schema", {}).get("name")
        sent.append(name)
        answer = {"role": "assistant"}
        finish = "stop"
        if name:
            assert payload["response_format"]["json_schema"]["strict"]
            assert "tools" not in payload
            if name == "Intent":
                result = dict(
                    role="Data Analyst",
                    location="Bangalore",
                    country="in",
                    currency=None,
                    variants=[],
                    max_days=14,
                    seniority=None,
                    work_mode=None,
                    flexible_radius=False,
                    questions=[],
                )
            elif name == "Extraction":
                result = {"rows": [{"index": 0, "relevant": True, "skills": ["SQL", "invented"]}]}
            else:
                # Both attempts violate content constraints despite valid JSON shape.
                result = {"title": "Unapproved", "lead_skills": [], "emphasis": "pay"}
            answer["content"] = json.dumps(result)
        else:
            assert payload["tools"][0]["function"]["name"] == "search_jobs"
            query = dict(
                country="in",
                title="Data Analyst",
                location="Bangalore",
                days=14,
                radius=10,
                pages=99 if sent.count(None) == 1 else 1,
            )
            answer["tool_calls"] = [
                dict(
                    id="call_1",
                    type="function",
                    function=dict(name="search_jobs", arguments=json.dumps(query)),
                )
            ]
            finish = "tool_calls"
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "test",
                "created": 1,
                "object": "chat.completion",
                "model": "gpt-4.1-mini",
                "choices": [dict(index=0, message=answer, finish_reason=finish)],
            },
        )

    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        llm_api_key="test",
        adzuna_app_id="test",
        adzuna_app_key="test",
    )
    model = Analyst(settings)
    # Patch only the SDK's HTTP instance; the Adzuna tool uses a distinct MockTransport.
    monkeypatch.setattr(
        model.llm.root_client._client, "send", lambda *a, **kw: respond(None, *a, **kw)
    )
    graph = build_graph(model, search(settings, [ad(1)]), InMemorySaver(), InMemoryStore())
    result = graph.invoke(
        {
            "owner": "test",
            "request": "Data Analyst in Bangalore, past 14 days",
            "review_plan": False,
        },
        config("test"),
    )
    b = result["brief"]
    assert sent == ["Intent", None, None, "Extraction", "Synthesis", "Synthesis"]
    assert b.recommendation.fallback and b.recommendation.skills == ["SQL"]
    assert len(b.notes.attempts) == 1 and b.notes.attempts[0].query.days == 14
