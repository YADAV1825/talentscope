"""All market arithmetic in one pure function, independent of LLM response order."""

from collections import defaultdict
from datetime import timedelta

from app.agent.state import State
from app.postings import fold
from app.schemas import (
    CompensationMetrics,
    DemandMetrics,
    EvidenceReference,
    JobPosting,
    Metrics,
    SkillMetric,
)

ALIASES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "postgressql": "PostgreSQL",
    "go": "Go",
    "golang": "Go",
    "react.js": "React",
    "reactjs": "React",
    "react": "React",
    "amazon web services": "AWS",
    "aws": "AWS",
    "sql": "SQL",
    "python": "Python",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "powerbi": "Power BI",
    "power bi": "Power BI",
}


def disclosed(job: JobPosting):
    """Missing prediction flag is uncertainty, never positive disclosure evidence."""
    a, b = job.salary_min, job.salary_max
    return (
        job.estimated is False
        and (a is not None or b is not None)
        and all(v > 0 for v in (a, b) if v is not None)
        and not (a and b and a > b)
    )


def annual(job: JobPosting, currency: str):
    """One advertised midpoint per posting; no weighting by range width or FX guesses."""
    if not disclosed(job) or currency != job.currency or job.period == "unknown":
        return None
    bounds = [x for x in (job.salary_min, job.salary_max) if x is not None]
    return sum(bounds) / len(bounds) * {"annual": 1, "monthly": 12, "hourly": 2080}[job.period]


def percentile(values: list[float], p: float):
    """Linear interpolation at (n-1)p (inclusive/type 7), including singleton samples."""
    if not values:
        return None
    ordered = sorted(values)
    rank = p * (len(ordered) - 1)
    lo = int(rank)
    return round(
        ordered[lo] + (rank - lo) * (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo]), 2
    )


def calculate(s: State) -> Metrics:
    """Create statistics and membership together so a chart cannot lose its denominator."""
    registry = {}
    ids = sorted(k for k, v in s["rows"].items() if v is not None)
    n = len(ids)

    def record(key, label, value, refs, method, denominator=n):
        registry[key] = EvidenceReference(
            id=key,
            metric=label,
            value=value,
            posting_ids=refs,
            sample_size=len(refs),
            denominator=denominator,
            method=method,
        )
        return value

    def percent(count):
        return round(100 * count / n, 1) if n else None

    employers, skills = defaultdict(list), defaultdict(list)
    names = {}
    dated, recent, published = [], [], []
    salaries = {}
    for k in ids:
        job = s["jobs"][k]
        if job.created and job.created <= min(s["started"], job.retrieved):
            dated.append(k)
            if s["started"] - timedelta(days=7) <= job.created:
                recent.append(k)
        if job.employer:
            employer = fold(job.employer)
            employers[employer].append(k)
            names.setdefault(("employer", employer), job.employer)
        # Canonicalize before set membership: aliases in one ad get one vote.
        unique = set()
        for term in s["rows"][k]:
            name = ALIASES.get(fold(term), term)
            unique.add(fold(name))
            names.setdefault(("skill", fold(name)), name)
        for term in unique:
            skills[term].append(k)
        if disclosed(job):
            published.append(k)
        value = annual(job, s["currency"])
        if value is not None:
            salaries[k] = value

    def ranking(groups, kind):
        result = []
        for i, (key, refs) in enumerate(
            sorted(groups.items(), key=lambda x: (-len(x[1]), x[0]))[:10]
        ):
            eid = f"{kind}-{i}"
            label = names[kind, key]
            record(
                eid,
                label,
                len(refs),
                refs,
                "Distinct matching ads. Share = count / relevant sample × 100.",
            )
            result.append(
                SkillMetric(
                    name=label, count=len(refs), percent=percent(len(refs)), evidence_id=eid
                )
            )
        return result

    demand = DemandMetrics(
        relevant=record(
            "demand",
            "Relevant postings",
            n,
            ids,
            "Unique ads accepted by the relevance review.",
            len(s["rows"]),
        ),
        dated=record(
            "dated", "Dated ads", len(dated), dated, "Postings with usable publication dates."
        ),
        recent_7d=record(
            "recent",
            "Recent ads",
            len(recent),
            recent,
            "Published within seven days of analysis.",
            len(dated),
        ),
        employer_count=record(
            "employers",
            "Hiring employers",
            len(employers),
            sorted(k for group in employers.values() for k in group),
            "Distinct employer names, ignoring case and repeated spaces. Unnamed employers excluded.",
        ),
        employers=ranking(employers, "employer"),
    )

    # Always use the pooled observations, never an average of batch medians.
    def quantile(key, p):
        return record(
            key,
            f"{key.capitalize()} · {s['currency']} / year",
            percentile(list(salaries.values()), p),
            list(salaries),
            f"One annualized midpoint per eligible ad, interpolated at (n−1) × {p}. No FX conversion.",
        )

    pay = CompensationMetrics(
        currency=s["currency"],
        disclosed=len(published),
        disclosure_pct=record(
            "disclosure",
            "Pay disclosure (%)",
            percent(len(published)),
            published,
            "Valid non-predicted salaries / relevant ads × 100, before currency and period filtering.",
        ),
        eligible=len(salaries),
        median=quantile("median", 0.5),
        p25=quantile("p25", 0.25),
        p75=quantile("p75", 0.75),
    )
    return Metrics(
        demand=demand, compensation=pay, skills=ranking(skills, "skill"), registry=registry
    )
