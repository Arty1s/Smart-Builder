"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { ChatMessage } from "@/components/chat/MessageList";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import Selectors from "@/components/chat/Selectors";
import UsageSummary from "@/components/chat/UsageSummary";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Conversation, Execution } from "@/lib/types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function ChatPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState("SINGLE");
  const [profile, setProfile] = useState("BALANCED");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const loadConversations = async () => {
    try {
      const list = await api.get<Conversation[]>("/conversations");
      setConversations(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (user) loadConversations();
  }, [user]);

  const newChat = async () => {
    try {
      const conv = await api.post<Conversation>("/conversations", { title: "New chat" });
      setConversations((prev) => [conv, ...prev]);
      setConversationId(conv.id);
      setMessages([]);
      setExecution(null);
    } catch {
      // ignore
    }
  };

  const selectConversation = (id: number) => {
    setConversationId(id);
    setMessages([]);
    setExecution(null);
  };

  const streamExecution = async (id: number) => {
    const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
    const res = await fetch(`${API_BASE}/executions/${id}/events`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.body) return;
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";
      for (const part of parts) {
        let eventName = "message";
        let dataStr = "";
        for (const line of part.split("\n")) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        try {
          const data = JSON.parse(dataStr);
          if (eventName === "connected") continue;
          if (eventName === "done") {
            const ex = await api.get<Execution>(`/executions/${id}`);
            setExecution(ex);
            setRunning(false);
            continue;
          }
          const content =
            typeof data.payload === "object" && data.payload !== null
              ? JSON.stringify(data.payload)
              : String(data.payload ?? "");
          setMessages((prev) => [
            ...prev,
            { id: String(data.id ?? Date.now() + Math.random()), role: "assistant", content: `${eventName}: ${content}` },
          ]);
        } catch {
          // ignore parse errors
        }
      }
    }
    setRunning(false);
  };

  const send = async () => {
    if (!prompt.trim() || running) return;
    const text = prompt.trim();
    setPrompt("");
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);

    let convId = conversationId;
    if (!convId) {
      try {
        const conv = await api.post<Conversation>("/conversations", { title: text.slice(0, 40) });
        convId = conv.id;
        setConversationId(conv.id);
        setConversations((prev) => [conv, ...prev]);
      } catch {
        // continue without conversation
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
      setMessages((prev) => [
        ...prev,
        { id: String(Date.now() + 1), role: "assistant", content: `Error: ${e instanceof Error ? e.message : "failed"}` },
      ]);
      setRunning(false);
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="flex h-[calc(100vh-3rem)] gap-4">
      <div className="w-60 shrink-0 space-y-2">
        <Button onClick={newChat} className="w-full">New chat</Button>
        <div className="space-y-1 overflow-auto max-h-[calc(100vh-6rem)]">
          {conversations.map((c) => (
            <button
              key={c.id}
              onClick={() => selectConversation(c.id)}
              className={`w-full text-left px-3 py-2 rounded-md text-sm ${conversationId === c.id ? "bg-gray-800" : "hover:bg-gray-800/50"}`}
            >
              {c.title || `Conversation ${c.id}`}
            </button>
          ))}
        </div>
      </div>
      <div className="flex-1 flex flex-col">
        <div className="flex items-center gap-2 mb-2">
          <Selectors mode={mode} profile={profile} onMode={setMode} onProfile={setProfile} />
        </div>
        <Card className="flex-1 flex flex-col overflow-hidden p-0">
          <MessageList messages={messages} />
          <div className="p-4 border-t border-gray-800">
            <PromptBar value={prompt} onChange={setPrompt} onSubmit={send} disabled={running} />
          </div>
        </Card>
      </div>
      <div className="w-64 shrink-0">
        <UsageSummary execution={execution} />
      </div>
    </div>
  );
}