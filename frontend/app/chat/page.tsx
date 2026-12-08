"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { streamSSE } from "@/lib/sse";
import type { ChatMessage } from "@/components/chat/MessageList";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import Selectors from "@/components/chat/Selectors";
import UsageSummary from "@/components/chat/UsageSummary";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import type { Conversation, Execution, Message } from "@/lib/types";

export default function ChatPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState("SINGLE");
  const [profile, setProfile] = useState("BALANCED");
  const [routingPolicy, setRoutingPolicy] = useState("AUTOMATIC");
  const [manualModel, setManualModel] = useState("");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editingConv, setEditingConv] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const lastUserPromptRef = useRef<string>("");

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const loadConversations = async () => {
    try {
      const list = await api.get<Conversation[]>("/conversations");
      setConversations(list);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load conversations");
    }
  };

  useEffect(() => {
    if (user) loadConversations();
  }, [user]);

  const loadMessages = async (id: number) => {
    try {
      const msgs = await api.get<Message[]>(`/conversations/${id}/messages`);
      setMessages(
        msgs.map((m) => ({
          id: String(m.id),
          role: (m.role as ChatMessage["role"]) || "assistant",
          content: m.content || "",
        }))
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load messages");
    }
  };

  const newChat = async () => {
    try {
      const conv = await api.post<Conversation>("/conversations", { title: "New chat" });
      setConversations((prev) => [conv, ...prev]);
      setConversationId(conv.id);
      setMessages([]);
      setExecution(null);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create conversation");
    }
  };

  const selectConversation = (id: number) => {
    setConversationId(id);
    setExecution(null);
    setError(null);
    loadMessages(id);
  };

  const renameConversation = async (id: number) => {
    const title = editTitle.trim();
    if (!title) {
      setEditingConv(null);
      return;
    }
    try {
      await api.patch(`/conversations/${id}`, { title });
      setEditingConv(null);
      loadConversations();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to rename conversation");
    }
  };

  const deleteConversation = async (id: number) => {
    try {
      await api.delete(`/conversations/${id}`);
      if (conversationId === id) {
        setConversationId(null);
        setMessages([]);
        setExecution(null);
      }
      loadConversations();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete conversation");
    }
  };

  const streamExecution = async (id: number) => {
    setRunning(true);
    setError(null);
    const seen = new Set<string>();
    const controller = new AbortController();
    abortRef.current = controller;
    let done = false;
    let attempt = 0;
    while (!done && attempt < 5 && !controller.signal.aborted) {
      try {
        for await (const msg of streamSSE(`/executions/${id}/events`, controller.signal)) {
          if (msg.event === "connected") continue;
          if (msg.event === "done") {
            try {
              const ex = await api.get<Execution>(`/executions/${id}`);
              setExecution(ex);
            } catch {
              // ignore
            }
            done = true;
            break;
          }
          const seq = msg.data?.sequence ?? msg.data?.id;
          const key = `${msg.event}:${seq ?? ""}`;
          if (seq != null && seen.has(key)) continue;
          if (seq != null) seen.add(key);

          const payload = msg.data?.payload ?? msg.data;
          let content = "";
          if (payload && typeof payload === "object") {
            if (typeof payload.output === "string") content = payload.output;
            else if (typeof payload.content === "string") content = payload.content;
            else if (typeof payload.result === "string") content = payload.result;
            else content = JSON.stringify(payload);
          } else {
            content = String(payload ?? "");
          }
          setMessages((prev) => [
            ...prev,
            {
              id: `${id}-${seq ?? Date.now()}-${Math.random()}`,
              role: "assistant",
              content: `${msg.event}: ${content}`,
            },
          ]);
        }
        if (done) break;
        attempt++;
        await new Promise((r) => setTimeout(r, 1000));
      } catch (e) {
        if (controller.signal.aborted) break;
        attempt++;
        if ((e as any)?.status === 0) {
          setError("Offline or network error while streaming. Retrying...");
        } else {
          setError(e instanceof Error ? e.message : "Streaming failed");
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    setRunning(false);
    abortRef.current = null;
  };

  const send = async () => {
    if (!prompt.trim() || running) return;
    const text = prompt.trim();
    lastUserPromptRef.current = text;
    setPrompt("");
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);

    let convId = conversationId;
    if (!convId) {
      try {
        const conv = await api.post<Conversation>("/conversations", { title: text.slice(0, 40) });
        convId = conv.id;
        setConversationId(conv.id);
        setConversations((prev) => [conv, ...prev]);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to create conversation");
      }
    }

    setRunning(true);
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: text,
        mode,
        profile,
        conversation_id: convId,
      });
      setExecution(exec);
      await streamExecution(exec.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start execution");
      setRunning(false);
    }
  };

  const cancel = async () => {
    if (!execution) return;
    abortRef.current?.abort();
    try {
      await api.post(`/executions/${execution.id}/cancel`);
      const ex = await api.get<Execution>(`/executions/${execution.id}`);
      setExecution(ex);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cancel failed");
    } finally {
      setRunning(false);
    }
  };

  const retry = async () => {
    const text = lastUserPromptRef.current;
    if (!text) return;
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);
    setRunning(true);
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: text,
        mode,
        profile,
        conversation_id: conversationId,
      });
      setExecution(exec);
      await streamExecution(exec.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retry failed");
      setRunning(false);
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="flex h-[calc(100vh-3rem)] gap-4">
      <div className="w-64 shrink-0 space-y-2">
        <Button onClick={newChat} className="w-full">New chat</Button>
        <div className="space-y-1 overflow-auto max-h-[calc(100vh-6rem)]">
          {conversations.map((c) => (
            <div key={c.id} className="flex items-center gap-1">
              {editingConv === c.id ? (
                <>
                  <Input
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="flex-1"
                  />
                  <Button onClick={() => renameConversation(c.id)}>Save</Button>
                  <Button variant="secondary" onClick={() => setEditingConv(null)}>X</Button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => selectConversation(c.id)}
                    className={`flex-1 text-left px-3 py-2 rounded-md text-sm truncate ${
                      conversationId === c.id ? "bg-gray-800" : "hover:bg-gray-800/50"
                    }`}
                  >
                    {c.title || `Conversation ${c.id}`}
                  </button>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      setEditingConv(c.id);
                      setEditTitle(c.title || "");
                    }}
                  >
                    Rename
                  </Button>
                  <Button variant="danger" onClick={() => deleteConversation(c.id)}>
                    Del
                  </Button>
                </>
              )}
            </div>
          ))}
        </div>
        <p className="text-xs text-gray-500 px-1">
          Attachments are not supported by the current conversation API (documented gap).
        </p>
      </div>
      <div className="flex-1 flex flex-col">
        <div className="flex items-center gap-2 mb-2 flex-wrap">
          <Selectors
            mode={mode}
            profile={profile}
            routingPolicy={routingPolicy}
            manualModel={manualModel}
            onMode={setMode}
            onProfile={setProfile}
            onRoutingPolicy={setRoutingPolicy}
            onManualModel={setManualModel}
          />
        </div>
        {error && (
          <div className="mb-2 text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">
            {error}
          </div>
        )}
        <Card className="flex-1 flex flex-col overflow-hidden p-0">
          <MessageList messages={messages} />
          <div className="p-4 border-t border-gray-800 flex gap-2">
            <div className="flex-1">
              <PromptBar value={prompt} onChange={setPrompt} onSubmit={send} disabled={running} />
            </div>
            {running && (
              <Button variant="danger" onClick={cancel}>
                Cancel
              </Button>
            )}
            {!running && messages.length > 0 && (
              <Button variant="secondary" onClick={retry}>
                Retry
              </Button>
            )}
          </div>
        </Card>
      </div>
      <div className="w-64 shrink-0">
        <UsageSummary execution={execution} />
        {execution && (
          <div className="mt-2">
            <Button variant="secondary" className="w-full" onClick={retry}>
              Regenerate
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
