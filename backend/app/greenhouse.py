"""Public Greenhouse Job Board API. Only board tokens below can become request URLs."""

import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.postings import condense_description, fold, money, safe_url, text
from app.schemas import JobPosting

ROOT = "https://boards-api.greenhouse.io/v1/boards"
# Configured boards, not a guarantee of availability. Trading names come from each ad.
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
    "gocardless",
    "wise",
    "adyen",
    "tide",
    "canonical",
    "datadog",
    "twilio",
    "coinbase",
    "doordashusa",
    "waymo",
    "roblox",
    "scaleai",
    "brex",
    "affirm",
    "gusto",
    "chime",
    "carta",
    "oscar",
    "mavenclinic",
    "flatironhealth",
    "flexport",
    "lyft",
    "instacart",
    "faire",
    "reddit",
    "pinterest",
    "duolingo",
    "coursera",
    "discord",
    "squarespace",
    "grafanalabs",
    "asana",
    "dropbox",
    "hubspotjobs",
    "launchdarkly",
    "airtable",
    "klaviyo",
    "vercel",
    "ziprecruiter",
    "mixpanel",
    "cockroachlabs",
    "planetscale",
    "netlify",
    "verkada",
    "coreweave",
    "lucidmotors",
    "spacex",
    "andurilindustries",
    "clear",
    "druva",
    "graphcore",
    "cleo",
    "celonis",
    "n26",
)
PLACES = {
    "bangalore": "bengaluru",
    "bengaluru": "bengaluru",
    "bombay": "mumbai",
    "mumbai": "mumbai",
    "gurgaon": "gurugram",
    "gurugram": "gurugram",
    "calcutta": "kolkata",
    "madras": "chennai",
    "poona": "pune",
    "nyc": "new york",
    "new york city": "new york",
    "sf": "san francisco",
    "san francisco bay area": "san francisco",
    "bay area": "san francisco",
    "tx": "texas",
    "uk": "united kingdom",
}
COUNTRY_NAMES = {
    "gb": ("united kingdom", "uk", "great britain", "england", "scotland", "wales"),
    "us": ("united states", "united states of america", "usa", "us"),
    "in": ("india", "bharat"),
    "ca": ("canada",),
    "au": ("australia",),
    "de": ("germany", "deutschland"),
    "fr": ("france",),
    "sg": ("singapore",),
    "at": ("austria",),
    "be": ("belgium",),
    "br": ("brazil", "brasil"),
    "ch": ("switzerland",),
    "es": ("spain",),
    "it": ("italy",),
    "mx": ("mexico",),
    "nl": ("netherlands",),
    "nz": ("new zealand",),
    "pl": ("poland",),
    "za": ("south africa",),
}
REGIONS = {
    ("us", "texas"): {
        "austin",
        "houston",
        "dallas",
        "san antonio",
        "fort worth",
        "plano",
        "irving",
        "frisco",
    },
    ("us", "california"): {
        "san francisco",
        "san jose",
        "palo alto",
        "mountain view",
        "sunnyvale",
        "menlo park",
        "oakland",
        "los angeles",
        "san diego",
    },
    ("us", "washington"): {"seattle", "bellevue", "redmond"},
    ("us", "massachusetts"): {"boston", "cambridge", "somerville"},
    ("in", "karnataka"): {"bengaluru", "mysuru"},
    ("in", "maharashtra"): {"mumbai", "pune", "thane"},
    ("in", "telangana"): {"hyderabad"},
    ("gb", "england"): {"london", "manchester", "bristol", "cambridge", "oxford"},
}
_ANNUAL_RE = re.compile(r"\b(?:annual(?:ly)?|per year|per annum|yearly)\b|/\s*(?:yr|year)\b")
_BASE_TITLE_RE = re.compile(
    r"\b(?:base\s+salar(?:y|ies)|starting\s+salary\s+range|annual\s+base)\b", re.I
)
_AUX_TITLE_RE = re.compile(
    r"\b(?:variable|bonus|commission|ote|on[- ]target earnings|equity)\b",
    re.I,
)
_PAY_HTML_RE = re.compile(
    r'<div[^>]*class=["\'][^"\']*pay-transparency[^"\']*["\'][^>]*>(.*?)</div>', re.I | re.S
)
_DC = re.compile(r"\bwashington,?\s+d\.?c\b\.?", re.I)


def place(value):
    name = fold(value)
    return PLACES.get(name, name)


def _country_tokens(label_parts):
    return {code for code, names in COUNTRY_NAMES.items() if any(v in names for v in label_parts)}


