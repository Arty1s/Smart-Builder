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

const LIVE_EVERY_MS = 6000;

export default function ProjectChat({
  projectId,
  conversationId,
  onConversationCreated,
  readOnly = false,
  live = false,
  myId,
  onMessages,
  empty,
}: {
  projectId: number;
  conversationId: number | null;
  onConversationCreated?: (id: number) => void;
  /** This person can read the project but not write in it. */
  readOnly?: boolean;
  /** Other people work here too, so look for what they add. */
  live?: boolean;
  myId?: number;
  onMessages?: (messages: ChatMessage[]) => void;
  /** Shown above the message box before a chat has started. */
  empty?: React.ReactNode;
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

  useEffect(() => {
    onMessages?.(messages);
  }, [messages, onMessages]);

  // What collaborators write shows up within a few seconds.
  useEffect(() => {
    if (!live || conversationId === null || running) return;
    let busy = false;
    const timer = setInterval(async () => {
      if (busy || document.visibilityState !== "visible") return;
      busy = true;
      try {
        const { messages: saved, openRun } = await loadChat(conversationId);
        // Ignore it if the chat was switched or a run started in the meantime.
        if (openRef.current !== conversationId || watchRef.current) return;
        setMessages((prev) => (saved.length > prev.length ? saved : prev));
        if (openRun !== null) void watch(openRun);
      } catch {
        // The next round tries again.
      } finally {
        busy = false;
      }
    }, LIVE_EVERY_MS);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, conversationId, running]);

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

  const alert = error ? (
    <div role="alert" className="mb-2 rounded-xl border border-[var(--danger)] px-3 py-2 text-sm text-[var(--danger)]">
      {error}
    </div>
  ) : null;
  const composer = readOnly ? (
    <p className="text-center text-[13px] text-[var(--muted)]">You can read this project. Ask its owner if you need to edit it.</p>
  ) : (
    <PromptBar
      value={prompt}
      onChange={setPrompt}
      onSubmit={send}
      disabled={running}
      running={running}
      placeholder="Ask anything about this project..."
    />
  );

  if (empty && !loadingMsgs && !running && messages.length === 0) {
    return (
      <div className="flex min-h-0 flex-1 flex-col justify-center overflow-auto px-4 py-10">
        <div className="mx-auto w-full max-w-[760px] space-y-7">
          {empty}
          <div>
            {alert}
            {composer}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {loadingMsgs ? (
        <div className="flex flex-1 justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <MessageList messages={messages} pending={stage} myId={myId} />
      )}
      <div className="mx-auto w-full max-w-[880px] px-4 pb-4 pt-2">
        {alert}
        {composer}
      </div>
    </div>
  );
}
