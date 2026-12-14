"""Adzuna boundary: keep only fields used by analysis or needed for an audit."""

import html
import math
import re
from datetime import UTC, datetime
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from app.schemas import COUNTRIES, JobPosting


def text(value, limit=180):
    if not isinstance(value, str):
        return ""
    return " ".join(re.sub("<[^>]*>", " ", html.unescape(value)).split())[:limit]


def money(value):
    try:
        amount = float(value)
        return amount if math.isfinite(amount) and 0 < amount < 1e12 else None
    except (ValueError, TypeError, OverflowError):
        return None


def normalize(row: dict, country: str, now: datetime) -> JobPosting:
    """Reject missing identity. A bad optional field should not erase a demand signal."""
    key = str(row.get("id") or "")
    title = text(row.get("title"))
    if not key or len(key) > 120 or not title:
        raise ValueError("Incomplete posting")
    try:
        date = datetime.fromisoformat(row["created"])
        if not date.tzinfo or date > now:
            date = None
    except (KeyError, TypeError, ValueError):
        date = None
    url = row.get("redirect_url")
    try:
        parts = urlsplit(url or "")
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            url = None
    except (TypeError, ValueError, AttributeError):
        url = None
    low, high = map(money, [row.get("salary_min"), row.get("salary_max")])
    # A malformed bound is different from a truly absent single-point bound.
    if (low is None and row.get("salary_min") is not None) or (
        high is None and row.get("salary_max") is not None
    ):
        low = high = None
    predicted = {"0": False, "1": True, "true": True, "false": False}.get(
        str(row.get("salary_is_predicted")).lower()
    )
    # Adzuna ranges are assumed annual in local currency when no unit is supplied.
    # An explicit unrecognised unit must never fall through to this default.
    raw_period = row.get("salary_period")
    period = str("annual" if raw_period is None else raw_period).lower()
    raw_currency = row.get("currency") or COUNTRIES[country]
    return JobPosting(
        id="adzuna:" + country + ":" + key,
        provider_id=key,
        source="Adzuna",
        title=title,
        employer=text((row.get("company") or {}).get("display_name")) or None,
        location=text((row.get("location") or {}).get("display_name")),
        created=date,
        retrieved=now.astimezone(UTC),
        url=url,
        description=text(row.get("description"), 1500),
        salary_min=low,
        salary_max=high,
        estimated=predicted,
        currency=str(raw_currency).upper(),
        period=period if period in ("annual", "monthly", "hourly") else "unknown",
    )


def fold(value: str) -> str:
    return " ".join(value.casefold().split())


def deduplicate(previous: dict[str, JobPosting], incoming: list[JobPosting]):
    """Prefer first observation. Text similarity alone would collapse template adverts."""
    jobs = {}
    urls = set()
    groups = {}
    for job in [*previous.values(), *incoming]:
        url = urlsplit(job.url) if job.url else None
        # Only strip tracking queries for path-identified Adzuna redirects.
        canonical = (
            (url.hostname, url.path.rstrip("/")) if url and "/land/ad/" in url.path else job.url
        )
        if job.id in jobs or canonical and canonical in urls:
            continue
        if job.employer and job.location and len(job.description) >= 80:
            group = tuple(map(fold, (job.employer, job.title, job.location)))
            snippet = fold(job.description)
            seen = groups.setdefault(group, [])
            if any(SequenceMatcher(None, snippet, other).ratio() >= 0.96 for other in seen):
                continue
            seen.append(snippet)
        jobs[job.id] = job
        if canonical:
            urls.add(canonical)
    return jobs
