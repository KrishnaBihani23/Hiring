from pydantic import BaseModel


class Resume(BaseModel):
    id: str
    user_id: str
    file_path: str
    file_name: str
    content_type: str | None = None
    is_primary: bool = False
    created_at: str | None = None
