import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, apiStream } from "../lib/api";
import type { Chat as ChatRow, ChatMessage, ChatWithMessages, PendingAction } from "../lib/types";
import { ChatCards } from "../components/chat/ChatCards";

const EXAMPLES = [
  "Find AI internships in Pune",
  "Find small software companies in Baner with HR email",
  "Show my pending applications",
  "Pune me fresher python jobs dikhao",
];

export function Chat() {
  const [chats, setChats] = useState<ChatRow[]>([]);
  const [chatId, setChatId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stopper = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  const loadChats = useCallback(async () => {
    try {
      setChats(await apiFetch<ChatRow[]>("/chat/chats"));
    } catch {
      setChats([]);
    }
  }, []);

  useEffect(() => {
    void loadChats();
  }, [loadChats]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages, pending]);

  async function openChat(id: string) {
    const chat = await apiFetch<ChatWithMessages>(`/chat/chats/${id}`);
    setChatId(chat.id);
    setMessages(chat.messages);
    setPending(chat.pending);
  }

  function startNew() {
    setChatId(null);
    setMessages([]);
    setPending(null);
    setError(null);
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError(null);
    setPending(null);
    setDraft("");
    const controller = new AbortController();
    stopper.current = controller;
    try {
      await apiStream(
        "/chat/messages/stream",
        { chat_id: chatId, message },
        (event) => {
          if (event.event === "started") {
            setChatId(event.chat_id as string);
            setMessages((list) => [...list, event.message as ChatMessage]);
          } else if (event.event === "step") {
            setMessages((list) => [...list, event.message as ChatMessage]);
          } else if (event.event === "done") {
            setPending((event.pending as PendingAction) ?? null);
            if (event.stopped && event.stopped !== "max_steps") {
              setError(String(event.reply ?? "The assistant stopped early."));
            }
          }
        },
        controller.signal,
      );
      await loadChats();
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        setError("Stopped. Anything already done was saved.");
      } else {
        setError((err as Error).message);
      }
    } finally {
      stopper.current = null;
      setBusy(false);
    }
  }

  async function confirm() {
    if (!pending || confirming) return;
    setConfirming(true);
    try {
      const done = await apiFetch<{ messages: ChatMessage[] }>(
        `/chat/actions/${pending.id}/confirm`,
        { method: "POST" },
      );
      setMessages((list) => [...list, ...done.messages]);
      setPending(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setConfirming(false);
    }
  }

  async function cancel() {
    if (!pending) return;
    await apiFetch(`/chat/actions/${pending.id}/cancel`, { method: "POST" });
    setPending(null);
  }

  async function deleteOne(id: string) {
    if (!window.confirm("Delete this chat?")) return;
    await apiFetch(`/chat/chats/${id}`, { method: "DELETE" });
    if (chatId === id) startNew();
    await loadChats();
  }

  async function deleteAll() {
    if (!window.confirm("Delete every chat? This cannot be undone.")) return;
    await apiFetch("/chat/chats", { method: "DELETE" });
    startNew();
    await loadChats();
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
      <aside className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-2xl font-semibold text-slate-900">Chat</h1>
          <button type="button" className="rounded bg-blue-700 px-2 py-1 text-xs font-medium text-white"
                  onClick={startNew}>
            New
          </button>
        </div>
        {chats.length > 0 && (
          <>
            <ul className="space-y-1" data-testid="chat-list">
              {chats.map((chat) => (
                <li key={chat.id} className="flex items-center justify-between gap-1">
                  <button type="button"
                          className={`min-w-0 flex-1 truncate rounded px-2 py-1 text-left text-sm hover:bg-slate-100 ${chat.id === chatId ? "bg-slate-100 font-medium" : ""}`}
                          onClick={() => void openChat(chat.id)}>
                    {chat.title ?? "Chat"}
                  </button>
                  <button type="button" className="text-xs text-red-700 hover:underline"
                          aria-label={`Delete chat ${chat.title ?? ""}`}
                          onClick={() => void deleteOne(chat.id)}>
                    Delete
                  </button>
                </li>
              ))}
            </ul>
            <button type="button" className="text-xs text-red-700 hover:underline" onClick={deleteAll}>
              Delete all chats
            </button>
          </>
        )}
      </aside>

      <section className="space-y-3">
        <p className="text-sm text-slate-600">
          Ask about jobs, companies, your matches, your documents or your applications. Everything
          shown comes from your own data. The assistant asks before it changes anything.
        </p>

        {messages.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((example) => (
              <button key={example} type="button" disabled={busy}
                      className="rounded border border-slate-300 px-2 py-1 text-xs hover:bg-slate-50 disabled:opacity-60"
                      onClick={() => void send(example)}>
                {example}
              </button>
            ))}
          </div>
        )}

        <ul className="space-y-3" data-testid="chat-messages">
          {messages.filter((m) => m.role !== "system").map((message) => (
            <li key={message.id}
                className={message.role === "user" ? "text-right" : ""}
                data-testid={`chat-${message.role}`}>
              {message.content && (
                <p className={`inline-block max-w-[48rem] whitespace-pre-wrap rounded px-3 py-2 text-sm ${
                  message.role === "user" ? "bg-blue-700 text-white" : "bg-slate-100 text-slate-900"}`}>
                  {message.content}
                </p>
              )}
              {message.role !== "user" && <ChatCards cards={message.cards} />}
            </li>
          ))}
          <div ref={bottom} />
        </ul>

        {pending && (
          <div className="space-y-2 rounded border border-amber-300 bg-amber-50 p-3 text-sm"
               data-testid="chat-confirm">
            <p className="font-medium text-amber-900">Before I do this</p>
            <p className="text-amber-900">{pending.summary}</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={confirming}
                      className="rounded bg-amber-700 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
                      onClick={confirm}>
                {confirming ? "Working..." : "Yes, do it"}
              </button>
              <button type="button" className="text-sm text-slate-600 hover:underline" onClick={cancel}>
                No
              </button>
            </div>
          </div>
        )}

        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void send(draft); }}>
          <input className="flex-1 rounded border border-slate-300 px-3 py-2 text-sm"
                 value={draft} maxLength={1000} disabled={busy}
                 aria-label="Message"
                 placeholder="Ask something, in English or Hinglish"
                 onChange={(e) => setDraft(e.target.value)} />
          {busy ? (
            <button type="button"
                    className="rounded border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50"
                    onClick={() => stopper.current?.abort()}>
              Stop
            </button>
          ) : (
            <button type="submit"
                    className="rounded bg-blue-700 px-3 py-2 text-sm font-medium text-white hover:bg-blue-800">
              Send
            </button>
          )}
        </form>
      </section>
    </div>
  );
}
