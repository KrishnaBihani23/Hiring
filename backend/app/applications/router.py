"""The application tracker: private to one user.

The service role bypasses RLS, so every query repeats the user id. The history
in application_events is written by a database trigger and never edited here.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.applications import service
from app.applications.schemas import (
    Application,
    ApplicationCreate,
    ApplicationEvent,
    ApplicationSummary,
    ApplicationUpdate,
)
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client

router = APIRouter(prefix="/applications", tags=["applications"])

_JOB_COLUMNS = ("id,title,company_id,company_name,location,cities,location_confirmed,is_remote,"
                "employment_type,experience_level,experience_evidence,department,salary,job_url,"
                "apply_url,posted_at,source,role_family,description,status,owner_user_id")


def _visible_job(client, user_id: str, job_id: str) -> dict | None:
    rows = client.table("jobs").select(_JOB_COLUMNS).eq("id", job_id) \
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").limit(1).execute().data
    return rows[0] if rows else None


@router.get("", response_model=list[Application])
def list_my_applications(
    q: str | None = Query(None, max_length=100),
    status_filter: str | None = Query(None, alias="status"),
    company_id: UUID | None = None,
    include_archived: bool = False,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=5000),
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """This user's applications, newest first."""
    client = get_service_client()
    query = client.table("applications").select("*").eq("user_id", user_id)
    if not include_archived:
        query = query.eq("archived", False)
    if status_filter and status_filter != "all":
        wanted = [s for s in status_filter.split(",") if s in service.STATUSES]
        if not wanted:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                                detail="Unknown status")
        query = query.in_("status", wanted)
    if company_id:
        query = query.eq("company_id", str(company_id))
    if q:
        term = q.strip()
        query = query.or_(f"job_title.ilike.*{term}*,company_name.ilike.*{term}*,notes.ilike.*{term}*")
    return query.order("updated_at", desc=True).range(offset, offset + limit - 1).execute().data or []


@router.get("/summary", response_model=ApplicationSummary)
def summary(user_id: str = Depends(get_current_user_id)) -> dict:
    """Counts, interviews coming up and follow-ups due, in Indian time."""
    client = get_service_client()
    rows = client.table("applications").select("*").eq("user_id", user_id) \
        .eq("archived", False).limit(1000).execute().data or []
    return {
        **service.counts(rows),
        **service.upcoming(rows),
        "today_ist": service.today_ist().isoformat(),
        "statuses": [{"value": s, "label": service.STATUS_LABELS[s]} for s in service.STATUSES],
    }


@router.post("", response_model=Application, status_code=status.HTTP_201_CREATED)
def create_application(payload: ApplicationCreate,
                       user_id: str = Depends(get_current_user_id)) -> dict:
    """Adds an application from a job, from a company, or by hand.

    The job is copied onto the row as it reads now, so the record survives the
    posting. One application per job: a second attempt is refused.
    """
    client = get_service_client()
    row: dict = {"user_id": user_id, "status": payload.status, "notes": payload.notes}

    if payload.job_id:
        job = _visible_job(client, user_id, str(payload.job_id))
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such job")
        existing = first_or_none(client.table("applications").select("id")
                                 .eq("user_id", user_id).eq("job_id", str(payload.job_id)))
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You already have an application for this job.")
        row.update(service.row_for_job(user_id, job, status=payload.status))
    else:
        if not (payload.job_title or "").strip():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                                detail="Give the role a title.")
        row.update({"source": "company" if payload.company_id else "manual",
                    "company_id": str(payload.company_id) if payload.company_id else None,
                    "company_name": payload.company_name, "job_title": payload.job_title,
                    "job_url": payload.job_url,
                    "job_snapshot": {"title": payload.job_title,
                                     "company_name": payload.company_name,
                                     "entered_by_user": True}})

    for field in ("applied_on", "deadline_on", "follow_up_on", "interview_at"):
        value = getattr(payload, field)
        if value is not None:
            row[field] = value.isoformat()
    if payload.status == service.APPLIED and not row.get("applied_on"):
        row["applied_on"] = service.today_ist().isoformat()

    created = client.table("applications").insert(row).execute().data
    return _with_events(client, user_id, created[0])


