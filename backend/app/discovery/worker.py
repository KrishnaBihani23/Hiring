"""Background work for discovery, in a thread of the API process.

Each poll: (1) claim one queued discovery run (runs stuck in "running" after a
restart are claimed again; after DISCOVERY_MAX_ATTEMPTS they fail), (2) claim
companies whose weekly recheck is due, (3) extra tasks registered by other
modules (job board refresh). All work items live in the database.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.discovery.service import CompanySavedHook, RunStats, recheck_company, run_discovery
from app.llm.provider import get_llm_provider
from app.search.provider import SearchError, get_search_provider
from app.web.fetcher import Fetcher

logger = logging.getLogger("app.discovery")

# Errors worth trying again later (the retry button is shown for these).
RETRYABLE_ERRORS = {"search_unavailable", "search_invalid_response", "daily_search_limit_reached",
                    "worker_error", "too_many_attempts", "search_not_configured", "search_limit_reached"}

ExtraTask = Callable[[object, Settings, Fetcher], bool]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Services:
    """Factories, replaceable in tests."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def search(self):
        return get_search_provider(self.settings)

    def llm(self):
        return get_llm_provider(self.settings)

    def fetcher(self) -> Fetcher:
        return Fetcher(self.settings)


def _save_progress(client, run_id: str, stats: RunStats) -> None:
    client.table("discovery_runs").update({
        "searches_used": stats.searches_used, "sites_checked": stats.sites_checked,
        "companies_found": stats.companies_found, "companies_new": stats.companies_new,
        "llm_tokens": stats.llm_tokens, "llm_cost_usd": round(stats.llm_cost_usd, 6),
    }).eq("id", run_id).eq("status", "running").execute()


def process_next_run(client, settings: Settings, services: Services, on_saved: CompanySavedHook | None = None) -> bool:
    claimed = client.rpc("claim_discovery_run", {
        "p_stale_seconds": settings.discovery_stale_after_seconds,
        "p_max_attempts": settings.discovery_max_attempts,
    }).execute().data or []
    if not claimed:
        return False
    run = claimed[0]
    fetcher = services.fetcher()
    try:
        stats = run_discovery(client, settings, run, services.search(), fetcher, services.llm(), on_saved=on_saved,
                              progress=lambda s: _save_progress(client, run["id"], s))
    except SearchError as exc:
        client.table("discovery_runs").update({"status": "failed", "error_code": exc.code, "finished_at": _now()}) \
            .eq("id", run["id"]).eq("status", "running").execute()
        logger.warning("discovery_run_failed", extra={"code": exc.code})
        return True
    except Exception:
        logger.exception("discovery_run_crashed")
        client.table("discovery_runs").update({"status": "failed", "error_code": "worker_error", "finished_at": _now()}) \
            .eq("id", run["id"]).eq("status", "running").execute()
        return True
    finally:
        fetcher.close()
    failed = stats.searches_used == 0 and stats.limit_hit is not None
    client.table("discovery_runs").update({
        "status": "failed" if failed else "completed",
        "error_code": stats.limit_hit,
        "finished_at": _now(),
        "searches_used": stats.searches_used, "sites_checked": stats.sites_checked,
        "companies_found": stats.companies_found, "companies_new": stats.companies_new,
        "llm_tokens": stats.llm_tokens, "llm_cost_usd": round(stats.llm_cost_usd, 6),
    }).eq("id", run["id"]).eq("status", "running").execute()
    logger.info("discovery_run_finished", extra={"count": stats.companies_new})
    return True


def process_rechecks(client, settings: Settings, services: Services, on_saved: CompanySavedHook | None = None) -> bool:
    companies = client.rpc("claim_company_rechecks", {
        "p_limit": settings.company_recheck_batch,
        "p_stale_seconds": settings.discovery_stale_after_seconds,
    }).execute().data or []
    if not companies:
        return False
    fetcher = services.fetcher()
    llm = services.llm()
    try:
        for company in companies:
            try:
                recheck_company(client, settings, company, fetcher, llm, on_saved=on_saved)
            except Exception:
                logger.exception("company_recheck_failed")
    finally:
        fetcher.close()
    return True


class DiscoveryWorker:
    def __init__(self, settings: Settings, services: Services | None = None,
                 on_saved: CompanySavedHook | None = None, extra_tasks: list[ExtraTask] | None = None) -> None:
        self.settings = settings
        self.services = services or Services(settings)
        self.on_saved = on_saved
        self.extra_tasks = extra_tasks or []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="discovery-worker", daemon=True)
        self._thread.start()
        logger.info("discovery_worker_started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def poll_once(self) -> bool:
        client = get_service_client()
        worked = process_next_run(client, self.settings, self.services, self.on_saved)
        worked = process_rechecks(client, self.settings, self.services, self.on_saved) or worked
        for task in self.extra_tasks:
            fetcher = self.services.fetcher()
            try:
                worked = task(client, self.settings, fetcher) or worked
            finally:
                fetcher.close()
        return worked

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.poll_once()
            except Exception:
                logger.exception("discovery_worker_poll_failed")
                worked = False
            if not worked:
                self._stop.wait(self.settings.discovery_poll_seconds)
