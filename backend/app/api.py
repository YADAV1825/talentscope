"""Public types deliberately omit identities, model messages and checkpoint internals."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator

from app.schemas import COUNTRIES, Plan, Schema


class Start(Schema):
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1200)]
    request_id: UUID
    review_plan: bool = False
    currency: str | None = None

    @field_validator("currency")
    @classmethod
    def known(cls, v):
        if v and v not in COUNTRIES.values():
            raise ValueError("Unsupported currency")
        return v


class Pause(Schema):
    pause_id: str
    kind: Literal["approval", "clarification"]
    questions: list[str] = []
    plan: Plan | None = None
    country: str | None = None
    max_days: int = 90


class Resume(Schema):
    pause_id: str = Field(max_length=100)
    answers: (
        list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]]
        | None
    ) = Field(None, max_length=3)
    plan: Plan | None = None


class Event(Schema):
    stage: str
    count: int | None = None


class Run(Schema):
    id: UUID
    request: str
    created: datetime
    status: Literal[
        "created", "running", "awaiting_clarification", "awaiting_approval", "completed", "failed"
    ] = "created"
    events: list[Event] = []
    pause: Pause | None = None
    error: str | None = None


class Record(Run):
    owner: str
    request_id: UUID
    fingerprint: str
    # Optional for snapshots written before this field existed. Never returned to React.
    consumed_pause_id: str | None = None

    def public(self):
        return Run.model_validate(self.model_dump(include=set(Run.model_fields)))
