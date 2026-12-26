"""Tailored resumes, cover letters and application answers.

Private to one user. The service role bypasses RLS, so every query repeats the
user id. Files are written to a private bucket under the user's own folder and
can only be downloaded once the user has approved the document.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.core.budget import consume
from app.core.config import get_settings
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.documents import builder, export, service
from app.documents.schemas import CreateDocument, GeneratedDocument, UpdateDocument
from app.llm.provider import get_llm_provider

router = APIRouter(prefix="/documents", tags=["documents"])

BUCKET = "documents"


@router.get("", response_model=list[GeneratedDocument])
def list_my_documents(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    return client.table("generated_documents").select("*").eq("user_id", user_id) \
        .order("created_at", desc=True).limit(200).execute().data or []


@router.post("", response_model=GeneratedDocument, status_code=status.HTTP_201_CREATED)
def create_document(payload: CreateDocument, user_id: str = Depends(get_current_user_id)) -> dict:
    """Builds a draft from the user's confirmed profile and one job.

    Spends the user's own AI budget. The original resume is never touched.
    """
    settings = get_settings()
    client = get_service_client()

    if not consume(client, settings, f"documents:{user_id}", 1, settings.documents_per_user_per_day):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="You have made the maximum number of documents today. Try again tomorrow.")

    job = service.job_for(client, user_id, str(payload.job_id))
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such job")

    try:
        result = service.build(client, settings, user_id, job, kind=payload.document_type,
                               provider=get_llm_provider(settings))
    except service.NothingToUse:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("Please confirm your profile details first. A tailored document uses only the "
                    "details you have confirmed or entered yourself."))
    except service.BudgetSpent:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=("Today's AI budget for your account is used up. Your profile is unchanged - "
                    "try again tomorrow, or write the document yourself from your profile."))
    except service.AIUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=("The AI service could not be reached, so nothing was tailored. "
                    "Try again, or write the document yourself from your profile."))

    hr_email, draft = service.hr_email_for(client, job)
    resumes = client.table("resumes").select("id").eq("user_id", user_id) \
        .order("created_at", desc=True).limit(1).execute().data
    return service.save(client, user_id, job, payload.document_type, result, hr_email=hr_email,
                        email_draft=draft, source_resume_id=resumes[0]["id"] if resumes else None)


@router.get("/options/questions")
def question_list(_: str = Depends(get_current_user_id)) -> dict:
    """What the document will ask the person, and what it answers itself."""
    return {"asked_of_you": list(builder.USER_INPUT_QUESTIONS),
            "answered_from_profile": list(builder.COMMON_QUESTIONS)}


def _mine(client, user_id: str, document_id: str) -> dict:
    row = first_or_none(client.table("generated_documents").select("*")
                        .eq("id", document_id).eq("user_id", user_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such document")
    return row


@router.get("/{document_id}", response_model=GeneratedDocument)
def get_document(document_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    return _mine(get_service_client(), user_id, str(document_id))


@router.patch("/{document_id}", response_model=GeneratedDocument)
def update_document(document_id: UUID, payload: UpdateDocument,
                    user_id: str = Depends(get_current_user_id)) -> dict:
    """Saves the user's edits. Any line they changed or added is marked as
    theirs, and editing a document takes back its approval."""
    client = get_service_client()
    current = _mine(client, user_id, str(document_id))
    before = {(b.get("item_id"), (b.get("text") or "").strip()) for b in current.get("blocks") or []}

    update: dict = {"status": "draft", "approved_at": None, "docx_path": None, "pdf_path": None}
    if payload.blocks is not None:
        blocks = []
        for block in payload.blocks:
            row = block.model_dump()
            if (row.get("item_id"), (row.get("text") or "").strip()) not in before:
                # The person wrote this, so it is marked as theirs.
                row["origin"] = "user"
            blocks.append(row)
        update["blocks"] = blocks
    if payload.questions is not None:
        update["questions"] = [q.model_dump() for q in payload.questions]
    if payload.needs_user_input is not None:
        update["needs_user_input"] = [q.model_dump() for q in payload.needs_user_input]

    updated = client.table("generated_documents").update(update) \
        .eq("id", str(document_id)).eq("user_id", user_id).execute().data
    return updated[0]


@router.post("/{document_id}/approve", response_model=GeneratedDocument)
def approve_document(document_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    """Approves a draft and writes the DOCX and PDF. Only after this can the
    files be downloaded."""
    client = get_service_client()
    row = _mine(client, user_id, str(document_id))
    blocks = row.get("blocks") or []
    questions = [q for q in (row.get("questions") or []) if (q.get("answer") or "").strip()]
    if not any((b.get("text") or "").strip() for b in blocks):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="There is nothing in this document to approve.")

    title = row.get("title") or "document"
    base = f"{user_id}/{document_id}"
    files = {
        f"{base}.docx": (export.to_docx(title, blocks, questions), export.DOCX_MIME),
        f"{base}.pdf": (export.to_pdf(title, blocks, questions), export.PDF_MIME),
    }
    storage = client.storage.from_(BUCKET)
    for path, (data, mime) in files.items():
        storage.upload(path, data, {"content-type": mime, "upsert": "true"})

    updated = client.table("generated_documents").update({
        "status": "approved", "approved_at": "now()",
        "docx_path": f"{base}.docx", "pdf_path": f"{base}.pdf",
    }).eq("id", str(document_id)).eq("user_id", user_id).execute().data
    return updated[0]


@router.get("/{document_id}/download/{file_format}")
def download_document(document_id: UUID, file_format: str,
                      user_id: str = Depends(get_current_user_id)) -> Response:
    """The approved file. A draft cannot be downloaded."""
    if file_format not in ("docx", "pdf"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown format")
    client = get_service_client()
    row = _mine(client, user_id, str(document_id))
    if row.get("status") != "approved":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Approve the document before downloading it.")
    path = row.get("docx_path") if file_format == "docx" else row.get("pdf_path")
    if not path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The file is not ready")
    data = client.storage.from_(BUCKET).download(path)
    mime = export.DOCX_MIME if file_format == "docx" else export.PDF_MIME
    name = f"{(row.get('title') or 'document').replace('/', '-')}.{file_format}"
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    """Removes one version and its files. The original resume is untouched."""
    client = get_service_client()
    row = _mine(client, user_id, str(document_id))
    paths = [p for p in (row.get("docx_path"), row.get("pdf_path")) if p]
    if paths:
        try:
            client.storage.from_(BUCKET).remove(paths)
        except Exception:  # the row still goes; a stray file is not worth failing on
            pass
    client.table("generated_documents").delete().eq("id", str(document_id)) \
        .eq("user_id", user_id).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

