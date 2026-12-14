"""Compose a structured brief from reviewed creative choices and deterministic facts."""

import re

from app.agent.state import State
from app.metrics import calculate, disclosed
from app.schemas import (
    Confidence,
    Evidence,
    HiringOutlook,
    Insight,
    MarketBrief,
    Recommendation,
    RunNotes,
    Summary,
    Synthesis,
)
from app.tools import RunError


def confidence(count: int, coverage: float, incomplete: bool):
    """Heuristic evidence grades, not statistical confidence intervals."""
    if count < 5 or coverage < 0.2:
        return Confidence.low
    if count >= 25 and coverage >= 0.5 and not incomplete:
        return Confidence.high
    return Confidence.medium


def outlook(demand, limited):
    """Demand pressure only. Sparse samples are not evidence of abundant talent."""
    if demand.relevant >= 50 and demand.employer_count >= 15 and demand.recent_7d >= 25:
        label, reason = (
            "Hard to fill",
            "The sample combines many employers with high recent ad volume; budget for stronger competition.",
        )
    elif (
        demand.relevant >= 10
        and demand.employer_count in range(1, 5)
        and demand.dated >= 10
        and demand.recent_7d / demand.dated < 0.25
    ):
        label, reason = (
            "Favourable",
            "Few named employers and little recent activity suggest lower advertising pressure.",
        )
    elif demand.relevant < 10 or not demand.employer_count:
        label, reason = (
            "Competitive",
            "Evidence is too thin to infer hiring pressure; use a neutral planning assumption.",
        )
    else:
        label, reason = (
            "Competitive",
            "The sample shows active hiring without a clear extreme in demand.",
        )
    return HiringOutlook(
        label=label,
        reason=reason,
        provisional=limited
        or demand.relevant < 10
        or demand.dated < 10
        or not demand.employer_count,
    )


