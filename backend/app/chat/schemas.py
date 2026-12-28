from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    id: str
    chat_id: str
    user_id: str
    role: Literal["user", "assistant", "tool", "system"]
    content: str = ""
    """Rows from the database, shown as cards. Never built from model text."""
    cards: list[dict] = []
    tool_name: str | None = None
    tool_args: dict | None = None
    created_at: str | None = None


class PendingAction(BaseModel):
    """Something the assistant proposed. It runs only when the user confirms."""

    id: str
    chat_id: str
    tool_name: str
    arguments: dict = {}
    summary: str
    status: str = "pending"
    created_at: str | None = None


class Chat(BaseModel):
    id: str
    user_id: str
    title: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ChatWithMessages(Chat):
    messages: list[ChatMessage] = []
    pending: PendingAction | None = None


class SendMessage(BaseModel):
    chat_id: str | None = None
    message: str = Field(min_length=1, max_length=1000)


class TurnResponse(BaseModel):
    chat_id: str
    messages: list[ChatMessage] = []
    pending: PendingAction | None = None
    reply: str = ""
    stopped: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
