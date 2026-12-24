from pydantic import BaseModel


class GeneratedDocument(BaseModel):
    id: str
    user_id: str
    document_type: str
    title: str | None = None
    file_path: str | None = None
    created_at: str | None = None
