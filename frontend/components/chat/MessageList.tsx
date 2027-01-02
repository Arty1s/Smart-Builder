"use client";

import React from "react";
import MarkdownContent from "@/components/chat/MarkdownContent";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  /** Who sent it, in a project several people work in. */
  author?: { id: number; name: string };
};

export default function MessageList({
  messages,
  pending,
  footer,
  myId,
  startAtTop = false,
}: {
  messages: ChatMessage[];
  pending?: string | null;
  /** Sits under the last message: live progress, then the receipt. */
  footer?: React.ReactNode;
  /** Names are shown on messages from anyone else. */
  myId?: number;
  /** A shared chat is read from its beginning. */
  startAtTop?: boolean;
}) {
  const endRef = React.useRef<HTMLDivElement | null>(null);
  React.useEffect(() => {
    if (startAtTop) return;
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length, pending, startAtTop]);
  // The receipt arrives after the answer. Follow it only if the reader is already at the end.
  const scrollerRef = React.useRef<HTMLDivElement | null>(null);
  const contentRef = React.useRef<HTMLDivElement | null>(null);
  React.useEffect(() => {
    const box = scrollerRef.current;
    if (startAtTop || !box || !contentRef.current || typeof ResizeObserver === "undefined") return;
    let atEnd = true;
    const onScroll = () => {
      atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    };
    const ro = new ResizeObserver(() => {
      if (atEnd) box.scrollTop = box.scrollHeight;
    });
    ro.observe(contentRef.current);
    box.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      ro.disconnect();
      box.removeEventListener("scroll", onScroll);
    };
  }, [startAtTop]);
  return (
    <div ref={scrollerRef} className="flex-1 overflow-auto min-h-[12rem] py-8">
      <div ref={contentRef} className="mx-auto w-full max-w-[840px] px-4 space-y-7">
        {messages.length === 0 && (
          <p className="text-sm text-[var(--muted)]">No messages yet.</p>
        )}
        {messages.map((m) => (
          <div
            key={m.id}
            className={m.role === "user" ? "flex flex-col items-end" : "flex justify-start"}
          >
            {m.author && myId !== undefined && m.author.id !== myId ? (
              <div className="mb-1 px-1 text-[12px] text-[var(--muted)]">{m.author.name}</div>
            ) : null}
            {m.role === "user" ? (
              <div className="max-w-[80%] rounded-2xl bubble-user rounded-br-md bg-[var(--accent)] px-4 py-2.5 text-[15px] text-white whitespace-pre-wrap">
                {m.content}
              </div>
            ) : (
              <div className="w-full min-w-0 space-y-3 text-[15px] leading-relaxed text-[var(--text)]">
                <MarkdownContent content={m.content} />
              </div>
            )}
          </div>
        ))}
        {pending ? (
          <div className="flex w-full items-center" aria-live="polite">
            <div className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-[13px] text-[var(--text-secondary)]">
              <span className="flex gap-1" aria-hidden="true">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[var(--accent)] [animation-delay:-0.3s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[var(--accent)] [animation-delay:-0.15s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[var(--accent)]" />
              </span>
              {pending}…
            </div>
          </div>
        ) : null}
        {footer}
        <div ref={endRef} />
      </div>
    </div>
  );
}