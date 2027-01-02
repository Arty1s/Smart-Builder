"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PanelRightClose, PanelTop, Share2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { takePendingPrompt } from "@/lib/pendingPrompt";
import { api } from "@/lib/api";
import { addText, chatText, loadChat, STAGE_ORDER, stageForEvent } from "@/lib/chatRun";
import { streamSSE, isDuplicateSSE, markSeenSSE } from "@/lib/sse";
import type { ChatMessage } from "@/components/chat/MessageList";
import MessageList from "@/components/chat/MessageList";
import PromptBar from "@/components/chat/PromptBar";
import WelcomeState from "@/components/chat/WelcomeState";
import TopBar from "@/components/chat/TopBar";
import IdeaDeck from "@/components/chat/IdeaDeck";
import Celebration from "@/components/progress/Celebration";
import HomeBoard from "@/components/progress/HomeBoard";
import NextMoves from "@/components/progress/NextMoves";
import RunReceipt from "@/components/progress/RunReceipt";
import RunStages, { type LivePick } from "@/components/progress/RunStages";
import { currentProgress, refreshProgress, useProgress, winsBetween, type Win } from "@/lib/progress";
import CategoryCards, { CATEGORIES } from "@/components/chat/CategoryCards";
import Button from "@/components/ui/Button";
import IconButton from "@/components/ui/IconButton";
import { CanvasContext } from "@/components/canvas/CanvasContext";
import CanvasPanel from "@/components/canvas/CanvasPanel";
import ShareLinkDialog from "@/components/share/ShareLinkDialog";
import { extractBuilds, isWholeBuild } from "@/lib/canvas";
import Spinner from "@/components/ui/Spinner";
import type { Conversation, Execution } from "@/lib/types";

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
  const [conversationTitle, setConversationTitle] = useState<string | null>(null);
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

  const progress = useProgress(user?.id);
  const [pick, setPick] = useState<LivePick | null>(null);
  /** The run behind the last answer on screen, for its receipt. */
  const [answeredBy, setAnsweredBy] = useState<number | null>(null);
  const [wins, setWins] = useState<Win[]>([]);
  const closeWins = useCallback(() => setWins([]), []);

  const builds = useMemo(() => extractBuilds(messages), [messages]);
  const [canvasOpen, setCanvasOpen] = useState(false);
  const [buildId, setBuildId] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const openInCanvas = useCallback(
    (source: string) => {
      const found = [...builds].reverse().find((b) => b.source.trim() === source.trim());
      if (found) setBuildId(found.id);
      setCanvasOpen(true);
    },
    [builds],
  );
  // Something new to look at opens the canvas. What was already in a reopened chat doesn't.
  const seenRef = useRef<{ first?: string; builds: number }>({ builds: 0 });
  useEffect(() => {
    const was = seenRef.current;
    seenRef.current = { first: messages[0]?.content, builds: builds.length };
    if (messages[0]?.content !== was.first) setCanvasOpen(false);
    const last = builds[builds.length - 1];
    if (!was.first || was.first !== messages[0]?.content || builds.length <= was.builds || !isWholeBuild(last)) return;
    if (messages[messages.length - 1]?.role !== "assistant") return;
    setBuildId(last.id);
    setCanvasOpen(true);
  }, [builds, messages]);

  const abortRef = useRef<AbortController | null>(null);
  /** Goes up whenever another chat is opened, so a slow answer never lands in the wrong one. */
  const viewRef = useRef(0);
  /** The chat started on this page. Its address changes once it's saved, without reloading it. */
  const startedChatRef = useRef<number | null>(null);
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
    const pending = takePendingPrompt();
    if (pending) setPrompt(pending);
  }, [user]);

  const cidParam = searchParams?.get("conversationId") ?? null;
  useEffect(() => {
    if (!user) return;
    if (cidParam && Number(cidParam) === startedChatRef.current) return;
    // Leaving a chat stops watching its run. The run goes on and its answer is saved there.
    abortRef.current?.abort();
    abortRef.current = null;
    startedChatRef.current = null;
    viewRef.current += 1;
    setRunning(false);
    setStage(null);
    setError(null);
    setMessages([]);
    setExecution(null);
    setConversationId(null);
    setConversationTitle(null);
    setAnsweredBy(null);
    if (!cidParam) return;
    const cid = Number(cidParam);
    if (!Number.isFinite(cid)) return;
    setConversationId(cid);
    loadMessages(cid);
    api
      .get<Conversation>(`/conversations/${cid}`)
      .then((c) => setConversationTitle(c?.title || null))
      .catch(() => setConversationTitle(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id, cidParam]);

  const loadMessages = async (id: number) => {
    const view = viewRef.current;
    const isCurrent = () => viewRef.current === view;
    try {
      const { messages: saved, openRun, lastRun } = await loadChat(id);
      if (!isCurrent()) return;
      setMessages(saved);
      setAnsweredBy(lastRun);
      if (openRun === null) return;
      // Still running when the chat was left: pick it up again.
      const ex = await api.get<Execution>(`/executions/${openRun}`);
      if (!isCurrent()) return;
      setExecution(ex);
      await streamExecution(openRun);
    } catch (e) {
      if (isCurrent()) setError(e instanceof Error ? e.message : "Failed to load messages");
    }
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
    setPick(null);
    setAnsweredBy(null);
    let completed = false;
    const seen = new Set<string>();
    const controller = new AbortController();
    abortRef.current = controller;
    const view = viewRef.current;
    let done = false;
    let attempt = 0;
    const agentRoles = new Set<string>();
    const agentCount = { n: 0 };
    while (!done && attempt < 5 && !controller.signal.aborted) {
      try {
        for await (const msg of streamSSE(`/executions/${id}/events`, controller.signal)) {
          if (controller.signal.aborted) break;
          if (msg.event === "connected") continue;
          if (msg.event === "done") {
            try {
              const ex = await api.get<Execution>(`/executions/${id}`);
              setExecution(ex);
              completed = ex.status === "COMPLETED";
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

          if (msg.event.toUpperCase().startsWith("AGENT:")) {
            const p: any = payload || {};
            const role = p.role || p.agent || msg.event;
            if (!agentRoles.has(String(role))) {
              agentRoles.add(String(role));
              agentCount.n = agentRoles.size;
            }
          }

          if (msg.event.toUpperCase() === "ROUTE_DECISION") {
            const names: string[] = (payload?.candidates || []).map((c: any) => String(c?.model_id || ""));
            const real = names.filter((n) => n && !n.startsWith("mock"));
            const chosen = String(payload?.model_id || "");
            setPick({ considered: routingPolicy.toLowerCase() === "manual" ? 1 : real.length, name: real.includes(chosen) ? chosen : null });
          }

          const nextStage = stageForEvent(msg.event);
          advanceStage(nextStage, agentCount);

          // Progress-only events drive the stage indicator, not the transcript.
          const text = chatText(msg);
          if (text === null) continue;
          setMessages((prev) => addText(prev, `${id}-${seq ?? Date.now()}`, text));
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
    if (abortRef.current !== controller) return; // another chat took over
    setRunning(false);
    abortRef.current = null;
    setStage(null);
    if (completed) {
      setAnsweredBy(id);
      const before = currentProgress();
      const after = await refreshProgress();
      if (viewRef.current === view) setWins(winsBetween(before, after));
    }
  };

  const send = async (next?: string) => {
    const text = (next ?? prompt).trim();
    if (!text || running) return;
    lastUserPromptRef.current = text;
    setMessages((prev) => [...prev, { id: String(Date.now()), role: "user", content: text }]);
    setAnsweredBy(null);
    try {
      navigator.vibrate?.(10);
    } catch {}
    setError(null);
    setStage(null);

    const view = viewRef.current;
    let convId = conversationId;
    if (!convId) {
      try {
        const conv = await api.post<Conversation>("/conversations", { title: text.slice(0, 40) });
        convId = conv.id;
        if (viewRef.current !== view) return;
        setConversationId(conv.id);
        setConversationTitle(conv.title || text.slice(0, 40));
        startedChatRef.current = conv.id;
        window.history.replaceState(null, "", `/chat?conversationId=${conv.id}`);
      } catch (e) {
        if (viewRef.current !== view) return;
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
      if (viewRef.current !== view) return;
      setExecution(exec);
      // clear draft only after execution accepted
      setPrompt((prev) => (prev.trim() === text ? "" : prev));
      await streamExecution(exec.id);
    } catch (e) {
      if (viewRef.current !== view) return;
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

  const takeIdea = (text: string) => {
    setPrompt(text);
    lastInputAtRef.current = Date.now();
    const box = document.getElementById("skept-composer");
    box?.focus({ preventScroll: true });
    box?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  if (loading) return <div className="flex h-full items-center justify-center"><Spinner size={22} /></div>;
  if (!user) return null;

  const isEmpty = messages.length === 0 && !running;

  const firstName = (user.full_name || "").trim().split(/\s+/)[0] || null;
  const composer = (
    <PromptBar
      value={prompt}
      onChange={(v) => { setPrompt(v); lastInputAtRef.current = Date.now(); }}
      onSubmit={() => send()}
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
  );
  const errorBanner = error ? (
    <div role="alert" className="flex items-center justify-between gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-500">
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
  ) : null;

  return (
    <div className="relative flex h-full min-h-0">
    <div className="relative flex h-full min-h-0 min-w-0 flex-1 flex-col">
      {/* Answers are for reading, so the water steps back once a chat starts. */}
      <div
        className={`pointer-events-none absolute inset-0 bg-[rgba(6,10,21,0.68)] transition-opacity duration-700 ${isEmpty ? "opacity-0" : "opacity-100"}`}
        aria-hidden="true"
      />
      <Celebration wins={wins} onClose={closeWins} />
      <TopBar
        title={!isEmpty ? conversationTitle || "Conversation" : null}
        actions={
          <>
            {conversationId ? (
              <Button size="sm" variant="secondary" disabled={running} onClick={() => setSharing(true)}>
                <Share2 size={14} /> Share
              </Button>
            ) : null}
            {builds.length ? (
              <Button size="sm" variant="secondary" aria-pressed={canvasOpen} onClick={() => setCanvasOpen((v) => !v)}>
                <PanelTop size={14} /> Canvas
              </Button>
            ) : null}
          </>
        }
      />
      {isEmpty ? (
        <div className="relative flex-1 overflow-auto">
          <div className="mx-auto flex min-h-full w-full max-w-[980px] flex-col justify-center gap-4 px-5 pb-12 pt-10 sm:px-8 sm:pt-14">
            {errorBanner}
            <WelcomeState name={firstName}>{composer}</WelcomeState>
            <CategoryCards selected={selectedCategory} onSelect={handleCategory} />
            <IdeaDeck category={selectedCategory} onPick={takeIdea} />
            {progress ? <HomeBoard progress={progress} /> : null}
          </div>
        </div>
      ) : (
        <>
          <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
            <CanvasContext.Provider value={openInCanvas}>
            <MessageList
              messages={messages}
              footer={
                running ? (
                  <RunStages stage={stage} pick={pick} />
                ) : answeredBy ? (
                  <>
                    <RunReceipt executionId={answeredBy} />
                    <NextMoves onPick={(text) => send(text)} />
                  </>
                ) : null
              }
            />
            </CanvasContext.Provider>
          </div>
          <div className="relative shrink-0">
            <div className="mx-auto flex w-full max-w-[880px] flex-col gap-2 px-4 pb-4 pt-3">
              {errorBanner}
              {composer}
            </div>
          </div>
        </>
      )}
    </div>
    {canvasOpen ? (
      <aside aria-label="Canvas" className="absolute inset-0 z-20 min-w-0 border-[var(--border)] bg-[var(--bg)] lg:static lg:w-[50%] lg:border-l">
        <CanvasPanel
          builds={builds}
          selectedId={buildId}
          onSelect={setBuildId}
          share={{ conversationId }}
          actions={
            <IconButton label="Close canvas" onClick={() => setCanvasOpen(false)}>
              <PanelRightClose size={15} />
            </IconButton>
          }
        />
      </aside>
    ) : null}
    {conversationId ? (
      <ShareLinkDialog
        open={sharing}
        onClose={() => setSharing(false)}
        target={{ kind: "chat", conversation_id: conversationId, title: conversationTitle || undefined }}
      />
    ) : null}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={null}>
      <ChatPage />
    </Suspense>
  );
}
