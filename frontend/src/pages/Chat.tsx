import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import { EmptyState } from "../components/EmptyState";

interface ChatStatus {
  available: boolean;
  message: string;
}

export function Chat() {
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<ChatStatus>("/chat/status")
      .then(setStatus)
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) {
    return <p className="text-sm text-red-600">Could not load chat: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Chat</h1>
      <EmptyState
        title="Chat isn't built yet"
        description={status?.message ?? "Loading..."}
      />
    </div>
  );
}
