"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { streamSSE, isDuplicateSSE, markSeenSSE, sseEventKey } from "@/lib/sse";
import type { ChatMessage } from "@/components/chat/MessageList";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import WelcomeState from "@/components/chat/WelcomeState";
import TopBar from "@/components/chat/TopBar";
import SuggestionChips from "@/components/chat/SuggestionChips";
import { CATEGORIES } from "@/components/chat/CategoryCards";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Conversation, Execution, Message } from "@/lib/types";

const STAGE_ORDER = ["Understanding", "Selecting model", "Working", "Collaborating", "Verifying"];

function stageRank(stage: string | null): number {
  if (!stage) return -1;
  const idx = STAGE_ORDER.indexOf(stage);
  return idx === -1 ? -1 : idx;
}

function ChatPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState("");
  const [routingPolicy, setRoutingPolicy] = useState("auto");
  const [manualModel, setManualModel] = useState("");
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stage, setStage] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<File[]>([]);
  const [attachmentErrors, setAttachmentErrors] = useState<string[]>([]);
  const [researchEnabled, setResearchEnabled] = useState(false);
  const [toolsEnabled, setToolsEnabled] = useState(false);
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [composerPlaceholder, setComposerPlaceholder] = useState("Ask anything...");
  const [taskCategoryHint, setTaskCategoryHint] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const lastUserPromptRef = useRef<string>("");
  const lastFailureAtRef = useRef<number>(0);
  const lastInputAtRef = useRef<number>(Date.now());

  const mode = "SINGLE";
  const profile = "BALANCED";

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (!user) return;
    const cidParam = searchParams?.get("conversationId");
    if (!cidParam) return;
    const cid = Number(cidParam);
    if (!Number.isFinite(cid)) return;
    setConversationId(cid);
    loadMessages(cid);
  }, [user, searchParams]);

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

  const stageForEvent = (eventType: string): string | null => {
    const t = (eventType || "").toUpperCase();
    if (t === "ANALYZING" || t === "ANALYSIS") return "Understanding";
    if (t === "ROUTING" || t === "ROUTE_DECISION" || t.includes("ROUTE")) return "Selecting model";
    if (t === "RUNNING" || t === "QUEUED" || t === "PLANNING" || t === "PLAN" || t === "ANALYZED") return "Working";
    if (t.startsWith("AGENT:")) return "Collaborating";
    if (t === "VALIDATING" || t.includes("VALID") || t.includes("VERIF")) return "Verifying";
    return null;
  };

  const advanceStage = (next: string | null, agentCount: { n: number }) => {
    if (!next) return;
    if (next === "Collaborating" && agentCount.n < 2) return;
    setStage((prev) => {
      if (stageRank(next) >= stageRank(prev)) return next;
      return prev;
    });
  };

  const streamExecution = async (id: number) => {
    setRunning(true);
    setError(null);
    const seen = new Set<string>();
    const controller = new AbortController();
    abortRef.current = controller;
    let done = false;
    let attempt = 0;
    const agentRoles = new Set<string>();
    const agentCount = { n: 0 };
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
          if (isDuplicateSSE(seen, msg)) continue;
          markSeenSSE(seen, msg);

          const payload = msg.data?.payload ?? msg.data;

          const plainForEvent = (ev: string): string => {
            const t = (ev || "").toUpperCase();
            if (t.includes("ANALYZ")) return "Understanding your request…";
            if (t.includes("ROUTE")) return "Choosing the best model…";
            if (t.includes("PLAN")) return "Planning the work…";
            if (t.includes("QUEUED")) return "Queued…";
            if (t.includes("RUNNING") || t.includes("START")) return "Working on it…";
            if (t.startsWith("AGENT:") || t.includes("AGENT")) return "Collaborating with specialists…";
            if (t.includes("VALID") || t.includes("VERIF")) return "Verifying the result…";
            if (t.includes("COMPLETE") || t.includes("DONE")) return "Done.";
            if (t.includes("FAIL") || t.includes("ERROR")) return "Something went wrong.";
            return "Working…";
          };

          if (msg.event.toUpperCase().startsWith("AGENT:")) {
            const p: any = payload || {};
            const role = p.role || p.agent || msg.event;
            if (!agentRoles.has(String(role))) {
              agentRoles.add(String(role));
              agentCount.n = agentRoles.size;
            }
          }

          const nextStage = stageForEvent(msg.event);
          advanceStage(nextStage, agentCount);

          let content = plainForEvent(msg.event);
          if (payload && typeof payload === "object") {
            if (typeof payload.output === "string") content = payload.output;
            else if (typeof payload.content === "string") content = payload.content;
            else if (typeof payload.result === "string") content = payload.result;
          }
          setMessages((prev) => [
            ...prev,
            {
              id: `${id}-${seq ?? Date.now()}-${Math.random()}`,
              role: "assistant",
              content,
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
          setError("Connection lost while streaming. Retrying...");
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
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setError(null);
    setStage(null);

    let convId = conversationId;
    if (!convId) {
      try {
        const conv = await api.post<Conversation>("/conversations", { title: text.slice(0, 40) });
        convId = conv.id;
        setConversationId(conv.id);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to create conversation");
        lastFailureAtRef.current = Date.now();
        return;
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
        metadata: { research: researchEnabled, tools: toolsEnabled, category: taskCategoryHint },
      });
      setExecution(exec);
      // clear draft only after execution accepted
      setPrompt((prev) => (prev.trim() === text ? "" : prev));
      await streamExecution(exec.id);
    } catch (e) {
      lastFailureAtRef.current = Date.now();
      setError(e instanceof Error ? e.message : "Failed to start execution");
      setRunning(false);
      setStage(null);
      // preserve draft on failure
      setPrompt((prev) => (prev.trim() === "" ? text : prev));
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

  const handleCategory = (id: string) => {
    setSelectedCategory(id);
    const cat = CATEGORIES.find((c) => c.id === id);
    if (cat) {
      setComposerPlaceholder(cat.placeholder);
    }
    setTaskCategoryHint(id);
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const isEmpty = messages.length === 0 && !running;

  return (
    <div className="flex flex-col h-full min-h-0">
      <TopBar
        routingPolicy={routingPolicy}
        manualModel={manualModel}
        onRoutingPolicy={setRoutingPolicy}
        onManualModel={setManualModel}
      />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto w-full max-w-[1120px] px-6 py-8 flex flex-col gap-6">
          {error && (
            <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded-xl px-3 py-2 flex items-center justify-between gap-2">
              <span>{error}</span>
              {!running && lastUserPromptRef.current && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    if (lastInputAtRef.current <= lastFailureAtRef.current) {
                      setPrompt(lastUserPromptRef.current);
                      lastInputAtRef.current = Date.now();
                    }
                  }}
                >
                  Retry
                </Button>
              )}
            </div>
          )}
          {isEmpty ? (
            <>
              <WelcomeState selectedCategory={selectedCategory} onCategorySelect={handleCategory} />
              <PromptBar
                value={prompt}
                onChange={(v) => { setPrompt(v); lastInputAtRef.current = Date.now(); }}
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
                placeholder={composerPlaceholder}
                routingPolicy={routingPolicy}
                manualModel={manualModel}
                onRoutingPolicy={setRoutingPolicy}
                onManualModel={setManualModel}
              />
              <SuggestionChips onPick={(t) => setPrompt(t)} />
            </>
          ) : (
            <>
              <Card className="flex-1 flex flex-col overflow-hidden p-0 min-h-0">
                <MessageList messages={messages} />
                <div className="min-h-[1.5rem] px-4 text-xs text-[var(--muted)]">
                  {running && stage ? `Stage: ${stage}` : ""}
                </div>
              </Card>
              <PromptBar
                value={prompt}
                onChange={(v) => { setPrompt(v); lastInputAtRef.current = Date.now(); }}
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
                placeholder={composerPlaceholder}
                routingPolicy={routingPolicy}
                manualModel={manualModel}
                onRoutingPolicy={setRoutingPolicy}
                onManualModel={setManualModel}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
export default function Page() {
  return (
    <Suspense fallback={<div>Loading...</div>}>
      <ChatPage />
    </Suspense>
  );
}
