"""Live smoke test and export. Never point this at an arbitrary HTTP report endpoint."""

import json
from pathlib import Path
from uuid import uuid4

import httpx
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.agent.graph import build_graph
from app.agent.model import Analyst
from app.config import Settings
from app.persistence import checkpoint_serializer
from app.runner import config
from app.schemas import MarketBrief
from app.tools import make_tool

REQUESTS = {"clear-request": "Data Analyst, Bangalore", "ambiguous-request": "Engineer, Texas"}


def live(settings: Settings, case: str):
    """Use the production graph and real adapters; keep sample threads out of user history."""
    if not settings.configured:
        raise SystemExit("Missing backend credentials: " + ", ".join(settings.missing_credentials))
    with httpx.Client() as client:
        graph = build_graph(
            Analyst(settings),
            make_tool(settings, client),
            InMemorySaver(serde=checkpoint_serializer()),
            InMemoryStore(),
        )
        cfg = config(uuid4())
        result = graph.invoke(
            {"owner": "sample", "review_plan": False, "request": REQUESTS[case]}, cfg
        )
        if bool(result.get("__interrupt__")) != (case == "ambiguous-request"):
            raise RuntimeError("Unexpected clarification route. Inspect intake before publishing.")
        while result.get("__interrupt__"):
            pause = result["__interrupt__"][0].value
            # Combined answer also covers a single compound question from a new model.
            answers = [
                "Software Engineer"
                if q.startswith("Which specific role")
                else "Austin, Texas, USA"
                if q.startswith("Which city in Texas")
                else "Software Engineer in Austin, Texas, USA"
                for q in pause["questions"]
            ]
            result = graph.invoke(Command(resume=answers), cfg)
        brief = MarketBrief.model_validate(result["brief"])
        if (
            not brief.demand.relevant
            or brief.notes.unanalysed
            or any("interrupted" in x for x in brief.notes.warnings)
        ):
            raise RuntimeError(
                "Insufficient live evidence for a submission sample; investigate coverage."
            )
        return brief, result["markdown"]


def main():
    root = Path(__file__).resolve().parents[2] / "samples"
    # Generate submission samples using the multi-ATS public panel enabled in production.
    settings = Settings(jobs_provider="public")
    for case, request in REQUESTS.items():
        directory = root / case
        brief, markdown = live(settings, case)
        directory.mkdir(exist_ok=True, parents=True)
        conversation = [{"role": "user", "content": request}]
        for ex in brief.notes.exchanges:
            conversation.append(
                {"role": "assistant", "kind": "clarification", "question": ex.question}
            )
            conversation.append(
                {"role": "user", "kind": "clarification_answer", "content": ex.answer}
            )
        conversation.append(
            {"role": "assistant", "kind": "brief", "sentences": brief.summary.sentences}
        )
        (directory / "request.json").write_text(
            json.dumps(
                {
                    "request": request,
                    "review_plan": False,
                    "jobs_provider": settings.jobs_provider,
                    "llm_model": settings.llm_model,
                },
                indent=2,
            )
            + "\n"
        )
        (directory / "conversation.json").write_text(json.dumps(conversation, indent=2) + "\n")
        (directory / "brief.json").write_text(brief.model_dump_json(indent=2) + "\n")
        (directory / "brief.md").write_text(markdown)
        (directory / "run-notes.json").write_text(brief.notes.model_dump_json(indent=2) + "\n")
        (directory / "README.md").write_text(
            f"# {request}\n\nGenerated {brief.generated.isoformat()}. "
            f"Matched {brief.demand.relevant} posting{'s' if brief.demand.relevant != 1 else ''}. "
            "Real public postings and live inference, not a census. "
            + ("Clarification answers are scripted inputs. " if brief.notes.exchanges else "")
            + "See conversation.json, run-notes.json and the evidence registry in brief.json.\n"
        )
        print(
            f"Generated {case}: {brief.demand.relevant} relevant posting{'s' if brief.demand.relevant != 1 else ''}"
        )


if __name__ == "__main__":
    main()
