"""Runs company discovery now (without waiting for the background worker)
and prints a summary. Uses the root .env: Supabase, TAVILY_API_KEY and the
LLM settings. Daily limits still apply.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.run_discovery --target 30
    .venv\\Scripts\\python.exe -m scripts.run_discovery --target 30 --areas Baner Wakad --sizes small medium

Prints no keys and no contact details - only counts and company names.
"""

import argparse
import sys
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.supabase_client import get_service_client
from app.discovery.queries import AREAS, SEARCH_INDUSTRIES, SIZES
from app.discovery.service import run_discovery
from app.llm.provider import get_llm_provider
from app.search.provider import SearchError, get_search_provider
from app.web.fetcher import Fetcher


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=30, help="stop after this many verified Pune companies")
    parser.add_argument("--areas", nargs="*", default=[], choices=AREAS)
    parser.add_argument("--industries", nargs="*", default=[], choices=SEARCH_INDUSTRIES)
    parser.add_argument("--sizes", nargs="*", default=[], choices=list(SIZES))
    parser.add_argument("--searches", type=int, default=None, help="max searches for this run")
    args = parser.parse_args()

    settings = get_settings()
    search = get_search_provider(settings)
    if search is None:
        print("TAVILY_API_KEY is not set in the root .env - discovery cannot search. Nothing was done.")
        return 2
    if args.searches:
        settings = settings.model_copy(update={"discovery_searches_per_run": args.searches,
                                               "discovery_max_sites_per_run": max(settings.discovery_max_sites_per_run,
                                                                                  args.searches * 6)})
    client = get_service_client()
    llm = get_llm_provider(settings)
    print(f"Search: {search.name}; AI: {settings.llm_model if llm else 'not configured'}; "
          f"target {args.target} companies; up to {settings.discovery_searches_per_run} searches")
    run = client.table("discovery_runs").insert({
        "user_id": None, "areas": args.areas, "industries": args.industries, "sizes": args.sizes,
        "status": "running", "attempts": 1, "started_at": datetime.now(timezone.utc).isoformat(),
    }).execute().data[0]

    fetcher = Fetcher(settings)

    def progress(stats):
        print(f"  searches {stats.searches_used}, sites read {stats.sites_checked}, "
              f"Pune companies {stats.companies_found} ({stats.companies_new} new)", flush=True)

    try:
        stats = run_discovery(client, settings, run, search, fetcher, llm, progress=progress,
                              target_companies=args.target)
    except SearchError as exc:
        client.table("discovery_runs").update({"status": "failed", "error_code": exc.code,
                                               "finished_at": datetime.now(timezone.utc).isoformat()}) \
            .eq("id", run["id"]).execute()
        print(f"Search failed: {exc.code}")
        return 1
    finally:
        fetcher.close()
    client.table("discovery_runs").update({
        "status": "completed", "error_code": stats.limit_hit, "finished_at": datetime.now(timezone.utc).isoformat(),
        "searches_used": stats.searches_used, "sites_checked": stats.sites_checked,
        "companies_found": stats.companies_found, "companies_new": stats.companies_new,
        "llm_tokens": stats.llm_tokens, "llm_cost_usd": round(stats.llm_cost_usd, 6),
    }).eq("id", run["id"]).execute()
    print(f"\nDone. Searches: {stats.searches_used} (Tavily credits), sites read: {stats.sites_checked}, "
          f"Pune companies: {stats.companies_found} ({stats.companies_new} new), fetches: {fetcher.requests_made}")
    print(f"AI tokens: {stats.llm_tokens}, AI cost: ${stats.llm_cost_usd:.4f} (0 if LLM_*_COST_PER_MTOK unset)")
    if stats.limit_hit:
        print(f"Stopped early: {stats.limit_hit}")
    if stats.errors:
        print(f"Errors: {sorted(set(stats.errors))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