def build_brief(s: State, model=None, *, selected: Synthesis | None = None) -> MarketBrief:
    """Use an editor once. Verification can replay the exact choices without another call."""
    m = s["metrics"]
    d, c = m.demand, m.compensation
    n = d.relevant
    raw = sum(a.retrieved for a in s["attempts"])
    failed = len(s["jobs"]) - len(s["rows"])
    warnings = list(s["warnings"])
    if n < s["plan"].target:
        warnings.append(
            f"Below the target of {s['plan'].target} relevant postings after {len(s['attempts'])} search attempts."
        )
    if failed:
        warnings.append(f"{failed} postings could not be analysed and are excluded.")
    if s["invalid"]:
        warnings.append("Malformed provider rows were excluded.")
    public_boards = s["provider"] in ("greenhouse", "public")
    # A fixed employer panel can never establish whole-market coverage.
    limited = bool(warnings) or public_boards
    demand_grade = confidence(n, n / max(1, len(s["jobs"])), limited)
    # Very wide interquartile spread suggests a mix of seniorities or pay units.
    inconsistent = c.p25 is not None and c.p75 > 2 * c.p25
    pay_grade = confidence(c.eligible, c.eligible / max(1, n), limited or inconsistent)
    if inconsistent:
        warnings.append(
            "Pay varies widely. Check seniority and salary units before setting a range."
        )
        pay_grade = Confidence.low
    band = None if pay_grade == Confidence.low else (c.p25, c.p75)
    if not band:
        warnings.append("The evidence does not support a salary band.")
    insights = []

    def insight(key, text, grade):
        insights.append(
            Insight(
                text=text, confidence=grade, support=m.registry[key].sample_size, evidence_id=key
            )
        )

    insight(
        "demand",
        f"{n} distinct {'posting' if n == 1 else 'postings'} matched the hiring scope.",
        demand_grade,
    )
    insight(
        "recent",
        f"{d.recent_7d} of {d.dated} dated {'posting' if d.dated == 1 else 'postings'} appeared in the last seven days."
        if d.dated
        else "No publication dates were available.",
        # Coverage uses dated/relevant because undated rows cannot participate in recency.
        confidence(d.recent_7d, d.dated / max(1, n), limited),
    )
    insight(
        "disclosure",
        f"{c.disclosed} of {n} matching {'ad' if n == 1 else 'ads'} included non-estimated pay."
        if n
        else "No matching ads were available to check for pay.",
        confidence(c.disclosed, c.disclosed / max(1, n), limited),
    )
    insight(
        "median",
        f"Median annual pay was {c.currency} {c.median:,.2f}."
        if c.median is not None
        else "No comparable annual pay was available.",
        pay_grade,
    )
    if m.skills:
        top = m.skills[0]
        insight(
            top.evidence_id,
            f"{top.name} appeared in {top.percent}% of matching ads.",
            confidence(top.count, top.count / max(1, n), limited),
        )
    if d.employers:
        top = d.employers[0]
        insight(
            top.evidence_id,
            f"{top.name} advertised {top.count} matching {'role' if top.count == 1 else 'roles'}.",
            # Coverage reflects how completely employers were named across relevant ads.
            confidence(top.count, m.registry["employers"].sample_size / max(n, 1), limited),
        )

    titles = s["plan"].titles
    skills = [v.name for v in m.skills[:5]]

    def verify(choice):
        # Never allow a hallucinated title, missing top skill, or unsupported action.
        if choice.title not in titles or sorted(choice.lead_skills) != sorted(skills):
            raise ValueError("Unsupported recommendation")
        if (choice.emphasis == "pay" and not band) or (choice.emphasis == "skills" and not skills):
            raise ValueError("Missing support")
        return choice

    choice = selected
    if model is not None:
        try:
            choice = model.synthesize(
                {
                    "titles": titles,
                    "skills": skills,
                    "band": band,
                    "findings": [x.text for x in insights],
                },
                verify,
            )
        except RunError:
            choice = None
    fallback = choice is None
    if fallback:
        choice = Synthesis(
            title=titles[0], lead_skills=skills, emphasis="skills" if skills else "scope"
        )
        warnings.append(
            "Editorial review unavailable. Recommendations follow the approved title and observed rankings."
        )
    verify(choice)
    action = {
        "skills": f"Lead with {' and '.join(choice.lead_skills[:2])}. Separate essentials from preferences.",
        "pay": "Publish the middle pay range and explain what moves an offer toward its upper end.",
        "scope": "Confirm the seniority and work arrangement before advertising.",
    }[choice.emphasis]
    assumptions = [
        "The sample measures advertised demand, not candidate supply or time to hire.",
    ]
    if s["provider"] == "greenhouse":
        source = "Greenhouse Job Board API · https://developers.greenhouse.io/job-board.html"
        assumptions += [
            "Selected Greenhouse employer boards only, weighted toward technology. No matches does not mean no local jobs.",
            "Boards searched: " + ", ".join(s["boards"]) + ".",
            "First publication date, newest first. Place labels, not distance. Expansions retain earlier titles. Skills use excerpts.",
            "Only single structured pay ranges count. Multi-location pay may not be city-specific. Base salary is assumed annual unless hourly or monthly; unknown periods are excluded from quartiles.",
        ]
    elif s["provider"] == "public":
        source = "Public Employer Boards (Greenhouse, Ashby, Lever, SmartRecruiters)"
        assumptions += [
            "Selected public employer boards only across Greenhouse, Ashby, Lever, and SmartRecruiters. No matches does not mean no local jobs.",
            "Boards searched: " + ", ".join(s["boards"]) + ".",
            "Publication date, newest first. Place labels, not distance. Expansions retain earlier titles. Skills use excerpts.",
            "Only unambiguous employer-supplied salary ranges count; multi-zone pay without a location match is excluded.",
        ]
    else:
        source = "The Adzuna API · https://www.adzuna.co.uk/"
        assumptions += [
            "Adzuna provides snippets; omitted skills and pay may exist in the full advertisement.",
            "Unlabelled Adzuna ranges are assumed annual in local currency.",
        ]
    assumptions += [
        "Hourly × 2,080; monthly × 12. No currency conversion.",
        "One midpoint or single supplied amount per ad. Estimates and unknown prediction flags are excluded.",
    ]
    notes = RunNotes(
        request=s["request"],
        exchanges=s["exchanges"],
        plan=s["plan"],
        attempts=s["attempts"],
        raw=raw,
        invalid=s["invalid"],
        duplicates=raw - len(s["jobs"]) - s["invalid"],
        irrelevant=len(s["rows"]) - n,
        analysed=len(s["rows"]),
        unanalysed=failed,
        assumptions=assumptions,
        warnings=warnings,
    )
    return MarketBrief(
        role=titles[0],
        location=s["plan"].location,
        generated=s["started"],
        source=source,
        summary=Summary(
            sentences=[
                f"For {titles[0]} in {s['plan'].location}, the sample contained {n} matching {'posting' if n == 1 else 'postings'} and {d.employer_count} named {'employer' if d.employer_count == 1 else 'employers'}.",
                insights[3].text,
                "Treat the findings as directional." if limited or n < 10 else insights[1].text,
            ]
        ),
        insights=insights,
        demand=d,
        compensation=c,
        skills=m.skills,
        recommendation=Recommendation(
            title=choice.title,
            skills=choice.lead_skills,
            band=band,
            action=action,
            emphasis=choice.emphasis,
            fallback=fallback,
        ),
        outlook=outlook(d, limited or demand_grade == Confidence.low),
        notes=notes,
        evidence=Evidence(
            registry=m.registry,
            skill_mentions={k: s["rows"][k] for k in m.registry["demand"].posting_ids},
            postings=[
                s["jobs"][k].model_copy(
                    update={
                        "description": "",
                        **(
                            {"salary_min": None, "salary_max": None}
                            if not disclosed(s["jobs"][k])
                            else {}
                        ),
                    }
                )
                for k in m.registry["demand"].posting_ids
            ],
        ),
    )


