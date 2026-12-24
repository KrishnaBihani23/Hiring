"""Chat module - minimal placeholder.

AI chat is not built today and has no table yet. This only confirms the
route is wired up behind auth, so the frontend page has something real to
call.
"""

from fastapi import APIRouter, Depends

from app.core.security import get_current_user_id

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/status")
def chat_status(user_id: str = Depends(get_current_user_id)) -> dict:
    return {"available": False, "message": "Chat is not built yet."}
