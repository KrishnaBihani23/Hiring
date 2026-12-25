"""Discovery runs: a user can ask for more companies (by area, industry and
size) when a search shows few results, within a per-user daily limit."""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, computed_field

from app.core.config import get_settings
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.discovery.queries import AREAS, CITY, INDUSTRIES, SEARCH_INDUSTRIES, SIZE_GROUPS, SIZES
from app.discovery.worker import RETRYABLE_ERRORS

router = APIRouter(prefix="/discovery", tags=["discovery"])

RUN_MESSAGES = {
    "search_not_configured": "Company search is not set up yet (no search API key).",
    "search_auth_failed": "The search service rejected our key.",
    "search_limit_reached": "The search service's plan limit is used up.",
    "search_unavailable": "The search service did not answer. Try again later.",
    "search_invalid_response": "The search service sent an unexpected answer. Try again later.",
    "daily_search_limit_reached": "Today's search limit is used up. Try again tomorrow.",
    "daily_llm_limit_reached": "Today's AI limit was reached; some companies have no industry or description yet.",
    "daily_llm_cost_limit_reached": "Today's AI cost limit was reached; some companies have no industry or description yet.",
    "too_many_attempts": "This search stopped several times and was given up.",
    "worker_error": "Something went wrong while searching.",
}


class DiscoveryRequest(BaseModel):
    areas: list[str] = Field(default_factory=list, max_length=10)
    industries: list[str] = Field(default_factory=list, max_length=10)
    sizes: list[Literal["startup", "small", "medium"]] = Field(default_factory=list, max_length=3)


class DiscoveryRun(BaseModel):
    id: str
    city: str
    areas: list[str]
    industries: list[str]
    sizes: list[str]
    status: str
    error_code: str | None = None
    searches_used: int = 0
    sites_checked: int = 0
    companies_found: int = 0
    companies_new: int = 0
    created_at: str | None = None
    finished_at: str | None = None

    @computed_field
    @property
    def message(self) -> str | None:
        return RUN_MESSAGES.get(self.error_code or "")

    @computed_field
    @property
    def can_retry(self) -> bool:
        return self.status == "failed" and (self.error_code or "worker_error") in RETRYABLE_ERRORS


def _today_start() -> str:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


@router.get("/options")
def options(user_id: str = Depends(get_current_user_id)) -> dict:
    settings = get_settings()
    return {
        "city": CITY,
        "areas": AREAS,
        "industries": [{"key": k, "label": INDUSTRIES[k][0]} for k in SEARCH_INDUSTRIES],
        "sizes": [{"key": k, "label": {"startup": "Startup", "small": "Small", "medium": "Medium"}[k]} for k in SIZES],
        "size_groups": SIZE_GROUPS,
        "search_available": settings.search_configured,
        "runs_per_day": settings.discovery_user_runs_per_day,
    }


@router.get("/runs", response_model=list[DiscoveryRun])
def list_runs(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    return client.table("discovery_runs").select("*").eq("user_id", user_id) \
        .order("created_at", desc=True).limit(20).execute().data or []


@router.post("/runs", response_model=DiscoveryRun, status_code=status.HTTP_201_CREATED)
def start_run(payload: DiscoveryRequest, user_id: str = Depends(get_current_user_id)) -> dict:
    settings = get_settings()
    if not settings.search_configured:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=RUN_MESSAGES["search_not_configured"])
    unknown = [a for a in payload.areas if a not in AREAS] + [i for i in payload.industries if i not in SEARCH_INDUSTRIES]
    if unknown:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown area or industry.")
    client = get_service_client()
    active = client.table("discovery_runs").select("id", count="exact").eq("user_id", user_id) \
        .in_("status", ["queued", "running"]).execute()
    if active.count:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A search you started is still running.")
    today = client.table("discovery_runs").select("id", count="exact").eq("user_id", user_id) \
        .gte("created_at", _today_start()).execute()
    if (today.count or 0) >= settings.discovery_user_runs_per_day:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You can start {settings.discovery_user_runs_per_day} company searches a day. Try again tomorrow.")
    row = client.table("discovery_runs").insert({
        "user_id": user_id, "city": CITY, "areas": payload.areas, "industries": payload.industries,
        "sizes": payload.sizes,
    }).execute().data[0]
    return row


@router.post("/runs/{run_id}/retry", response_model=DiscoveryRun)
def retry_run(run_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    run = first_or_none(client.table("discovery_runs").select("*").eq("id", str(run_id)).eq("user_id", user_id))
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Search not found")
    if not DiscoveryRun(**run).can_retry:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This search cannot be retried.")
    if not get_settings().search_configured:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=RUN_MESSAGES["search_not_configured"])
    updated = client.table("discovery_runs").update({"status": "queued", "attempts": 0, "error_code": None,
                                                     "finished_at": None}) \
        .eq("id", str(run_id)).eq("user_id", user_id).eq("status", "failed").execute().data
    if not updated:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This search cannot be retried.")
    return updated[0]
