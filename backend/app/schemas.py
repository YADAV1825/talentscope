"""Domain contract. Models used for LLM responses deliberately have no optional defaults:
strict JSON schema providers require every field, including nullable fields, to be present.
"""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

COUNTRIES = dict(
    zip(
        "gb us at au be br ca ch de es fr in it mx nl nz pl sg za".split(),
        "GBP USD EUR AUD EUR BRL CAD CHF EUR EUR EUR INR EUR MXN EUR NZD PLN SGD ZAR".split(),
        strict=True,
    )
)
Short = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f<>]+$"
    ),
]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Intent(Schema):
    role: str | None
    location: str | None
    country: str | None
    seniority: str | None
    work_mode: str | None
    currency: str | None
    variants: list[str]
    # Explicit user constraints are ceilings, including during broadening.
    max_days: int | None
    flexible_radius: bool
    questions: list[str]

    @model_validator(mode="after")
    def check_extraction(self):
        """Local semantic checks keep the provider's strict schema portable."""
        if self.country:
            self.country = self.country.strip().lower()
        if self.currency:
            self.currency = self.currency.strip().upper()
            if (
                len(self.currency) != 3
                or not self.currency.isascii()
                or not self.currency.isalpha()
            ):
                raise ValueError("Expected ISO currency")
        for v in (self.role, self.location, self.seniority, self.work_mode, *self.variants):
            # Match Short's control-character constraint so Plan construction never crashes downstream.
            if v and (len(v) > 100 or re.search(r"[\x00-\x1f<>]", v)):
                raise ValueError("Invalid search term")
        return self


class Plan(Schema):
    titles: list[Short] = Field(min_length=1, max_length=4)
    location: Short
    days: int = Field(ge=1, le=90)
    target: int = Field(ge=1, le=500)

    @model_validator(mode="after")
    def distinct(self):
        if len({x.casefold() for x in self.titles}) != len(self.titles):
            raise ValueError("Repeated title")
        return self


class Query(Schema):
    model_config = ConfigDict(strict=True)
    title: Short
    location: Short
    country: Short
    days: int = Field(ge=1, le=90)
    radius: int = Field(ge=0, le=50)
    pages: int = Field(ge=1, le=10)


class Attempt(Schema):
    query: Query
    change: str
    retrieved: int
    relevant_total: int = 0


class Exchange(Schema):
    question: str
    answer: str


class JobPosting(Schema):
    id: str
    source: str
    provider_id: str
    title: str
    employer: str | None
    location: str
    created: datetime | None
    retrieved: datetime
    url: str | None
    description: str
    salary_min: float | None
    salary_max: float | None
    period: Literal["annual", "monthly", "hourly", "unknown"]
    currency: str
    estimated: bool | None


class Finding(Schema):
    # A string "false" or a boolean index is malformed, not a classification.
    model_config = ConfigDict(strict=True)
    index: int
    relevant: bool
    skills: list[str]


class Extraction(Schema):
    rows: list[Finding]


class Synthesis(Schema):
    """Only grounded selections get through, never a model-authored statistic."""

    title: str
    lead_skills: list[str]
    emphasis: Literal["pay", "skills", "scope"]


class Confidence(StrEnum):
    high = "High"
    medium = "Medium"
    low = "Low"


class Summary(Schema):
    sentences: list[str] = Field(min_length=2, max_length=3)


class Insight(Schema):
    text: str
    confidence: Confidence
    support: int
    evidence_id: str


class HiringOutlook(Schema):
    label: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str = Field(pattern=r"^[^\n]+$")
    provisional: bool


class Recommendation(Schema):
    title: str
    band: tuple[float, float] | None
    skills: list[str]
    action: str
    emphasis: Literal["pay", "skills", "scope"]
    fallback: bool


class SkillMetric(Schema):
    name: str
    count: int
    percent: float
    evidence_id: str


class DemandMetrics(Schema):
    relevant: int
    recent_7d: int
    dated: int
    employer_count: int
    employers: list[SkillMetric]


class CompensationMetrics(Schema):
    currency: str
    period: Literal["annual"] = "annual"
    disclosed: int
    disclosure_pct: float | None
    eligible: int
    median: float | None
    p25: float | None
    p75: float | None


class EvidenceReference(Schema):
    id: str
    metric: str
    value: int | float | None
    posting_ids: list[str]
    sample_size: int
    denominator: int
    method: str


class Evidence(Schema):
    registry: dict[str, EvidenceReference]
    # Verbatim extracted terms let reviewers reproduce alias matching without
    # redistributing entire job snippets with the sample exports.
    skill_mentions: dict[str, list[str]]
    postings: list[JobPosting]


class RunNotes(Schema):
    request: str
    exchanges: list[Exchange]
    plan: Plan
    attempts: list[Attempt]
    raw: int
    invalid: int
    duplicates: int
    irrelevant: int
    analysed: int
    unanalysed: int
    assumptions: list[str]
    warnings: list[str]


class MarketBrief(Schema):
    role: str
    location: str
    generated: datetime
    source: str
    summary: Summary
    insights: list[Insight]
    demand: DemandMetrics
    compensation: CompensationMetrics
    skills: list[SkillMetric]
    recommendation: Recommendation
    outlook: HiringOutlook
    notes: RunNotes
    evidence: Evidence


class Metrics(Schema):
    demand: DemandMetrics
    compensation: CompensationMetrics
    skills: list[SkillMetric]
    registry: dict[str, EvidenceReference]
