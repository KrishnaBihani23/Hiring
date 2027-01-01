"""Jobs: shared jobs collected from public job boards, plus jobs a user
pasted (private to that user). The service role bypasses RLS, so every query
here repeats the rule: shared (owner_user_id is null) OR owned by this user."""

import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.core.db import fetch_all, first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.jobs import synonyms
from app.jobs.classify import classify_experience, classify_location
from app.jobs.schemas import Job, JobCreate

router = APIRouter(prefix="/jobs", tags=["jobs"])

MAX_PASTED_JOBS = 200
_COLUMNS = ("id,source,title,description,location,locations,cities,is_remote,employment_type,experience_level,"
            "experience_evidence,department,salary,job_url,apply_url,posted_at,company_id,company_name,owner_user_id,"
            "location_confirmed,"
            "status,first_seen_at,last_checked_at,closed_at,created_at")


def _visible(query, user_id: str):
    return query.or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}")


def _saved_ids(client, user_id: str) -> set[str]:
    rows = fetch_all(lambda start, end:
        client.table("saved_jobs").select("job_id").eq("user_id", user_id).range(start, end))
    return {r["job_id"] for r in rows}


def _decorate(rows: list[dict], user_id: str, saved: set[str],
              matches: dict[str, dict] | None = None) -> list[dict]:
    for row in rows:
        row["is_saved"] = row["id"] in saved
        row["is_mine"] = row.get("owner_user_id") == user_id
        match = (matches or {}).get(row["id"])
        # The user's own score for this job, if matching has been run. It says
        # how well the posting lines up with their profile, not a chance of
        # being selected.
        row["match_score"] = match["score"] if match else None
        row["match_confidence"] = match["confidence"] if match else None
        row["not_interested"] = bool(match["not_interested"]) if match else False
    return rows


def _my_matches(client, user_id: str) -> dict[str, dict]:
    rows = fetch_all(lambda start, end:
        client.table("job_matches").select("job_id,score,confidence,not_interested")
        .eq("user_id", user_id).order("score", desc=True, nullsfirst=False).range(start, end))
    return {r["job_id"]: r for r in rows}


