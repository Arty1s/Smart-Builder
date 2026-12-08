"use client";

import React from "react";
import MarkdownContent from "@/components/chat/MarkdownContent";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
};

export default function MessageList({ messages }: { messages: ChatMessage[] }) {
  return (
    <div className="flex-1 overflow-auto min-h-[12rem] py-6">
      <div className="mx-auto w-full max-w-[840px] px-4 space-y-6">
        {messages.length === 0 && (
          <p className="text-sm text-[var(--muted)]">No messages yet.</p>
        )}
        {messages.map((m) => (
          <div
            key={m.id}
            className={m.role === "user" ? "flex justify-end" : "flex justify-start"}
          >
            {m.role === "user" ? (
              <div className="max-w-[80%] rounded-2xl border border-[var(--border)] bg-[var(--panel)] px-4 py-2.5 text-sm text-[var(--text)] whitespace-pre-wrap">
                {m.content}
              </div>
            ) : (
              <div className="w-full space-y-3 text-[15px] leading-relaxed text-[var(--text)]">
                <MarkdownContent content={m.content} />
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}