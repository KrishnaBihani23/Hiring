from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status

from app.applications.schemas import Application, ApplicationCreate, ApplicationEvent, ApplicationStatusUpdate
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("", response_model=list[Application])
def list_my_applications(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = (
        client.table("applications")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data or []


@router.post("", response_model=Application, status_code=status.HTTP_201_CREATED)
def create_application(payload: ApplicationCreate, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    data = payload.model_dump()
    data["user_id"] = user_id
    result = client.table("applications").insert(data).execute()
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not create application")
    application = result.data[0]

    client.table("application_events").insert(
        {
            "application_id": application["id"],
            "user_id": user_id,
            "event_type": "created",
            "notes": payload.notes,
        }
    ).execute()
    return application


def _get_owned_application(client, application_id: str, user_id: str) -> dict:
    row = first_or_none(
        client.table("applications").select("*").eq("id", application_id).eq("user_id", user_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return row


@router.patch("/{application_id}/status", response_model=Application)
def update_application_status(
    application_id: UUID, payload: ApplicationStatusUpdate, user_id: str = Depends(get_current_user_id)
) -> dict:
    application_id = str(application_id)
    client = get_service_client()
    _get_owned_application(client, application_id, user_id)

    result = (
        client.table("applications")
        .update({"status": payload.status})
        .eq("id", application_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not update application")

    client.table("application_events").insert(
        {
            "application_id": application_id,
            "user_id": user_id,
            "event_type": f"status_changed:{payload.status}",
            "notes": payload.notes,
        }
    ).execute()
    return result.data[0]


@router.get("/{application_id}/events", response_model=list[ApplicationEvent])
def list_application_events(application_id: UUID, user_id: str = Depends(get_current_user_id)) -> list[dict]:
    application_id = str(application_id)
    client = get_service_client()
    _get_owned_application(client, application_id, user_id)

    result = (
        client.table("application_events")
        .select("*")
        .eq("application_id", application_id)
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data or []
