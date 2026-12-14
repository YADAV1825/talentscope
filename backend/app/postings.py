"""Shared posting cleanup and deduplication, plus normalization of optional Adzuna rows."""

import html
import math
import re
from datetime import UTC, datetime
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.schemas import COUNTRIES, JobPosting

# Preserve job identifiers such as ashby_jid: some career sites use one path for all ads.
_TRACKING_PARAMS = frozenset({"gh_src", "source", "lever-source", "ref"})
_CORP_SUFFIX = re.compile(r"[,.]?\s+\b(?:inc|llc|ltd|plc|corp|gmbh|limited)\b\.?$")


def text(value, limit=180):
    if not isinstance(value, str):
        return ""
    return " ".join(re.sub("<[^>]*>", " ", html.unescape(value)).split())[:limit]


def condense_description(raw, limit=1500):
    """Preserve requirements sections past verbose company-intro boilerplate."""
    description = text(raw, 30000)
    match = (
        re.search(
            r"\b(?:minimum qualifications|what you.ll bring|what we.re looking for|"
            r"qualifications|what you.ll need|skills and experience|who you are|"
            r"examples of desirable skills)\b",
            description,
            re.I,
        )
        or re.search(r"\brequirements\b", description, re.I)
        or re.search(r"\b(?:what you.ll do|what you will do|about the role)\b", description, re.I)
    )
    if match and match.start() > 400 and len(description) > limit:
        description = description[:250] + " … " + description[max(250, match.start() - 180) :]
    return description[:limit]


def safe_url(value, https_only=False):
    if not isinstance(value, str) or not value:
        return None
    try:
        parts = urlsplit(value)
        schemes = ("https",) if https_only else ("http", "https")
        if parts.scheme not in schemes or not parts.hostname or parts.username is not None:
            return None
        return value
    except (TypeError, ValueError, AttributeError):
        return None


def money(value):
    # Python treats bool as int, but JSON true isn't a one-dollar salary.
    if isinstance(value, bool):
        return None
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
        url=safe_url(row.get("redirect_url")),
        description=text(row.get("description"), 1500),
        salary_min=low,
        salary_max=high,
        estimated=predicted,
        currency=str(raw_currency).upper(),
        period=period if period in ("annual", "monthly", "hourly") else "unknown",
    )


def fold(value: str) -> str:
    return " ".join(value.casefold().split())


def _canonical_url(raw_url: str | None):
    if not raw_url:
        return None
    url = urlsplit(raw_url)
    # Path-identified Adzuna redirects embed signatures/click tokens only in query params.
    if "/land/ad/" in url.path:
        return (url.hostname, url.path.rstrip("/"))
    kept = [
        (k, v)
        for k, v in parse_qsl(url.query, keep_blank_values=False)
        if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_PARAMS)
    ]
    return urlunsplit((url.scheme, url.netloc, url.path.rstrip("/"), urlencode(sorted(kept)), ""))


def _employer_key(value: str) -> str:
    cleaned = fold(value)
    return _CORP_SUFFIX.sub("", cleaned).strip()


def deduplicate(previous: dict[str, JobPosting], incoming: list[JobPosting]):
    """Prefer first observation. Text similarity alone would collapse template adverts."""
    jobs = {}
    urls = set()
    groups = {}
    for job in [*previous.values(), *incoming]:
        canonical = _canonical_url(job.url)
        if job.id in jobs or canonical and canonical in urls:
            continue
        if job.employer and job.location and len(job.description) >= 80:
            group = (_employer_key(job.employer), fold(job.title), fold(job.location))
            snippet = fold(job.description)
            seen = groups.setdefault(group, [])
            if any(SequenceMatcher(None, snippet, other).ratio() >= 0.96 for other in seen):
                continue
            seen.append(snippet)
        jobs[job.id] = job
        if canonical:
            urls.add(canonical)
    return jobs
