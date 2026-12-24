import logging
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.resumes.schemas import Resume

router = APIRouter(prefix="/resumes", tags=["resumes"])
logger = logging.getLogger("app.resumes")

ALLOWED_CONTENT_TYPES = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_FILE_BYTES = 5 * 1024 * 1024


@router.get("", response_model=list[Resume])
def list_my_resumes(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = (
        client.table("resumes")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data or []


@router.post("", response_model=Resume, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile,
    user_id: str = Depends(get_current_user_id),
    settings: Settings = Depends(get_settings),
) -> dict:
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file type")

    contents = await file.read()
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File too large")

    client = get_service_client()
    # Path is namespaced by user_id so the storage RLS policy can restrict
    # access to files under the caller's own folder.
    file_path = f"{user_id}/{uuid.uuid4()}-{file.filename}"

    client.storage.from_(settings.supabase_resume_bucket).upload(
        file_path, contents, {"content-type": file.content_type or "application/octet-stream"}
    )

    result = (
        client.table("resumes")
        .insert(
            {
                "user_id": user_id,
                "file_path": file_path,
                "file_name": file.filename,
                "content_type": file.content_type,
            }
        )
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save resume record")
    return result.data[0]


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(resume_id: UUID, user_id: str = Depends(get_current_user_id)) -> None:
    resume_id = str(resume_id)
    client = get_service_client()
    existing = first_or_none(
        client.table("resumes").select("id, file_path, user_id").eq("id", resume_id).eq("user_id", user_id)
    )
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")

    settings = get_settings()
    client.storage.from_(settings.supabase_resume_bucket).remove([existing["file_path"]])
    client.table("resumes").delete().eq("id", resume_id).eq("user_id", user_id).execute()
