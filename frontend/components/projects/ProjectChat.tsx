"use client";

import React, { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { addText, chatText, loadChat, stageForEvent } from "@/lib/chatRun";
import { streamSSE } from "@/lib/sse";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import type { ChatMessage } from "@/components/chat/MessageList";
import type { Conversation, Execution } from "@/lib/types";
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
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [stage, setStage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  /** The chat on screen. Set before the parent hears of a new one, so it isn't reloaded mid-run. */
  const openRef = useRef<number | null>(null);
  const watchRef = useRef<AbortController | null>(null);
  const running = stage !== null;

  const watch = async (executionId: number) => {
    const controller = new AbortController();
    watchRef.current = controller;
    setStage("Working");
    try {
      for await (const msg of streamSSE(`/executions/${executionId}/events`, controller.signal)) {
        if (controller.signal.aborted || msg.event === "done") break;
        const next = stageForEvent(msg.event);
        if (next && next !== "Collaborating") setStage(next);
        const text = chatText(msg);
        if (text === null) continue;
        setMessages((prev) => addText(prev, `${executionId}-${msg.data?.sequence ?? prev.length}`, text));
      }
    } catch {
      if (!controller.signal.aborted) {
        setError("Connection lost. The answer will be here when you reopen this chat.");
      }
    }
    if (watchRef.current === controller) {
      watchRef.current = null;
      setStage(null);
    }
  };

  useEffect(() => {
    if (conversationId !== null && conversationId === openRef.current) return;
    openRef.current = conversationId;
    watchRef.current?.abort();
    watchRef.current = null;
    setStage(null);
    setError(null);
    setMessages([]);
    if (conversationId === null) return;
    const isCurrent = () => openRef.current === conversationId;
    setLoadingMsgs(true);
    loadChat(conversationId)
      .then(({ messages: saved, openRun }) => {
        if (!isCurrent()) return;
        setMessages(saved);
        if (openRun !== null) void watch(openRun);
      })
      .catch((e) => {
        if (isCurrent()) setError(e instanceof Error ? e.message : "Failed to load messages");
      })
      .finally(() => {
        if (isCurrent()) setLoadingMsgs(false);
      });
  }, [conversationId]);

  useEffect(
    () => () => {
      watchRef.current?.abort();
      openRef.current = null;
    },
    [],
  );

  const send = async () => {
    const text = prompt.trim();
    if (!text || running) return;
    setPrompt("");
    setError(null);
    setStage("Understanding");
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    let cid = openRef.current;
    try {
      if (cid === null) {
        const conv = await api.post<Conversation>("/conversations", {
          title: text.slice(0, 40),
          project_id: projectId,
        });
        cid = conv.id;
        openRef.current = cid;
        onConversationCreated?.(cid);
      }
      const exec = await api.post<Execution>("/executions", {
        prompt: text,
        mode: "SINGLE",
        profile: "BALANCED",
        project_id: projectId,
        conversation_id: cid,
      });
      if (openRef.current === cid) await watch(exec.id);
    } catch (e) {
      if (openRef.current !== cid) return;
      setStage(null);
      setError(e instanceof Error ? e.message : "Failed to start the task");
      setPrompt((prev) => prev || text);
    }
  };

  return (
    <div className="flex flex-col h-full min-h-0">
      {error && (
        <div role="alert" className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2 m-2">
          {error}
        </div>
      )}
      {loadingMsgs ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <MessageList messages={messages} pending={stage} />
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