def in_scope(location, country, label):
    """Conservative text matching, not a claim to know coordinates or commute distance."""
    # Keep the district distinct from Washington state before splitting city qualifiers.
    wanted = place(_DC.sub("washington dc", location).split(",")[0])
    if not wanted or not label:
        return False
    country_aliases = COUNTRY_NAMES.get(country, ())
    country_query = wanted in country_aliases and wanted not in {"england", "scotland", "wales"}
    region_cities = REGIONS.get((country, wanted), set())
    for part in re.split(r"[;|/]", label):
        part = _DC.sub("washington dc", part)
        parts = [place(v) for v in part.split(",") if v.strip()]
        if not parts:
            continue
        countries = _country_tokens(parts)
        if countries and country not in countries:
            continue
        if country_query and country in countries:
            return True
        if wanted == "washington" and "washington dc" in parts:
            continue
        # A city query requires a named place, even on a remote ad.
        if wanted in parts or re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", fold(part)):
            return True
        if region_cities and parts[0] in region_cities:
            return True
    return False


def location_label(row):
    """Prefer specific office/metadata places when top-level location says only Hybrid or Distributed."""
    labels = []
    seen = set()

    def add(raw):
        cleaned = text(raw, 200)
        key = fold(cleaned)
        if cleaned and key not in seen:
            seen.add(key)
            labels.append(cleaned)

    top = (row.get("location") or {}).get("name")
    add(top)
    for office in row.get("offices") or []:
        if isinstance(office, dict):
            add(office.get("name"))
    for item in row.get("metadata") or []:
        if not isinstance(item, dict):
            continue
        mname = fold(str(item.get("name") or ""))
        if not any(k in mname for k in ("location", "place", "office", "city")):
            continue
        val = item.get("value")
        if isinstance(val, list):
            for entry in val:
                add(entry)
        elif isinstance(val, str):
            add(val)
    return "; ".join(labels)[:600]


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


def _period_from_text(label, currency):
    # Conflicting periods or explicit unsupported units must not become an annual
    # observation just because the surrounding copy also mentions a base salary.
    if re.search(
        r"\b(?:weekly|biweekly|daily|per week|per day|per shift|per diem)\b|/(?:wk|day)\b", label
    ):
        return "unknown"
    label = re.sub(r"\bannual (?:bonus|equity|commission|incentive)\b", "", label)
    periods = [
        unit
        for unit, found in (
            ("hourly", re.search(r"\b(?:hourly|per hour)\b|/\s*(?:hr|hour)\b", label)),
            ("monthly", re.search(r"\b(?:monthly|per month)\b|/\s*(?:mo|month)\b", label)),
            ("annual", _ANNUAL_RE.search(label)),
        )
        if found
    ]
    if periods:
        return periods[0] if len(periods) == 1 else "unknown"
    # US boards often label their range only "base salary". This is an explicit
    # convention in the report, not a period supplied by the API.
    if currency == "USD" and re.search(r"\bbase salar(?:y|ies)\b", label):
        return "annual"
    return "unknown"


def _pay_block_text(content):
    if not isinstance(content, str) or "pay-transparency" not in content:
        return ""
    decoded = html.unescape(content)
    m = _PAY_HTML_RE.search(decoded)
    return fold(text(m.group(1), 1500)) if m else ""


def _select_range(ranges):
    unique = []
    seen = set()
    for item in ranges:
        if not isinstance(item, dict):
            return None
        sig = tuple(
            sorted(
                (k, str(item.get(k)))
                for k in ("min_cents", "max_cents", "currency_type", "title", "blurb")
            )
        )
        if sig not in seen:
            seen.add(sig)
            unique.append(item)
    # An OTE or annual bonus can be a valid number without being base pay.
    # In a component breakdown, isolate one named base; never add components.
    candidates = [r for r in unique if not _AUX_TITLE_RE.search(text(r.get("title")))]
    if len(candidates) == 1 and (
        len(unique) == 1 or _BASE_TITLE_RE.search(text(candidates[0].get("title")))
    ):
        return candidates[0]
    return None


def salary(job):
    """Keep only an unambiguous structured range; never pool competing geographic tiers."""
    ranges = job.get("pay_input_ranges")
    if not isinstance(ranges, list) or not ranges:
        return None, None, "", "unknown"
    pay = _select_range(ranges)
    if not isinstance(pay, dict):
        return None, None, "", "unknown"
    low, high = money(pay.get("min_cents")), money(pay.get("max_cents"))
    currency = str(pay.get("currency_type") or "").upper()
    if not low or not high or low > high or not re.fullmatch("[A-Z]{3}", currency):
        return None, None, "", "unknown"
    label = fold(text(pay.get("title")) + " " + text(pay.get("blurb"), 1500))
    # Do not borrow a period from another compensation component's HTML block.
    if len(ranges) == 1:
        label += " " + _pay_block_text(job.get("content"))
    period = _period_from_text(label, currency)
    return low / 100, high / 100, currency, period


