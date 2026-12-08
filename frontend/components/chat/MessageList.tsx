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
    <div className="flex-1 overflow-auto space-y-3 p-4">
      {messages.length === 0 && <p className="text-gray-500 text-sm">No messages yet.</p>}
      {messages.map((m) => (
        <div key={m.id} className={`max-w-3xl ${m.role === "user" ? "ml-auto" : ""}`}>
          <div
            className={`rounded-lg px-4 py-2 text-sm ${
              m.role === "user" ? "bg-indigo-600 text-white" : "bg-gray-800 text-gray-100"
            }`}
          >
            {m.role === "assistant" ? <MarkdownContent content={m.content} /> : <span className="whitespace-pre-wrap">{m.content}</span>}
          </div>
        </div>
      ))}
    </div>
  );
}
