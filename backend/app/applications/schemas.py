from pydantic import BaseModel


class ApplicationCreate(BaseModel):
    job_id: str
    status: str = "applied"
    notes: str | None = None


class ApplicationStatusUpdate(BaseModel):
    status: str
    notes: str | None = None


class Application(BaseModel):
    id: str
    user_id: str
    job_id: str
    status: str
    notes: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ApplicationEvent(BaseModel):
    id: str
    application_id: str
    user_id: str
    event_type: str
    notes: str | None = None
    created_at: str | None = None
