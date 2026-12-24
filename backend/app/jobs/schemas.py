from pydantic import BaseModel


class JobCreate(BaseModel):
    """A job a user pastes in manually. Always owned by that user, never shared."""

    title: str
    description: str | None = None
    location: str | None = None
    employment_type: str | None = None
    salary: str | None = None
    job_url: str | None = None
    apply_url: str | None = None
    company_id: str | None = None


class Job(BaseModel):
    id: str
    source: str
    external_id: str | None = None
    title: str
    description: str | None = None
    location: str | None = None
    employment_type: str | None = None
    salary: str | None = None
    job_url: str | None = None
    apply_url: str | None = None
    posted_at: str | None = None
    company_id: str | None = None
    owner_user_id: str | None = None
    created_at: str | None = None
