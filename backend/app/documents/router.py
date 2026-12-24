"""Documents module - minimal placeholder.

AI-generated cover letters / tailored resumes are not built today. This
only exposes a user's existing generated_documents rows, if any.
"""

from fastapi import APIRouter, Depends

from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.documents.schemas import GeneratedDocument

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("", response_model=list[GeneratedDocument])
def list_my_documents(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = client.table("generated_documents").select("*").eq("user_id", user_id).execute()
    return result.data or []
