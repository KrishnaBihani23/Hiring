"""The chat assistant's API.

Every chat and message belongs to one user by RLS, and the service role here
repeats the user id on every query. The user id is taken from the token and is
never read from anything the model produced.

Nothing in a chat is logged: the logs carry counts and codes, never the words.
"""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

from app.chat import agent
from app.chat import tools as tool_registry
from app.chat.schemas import Chat, ChatWithMessages, SendMessage, TurnResponse
from app.core.budget import consume
from app.core.config import get_settings
from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.llm.provider import get_llm_provider

router = APIRouter(prefix="/chat", tags=["chat"])


def _chat_of(client, user_id: str, chat_id: str) -> dict:
    row = first_or_none(client.table("chats").select("*").eq("id", chat_id).eq("user_id", user_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such chat")
    return row


def _messages(client, user_id: str, chat_id: str, limit: int = 200) -> list[dict]:
    return client.table("chat_messages").select("*").eq("chat_id", chat_id) \
        .eq("user_id", user_id).order("created_at").limit(limit).execute().data or []


def _pending(client, user_id: str, chat_id: str) -> dict | None:
    return first_or_none(client.table("chat_actions").select("*").eq("chat_id", chat_id)
                         .eq("user_id", user_id).eq("status", "pending")
                         .order("created_at", desc=True))


def _save(client, user_id: str, chat_id: str, step: agent.Step, *, tokens=(0, 0)) -> dict:
    return client.table("chat_messages").insert({
        "chat_id": chat_id, "user_id": user_id, "role": step.role, "content": step.content,
        "cards": step.cards, "tool_name": step.tool_name, "tool_args": step.tool_args,
        "input_tokens": tokens[0], "output_tokens": tokens[1],
    }).execute().data[0]


@router.get("/chats", response_model=list[Chat])
def list_chats(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    return client.table("chats").select("*").eq("user_id", user_id) \
        .order("updated_at", desc=True).limit(100).execute().data or []


@router.get("/tools")
def list_tools(_: str = Depends(get_current_user_id)) -> dict:
    """What the assistant can do, and which of those ask before acting."""
    return {"tools": [{"name": tool.name, "description": tool.description,
                       "asks_first": tool.confirm}
                      for tool in tool_registry.TOOLS.values()],
            "max_steps": get_settings().chat_max_steps}


@router.get("/chats/{chat_id}", response_model=ChatWithMessages)
def get_chat(chat_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    chat = _chat_of(client, user_id, str(chat_id))
    return {**chat, "messages": _messages(client, user_id, str(chat_id)),
            "pending": _pending(client, user_id, str(chat_id))}


def _claim_message(client, settings, user_id: str) -> None:
    if not consume(client, settings, f"chat_messages:{user_id}", 1,
                   settings.chat_messages_per_user_per_day):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(f"You have sent the {settings.chat_messages_per_user_per_day} chat messages "
                    "allowed today. The rest of the app still works."))


def _start_turn(client, settings, user_id: str, payload: SendMessage) -> tuple[dict, dict]:
    """Makes or finds the chat and saves the user's message."""
    if payload.chat_id:
        chat = _chat_of(client, user_id, payload.chat_id)
    else:
        chat = client.table("chats").insert({
            "user_id": user_id, "title": payload.message.strip()[:80]}).execute().data[0]
    saved = _save(client, user_id, chat["id"],
                  agent.Step(role="user", content=payload.message.strip()))
    return chat, saved


@router.post("/messages", response_model=TurnResponse)
def send_message(payload: SendMessage, user_id: str = Depends(get_current_user_id)) -> dict:
    """Sends one message and answers it.

    Reading tools run here. A tool that changes something or spends AI money is
    written down and returned as `pending` for the user to confirm.
    """
    settings = get_settings()
    client = get_service_client()
    _claim_message(client, settings, user_id)

    provider = get_llm_provider(settings)
    chat, user_message = _start_turn(client, settings, user_id, payload)
    if provider is None:
        step = agent.Step(role="assistant",
                          content=("The assistant is not set up on this server, so I cannot answer. "
                                   "The Jobs, Matches, Companies and Applications pages all work."))
        saved = _save(client, user_id, chat["id"], step)
        return {"chat_id": chat["id"], "messages": [user_message, saved],
                "reply": step.content, "stopped": "ai_not_configured"}

    history = _messages(client, user_id, chat["id"])[:-1]
    turn = agent.run_turn(client, settings, user_id=user_id, chat_id=chat["id"],
                          message=payload.message.strip(), history=history, provider=provider)

    saved_steps = [user_message]
    for index, step in enumerate(turn.steps):
        tokens = (turn.input_tokens, turn.output_tokens) if index == 0 else (0, 0)
        saved_steps.append(_save(client, user_id, chat["id"], step, tokens=tokens))
    if turn.reply and not any(s.role == "assistant" for s in turn.steps):
        saved_steps.append(_save(client, user_id, chat["id"],
                                 agent.Step(role="assistant", content=turn.reply)))
    client.table("chats").update({"title": chat.get("title") or payload.message.strip()[:80]}) \
        .eq("id", chat["id"]).eq("user_id", user_id).execute()

    return {"chat_id": chat["id"], "messages": saved_steps, "pending": turn.pending,
            "reply": turn.reply, "stopped": turn.stopped,
            "input_tokens": turn.input_tokens, "output_tokens": turn.output_tokens}


@router.post("/messages/stream")
async def send_message_streaming(payload: SendMessage, request: Request,
                                 user_id: str = Depends(get_current_user_id)) -> StreamingResponse:
    """The same turn, sent as events so the page can show progress.

    Each line is one JSON event: `step` while the work happens, then `done`.
    Closing the connection (the stop button) ends it; the work already saved
    stays saved.
    """
    settings = get_settings()
    client = get_service_client()
    _claim_message(client, settings, user_id)
    provider = get_llm_provider(settings)
    chat, user_message = _start_turn(client, settings, user_id, payload)
    history = _messages(client, user_id, chat["id"])[:-1]

    async def events():
        yield json.dumps({"event": "started", "chat_id": chat["id"],
                          "message": user_message}) + "\n"
        if provider is None:
            step = agent.Step(role="assistant",
                              content=("The assistant is not set up on this server. The Jobs, "
                                       "Matches, Companies and Applications pages all work."))
            saved = _save(client, user_id, chat["id"], step)
            yield json.dumps({"event": "step", "message": saved}) + "\n"
            yield json.dumps({"event": "done", "stopped": "ai_not_configured"}) + "\n"
            return

        turn = agent.run_turn(client, settings, user_id=user_id, chat_id=chat["id"],
                              message=payload.message.strip(), history=history, provider=provider)
        for index, step in enumerate(turn.steps):
            if await request.is_disconnected():
                break
            tokens = (turn.input_tokens, turn.output_tokens) if index == 0 else (0, 0)
            saved = _save(client, user_id, chat["id"], step, tokens=tokens)
            yield json.dumps({"event": "step", "message": saved}) + "\n"
        if turn.reply and not any(s.role == "assistant" for s in turn.steps):
            saved = _save(client, user_id, chat["id"],
                          agent.Step(role="assistant", content=turn.reply))
            yield json.dumps({"event": "step", "message": saved}) + "\n"
        yield json.dumps({"event": "done", "chat_id": chat["id"], "pending": turn.pending,
                          "stopped": turn.stopped, "reply": turn.reply}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/actions/{action_id}/confirm", response_model=TurnResponse)
def confirm_action(action_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    """Runs an action the user agreed to. Pressing twice does it once."""
    settings = get_settings()
    client = get_service_client()
    action = first_or_none(client.table("chat_actions").select("*")
                           .eq("id", str(action_id)).eq("user_id", user_id))
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such action")
    if action["status"] != "pending":
        return {"chat_id": action["chat_id"], "messages": [], "reply": "That was already done.",
                "stopped": "already_done"}

    step = agent.run_confirmed_action(client, settings, user_id=user_id, action=action)
    saved = _save(client, user_id, action["chat_id"], step)
    return {"chat_id": action["chat_id"], "messages": [saved], "reply": step.content}


@router.post("/actions/{action_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel_action(action_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    client.table("chat_actions").update({"status": "cancelled", "decided_at": "now()"}) \
        .eq("id", str(action_id)).eq("user_id", user_id).eq("status", "pending").execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(chat_id: UUID, user_id: str = Depends(get_current_user_id)) -> Response:
    client = get_service_client()
    _chat_of(client, user_id, str(chat_id))
    client.table("chats").delete().eq("id", str(chat_id)).eq("user_id", user_id).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/chats", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_chats(user_id: str = Depends(get_current_user_id)) -> Response:
    """Removes every chat of this user, with their messages and actions."""
    client = get_service_client()
    client.table("chats").delete().eq("user_id", user_id).execute()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