def validate_evidence(brief: MarketBrief, state: State):
    """Recompute from originals, not a second copy of the model's assertions."""
    # Validate the actual prose, band, references and outlook as well as metric values.
    # Only the editor's constrained selections are permitted to vary between calls.
    r = brief.recommendation
    selected = (
        None if r.fallback else Synthesis(title=r.title, lead_skills=r.skills, emphasis=r.emphasis)
    )
    try:
        expected = build_brief({**state, "metrics": calculate(state)}, selected=selected)
    except ValueError:
        raise RunError("Unsupported editorial choices.") from None
    if brief != expected:
        raise RunError("The report failed its evidence check.")


def markdown(b: MarketBrief) -> str:
    """One renderer for downloads and samples. Avoid active links from untrusted ad text."""

    def esc(text):
        return re.sub(r"([\\`*_[\]<>#|])", r"\\\1", " ".join(text.split()))

    c, r, o, n = b.compensation, b.recommendation, b.outlook, b.notes
    lines = [
        f"# {esc(b.role)} · {esc(b.location)}",
        f"{b.generated.date()} · {b.source}",
        esc(" ".join(b.summary.sentences)),
        f"**{o.label}**{' (provisional)' if o.provisional else ''}: {o.reason}",
        "## Findings",
    ]
    lines.extend(
        f"- {esc(i.text)} ({i.confidence.value}, {i.support} {'ad' if i.support == 1 else 'ads'}; `{i.evidence_id}`)"
        for i in b.insights
    )
    if c.eligible:
        lines.append(
            f"Middle 50%: {c.currency} {c.p25:,.2f}–{c.p75:,.2f} annually ({c.eligible} {'observation' if c.eligible == 1 else 'observations'})."
        )
    if c.disclosure_pct is not None:
        lines.append(f"Disclosure: {c.disclosure_pct}%.")
    for title, metrics in [("Skills", b.skills), ("Employers", b.demand.employers)]:
        lines.append("## " + title)
        lines.extend(
            [f"- {esc(x.name)}: {x.count} ({x.percent}%; `{x.evidence_id}`)" for x in metrics]
            or ["No observations."]
        )
    lines.extend(
        [
            "## Recommendation",
            esc(r.title),
            f"{c.currency} {r.band[0]:,.2f}–{r.band[1]:,.2f} annually"
            if r.band
            else "No supported salary band.",
            "Lead skills: " + (esc(", ".join(r.skills)) or "Unavailable"),
            esc(r.action),
            "## Run notes",
            esc(n.request),
            f"Plan: {esc(', '.join(n.plan.titles))}, {esc(n.plan.location)}, {n.plan.days} days, target {n.plan.target}.",
            f"Retrieved {n.raw}; invalid {n.invalid}; duplicates {n.duplicates}; analysed {n.analysed}; irrelevant {n.irrelevant}; unanalysed {n.unanalysed}.",
        ]
    )
    lines.extend(f"- {esc(e.question)} → {esc(e.answer)}" for e in n.exchanges)
    lines.extend(
        f"- {esc(a.change)}: {esc(a.query.title)}, {a.query.days} days, {str(a.query.radius) + ' km' if a.query.radius else 'place labels'}; {a.retrieved} retrieved; {a.relevant_total} relevant so far."
        for a in n.attempts
    )
    lines.extend("- " + esc(v) for v in n.warnings + n.assumptions)
    lines.append("See the companion JSON for calculation methods and supporting posting IDs.")
    return "\n\n".join(lines) + "\n"