@router.get("", response_model=list[Job])
def list_jobs(
    q: str | None = Query(None, max_length=100),
    city: Literal["pune", "bengaluru", "remote_india"] | None = None,
    experience: Literal["fresher", "internship"] | None = None,
    source: Literal["greenhouse", "lever", "ashby", "schema_org", "user_pasted"] | None = None,
    company_id: UUID | None = None,
    saved: bool = False,
    location: Literal["confirmed", "company_only"] | None = Query(
        None, description="confirmed: the posting named its location. company_only: it did not."),
    sort: Literal["newest", "match"] = "newest",
    min_match_score: int = Query(0, ge=0, le=100),
    hide_not_interested: bool = False,
    status_filter: Literal["open", "closed", "all"] = Query("open", alias="status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    client = get_service_client()
    saved_ids = _saved_ids(client, user_id)
    # Sorting or filtering by match needs this user's own scores, so they are
    # read first and the job list is narrowed to the jobs they cover.
    matches: dict[str, dict] = {}
    needs_matches = sort == "match" or min_match_score > 0 or hide_not_interested
    if needs_matches:
        matches = _my_matches(client, user_id)
    query = _visible(client.table("jobs").select(_COLUMNS), user_id)
    if status_filter != "all":
        query = query.eq("status", status_filter)
    if q:
        cleaned = re.sub(r"[^\w\s#+/-]", " ", q).strip()
        terms = [t for t in cleaned.split() if t][:5] + synonyms.expand(cleaned)
        for term in terms[:10]:
            query = query.or_(f"title.ilike.*{term}*,company_name.ilike.*{term}*,department.ilike.*{term}*")
    if city:
        # Jobs whose posting named no location stay in their company's city
        # results; the card labels them so they are never read as confirmed.
        query = query.contains("cities", [city])
    if location:
        query = query.eq("location_confirmed", location == "confirmed")
    if experience:
        query = query.eq("experience_level", experience)
    if source:
        query = query.eq("source", source)
    if company_id:
        query = query.eq("company_id", str(company_id))
    # `saved`, `min_match_score`, `hide_not_interested` and `sort=="match"` all
    # depend on id sets that can hold more ids than fit in one request's URL
    # (PostgREST answers a long `.in_()` with "414 Request-URI Too Large"), so
    # none of them is applied as an `.in_()`/`.neq()` filter: every row this
    # user can see is paged in first, then filtered and sorted in Python.
    if saved and not saved_ids:
        return []
    if needs_matches or saved:
        rows = fetch_all(lambda start, end: query.range(start, end))
        if saved:
            rows = [r for r in rows if r["id"] in saved_ids]
        if min_match_score > 0 or sort == "match":
            rows = [r for r in rows if (matches.get(r["id"]) or {}).get("score", 0) >= min_match_score]
        if hide_not_interested:
            rows = [r for r in rows if not (matches.get(r["id"]) or {}).get("not_interested")]
        if sort == "match":
            rows.sort(key=lambda r: -((matches.get(r["id"]) or {}).get("score") or 0))
        else:
            rows.sort(key=lambda r: (r.get("posted_at") or "", r.get("first_seen_at") or ""), reverse=True)
        rows = rows[offset:offset + limit]
    else:
        rows = query.order("posted_at", desc=True, nullsfirst=False).order("first_seen_at", desc=True) \
            .range(offset, offset + limit - 1).execute().data or []
        matches = _my_matches(client, user_id)
    return _decorate(rows, user_id, saved_ids, matches)


@router.get("/counts")
def job_counts(user_id: str = Depends(get_current_user_id)) -> dict:
    """How many open jobs there are per city, split by whether the posting
    itself named a location.

    `company_only` jobs appear in that city's results but their location is
    unconfirmed, so they are counted apart from `confirmed` ones and never
    added into them.
    """
    client = get_service_client()

    def count(**filters) -> int:
        query = _visible(client.table("jobs").select("id", count="exact").eq("status", "open"), user_id)
        for city in filters.pop("cities", []):
            query = query.contains("cities", [city])
        for key, value in filters.items():
            query = query.eq(key, value)
        return query.execute().count or 0

    out: dict = {"open": count(), "cities": {}}
    for city in ("pune", "bengaluru", "remote_india"):
        out["cities"][city] = {
            "confirmed": count(cities=[city], location_confirmed=True),
            "company_only": count(cities=[city], location_confirmed=False),
        }
        for level in ("fresher", "internship"):
            out["cities"][city][level] = {
                "confirmed": count(cities=[city], location_confirmed=True, experience_level=level),
                "company_only": count(cities=[city], location_confirmed=False, experience_level=level),
            }
    return out


@router.get("/{job_id}", response_model=Job)
def get_job(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    row = first_or_none(_visible(client.table("jobs").select(_COLUMNS).eq("id", str(job_id)), user_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return _decorate([row], user_id, _saved_ids(client, user_id), _my_matches(client, user_id))[0]


@router.post("", response_model=Job, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate, user_id: str = Depends(get_current_user_id)) -> dict:
    """Saves a pasted job for this user only. The link is never fetched."""
    client = get_service_client()
    count = client.table("jobs").select("id", count="exact").eq("owner_user_id", user_id).execute().count or 0
    if count >= MAX_PASTED_JOBS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have saved the maximum number of pasted jobs.")
    placement = classify_location([payload.location or ""])
    level, evidence = classify_experience(payload.title, payload.description)
    row = {
        "source": "user_pasted",
        "owner_user_id": user_id,
        "title": payload.title,
        "company_name": payload.company_name,
        "location": payload.location,
        "locations": [payload.location] if payload.location else [],
        "cities": placement.cities,
        # The user typed the location (or left it out); nothing was inferred.
        "location_confirmed": bool(payload.location),
        "is_remote": placement.is_remote,
        "description": payload.description,
        "job_url": payload.job_url,
        "apply_url": payload.job_url,
        "experience_level": level,
        "experience_evidence": evidence,
        "status": "open",
    }
    created = client.table("jobs").insert(row).execute().data
    if not created:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save job")
    return _decorate(created, user_id, set())[0]


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    """Only jobs the user pasted can be deleted."""
    client = get_service_client()
    deleted = client.table("jobs").delete().eq("id", str(job_id)).eq("owner_user_id", user_id).execute().data
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{job_id}/save", status_code=status.HTTP_204_NO_CONTENT)
def save_job(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    if not first_or_none(_visible(client.table("jobs").select("id").eq("id", str(job_id)), user_id)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    client.table("saved_jobs").upsert({"user_id": user_id, "job_id": str(job_id)}, on_conflict="user_id,job_id",
                                      ignore_duplicates=True).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{job_id}/save", status_code=status.HTTP_204_NO_CONTENT)
def unsave_job(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    client.table("saved_jobs").delete().eq("user_id", user_id).eq("job_id", str(job_id)).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
