"""Public Greenhouse Job Board API. Only board tokens below can become request URLs."""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from app.postings import fold, money, text
from app.schemas import JobPosting

ROOT = "https://boards-api.greenhouse.io/v1/boards"
# This is a sampling frame, not a list of allowed roles. A board can change its
# trading name; use the employer's current company_name from each published ad.
BOARDS = (
    "stripe",
    "purestorage",
    "mongodb",
    "natera",
    "rubrik",
    "zscaler",
    "smartsheet",
    "databricks",
    "groww",
    "okta",
    "inmobi",
    "glance",
    "gitlab",
    "toast",
    "intercom",
    "monzo",
    "deliveroo",
    "figma",
    "anthropic",
    "hellofresh",
    "airbnb",
    "cloudflare",
    "samsara",
    "elastic",
)
PLACES = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "gurgaon": "gurugram",
    "nyc": "new york city",
    "san francisco bay area": "san francisco",
    "tx": "texas",
}
COUNTRY_NAMES = {
    "gb": ("united kingdom", "uk", "england", "scotland", "wales"),
    "us": ("united states", "usa", "us"),
    "in": ("india",),
    "ca": ("canada",),
    "au": ("australia",),
    "de": ("germany",),
    "fr": ("france",),
    "sg": ("singapore",),
    "at": ("austria",),
    "be": ("belgium",),
    "br": ("brazil",),
    "ch": ("switzerland",),
    "es": ("spain",),
    "it": ("italy",),
    "mx": ("mexico",),
    "nl": ("netherlands",),
    "nz": ("new zealand",),
    "pl": ("poland",),
    "za": ("south africa",),
}


def place(value):
    name = fold(value)
    return PLACES.get(name, name)


def in_scope(location, country, label):
    """Conservative text matching, not a claim to know coordinates or commute distance."""
    wanted = place(location.split(",")[0])
    if not wanted:
        return False
    for part in re.split(r"[;|/]", label):
        parts = [place(v) for v in part.split(",")]
        countries = {
            code for code, names in COUNTRY_NAMES.items() if any(v in names for v in parts)
        }
        if countries and country not in countries:
            continue
        if wanted in COUNTRY_NAMES[country] and country in countries:
            return True
        if wanted in parts or re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", fold(part)):
            return True
        if (
            country == "us"
            and wanted == "texas"
            and parts[0] in {"austin", "houston", "dallas", "san antonio", "fort worth", "plano"}
        ):
            return True
    return False


def terms(title):
    # Whole terms, preserving C++ and C#. The model still checks seniority and fit.
    return set(re.findall(r"\w+[+#]*", fold(title))) - {
        "senior",
        "sr",
        "junior",
        "jr",
        "lead",
        "staff",
        "principal",
        "mid",
        "level",
        "of",
        "the",
    }


def salary(job):
    """Keep only an unambiguous structured range; never pool competing geographic tiers."""
    ranges = job.get("pay_input_ranges")
    if not isinstance(ranges, list) or len(ranges) != 1 or not isinstance(ranges[0], dict):
        return None, None, "", "unknown"
    pay = ranges[0]
    low, high = money(pay.get("min_cents")), money(pay.get("max_cents"))
    currency = str(pay.get("currency_type") or "").upper()
    if not low or not high or low > high or not re.fullmatch("[A-Z]{3}", currency):
        return None, None, "", "unknown"
    label = fold(text(pay.get("title")) + " " + text(pay.get("blurb"), 1500))
    if re.search(r"hourly|per hour|/hr", label):
        period = "hourly"
    elif re.search(r"monthly|per month", label):
        period = "monthly"
    elif re.search(r"annual|per year|yearly|base salary", label):
        period = "annual"
    else:
        period = "unknown"
    return low / 100, high / 100, currency, period


def posting(board, job, retrieved):
    low, high, currency, period = salary(job)
    description = text(job.get("content"), 30000)
    # Many employers begin with a company bio. Preserve the first requirements
    # paragraph so our bounded prompt isn't occupied entirely by boilerplate.
    match = re.search(
        r"\b(?:minimum qualifications|what you.ll bring|what we.re looking for|"
        r"qualifications|what you.ll need|skills and experience|who you are)\b",
        description,
        re.I,
    ) or re.search(r"\brequirements\b", description, re.I)
    if match and match.start() > 400 and len(description) > 1500:
        description = description[:250] + " … " + description[max(250, match.start() - 180) :]
    url = job.get("absolute_url")
    if isinstance(url, str):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username:
            url = None
    else:
        url = None
    return JobPosting(
        id=f"greenhouse:{board}:{job['id']}",
        provider_id=str(job["id"]),
        source="Greenhouse",
        title=text(job["title"]),
        employer=text(job.get("company_name")) or None,
        location=text(job["location"]["name"], 600),
        created=datetime.fromisoformat(job["first_published"]),
        retrieved=retrieved,
        url=url,
        description=description[:1500],
        salary_min=low,
        salary_max=high,
        currency=currency,
        period=period,
        estimated=False if low is not None else None,
    )


