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
import WelcomeState from "@/components/chat/WelcomeState";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import type { Conversation, Execution, Message, Project } from "@/lib/types";

export default function ChatPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState("SINGLE");
  const [profile, setProfile] = useState("BALANCED");
  const [routingPolicy, setRoutingPolicy] = useState("auto");
  const [manualModel, setManualModel] = useState("");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stage, setStage] = useState<string | null>(null);
  const [editingConv, setEditingConv] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [search, setSearch] = useState("");
  const [attachments, setAttachments] = useState<File[]>([]);
  const [attachmentErrors, setAttachmentErrors] = useState<string[]>([]);
  const [researchEnabled, setResearchEnabled] = useState(false);
  const [toolsEnabled, setToolsEnabled] = useState(false);
  const [moveTarget, setMoveTarget] = useState<Record<number, string>>({});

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

  const loadProjects = async () => {
    try {
      const list = await api.get<Project[]>("/projects");
      setProjects(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (user) {
      loadConversations();
      loadProjects();
    }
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
      setStage(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create conversation");
    }
  };

  const selectConversation = (id: number) => {
    setConversationId(id);
    setExecution(null);
    setError(null);
    setStage(null);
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
    if (!window.confirm("Delete this conversation?")) return;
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

  const pinConversation = async (id: number, pinned: boolean) => {
    try {
      await api.post(`/conversations/${id}/${pinned ? "pin" : "unpin"}`);
      loadConversations();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update pin");
    }
  };

  const moveConversation = async (id: number, projectId: number | null) => {
    try {
      await api.post(`/conversations/${id}/move`, { project_id: projectId });
      loadConversations();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to move conversation");
    }
  };

  const stageForEvent = (eventType: string) => {
    const t = (eventType || "").toLowerCase();
    if (t.includes("route") || t.includes("select")) return "Selecting model";
    if (t.includes("valid") || t.includes("verif")) return "Verifying";
    if (t.includes("agent") || t.includes("collab")) return "Collaborating";
    return "Working";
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

          setStage(stageForEvent(msg.event));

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
    setStage(null);
  };

  const send = async () => {
    if (!prompt.trim() || running) return;
    const text = prompt.trim();
    lastUserPromptRef.current = text;
    setPrompt("");
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);
    setStage("Understanding");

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
        strategy: routingPolicy,
        manual_model: routingPolicy.toLowerCase() === "manual" ? manualModel : undefined,
        conversation_id: convId,
        metadata: { research: researchEnabled, tools: toolsEnabled },
      });
      setExecution(exec);
      await streamExecution(exec.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start execution");
      setRunning(false);
      setStage(null);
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
      setStage(null);
    }
  };

  const retry = async () => {
    const text = lastUserPromptRef.current;
    if (!text) return;
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);
    setStage("Understanding");
    setRunning(true);
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: text,
        mode,
        profile,
        strategy: routingPolicy,
        manual_model: routingPolicy.toLowerCase() === "manual" ? manualModel : undefined,
        conversation_id: conversationId,
        metadata: { research: researchEnabled, tools: toolsEnabled },
      });
      setExecution(exec);
      await streamExecution(exec.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retry failed");
      setRunning(false);
      setStage(null);
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const filteredConversations = conversations.filter((c) =>
    (c.title || "").toLowerCase().includes(search.toLowerCase())
  );
  const pinned = filteredConversations.filter((c) => c.pinned);
  const rest = filteredConversations.filter((c) => !c.pinned);

  return (
    <div className="flex h-[calc(100vh-3rem)] gap-4">
      <div className="w-64 shrink-0 space-y-2">
        <Button onClick={newChat} className="w-full">New chat</Button>
        <Input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search conversations..."
        />
        <div className="space-y-1 overflow-auto max-h-[calc(100vh-8rem)]">
          {[...pinned, ...rest].map((c) => (
            <div key={c.id} className="group flex items-center gap-1">
              {editingConv === c.id ? (
                <>
                  <Input
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="flex-1"
                  />
                  <Button size="sm" onClick={() => renameConversation(c.id)}>Save</Button>
                  <Button size="sm" variant="secondary" onClick={() => setEditingConv(null)}>X</Button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => selectConversation(c.id)}
                    className={`flex-1 text-left px-3 py-2 rounded-md text-sm truncate ${
                      conversationId === c.id ? "bg-[var(--panel)]" : "hover:bg-[var(--panel)]"
                    }`}
                  >
                    {c.pinned ? "📌 " : ""}
                    {c.title || `Conversation ${c.id}`}
                  </button>
                  <button
                    type="button"
                    onClick={() => pinConversation(c.id, !c.pinned)}
                    className="text-xs text-[var(--muted)] hover:text-[var(--accent)]"
                    title={c.pinned ? "Unpin" : "Pin"}
                  >
                    {c.pinned ? "★" : "☆"}
                  </button>
                  <select
                    className="text-xs bg-[var(--panel)] border border-[var(--border)] rounded px-1"
                    value={moveTarget[c.id] ?? (c.project_id ? String(c.project_id) : "")}
                    onChange={(e) => {
                      const v = e.target.value;
                      setMoveTarget((prev) => ({ ...prev, [c.id]: v }));
                      moveConversation(c.id, v ? Number(v) : null);
                    }}
                  >
                    <option value="">No project</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setEditingConv(c.id);
                      setEditTitle(c.title || "");
                    }}
                  >
                    Rename
                  </Button>
                  <Button size="sm" variant="danger" onClick={() => deleteConversation(c.id)}>
                    Del
                  </Button>
                </>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="flex-1 flex flex-col min-w-0">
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
        <Card className="flex-1 flex flex-col overflow-hidden p-0 min-h-0">
          {messages.length === 0 && !running ? (
            <WelcomeState onSuggest={(t) => setPrompt(t)} />
          ) : (
            <MessageList messages={messages} />
          )}
          <div className="min-h-[1.5rem] px-4 text-xs text-[var(--muted)]">
            {running && stage ? `Stage: ${stage}` : ""}
          </div>
          <div className="p-4 border-t border-[var(--border)]">
            <PromptBar
              value={prompt}
              onChange={setPrompt}
              onSubmit={send}
              disabled={running}
              running={running}
              onStop={cancel}
              attachments={attachments}
              onAttachmentsChange={setAttachments}
              attachmentErrors={attachmentErrors}
              onAttachmentErrors={setAttachmentErrors}
              researchEnabled={researchEnabled}
              onResearchToggle={setResearchEnabled}
              toolsEnabled={toolsEnabled}
              onToolsToggle={setToolsEnabled}
            />
          </div>
        </Card>
      </div>

      <div className="w-64 shrink-0 hidden lg:block">
        <UsageSummary execution={execution} />
        {execution && (
          <div className="mt-2 space-y-2">
            <Button variant="secondary" className="w-full" onClick={retry} disabled={running}>
              Regenerate
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
