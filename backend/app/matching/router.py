"""Matching module - minimal placeholder.

Resume/job matching itself (scoring, embeddings) is not built today. This
only exposes a user's existing job_matches rows, if any.
"""

from fastapi import APIRouter, Depends

from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.matching.schemas import JobMatch

router = APIRouter(prefix="/matching", tags=["matching"])


@router.get("/job-matches", response_model=list[JobMatch])
def list_my_job_matches(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = client.table("job_matches").select("*").eq("user_id", user_id).execute()
    return result.data or []
