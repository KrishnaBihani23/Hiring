"""Background tasks for jobs, run by the discovery worker thread."""

import logging
import time

from app.core.config import Settings
from app.jobs.collector import CollectStats, refresh_due_boards, search_for_boards
from app.search.provider import get_search_provider
from app.web.fetcher import Fetcher

logger = logging.getLogger("app.jobs")


def refresh_task(client, settings: Settings, fetcher: Fetcher) -> bool:
    return refresh_due_boards(client, settings, fetcher)


class BoardSearchTask:
    """Looks for new public job boards through web search at most every
    `interval` seconds (each search phrase itself is repeated weekly at most)."""

    def __init__(self, interval: float = 6 * 3600, clock=time.monotonic) -> None:
        self.interval = interval
        self.clock = clock
        self._last: float | None = None

    def __call__(self, client, settings: Settings, fetcher: Fetcher) -> bool:
        now = self.clock()
        if self._last is not None and now - self._last < self.interval:
            return False
        self._last = now
        search = get_search_provider(settings)
        if search is None:
            return False
        stats = CollectStats()
        search_for_boards(client, settings, search, stats, max_searches=6)
        if stats.boards_found:
            logger.info("job_boards_found", extra={"count": stats.boards_found})
        return False  # never keeps the worker busy