def posting(board, job, retrieved):
    low, high, currency, period = salary(job)
    description = condense_description(job.get("content"), 1500)
    url = safe_url(job.get("absolute_url"), https_only=True)
    return JobPosting(
        id=f"greenhouse:{board}:{job['id']}",
        provider_id=str(job["id"]),
        source="Greenhouse",
        title=text(job["title"]),
        employer=text(job.get("company_name")) or None,
        location=location_label(job),
        created=datetime.fromisoformat(job["first_published"]),
        retrieved=retrieved,
        url=url,
        description=description,
        salary_min=low,
        salary_max=high,
        currency=currency,
        period=period,
        estimated=False if low is not None else None,
    )


def _compact_index_row(row):
    return {
        "id": row["id"],
        "internal_job_id": row.get("internal_job_id", True),
        "title": row["title"],
        "first_published": row["first_published"],
        "application_deadline": row.get("application_deadline"),
        "location_label": location_label(row),
        "updated_at": row.get("updated_at"),
    }


class Greenhouse:
    """Cache public indexes and selected details for 15 minutes, never user queries."""

    def __init__(self, get):
        self.get = get
        self.lock = threading.Lock()
        self.board_expires = {}
        self.index = {}
        self.details = {}
        self.detail_versions = {}

    def _board(self, board):
        rows = self.get(f"{ROOT}/{board}/jobs", {}, "jobs")
        # Distinguish a broken index schema from an employer with no openings.
        if rows and not any(
            isinstance(r, dict) and {"title", "location", "first_published", "id"} <= r.keys()
            for r in rows
        ):
            return None
        if rows is None:
            return None
        compact = []
        for row in rows:
            try:
                if isinstance(row, dict) and isinstance(row.get("id"), int):
                    compact.append(_compact_index_row(row))
            except (KeyError, TypeError, AttributeError):
                continue
        return compact

    def _detail(self, key):
        board, ident = key
        job = self.get(f"{ROOT}/{board}/jobs/{ident}", {"pay_transparency": "true"}, None)
        if not isinstance(job, dict) or job.get("id") != ident:
            return None
        try:
            detail = posting(board, job, datetime.now(UTC))
            if detail.title and detail.location and detail.created.tzinfo:
                return detail
            return None
        except (ValueError, TypeError, KeyError, AttributeError):
            return None

    def _evict_stale_details(self, refreshed):
        """Retain unchanged detail objects across 15m refreshes when updated_at matches."""
        for board, rows in refreshed.items():
            current = {row["id"]: row.get("updated_at") for row in rows} if rows is not None else {}
            for key in [k for k in self.details if k[0] == board]:
                ver = self.detail_versions.get(key)
                new_ver = current.get(key[1])
                if key[1] not in current or not (ver and new_ver and ver == new_ver):
                    self.details.pop(key, None)
                    self.detail_versions.pop(key, None)

    def search(self, titles, location, country, days, limit):
        # One refresh at a time across overlapping runs. The pool bounds fan-out,
        # including on a cold start. Detail responses are keyed by board AND post.
        with self.lock, ThreadPoolExecutor(max_workers=12) as pool:
            now_mono = time.monotonic()
            stale = [b for b in BOARDS if now_mono >= self.board_expires.get(b, 0)]
            if stale:
                refreshed = dict(zip(stale, pool.map(self._board, stale), strict=True))
                self._evict_stale_details(refreshed)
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
            primary = queries[0]
            candidates = []
            versions = {}
            for board in boards:
                for row in self.index[board]:
                    try:
                        if row.get("internal_job_id", True) is None:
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
                        if in_scope(location, country, row["location_label"]):
                            tier = 1 if primary <= tokens else 0
                            candidates.append((tier, date, board, row["id"]))
                            versions[(board, row["id"])] = row.get("updated_at")
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
            keys = [
                (board, ident) for _, _, board, ident in sorted(candidates, reverse=True)[:limit]
            ]
            fresh = [key for key in keys if key not in self.details]
            for key, detail in zip(fresh, pool.map(self._detail, fresh), strict=True):
                if detail:
                    self.details[key] = detail
                    self.detail_versions[key] = versions.get(key)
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
