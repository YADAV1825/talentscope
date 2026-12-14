"""A read-only search capability. The model never sees authentication or an arbitrary URL."""

import random
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from langchain.tools import tool

from app.config import Settings
from app.schemas import COUNTRIES, Query


class RunError(Exception):
    """Only messages authored here or in graph policy may cross the HTTP boundary."""


def retry_delay(value: str | None, attempt: int) -> float:
    delay = 0.4 * 2**attempt + random.uniform(0, 0.25)
    if value:
        try:
            delay = max(
                delay,
                float(value)
                if value.isdigit()
                else parsedate_to_datetime(value).timestamp() - time.time(),
            )
        except (TypeError, ValueError, OverflowError):
            pass
    if delay > 15:
        raise RunError("Job search is rate limited. Try again later.")
    return delay


def page(client, url, params):
    """Transport retries never advance the graph's search-attempt counter."""
    for attempt in range(3):
        retry = None
        try:
            response = client.get(url, params=params, timeout=12)
            if response.status_code in (401, 403):
                raise RunError("Job search credentials were rejected.")
            if response.status_code == 429 or response.status_code >= 500:
                retry = response.headers.get("Retry-After")
            elif not response.is_success:
                raise RunError("The jobs provider rejected this search.")
            else:
                data = response.json()
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    return data["results"]
        except (httpx.TransportError, ValueError):
            pass
        if attempt < 2:
            time.sleep(retry_delay(retry, attempt))
    raise RunError("Job search failed after retries. Please try again later.")


def make_tool(settings: Settings, client: httpx.Client):
    """Bind secrets in a closure, never in tool arguments or checkpoint data."""

    @tool(args_schema=Query)
    def search_jobs(
        title: str, location: str, country: str, days: int, radius: int, pages: int
    ) -> dict:
        """Search Adzuna by one approved title, place, country code, days, km and pages of 50."""
        if country not in COUNTRIES:
            raise RunError("Unsupported country.")
        params = {
            "app_id": settings.adzuna_app_id.get_secret_value(),
            "app_key": settings.adzuna_app_key.get_secret_value(),
            "what": title,
            "where": location,
            "max_days_old": days,
            "distance": radius,
            "results_per_page": 50,
            "sort_by": "relevance",
        }
        rows = []
        for i in range(1, pages + 1):
            try:
                results = page(
                    client, f"https://api.adzuna.com/v1/api/jobs/{country}/search/{i}", params
                )
            except RunError:
                if not rows:
                    raise
                return {"results": rows, "partial": True}
            rows.extend(results[:50])
            if len(results) < 50:
                break
        return {"results": rows, "partial": False}

    return search_jobs


def fetched_at():
    return datetime.now(UTC)
