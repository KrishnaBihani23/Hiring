"""Company discovery: search -> candidate official websites -> read each
site -> save verified Pune companies with their published contacts.

Limits (daily, all users together, in service_usage): web searches, LLM
tokens and - if LLM prices are set - LLM cost. Per-user run limits are
enforced in the router. Nothing from the search provider is stored except
the website address and the query that was run.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.core.budget import DISCOVERY, claim_llm_budget, consume, llm_cost
from app.core.config import Settings
from app.discovery.ai_profile import CompanyProfile, classify_company
from app.discovery.queries import CITY, build_queries
from app.discovery.site_reader import SiteReport, read_site
from app.llm.provider import LLMError, LLMProvider
from app.profile_items.categories import normalize
from app.search.provider import SearchError, SearchProvider
from app.web.fetcher import Fetcher
from app.web.urls import BLOCKED_DOMAINS, host_of, is_blocked_domain, registrable_domain

logger = logging.getLogger("app.discovery")

RECHECK_FAILURES_BEFORE_HIDING = 3
# Sent to the search API so portals and directories are not returned at all
# (the code filters them again anyway). Tavily accepts up to 150.
SEARCH_EXCLUDE = sorted(d for d in BLOCKED_DOMAINS if d.count(".") == 1)[:150]

CompanySavedHook = Callable[[object, dict, SiteReport], None]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# ------------------------------------------------------------------- limits
def query_key(settings: Settings, query: str) -> str:
    """The key a search is recorded under. The namespace is empty in normal
    use and set in tests, so test runs keep their own search history."""
    return f"{settings.usage_namespace}{query}"


# Counters and the AI budget live in core/budget.py: discovery spends only
# its own background budget, never the user's.


@dataclass
class RunStats:
    searches_used: int = 0
    sites_checked: int = 0
    companies_found: int = 0
    companies_new: int = 0
    llm_tokens: int = 0
    llm_cost_usd: float = 0.0
    limit_hit: str | None = None
    errors: list[str] = field(default_factory=list)


def _ai_profile(client, settings: Settings, llm: LLMProvider | None, report: SiteReport,
                stats: RunStats) -> CompanyProfile | None:
    if llm is None or not report.text_for_ai.strip():
        return None
    text = report.text_for_ai[: settings.company_llm_max_input_chars]
    estimate = len(text) // 4 + 700
    refused = claim_llm_budget(client, settings, DISCOVERY, estimate, settings.company_llm_max_output_tokens)
    if refused:
        stats.limit_hit = stats.limit_hit or refused
        return None
    try:
        profile = classify_company(llm, text, max_input_chars=settings.company_llm_max_input_chars,
                                   max_output_tokens=settings.company_llm_max_output_tokens)
    except LLMError as exc:
        stats.errors.append(exc.code)
        return None
    if profile.llm:
        stats.llm_tokens += profile.llm.input_tokens + profile.llm.output_tokens
        stats.llm_cost_usd += llm_cost(settings, profile.llm.input_tokens, profile.llm.output_tokens)
    return profile


def _evidence_page(report: SiteReport, evidence: str) -> str | None:
    target = normalize(evidence)
    for url, page in report.pages.items():
        if target in normalize(page.text):
            return url
    return None


# ------------------------------------------------------------ save company
def save_company(client, settings: Settings, domain: str, report: SiteReport, profile: CompanyProfile | None,
                 existing: dict | None) -> dict:
    now = _now()
    base = {
        "domain": domain,
        "last_checked_at": _iso(now),
        "checking_started_at": None,
        "updated_at": _iso(now),
    }
    if not report.pages_read:
        # Could not read the site at all.
        if existing and existing.get("status") == "verified":
            attempts = int(existing.get("check_attempts") or 0) + 1
            hide = attempts >= RECHECK_FAILURES_BEFORE_HIDING
            data = {**base, "check_attempts": attempts, "status": "failed" if hide else "verified",
                    "status_reason": report.error_code or "site_unreachable",
                    "next_check_at": _iso(now + timedelta(days=1 if not hide else settings.company_recheck_days))}
        else:
            data = {**base, "name": (existing or {}).get("name") or domain, "status": "failed",
                    "status_reason": report.error_code or "site_unreachable", "check_attempts": 0,
                    "next_check_at": _iso(now + timedelta(days=settings.company_recheck_days))}
        return _upsert_company(client, data, existing)

    verified = report.pune_confirmed
    size_range, size_evidence, size_source = report.size_range, report.size_evidence, report.size_source_url
    if not size_range and profile and profile.size_range and profile.size_evidence:
        size_range, size_evidence = profile.size_range, profile.size_evidence
        size_source = _evidence_page(report, profile.size_evidence)
        if not size_source:
            size_range = size_evidence = None
    first_board = report.ats_boards[0] if report.ats_boards else (None, None)
    data = {
        **base,
        "name": report.name[:120] or domain,
        "website": report.website,
        "source_url": report.website,
        "city": CITY,
        "area": report.area,
        "status": "verified" if verified else "rejected",
        "status_reason": None if verified else (report.not_a_company_reason or "pune_not_confirmed"),
        "pune_evidence_url": report.pune_evidence_url,
        "pune_evidence_text": report.pune_evidence_text,
        "company_type": report.company_type,
        "company_type_evidence": report.company_type_evidence,
        "company_type_source_url": report.company_type_source_url,
        "careers_url": report.careers_url,
        "contact_form_url": report.contact_form_url,
        "ats_type": first_board[0],
        "ats_slug": first_board[1],
        "check_attempts": 0,
        "next_check_at": _iso(now + timedelta(days=settings.company_recheck_days)),
        "size_range": size_range,
        "size_verified": bool(size_range),
        "size_evidence": size_evidence,
        "size_source_url": size_source if size_range else None,
    }
    if verified:
        data["last_verified_at"] = _iso(now)
    if profile is not None:
        data["industry"] = profile.industry
        data["industry_source"] = "ai" if profile.industry else None
        data["description"] = profile.description
    row = _upsert_company(client, data, existing)
    _replace_contacts(client, row["id"], report if verified else None, now)
    return row


def _upsert_company(client, data: dict, existing: dict | None) -> dict:
    if existing:
        # Partial update of a known company (an upsert would need every column).
        result = client.table("companies").update(data).eq("id", existing["id"]).execute()
    else:
        result = client.table("companies").upsert(data, on_conflict="domain").execute()
    return result.data[0]


def _replace_contacts(client, company_id: str, report: SiteReport | None, now: datetime) -> None:
    """Contacts always mirror what the site publishes today."""
    client.table("company_contacts").delete().eq("company_id", company_id).execute()
    if report is None:
        return
    rows = []
    for email in report.emails[:10]:
        rows.append({"company_id": company_id, "contact_type": "email", "value": email.value,
                     "purpose": email.purpose, "contact_name": email.contact_name if email.purpose == "hiring" else None,
                     "source_url": email.source_url, "last_verified_at": _iso(now)})
    for phone in report.phones:
        rows.append({"company_id": company_id, "contact_type": "phone", "value": phone.value, "purpose": "general",
                     "source_url": phone.source_url, "last_verified_at": _iso(now)})
    if report.contact_form_url:
        rows.append({"company_id": company_id, "contact_type": "contact_form", "value": report.contact_form_url,
                     "purpose": "general", "source_url": report.contact_form_url, "last_verified_at": _iso(now)})
    if rows:
        client.table("company_contacts").insert(rows).execute()


def check_company(client, settings: Settings, domain: str, fetcher: Fetcher, llm: LLMProvider | None,
                  stats: RunStats, existing: dict | None = None,
                  on_saved: CompanySavedHook | None = None) -> dict:
    report = read_site(domain, fetcher, settings.crawler_max_pages_per_site)
    stats.sites_checked += 1
    profile = _ai_profile(client, settings, llm, report, stats) if report.pune_confirmed else None
    if existing and profile is None and report.pune_confirmed:
        # Keep the earlier AI answer when the AI is unavailable now.
        profile = CompanyProfile(industry=existing.get("industry"), description=existing.get("description"))
    row = save_company(client, settings, domain, report, profile, existing)
    if on_saved:
        on_saved(client, row, report)
    return row


# --------------------------------------------------------------- discovery
def candidate_domains(results) -> list[str]:
    domains: list[str] = []
    for result in results:
        host = host_of(result.url)
        if not host or is_blocked_domain(host):
            continue
        domain = registrable_domain(host)
        if domain and "." in domain and domain not in domains:
            domains.append(domain)
    return domains


def _fresh_queries(client, settings: Settings, queries: list[str]) -> list[str]:
    """Drops queries already run inside the cooldown. Keys carry the usage
    namespace, so a test run never sees (or sets) the real search history."""
    since = _iso(_now() - timedelta(days=settings.discovery_query_cooldown_days))
    keys = {query_key(settings, q): q for q in queries}
    recent: set[str] = set()
    key_list = list(keys)
    for start in range(0, len(key_list), 50):
        chunk = key_list[start:start + 50]
        rows = client.table("discovery_queries").select("query").in_("query", chunk).gte("last_run_at", since).execute()
        recent.update(keys[r["query"]] for r in rows.data or [] if r["query"] in keys)
    return [q for q in queries if q not in recent]


def run_discovery(client, settings: Settings, run: dict, search: SearchProvider | None, fetcher: Fetcher,
                  llm: LLMProvider | None, on_saved: CompanySavedHook | None = None,
                  progress: Callable[[RunStats], None] | None = None,
                  target_companies: int | None = None) -> RunStats:
    stats = RunStats()
    if search is None:
        raise SearchError("search_not_configured")
    queries = _fresh_queries(client, settings, build_queries(run.get("areas") or [], run.get("industries") or [],
                                                              run.get("sizes") or []))
    seen: set[str] = set()
    for query in queries[: settings.discovery_searches_per_run]:
        if stats.sites_checked >= settings.discovery_max_sites_per_run:
            break
        if target_companies and stats.companies_found >= target_companies:
            break
        if not consume(client, settings, "search_credits", 1, settings.discovery_daily_search_limit):
            stats.limit_hit = "daily_search_limit_reached"
            break
        stats.searches_used += 1
        try:
            results = search.search(query, max_results=settings.search_results_per_query, exclude_domains=SEARCH_EXCLUDE)
        except SearchError as exc:
            if exc.code in ("search_auth_failed", "search_limit_reached", "search_not_configured"):
                raise
            stats.errors.append(exc.code)
            continue
        domains = [d for d in candidate_domains(results) if d not in seen]
        seen.update(domains)
        new_sites = 0
        for domain in domains:
            if stats.sites_checked >= settings.discovery_max_sites_per_run:
                break
            if target_companies and stats.companies_found >= target_companies:
                break
            existing = (client.table("companies").select("*").eq("domain", domain).limit(1).execute().data or [None])[0]
            if existing and existing.get("last_checked_at"):
                checked = datetime.fromisoformat(existing["last_checked_at"].replace("Z", "+00:00"))
                if _now() - checked < timedelta(days=settings.company_recheck_days):
                    if existing.get("status") == "verified":
                        stats.companies_found += 1
                    continue
            new_sites += 1
            try:
                row = check_company(client, settings, domain, fetcher, llm, stats, existing, on_saved)
            except Exception:  # one bad site must not stop the run
                logger.exception("discovery_site_failed")
                stats.errors.append("site_failed")
                continue
            if row.get("status") == "verified":
                stats.companies_found += 1
                if not existing or existing.get("status") != "verified":
                    stats.companies_new += 1
            if progress:
                progress(stats)
        client.table("discovery_queries").upsert(
            {"query": query_key(settings, query), "last_run_at": _iso(_now()), "results": len(results),
             "new_sites": new_sites},
            on_conflict="query").execute()
        if progress:
            progress(stats)
    return stats


# ----------------------------------------------------------------- recheck
def recheck_company(client, settings: Settings, company: dict, fetcher: Fetcher, llm: LLMProvider | None,
                    on_saved: CompanySavedHook | None = None) -> dict:
    stats = RunStats()
    return check_company(client, settings, company["domain"], fetcher, llm, stats, existing=company, on_saved=on_saved)

# --------------------------------------------------- queueing a run
class RunRefused(RuntimeError):
    """A run cannot be queued. `code` says why, and the message is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def queue_run(client, settings: Settings, *, user_id: str, areas: list[str],
              industries: list[str], sizes: list[str]) -> dict:
    """Puts one discovery run on the queue for this user.

    The limits live here, not in the router, so the Companies page and the chat
    assistant queue a run the same way and under the same rules.
    """
    from app.discovery.queries import AREAS, CITY, SEARCH_INDUSTRIES, SIZES

    if not settings.search_configured:
        raise RunRefused("search_not_configured",
                         "Company search is not set up, so nothing was started.")
    unknown = ([a for a in areas if a not in AREAS]
               + [i for i in industries if i not in SEARCH_INDUSTRIES]
               + [s for s in sizes if s not in SIZES])
    if unknown:
        raise RunRefused("unknown_filter", f"Not a known area or industry: {', '.join(unknown[:3])}.")

    active = client.table("discovery_runs").select("id", count="exact").eq("user_id", user_id) \
        .in_("status", ["queued", "running"]).execute()
    if active.count:
        raise RunRefused("already_running", "A search you started is still running.")
    # The same day boundary the rest of the app counts by: UTC midnight, which
    # is what service_usage and the other daily limits use.
    start_of_day = _now().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    today = client.table("discovery_runs").select("id", count="exact").eq("user_id", user_id) \
        .gte("created_at", start_of_day).execute()
    if (today.count or 0) >= settings.discovery_user_runs_per_day:
        raise RunRefused("daily_limit",
                         f"You can start {settings.discovery_user_runs_per_day} company searches a "
                         "day. Try again tomorrow.")
    return client.table("discovery_runs").insert({
        "user_id": user_id, "city": CITY, "areas": areas, "industries": industries, "sizes": sizes,
    }).execute().data[0]
