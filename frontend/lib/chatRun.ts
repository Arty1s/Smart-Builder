import type { ChatMessage } from "@/components/chat/MessageList";
import { api } from "./api";
import type { SSEMessage } from "./sse";
import type { Message } from "./types";

/** Same wording as the note the server saves, so a reopened chat reads the same. */
export const FAILED_NOTE = "This request didn't finish, so there's no answer to show. You can send it again.";

export const STAGE_ORDER = ["Understanding", "Selecting model", "Working", "Collaborating", "Verifying"];

export function stageForEvent(eventType: string): string | null {
  const t = (eventType || "").toUpperCase();
  if (t === "ANALYZING" || t === "ANALYSIS") return "Understanding";
  if (t.includes("ROUTE") || t === "ROUTING") return "Selecting model";
  if (t === "RUNNING" || t === "QUEUED" || t === "PLANNING" || t === "PLAN" || t === "ANALYZED") return "Working";
  if (t.startsWith("AGENT:")) return "Collaborating";
  if (t.includes("VALID") || t.includes("VERIF")) return "Verifying";
  return null;
}

/** The chat text an event carries: an answer, a question back, or a failure. */
export function chatText(msg: SSEMessage): string | null {
  const event = (msg.event || "").toUpperCase();
  if (event === "FAILED") return FAILED_NOTE;
  const payload = msg.data?.payload ?? msg.data;
  const text =
    event === "AGENT:TASK_COMPLETED" ? payload?.output : event === "AWAITING_CLARIFICATION" ? payload?.content : null;
  return typeof text === "string" && text.trim() ? text : null;
}

/** Add an answer to the transcript. A failure is reported by several events but shown once. */
export function addText(messages: ChatMessage[], id: string, content: string): ChatMessage[] {
  if (content === FAILED_NOTE && messages[messages.length - 1]?.content === FAILED_NOTE) return messages;
  return [...messages, { id, role: "assistant", content }];
}

/** A saved chat, plus the run still working on its last message or the run that answered it. */
export async function loadChat(conversationId: number): Promise<{ messages: ChatMessage[]; openRun: number | null; lastRun: number | null }> {
  const rows = (await api.get<Message[]>(`/conversations/${conversationId}/messages`)) || [];
  const last = rows[rows.length - 1];
  return {
    messages: rows.map((m) => ({
      id: String(m.id),
      role: (m.role as ChatMessage["role"]) || "assistant",
      content: m.content || "",
      ...(m.author_id && m.author_name ? { author: { id: m.author_id, name: m.author_name } } : {}),
    })),
    // Every finished run leaves an answer or a note after the message it belongs to.
    openRun: last?.role === "user" ? last.execution_id ?? null : null,
    lastRun: last?.role === "assistant" ? last.execution_id ?? null : null,
  };
}