def _mine(client, user_id: str, application_id: str) -> dict:
    row = first_or_none(client.table("applications").select("*")
                        .eq("id", application_id).eq("user_id", user_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such application")
    return row


def _with_events(client, user_id: str, row: dict) -> dict:
    row["events"] = client.table("application_events").select("*") \
        .eq("application_id", row["id"]).eq("user_id", user_id) \
        .order("happened_at", desc=False).limit(200).execute().data or []
    return row


@router.get("/{application_id}", response_model=Application)
def get_application(application_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    return _with_events(client, user_id, _mine(client, user_id, str(application_id)))


@router.get("/{application_id}/events", response_model=list[ApplicationEvent])
def application_history(application_id: UUID,
                        user_id: str = Depends(get_current_user_id)) -> list[dict]:
    """The history of this application. Read only."""
    client = get_service_client()
    _mine(client, user_id, str(application_id))
    return client.table("application_events").select("*").eq("application_id", str(application_id)) \
        .eq("user_id", user_id).order("happened_at", desc=False).limit(500).execute().data or []


@router.patch("/{application_id}", response_model=Application)
def update_application(application_id: UUID, payload: ApplicationUpdate,
                       user_id: str = Depends(get_current_user_id)) -> dict:
    """Changes status, notes or dates. A status change is recorded on its own."""
    client = get_service_client()
    current = _mine(client, user_id, str(application_id))

    update: dict = {}
    if payload.status is not None:
        update["status"] = payload.status
        if payload.status == service.APPLIED and not current.get("applied_on"):
            update["applied_on"] = service.today_ist().isoformat()
    if payload.notes is not None:
        update["notes"] = payload.notes
    if payload.archived is not None:
        update["archived"] = payload.archived
    for field in ("applied_on", "deadline_on", "follow_up_on", "interview_at"):
        value = getattr(payload, field)
        if value is not None:
            update[field] = value.isoformat()

    for field in ("resume_document_id", "cover_letter_document_id"):
        value = getattr(payload, field)
        if value is not None:
            document = first_or_none(client.table("generated_documents").select("id,document_type")
                                     .eq("id", value).eq("user_id", user_id))
            if document is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail="No such document")
            update[field] = value

    if not update:
        return _with_events(client, user_id, current)
    updated = client.table("applications").update(update) \
        .eq("id", str(application_id)).eq("user_id", user_id).execute().data
    row = updated[0]
    if payload.notes is not None and payload.notes != (current.get("notes") or ""):
        client.table("application_events").insert({
            "application_id": row["id"], "user_id": user_id, "event_type": "note_added",
            "notes": payload.notes[:500]}).execute()
    if any(getattr(payload, f) is not None for f in ("resume_document_id", "cover_letter_document_id")):
        client.table("application_events").insert({
            "application_id": row["id"], "user_id": user_id, "event_type": "document_linked"}).execute()
    if any(getattr(payload, f) is not None for f in ("deadline_on", "follow_up_on", "interview_at")):
        client.table("application_events").insert({
            "application_id": row["id"], "user_id": user_id, "event_type": "reminder_set"}).execute()
    return _with_events(client, user_id, row)


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(application_id: UUID,
                       user_id: str = Depends(get_current_user_id)) -> Response:
    """Removes the application and its history."""
    client = get_service_client()
    _mine(client, user_id, str(application_id))
    client.table("applications").delete().eq("id", str(application_id)) \
        .eq("user_id", user_id).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/for-job/{job_id}", response_model=Application | None)
def application_for_job(job_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict | None:
    """Whether this user already tracks this job.

    The Jobs page asks before offering to add one, so a second application is
    never created by accident.
    """
    client = get_service_client()
    row = first_or_none(client.table("applications").select("*")
                        .eq("user_id", user_id).eq("job_id", str(job_id)))
    return _with_events(client, user_id, row) if row else None
