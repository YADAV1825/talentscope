"""Multi-ATS public employer board adapters supplementing Greenhouse.

Only vetted, unauthenticated public ATS endpoints are queried. Every secondary
source fails open with a diagnostic warning so Greenhouse remains operational.
"""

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
        sal = [
            c
            for c in (tier.get("components") or [])
            if isinstance(c, dict) and c.get("compensationType") == "Salary"
        ]
        if len(sal) != 1:
            continue
        item = sal[0]
        low, high = money(item.get("minValue")), money(item.get("maxValue"))
        currency = str(item.get("currencyCode") or "").upper()
        period = _INTERVAL_MAP.get(fold(str(item.get("interval") or "")), "unknown")
        if low and high and low <= high and len(currency) == 3 and currency.isalpha():
            candidates.append((tier.get("title") or "", low, high, currency, period))
    if len(candidates) == 1:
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
                    "jobUrl": r.get("jobUrl"),
                    "description": condense_description(
                        r.get("descriptionPlain") or r.get("descriptionHtml"), 1500
                    ),
                    "compensation": r.get("compensation"),
                }
            )
        return kept

    def search(self, titles, location, country, days, limit):
        with self.lock, ThreadPoolExecutor(max_workers=8) as pool:
            now_mono = time.monotonic()
            stale = [b for b in ASHBY_BOARDS if now_mono >= self.expires.get(b[0], 0)]
            if stale:
                refreshed = dict(
                    zip([b[0] for b in stale], pool.map(self._board, stale), strict=True)
                )
                done = time.monotonic()
                all_failed = all(rows is None for rows in refreshed.values())
                for slug, rows in refreshed.items():
                    self.index[slug] = rows
                    ttl = 0 if all_failed else (900 if rows is not None else 60)
                    self.expires[slug] = done + ttl
            boards = [slug for slug, _ in ASHBY_BOARDS if self.index.get(slug) is not None]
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
                            retrieved=now,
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
            results = [item[5] for item in sorted(candidates, reverse=True)[:limit]]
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
        kept = []
        for r in rows:
            if not isinstance(r, dict) or not r.get("id"):
                continue
            cats = r.get("categories") or {}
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
                    "hostedUrl": r.get("hostedUrl"),
                    "description": condense_description(
                        r.get("descriptionPlain") or r.get("description"), 1500
                    ),
                    "salaryRange": r.get("salaryRange"),
                }
            )
        return kept

    def search(self, titles, location, country, days, limit):
        with self.lock, ThreadPoolExecutor(max_workers=4) as pool:
            now_mono = time.monotonic()
            stale = [b for b in LEVER_BOARDS if now_mono >= self.expires.get(b[0], 0)]
            if stale:
                refreshed = dict(
                    zip([b[0] for b in stale], pool.map(self._board, stale), strict=True)
                )
                done = time.monotonic()
                all_failed = all(rows is None for rows in refreshed.values())
                for slug, rows in refreshed.items():
                    self.index[slug] = rows
                    ttl = 0 if all_failed else (900 if rows is not None else 60)
                    self.expires[slug] = done + ttl
            boards = [slug for slug, _ in LEVER_BOARDS if self.index.get(slug) is not None]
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
                            retrieved=now,
                            url=safe_url(row["hostedUrl"], https_only=True),
                            description=row["description"],
                            salary_min=low,
                            salary_max=high,
                            currency=currency,
                            period=period,
                            estimated=False if low is not None else None,
                        )
                        candidates.append((tier, date, slug, row["id"], posting))
                    except (TypeError, ValueError, KeyError, AttributeError):
                        continue
            results = [item[4] for item in sorted(candidates, reverse=True)[:limit]]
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
        # Cap at 3 pages (300 newest openings per country) so multi-country catalogs stay crisp.
        for page_idx in range(3):
            rows = self.get(
                f"{SR_ROOT}/{slug}/postings",
                {"country": country, "limit": 100, "offset": page_idx * 100},
                "content",
            )
            if rows is None:
                return collected if collected else None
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
        sections = (detail.get("jobAd") or {}).get("sections") or {}
        prose = " ".join(
            str(sec.get("text") or "")
            for sec in sections.values()
            if isinstance(sec, dict) and sec.get("text")
        )
        return {
            "url": safe_url(detail.get("postingUrl"), https_only=True),
            "description": condense_description(prose, 1500),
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
            selected = sorted(candidates, reverse=True)[:limit]
            need = [
                (item[2], item[3]) for item in selected if (item[2], item[3]) not in self.details
            ]
            for key, det in zip(need, pool.map(self._detail, need), strict=True):
                if det is not None:
                    self.details[key] = det
            results = []
            for _, date, slug, ident, row in selected:
                det = self.details.get((slug, ident), {})
                results.append(
                    JobPosting(
                        id=f"smartrecruiters:{slug}:{ident}",
                        provider_id=ident,
                        source="SmartRecruiters",
                        title=row["title"],
                        employer=row["employer"],
                        location=row["location"],
                        created=date,
                        retrieved=now,
                        url=det.get("url"),
                        description=det.get("description", ""),
                        salary_min=None,
                        salary_max=None,
                        currency="",
                        period="unknown",
                        estimated=None,
                    )
                )
            return {"results": results, "boards": [f"smartrecruiters:{b}" for b in boards]}


class PublicMarketPanel:
    """Composite public employer panel keeping Greenhouse primary and secondary failures isolated."""

    def __init__(self, get):
        self.greenhouse = Greenhouse(get)
        self.ashby = AshbyPanel(get)
        self.lever = LeverPanel(get)
        self.smartrecruiters = SmartRecruitersPanel(get)

    def search(self, titles, location, country, days, limit):
        with ThreadPoolExecutor(max_workers=4) as pool:
            gh_fut = pool.submit(self.greenhouse.search, titles, location, country, days, limit)
            sec_futs = {
                "Ashby": pool.submit(self.ashby.search, titles, location, country, days, limit),
                "Lever": pool.submit(self.lever.search, titles, location, country, days, limit),
                "SmartRecruiters": pool.submit(
                    self.smartrecruiters.search, titles, location, country, days, limit
                ),
            }
            try:
                gh = gh_fut.result()
            except Exception:
                gh = {
                    "results": [],
                    "partial": True,
                    "boards": [],
                    "warnings": ["Primary Greenhouse boards temporarily unavailable."],
                }
            results = list(gh["results"])
            boards = list(gh["boards"])
            warnings = list(gh.get("warnings", []))
            degraded = []
            for name, fut in sec_futs.items():
                try:
                    sub = fut.result()
                    if not sub["boards"]:
                        degraded.append(name)
                    else:
                        boards.extend(sub["boards"])
                        results.extend(sub["results"])
                except Exception:
                    degraded.append(name)
            if degraded:
                warnings.append(
                    "Secondary boards temporarily unavailable: " + ", ".join(degraded) + "."
                )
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
            "partial": gh["partial"] and not deduped,
            "boards": boards,
            "warnings": warnings,
        }
