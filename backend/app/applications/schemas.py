from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.applications.service import STATUSES

Status = Literal["saved", "preparing", "ready_to_apply", "applied", "assessment", "interview",
                 "offer", "selected", "rejected", "withdrawn"]


class ApplicationCreate(BaseModel):
    """From a job, from a company, or typed in by hand.

    A manual entry needs at least a title, because there is no job to read one
    from.
    """

    job_id: str | None = None
    company_id: str | None = None
    job_title: str | None = Field(default=None, max_length=300)
    company_name: str | None = Field(default=None, max_length=200)
    job_url: str | None = Field(default=None, max_length=2000)
    status: Status = "saved"
    notes: str | None = Field(default=None, max_length=5000)
    applied_on: date | None = None
    deadline_on: date | None = None
    interview_at: datetime | None = None
    follow_up_on: date | None = None

    @field_validator("job_url")
    @classmethod
    def http_link(cls, value):
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("The link must start with http:// or https://")
        return value


class ApplicationUpdate(BaseModel):
    status: Status | None = None
    notes: str | None = Field(default=None, max_length=5000)
    applied_on: date | None = None
    deadline_on: date | None = None
    interview_at: datetime | None = None
    follow_up_on: date | None = None
    resume_document_id: str | None = None
    cover_letter_document_id: str | None = None
    archived: bool | None = None


class ApplicationEvent(BaseModel):
    """One entry of the history. Read only: the backend writes these."""

    id: str
    application_id: str
    user_id: str
    event_type: str
    from_status: str | None = None
    to_status: str | None = None
    notes: str | None = None
    happened_at: str | None = None
    created_at: str | None = None


class Application(BaseModel):
    id: str
    user_id: str
    job_id: str | None = None
    company_id: str | None = None
    status: Status = "saved"
    source: str = "job"
    job_title: str | None = None
    company_name: str | None = None
    job_url: str | None = None
    job_snapshot: dict = {}
    notes: str | None = None
    applied_on: str | None = None
    deadline_on: str | None = None
    interview_at: str | None = None
    follow_up_on: str | None = None
    resume_document_id: str | None = None
    cover_letter_document_id: str | None = None
    archived: bool = False
    created_at: str | None = None
    updated_at: str | None = None
    events: list[ApplicationEvent] = []


class StatusOption(BaseModel):
    value: str
    label: str


class ApplicationSummary(BaseModel):
    """What the Dashboard shows: how many are where, what is coming up."""

    total: int
    active: int
    closed: int
    by_status: dict[str, int]
    interviews: list[Application] = []
    follow_ups: list[Application] = []
    overdue: list[Application] = []
    today_ist: str
    statuses: list[StatusOption] = [StatusOption(value=s, label=s) for s in STATUSES]
