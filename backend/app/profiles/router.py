from fastapi import APIRouter, Depends, HTTPException, status

from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.profiles.schemas import Profile, ProfileUpdate

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("/me", response_model=Profile | None)
def get_my_profile(user_id: str = Depends(get_current_user_id)) -> dict | None:
    client = get_service_client()
    # Service role bypasses RLS - filter by user_id explicitly in every query.
    return first_or_none(client.table("profiles").select("*").eq("user_id", user_id))


@router.put("/me", response_model=Profile)
def upsert_my_profile(payload: ProfileUpdate, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    data = {k: v for k, v in payload.model_dump().items() if v is not None}
    data["user_id"] = user_id
    result = client.table("profiles").upsert(data, on_conflict="user_id").execute()
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save profile")
    return result.data[0]
