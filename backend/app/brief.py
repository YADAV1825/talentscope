"""Compose a structured brief from reviewed creative choices and deterministic facts."""

import re

from app.agent.state import State
from app.metrics import calculate, disclosed
from app.postings import fold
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


def outlook(demand, limited, *, incomplete=False):
    """Demand pressure only. Observed high volume is useful even in a partial
    sample, but missing boards or one prolific employer can mimic low competition.
    """
    concentrated = bool(demand.employers and demand.employers[0].count * 2 > demand.relevant)
    if demand.relevant >= 50 and demand.employer_count >= 15 and demand.recent_7d >= 25:
        label, reason = (
            "Hard to fill",
            f"{demand.employer_count} employers and {demand.recent_7d} recent ads suggest strong advertising pressure.",
        )
    elif demand.relevant < 10 or demand.dated < 10 or not demand.employer_count:
        label, reason = (
            "Competitive",
            "Evidence is too thin to infer hiring pressure; use a neutral planning assumption.",
        )
    elif incomplete or concentrated:
        label, reason = (
            "Competitive",
            "One employer accounts for most matches; the sample cannot establish low competition."
            if concentrated
            else "Coverage is incomplete; use a neutral planning assumption rather than infer low competition.",
        )
    elif (
        demand.employer_count <= 4
        and demand.dated == demand.relevant
        and demand.recent_7d / demand.dated < 0.25
    ):
        label, reason = (
            "Favourable",
            "Few named employers and little recent activity suggest lower advertising pressure.",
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
        or incomplete
        or concentrated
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
            f"Below the target of {s['plan'].target} relevant postings after {len(s['attempts'])} search attempt{'s' if len(s['attempts']) != 1 else ''}."
        )
    if failed:
        warnings.append(f"{failed} postings could not be analysed and are excluded.")
    if s["invalid"]:
        warnings.append("Malformed provider rows were excluded.")
    public_boards = s["provider"] in ("greenhouse", "public")
    # A fixed employer panel can never establish whole-market coverage.
    incomplete = bool(warnings)
    limited = incomplete or public_boards
    demand_grade = confidence(n, n / max(1, len(s["jobs"])), limited)
    # Very wide interquartile spread suggests a mix of seniorities or pay units.
    inconsistent = c.p25 is not None and c.p75 > 2 * c.p25
    pay_grade = confidence(c.eligible, c.eligible / max(1, n), limited)
    # Do not turn one employer's repeated pay template into a market recommendation.
    # Retain the observed quartiles even when a band would be misleading.
    pay_ids = m.registry["median"].posting_ids
    pay_employers = {fold(s["jobs"][k].employer) for k in pay_ids if s["jobs"][k].employer}
    if c.eligible and len(pay_employers) < 2:
        warnings.append("Comparable pay comes from fewer than two named employers.")
        pay_grade = Confidence.low
    if c.eligible and c.p25 == c.p75:
        warnings.append("The middle 50% collapses to one value, not a usable pay range.")
        pay_grade = Confidence.low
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
        return text

    insight(
        "demand",
        f"{n} distinct {'posting' if n == 1 else 'postings'} matched the hiring scope.",
        demand_grade,
    )
    recency_text = insight(
        "recent",
        f"{d.recent_7d} of {d.dated} dated {'posting' if d.dated == 1 else 'postings'} appeared in the last seven days."
        if d.dated
        else "No publication dates were available.",
        # Coverage uses dated/relevant because undated rows cannot participate in recency.
        confidence(d.recent_7d, d.dated / max(1, n), limited),
    )
    insight(
        "disclosure",
        f"{c.disclosed} of {n} matching {'ad' if n == 1 else 'ads'} had usable non-estimated pay fields."
        if n
        else "No matching ads were available to check for pay.",
        confidence(c.disclosed, c.disclosed / max(1, n), limited),
    )
    median_text = insight(
        "median",
        f"Median annualized midpoint: {c.currency} {c.median:,.2f} ({c.eligible} comparable {'ad' if c.eligible == 1 else 'ads'}, {pay_grade.value.lower()} confidence)."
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
        ]
    elif s["provider"] == "public":
        source = "Public Employer Boards (Greenhouse, Ashby, Lever, SmartRecruiters)"
        assumptions += [
            "Selected public employer boards only across Greenhouse, Ashby, Lever, and SmartRecruiters. No matches does not mean no local jobs.",
            "Boards searched: " + ", ".join(s["boards"]) + ".",
            "SmartRecruiters is limited to three pages per board and country. Its adapter does not extract pay.",
        ]
    else:
        source = "The Adzuna API · https://www.adzuna.co.uk/"
        assumptions += [
            "Adzuna provides snippets; omitted skills and pay may exist in the full advertisement.",
            "Unlabelled Adzuna ranges are assumed annual in local currency.",
        ]
    if public_boards:
        assumptions += [
            "Current title terms first, then newest. Place labels, not distance. Expansions retain earlier titles. Skills use excerpts.",
            "Disclosure covers usable structured fields, not every mention in prose. Multi-location ranges may not be city-specific.",
            "Greenhouse USD base salary is assumed annual when no period is stated. Unknown or conflicting periods are excluded from quartiles.",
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
                median_text,
                "Treat the findings as directional." if limited or n < 10 else recency_text,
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
        outlook=outlook(d, limited, incomplete=incomplete or demand_grade == Confidence.low),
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
