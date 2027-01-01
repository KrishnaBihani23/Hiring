from typing import Literal

from pydantic import BaseModel, Field, field_validator

DocumentKind = Literal["resume", "cover_letter", "answers"]


class DocumentBlock(BaseModel):
    """One line, with where it came from.

    `origin` is code (copied from the profile), reworded (by the model, checked
    against its source item), original (the item's own words, used when a
    rewording was rejected) or user (written by the person themselves).
    """

    text: str = Field(max_length=2000)
    item_id: str | None = None
    category: str | None = None
    origin: Literal["code", "reworded", "original", "user"] = "code"
    editable: bool = True
    section: str | None = None


class RejectedLine(BaseModel):
    text: str
    item_id: str | None = None
    reasons: list[str] = []


class MissingSkill(BaseModel):
    name: str
    source_text: str | None = None
    kind: str | None = None


class DocumentQuestion(BaseModel):
    key: str
    question: str
    answer: str = ""
    item_ids: list[str] = []
    origin: str = "needs_user"


class UserInput(BaseModel):
    key: str
    question: str
    answer: str = ""


class EmailDraft(BaseModel):
    to: str
    subject: str
    body: str
    source_url: str | None = None
    note: str | None = None


class GeneratedDocument(BaseModel):
    id: str
    user_id: str
    document_type: str
    title: str | None = None
    job_id: str | None = None
    job_title: str | None = None
    company_name: str | None = None
    status: Literal["draft", "approved"] = "draft"
    blocks: list[DocumentBlock] = []
    questions: list[DocumentQuestion] = []
    missing_skills: list[MissingSkill] = []
    rejected_lines: list[RejectedLine] = []
    needs_user_input: list[UserInput] = []
    advice: list[str] = []
    hr_email: str | None = None
    email_draft: EmailDraft | None = None
    source_resume_id: str | None = None
    llm_model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    approved_at: str | None = None
    docx_path: str | None = None
    pdf_path: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class CreateDocument(BaseModel):
    job_id: str
    document_type: DocumentKind = "resume"


class UpdateDocument(BaseModel):
    """The user's own edits. Anything they write is marked as theirs."""

    blocks: list[DocumentBlock] | None = None
    questions: list[DocumentQuestion] | None = None
    needs_user_input: list[UserInput] | None = None

    @field_validator("blocks")
    @classmethod
    def not_too_many(cls, value):
        if value is not None and len(value) > 200:
            raise ValueError("That is too many lines for one document.")
        return value
