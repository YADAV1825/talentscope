"""Check the committed live artifacts offline. Network provenance is a separate review."""

import json
from pathlib import Path
from statistics import median, quantiles

import pytest

from app.brief import markdown
from app.metrics import calculate
from app.schemas import MarketBrief


@pytest.mark.parametrize("case", ["clear-request", "ambiguous-request"])
def test_export_chain(case):
    folder = Path(__file__).resolve().parents[2] / "samples" / case
    b = MarketBrief.model_validate_json((folder / "brief.json").read_text())
    notes = b.notes
    conversation = json.loads((folder / "conversation.json").read_text())
    request = json.loads((folder / "request.json").read_text())
    assert request["request"] == conversation[0]["content"] == notes.request
    assert conversation[-1]["sentences"] == b.summary.sentences
    assert bool(notes.exchanges) == (case == "ambiguous-request")
    assert [
        (q["question"], a["content"])
        for q, a in zip(conversation[1:-1:2], conversation[2:-1:2], strict=True)
    ] == [(e.question, e.answer) for e in notes.exchanges]
    assert notes.model_dump(mode="json") == json.loads((folder / "run-notes.json").read_text())
    assert markdown(b) == (folder / "brief.md").read_text()
    assert notes.raw == notes.invalid + notes.duplicates + notes.analysed + notes.unanalysed
    assert notes.analysed == notes.irrelevant + b.demand.relevant
    assert 1 <= len(notes.attempts) <= 3 and notes.raw <= 500
    assert notes.attempts[-1].relevant_total == b.demand.relevant

    # Only accepted ads are exported. Reconstruct the observable metrics from
    # those ads, then check every registry membership, including denominators.
    jobs = {p.id: p for p in b.evidence.postings}
    assert len(jobs) == len(b.evidence.postings) == b.demand.relevant > 0
    assert jobs.keys() == b.evidence.skill_mentions.keys()
    c = b.compensation
    m = calculate(
        dict(jobs=jobs, rows=b.evidence.skill_mentions, currency=c.currency, started=b.generated)
    )
    m.registry["demand"].denominator = notes.analysed
    assert (m.demand, m.compensation, m.skills, m.registry) == (
        b.demand,
        c,
        b.skills,
        b.evidence.registry,
    )
    for insight in b.insights:
        assert insight.support == len(m.registry[insight.evidence_id].posting_ids)

    # Independent reference implementation for the published interpolated quartiles.
    amounts = []
    for k in m.registry["median"].posting_ids:
        p = jobs[k]
        assert p.estimated is False and p.currency == c.currency
        bounds = [v for v in (p.salary_min, p.salary_max) if v is not None]
        amounts.append(
            sum(bounds) / len(bounds) * {"annual": 1, "monthly": 12, "hourly": 2080}[p.period]
        )
    if amounts:
        assert round(median(amounts), 2) == c.median
        quartiles = quantiles(amounts, method="inclusive") if len(amounts) > 1 else amounts * 3
        assert [round(v, 2) for v in quartiles] == [c.p25, c.median, c.p75]
    else:
        assert c.p25 is c.median is c.p75 is b.recommendation.band is None
