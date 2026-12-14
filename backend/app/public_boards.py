"""Multi-ATS public employer board adapters supplementing Greenhouse.

Each adapter searches a configured list of public JSON endpoints. A failed
board is missing evidence, not a successful search with no openings.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.greenhouse import Greenhouse, in_scope, terms
from app.postings import condense_description, deduplicate, fold, money, safe_url, text
from app.schemas import JobPosting

ASHBY_ROOT = "https://api.ashbyhq.com/posting-api/job-board"
LEVER_ROOT = "https://api.lever.co/v0/postings"
SR_ROOT = "https://api.smartrecruiters.com/v1/companies"

ASHBY_BOARDS = (
    ("openai", "OpenAI"),
    ("harvey", "Harvey"),
    ("ramp", "Ramp"),
    ("notion", "Notion"),
    ("perplexity", "Perplexity"),
    ("plaid", "Plaid"),
    ("cohere", "Cohere"),
    ("elevenlabs", "ElevenLabs"),
    ("supabase", "Supabase"),
    ("lovable", "Lovable"),
    ("modal", "Modal"),
    ("vanta", "Vanta"),
    ("writer", "Writer"),
    ("suno", "Suno"),
    ("replit", "Replit"),
    ("linear", "Linear"),
    ("deliveroo", "Deliveroo"),
    ("posthog", "PostHog"),
    ("runway", "Runway"),
    ("wayve", "Wayve"),
    ("synthesia", "Synthesia"),
    ("alan", "Alan"),
    ("helsing", "Helsing"),
    ("cognition", "Cognition"),
)

LEVER_BOARDS = (
    ("palantir", "Palantir"),
    ("zoox", "Zoox"),
)

SR_BOARDS = (
    ("BoschGroup", "Bosch Group"),
    ("Experian", "Experian"),
    ("Eurofins", "Eurofins"),
    ("Wise", "Wise"),
    ("Devoteam", "Devoteam"),
)

_INTERVAL_MAP = {
    # Lever uses hyphenated units; Ashby uses e.g. "1 YEAR". Unsupported
    # intervals such as bi-week-salary still count as disclosure, not quartiles.
    "per-year-salary": "annual",
    "per-hour-wage": "hourly",
    "per-month-salary": "monthly",
    "1 year": "annual",
    "annual": "annual",
    "year": "annual",
    "1 hour": "hourly",
    "hour": "hourly",
    "hourly": "hourly",
    "1 month": "monthly",
    "month": "monthly",
    "monthly": "monthly",
}


def _refresh_indexes(panel, boards, pool):
    """Ashby and Lever return complete ads in their indexes. Cache by board, not query.

    The caller holds the adapter lock so overlapping runs share a single refresh.
    Cool down individual outages briefly, but permit a retry after total failure.
    """
    now = time.monotonic()
    stale = [b for b in boards if now >= panel.expires.get(b[0], 0)]
    if stale:
        refreshed = list(pool.map(panel._board, stale))
        all_failed = all(rows is None for rows in refreshed)
        for (slug, _), rows in zip(stale, refreshed, strict=True):
            panel.index[slug] = rows
            ttl = 0 if all_failed else (900 if rows is not None else 60)
            panel.expires[slug] = time.monotonic() + ttl
    return [slug for slug, _ in boards if panel.index.get(slug) is not None]


def _join_unique(values, limit=600):
    seen = set()
    kept = []
    for raw in values:
        cleaned = text(raw, 200)
        key = fold(cleaned)
        if cleaned and key not in seen:
            seen.add(key)
            kept.append(cleaned)
    return "; ".join(kept)[:limit]


def _candidate_rank(titles, row_title):
    queries = [terms(t) or {fold(t)} for t in titles]
    tokens = terms(text(row_title))
    if not any(q <= tokens for q in queries):
        return None
    return 1 if queries[0] <= tokens else 0


def _ashby_salary(row, location, country):
    comp = row.get("compensation")
    if not isinstance(comp, dict):
        return None, None, "", "unknown"
    tiers = comp.get("compensationTiers")
    if not isinstance(tiers, list):
        return None, None, "", "unknown"
    candidates = []
    for tier in tiers:
        if not isinstance(tier, dict):
            continue
        components = tier.get("components")
        if not isinstance(components, list):
            continue
        sal = [
            c for c in components if isinstance(c, dict) and c.get("compensationType") == "Salary"
        ]
        if len(sal) != 1:
            continue
        item = sal[0]
        low, high = money(item.get("minValue")), money(item.get("maxValue"))
        currency = str(item.get("currencyCode") or "").upper()
        period = _INTERVAL_MAP.get(fold(str(item.get("interval") or "")), "unknown")
        if low and high and low <= high and len(currency) == 3 and currency.isalpha():
            candidates.append((text(tier.get("title")), low, high, currency, period))
    # A malformed neighbouring tier does not make the remaining tier global.
    if len(tiers) == len(candidates) == 1:
        _, low, high, currency, period = candidates[0]
        return low, high, currency, period
    # Multiple pay zones: adopt a range only when one tier uniquely labels the searched place.
    matched = [c for c in candidates if c[0] and in_scope(location, country, c[0])]
    if len(matched) == 1:
        _, low, high, currency, period = matched[0]
        return low, high, currency, period
    return None, None, "", "unknown"


class AshbyPanel:
    """Fetch public Ashby job boards with inline descriptions and structured pay tiers."""

    def __init__(self, get):
        self.get = get
        self.lock = threading.Lock()
        self.expires = {}
        self.index = {}

    def _board(self, item):
        slug, employer = item
        rows = self.get(f"{ASHBY_ROOT}/{slug}", {"includeCompensation": "true"}, "jobs")
        if rows is None:
            return None
        retrieved = datetime.now(UTC)
        kept = []
        for r in rows:
            if not isinstance(r, dict) or r.get("isListed") is False or not r.get("id"):
                continue
            locs = [r.get("location")] + [
                s.get("location")
                for s in (r.get("secondaryLocations") or [])
                if isinstance(s, dict)
            ]
            kept.append(
                {
                    "id": str(r["id"]),
                    "employer": employer,
                    "title": text(r.get("title")),
                    "location": _join_unique(locs),
                    "publishedAt": r.get("publishedAt"),
                    "retrieved": retrieved,
                    "jobUrl": r.get("jobUrl"),
                    "description": condense_description(
                        r.get("descriptionPlain") or r.get("descriptionHtml"), 1500
                    ),
                    "compensation": r.get("compensation"),
                }
            )
        return kept if kept or not rows else None

    def search(self, titles, location, country, days, limit):
        with self.lock, ThreadPoolExecutor(max_workers=8) as pool:
            boards = _refresh_indexes(self, ASHBY_BOARDS, pool)
            now = datetime.now(UTC)
            cutoff = now - timedelta(days=days)
            candidates = []
            for slug in boards:
                for row in self.index[slug]:
                    try:
                        if not row["title"] or not row["location"]:
                            continue
                        tier = _candidate_rank(titles, row["title"])
                        if tier is None:
                            continue
                        date = datetime.fromisoformat(row["publishedAt"])
                        if not date.tzinfo or not cutoff <= date <= now:
                            continue
                        if not in_scope(location, country, row["location"]):
                            continue
                        low, high, currency, period = _ashby_salary(row, location, country)
                        posting = JobPosting(
                            id=f"ashby:{slug}:{row['id']}",
                            provider_id=row["id"],
                            source="Ashby",
                            title=row["title"],
                            employer=row["employer"],
                            location=row["location"],
                            created=date,
                            retrieved=row["retrieved"],
                            url=safe_url(row["jobUrl"], https_only=True),
                            description=row["description"],
                            salary_min=low,
                            salary_max=high,
                            currency=currency,
                            period=period,
                            estimated=False if low is not None else None,
                        )
                        candidates.append(
                            (tier, date, 1 if low is not None else 0, slug, row["id"], posting)
                        )
                    except (TypeError, ValueError, KeyError, AttributeError):
                        continue
            # Identical IDs and timestamps can repeat; never compare Pydantic objects on a tie.
            candidates.sort(key=lambda item: item[:-1], reverse=True)
            results = [item[-1] for item in candidates[:limit]]
            return {"results": results, "boards": [f"ashby:{b}" for b in boards]}


class LeverPanel:
    """Fetch public Lever boards returning bare JSON posting arrays."""

    def __init__(self, get):
        self.get = get
        self.lock = threading.Lock()
        self.expires = {}
        self.index = {}

    def _board(self, item):
        slug, employer = item
        rows = self.get(f"{LEVER_ROOT}/{slug}", {"mode": "json"}, None)
        if not isinstance(rows, list):
            return None
        retrieved = datetime.now(UTC)
        kept = []
        for r in rows:
            if not isinstance(r, dict) or not r.get("id"):
                continue
            cats = r.get("categories") or {}
            if not isinstance(cats, dict):
                continue
            locs = list(cats.get("allLocations") or [])
            if cats.get("location"):
                locs.insert(0, cats["location"])
            kept.append(
                {
                    "id": str(r["id"]),
                    "employer": employer,
                    "title": text(r.get("text")),
                    "location": _join_unique(locs),
                    "createdAt": r.get("createdAt"),
                    "retrieved": retrieved,
                    "hostedUrl": r.get("hostedUrl"),
                    "description": condense_description(
                        r.get("descriptionPlain") or r.get("description"), 1500
                    ),
                    "salaryRange": r.get("salaryRange"),
                }
            )
        return kept if kept or not rows else None

    def search(self, titles, location, country, days, limit):
        with self.lock, ThreadPoolExecutor(max_workers=4) as pool:
            boards = _refresh_indexes(self, LEVER_BOARDS, pool)
            now = datetime.now(UTC)
            cutoff = now - timedelta(days=days)
            candidates = []
            for slug in boards:
                for row in self.index[slug]:
                    try:
                        if not row["title"] or not row["location"]:
                            continue
                        tier = _candidate_rank(titles, row["title"])
                        if tier is None:
                            continue
                        ms = row.get("createdAt")
                        if not isinstance(ms, (int, float)):
                            continue
                        date = datetime.fromtimestamp(ms / 1000, UTC)
                        if not cutoff <= date <= now:
                            continue
                        if not in_scope(location, country, row["location"]):
                            continue
                        low = high = None
                        currency, period = "", "unknown"
                        sr = row.get("salaryRange")
                        if isinstance(sr, dict):
                            lo, hi = money(sr.get("min")), money(sr.get("max"))
                            cur = str(sr.get("currency") or "").upper()
                            iv = _INTERVAL_MAP.get(fold(str(sr.get("interval") or "")), "unknown")
                            if lo and hi and lo <= hi and len(cur) == 3 and cur.isalpha():
                                low, high, currency, period = lo, hi, cur, iv
                        posting = JobPosting(
                            id=f"lever:{slug}:{row['id']}",
                            provider_id=row["id"],
                            source="Lever",
                            title=row["title"],
                            employer=row["employer"],
                            location=row["location"],
                            created=date,
                            retrieved=row["retrieved"],
                            url=safe_url(row["hostedUrl"], https_only=True),
                            description=row["description"],
                            salary_min=low,
                            salary_max=high,
                            currency=currency,
                            period=period,
                            estimated=False if low is not None else None,
                        )
                        candidates.append((tier, date, slug, row["id"], posting))
                    except (
                        TypeError,
                        ValueError,
                        KeyError,
                        AttributeError,
                        OverflowError,
                        OSError,
                    ):
                        continue
            candidates.sort(key=lambda item: item[:-1], reverse=True)
            results = [item[-1] for item in candidates[:limit]]
            return {"results": results, "boards": [f"lever:{b}" for b in boards]}


class SmartRecruitersPanel:
    """Country-scoped SmartRecruiters fetcher keeping concurrent detail fetches bounded to <=4."""

    def __init__(self, get):
        self.get = get
        self.lock = threading.Lock()
        self.expires = {}
        self.index = {}
        self.details = {}

    def _board_country(self, item):
        slug, employer, country = item
        collected = []
        # Limit each country index to 300 entries. A failed later page is not
        # a complete index: drop this board and disclose it rather than cache a partial list.
        for page_idx in range(3):
            rows = self.get(
                f"{SR_ROOT}/{slug}/postings",
                {"country": country, "limit": 100, "offset": page_idx * 100},
                "content",
            )
            if rows is None:
                return None
            for r in rows:
                if not isinstance(r, dict) or not r.get("id"):
                    continue
                loc = r.get("location") or {}
                place_name = loc.get("fullLocation") or ", ".join(
                    p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p
                )
                collected.append(
                    {
                        "id": str(r["id"]),
                        "employer": text((r.get("company") or {}).get("name")) or employer,
                        "title": text(r.get("name")),
                        "location": text(place_name, 600),
                        "releasedDate": r.get("releasedDate"),
                    }
                )
            if len(rows) < 100:
                break
        return collected

    def _detail(self, key):
        slug, ident = key
        detail = self.get(f"{SR_ROOT}/{slug}/postings/{ident}", {}, None)
        if not isinstance(detail, dict) or str(detail.get("id") or "") != ident:
            return None
        ad = detail.get("jobAd")
        sections = ad.get("sections") if isinstance(ad, dict) else None
        if not isinstance(sections, dict):
            return None
        prose = " ".join(
            str(sec.get("text") or "")
            for sec in sections.values()
            if isinstance(sec, dict) and sec.get("text")
        )
        return {
            "url": safe_url(detail.get("postingUrl"), https_only=True),
            "description": condense_description(prose, 1500),
            "retrieved": datetime.now(UTC),
        }

    def search(self, titles, location, country, days, limit):
        with self.lock, ThreadPoolExecutor(max_workers=4) as pool:
            now_mono = time.monotonic()
            stale = [
                (slug, emp, country)
                for slug, emp in SR_BOARDS
                if now_mono >= self.expires.get((slug, country), 0)
            ]
            if stale:
                refreshed = dict(
                    zip([s[0] for s in stale], pool.map(self._board_country, stale), strict=True)
                )
                done = time.monotonic()
                all_failed = all(rows is None for rows in refreshed.values())
                for slug, rows in refreshed.items():
                    # No detail version field: retire this country's old snippets
                    # with the index instead of retaining stale text indefinitely.
                    for old in self.index.get((slug, country)) or []:
                        self.details.pop((slug, old["id"]), None)
                    self.index[(slug, country)] = rows
                    ttl = 0 if all_failed else (900 if rows is not None else 60)
                    self.expires[(slug, country)] = done + ttl
            boards = [slug for slug, _ in SR_BOARDS if self.index.get((slug, country)) is not None]
            now = datetime.now(UTC)
            cutoff = now - timedelta(days=days)
            candidates = []
            for slug in boards:
                for row in self.index[(slug, country)]:
                    try:
                        if not row["title"] or not row["location"]:
                            continue
                        tier = _candidate_rank(titles, row["title"])
                        if tier is None:
                            continue
                        date = datetime.fromisoformat(row["releasedDate"])
                        if not date.tzinfo or not cutoff <= date <= now:
                            continue
                        if not in_scope(location, country, row["location"]):
                            continue
                        candidates.append((tier, date, slug, row["id"], row))
                    except (TypeError, ValueError, KeyError, AttributeError):
                        continue
            candidates.sort(key=lambda item: item[:-1], reverse=True)
            selected = candidates[:limit]
            need = [
                (item[2], item[3]) for item in selected if (item[2], item[3]) not in self.details
            ]
            for key, det in zip(need, pool.map(self._detail, need), strict=True):
                if det is not None:
                    self.details[key] = det
            results = []
            for _, date, slug, ident, row in selected:
                det = self.details.get((slug, ident))
                if det is None:
                    continue
                results.append(
                    JobPosting(
                        id=f"smartrecruiters:{slug}:{ident}",
                        provider_id=ident,
                        source="SmartRecruiters",
                        title=row["title"],
                        employer=row["employer"],
                        location=row["location"],
                        created=date,
                        retrieved=det["retrieved"],
                        url=det.get("url"),
                        description=det.get("description", ""),
                        salary_min=None,
                        salary_max=None,
                        currency="",
                        period="unknown",
                        estimated=None,
                    )
                )
            return {
                "results": results,
                "boards": [f"smartrecruiters:{b}" for b in boards],
                "partial": len(results) < len(selected),
            }


class PublicMarketPanel:
    """Composite public employer panel keeping Greenhouse primary and secondary failures isolated."""

    def __init__(self, get):
        self.panels = {
            "Greenhouse": Greenhouse(get),
            "Ashby": AshbyPanel(get),
            "Lever": LeverPanel(get),
            "SmartRecruiters": SmartRecruitersPanel(get),
        }

    def search(self, titles, location, country, days, limit):
        results, boards, warnings = [], [], []
        partial = False
        # Greenhouse already names missing boards. Other providers qualify
        # board tokens with a source prefix because slugs can overlap.
        secondary = {"Ashby": ASHBY_BOARDS, "Lever": LEVER_BOARDS, "SmartRecruiters": SR_BOARDS}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                name: pool.submit(panel.search, titles, location, country, days, limit)
                for name, panel in self.panels.items()
            }
            for name, fut in futures.items():
                try:
                    sub = fut.result()
                except Exception as exc:
                    # Isolate one provider's schema drift, without logging URLs or response bodies.
                    logging.warning(
                        "board_search_failed provider=%s type=%s", name, type(exc).__name__
                    )
                    warnings.append(f"{name} temporarily unavailable.")
                    continue
                boards.extend(sub["boards"])
                results.extend(sub["results"])
                warnings.extend(sub.get("warnings", []))
                if name in secondary:
                    missing = [
                        slug
                        for slug, _ in secondary[name]
                        if f"{name.lower()}:{slug}" not in sub["boards"]
                    ]
                    if missing:
                        warnings.append(f"Unavailable {name} boards: " + ", ".join(missing) + ".")
                if sub.get("partial"):
                    # Successful hits from a different source must not hide detail loss.
                    partial = True
                    warnings.append(f"Some {name} posting details could not be retrieved.")
        primary = terms(titles[0]) or {fold(titles[0])}
        results.sort(
            key=lambda j: (
                1 if primary <= terms(j.title) else 0,
                j.created or datetime.min.replace(tzinfo=UTC),
                1 if j.salary_min is not None else 0,
                j.source == "Greenhouse",
                j.id,
            ),
            reverse=True,
        )
        deduped = list(deduplicate({}, results).values())
        return {
            "results": deduped[:limit],
            "partial": partial,
            "boards": boards,
            "warnings": warnings,
        }
