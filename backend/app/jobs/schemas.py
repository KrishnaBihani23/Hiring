from typing import Literal

from pydantic import BaseModel, Field, field_validator


class JobCreate(BaseModel):
    """A job a user pastes in. Always private to that user. The link is
    stored as given and never opened by the server (LinkedIn or otherwise)."""

    title: str = Field(min_length=1, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    job_url: str | None = Field(default=None, max_length=2000)
    description: str = Field(min_length=20, max_length=20000)

    @field_validator("title", "company_name", "location", "description", mode="before")
    @classmethod
    def strip(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("job_url")
    @classmethod
    def http_link(cls, value):
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("The link must start with http:// or https://")
        return value


class Job(BaseModel):
    id: str
    source: str
    title: str
    description: str | None = None
    location: str | None = None
    locations: list[str] = []
    cities: list[str] = []
    is_remote: bool = False
    employment_type: str | None = None
    experience_level: Literal["fresher", "internship"] | None = None
    experience_evidence: str | None = None
    department: str | None = None
    salary: str | None = None
    job_url: str | None = None
    apply_url: str | None = None
    posted_at: str | None = None
    company_id: str | None = None
    company_name: str | None = None
    owner_user_id: str | None = None
    status: str = "open"
    first_seen_at: str | None = None
    last_checked_at: str | None = None
    closed_at: str | None = None
    created_at: str | None = None
    is_saved: bool = False
    is_mine: bool = False
