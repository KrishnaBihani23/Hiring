"""Matching: score the open jobs against the signed-in user's own profile.

Everything here is private to one user. The service role bypasses RLS, so
every query repeats `user_id = <the token's user>`.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.core.config import get_settings
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.llm.provider import get_llm_provider
from app.matching.embeddings import EmbeddingUnavailable
from app.matching.engine import weights_from
from app.matching.schemas import JobMatch, MatchedJob, MatchRunSummary
from app.matching.service import (
    ProfileNeedsReview,
    RunLimitReached,
    claim_run,
    embedding_model_id,
    run_for_user,
)

router = APIRouter(prefix="/matching", tags=["matching"])

_JOB_COLUMNS = ("id,title,company_id,company_name,cities,location,location_confirmed,is_remote,"
                "experience_level,experience_evidence,employment_type,department,job_url,apply_url,"
                "posted_at,source,status,last_checked_at")


@router.post("/run", response_model=MatchRunSummary)
def run_matching(user_id: str = Depends(get_current_user_id)) -> dict:
    """Scores the open jobs against this user's confirmed profile."""
    settings = get_settings()
    client = get_service_client()
    try:
        claim_run(client, settings, user_id)
    except RunLimitReached:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have run matching the maximum number of times today. Try again tomorrow.")
    try:
        stats = run_for_user(client, settings, user_id, provider=get_llm_provider(settings))
    except ProfileNeedsReview as needs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"Please review and confirm your profile first: {needs.waiting} "
                    "item(s) are waiting. Matching only uses details you have confirmed."))
    except EmbeddingUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"The matching model is not ready on the server: {exc}")
    _, info = embedding_model_id(client)
    return {**stats.__dict__, "embedding_model": info.label, "weights": weights_from(settings)}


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
    include_not_interested: bool = False,
    sort: Literal["match", "recent"] = "match",
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=5000),
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """This user's matches with each job attached.

    Jobs marked "not interested" are left out unless asked for, and jobs whose
    location came from the company record only can be listed on their own with
    `location_match=company_only`.
    """
    client = get_service_client()
    query = client.table("job_matches").select("*").eq("user_id", user_id).gte("score", min_score)
    if not include_not_interested:
        query = query.eq("not_interested", False)
    if confidence:
        query = query.eq("confidence", confidence)
    if location_match:
        query = query.eq("location_match", location_match)
    if sort == "match":
        query = query.order("score", desc=True, nullsfirst=False)
    else:
        query = query.order("computed_at", desc=True)
    matches = query.range(offset, offset + limit - 1).execute().data or []
    if not matches:
        return []

    jobs = client.table("jobs").select(_JOB_COLUMNS).in_("id", [m["job_id"] for m in matches]) \
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").execute().data or []
    by_id = {j["id"]: j for j in jobs}
    for match in matches:
        match["job"] = by_id.get(match["job_id"])
    # A match whose job this user may not see is never returned.
    return [m for m in matches if m["job"]]


@router.post("/not-interested/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def mark_not_interested(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    updated = client.table("job_matches").update({"not_interested": True}) \
        .eq("user_id", user_id).eq("job_id", str(job_id)).execute().data
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No match for that job")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/not-interested/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def unmark_not_interested(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    client.table("job_matches").update({"not_interested": False}) \
        .eq("user_id", user_id).eq("job_id", str(job_id)).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
