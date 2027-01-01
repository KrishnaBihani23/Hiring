"""Job collection: find boards, refresh them daily, keep Pune / Bengaluru /
remote-India jobs in one common format.

Rules:
- A job is marked closed only after a SUCCESSFUL fetch of its board no
  longer contains it. A failed fetch changes no job; the board is retried
  later (1 h, 6 h, then daily) and only a board that is gone (404 several
  times in a row) or blocked by robots.txt / a login stops being fetched.
- Duplicates: one row per (source, posting id); the same job reached
  through another board (same company, title and cities) is skipped.
"""

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from postgrest.exceptions import APIError

from app.core.config import Settings
from app.core.budget import JOBS, claim_llm_budget
from app.core.db import fetch_all
from app.discovery.service import consume, query_key
from app.discovery.site_reader import SiteReport, find_ats_boards
from app.jobs import careers_text
from app.jobs.classify import classify_experience, classify_location
from app.jobs.sources import BoardError, RawJob, fetch_board, fetch_schema_org
from app.llm.provider import get_llm_provider
from app.profile_items.categories import normalize
from app.search.provider import SearchError, SearchProvider
from app.web.fetcher import Fetcher
from app.web.urls import same_site

logger = logging.getLogger("app.jobs")

REFRESH_HOURS = 24
RETRY_DELAYS_HOURS = [1, 6, 24]
NOT_FOUND_BEFORE_INVALID = 3
BOARD_SEARCH_COOLDOWN_DAYS = 7
BOARD_SEARCH_DOMAINS = {
    "greenhouse": ["boards.greenhouse.io", "job-boards.greenhouse.io"],
    "lever": ["jobs.lever.co"],
    "ashby": ["jobs.ashbyhq.com"],
}
BOARD_SEARCH_PLACES = ["Pune", "Bengaluru", "Bangalore", "remote India"]
BOARD_SEARCH_ROLES = ["software engineer", "intern", "graduate"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


@dataclass
class RefreshResult:
    ok: bool
    error: str | None = None
    fetched: int = 0
    kept: int = 0
    new: int = 0
    updated: int = 0
    closed: int = 0
    duplicates_skipped: int = 0


@dataclass
class CollectStats:
    boards_found: int = 0
    boards_refreshed: int = 0
    boards_failed: int = 0
    searches_used: int = 0
    jobs_new: int = 0
    jobs_closed: int = 0
    errors: list[str] = field(default_factory=list)


# --------------------------------------------------------- board registry
def register_board(client, ats_type: str, slug: str, *, company_id: str | None, found_via: str) -> dict | None:
    existing = client.table("job_boards").select("*").eq("ats_type", ats_type).eq("slug", slug).limit(1).execute().data
    if existing:
        board = existing[0]
        if company_id and not board.get("company_id"):
            board = client.table("job_boards").update({"company_id": company_id}).eq("id", board["id"]).execute().data[0]
        return board
    return client.table("job_boards").insert({"ats_type": ats_type, "slug": slug, "company_id": company_id,
                                              "found_via": found_via}).execute().data[0]


def register_boards_from_site(client, company: dict, report: SiteReport) -> None:
    """Hook for discovery: boards linked from a verified company's own site,
    or its own careers page (schema.org JobPosting only)."""
    if company.get("status") != "verified":
        return
    for ats_type, slug in report.ats_boards:
        register_board(client, ats_type, slug, company_id=company["id"], found_via="company_site")
    careers = report.careers_url
    if careers and same_site(careers, report.domain) and not report.ats_boards:
        register_board(client, "schema_org", careers, company_id=company["id"], found_via="company_site")


def search_for_boards(client, settings: Settings, search: SearchProvider, stats: CollectStats,
                      max_searches: int = 12) -> None:
    """Finds public job boards with jobs in Pune / Bengaluru / remote India
    through web search (no list needed). Results are used in memory only."""
    queries = [(ats, f"{role} {place}") for ats in BOARD_SEARCH_DOMAINS for place in BOARD_SEARCH_PLACES
               for role in BOARD_SEARCH_ROLES]
    since = _iso(_now() - timedelta(days=BOARD_SEARCH_COOLDOWN_DAYS))
    for ats, phrase in queries:
        if stats.searches_used >= max_searches:
            return
        key = query_key(settings, f"board:{ats}:{phrase}")
        if client.table("discovery_queries").select("query").eq("query", key).gte("last_run_at", since).execute().data:
            continue
        if not consume(client, settings, "search_credits", 1, settings.discovery_daily_search_limit):
            stats.errors.append("daily_search_limit_reached")
            return
        stats.searches_used += 1
        try:
            results = search.search(f"{phrase} jobs", max_results=settings.search_results_per_query,
                                    include_domains=BOARD_SEARCH_DOMAINS[ats])
        except SearchError as exc:
            stats.errors.append(exc.code)
            if exc.code in ("search_auth_failed", "search_limit_reached"):
                return
            continue
        found = 0
        for result in results:
            for board_ats, slug in find_ats_boards(result.url):
                if board_ats == ats:
                    before = client.table("job_boards").select("id").eq("ats_type", ats).eq("slug", slug).execute().data
                    register_board(client, ats, slug, company_id=None, found_via="web_search")
                    if not before:
                        found += 1
        stats.boards_found += found
        client.table("discovery_queries").upsert({"query": key, "last_run_at": _iso(_now()), "results": len(results),
                                                  "new_sites": found}, on_conflict="query").execute()


# ---------------------------------------------------------------- refresh
def dedupe_key(company: str, title: str, cities: list[str]) -> str:
    raw = f"{normalize(company)}|{normalize(title)}|{','.join(sorted(cities))}"
    return hashlib.sha1(raw.encode()).hexdigest()


def _company_for(client, board: dict) -> dict | None:
    if not board.get("company_id"):
        return None
    rows = client.table("companies").select("id,name,status,city,company_type") \
        .eq("id", board["company_id"]).limit(1).execute().data
    return rows[0] if rows else None


def _job_row(raw: RawJob, board: dict, company: dict | None, company_name: str, now: datetime) -> dict | None:
    placement = classify_location(raw.locations, remote_flag=raw.remote_flag, country=raw.country,
                                  company_in_india=bool(company and company.get("status") == "verified"))
    cities = placement.cities
    # True only when the posting itself named a location.
    location_confirmed = bool(cities)
    if not cities and board["ats_type"] == "schema_org" and company \
            and company.get("status") == "verified" and (company.get("city") or "").lower() == "pune":
        # The page did not repeat the city. The company's Pune office is
        # confirmed from its own website, so the role is shown under Pune, but
        # it is NOT a confirmed job location: the posting said nothing, so the
        # row is flagged, labelled and counted apart from confirmed Pune jobs.
        cities = ["pune"]
    if not cities:
        return None  # not in Pune / Bengaluru / remote open to India
    level, evidence = classify_experience(raw.title, raw.description, raw.employment_type)
    return {
        "source": board["ats_type"],
        "external_id": raw.external_id[:500],
        "title": raw.title[:300],
        "description": raw.description[:30000] or None,
        "location": ", ".join(raw.locations)[:500] or None,
        "locations": raw.locations[:20],
        "cities": cities,
        "location_confirmed": location_confirmed,
        "is_remote": placement.is_remote,
        "employment_type": (raw.employment_type or "")[:100] or None,
        "experience_level": level,
        "experience_evidence": evidence,
        "department": (raw.department or "")[:200] or None,
        "job_url": raw.job_url,
        "apply_url": raw.apply_url,
        "posted_at": raw.posted_at,
        "company_id": company["id"] if company else None,
        "company_name": company_name[:200],
        "board_id": board["id"],
        "status": "open",
        "closed_at": None,
        "last_seen_at": _iso(now),
        "last_checked_at": _iso(now),
        "updated_at": _iso(now),
        "source_url": raw.source_url,
        "dedupe_key": dedupe_key(company_name, raw.title, cities),
    }


def _fail_board(client, board: dict, error: BoardError, now: datetime) -> None:
    # The streak counts the SAME error in a row: a board is dropped as gone
    # only after repeated "not found", never because of mixed outages.
    same = board.get("last_error") == error.code
    failures = (int(board.get("consecutive_failures") or 0) + 1) if same else 1
    update = {"last_attempt_at": _iso(now), "fetching_started_at": None, "consecutive_failures": failures,
              "last_error": error.code}
    if error.code in ("robots_disallowed", "captcha_or_login"):
        update["status"] = "blocked"  # the careers link is still shown on the company
    elif error.permanent and failures >= NOT_FOUND_BEFORE_INVALID:
        update["status"] = "invalid"
    delay = RETRY_DELAYS_HOURS[min(failures - 1, len(RETRY_DELAYS_HOURS) - 1)]
    update["next_fetch_at"] = _iso(now + timedelta(hours=delay))
    client.table("job_boards").update(update).eq("id", board["id"]).execute()
    # Jobs keep their status: a failed fetch proves nothing. Only the time
    # of the last attempt is recorded on the board.


def _llm_fallback(client, settings: Settings):
    """Reads roles with the model, but only inside the jobs AI budget. Returns
    None when no model is configured, so code-only extraction still runs."""
    provider = get_llm_provider(settings)
    if provider is None:
        return None

    def run(page, source_url: str) -> list[dict]:
        estimate = min(len(page.text), settings.company_llm_max_input_chars) // 4 + 300
        if claim_llm_budget(client, settings, JOBS, estimate, settings.company_llm_max_output_tokens):
            logger.info("careers_llm_skipped_budget")
            return []
        return careers_text.extract_with_llm(
            page, source_url, provider,
            max_input_chars=settings.company_llm_max_input_chars,
            max_output_tokens=settings.company_llm_max_output_tokens)

    return run


def refresh_board(client, settings: Settings, fetcher: Fetcher, board: dict) -> RefreshResult:
    now = _now()
    company = _company_for(client, board)
    # A training institute's careers page lists courses, not vacancies, so its
    # page text is never read as jobs. Structured JobPosting data still is.
    allow_text = (company or {}).get("company_type") != "training_institute"
    try:
        if board["ats_type"] == "schema_org":
            result = fetch_schema_org(fetcher, board["slug"], allow_text=allow_text,
                                      llm_fallback=_llm_fallback(client, settings) if allow_text else None)
        else:
            result = fetch_board(fetcher, board["ats_type"], board["slug"])
    except BoardError as exc:
        _fail_board(client, board, exc, now)
        logger.info("job_board_fetch_failed", extra={"code": exc.code})
        return RefreshResult(ok=False, error=exc.code)

    company_name = (company or {}).get("name") or result.board_name or board.get("board_name") or \
        board["slug"].replace("-", " ").replace("_", " ").title()
    out = RefreshResult(ok=True, fetched=len(result.jobs))

    existing_rows = fetch_all(lambda start, end:
        client.table("jobs").select("id,external_id,status").eq("board_id", board["id"])
        .is_("owner_user_id", "null").range(start, end))
    existing = {row["external_id"]: row for row in existing_rows}
    kept_ids: set[str] = set()
    seen_keys: set[str] = set()
    for raw in result.jobs:
        row = _job_row(raw, board, company, company_name, now)
        if row is None or row["external_id"] in kept_ids:
            continue
        kept_ids.add(row["external_id"])
        if row["external_id"] in existing:
            client.table("jobs").update(row).eq("id", existing[row["external_id"]]["id"]).execute()
            out.updated += 1
            continue
        # Same company + title + cities already open from another board, or
        # twice on this board: one listing is enough.
        if row["dedupe_key"] in seen_keys or client.table("jobs").select("id").eq("dedupe_key", row["dedupe_key"]) \
                .eq("status", "open").is_("owner_user_id", "null").neq("board_id", board["id"]).limit(1).execute().data:
            out.duplicates_skipped += 1
            kept_ids.discard(row["external_id"])
            continue
        seen_keys.add(row["dedupe_key"])
        row["first_seen_at"] = _iso(now)
        try:
            client.table("jobs").insert(row).execute()
            out.new += 1
        except APIError as exc:
            if exc.code != "23505":
                raise
            # The posting exists under an older board row: take it over.
            del row["first_seen_at"]
            client.table("jobs").update(row).eq("source", row["source"]).eq("external_id", row["external_id"]) \
                .is_("owner_user_id", "null").execute()
            out.updated += 1
    out.kept = len(kept_ids)

    # Successful fetch: open jobs of this board that are no longer listed close.
    to_close = [row["id"] for ext, row in existing.items() if row["status"] == "open" and ext not in kept_ids]
    for start in range(0, len(to_close), 100):
        client.table("jobs").update({"status": "closed", "closed_at": _iso(now), "last_checked_at": _iso(now),
                                     "updated_at": _iso(now)}).in_("id", to_close[start:start + 100]).execute()
    out.closed = len(to_close)
    # Jobs still open on this board were checked now.
    client.table("jobs").update({"last_checked_at": _iso(now)}).eq("board_id", board["id"]).eq("status", "open").execute()
    client.table("job_boards").update({
        "last_success_at": _iso(now), "last_attempt_at": _iso(now), "fetching_started_at": None,
        "consecutive_failures": 0, "last_error": None, "jobs_open": out.kept,
        "board_name": result.board_name or board.get("board_name"),
        "next_fetch_at": _iso(now + timedelta(hours=REFRESH_HOURS)),
    }).eq("id", board["id"]).execute()
    return out


def refresh_due_boards(client, settings: Settings, fetcher: Fetcher, limit: int = 5) -> bool:
    """Worker task: refresh boards whose daily refresh is due."""
    boards = client.rpc("claim_due_job_boards", {"p_limit": limit, "p_stale_seconds": 1800}).execute().data or []
    for board in boards:
        try:
            refresh_board(client, settings, fetcher, board)
        except Exception:
            logger.exception("job_board_refresh_crashed")
            client.table("job_boards").update({"fetching_started_at": None,
                                               "next_fetch_at": _iso(_now() + timedelta(hours=1))}) \
                .eq("id", board["id"]).execute()
    return bool(boards)
