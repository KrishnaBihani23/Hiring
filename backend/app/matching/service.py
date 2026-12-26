"""Run matching for one user and save the result.

The service role bypasses RLS, so every query here filters by the signed-in
user's id as well. No model is called: see matching/engine.py.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.budget import consume
from app.core.config import Settings
from app.matching.engine import MatchResult, match_job

JOB_COLUMNS = ("id,title,description,department,cities,location,location_confirmed,is_remote,"
               "employment_type,experience_level,experience_evidence,company_name,status,owner_user_id,first_seen_at")


class RunLimitReached(RuntimeError):
    """The user has asked for too many runs today."""


def _profile(client, user_id: str) -> tuple[list[dict], dict]:
    items = client.table("profile_items").select("id,category,data") \
        .eq("user_id", user_id).limit(1000).execute().data or []
    rows = client.table("job_preferences").select("*").eq("user_id", user_id).limit(1).execute().data or []
    return items, (rows[0] if rows else {})


def _open_jobs(client, user_id: str, limit: int) -> list[dict]:
    return client.table("jobs").select(JOB_COLUMNS).eq("status", "open") \
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}") \
        .order("first_seen_at", desc=True).limit(limit).execute().data or []


def claim_run(client, settings: Settings, user_id: str) -> None:
    """One person's runs per day, counted on their own key."""
    if not consume(client, settings, f"match_runs:{user_id}", 1, settings.matching_runs_per_user_per_day):
        raise RunLimitReached("daily_match_run_limit_reached")


def run_for_user(client, settings: Settings, user_id: str) -> dict:
    """Scores every open job the user can see and saves the results.

    Returns a summary, counting partial location matches apart from confirmed
    ones so the two are never added together.
    """
    items, preferences = _profile(client, user_id)
    jobs = _open_jobs(client, user_id, settings.matching_max_jobs_per_run)
    now = datetime.now(timezone.utc).isoformat()

    rows: list[dict] = []
    results: list[MatchResult] = []
    for job in jobs:
        result = match_job(job, items, preferences)
        results.append(result)
        rows.append({"user_id": user_id, "job_id": job["id"], "computed_at": now, **result.as_row()})

    if rows:
        for start in range(0, len(rows), 200):
            client.table("job_matches").upsert(rows[start:start + 200],
                                               on_conflict="user_id,job_id").execute()

    return {
        "jobs_scored": len(rows),
        "has_profile": bool(items),
        "has_preferences": bool(preferences),
        "confidence": {level: sum(1 for r in results if r.confidence == level)
                       for level in ("high", "medium", "low")},
        "location_match": {kind: sum(1 for r in results if r.location_match == kind)
                           for kind in ("confirmed", "company_only", "none", "unknown")},
        "computed_at": now,
    }
