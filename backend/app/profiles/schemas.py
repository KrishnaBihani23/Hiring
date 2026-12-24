from pydantic import BaseModel


class ProfileUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    location: str | None = None
    headline: str | None = None
    years_experience: int | None = None


class Profile(BaseModel):
    id: str
    user_id: str
    full_name: str | None = None
    phone: str | None = None
    location: str | None = None
    headline: str | None = None
    years_experience: int | None = None
    created_at: str | None = None
    updated_at: str | None = None
