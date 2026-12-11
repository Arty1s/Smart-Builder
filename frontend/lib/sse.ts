import { getToken, ApiError } from "./api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type SSEMessage = { event: string; data: any; id?: string };

function parseLastEventIdArg(arg: unknown): string | undefined {
  if (arg == null) return undefined;
  if (typeof arg === "string") return arg || undefined;
  if (typeof arg === "number") return String(arg);
  if (typeof arg === "object") {
    const o = arg as { lastEventId?: unknown; signal?: unknown };
    if (o.lastEventId != null) return String(o.lastEventId);
  }
  return undefined;
}

function parseSignalArg(arg: unknown): AbortSignal | undefined {
  if (!arg) return undefined;
  if (typeof arg === "object" && "aborted" in (arg as any)) return arg as AbortSignal;
  if (typeof arg === "object") {
    const o = arg as { signal?: AbortSignal };
    return o.signal;
  }
  return undefined;
}

export async function* streamSSE(
  path: string,
  signalOrOptions?: AbortSignal | { signal?: AbortSignal; lastEventId?: string | number | null },
  lastEventIdArg?: string | number | null
): AsyncGenerator<SSEMessage, void, unknown> {
  const signal = parseSignalArg(signalOrOptions);
  const lastEventId =
    parseLastEventIdArg(lastEventIdArg) ?? parseLastEventIdArg(signalOrOptions);

  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (lastEventId) headers["Last-Event-ID"] = lastEventId;

  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    headers,
    signal,
  });

  if (res.status === 401) {
    try {
      // trigger re-login flow
      if (typeof window !== "undefined") {
        const p = window.location.pathname || "/";
        const isPublic =
          p === "/" || p.startsWith("/pricing") || p.startsWith("/faq") || p.startsWith("/login");
        if (!isPublic) {
          try { window.location.replace("/login"); } catch { /* ignore */ }
        }
      }
    } catch {
      // ignore
    }
    throw new ApiError("Unauthorized", 401);
  }

  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(text || `HTTP ${res.status}`, res.status);
  }
  if (!res.body) throw new Error("No response body");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let currentId: string | undefined;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // Normalize CRLF so both "\n\n" and "\r\n\r\n" frame separators work
    // (sse-starlette emits CRLF frames).
    buffer = buffer.replace(/\r\n/g, "\n");
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      let eventName = "message";
      const dataLines: string[] = [];
      let id: string | undefined;
      for (const rawLine of part.split("\n")) {
        const line = rawLine.replace(/\r$/, "");
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        else if (line.startsWith("data:")) {
          let v = line.slice(5);
          if (v.startsWith(" ")) v = v.slice(1);
          dataLines.push(v);
        } else if (line.startsWith("id:")) {
          id = line.slice(3).trim();
          currentId = id;
        }
      }
      const dataStr = dataLines.join("\n");
      if (!dataStr && !id) continue;
      const msgId = id ?? currentId;
      let data: any = dataStr;
      if (dataStr) {
        try {
          data = JSON.parse(dataStr);
        } catch {
          data = dataStr;
        }
      }
      yield { event: eventName, data, id: msgId };
    }
  }
}

export function sseEventKey(msg: SSEMessage): string | null {
  const seq = (msg.data && (msg.data.sequence ?? msg.data.id)) ?? undefined;
  if (seq != null) return `${msg.event}:${seq}`;
  // Fallback for unsequenced events: dedupe by payload identity
  try {
    return `${msg.event}:${JSON.stringify(msg.data?.payload ?? msg.data ?? "")}`;
  } catch {
    return `${msg.event}:${String(msg.data)}`;
  }
}

export function isDuplicateSSE(seen: Set<string>, msg: SSEMessage): boolean {
  const key = sseEventKey(msg);
  if (key == null) return false;
  return seen.has(key);
}

export function markSeenSSE(seen: Set<string>, msg: SSEMessage): void {
  const key = sseEventKey(msg);
  if (key != null) seen.add(key);
}

export async function consumeSSE(
  path: string,
  onMessage: (msg: SSEMessage) => void,
  options?: { signal?: AbortSignal; onError?: (err: unknown) => void; onDone?: () => void; lastEventId?: string | number | null }
): Promise<void> {
  let doneCalled = false;
  const callDone = () => {
    if (doneCalled) return;
    doneCalled = true;
    options?.onDone?.();
  };
  try {
    for await (const msg of streamSSE(path, options?.signal ?? undefined, options?.lastEventId ?? undefined)) {
      onMessage(msg);
      if (msg.event === "done") {
        callDone();
      }
    }
    callDone();
  } catch (err) {
    options?.onError?.(err);
    throw err;
  }
}