"""Single-writer fields replace previous values. Only batch workers share a channel."""

from datetime import datetime
from typing import Annotated, TypedDict

from app.schemas import Attempt, Exchange, Intent, JobPosting, MarketBrief, Metrics, Plan, Query

# Absent ID = extraction failed, None = rejected, [] = relevant without named skills.
Observations = dict[str, list[str] | None]


class SearchOptions(TypedDict):
    """Only the title is a choice. The remaining Query fields are copied verbatim."""

    allowed_titles: list[str]
    fixed: dict[str, str | int]
    request: str
    answers: list[str]
    previous: list[dict]


def merge_rows(left: Observations, right: Observations) -> Observations:
    """Idempotent union; a conflicting replay is a bug, not a last-writer-wins race."""
    if any(left[k] != right[k] for k in left.keys() & right.keys()):
        raise ValueError("Conflicting extraction")
    return dict(sorted((left | right).items()))


class State(TypedDict, total=False):
    # Partial TypedDict: Runner.start supplies owner/request/review_plan/currency;
    # rows initializes to {} via BinaryOperatorAggregate; thread UUID stays in RunnableConfig.
    owner: str
    request: str
    currency: str | None
    review_plan: bool
    provider: str
    boards: list[str]
    interrupted: bool
    started: datetime
    exchanges: list[Exchange]
    rounds: int
    intent: Intent
    plan: Plan
    # A query is the validated part of a tool message, without prompts or credentials.
    query: Query | None  # None only when a later tool decision failed
    options: SearchOptions
    attempts: list[Attempt]
    jobs: dict[str, JobPosting]  # deduplicated across attempts
    fresh: list[str]  # only new IDs are dispatched to Send
    rows: Annotated[Observations, merge_rows]
    invalid: int
    warnings: list[str]
    metrics: Metrics
    brief: MarketBrief
    markdown: str
