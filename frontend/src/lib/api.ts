import { supabase } from "./supabase";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL;

/** An error response from the backend, with the user-facing message the
 * server sent (the backend never puts file content in error messages). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly detail: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function messageFrom(body: unknown, status: number): { message: string; detail: unknown } {
  const detail = (body as { error?: { message?: unknown } } | null)?.error?.message;
  if (typeof detail === "string") return { message: detail, detail };
  if (detail && typeof detail === "object" && typeof (detail as { message?: unknown }).message === "string") {
    return { message: (detail as { message: string }).message, detail };
  }
  if (status === 401) return { message: "Your session has ended. Please sign in again.", detail };
  return { message: `Request failed (${status}).`, detail };
}

/** Calls the backend with the current Supabase access token attached.
 * Throws ApiError on a non-2xx response. */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const {
    data: { session },
  } = await supabase.auth.getSession();

  const headers = new Headers(init.headers);
  if (session?.access_token) {
    headers.set("Authorization", `Bearer ${session.access_token}`);
  }
  if (init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check your connection and try again.", null);
  }
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    const { message, detail } = messageFrom(body, response.status);
    throw new ApiError(response.status, message, detail);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

/** Downloads a file from the backend with the current token attached.
 * Used for approved documents, which are served as attachments. */
export async function apiFetchBlob(path: string): Promise<Blob> {
  const {
    data: { session },
  } = await supabase.auth.getSession();

  const headers = new Headers();
  if (session?.access_token) {
    headers.set("Authorization", `Bearer ${session.access_token}`);
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { headers });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check your connection and try again.", null);
  }
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    const { message, detail } = messageFrom(body, response.status);
    throw new ApiError(response.status, message, detail);
  }
  return await response.blob();
}

/** Reads a newline-delimited JSON stream from the backend.
 *
 * Used by chat so progress appears as it happens. `signal` is the stop button:
 * aborting ends the request, and whatever the server already saved stays saved.
 */
export async function apiStream(
  path: string,
  body: unknown,
  onEvent: (event: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const {
    data: { session },
  } = await supabase.auth.getSession();

  const headers = new Headers({ "Content-Type": "application/json" });
  if (session?.access_token) headers.set("Authorization", `Bearer ${session.access_token}`);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST", headers, body: JSON.stringify(body), signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "Could not reach the server. Check your connection and try again.", null);
  }
  if (!response.ok || !response.body) {
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
    const { message, detail } = messageFrom(parsed, response.status);
    throw new ApiError(response.status, message, detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.trim()) continue;
      try {
        onEvent(JSON.parse(line) as Record<string, unknown>);
      } catch {
        // A partial line is harmless; the next read completes it.
      }
    }
  }
}
