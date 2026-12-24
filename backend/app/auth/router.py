"""Auth module.

Google sign-in itself happens on the frontend via the Supabase JS client
(standard OAuth redirect flow). This module only verifies the resulting
Supabase access token on the backend and exposes who the caller is.
"""

from fastapi import APIRouter, Depends

from app.core.security import get_current_user_id

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
def get_me(user_id: str = Depends(get_current_user_id)) -> dict:
    return {"user_id": user_id}
