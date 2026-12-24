from pydantic import BaseModel


class JobMatch(BaseModel):
    id: str
    user_id: str
    job_id: str
    score: float | None = None
    created_at: str | None = None
