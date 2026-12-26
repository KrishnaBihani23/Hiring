"""Matching: score the open jobs against the signed-in user's own profile.

Everything here is private to one user. The service role bypasses RLS, so
every query repeats `user_id = <the token's user>`.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.config import get_settings
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.matching.schemas import JobMatch, MatchedJob, MatchRunSummary
from app.matching.service import RunLimitReached, claim_run, run_for_user

router = APIRouter(prefix="/matching", tags=["matching"])

_JOB_COLUMNS = ("id,title,company_id,company_name,cities,location,location_confirmed,is_remote,"
                "experience_level,experience_evidence,employment_type,department,job_url,apply_url,"
                "posted_at,source,status")


@router.post("/run", response_model=MatchRunSummary)
def run_matching(user_id: str = Depends(get_current_user_id)) -> dict:
    """Scores the open jobs against this user's profile and preferences."""
    settings = get_settings()
    client = get_service_client()
    try:
        claim_run(client, settings, user_id)
    except RunLimitReached:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have run matching the maximum number of times today. Try again tomorrow.",
        )
    return run_for_user(client, settings, user_id)


@router.get("/job-matches", response_model=list[JobMatch])
def list_my_job_matches(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    return client.table("job_matches").select("*").eq("user_id", user_id) \
        .order("score", desc=True, nullsfirst=False).limit(500).execute().data or []


@router.get("/matches", response_model=list[MatchedJob])
def list_matches_with_jobs(
    min_score: int = Query(0, ge=0, le=100),
    confidence: Literal["high", "medium", "low"] | None = None,
    location_match: Literal["confirmed", "company_only", "none", "unknown"] | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=5000),
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """This user's matches, newest run first, with each job attached.

    `location_match=company_only` picks out the jobs placed in a city from the
    company record alone: they are shown, but their location is not confirmed.
    """
    client = get_service_client()
    query = client.table("job_matches").select("*").eq("user_id", user_id).gte("score", min_score)
    if confidence:
        query = query.eq("confidence", confidence)
    if location_match:
        query = query.eq("location_match", location_match)
    matches = query.order("score", desc=True, nullsfirst=False) \
        .range(offset, offset + limit - 1).execute().data or []
    if not matches:
        return []

    job_ids = [m["job_id"] for m in matches]
    jobs = client.table("jobs").select(_JOB_COLUMNS).in_("id", job_ids) \
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").execute().data or []
    by_id = {j["id"]: j for j in jobs}
    for match in matches:
        match["job"] = by_id.get(match["job_id"])
    # A match whose job this user may not see is never returned.
    return [m for m in matches if m["job"]]
