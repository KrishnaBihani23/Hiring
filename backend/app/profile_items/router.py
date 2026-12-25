"""Profile items: what the user has studied, worked on and achieved.

Items extracted from a resume start as "needs_review". Only the user can
confirm them. Processing a new resume never changes a confirmed item: it
adds new items, marked as "same" or "changed" against the confirmed item they
resemble, and the user decides (resolve).
"""

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.profile_items.categories import CATEGORIES, clean_data, has_required
from app.profile_items.schemas import ConfirmAllRequest, ProfileItem, ProfileItemCreate, ProfileItemUpdate, ResolveRequest

router = APIRouter(prefix="/profile-items", tags=["profile-items"])
logger = logging.getLogger("app.profile_items")

MAX_ITEMS_PER_USER = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _owned_item(client, item_id: str, user_id: str) -> dict:
    row = first_or_none(client.table("profile_items").select("*").eq("id", item_id).eq("user_id", user_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    return row


def _validated_data(category_name: str, raw: dict) -> dict:
    category = CATEGORIES[category_name]
    data = clean_data(category, raw)
    if not has_required(category, data):
        label = " or ".join(name.replace("_", " ") for name in category.presence_fields)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Please fill in the {label}.")
    return data


def _refresh_resume_status(client, user_id: str, resume_id: str | None) -> None:
    """A resume moves from needs_review to completed once nothing from it is
    waiting for review."""
    if not resume_id:
        return
    pending = (
        client.table("profile_items").select("id", count="exact")
        .eq("user_id", user_id).eq("resume_id", resume_id).eq("review_status", "needs_review").execute()
    )
    if not pending.count:
        (
            client.table("resumes").update({"status": "completed"})
            .eq("id", resume_id).eq("user_id", user_id).eq("status", "needs_review").execute()
        )


def _confirm(client, item: dict, user_id: str) -> dict:
    result = (
        client.table("profile_items")
        .update({"review_status": "confirmed", "confirmed_at": _now(), "change_type": None, "matches_item_id": None})
        .eq("id", item["id"]).eq("user_id", user_id).execute()
    )
    return result.data[0]


@router.get("", response_model=list[ProfileItem])
def list_items(resume_id: UUID | None = None, user_id: str = Depends(get_current_user_id)) -> list[dict]:
    query = get_service_client().table("profile_items").select("*").eq("user_id", user_id)
    if resume_id:
        query = query.eq("resume_id", str(resume_id))
    return query.order("category").order("created_at").execute().data or []


@router.post("", response_model=ProfileItem, status_code=status.HTTP_201_CREATED)
def add_item(payload: ProfileItemCreate, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    count = client.table("profile_items").select("id", count="exact").eq("user_id", user_id).execute().count or 0
    if count >= MAX_ITEMS_PER_USER:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You have reached the maximum number of items.")
    row = {
        "user_id": user_id,
        "category": payload.category,
        "data": _validated_data(payload.category, payload.data),
        "source": "user",
        "verified_status": "user_entered",
        "review_status": "confirmed",
        "confirmed_at": _now(),
    }
    return client.table("profile_items").insert(row).execute().data[0]


@router.patch("/{item_id}", response_model=ProfileItem)
def edit_item(item_id: UUID, payload: ProfileItemUpdate, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    item = _owned_item(client, str(item_id), user_id)
    changes: dict = {"data": _validated_data(item["category"], payload.data)}
    if item["source"] == "resume":
        # The text no longer is exactly what the resume says.
        changes["verified_status"] = "user_edited"
    result = client.table("profile_items").update(changes).eq("id", item["id"]).eq("user_id", user_id).execute()
    return result.data[0]


@router.post("/{item_id}/confirm", response_model=ProfileItem)
def confirm_item(item_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    item = _owned_item(client, str(item_id), user_id)
    if item["review_status"] == "confirmed":
        return item
    if item["matches_item_id"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This item looks like one already in your profile. Choose which version to keep.",
        )
    confirmed = _confirm(client, item, user_id)
    _refresh_resume_status(client, user_id, item["resume_id"])
    return confirmed


@router.post("/confirm-all", response_model=list[ProfileItem])
def confirm_all_new(payload: ConfirmAllRequest, user_id: str = Depends(get_current_user_id)) -> list[dict]:
    """Confirms every item of one resume that has no matching confirmed item.
    Items that resemble a confirmed item still need an explicit choice."""
    client = get_service_client()
    try:
        resume_id = str(UUID(payload.resume_id))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid resume id") from None
    result = (
        client.table("profile_items")
        .update({"review_status": "confirmed", "confirmed_at": _now(), "change_type": None})
        .eq("user_id", user_id).eq("resume_id", resume_id).eq("review_status", "needs_review")
        .is_("matches_item_id", "null")
        .execute()
    )
    _refresh_resume_status(client, user_id, resume_id)
    return result.data or []


@router.post("/{item_id}/resolve", response_model=ProfileItem | None)
def resolve_item(item_id: UUID, payload: ResolveRequest, user_id: str = Depends(get_current_user_id)) -> dict | None:
    client = get_service_client()
    item = _owned_item(client, str(item_id), user_id)
    if item["review_status"] != "needs_review":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This item has already been reviewed.")

    result: dict | None
    if payload.action == "keep_existing":
        client.table("profile_items").delete().eq("id", item["id"]).eq("user_id", user_id).execute()
        result = None
    else:
        old_id = item["matches_item_id"]
        result = _confirm(client, item, user_id)
        if payload.action == "use_new" and old_id:
            # The user chose the new version over their confirmed one.
            client.table("profile_items").delete().eq("id", old_id).eq("user_id", user_id) \
                .eq("review_status", "confirmed").execute()

    _refresh_resume_status(client, user_id, item["resume_id"])
    return result


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: UUID,
    confirm_delete: bool = Query(False, description="Required to delete an item the user already confirmed."),
    user_id: str = Depends(get_current_user_id),
) -> None:
    client = get_service_client()
    item = _owned_item(client, str(item_id), user_id)
    if item["review_status"] == "confirmed" and not confirm_delete:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "confirmed_item", "message": "You confirmed this item. Are you sure you want to delete it?"},
        )
    client.table("profile_items").delete().eq("id", item["id"]).eq("user_id", user_id).execute()
    _refresh_resume_status(client, user_id, item["resume_id"])
