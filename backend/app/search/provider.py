"""Web search behind a small interface, with Tavily as the implementation.

Results are used only in memory, to find candidate official websites and
job boards. Nothing Tavily returns is stored except the address found
(and the query that was run, in discovery_queries) - see README "Tavily".
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings

logger = logging.getLogger("app.search")

TAVILY_URL = "https://api.tavily.com/search"
_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class SearchError(Exception):
    """code: search_not_configured, search_auth_failed, search_limit_reached,
    search_unavailable, search_invalid_response, search_bad_request."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, *, max_results: int, include_domains: list[str] | None = None,
               exclude_domains: list[str] | None = None) -> list[SearchResult]: ...


class TavilySearch:
    name = "tavily"
    credits_per_search = 1  # search_depth "basic"

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.api_key = settings.tavily_api_key.strip()
        self.timeout = settings.search_timeout_seconds
        self.max_retries = settings.search_max_retries
        self.sleep = sleep
        self.client = httpx.Client(transport=transport, timeout=httpx.Timeout(self.timeout, connect=10.0), trust_env=False)

    def search(self, query: str, *, max_results: int, include_domains: list[str] | None = None,
               exclude_domains: list[str] | None = None) -> list[SearchResult]:
        body: dict = {
            "query": query[:400],
            "search_depth": "basic",
            "topic": "general",
            "max_results": max(1, min(int(max_results), 20)),
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "country": "india",
        }
        if include_domains:
            body["include_domains"] = include_domains[:300]
        if exclude_domains:
            body["exclude_domains"] = exclude_domains[:150]
        attempt = 0
        while True:
            try:
                response = self.client.post(TAVILY_URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"})
            except httpx.TimeoutException:
                status, retry_after = None, None
                logger.warning("search_request_timeout")
            except httpx.HTTPError:
                status, retry_after = None, None
                logger.warning("search_request_failed")
            else:
                status = response.status_code
                if status == 200:
                    return self._parse(response)
                if status == 401:
                    raise SearchError("search_auth_failed")
                if status in (432, 433):
                    raise SearchError("search_limit_reached")  # plan or pay-as-you-go limit
                if status == 400 or (400 <= status < 500 and status not in _RETRY_STATUS):
                    raise SearchError("search_bad_request")
                retry_after = response.headers.get("retry-after")
                logger.warning("search_request_failed", extra={"status_code": status})
            if attempt >= self.max_retries:
                raise SearchError("search_unavailable")
            attempt += 1
            delay = min(float(retry_after), 30.0) if retry_after and retry_after.isdigit() else 2.0 * attempt
            self.sleep(delay)

    @staticmethod
    def _parse(response: httpx.Response) -> list[SearchResult]:
        try:
            data = response.json()
        except ValueError as exc:
            raise SearchError("search_invalid_response") from exc
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise SearchError("search_invalid_response")
        out = []
        for item in results:
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                out.append(SearchResult(url=item["url"][:2000], title=str(item.get("title") or "")[:300]))
        return out


def get_search_provider(settings: Settings) -> SearchProvider | None:
    return TavilySearch(settings) if settings.search_configured else None
