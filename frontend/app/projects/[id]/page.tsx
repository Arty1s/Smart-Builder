"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import {
  ArrowLeft,
  Maximize2,
  MessageSquare,
  Minimize2,
  PanelRightClose,
  PanelTop,
  Pencil,
  Plus,
  Share2,
  Star,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { api, fetchProjectFileBlob } from "@/lib/api";
import { extractBuilds, isWholeBuild, previewLanguage, type Build } from "@/lib/canvas";
import { isFavorite, projectType, relativeTime, setLocalFlag } from "@/lib/projects";
import type { People } from "@/lib/sharing";
import type { Conversation, Project } from "@/lib/types";
import type { ChatMessage } from "@/components/chat/MessageList";
import { CanvasContext } from "@/components/canvas/CanvasContext";
import CanvasPanel from "@/components/canvas/CanvasPanel";
import ProjectChat from "@/components/projects/ProjectChat";
import { TypeIcon } from "@/components/projects/ProjectIcon";
import ProjectSettings, { isProjectSection, PROJECT_SECTIONS, type ProjectSection } from "@/components/projects/ProjectSettings";
import { Avatar } from "@/components/share/ProjectPeople";
import ShareLinkDialog from "@/components/share/ShareLinkDialog";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import ErrorBanner from "@/components/ui/ErrorBanner";
import IconButton from "@/components/ui/IconButton";
import Input from "@/components/ui/Input";
import Menu from "@/components/ui/Menu";
import Spinner from "@/components/ui/Spinner";

type Side = "chats" | "canvas" | null;

function ProjectPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const params = useParams();
  const search = useSearchParams();
  const id = Number(params?.id);

  const [project, setProject] = useState<Project | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chats, setChats] = useState<Conversation[]>([]);
  const [people, setPeople] = useState<People | null>(null);
  const [chatId, setChatId] = useState<number | null>(null);
  const [section, setSection] = useState<ProjectSection | null>(null);
  const [side, setSide] = useState<Side>(null);
  const [wide, setWide] = useState(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [files, setFiles] = useState<Build[]>([]);
  const [buildId, setBuildId] = useState<string | null>(null);

  const [sharing, setSharing] = useState<Conversation | null>(null);
  const [renaming, setRenaming] = useState<{ chat: Conversation; title: string } | null>(null);
  const [deleting, setDeleting] = useState<Conversation | null>(null);

  const canEdit = !!project && project.role !== "viewer";
  const isOwner = !!project && (project.role ?? "owner") === "owner";

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  // The address says which chat and which settings are open, so both can be linked to.
  const chatParam = search?.get("chat") ?? null;
  const sectionParam = search?.get("settings") ?? null;
  useEffect(() => {
    setChatId(Number(chatParam) || null);
  }, [chatParam]);
  useEffect(() => {
    setSection(isProjectSection(sectionParam) ? sectionParam : null);
  }, [sectionParam]);

  const go = useCallback(
    (next: { chat?: number | null; settings?: ProjectSection | null }) => {
      const q = new URLSearchParams(window.location.search);
      for (const [k, v] of Object.entries(next)) {
        if (v === null || v === undefined) q.delete(k);
        else q.set(k, String(v));
      }
      const s = q.toString();
      window.history.replaceState(null, "", `/projects/${id}${s ? `?${s}` : ""}`);
      if ("chat" in next) setChatId(next.chat ?? null);
      if ("settings" in next) setSection(next.settings ?? null);
    },
    [id]
  );

  useEffect(() => {
    if (window.matchMedia?.("(min-width: 1024px)").matches) setSide("chats");
  }, []);

  const loadChats = useCallback(async () => {
    try {
      const c = await api.get<Conversation[]>(`/conversations?project_id=${id}`);
      setChats(Array.isArray(c) ? c : []);
    } catch {
      // The list keeps what it had; opening a chat reports its own errors.
    }
  }, [id]);

  useEffect(() => {
    if (!user || !Number.isFinite(id)) return;
    setLoaded(false);
    setError(null);
    api
      .get<Project>(`/projects/${id}`)
      .then(setProject)
      .catch((e) => {
        setProject(null);
        setError(e instanceof Error ? e.message : "Couldn't load the project");
      })
      .finally(() => setLoaded(true));
    void loadChats();
    api.get<People>(`/projects/${id}/members`).then(setPeople).catch(() => setPeople(null));
  }, [user, id, loadChats]);

  const shared = (people?.members?.length ?? project?.member_count ?? 0) > 0;
  useEffect(() => {
    if (!shared) return;
    const t = setInterval(() => {
      if (document.visibilityState === "visible") void loadChats();
    }, 20000);
    return () => clearInterval(t);
  }, [shared, loadChats]);

  // ---- canvas
  const chatBuilds = useMemo(() => extractBuilds(messages), [messages]);
  const builds = useMemo(() => [...files, ...chatBuilds], [files, chatBuilds]);
  /** Builds already there when a chat opens don't pop up; a new one does. */
  const seen = useRef<{ chat: number | null; messages: number; builds: number }>({ chat: null, messages: 0, builds: 0 });
  useEffect(() => {
    const was = seen.current;
    seen.current = { chat: chatId, messages: messages.length, builds: chatBuilds.length };
    if (chatBuilds.length <= was.builds || was.messages === 0) return;
    const last = chatBuilds[chatBuilds.length - 1];
    if (messages[messages.length - 1]?.role !== "assistant" || !isWholeBuild(last)) return;
    setBuildId(last.id);
    setSide("canvas");
  }, [chatBuilds, chatId, messages]);

  const openSource = useCallback(
    (source: string) => {
      const found = [...builds].reverse().find((b) => b.source.trim() === source.trim());
      if (found) setBuildId(found.id);
      setSide("canvas");
    },
    [builds]
  );

  const previewFile = async (file: { id: number; name: string }) => {
    try {
      const url = await fetchProjectFileBlob(id, file.id);
      if (!url) throw new Error("That file couldn't be opened");
      const code = await (await fetch(url)).text();
      URL.revokeObjectURL(url);
      const language = previewLanguage(file.name.split(".").pop() || "", code) ?? "html";
      const build: Build = { id: `file-${file.id}`, title: file.name, language, code, source: code };
      setFiles((prev) => [...prev.filter((b) => b.id !== build.id), build]);
      setBuildId(build.id);
      go({ settings: null });
      setSide("canvas");
    } catch (e) {
      setError(e instanceof Error ? e.message : "That file couldn't be opened");
    }
  };

  // ---- chats
  const openChat = (next: number | null) => {
    go({ chat: next });
    setBuildId(null);
    if (!window.matchMedia?.("(min-width: 1024px)").matches) setSide(null);
  };

  const change = async (work: () => Promise<unknown>) => {
    setError(null);
    try {
      await work();
      await loadChats();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
    }
  };

  const toggleStar = async () => {
    if (!project) return;
    const next = !isFavorite(project);
    setProject({ ...project, is_favorite: next });
    setLocalFlag(project.id, "fav", next);
    try {
      setProject(await api.patch<Project>(`/projects/${project.id}`, { is_favorite: next }));
    } catch {
      // The local flag keeps the choice until the next load.
    }
  };

  const onMessages = useCallback((m: ChatMessage[]) => setMessages(m), []);

  if (loading || (!loaded && !project)) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user) return null;
  if (!project) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 p-6 text-center">
        <div>
          <p className="font-semibold">This project isn&apos;t available</p>
          <p className="mt-1 text-sm text-[var(--muted)]">It may have been deleted, or you no longer have access to it.</p>
        </div>
        <Button variant="secondary" onClick={() => router.push("/projects")}>Back to projects</Button>
      </div>
    );
  }

  const chat = chats.find((c) => c.id === chatId) ?? null;
  const mine = (c: Conversation) => isOwner || (canEdit && c.user_id === user.id);
  const names = [people?.owner?.name, ...(people?.members || []).map((m) => m.name)].filter((n): n is string => !!n);

  const chatMenu = (c: Conversation) => [
    canEdit && { label: "Share", icon: <Share2 size={14} />, onClick: () => setSharing(c) },
    mine(c) && { label: "Rename", icon: <Pencil size={14} />, onClick: () => setRenaming({ chat: c, title: c.title || "" }) },
    isOwner && {
      label: "Move out of project",
      icon: <Undo2 size={14} />,
      onClick: () =>
        void change(async () => {
          await api.post(`/conversations/${c.id}/move`, { project_id: null });
          if (c.id === chatId) openChat(null);
        }),
    },
    mine(c) && { label: "Delete", icon: <Trash2 size={14} />, danger: true, onClick: () => setDeleting(c) },
  ];

  const sideButtons = (
    <>
      <IconButton label={wide ? "Make smaller" : "Make larger"} className="hidden lg:inline-flex" onClick={() => setWide((v) => !v)}>
        {wide ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
      </IconButton>
      <IconButton label="Close panel" onClick={() => { setSide(null); setWide(false); }}>
        <PanelRightClose size={15} className="hidden lg:block" />
        <X size={15} className="lg:hidden" />
      </IconButton>
    </>
  );

  const tab = (value: Exclude<Side, null>, label: string, Icon: typeof PanelTop, count?: number) => (
    <button
      type="button"
      aria-pressed={side === value}
      onClick={() => {
        setSide(side === value ? null : value);
        if (value === "chats") setWide(false);
      }}
      className={`inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[13px] font-medium hover:bg-[var(--hover)] hover:text-[var(--text)] ${
        side === value ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--text-secondary)]"
      }`}
    >
      <Icon size={15} aria-hidden="true" />
      <span className="hidden sm:inline">{label}</span>
      {count ? <span className="tabular-nums text-[var(--muted)]">{count}</span> : null}
    </button>
  );

  return (
    <div className="relative flex h-full min-h-0 flex-col bg-[var(--bg)]">
      <header className="flex shrink-0 items-center gap-1.5 border-b border-[var(--border)] px-2 py-2 sm:px-4">
        <IconButton label="All projects" onClick={() => router.push("/projects")}>
          <ArrowLeft size={16} />
        </IconButton>
        <span className="hidden text-[var(--muted)] sm:block [&_svg]:h-4 [&_svg]:w-4" aria-hidden="true">
          <TypeIcon type={projectType(project)} />
        </span>
        <h1 className="min-w-0 truncate pl-1 text-[15px] font-semibold tracking-normal">{project.name}</h1>
        <Menu
          label="Project menu"
          align="left"
          items={[
            ...PROJECT_SECTIONS.map(({ id: s, label, Icon }) => ({
              label,
              icon: <Icon size={14} />,
              onClick: () => go({ settings: s }),
            })),
            isOwner && "divider",
            isOwner && {
              label: isFavorite(project) ? "Remove star" : "Star",
              icon: <Star size={14} className={isFavorite(project) ? "fill-current" : ""} />,
              onClick: toggleStar,
            },
          ]}
        />
        <div className="ml-auto flex shrink-0 items-center gap-1.5">
          {names.length > 1 ? (
            <button
              type="button"
              onClick={() => go({ settings: "people" })}
              aria-label={`${names.length} people in this project`}
              className="mr-1 hidden -space-x-2 sm:flex"
            >
              {names.slice(0, 4).map((n, i) => <Avatar key={`${n}-${i}`} name={n} />)}
            </button>
          ) : null}
          {isOwner ? (
            <Button size="sm" variant="secondary" aria-label="Share project" onClick={() => go({ settings: "people" })}>
              <Share2 size={14} /> <span className="hidden sm:inline">Share</span>
            </Button>
          ) : null}
          {tab("chats", "Chats", MessageSquare, chats.length)}
          {tab("canvas", "Canvas", PanelTop, builds.length)}
        </div>
      </header>

      {error ? <div className="px-4 pt-3"><ErrorBanner message={error} onDismiss={() => setError(null)} /></div> : null}

      <div className="relative flex min-h-0 flex-1">
        <section aria-label="Chat" className={`flex min-w-0 flex-1 flex-col ${wide ? "lg:hidden" : ""}`}>
          {chat ? (
            <div className="flex shrink-0 items-center gap-1 px-4 pt-3">
              <h2 className="min-w-0 truncate text-[13.5px] font-medium text-[var(--text-secondary)]">{chat.title || "New chat"}</h2>
              {canEdit ? <Menu label="Chat menu" align="left" items={chatMenu(chat)} /> : null}
            </div>
          ) : null}
          <CanvasContext.Provider value={openSource}>
            <ProjectChat
              projectId={project.id}
              conversationId={chatId}
              readOnly={!canEdit}
              live={shared}
              myId={user.id}
              onMessages={onMessages}
              onConversationCreated={(next) => {
                go({ chat: next });
                void loadChats();
              }}
              empty={
                <div className="text-center">
                  <p className="text-[26px] font-semibold leading-tight tracking-[-0.03em]">{project.name}</p>
                  <p className="mx-auto mt-2 max-w-[52ch] text-[15px] text-[var(--text-secondary)]">
                    {project.description ||
                      (canEdit ? "Start a chat. Everything in this project's settings goes with it." : "Pick a chat to read it.")}
                  </p>
                </div>
              }
            />
          </CanvasContext.Provider>
        </section>

        {side ? (
          <aside
            aria-label={side === "chats" ? "Chats" : "Canvas"}
            className={`absolute inset-0 z-20 flex min-w-0 flex-col border-[var(--border)] bg-[var(--bg)] lg:static lg:border-l ${
              wide ? "lg:w-full lg:border-l-0" : side === "canvas" ? "lg:w-[52%]" : "lg:w-[320px]"
            }`}
          >
            {side === "canvas" ? (
              <CanvasPanel
                builds={builds}
                selectedId={buildId}
                onSelect={setBuildId}
                share={canEdit ? { conversationId: chatId, projectId: project.id } : undefined}
                actions={sideButtons}
              />
            ) : (
              <>
                <div className="flex items-center gap-1 px-3 py-2">
                  {canEdit ? (
                    <Button size="sm" variant="secondary" className="mr-auto" onClick={() => openChat(null)}>
                      <Plus size={14} /> New chat
                    </Button>
                  ) : <span className="mr-auto px-1 text-sm font-semibold">Chats</span>}
                  <IconButton label="Close panel" onClick={() => setSide(null)}>
                    <PanelRightClose size={15} className="hidden lg:block" />
                    <X size={15} className="lg:hidden" />
                  </IconButton>
                </div>
                <ul className="min-h-0 flex-1 space-y-0.5 overflow-auto px-2 pb-4">
                  {chats.length === 0 ? <li className="px-2 py-3 text-[13px] text-[var(--muted)]">No chats yet</li> : null}
                  {chats.map((c) => (
                    <li
                      key={c.id}
                      className={`group flex items-center rounded-xl pr-1 hover:bg-[var(--hover)] ${c.id === chatId ? "bg-[var(--hover)]" : ""}`}
                    >
                      <button
                        type="button"
                        aria-current={c.id === chatId ? "true" : undefined}
                        onClick={() => openChat(c.id)}
                        className="min-w-0 flex-1 px-3 py-2 text-left"
                      >
                        <span className="block truncate text-[13.5px] font-medium">{c.title || "New chat"}</span>
                        <span className="block truncate text-[12px] text-[var(--muted)]">
                          {[shared && c.author_name, relativeTime(c.created_at)].filter(Boolean).join(", ")}
                        </span>
                      </button>
                      {canEdit ? <Menu label={`Menu for ${c.title || "New chat"}`} items={chatMenu(c)} /> : null}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </aside>
        ) : null}
      </div>

      {section ? (
        <ProjectSettings
          project={project}
          section={section}
          onSection={(s) => go({ settings: s })}
          onClose={() => go({ settings: null })}
          onProject={setProject}
          onPeople={setPeople}
          onLeft={() => router.push("/projects")}
          onPreviewFile={previewFile}
        />
      ) : null}

      {sharing ? (
        <ShareLinkDialog open onClose={() => setSharing(null)} target={{ kind: "chat", conversation_id: sharing.id, title: sharing.title || undefined }} />
      ) : null}

      <Dialog
        open={renaming !== null}
        onClose={() => setRenaming(null)}
        title="Rename chat"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRenaming(null)}>Cancel</Button>
            <Button type="submit" form="rename-chat" disabled={!renaming?.title.trim()}>Rename</Button>
          </>
        }
      >
        <form
          id="rename-chat"
          onSubmit={(e) => {
            e.preventDefault();
            if (!renaming?.title.trim()) return;
            const { chat: c, title } = renaming;
            setRenaming(null);
            void change(() => api.patch(`/conversations/${c.id}`, { title: title.trim() }));
          }}
        >
          <Input
            aria-label="Chat name"
            value={renaming?.title ?? ""}
            onChange={(e) => setRenaming((r) => (r ? { ...r, title: e.target.value } : r))}
          />
        </form>
      </Dialog>

      <Dialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title="Delete this chat?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>Cancel</Button>
            <Button
              variant="danger"
              onClick={() => {
                const c = deleting!;
                setDeleting(null);
                void change(async () => {
                  await api.delete(`/conversations/${c.id}`);
                  if (c.id === chatId) openChat(null);
                });
              }}
            >
              Delete chat
            </Button>
          </>
        }
      >
        {deleting?.title || "This chat"} is deleted for everyone in the project, and its public links stop working. This can&apos;t be undone.
      </Dialog>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={null}>
      <ProjectPage />
    </Suspense>
  );
}