class Greenhouse:
    """Cache public indexes and selected details for 15 minutes, never user queries."""

    def __init__(self, get):
        self.get = get
        self.lock = threading.Lock()
        self.board_expires = {}
        self.index = {}
        self.details = {}

    def _board(self, board):
        rows = self.get(f"{ROOT}/{board}/jobs", {}, "jobs")
        # Distinguish a broken index schema from an employer with no openings.
        if rows and not any(
            isinstance(r, dict) and {"title", "location", "first_published", "id"} <= r.keys()
            for r in rows
        ):
            return None
        return rows

    def _detail(self, key):
        board, ident = key
        job = self.get(f"{ROOT}/{board}/jobs/{ident}", {"pay_transparency": "true"}, None)
        if not job or job.get("id") != ident:
            return None
        try:
            detail = posting(board, job, datetime.now(UTC))
            if detail.title and detail.location and detail.created.tzinfo:
                return detail
            return None
        except (ValueError, TypeError, KeyError, AttributeError):
            return None

    def search(self, titles, location, country, days, limit):
        # One refresh at a time across overlapping runs. The pool bounds fan-out,
        # including on a cold start. Detail responses are keyed by board AND post.
        with self.lock, ThreadPoolExecutor(max_workers=4) as pool:
            now_mono = time.monotonic()
            stale = [b for b in BOARDS if now_mono >= self.board_expires.get(b, 0)]
            if stale:
                if len(stale) == len(BOARDS):
                    self.details.clear()
                refreshed = dict(zip(stale, pool.map(self._board, stale), strict=True))
                done_mono = time.monotonic()
                all_failed = all(rows is None for rows in refreshed.values())
                for b, rows in refreshed.items():
                    self.index[b] = rows
                    # Cache missing/failed boards briefly (60s) so 404s aren't hammered mid-run
                    # while transient outages still recover before the 15-minute index TTL.
                    ttl = 0 if all_failed else (900 if rows is not None else 60)
                    self.board_expires[b] = done_mono + ttl
            boards = [b for b in BOARDS if self.index.get(b) is not None]
            missing = sorted(set(BOARDS) - set(boards))
            warnings = (
                ["Unavailable Greenhouse boards: " + ", ".join(missing) + "."] if missing else []
            )
            now = datetime.now(UTC)
            cutoff = now - timedelta(days=days)
            queries = [terms(t) or {fold(t)} for t in titles]
            candidates = []
            for board in boards:
                for row in self.index[board]:
                    try:
                        if (
                            not isinstance(row["id"], int)
                            or row.get("internal_job_id", True) is None
                        ):
                            continue  # Prospect applications are not job openings.
                        date = datetime.fromisoformat(row["first_published"])
                        if not cutoff <= date <= now:
                            continue
                        if row.get("application_deadline"):
                            deadline = datetime.fromisoformat(row["application_deadline"])
                            if not deadline.tzinfo:
                                deadline = deadline.replace(tzinfo=UTC)
                            if deadline <= now:
                                continue
                        tokens = terms(text(row["title"]))
                        if not any(q <= tokens for q in queries):
                            continue
                        if in_scope(location, country, row["location"]["name"]):
                            candidates.append((date, board, row["id"]))
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
            keys = [(board, ident) for _, board, ident in sorted(candidates, reverse=True)[:limit]]
            fresh = [key for key in keys if key not in self.details]
            for key, detail in zip(fresh, pool.map(self._detail, fresh), strict=True):
                if detail:
                    self.details[key] = detail
            # A detail may have changed since the board index was fetched; only missing details are partial.
            results = [
                self.details[k]
                for k in keys
                if k in self.details
                and cutoff <= self.details[k].created <= now
                and in_scope(location, country, self.details[k].location)
            ]
            return {
                "results": results,
                "partial": any(k not in self.details for k in keys),
                "boards": boards,
                "warnings": warnings,
            }
