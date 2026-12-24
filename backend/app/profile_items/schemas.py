from typing import Literal

from pydantic import BaseModel, Field

CategoryName = Literal["education", "experience", "internship", "project", "skill", "certification", "achievement"]


class ProfileItem(BaseModel):
    id: str
    user_id: str
    resume_id: str | None = None
    category: CategoryName
    data: dict
    source_text: str | None = None
    source: Literal["resume", "user"]
    verified_status: Literal["verified", "user_entered", "user_edited"]
    review_status: Literal["needs_review", "confirmed"]
    change_type: Literal["new", "same", "changed"] | None = None
    matches_item_id: str | None = None
    confirmed_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ProfileItemCreate(BaseModel):
    category: CategoryName
    data: dict = Field(default_factory=dict)


class ProfileItemUpdate(BaseModel):
    data: dict


class ResolveRequest(BaseModel):
    # keep_existing: discard the new item; use_new: confirm it and delete the
    # older confirmed item it matches; keep_both: confirm it, keep the old one.
    action: Literal["keep_existing", "use_new", "keep_both"]


class ConfirmAllRequest(BaseModel):
    resume_id: str
