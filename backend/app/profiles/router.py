from fastapi import APIRouter, Depends, HTTPException, status

from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.profiles.schemas import JobPreferences, JobPreferencesUpdate, Profile, ProfileUpdate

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


@router.get("/me/preferences", response_model=JobPreferences | None)
def get_my_preferences(user_id: str = Depends(get_current_user_id)) -> dict | None:
    client = get_service_client()
    return first_or_none(client.table("job_preferences").select("*").eq("user_id", user_id))


@router.put("/me/preferences", response_model=JobPreferences)
def save_my_preferences(payload: JobPreferencesUpdate, user_id: str = Depends(get_current_user_id)) -> dict:
    if (
        payload.expected_salary_min is not None
        and payload.expected_salary_max is not None
        and payload.expected_salary_min > payload.expected_salary_max
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Minimum salary can't be more than maximum.")
    client = get_service_client()
    data = payload.model_dump()
    data["user_id"] = user_id
    result = client.table("job_preferences").upsert(data, on_conflict="user_id").execute()
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save preferences")
    return result.data[0]
