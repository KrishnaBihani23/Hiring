import hashlib
import logging
import uuid
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.resumes.files import MAX_FILE_BYTES, FileRejected, check_upload, clean_display_name
from app.resumes.schemas import Resume

router = APIRouter(prefix="/resumes", tags=["resumes"])
logger = logging.getLogger("app.resumes")

MAX_RESUMES_PER_USER = 10
_COLUMNS = (
    "id, user_id, file_name, content_type, file_kind, file_size, status, error_code, notice, attempts, "
    "stats, extracted_contact, ai_consent_at, processed_at, created_at, updated_at"
)


def _owned_resume(client, resume_id: str, user_id: str, columns: str = _COLUMNS) -> dict:
    # Service role bypasses RLS: the user_id filter is the ownership check.
    row = first_or_none(client.table("resumes").select(columns).eq("id", resume_id).eq("user_id", user_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")
    return row


@router.get("", response_model=list[Resume])
def list_my_resumes(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = client.table("resumes").select(_COLUMNS).eq("user_id", user_id).order("created_at", desc=True).execute()
    return result.data or []


@router.get("/{resume_id}", response_model=Resume)
def get_resume(resume_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    return _owned_resume(get_service_client(), str(resume_id), user_id)


@router.post("", response_model=Resume, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile,
    ai_consent: bool = Form(False),
    user_id: str = Depends(get_current_user_id),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not ai_consent:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please agree to AI processing of your resume before uploading.",
        )

    data = await file.read(MAX_FILE_BYTES + 1)
    try:
        checked = check_upload(data, file.filename)
    except FileRejected as rejected:
        logger.info("resume_upload_rejected", extra={"user_id": user_id, "code": rejected.code})
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=rejected.message) from None

    client = get_service_client()
    existing = client.table("resumes").select("id", count="exact").eq("user_id", user_id).execute()
    if (existing.count or 0) >= MAX_RESUMES_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can keep up to {MAX_RESUMES_PER_USER} resumes. Delete one to upload another.",
        )

    # The storage path never contains the user's file name, only ids.
    file_path = f"{user_id}/{uuid.uuid4()}.{checked.kind}"
    bucket = client.storage.from_(settings.supabase_resume_bucket)
    try:
        bucket.upload(file_path, data, {"content-type": checked.mime, "upsert": "false"})
    except Exception:
        logger.exception("resume_storage_upload_failed", extra={"user_id": user_id})
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not store the file. Please try again.") from None

    try:
        result = client.table("resumes").insert({
            "user_id": user_id,
            "file_path": file_path,
            "file_name": clean_display_name(file.filename),
            "content_type": checked.mime,
            "file_kind": checked.kind,
            "file_size": checked.size,
            "sha256": hashlib.sha256(data).hexdigest(),
            "ai_consent_at": datetime.now(timezone.utc).isoformat(),
            "status": "uploaded",
        }).execute()
    except Exception:
        bucket.remove([file_path])
        logger.exception("resume_record_insert_failed", extra={"user_id": user_id})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not save the resume.") from None

    row = result.data[0]
    logger.info("resume_uploaded", extra={"user_id": user_id, "resume_id": row["id"]})
    return _owned_resume(client, row["id"], user_id)


@router.post("/{resume_id}/retry", response_model=Resume)
def retry_resume(resume_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    current = Resume(**_owned_resume(client, str(resume_id), user_id))
    if not current.can_retry:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This resume can't be processed again right now.")
    (
        client.table("resumes")
        .update({"status": "uploaded", "attempts": 0, "error_code": None, "notice": None,
                 "processing_started_at": None})
        .eq("id", str(resume_id))
        .eq("user_id", user_id)
        .eq("status", current.status)
        .execute()
    )
    logger.info("resume_retry_requested", extra={"user_id": user_id, "resume_id": str(resume_id)})
    return _owned_resume(client, str(resume_id), user_id)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: UUID,
    delete_confirmed_items: bool = Query(False),
    user_id: str = Depends(get_current_user_id),
    settings: Settings = Depends(get_settings),
) -> None:
    """Deletes the file, the resume row, its extracted text and every item
    extracted from it. If the user already confirmed some of those items,
    the call is refused unless delete_confirmed_items=true."""
    resume_id = str(resume_id)
    client = get_service_client()
    existing = _owned_resume(client, resume_id, user_id, "id, file_path")

    confirmed = (
        client.table("profile_items").select("id", count="exact")
        .eq("user_id", user_id).eq("resume_id", resume_id).eq("review_status", "confirmed").execute()
    )
    confirmed_count = confirmed.count or 0
    if confirmed_count and not delete_confirmed_items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "has_confirmed_items",
                "count": confirmed_count,
                "message": f"{confirmed_count} confirmed profile item(s) came from this resume and will be deleted too.",
            },
        )

    try:
        client.storage.from_(settings.supabase_resume_bucket).remove([existing["file_path"]])
    except Exception:
        logger.exception("resume_storage_delete_failed", extra={"user_id": user_id, "resume_id": resume_id})
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not delete the file. Please try again.") from None

    # Cascades to resume_texts and profile_items of this resume.
    client.table("resumes").delete().eq("id", resume_id).eq("user_id", user_id).execute()
    logger.info("resume_deleted", extra={"user_id": user_id, "resume_id": resume_id, "count": confirmed_count})
