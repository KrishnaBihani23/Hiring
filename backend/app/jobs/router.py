from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.jobs.schemas import Job, JobCreate

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[Job])
def list_jobs(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    # Service role bypasses RLS: replicate the policy here - shared jobs
    # (owner_user_id is null) plus jobs this user pasted themselves.
    result = (
        client.table("jobs")
        .select("*")
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}")
        .order("posted_at", desc=True)
        .execute()
    )
    return result.data or []


@router.get("/{job_id}", response_model=Job)
def get_job(job_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    result = (
        client.table("jobs")
        .select("*")
        .eq("id", job_id)
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}")
        .maybe_single()
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return result.data


@router.post("", response_model=Job, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    data = payload.model_dump()
    data["source"] = "user_pasted"
    data["owner_user_id"] = user_id
    result = client.table("jobs").insert(data).execute()
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save job")
    return result.data[0]
