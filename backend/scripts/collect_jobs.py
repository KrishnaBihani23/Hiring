"""Collects jobs now (without waiting for the background worker) and prints
a summary. Uses the root .env. Boards come from discovered companies'
websites and - if TAVILY_API_KEY is set - from web search.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.collect_jobs                 # search for boards + refresh all boards
    .venv\\Scripts\\python.exe -m scripts.collect_jobs --no-search     # only refresh known boards

Prints counts and sample jobs (title, company, city, link) - no keys.
"""

import argparse
import sys
from collections import Counter

from app.core.config import get_settings
from app.core.db import fetch_all
from app.core.supabase_client import get_service_client
from app.jobs.collector import CollectStats, refresh_board, search_for_boards
from app.search.provider import get_search_provider
from app.web.fetcher import Fetcher


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-search", action="store_true", help="do not search the web for new boards")
    parser.add_argument("--searches", type=int, default=12, help="max web searches for boards")
    parser.add_argument("--samples", type=int, default=10)
    args = parser.parse_args()

    settings = get_settings()
    client = get_service_client()
    stats = CollectStats()
    search = None if args.no_search else get_search_provider(settings)
    if not args.no_search and search is None:
        print("TAVILY_API_KEY is not set: no web search for job boards; refreshing known boards only.")
    if search:
        search_for_boards(client, settings, search, stats, max_searches=args.searches)
        print(f"Web searches: {stats.searches_used}, new boards found: {stats.boards_found}")

    boards = client.table("job_boards").select("*").eq("status", "active").execute().data or []
    print(f"Active boards: {len(boards)} ({dict(Counter(b['ats_type'] for b in boards))})")
    fetcher = Fetcher(settings)
    failures: Counter = Counter()
    try:
        for board in boards:
            result = refresh_board(client, settings, fetcher, board)
            if result.ok:
                stats.boards_refreshed += 1
                stats.jobs_new += result.new
                stats.jobs_closed += result.closed
            else:
                stats.boards_failed += 1
                failures[result.error] += 1
    finally:
        fetcher.close()
    print(f"Boards refreshed: {stats.boards_refreshed}, failed: {stats.boards_failed} {dict(failures)}")
    print(f"Jobs new: {stats.jobs_new}, closed: {stats.jobs_closed}")

    jobs = fetch_all(lambda start, end:
        client.table("jobs").select("title,company_name,source,cities,experience_level,job_url,apply_url")
        .is_("owner_user_id", "null").eq("status", "open").range(start, end))
    by_city = Counter(c for j in jobs for c in j["cities"])
    print(f"\nOpen jobs: {len(jobs)}")
    print(f"By source: {dict(Counter(j['source'] for j in jobs))}")
    print(f"By city: {dict(by_city)}")
    print(f"Fresher: {sum(j['experience_level'] == 'fresher' for j in jobs)}, "
          f"internship: {sum(j['experience_level'] == 'internship' for j in jobs)}")
    for job in jobs[: args.samples]:
        print(f"  - {job['title']} | {job['company_name']} | {','.join(job['cities'])} | "
              f"{job['experience_level'] or '-'} | {job['apply_url'] or job['job_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
