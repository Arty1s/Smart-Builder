"use client";

import React from "react";
import MarkdownContent from "@/components/chat/MarkdownContent";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
};

export default function MessageList({ messages, pending }: { messages: ChatMessage[]; pending?: string | null }) {
  const endRef = React.useRef<HTMLDivElement | null>(null);
  React.useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length, pending]);
  return (
    <div className="flex-1 overflow-auto min-h-[12rem] py-8">
      <div className="mx-auto w-full max-w-[840px] px-4 space-y-7">
        {messages.length === 0 && (
          <p className="text-sm text-[var(--muted)]">No messages yet.</p>
        )}
        {messages.map((m) => (
          <div
            key={m.id}
            className={m.role === "user" ? "flex justify-end" : "flex justify-start"}
          >
            {m.role === "user" ? (
              <div className="max-w-[80%] rounded-2xl rounded-br-md bg-[var(--accent)] px-4 py-2.5 text-[15px] text-white shadow-[0_8px_20px_-12px_var(--accent-ring)] whitespace-pre-wrap">
                {m.content}
              </div>
            ) : (
              <div className="flex w-full gap-3">
                <div className="mt-0.5 h-8 w-8 shrink-0 overflow-hidden rounded-[10px] bg-[#0d1428] ring-1 ring-inset ring-white/10" aria-hidden="true">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src="/brand/owl-head.webp" alt="" className="mt-[3px] h-8 w-8 object-contain" />
                </div>
                <div className="min-w-0 flex-1 space-y-3 text-[15px] leading-relaxed text-[var(--text)]">
                  <MarkdownContent content={m.content} />
                </div>
              </div>
            )}
          </div>
        ))}
        {pending ? (
          <div className="flex w-full items-center gap-3" aria-live="polite">
            <div className="h-8 w-8 shrink-0 overflow-hidden rounded-[10px] bg-[#0d1428] ring-1 ring-inset ring-white/10" aria-hidden="true">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/brand/owl-head.webp" alt="" className="mt-[3px] h-8 w-8 object-contain" />
            </div>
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
        <div ref={endRef} />
      </div>
    </div>
  );
}