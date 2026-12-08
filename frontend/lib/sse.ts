import { getToken, ApiError } from "./api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type SSEMessage = { event: string; data: any };

export async function* streamSSE(
  path: string,
  signal?: AbortSignal
): AsyncGenerator<SSEMessage, void, unknown> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    headers,
    signal,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(text || `HTTP ${res.status}`, res.status);
  }
  if (!res.body) throw new Error("No response body");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      let eventName = "message";
      let dataStr = "";
      for (const line of part.split("\n")) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
      }
      if (!dataStr) continue;
      try {
        yield { event: eventName, data: JSON.parse(dataStr) };
      } catch {
        yield { event: eventName, data: dataStr };
      }
    }
  }
}

export async function consumeSSE(
  path: string,
  onMessage: (msg: SSEMessage) => void,
  options?: { signal?: AbortSignal; onError?: (err: unknown) => void; onDone?: () => void }
): Promise<void> {
  try {
    for await (const msg of streamSSE(path, options?.signal)) {
      onMessage(msg);
      if (msg.event === "done") {
        options?.onDone?.();
      }
    }
    options?.onDone?.();
  } catch (err) {
    options?.onError?.(err);
    throw err;
  }
}
