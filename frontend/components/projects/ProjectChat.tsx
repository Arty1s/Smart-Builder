"use client";

import React, { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import type { ChatMessage } from "@/components/chat/MessageList";
import type { Conversation, Execution, Message } from "@/lib/types";
import Button from "@/components/ui/Button";
import Spinner from "@/components/ui/Spinner";

export default function ProjectChat({
  projectId,
  conversationId,
  onConversationCreated,
}: {
  projectId: number;
  conversationId: number | null;
  onConversationCreated?: (id: number) => void;
}) {
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [convId, setConvId] = useState<number | null>(conversationId);
  const [loadingMsgs, setLoadingMsgs] = useState(false);

  useEffect(() => {
    setConvId(conversationId);
  }, [conversationId]);

  useEffect(() => {
    if (!convId) {
      setMessages([]);
      return;
    }
    let cancelled = false;
    (async () => {
      setLoadingMsgs(true);
      try {
        const msgs = await api.get<Message[]>(`/conversations/${convId}/messages`);
        if (cancelled) return;
        setMessages(
          (msgs || []).map((m) => ({
            id: String(m.id),
            role: (m.role as ChatMessage["role"]) || "assistant",
            content: m.content || "",
          }))
        );
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to load messages");
      } finally {
        if (!cancelled) setLoadingMsgs(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [convId]);

  const send = async () => {
    if (!prompt.trim() || running) return;
    const text = prompt.trim();
    setPrompt("");
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);

    let cid = convId;
    if (!cid) {
      try {
        const conv = await api.post<Conversation>("/conversations", {
          title: text.slice(0, 40),
          project_id: projectId,
        });
        cid = conv.id;
        setConvId(conv.id);
        onConversationCreated?.(conv.id);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to create conversation");
        return;
      }
    }

    setRunning(true);
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: text,
        mode: "SINGLE",
        profile: "BALANCED",
        conversation_id: cid,
        metadata: { project_id: projectId },
      });
      // stream not strictly necessary; fetch final? We'll just show queued message
      setMessages((prev) => [
        ...prev,
        { id: `${exec.id}`, role: "assistant", content: `Started execution #${exec.id}` },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start execution");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="flex flex-col h-full min-h-0">
      {error && (
        <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2 m-2">
          {error}
        </div>
      )}
      {loadingMsgs ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <MessageList messages={messages} />
      )}
      <div className="border-t border-[var(--border)] p-3">
        <PromptBar
          value={prompt}
          onChange={setPrompt}
          onSubmit={send}
          disabled={running}
          running={running}
          placeholder="Ask anything about this project..."
        />
      </div>
    </div>
  );
}